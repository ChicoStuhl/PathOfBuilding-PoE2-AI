# PoB AI bridge

Lets Claude (via MCP) drive Path of Building PoE2 headless: create/edit builds, read calculated stats,
rank passive nodes, and look up poe.ninja prices. Builds are saved to the normal PoB Builds folder.

- `host/pobhost.c` – tiny native host that runs Lua on PoB's own `runtime/lua51.dll` (LuaJIT).
  Build with `host\build.bat` (needs Visual Studio C++ tools) → `bin/pobhost.exe`.
- `lua/bridge.lua` – loads PoB through `src/HeadlessWrapper.lua` and serves JSON-line commands.
- `mcp/pob_mcp.py` – MCP server (Python, `mcp` 2.x) exposing the `pob_*` and `ninja_*` tools.

Setup:

    python -m venv ai\.venv
    ai\.venv\Scripts\pip install "mcp>=2"
    ai\host\build.bat

The server is registered in `.mcp.json` at the repo root. Bridge stderr is logged to `ai/bin/bridge.log`.
Set `POB_BUILDS_DIR` to override where builds are saved.

## Live mode (watch the AI edit in the PoB window)

1. Run this fork's GUI: `runtime\Path{space}of{space}Building-PoE2.exe` (dev mode, builds live in `src/Builds`).
   On start it writes its builds folder to `ai/cache/gui_buildpath.txt` so the MCP server saves to the same place.
2. Ask Claude to call `pob_live_start("<name>")`. Every change is saved and the window reloads it
   (`src/Modules/AILiveSync.lua` polls `<builds>/ai_live_request.txt` every 0.5 s).
3. If you have unsaved edits in the window, the reload is skipped and a toast is shown.

## Mechanics interaction graph

`mechanics/` builds `cache/mechanics.db` (SQLite) from PoB's own data: every passive (incl. all
ascendancies and keystones), unique and gem, each text line, and (mechanic, role) edges such as
`Power Charge:generate`, `Corpse:sustain`, `Combo:payoff`. Roles come from PoB's mod parser when it
understands a line and from `mechanics/taxonomy.py` (verb-nearest-to-mention rules) otherwise.

- Rebuilt automatically when `src/Data` changes, or with the `mech_rebuild` tool /
  `ai\.venv\Scripts\python ai\mechanics\build_graph.py` (needs `cache/entities.json` from the bridge).
- MCP tools: `mech_loops`, `mech_who`, `mech_entity`, `mech_search`, `mech_list`, `mech_rebuild`.
- To teach it a new mechanic, add it to `MECHANICS` in `taxonomy.py` and rebuild.
