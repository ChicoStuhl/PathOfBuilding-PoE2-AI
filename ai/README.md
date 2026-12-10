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

## Updating after a game patch

The official PoB PoE2 repository (`upstream`, branch `dev`) publishes new game data after each patch.
One command merges it into this fork and verifies everything still works:

    ai\update.bat              (or: ai\.venv\Scripts\python ai\update.py)
    ai\update.bat --check      only show what is new upstream
    ai\update.bat --push       also push the branch when everything passes

What it does: adds the `upstream` remote if missing, fetches `dev`, lists the new commits and the changed
data files, merges into the current branch, deletes the mechanics graph cache (it rebuilds from the new
data), and runs `ai/smoke_test.py`. Then restart the PoB window.

Why it merges cleanly: fork changes never edit generated files (`src/Data/**`, `src/Export/**`,
`src/TreeData/**`). Data fixes live in `src/Modules/AIPatches.lua` and are applied at load time; the rest
are small hooks in hand-written modules. If a patch's target changes in the new data, the patch is
skipped and the smoke test reports it ("fork runtime patches apply") instead of breaking PoB.

If the merge stops with conflicts, the script lists them and leaves the merge in progress: resolve them
(fork hooks: keep both sides), `git add -A && git commit --no-edit`, run the smoke test.
`git merge --abort` cancels the update.

Rule for future fork changes: put data fixes in `AIPatches.lua`, never in generated files.
