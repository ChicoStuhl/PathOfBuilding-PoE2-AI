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
