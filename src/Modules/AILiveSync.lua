-- Path of Building
--
-- Module: AI Live Sync
-- Lets the AI bridge (ai/mcp/pob_mcp.py) open or reload a build in the running GUI.
-- The bridge writes "<build path>\t<sequence>" to <build folder>/ai_live_request.txt after saving;
-- this module polls for that file, consumes it, and opens/reloads the build.
--
local t_insert = table.insert

local REQUEST_FILE = "ai_live_request.txt"
local POLL_MS = 500

local AILiveSync = { lastPoll = 0 }

local function normPath(path)
	return (path or ""):gsub("\\", "/"):lower()
end

local function readRequest(path)
	local file = io.open(path, "r")
	if not file then
		return nil
	end
	local text = file:read("*a")
	file:close()
	os.remove(path)
	text = text:gsub("^\239\187\191", "") -- tolerate a UTF-8 BOM (PowerShell's Set-Content adds one)
	local buildPath = text:match("^([^\t\r\n]+)")
	return buildPath
end

function AILiveSync:OnFrame(main)
	if AI_BRIDGE_HEADLESS or not main.buildPath then
		return
	end

	-- Tell the bridge which folder this window uses for builds (dev mode uses src/Builds)
	if not self.announced then
		self.announced = true
		local cacheDir = GetScriptPath() .. "/../ai/cache"
		MakeDir(cacheDir)
		local file = io.open(cacheDir .. "/gui_buildpath.txt", "w")
		if file then
			file:write(main.buildPath)
			file:close()
		end
	end

	local build = main.modes and main.modes["BUILD"]

	-- Restore the tab the user was on after a reload
	if self.restoreViewMode and main.mode == "BUILD" and not main.newMode and build then
		build.viewMode = self.restoreViewMode
		self.restoreViewMode = nil
	end

	local now = GetTime()
	if now - self.lastPoll < POLL_MS then
		return
	end
	self.lastPoll = now

	local buildPath = readRequest(main.buildPath .. REQUEST_FILE)
	if not buildPath then
		return
	end

	local buildName = buildPath:match("([^/\\]+)%.xml$") or "AI build"
	local isCurrent = main.mode == "BUILD" and build and build.dbFileName and normPath(build.dbFileName) == normPath(buildPath)

	if main.mode == "BUILD" and build and build.unsaved then
		t_insert(main.toastMessages, "AI updated '" .. buildName .. "'\nNot reloaded: you have unsaved changes.\nSave or discard them, then reopen the build.")
		return
	end

	if isCurrent then
		self.restoreViewMode = build.viewMode
	end
	if build and main.mode == "BUILD" then
		-- Dev mode autosaves the open build on Shutdown; that would overwrite the file the AI just wrote
		-- (or, when switching builds, save an unchanged build for nothing).
		build.abortSave = true
	end
	main:SetMode("BUILD", buildPath, buildName)
end

return AILiveSync
