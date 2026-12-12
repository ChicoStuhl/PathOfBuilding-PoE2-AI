-- Path of Building
--
-- Module: AI Patches
-- Fork-specific fixes applied at load time instead of editing generated data files
-- (Data/Skills/*.lua, Data/ModCache.lua), so upstream data updates merge without conflicts.
-- Each patch checks its target first; if a game update changes or removes it, the patch is
-- skipped and a warning is recorded in AI_PATCH_WARNINGS (shown by ai/smoke_test.py).
--
local t_insert = table.insert

AI_PATCH_WARNINGS = AI_PATCH_WARNINGS or { }

local function warn(fmt, ...)
	local msg = string.format(fmt, ...)
	t_insert(AI_PATCH_WARNINGS, msg)
	if ConPrintf then
		ConPrintf("AI patch: %s", msg)
	end
end

local function statSetHasStat(statSet, stat)
	for _, s in ipairs(statSet.stats or { }) do
		if s == stat then
			return true
		end
	end
	for _, s in ipairs(statSet.constantStats or { }) do
		if s[1] == stat then
			return true
		end
	end
	return false
end

local function hasStat(list, stat)
	for _, s in ipairs(list or { }) do
		if s[1] == stat then
			return true
		end
	end
	return false
end

local AIPatches = { }

-- Called by Modules/Data.lua right after the skill data files are loaded, before their mods are processed.
-- mod/flag/skill are the same constructors the generated skill files receive.
function AIPatches.patchSkills(skills, mod, flag, skill)
	-- Bitter Dead: each corpse becomes a core that hits and explodes, so DPS scales with corpses
	-- transformed; the count lives in the first stat set (base + quality). Alternative quality grants
	-- a chance to not destroy the consumed corpse.
	local bd = skills["BitterDeadPlayer"]
	local countStat = "volatile_dead_base_number_of_corpses_to_consume"
	local altStat = "base_chance_to_not_consume_corpse_%"
	if not bd or not bd.statSets or not bd.statSets[1] then
		warn("Bitter Dead (BitterDeadPlayer) not found; corpse patch skipped")
	elseif not statSetHasStat(bd.statSets[1], countStat) then
		warn("Bitter Dead first stat set no longer has %s; corpse count patch skipped", countStat)
	else
		local damageSets = 0
		for _, statSet in ipairs(bd.statSets) do
			if statSet.baseFlags and statSet.baseFlags.spell and (statSet.baseEffectiveness or 0) > 0 and statSetHasStat(statSet, countStat) then
				statSet.baseMods = statSet.baseMods or { }
				t_insert(statSet.baseMods, skill("corpsesPerUseFromFirstSet", countStat))
				damageSets = damageSets + 1
			end
		end
		if damageSets == 0 then
			warn("Bitter Dead: no damaging stat set found for the corpse count patch")
		end
	end
	-- Any skill whose quality or alternative quality grants a chance to not destroy consumed corpses
	-- (1.0: Profane Ritual, Volatile Dead, Corpse Conservation...; Bitter Dead before 1.0).
	local mapped = 0
	for _, grantedEffect in pairs(skills) do
		if hasStat(grantedEffect.qualityStats, altStat) or hasStat(grantedEffect.altQualityStats, altStat) then
			for _, statSet in ipairs(grantedEffect.statSets or { }) do
				statSet.statMap = statSet.statMap or { }
				if not statSet.statMap[altStat] then
					statSet.statMap[altStat] = { mod("CorpseNotDestroyedChance", "BASE", nil) }
				end
			end
			mapped = mapped + 1
		end
	end
	AIPatches.corpseQualitySkills = mapped
end

-- Lines this fork parses (see ModParser specialModList) that the shipped Data/ModCache.lua may hold
-- as unparsed; dropping those cache entries makes the parser handle them.
local reparsePatterns = {
	"chance to not destroy corpses when consuming",
}

-- Called by Modules/Main.lua after loading Data/ModCache.lua.
function AIPatches.patchModCache(cache)
	for line in pairs(cache) do
		local lower = line:lower()
		for _, pattern in ipairs(reparsePatterns) do
			if lower:find(pattern, 1, true) then
				cache[line] = nil
				break
			end
		end
	end
end

return AIPatches
