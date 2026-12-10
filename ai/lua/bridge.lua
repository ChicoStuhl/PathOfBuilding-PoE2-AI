-- PoB AI bridge
-- Runs Path of Building headless and serves JSON-line commands on stdin/stdout.
-- Launched by ai/mcp/pob_mcp.py through ai/bin/pobhost.exe with the working directory set to src/.
--
-- Request:  {"id": 1, "cmd": "get_stats", "args": {...}}
-- Response: {"id": 1, "ok": true, "result": ...} or {"id": 1, "ok": false, "error": "..."}

local runtime = POBHOST_RUNTIME or "../runtime"
package.path = "../runtime/lua/?.lua;../runtime/lua/?/init.lua;" .. package.path
package.cpath = runtime .. "/?.dll;" .. package.cpath

AI_BRIDGE_HEADLESS = true

-- Keep the real stdout for the protocol; everything PoB prints goes to stderr.
local protocolOut = io.stdout
io.output(io.stderr)
print = function(...)
	local parts = { }
	for i = 1, select("#", ...) do
		parts[i] = tostring((select(i, ...)))
	end
	io.stderr:write(table.concat(parts, "\t"), "\n")
end

dofile("HeadlessWrapper.lua")
-- HeadlessWrapper's ConPrintf uses print, which now goes to stderr.

local json = require("dkjson")

local function recalc()
	build.buildFlag = true
	runCallback("OnFrame")
end

local function takePrompt()
	local msg = __mainObject__.promptMsg
	if msg then
		__mainObject__.promptMsg = nil
		return (msg:gsub("%^x%x%x%x%x%x%x", ""):gsub("%^%d", ""))
	end
end

local function lower(s)
	return (s or ""):lower()
end

local function isNumber(v)
	return type(v) == "number" and v == v and v ~= math.huge and v ~= -math.huge
end

---------------------------------------------------------------------------
-- Helpers
---------------------------------------------------------------------------

local function findClass(name)
	local tree = build.spec.tree
	for id, class in pairs(tree.classes) do
		if lower(class.name) == lower(name) then
			return id, class
		end
	end
end

local function findAscendancy(class, name)
	for id, asc in pairs(class.classes) do
		if id ~= 0 and lower(asc.name) == lower(name) then
			return id, asc
		end
	end
end

local function nodeInfo(node, withPath)
	local info = {
		id = node.id,
		name = node.dn,
		type = node.type,
		stats = node.sd,
		allocated = node.alloc and true or false,
		ascendancy = node.ascendancyName,
	}
	if withPath then
		info.pathDist = node.pathDist
		if node.path and not node.alloc then
			local ids = { }
			for _, p in ipairs(node.path) do
				table.insert(ids, p.id)
			end
			info.path = ids
		end
	end
	return info
end

local function statValue(output, statData)
	local v = output[statData.stat]
	if type(v) == "table" and statData.childStat then
		v = v[statData.childStat]
	end
	return v
end

local function collectStats(output, keys)
	local stats = { }
	if keys and #keys > 0 then
		for _, k in ipairs(keys) do
			local v = output[k]
			if isNumber(v) or type(v) == "string" or type(v) == "boolean" then
				stats[k] = v
			end
		end
		return stats
	end
	for _, statData in ipairs(build.displayStats) do
		if statData.stat and not statData.childStat then
			local v = statValue(output, statData)
			if isNumber(v) and v ~= 0 then
				stats[statData.stat] = v
			end
		end
	end
	return stats
end

local function equippedItems()
	local list = { }
	local itemsTab = build.itemsTab
	for _, slot in ipairs(itemsTab.orderedSlots) do
		local id = slot.selItemId
		if id and id ~= 0 and itemsTab.items[id] then
			local item = itemsTab.items[id]
			table.insert(list, {
				slot = slot.slotName,
				itemId = id,
				name = item.name,
				base = item.baseName,
				rarity = item.rarity,
			})
		end
	end
	return list
