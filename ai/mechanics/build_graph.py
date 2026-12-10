"""Build the mechanics interaction graph (SQLite) from PoB's data.

    ai/.venv/Scripts/python ai/mechanics/build_graph.py [entities.json] [out.db]

entities.json comes from the bridge command `export_entities` (pob_mcp.py runs it automatically
when the database is missing or older than the PoB data).
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from taxonomy import MECHANICS, classify_mods, classify_skill_types, classify_text  # noqa: E402

SCHEMA = """
DROP TABLE IF EXISTS entities;
DROP TABLE IF EXISTS lines;
DROP TABLE IF EXISTS edges;
DROP TABLE IF EXISTS lines_fts;
CREATE TABLE entities (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,          -- notable, keystone, passive, ascendancy, unique, skill, support, socket
    name TEXT NOT NULL,
    ref TEXT,                    -- passive node id, unique name, or gem name
    grp TEXT,                    -- ascendancy name, item type, or gem tags
    level INTEGER,
    skill_types TEXT,            -- JSON list (gems)
    weapon_types TEXT            -- JSON list (gems)
);
CREATE TABLE lines (
    id INTEGER PRIMARY KEY,
    entity_id INTEGER NOT NULL REFERENCES entities(id),
    text TEXT NOT NULL,
    parsed INTEGER NOT NULL      -- 1 if PoB fully understands the line (it is in PoB's numbers)
);
CREATE TABLE edges (
    entity_id INTEGER NOT NULL REFERENCES entities(id),
    line_id INTEGER,             -- NULL for facts from skill types
    mechanic TEXT NOT NULL,
    role TEXT NOT NULL,          -- generate consume sustain capacity payoff forbid convert scale mention
    source TEXT NOT NULL         -- text | mod | skilltype
);
CREATE INDEX edges_mech ON edges(mechanic, role);
CREATE INDEX edges_entity ON edges(entity_id);
CREATE INDEX entities_name ON entities(name);
CREATE VIRTUAL TABLE lines_fts USING fts5(text, content='lines', content_rowid='id');
"""


def build(entities_path: Path, db_path: Path) -> dict:
    entities = json.loads(entities_path.read_text(encoding="utf-8"))
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = db_path.with_suffix(".tmp")
    if tmp.exists():
        tmp.unlink()
    con = sqlite3.connect(tmp)
    con.executescript(SCHEMA)
    n_edges = 0
    for e in entities:
        cur = con.execute(
            "INSERT INTO entities(kind,name,ref,grp,level,skill_types,weapon_types) VALUES (?,?,?,?,?,?,?)",
            (e["kind"], e["name"], e.get("ref"), e.get("group"), e.get("level"),
             json.dumps(e.get("skillTypes") or []), json.dumps(e.get("weaponTypes") or [])),
        )
        eid = cur.lastrowid
        for st_pair in classify_skill_types(e.get("skillTypes") or []):
            con.execute("INSERT INTO edges VALUES (?,?,?,?,?)", (eid, None, st_pair[0], st_pair[1], "skilltype"))
            n_edges += 1
        for line in e.get("lines") or []:
            lid = con.execute("INSERT INTO lines(entity_id,text,parsed) VALUES (?,?,?)",
                              (eid, line["text"], 1 if line.get("parsed") else 0)).lastrowid
            pairs = {(m, r, "text") for m, r in classify_text(line["text"])}
            text_mechs = {m for m, r, _ in pairs if r != "mention"}
            for m, r in classify_mods(line.get("mods") or []):
                if m not in text_mechs:
                    pairs.add((m, r, "mod"))
            for m, r, src in pairs:
                con.execute("INSERT INTO edges VALUES (?,?,?,?,?)", (eid, lid, m, r, src))
                n_edges += 1
    con.execute("INSERT INTO lines_fts(lines_fts) VALUES ('rebuild')")
    con.commit()
    stats = {
        "entities": con.execute("SELECT COUNT(*) FROM entities").fetchone()[0],
        "lines": con.execute("SELECT COUNT(*) FROM lines").fetchone()[0],
        "edges": n_edges,
        "mechanics": len(MECHANICS),
    }
    con.close()
    if db_path.exists():
        db_path.unlink()
    tmp.rename(db_path)
    return stats


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else root / "cache" / "entities.json"
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else root / "cache" / "mechanics.db"
    print(build(src, out))
