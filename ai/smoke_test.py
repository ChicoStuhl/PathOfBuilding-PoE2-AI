"""Post-update smoke test for the PoB AI bridge.

    ai\\.venv\\Scripts\\python ai\\smoke_test.py

Checks that headless PoB starts, the fork's runtime patches still apply, the fork's calculations work,
every class/ascendancy loads, the mechanics graph rebuilds and the MCP server exposes its tools.
Exit code 0 = all good.
"""

from __future__ import annotations

import asyncio
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "mcp"))

import pob_mcp as m  # noqa: E402

TIMEOUT = 240
results: list[tuple[str, bool, str]] = []


def check(name: str, fn) -> None:
    box: dict = {}

    def run():
        try:
            box["detail"] = fn() or ""
            box["ok"] = True
        except Exception as e:  # noqa: BLE001
            box["ok"] = False
            box["detail"] = f"{type(e).__name__}: {e}"

    t = threading.Thread(target=run, daemon=True)
    start = time.time()
    t.start()
    t.join(TIMEOUT)
    if t.is_alive():
        box = {"ok": False, "detail": f"timed out after {TIMEOUT}s"}
        if m.bridge.proc:
            m.bridge.proc.kill()
            m.bridge.proc = None
    ok = box.get("ok", False)
    results.append((name, ok, str(box.get("detail", ""))))
    print(f"[{'OK' if ok else 'FAIL'}] {name} ({time.time() - start:.0f}s) {box.get('detail', '')}", flush=True)


def startup():
    r = m.bridge.call("ping", {})
    return f"PoB {r.get('version')}"


def patches():
    warnings = m.pob_run_lua("return AI_PATCH_WARNINGS", False) or []
    if warnings:
        raise AssertionError("runtime patches did not apply: " + "; ".join(warnings) +
                             " -> review src/Modules/AIPatches.lua against the new data")
    return "no warnings"


def bitter_dead():
    m.pob_new_build("Witch", None, 90)
    m.pob_add_skill_group(["Bitter Dead 20/20"], main=True)
    m.pob_set_config({"customMods": "+500 to maximum Runic Ward"})
    m.pob_run_lua('local g=build.skillsTab.socketGroupList[build.mainSocketGroup] '
                  'g.gemList[1].statSet={BitterDeadPlayer=3} return true')
    s = m.pob_get_stats(["TotalDPS", "CorpsesConsumedPerUse"])
    if not s.get("CorpsesConsumedPerUse") or s["CorpsesConsumedPerUse"] < 2:
        raise AssertionError(f"corpses per use not calculated: {s}")
    node = m.pob_search_nodes("Meat Recycling", type="Notable", limit=1)
    if node:
        m.pob_alloc_nodes([node[0]["id"]])
        c = m.pob_get_stats(["CorpseNotDestroyedChance"]).get("CorpseNotDestroyedChance", 0)
        if not c:
            raise AssertionError("'chance to not destroy Corpses' is no longer parsed")
    return f"{s['CorpsesConsumedPerUse']} corpses/use, DPS {s['TotalDPS']:.0f}"


def classes():
    n = 0
    for cls in m.pob_list_classes():
        for asc in cls["ascendancies"] or [None]:
            m.pob_new_build(cls["name"], asc, 90)
            n += 1
    return f"{n} class/ascendancy combinations load"


def tools_on_build():
    m.pob_new_build("Monk", None, 90)
    m.pob_add_skill_group(["Ice Strike"], main=True)
    m.pob_add_item("Rarity: RARE\nTest\nWrapped Quarterstaff\nAdds 20 to 40 Physical Damage")
    p = m.pob_node_power(limit=3, max_distance=3)
    m.pob_alloc_nodes([p["nodes"][0]["id"]])
    code = m.pob_export_code()
    m.pob_import_code(code)
    m.pob_prune_candidates(limit=3)
    m.pob_config_impact()
    return "skills, items, tree, node power, export/import, prune, config impact"


def graph():
    s = m.mech_rebuild()
    loops = m.mech_loops("Flicker Strike")
    if "Power Charge" not in loops["consumes"]:
        raise AssertionError("mechanics graph lost Flicker Strike -> Power Charge")
    return f"{s['entities']} entities, {s['edges']} edges"


def mcp_server():
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def go():
        p = StdioServerParameters(command=sys.executable, args=[str(ROOT / "mcp" / "pob_mcp.py")])
        async with stdio_client(p) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                return len((await s.list_tools()).tools)

    n = asyncio.run(go())
    if n < 50:
        raise AssertionError(f"only {n} tools exposed")
    return f"{n} tools"


if __name__ == "__main__":
    check("headless PoB starts", startup)
    check("fork runtime patches apply", patches)
    check("Bitter Dead corpse calculation", bitter_dead)
    check("all classes and ascendancies load", classes)
    check("core tools on a build", tools_on_build)
    check("mechanics graph rebuild", graph)
    m.bridge.close()
    check("MCP server", mcp_server)
    failed = [r for r in results if not r[1]]
    print()
    print("ALL CHECKS PASSED" if not failed else f"{len(failed)} CHECK(S) FAILED: " + ", ".join(r[0] for r in failed))
    sys.exit(1 if failed else 0)