end

local function socketGroups()
	local list = { }
	for index, group in ipairs(build.skillsTab.socketGroupList) do
		local gems = { }
		for _, gem in ipairs(group.gemList) do
			table.insert(gems, {
				name = gem.nameSpec,
				level = gem.level,
				quality = gem.quality,
				enabled = gem.enabled,
				support = gem.gemData and gem.gemData.grantedEffect and gem.gemData.grantedEffect.support or nil,
				valid = gem.gemData ~= nil,
			})
		end
		table.insert(list, {
			index = index,
			label = group.displayLabel or group.label,
			slot = group.slot,
			enabled = group.enabled,
			main = index == build.mainSocketGroup,
			gems = gems,
		})
	end
	return list
end

local function treeSummary()
	local spec = build.spec
	local used, ascUsed = spec:CountAllocNodes()
	local notables, keystones = { }, { }
	for _, node in pairs(spec.allocNodes) do
		if node.type == "Notable" then
			table.insert(notables, node.dn)
		elseif node.type == "Keystone" then
			table.insert(keystones, node.dn)
		end
	end
	table.sort(notables)
	table.sort(keystones)
	return {
		class = spec.curClassName,
		ascendancy = spec.curAscendClassName,
		pointsUsed = used,
		ascendancyPointsUsed = ascUsed,
		notables = notables,
		keystones = keystones,
	}
end

---------------------------------------------------------------------------
-- Commands
---------------------------------------------------------------------------

local commands = { }

function commands.ping()
	return { pong = true, version = launch and launch.versionNumber }
end

function commands.new_build(args)
	newBuild()
	if args.class then
		local classId, class = findClass(args.class)
		if not classId then
			error("unknown class: " .. tostring(args.class))
		end
		build.spec:SelectClass(classId)
		if args.ascendancy then
			local ascId = findAscendancy(class, args.ascendancy)
			if not ascId then
				error("unknown ascendancy for " .. class.name .. ": " .. tostring(args.ascendancy))
			end
			build.spec:SelectAscendClass(ascId)
		end
	end
	if args.level then
		build.characterLevel = math.max(1, math.min(100, tonumber(args.level)))
		build.characterLevelAutoMode = false
	end
	recalc()
	return treeSummary()
end

function commands.list_classes()
	local list = { }
	for _, class in pairs(build.spec.tree.classes) do
		local ascs = { }
		for id, asc in pairs(class.classes) do
			if id ~= 0 then
				table.insert(ascs, asc.name)
			end
		end
		table.sort(ascs)
		table.insert(list, { name = class.name, ascendancies = ascs })
	end
	table.sort(list, function(a, b) return a.name < b.name end)
	return list
end

function commands.set_class(args)
	local classId, class = findClass(args.class)
	if not classId then
		error("unknown class: " .. tostring(args.class))
	end
	if build.spec.curClassId ~= classId then
		build.spec:SelectClass(classId)
	end
	if args.ascendancy then
		local ascId = findAscendancy(class, args.ascendancy)
		if not ascId then
			error("unknown ascendancy for " .. class.name .. ": " .. tostring(args.ascendancy))
		end
		build.spec:SelectAscendClass(ascId)
	end
	recalc()
	return treeSummary()
end

function commands.set_level(args)
	build.characterLevel = math.max(1, math.min(100, tonumber(args.level)))
	build.characterLevelAutoMode = false
	recalc()
	return { level = build.characterLevel }
end

function commands.load_xml(args)
	loadBuildFromXML(args.xml, args.name)
	recalc()
	return commands.get_summary({})
end

function commands.save_xml()
	return { xml = build:SaveDB("ai-bridge") }
end

function commands.load_file(args)
	local f = assert(io.open(args.path, "rb"))
	local xml = f:read("*a")
	f:close()
	return commands.load_xml({ xml = xml, name = args.name or args.path:match("([^/\\]+)%.xml$") })
end

