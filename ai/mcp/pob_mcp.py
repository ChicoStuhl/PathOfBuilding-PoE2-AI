"""MCP server that lets Claude drive Path of Building (PoE2) headless and look up poe.ninja prices.

Run with:  ai/.venv/Scripts/python ai/mcp/pob_mcp.py
"""

from __future__ import annotations

import atexit
import base64
import json
import os
import re
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import zlib
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

REPO = Path(__file__).resolve().parents[2]
SRC_DIR = REPO / "src"
RUNTIME_DIR = REPO / "runtime"
HOST_EXE = REPO / "ai" / "bin" / "pobhost.exe"
BRIDGE_LUA = REPO / "ai" / "lua" / "bridge.lua"
LOG_FILE = REPO / "ai" / "bin" / "bridge.log"
CACHE_DIR = REPO / "ai" / "cache"


def builds_dir() -> Path:
    """Folder the PoB window uses for builds. The fork's GUI announces it in ai/cache/gui_buildpath.txt."""
    if os.environ.get("POB_BUILDS_DIR"):
        return Path(os.environ["POB_BUILDS_DIR"])
    announced = CACHE_DIR / "gui_buildpath.txt"
    if announced.exists():
        text = announced.read_text(encoding="utf-8", errors="ignore").strip()
        if text:
            return Path(text)
    for user_dir in (SRC_DIR, Path.home() / "Documents" / "Path of Building (PoE2)"):
        settings = user_dir / "Settings.xml"
        if settings.exists():
            m = re.search(r'buildPath="([^"]+)"', settings.read_text(encoding="utf-8", errors="ignore"))
            return Path(m.group(1)) if m else user_dir / "Builds"
    return SRC_DIR / "Builds"


# ---------------------------------------------------------------------------
# Headless PoB process
# ---------------------------------------------------------------------------


class BridgeError(RuntimeError):
    pass


