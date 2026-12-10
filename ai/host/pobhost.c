/*
 * pobhost: minimal LuaJIT host that loads Path of Building's own runtime/lua51.dll
 * so the bundled native modules (lua-utf8, lzip, lcurl, socket) are ABI-compatible.
 *
 * Usage: pobhost.exe <runtimeDir> <script.lua> [args...]
 * The script receives its arguments in the global table `arg` (arg[0] = script).
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct lua_State lua_State;
#define LUA_GLOBALSINDEX (-10002)

typedef lua_State *(*fn_newstate)(void);
typedef void (*fn_openlibs)(lua_State *);
typedef int (*fn_loadfile)(lua_State *, const char *);
typedef int (*fn_pcall)(lua_State *, int, int, int);
typedef const char *(*fn_tolstring)(lua_State *, int, size_t *);
typedef void (*fn_createtable)(lua_State *, int, int);
typedef void (*fn_pushstring)(lua_State *, const char *);
typedef void (*fn_rawseti)(lua_State *, int, int);
typedef void (*fn_setfield)(lua_State *, int, const char *);
typedef void (*fn_close)(lua_State *);

#define LOAD(var, type, name)                                              \
    type var = (type)GetProcAddress(lib, name);                            \
    if (!var) { fprintf(stderr, "pobhost: missing symbol %s\n", name); return 1; }

int main(int argc, char **argv)
{
    if (argc < 3) {
        fprintf(stderr, "usage: pobhost <runtimeDir> <script.lua> [args...]\n");
        return 2;
    }
    const char *runtimeDir = argv[1];

    /* Let lua51.dll and the C modules find their dependencies in the runtime folder. */
    SetDllDirectoryA(runtimeDir);

    char dllPath[MAX_PATH * 2];
    snprintf(dllPath, sizeof(dllPath), "%s\\lua51.dll", runtimeDir);
    HMODULE lib = LoadLibraryA(dllPath);
    if (!lib) {
        fprintf(stderr, "pobhost: could not load %s (error %lu)\n", dllPath, GetLastError());
        return 1;
    }

    LOAD(newstate, fn_newstate, "luaL_newstate");
    LOAD(openlibs, fn_openlibs, "luaL_openlibs");
    LOAD(loadfile, fn_loadfile, "luaL_loadfile");
    LOAD(pcall, fn_pcall, "lua_pcall");
    LOAD(tolstring, fn_tolstring, "lua_tolstring");
    LOAD(createtable, fn_createtable, "lua_createtable");
    LOAD(pushstring, fn_pushstring, "lua_pushstring");
    LOAD(rawseti, fn_rawseti, "lua_rawseti");
    LOAD(setfield, fn_setfield, "lua_setfield");
    LOAD(closestate, fn_close, "lua_close");

    lua_State *L = newstate();
    if (!L) {
        fprintf(stderr, "pobhost: luaL_newstate failed\n");
        return 1;
    }
    openlibs(L);

    /* arg table */
    createtable(L, argc, 0);
    for (int i = 2; i < argc; i++) {
        pushstring(L, argv[i]);
        rawseti(L, -2, i - 2);
    }
    setfield(L, LUA_GLOBALSINDEX, "arg");

    pushstring(L, runtimeDir);
    setfield(L, LUA_GLOBALSINDEX, "POBHOST_RUNTIME");

    int status = loadfile(L, argv[2]);
    if (status == 0) {
        status = pcall(L, 0, 0, 0);
    }
    if (status != 0) {
        const char *msg = tolstring(L, -1, NULL);
        fprintf(stderr, "pobhost: %s\n", msg ? msg : "(error object is not a string)");
    }
    closestate(L);
    return status == 0 ? 0 : 1;
}