function commands.save_file(args)
	local xml = build:SaveDB(args.path)
	local f = assert(io.open(args.path, "wb"))
	f:write(xml)
	f:close()
	return { path = args.path, bytes = #xml }
end

function commands.get_summary()
	local output = build.calcsTab.mainOutput
	local mainSkill = build.calcsTab.mainEnv and build.calcsTab.mainEnv.player.mainSkill
	return {
		level = build.characterLevel,
		tree = treeSummary(),
		mainSkill = mainSkill and mainSkill.activeEffect and mainSkill.activeEffect.grantedEffect.name or nil,
		skills = socketGroups(),
		items = equippedItems(),
		stats = collectStats(output),
	}
end

function commands.get_stats(args)
	local output = build.calcsTab.mainOutput
	if args.minion then
		output = output.Minion or { }
	end
	return collectStats(output, args.keys)
end

function commands.list_stat_keys(args)
	local keys = { }
	local filter = lower(args.filter)
	for k, v in pairs(build.calcsTab.mainOutput) do
		if (isNumber(v) or type(v) == "boolean") and (filter == "" or lower(k):find(filter, 1, true)) then
			table.insert(keys, k)
		end
	end
	table.sort(keys)
	return keys
end

-- Passive tree ---------------------------------------------------------------

function commands.search_nodes(args)
	local q = lower(args.query)
	local wantType = args.type and lower(args.type)
	local limit = args.limit or 40
	local results = { }
	for _, node in pairs(build.spec.nodes) do
		if node.dn and (not wantType or lower(node.type) == wantType) then
			local match = q == "" or lower(node.dn):find(q, 1, true)
			if not match and args.search_stats ~= false and node.sd then
				for _, line in ipairs(node.sd) do
					if lower(line):find(q, 1, true) then
						match = true
						break
					end
				end
			end
			if match and (args.include_ascendancy or not node.ascendancyName or node.ascendancyName == build.spec.curAscendClassName) then
				table.insert(results, nodeInfo(node, true))
			end
		end
	end
	table.sort(results, function(a, b)
		return (a.pathDist or 1000) < (b.pathDist or 1000)
	end)
	while #results > limit do
		table.remove(results)
	end
	return results
end

function commands.get_node(args)
	local node = build.spec.nodes[tonumber(args.id)]
	if not node then
		error("no node with id " .. tostring(args.id))
	end
	local info = nodeInfo(node, true)
	local linked = { }
	for _, other in ipairs(node.linked or { }) do
		table.insert(linked, { id = other.id, name = other.dn, type = other.type, allocated = other.alloc and true or false })
	end
	info.linked = linked
	return info
end

function commands.alloc_nodes(args)
	local done, failed = { }, { }
	for _, id in ipairs(args.ids) do
		local node = build.spec.nodes[tonumber(id)]
		if node and not node.alloc then
			build.spec:AllocNode(node)
		end
		if node and node.alloc then
			table.insert(done, id)
		else
			table.insert(failed, id)
		end
	end
	build.spec:AddUndoState()
	recalc()
	local used = build.spec:CountAllocNodes()
	return { allocated = done, failed = failed, pointsUsed = used }
end

function commands.dealloc_nodes(args)
	for _, id in ipairs(args.ids) do
		local node = build.spec.nodes[tonumber(id)]
		if node and node.alloc then
			build.spec:DeallocNode(node)
		end
	end
	build.spec:AddUndoState()
	recalc()
	return treeSummary()
end

function commands.reset_tree()
	build.spec:ResetNodes()
	build.spec:BuildAllDependsAndPaths()
	build.spec:AddUndoState()
	recalc()
	return treeSummary()
end

function commands.list_allocated()
	local list = { }
	for _, node in pairs(build.spec.allocNodes) do
		table.insert(list, { id = node.id, name = node.dn, type = node.type })
	end
	table.sort(list, function(a, b) return a.id < b.id end)
	return list
end

-- Rank unallocated nodes by how much they improve a stat, optionally per point spent.
function commands.node_power(args)
	local stat = args.stat or "CombinedDPS"
	local maxDist = args.max_distance or 4
	local limit = args.limit or 25
	local useFullDPS = stat == "FullDPS"
	local calcFunc, calcBase = build.calcsTab:GetMiscCalculator()
	local skipEHP = not (stat:find("EHP") or stat:find("MaxHit"))
	local base = calcBase[stat] or 0
	local extra = args.extra_stats or { "Life", "EnergyShield", "Mana", "Spirit" }
	local results = { }
	for _, node in pairs(build.spec.nodes) do
		if not node.alloc and node.path and node.modKey and node.modKey ~= "" and (node.pathDist or 1000) <= maxDist
			and (not node.ascendancyName or (args.include_ascendancy and node.ascendancyName == build.spec.curAscendClassName))
			and (not args.type or lower(node.type) == lower(args.type)) then
			local pathNodes = { }
			for _, p in ipairs(node.path) do
				pathNodes[p] = true
			end
			local out = calcFunc({ addNodes = pathNodes }, useFullDPS, nil, skipEHP)
			local value = out[stat] or 0
			local delta = value - base
			local points = #node.path
			local entry = nodeInfo(node, true)
			entry.delta = delta
			entry.deltaPercent = base ~= 0 and delta / base * 100 or nil
			entry.points = points
			entry.perPoint = delta / math.max(points, 1)
			local extras = { }
			for _, k in ipairs(extra) do
				local d = (out[k] or 0) - (calcBase[k] or 0)
				if isNumber(d) and d ~= 0 then
					extras[k] = d
				end
			end
			entry.otherDeltas = extras
			table.insert(results, entry)
		end
	end
	local sortKey = args.sort == "total" and "delta" or "perPoint"
	table.sort(results, function(a, b) return a[sortKey] > b[sortKey] end)
	while #results > limit do
		table.remove(results)
	end
	return { stat = stat, base = base, nodes = results }
end

-- Skills -----------------------------------------------------------------------

function commands.search_gems(args)
	local q = lower(args.query)
	local tag = args.tag and lower(args.tag)
	local results = { }
	for _, gem in pairs(data.gems) do
		local match = q == "" or lower(gem.name):find(q, 1, true) or lower(gem.tagString):find(q, 1, true)
		if match and tag then
			match = gem.tags and gem.tags[tag]
		end
		local isSupport = gem.grantedEffect and gem.grantedEffect.support or false
		if match and (args.support == nil or args.support == isSupport) then
			table.insert(results, {
				name = gem.name,
				type = gem.gemType,
				tags = gem.tagString,
				support = isSupport,
				tier = gem.Tier,
				reqStr = gem.reqStr, reqDex = gem.reqDex, reqInt = gem.reqInt,
			})
		end
	end
	table.sort(results, function(a, b) return a.name < b.name end)
	local limit = args.limit or 50
	while #results > limit do
		table.remove(results)
	end
	return results
end

function commands.list_skills()
	return socketGroups()
end

-- gems: list of "Name level/quality" or {name=, level=, quality=}
function commands.add_skill_group(args)
	local lines = { }
	if args.label then
		table.insert(lines, "Label: " .. args.label)
	end
	if args.slot then
		table.insert(lines, "Slot: " .. args.slot)
	end
	for _, gem in ipairs(args.gems) do
		if type(gem) == "table" then
			table.insert(lines, string.format("%s %d/%d  1", gem.name, gem.level or 20, gem.quality or 0))
		else
			table.insert(lines, gem)
		end
	end
	build.skillsTab:PasteSocketGroup(table.concat(lines, "\n"))
	local index = #build.skillsTab.socketGroupList
	if args.main then
		build.mainSocketGroup = index
	end
	recalc()
	return { index = index, group = socketGroups()[index] }
end

function commands.remove_skill_group(args)
	local list = build.skillsTab.socketGroupList
	local index = tonumber(args.index)
	if not list[index] then
		error("no socket group " .. tostring(args.index))
	end
	table.remove(list, index)
	if build.mainSocketGroup > #list then
		build.mainSocketGroup = math.max(#list, 1)
	end
	build.skillsTab:AddUndoState()
	recalc()
	return socketGroups()
end

function commands.set_main_skill(args)
	local index = tonumber(args.index)
	if not build.skillsTab.socketGroupList[index] then
		error("no socket group " .. tostring(args.index))
	end
	build.mainSocketGroup = index
	recalc()
	return commands.get_summary()
end

-- Items ------------------------------------------------------------------------

function commands.add_item(args)
	local itemsTab = build.itemsTab
	itemsTab:CreateDisplayItemFromRaw(args.raw)
	local item = itemsTab.displayItem
	if not item then
		error("could not parse item text")
	end
	if args.slot then
		itemsTab:AddDisplayItem(true)
		local slot = itemsTab.slots[args.slot]
		if not slot then
			error("unknown slot: " .. args.slot)
		end
		slot:SetSelItemId(item.id)
		itemsTab:PopulateSlots()
	else
		itemsTab:AddDisplayItem()
	end
	recalc()
	local equippedIn
	for _, slot in ipairs(itemsTab.orderedSlots) do
		if slot.selItemId == item.id then
			equippedIn = slot.slotName
		end
	end
	return { itemId = item.id, name = item.name, base = item.baseName, equippedIn = equippedIn }
end

function commands.remove_item(args)
	local itemsTab = build.itemsTab
	local item = itemsTab.items[tonumber(args.itemId)]
	if not item and args.slot then
		local slot = itemsTab.slots[args.slot]
		item = slot and itemsTab.items[slot.selItemId]
	end
	if not item then
		error("item not found")
	end
	itemsTab:DeleteItem(item)
	recalc()
	return equippedItems()
end

function commands.list_items()
	return equippedItems()
end

function commands.get_item(args)
	local itemsTab = build.itemsTab
	local item = itemsTab.items[tonumber(args.itemId)]
	if not item and args.slot then
		local slot = itemsTab.slots[args.slot]
		item = slot and itemsTab.items[slot.selItemId]
	end
	if not item then
		error("item not found")
	end
	return { itemId = item.id, raw = item:BuildRaw() }
end

function commands.list_slots()
	local list = { }
	for _, slot in ipairs(build.itemsTab.orderedSlots) do
		if not slot.nodeId then
			table.insert(list, slot.slotName)
		end
	end
	return list
end

function commands.search_uniques(args)
	local q = lower(args.query)
	local results = { }
	for name, item in pairs(main.uniqueDB.list) do
		local match = q == "" or lower(name):find(q, 1, true) or lower(item.baseName):find(q, 1, true) or lower(item.type):find(q, 1, true)
		if match and (not args.type or lower(item.type) == lower(args.type)) then
			local entry = { name = name, base = item.baseName, type = item.type, levelReq = item.requirements and item.requirements.level }
			if args.with_mods then
				entry.raw = item.raw
			end
			table.insert(results, entry)
		end
	end
	table.sort(results, function(a, b) return a.name < b.name end)
	local limit = args.limit or 40
	while #results > limit do
		table.remove(results)
	end
	return results
end

function commands.get_unique(args)
	local item = main.uniqueDB.list[args.name]
	if not item then
		local q = lower(args.name)
		for name, it in pairs(main.uniqueDB.list) do
			if lower(name) == q or lower(it.title or name:match("^(.-),") or "") == q then
				item = it
				break
			end
		end
	end
	if not item then
		error("unique not found: " .. tostring(args.name))
	end
	return { name = item.name, raw = item.raw }
end

function commands.search_bases(args)
	local q = lower(args.query)
	local results = { }
	for _, base in pairs(data.itemBases) do
		local name = base.name
		if not base.hidden and (q == "" or lower(name):find(q, 1, true) or lower(base.type):find(q, 1, true))
			and (not args.type or lower(base.type) == lower(args.type)) then
			table.insert(results, {
				name = name,
				type = base.type,
				subType = base.subType,
				levelReq = base.req and base.req.level,
				implicit = base.implicit,
			})
		end
	end
	table.sort(results, function(a, b) return (a.levelReq or 0) < (b.levelReq or 0) end)
	local limit = args.limit or 40
	while #results > limit do
		table.remove(results)
	end
	return results
end

-- Config -----------------------------------------------------------------------

local configOptions = LoadModule("Modules/ConfigOptions")

function commands.list_config(args)
	local q = lower(args.query)
	local results = { }
	for _, opt in ipairs(configOptions) do
		if opt.var and (q == "" or lower(opt.var):find(q, 1, true) or lower(opt.label):find(q, 1, true)) then
			local entry = {
				var = opt.var,
				type = opt.type,
				label = (opt.label or ""):gsub("%^x%x%x%x%x%x%x", ""):gsub("%^%d", ""),
				value = build.configTab.input[opt.var],
			}
			if opt.list then
				local choices = { }
				for _, c in ipairs(opt.list) do
					table.insert(choices, { val = c.val, label = c.label })
				end
				entry.choices = choices
			end
			table.insert(results, entry)
		end
	end
	local limit = args.limit or 40
	while #results > limit do
		table.remove(results)
	end
	return results
end

function commands.set_config(args)
	for var, value in pairs(args.values) do
		if value == json.null then
			value = nil
		end
		build.configTab.input[var] = value
	end
	build.configTab:BuildModList()
	recalc()
	return commands.get_stats({})
end

-- Escape hatch: run arbitrary Lua inside PoB (globals: build, data, main, launch).
function commands.run_lua(args)
	local fn, err = loadstring(args.code, "run_lua")
	if not fn then
		error(err)
	end
	local result = fn()
	if args.recalc ~= false then
		recalc()
	end
	return result
end

---------------------------------------------------------------------------
-- Main loop
---------------------------------------------------------------------------

-- Make results JSON-safe (drop functions, cycles, non-finite numbers).
local function sanitize(v, depth, seen)
	depth = depth or 0
	seen = seen or { }
	local t = type(v)
	if t == "number" then
		return isNumber(v) and v or tostring(v)
	elseif t == "string" or t == "boolean" or v == nil then
		return v
	elseif t == "table" then
		if seen[v] or depth > 8 then
			return "<table>"
		end
		seen[v] = true
		local out = { }
		for k, val in pairs(v) do
			local kt = type(k)
			if kt == "string" or kt == "number" then
				out[k] = sanitize(val, depth + 1, seen)
			end
		end
		seen[v] = nil
		return out
	end
	return tostring(v)
end

local function respond(obj)
	protocolOut:write(json.encode(obj), "\n")
	protocolOut:flush()
end

takePrompt()
respond({ id = 0, ok = true, result = { ready = true } })

for line in io.stdin:lines() do
	if line:match("%S") then
		local req, _, decodeErr = json.decode(line, 1, json.null)
		if not req then
			respond({ id = json.null, ok = false, error = "bad json: " .. tostring(decodeErr) })
		else
			local handler = commands[req.cmd]
			if req.cmd == "quit" then
				respond({ id = req.id, ok = true, result = "bye" })
				break
			elseif not handler then
				respond({ id = req.id, ok = false, error = "unknown command: " .. tostring(req.cmd) })
			else
				local ok, result = xpcall(function()
					return handler(req.args or { })
				end, debug.traceback)
				local prompt = takePrompt()
				if ok then
					respond({ id = req.id, ok = true, result = sanitize(result), warning = prompt })
				else
					respond({ id = req.id, ok = false, error = tostring(result) .. (prompt and ("\n" .. prompt) or "") })
				end
			end
		end
	end
end