class PobBridge:
    def __init__(self) -> None:
        self.proc: subprocess.Popen[str] | None = None
        self.lock = threading.Lock()
        self.next_id = 1
        self.log = None

    def _start(self) -> None:
        if not HOST_EXE.exists():
            raise BridgeError(f"{HOST_EXE} not found; build it with ai/host/build.bat")
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        self.log = open(LOG_FILE, "a", encoding="utf-8", errors="replace")
        self.proc = subprocess.Popen(
            [str(HOST_EXE), str(RUNTIME_DIR), str(BRIDGE_LUA)],
            cwd=str(SRC_DIR),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self.log,
            text=True,
            encoding="utf-8",
            bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        ready = self._read()
        if not ready.get("ok"):
            raise BridgeError(f"bridge failed to start: {ready}")

    def _read(self) -> dict[str, Any]:
        assert self.proc and self.proc.stdout
        line = self.proc.stdout.readline()
        if not line:
            code = self.proc.poll()
            self.proc = None
            raise BridgeError(f"PoB process exited (code {code}); see {LOG_FILE}")
        return json.loads(line)

    def call(self, cmd: str, args: dict[str, Any] | None = None) -> Any:
        with self.lock:
            if self.proc is None or self.proc.poll() is not None:
                self._start()
            assert self.proc and self.proc.stdin
            req_id = self.next_id
            self.next_id += 1
            self.proc.stdin.write(json.dumps({"id": req_id, "cmd": cmd, "args": args or {}}) + "\n")
            self.proc.stdin.flush()
            resp = self._read()
        if not resp.get("ok"):
            raise BridgeError(resp.get("error", "unknown error"))
        result = resp.get("result")
        if resp.get("warning"):
            return {"result": result, "pob_warning": resp["warning"]}
        return result

    def close(self) -> None:
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.stdin.write(json.dumps({"id": 0, "cmd": "quit"}) + "\n")
                self.proc.stdin.flush()
                self.proc.wait(timeout=5)
            except Exception:
                self.proc.kill()


bridge = PobBridge()
atexit.register(bridge.close)


# ---------------------------------------------------------------------------
# Share codes (base64url of zlib-deflated XML, same as PoB's Import/Export tab)
# ---------------------------------------------------------------------------


def decode_share_code(code: str) -> str:
    code = code.strip()
    if "://" in code:
        raise BridgeError("Pass the raw build code, not a URL (pobb.in/poe.ninja links are not fetched here).")
    data = code.replace("-", "+").replace("_", "/")
    data += "=" * (-len(data) % 4)
    return zlib.decompress(base64.b64decode(data)).decode("utf-8")


def encode_share_code(xml: str) -> str:
    raw = base64.b64encode(zlib.compress(xml.encode("utf-8"), 9)).decode("ascii")
    return raw.replace("+", "-").replace("/", "_")


# ---------------------------------------------------------------------------
# poe.ninja (PoE2)
# ---------------------------------------------------------------------------

NINJA = "https://poe.ninja/poe2/api"
NINJA_UA = "pob-ai-bridge/1.0"
CACHE_TTL = 30 * 60

EXCHANGE_TYPES = {
    "Currency", "Fragments", "Abyss", "UncutGems", "LineageSupportGems", "Essences", "SoulCores",
    "Idols", "Runes", "Ritual", "Expedition", "Delirium", "Breach", "PrecursorTablets", "Verisium",
}
STASH_TYPES = {
    "UniqueWeapons", "UniqueArmours", "UniqueAccessories", "UniqueFlasks", "UniqueCharms",
    "UniqueJewels", "UniqueTablets", "UniqueSanctumRelics",
}


def _http_json(url: str) -> Any:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    key = re.sub(r"[^A-Za-z0-9]+", "_", url)[-180:]
    path = CACHE_DIR / f"{key}.json"
    if path.exists() and time.time() - path.stat().st_mtime < CACHE_TTL:
        return json.loads(path.read_text(encoding="utf-8"))
    req = urllib.request.Request(url, headers={"User-Agent": NINJA_UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)
    path.write_text(json.dumps(data), encoding="utf-8")
    return data


def _ninja_leagues() -> dict[str, Any]:
    data = _http_json(f"{NINJA}/data/index-state")
    return {
        "current": [l["name"] for l in data.get("economyLeagues", [])],
        "old": [l["name"] for l in data.get("oldEconomyLeagues", [])],
    }


def _default_league() -> str:
    leagues = _ninja_leagues()["current"]
    for name in leagues:
        if name not in ("Standard", "Hardcore") and not name.startswith("HC "):
            return name
    return leagues[0] if leagues else "Standard"


def ninja_overview(category: str, league: str | None) -> list[dict[str, Any]]:
    league = league or _default_league()
    q = urllib.parse.urlencode({"league": league, "type": category})
    if category in EXCHANGE_TYPES:
        data = _http_json(f"{NINJA}/economy/exchange/current/overview?{q}")
        names = {i["id"]: i for i in data.get("items", [])}
        rates = data.get("core", {}).get("rates", {})
        out = []
        for line in data.get("lines", []):
            item = names.get(line["id"], {})
            div = line.get("primaryValue")
            out.append({
                "name": item.get("name", line["id"]),
                "category": category,
                "divine": div,
                "exalted": div * rates["exalted"] if div is not None and "exalted" in rates else None,
                "volume": line.get("volumePrimaryValue"),
            })
        return out
    if category in STASH_TYPES:
        data = _http_json(f"{NINJA}/economy/stash/current/item/overview?{q}")
        rates = data.get("core", {}).get("rates", {})
        out = []
        for line in data.get("lines", []):
            div = line.get("primaryValue")
            out.append({
                "name": line.get("name"),
                "baseType": line.get("baseType"),
                "category": category,
                "levelRequired": line.get("levelRequired"),
                "divine": div,
                "exalted": div * rates["exalted"] if div is not None and "exalted" in rates else None,
                "listings": line.get("listingCount"),
                "corrupted": line.get("corrupted"),
                "links": line.get("links"),
            })
        return out
    raise BridgeError(f"unknown category {category!r}; use one of {sorted(EXCHANGE_TYPES | STASH_TYPES)}")


# ---------------------------------------------------------------------------
# MCP tools
# ---------------------------------------------------------------------------

GUIDE = (Path(__file__).resolve().parents[1] / "BUILD_GUIDE.md").read_text(encoding="utf-8")

server = MCPServer(
    "pob",
    instructions=(
        "Drives a headless Path of Building (Path of Exile 2) instance. One build is loaded at a time; "
        "all edits apply to it and stats are recalculated after every change. Typical flow: pob_new_build "
        "(or pob_import_code / pob_load_build) -> pob_live_start so the user watches it in PoB -> skills, "
        "items, passives -> pob_get_summary. Use ninja_prices for item budgets (prices in divine orbs).\n\n"
        + GUIDE
    ),
)


MUTATING = {
    "new_build", "set_class", "set_level", "load_xml", "load_file", "alloc_nodes", "dealloc_nodes",
    "reset_tree", "add_skill_group", "remove_skill_group", "set_main_skill", "add_item", "remove_item",
    "set_config", "run_lua",
}
LIVE_REQUEST_FILE = "ai_live_request.txt"
live: dict[str, Any] = {"path": None, "seq": 0, "paused": 0}


def _live_push() -> None:
    """Save the build to the live file and ask the running PoB GUI to (re)load it."""
    path = live["path"]
    if not path:
        return
    bridge.call("save_file", {"path": str(path)})
    live["seq"] += 1
    (builds_dir() / LIVE_REQUEST_FILE).write_text(f"{path}\t{live['seq']}\n", encoding="utf-8")


def _call(cmd: str, **args: Any) -> Any:
    result = bridge.call(cmd, {k: v for k, v in args.items() if v is not None})
    if cmd in MUTATING and live["path"] and not live["paused"]:
        _live_push()
    return result


# Build lifecycle ---------------------------------------------------------------


@server.tool()
def pob_list_classes() -> Any:
    """List classes and their ascendancies."""
    return _call("list_classes")


@server.tool()
def pob_new_build(class_name: str | None = None, ascendancy: str | None = None, level: int | None = None) -> Any:
    """Start a fresh build, optionally choosing class, ascendancy and character level."""
    return _call("new_build", **{"class": class_name, "ascendancy": ascendancy, "level": level})


@server.tool()
def pob_set_class(class_name: str, ascendancy: str | None = None) -> Any:
    """Change class (resets tree if class differs) and/or ascendancy."""
    return _call("set_class", **{"class": class_name, "ascendancy": ascendancy})


@server.tool()
def pob_set_level(level: int) -> Any:
    """Set character level (1-100)."""
    return _call("set_level", level=level)


@server.tool()
def pob_import_code(code: str, name: str | None = None) -> Any:
    """Load a build from a PoB export code (the long base64 string)."""
    return _call("load_xml", xml=decode_share_code(code), name=name)


@server.tool()
def pob_export_code() -> str:
    """Export the current build as a PoB share code the user can paste into Import/Export."""
    return encode_share_code(_call("save_xml")["xml"])


@server.tool()
def pob_list_saved_builds() -> list[str]:
    """List build files in the user's Path of Building (PoE2) Builds folder."""
    if not builds_dir().exists():
        return []
    return sorted(str(p.relative_to(builds_dir())) for p in builds_dir().rglob("*.xml"))


@server.tool()
def pob_load_build(name: str) -> Any:
    """Load a build from the user's PoB Builds folder (name relative to it, with or without .xml)."""
    path = builds_dir() / (name if name.endswith(".xml") else f"{name}.xml")
    if not path.exists():
        raise BridgeError(f"{path} not found")
    return _call("load_file", path=str(path))


@server.tool()
def pob_save_to_builds(name: str, overwrite: bool = False) -> Any:
    """Save the current build into the user's PoB Builds folder so it shows up in Path of Building."""
    safe = re.sub(r'[<>:"/\\|?*]', "_", name).strip()
    path = builds_dir() / f"{safe}.xml"
    if path.exists() and not overwrite:
        raise BridgeError(f"{path} already exists; pass overwrite=true to replace it")
    builds_dir().mkdir(parents=True, exist_ok=True)
    return _call("save_file", path=str(path))


# Inspection --------------------------------------------------------------------


@server.tool()
def pob_get_summary() -> Any:
    """Class, level, tree overview, skills, equipped items and the main sidebar stats."""
    return _call("get_summary")


@server.tool()
def pob_get_stats(keys: list[str] | None = None, minion: bool = False) -> Any:
    """Get calculated stats. Without keys returns the sidebar stats; with keys returns those output fields
    (e.g. CombinedDPS, TotalDPS, Life, EnergyShield, TotalEHP, FireResist, Speed, CritChance)."""
    return _call("get_stats", keys=keys, minion=minion)


@server.tool()
def pob_list_stat_keys(filter: str | None = None) -> Any:
    """List available numeric output keys (optionally filtered by substring)."""
    return _call("list_stat_keys", filter=filter)


# Passive tree ------------------------------------------------------------------


@server.tool()
def pob_search_nodes(query: str, type: str | None = None, limit: int = 40, include_ascendancy: bool = False) -> Any:
    """Search passive nodes by name or stat text. type: Normal, Notable, Keystone, Socket.
    Results include pathDist and the path of node ids needed to reach each node."""
    return _call("search_nodes", query=query, type=type, limit=limit, include_ascendancy=include_ascendancy)


@server.tool()
def pob_get_node(node_id: int) -> Any:
    """Details for one passive node, including linked nodes."""
    return _call("get_node", id=node_id)


@server.tool()
def pob_alloc_nodes(node_ids: list[int]) -> Any:
    """Allocate nodes (and the shortest path to each). Ascendancy nodes work once the ascendancy is set."""
    return _call("alloc_nodes", ids=node_ids)


@server.tool()
def pob_dealloc_nodes(node_ids: list[int]) -> Any:
    """Deallocate nodes and anything that depended on them."""
    return _call("dealloc_nodes", ids=node_ids)


@server.tool()
def pob_reset_tree() -> Any:
    """Remove all allocated passives (keeps class/ascendancy)."""
    return _call("reset_tree")


@server.tool()
def pob_list_allocated() -> Any:
    """List allocated passive nodes."""
    return _call("list_allocated")


@server.tool()
def pob_node_power(
    stat: str = "CombinedDPS",
    max_distance: int = 4,
    limit: int = 25,
    sort: str = "perPoint",
    type: str | None = None,
    include_ascendancy: bool = False,
    extra_stats: list[str] | None = None,
) -> Any:
    """Rank reachable unallocated nodes by how much allocating their path improves `stat`
    (e.g. CombinedDPS, FullDPS, Life, EnergyShield, TotalEHP). sort: perPoint or total.
    extra_stats: other outputs whose change is reported per node (default Life, EnergyShield, Mana, Spirit)."""
    return _call("node_power", stat=stat, max_distance=max_distance, limit=limit, sort=sort, type=type,
                 include_ascendancy=include_ascendancy, extra_stats=extra_stats)


@server.tool()
def pob_prune_candidates(stat: str = "CombinedDPS", extra_stats: list[str] | None = None, limit: int = 30,
                         include_ascendancy: bool = False) -> Any:
    """Allocated passives that can be deallocated without disconnecting the tree (leaf nodes), sorted by the
    smallest loss of `stat`. Alternate start points from jewels (Split Personality) count as roots: after the
    two starts connect, the original start's path becomes removable here. Deallocate with pob_dealloc_nodes,
    re-check (new leaves appear), and spend the refunded points with pob_node_power."""
    return _call("prune_candidates", stat=stat, extra_stats=extra_stats, limit=limit,
                 include_ascendancy=include_ascendancy)


# Skills ------------------------------------------------------------------------


@server.tool()
def pob_search_gems(query: str = "", tag: str | None = None, support: bool | None = None, limit: int = 50) -> Any:
    """Search skill/support gems by name or tags (e.g. tag='cold', support=true)."""
    return _call("search_gems", query=query, tag=tag, support=support, limit=limit)


@server.tool()
def pob_list_skills() -> Any:
    """List socket groups and their gems."""
    return _call("list_skills")


@server.tool()
def pob_add_skill_group(gems: list[str], label: str | None = None, slot: str | None = None, main: bool = False) -> Any:
    """Add a skill group. Each gem is 'Name level/quality' e.g. ['Ice Strike 20/0', 'Martial Tempo 20/0'].
    The first gem is usually the active skill; set main=true to make it the main skill for DPS."""
    lines = [g if re.search(r"\d+/\d+", g) else f"{g} 20/0" for g in gems]
    lines = [l if re.search(r"\d+/\d+\s+\S+\s+\d+$", l) else f"{l}  1" for l in lines]
    return _call("add_skill_group", gems=lines, label=label, slot=slot, main=main)


@server.tool()
def pob_remove_skill_group(index: int) -> Any:
    """Remove a socket group by its 1-based index."""
    return _call("remove_skill_group", index=index)


@server.tool()
def pob_set_main_skill(index: int) -> Any:
    """Set which socket group (1-based index) is the main skill for DPS calculations."""
    return _call("set_main_skill", index=index)


# Items -------------------------------------------------------------------------


@server.tool()
def pob_add_item(raw: str, slot: str | None = None) -> Any:
    """Add and equip an item from PoB item text, e.g.
    'Rarity: RARE\\nStorm Grip\\nWrapped Quarterstaff\\nAdds 10 to 20 Physical Damage'.
    For uniques, get the text from pob_get_unique. Without slot it auto-equips into the first free valid slot."""
    return _call("add_item", raw=raw, slot=slot)


@server.tool()
def pob_list_jewel_sockets(limit: int = 20) -> Any:
    """Passive tree jewel sockets nearest to the current tree (node id, path distance, socketed jewel)."""
    return _call("list_jewel_sockets", limit=limit)


@server.tool()
def pob_socket_jewel(node_id: int, raw: str) -> Any:
    """Allocate a passive tree jewel socket (with its path) and socket a jewel from item text. Use for
    radius jewels and tree-pathing jewels such as Split Personality ('Can Allocate Passive Skills from the
    X's starting point'), From Nothing or Controlled Metamorphosis; after socketing, nodes near the new
    start point get short paths (check with pob_search_nodes / pob_node_power)."""
    return _call("socket_jewel", node_id=node_id, raw=raw)


@server.tool()
def pob_remove_item(item_id: int | None = None, slot: str | None = None) -> Any:
    """Delete an item by id, or whatever is equipped in a slot."""
    return _call("remove_item", itemId=item_id, slot=slot)


@server.tool()
def pob_list_items() -> Any:
    """List equipped items by slot."""
    return _call("list_items")


@server.tool()
def pob_get_item(item_id: int | None = None, slot: str | None = None) -> Any:
    """Get the full text of an item (by id or slot)."""
    return _call("get_item", itemId=item_id, slot=slot)


@server.tool()
def pob_list_slots() -> Any:
    """List equipment slot names."""
    return _call("list_slots")


@server.tool()
def pob_search_uniques(query: str = "", type: str | None = None, limit: int = 40, with_mods: bool = False) -> Any:
    """Search PoB's unique item database by name, base or type."""
    return _call("search_uniques", query=query, type=type, limit=limit, with_mods=with_mods)


@server.tool()
def pob_get_unique(name: str) -> Any:
    """Get a unique's item text, ready for pob_add_item."""
    return _call("get_unique", name=name)


@server.tool()
def pob_unique_scenarios(name: str) -> Any:
    """Everything that can vary on a unique: base variants (Runemastered/Runeforged), variants, ranged lines
    with their max roll, and the value range reachable by corruption (each line x0.78-1.22). Use it to
    evaluate best-roll and corrupted scenarios (e.g. Enezun's Charge 25% -> 30% corrupted)."""
    return _call("unique_scenarios", name=name)


@server.tool()
def pob_search_bases(query: str = "", type: str | None = None, limit: int = 40) -> Any:
    """Search item base types (for crafting rares)."""
    return _call("search_bases", query=query, type=type, limit=limit)


# Config ------------------------------------------------------------------------


@server.tool()
def pob_list_config(query: str = "", limit: int = 40) -> Any:
    """Search Configuration tab options (enemy type, charges, conditions...)."""
    return _call("list_config", query=query, limit=limit)


@server.tool()
def pob_set_config(values: dict[str, Any]) -> Any:
    """Set Configuration tab options by var name, e.g. {'enemyIsBoss': 'Pinnacle', 'conditionMoving': true}.
    Use null to clear an option."""
    return _call("set_config", values=values)


# Mechanics (see BUILD_GUIDE.md) ---------------------------------------------------------


@server.tool()
def pob_gem_info(name: str, level: int = 20) -> Any:
    """Full text of a skill or support gem at a level: description, skill types, weapon restrictions,
    and every stat line (what it consumes, forbids, converts, or conditions on)."""
    return _call("gem_info", name=name, level=level)


@server.tool()
def pob_find_mechanics(
    keywords: list[str],
    sources: list[str] | None = None,
    match_all: bool = False,
    include_small: bool = False,
    limit: int = 40,
) -> Any:
    """Find interactions for a mechanic across passive notables/keystones, all ascendancies, unique items
    and gems. sources: any of nodes, uniques, gems (default all). Results ranked by keywords matched; passive
    results include whether they are allocated and their path distance."""
    return _call("find_mechanics", keywords=keywords, sources=sources, match_all=match_all,
                 include_small=include_small, limit=limit)


@server.tool()
def pob_unsupported_mods() -> Any:
    """Modifiers on equipped items and allocated passives that PoB does not (fully) calculate.
    Their effect is NOT in the DPS/defence numbers; reason about them yourself."""
    return _call("unsupported_mods")


@server.tool()
def pob_config_impact(stats: list[str] | None = None, include_general: bool = False) -> Any:
    """Conditional mechanics: toggle each Configuration option relevant to this build and report how
    the stats change (default CombinedDPS, TotalEHP, Life). Use it to see which conditions the numbers
    depend on and decide realistic settings."""
    return _call("config_impact", stats=stats, include_general=include_general)


# Mechanics graph (ai/mechanics) ---------------------------------------------------------

import sqlite3
import sys as _sys

MECH_DB = CACHE_DIR / "mechanics.db"
ENTITIES_JSON = CACHE_DIR / "entities.json"
ROLES = ("generate", "consume", "sustain", "capacity", "payoff", "forbid", "convert", "scale", "mention")
GEAR_KINDS = ("notable", "keystone", "ascendancy", "unique", "skill", "support", "passive", "socket", "affix", "rune")


def _mech_db() -> sqlite3.Connection:
    data_mtime = max(p.stat().st_mtime for p in (SRC_DIR / "Data").rglob("*.lua"))
    if not MECH_DB.exists() or MECH_DB.stat().st_mtime < data_mtime:
        _rebuild_graph()
    con = sqlite3.connect(MECH_DB)
    con.row_factory = sqlite3.Row
    return con


def _rebuild_graph() -> dict:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    bridge.call("export_entities", {"path": str(ENTITIES_JSON)})
    _sys.path.insert(0, str(REPO / "ai" / "mechanics"))
    from build_graph import build  # noqa: E402
    return build(ENTITIES_JSON, MECH_DB)


def _entity_row(row: sqlite3.Row) -> dict[str, Any]:
    out = {"kind": row["kind"], "name": row["name"]}
    if row["kind"] in ("notable", "keystone", "ascendancy", "passive", "socket"):
        out["node_id"] = int(row["ref"])
    if row["grp"]:
        out["group"] = row["grp"]
    if row["level"]:
        out["level"] = row["level"]
    return out


def _who(con: sqlite3.Connection, mechanic: str, role: str, kinds: list[str] | None, exclude: str | None,
         limit: int) -> list[dict[str, Any]]:
    kinds = kinds or list(GEAR_KINDS)
    q = f"""SELECT e.*, l.text, l.parsed FROM edges g JOIN entities e ON e.id = g.entity_id
            LEFT JOIN lines l ON l.id = g.line_id
            WHERE g.mechanic = ? AND g.role = ? AND e.kind IN ({",".join("?" * len(kinds))})
            ORDER BY CASE e.kind WHEN 'keystone' THEN 0 WHEN 'ascendancy' THEN 1 WHEN 'unique' THEN 2
                     WHEN 'skill' THEN 3 WHEN 'support' THEN 4 WHEN 'notable' THEN 5 WHEN 'rune' THEN 6
                     WHEN 'affix' THEN 7 ELSE 8 END, e.name"""
    grouped: dict[tuple, dict[str, Any]] = {}
    for row in con.execute(q, (mechanic, role, *kinds)):
        if exclude and row["name"].lower() == exclude.lower():
            continue
        key = (row["kind"], row["name"], row["grp"])
        item = grouped.get(key)
        if not item:
            item = _entity_row(row)
            item["lines"] = []
            grouped[key] = item
        if row["text"] and row["text"] not in item["lines"]:
            item["lines"].append(row["text"] + ("" if row["parsed"] else "  [not calculated by PoB]"))
    return list(grouped.values())[:limit]


@server.tool()
def mech_list(filter: str | None = None) -> Any:
    """Mechanics in the interaction graph with how many entities have each role
    (generate, consume, sustain, capacity, payoff, forbid, convert, scale)."""
    con = _mech_db()
    rows = con.execute("SELECT mechanic, role, COUNT(DISTINCT entity_id) n FROM edges GROUP BY mechanic, role").fetchall()
    out: dict[str, dict[str, int]] = {}
    for r in rows:
        if filter and filter.lower() not in r["mechanic"].lower():
            continue
        out.setdefault(r["mechanic"], {})[r["role"]] = r["n"]
    return out


@server.tool()
def mech_who(mechanic: str, role: str, kinds: list[str] | None = None, limit: int = 60) -> Any:
    """Who has a given role for a mechanic, across the whole game data. role: generate, consume, sustain,
    capacity, payoff, forbid, convert, scale. kinds filter: notable, keystone, ascendancy, unique, skill,
    support, passive, affix (craftable rare/jewel/corrupted/desecrated mods, group shows allowed slots),
    rune (runes, soul cores, idols). Lines PoB does not calculate are marked."""
    if role not in ROLES:
        raise BridgeError(f"role must be one of {ROLES}")
    return _who(_mech_db(), mechanic, role, kinds, None, limit)


@server.tool()
def mech_entity(name: str) -> Any:
    """All mechanics an entity (gem, unique, passive/keystone/ascendancy node) touches, line by line."""
    con = _mech_db()
    rows = con.execute("SELECT * FROM entities WHERE lower(name) = lower(?) OR lower(name) LIKE lower(?)",
                       (name, f"{name},%")).fetchall()
    if not rows:
        rows = con.execute("SELECT * FROM entities WHERE name LIKE ? LIMIT 10", (f"%{name}%",)).fetchall()
    out = []
    for e in rows[:10]:
        item = _entity_row(e)
        if e["skill_types"] and e["skill_types"] != "[]":
            item["skillTypes"] = json.loads(e["skill_types"])
        lines = []
        for l in con.execute("SELECT * FROM lines WHERE entity_id = ?", (e["id"],)):
            roles = sorted({f"{g['mechanic']}:{g['role']}" for g in
                            con.execute("SELECT mechanic, role FROM edges WHERE line_id = ?", (l["id"],))})
            lines.append({"text": l["text"], "pobCalculates": bool(l["parsed"]), "mechanics": roles})
        item["lines"] = lines
        item["typeFacts"] = sorted({f"{g['mechanic']}:{g['role']}" for g in
                                    con.execute("SELECT mechanic, role FROM edges WHERE entity_id = ? AND line_id IS NULL",
                                                (e["id"],))})
        out.append(item)
    return out


@server.tool()
def mech_loops(skill: str, kinds: list[str] | None = None, limit_per_role: int = 25) -> Any:
    """Resource loops for a skill gem: every mechanic it consumes or requires, what it forbids, and for each
    consumed mechanic who generates it, who sustains it (chance not to consume), who raises its maximum and
    who pays off from it. Also lists what the skill itself generates (e.g. ailments, ground effects)."""
    con = _mech_db()
    ent = con.execute("SELECT * FROM entities WHERE lower(name) = lower(?) AND kind IN ('skill','support')",
                      (skill,)).fetchone()
    if not ent:
        raise BridgeError(f"skill gem not found: {skill}")
    own: dict[str, set[str]] = {}
    for g in con.execute("SELECT mechanic, role FROM edges WHERE entity_id = ?", (ent["id"],)):
        own.setdefault(g["mechanic"], set()).add(g["role"])
    families = {"Attack", "Area of Effect", "Critical Hit", "Strike", "Slam", "Melee", "Spell", "Duration",
                "Projectile", "Movement/Teleport", "Quarterstaff", "Bow", "Crossbow", "Mace", "Sword", "Spear",
                "Unarmed", "Channelling", "Cooldown", "Life", "Mana", "Energy Shield"}
    consumed = [m for m, r in own.items() if "consume" in r and m not in families]
    forbidden = [m for m, r in own.items() if "forbid" in r]
    generated = [m for m, r in own.items() if "generate" in r]
    loops = {}
    for mech in consumed:
        loops[mech] = {
            "skillCannotGenerateItself": mech in forbidden,
            "generators": _who(con, mech, "generate", kinds, skill, limit_per_role),
            "sustain": _who(con, mech, "sustain", kinds, skill, limit_per_role),
            "capacity": _who(con, mech, "capacity", kinds, skill, limit_per_role),
            "payoffs": _who(con, mech, "payoff", kinds, skill, limit_per_role),
        }
    feeds = {mech: _who(con, mech, "payoff", kinds, skill, limit_per_role) for mech in generated
             if mech not in families}
    return {
        "skill": ent["name"],
        "skillTypes": json.loads(ent["skill_types"] or "[]"),
        "selfRoles": {m: sorted(r) for m, r in own.items() if m not in families},
        "selfLines": [l["text"] for l in con.execute("SELECT text FROM lines WHERE entity_id = ?", (ent["id"],))],
        "consumes": consumed,
        "forbids": forbidden,
        "generates": generated,
        "loops": loops,
        "payoffsForWhatItGenerates": feeds,
    }


@server.tool()
def mech_search(query: str, kinds: list[str] | None = None, limit: int = 40) -> Any:
    """Full-text search over every line of every passive, unique and gem (SQLite FTS5 syntax:
    words, "exact phrase", OR, NOT, prefix*)."""
    con = _mech_db()
    kinds = kinds or list(GEAR_KINDS)
    q = f"""SELECT e.*, l.text, l.parsed FROM lines_fts f JOIN lines l ON l.id = f.rowid
            JOIN entities e ON e.id = l.entity_id
            WHERE lines_fts MATCH ? AND e.kind IN ({",".join("?" * len(kinds))}) ORDER BY rank LIMIT ?"""
    out = []
    for row in con.execute(q, (query, *kinds, limit)):
        item = _entity_row(row)
        item["line"] = row["text"]
        item["pobCalculates"] = bool(row["parsed"])
        out.append(item)
    return out


@server.tool()
def mech_rebuild() -> Any:
    """Rebuild the mechanics graph from the current PoB data (done automatically when PoB data changes)."""
    return _rebuild_graph()


# Live sync with the PoB GUI -------------------------------------------------------


@server.tool()
def pob_live_start(name: str) -> Any:
    """Start live mode: the current build is saved as <name>.xml in the PoB Builds folder and the running
    Path of Building window opens it. After that every change is saved and the window reloads automatically.
    Requires the user's PoB to be this fork (it polls the Builds folder for ai_live_request.txt)."""
    safe = re.sub(r'[<>:"/\\|?*]', "_", name).strip()
    builds_dir().mkdir(parents=True, exist_ok=True)
    live["path"] = builds_dir() / f"{safe}.xml"
    _live_push()
    return {"live": True, "path": str(live["path"])}


@server.tool()
def pob_live_stop() -> Any:
    """Stop live mode (the build file stays where it is)."""
    path, live["path"] = live["path"], None
    return {"live": False, "lastPath": str(path) if path else None}


@server.tool()
def pob_live_push() -> Any:
    """Force a save + reload in the PoB window (live mode must be on)."""
    if not live["path"]:
        raise BridgeError("live mode is off; call pob_live_start first")
    _live_push()
    return {"pushed": str(live["path"]), "seq": live["seq"]}


# Advanced ----------------------------------------------------------------------


@server.tool()
def pob_try_changes(lua: str, stats: list[str] | None = None) -> Any:
    """Apply a Lua snippet temporarily, report the stat changes, then restore the build exactly.
    Use for 'what if' comparisons (e.g. swapping a gem or an item)."""
    keys = stats or ["CombinedDPS", "Life", "EnergyShield", "TotalEHP"]
    snapshot = _call("save_xml")["xml"]
    before = _call("get_stats", keys=keys)
    live["paused"] += 1
    try:
        _call("run_lua", code=lua)
        after = _call("get_stats", keys=keys)
    finally:
        _call("load_xml", xml=snapshot)
        live["paused"] -= 1
    return {k: {"before": before.get(k), "after": after.get(k)} for k in keys}


@server.tool()
def pob_run_lua(code: str, recalc: bool = True) -> Any:
    """Run Lua inside PoB (globals: build, data, main, launch). The snippet's return value is returned.
    Escape hatch for anything the other tools do not cover."""
    return _call("run_lua", code=code, recalc=recalc)


# poe.ninja ---------------------------------------------------------------------


@server.tool()
def ninja_leagues() -> Any:
    """List PoE2 leagues tracked by poe.ninja."""
    return _ninja_leagues()


@server.tool()
def ninja_prices(
    category: str,
    search: str | None = None,
    max_divine: float | None = None,
    league: str | None = None,
    limit: int = 50,
) -> Any:
    """Prices from poe.ninja (PoE2) in divine orbs. Categories: UniqueWeapons, UniqueArmours, UniqueAccessories,
    UniqueJewels, UniqueFlasks, UniqueCharms, Currency, Runes, SoulCores, LineageSupportGems, UncutGems, Essences,
    Idols, Fragments, Ritual (omens), Delirium, Breach, Abyss, Expedition. League defaults to the current
    challenge league. Low-listing prices are unreliable."""
    items = ninja_overview(category, league)
    if search:
        s = search.lower()
        items = [i for i in items if s in (i.get("name") or "").lower() or s in (i.get("baseType") or "").lower()]
    if max_divine is not None:
        items = [i for i in items if i.get("divine") is not None and i["divine"] <= max_divine]
    items.sort(key=lambda i: i.get("divine") or 0, reverse=True)
    return items[:limit]


if __name__ == "__main__":
    server.run()
