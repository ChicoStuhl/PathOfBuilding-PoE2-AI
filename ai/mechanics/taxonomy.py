"""Mechanic vocabulary and role classification for the interaction graph.

A *mechanic* is a resource, state or rule that skills, passives and items interact through
(Power Charges, Corpses, Combo, Shocked Ground, Totems...). Each text line is tagged with
(mechanic, role) pairs. Roles:

  generate  - creates / grants / builds the mechanic
  consume   - spends / consumes / requires it
  sustain   - avoids consuming it, refunds it, keeps it longer
  capacity  - raises its maximum / limit / count
  payoff    - benefits while/per/if you have, gained or consumed it
  forbid    - prevents gaining or using it
  convert   - changes it into something else ("instead", "count as")
  scale     - improves skills/effects of that type ("Strike skills deal ...")
"""

from __future__ import annotations

import re

# canonical name -> regex for the noun (case-insensitive, singular/plural handled in the regex)
MECHANICS: dict[str, str] = {
    # charges
    "Power Charge": r"power charges?",
    "Frenzy Charge": r"frenzy charges?",
    "Endurance Charge": r"endurance charges?",
    "Charges (any)": r"(?<!power )(?<!frenzy )(?<!endurance )(?<!flask )(?<!charm )\bcharges?\b",
    "Blitz Charge": r"blitz charges?",
    "Siphoning Charge": r"siphoning charges?",
    "Challenger Charge": r"challenger charges?",
    "Voltaic Charge": r"voltaic charges?",
    "Flask Charges": r"flask charges?",
    "Charm Charges": r"charm charges?",
    # resources / stacks
    "Corpse": r"corpses?",
    "Combo": r"\bcombo\b",
    "Rage": r"\brage\b",
    "Glory": r"\bglory\b",
    "Darkness": r"\bdarkness\b",
    "Remnant": r"remnants?",
    "Flames of Chayula": r"flames? of chayula|purple flames?|red flames?|blue flames?",
    "Elemental Infusion": r"(?:elemental )?infusions?",
    "Volatility": r"volatility",
    "Seal": r"\bseals?\b",
    "Stage": r"\bstages?\b",
    "Bolt/Ammunition": r"\bbolts?\b|ammunition",
    "Spirit": r"\bspirit\b",
    "Ward": r"(?:runic )?\bward\b",
    "Guard": r"\bguard\b",
    "Valour": r"valou?r",
    "Divinity": r"divinity",
    "Fury": r"\bfury\b",
    "Tailwind": r"tailwind",
    "Onslaught": r"onslaught",
    "Life": r"\blife\b",
    "Mana": r"\bmana\b",
    "Energy Shield": r"energy shield",
    "Life Cost": r"life cost|costs? life|spend(?:ing)? life|sacrifice[ds]? .{0,10}life",
    # summons / constructs
    "Minion": r"minions?|companions?|reviv\w+|undead",
    "Totem": r"totems?",
    "Ice Crystal": r"ice crystals?",
    "Ice Fragment": r"ice fragments?",
    "Fissure": r"fissures?",
    "Hazard": r"hazards?",
    "Mark": r"\bmarks?\b|marked",
    "Curse": r"curse[sd]?",
    "Herald": r"heralds?",
    "Banner": r"banners?",
    "Warcry": r"warcr(?:y|ies)",
    "Aura/Persistent Buff": r"\bauras?\b|persistent buff",
    "Meta/Trigger": r"\btrigger(?:ed|s)?\b|\bmeta\b|energy\b(?! shield)",
    "Shapeshift": r"shapeshift\w*",
    # ground effects
    "Shocked Ground": r"shocked ground",
    "Chilled Ground": r"chilled ground",
    "Ignited Ground": r"ignited ground|burning ground",
    "Jagged Ground": r"jagged ground",
    "Consecrated Ground": r"consecrated ground",
    "Cursed Ground": r"cursed ground",
    "Ground Surface": r"ground surfaces?",
    # ailments / debuffs
    "Ignite": r"ignit\w*",
    "Shock": r"(?<!ed ground )\bshock(?:s|ed|ing)?\b(?! ground)",
    "Freeze": r"freez\w*|frozen",
    "Chill": r"\bchill(?:s|ed|ing)?\b(?! ground)",
    "Electrocute": r"electrocut\w*",
    "Bleed": r"bleed\w*",
    "Poison": r"poison\w*",
    "Impale": r"impal\w*",
    "Daze": r"\bdaze[sd]?\b",
    "Blind": r"\bblind\w*",
    "Stun": r"\bstun\w*",
    "Armour Break": r"break\w* armour|armour break|broken armour|fully broken",
    "Exposure": r"exposure",
    "Wither": r"wither\w*",
    "Culling": r"\bcull\w*",
    "Critical Hit": r"critical hit|critical strike|\bcrit\b",
    "Block": r"\bblock\w*",
    "Evasion": r"evasion|evade",
    "Deflection": r"deflect\w*",
    "Leech": r"leech\w*",
    "Projectile": r"projectiles?",
    "Area of Effect": r"area of effect|\barea\b",
    "Presence": r"presence",
    "Cooldown": r"cooldown",
    "Duration": r"\bduration\b",
    "Movement/Teleport": r"teleport\w*|dodge roll|blink",
    # skill families (mostly used by 'scale')
    "Strike": r"\bstrikes?\b",
    "Slam": r"\bslams?\b",
    "Melee": r"\bmelee\b",
    "Spell": r"\bspells?\b",
    "Attack": r"\battacks?\b",
    "Quarterstaff": r"quarterstaff|quarterstaves",
    "Bow": r"\bbows?\b",
    "Crossbow": r"crossbows?",
    "Mace": r"\bmaces?\b",
    "Sword": r"\bswords?\b",
    "Spear": r"\bspears?\b",
    "Unarmed": r"unarmed",
    "Channelling": r"channel\w*",
    "Tree Pathing": r"starting point|without being connected",
}

_M = {name: re.compile(pat, re.I) for name, pat in MECHANICS.items()}

# Role classification: for each mention of a mechanic, look at its own clause. The verb closest
# before the mention decides the role; a few prefix/suffix patterns override it.
_GEN_VERB = r"allocat|recover|regenerat|restor|gain|grant|creat|generat|build|built|summon|spawn|leav|left|produc|inflict|appl|caus|rais|manifest|conjur|trigger|reviv|call|plant|drop"
_CON_VERB = r"consum|expend|spend|spent|sacrific|use[sd]? up|remov|lose|lost|destroy|detonat|explod|devour|absorb|collect|requir|transform|eat|feed"
_VERB_RE = re.compile(rf"\b(?:(?P<neg>cannot|can't|not|never|no longer)\s+(?:\w+\s+){{0,2}}?)?(?P<verb>{_GEN_VERB}|{_CON_VERB})\w*", re.I)
_CON_RE = re.compile(rf"^(?:{_CON_VERB})", re.I)
_CLAUSE_SPLIT = re.compile(r"[.;\n]|,(?=\s)")

# Mapping PoB modifier names / tag vars to mechanics (structured evidence from PoB's own parser).
_MOD_HINTS: list[tuple[str, str]] = [
    (r"PowerCharge", "Power Charge"), (r"FrenzyCharge", "Frenzy Charge"), (r"EnduranceCharge", "Endurance Charge"),
    (r"BlitzCharge", "Blitz Charge"), (r"Corpse", "Corpse"), (r"Combo", "Combo"), (r"Rage", "Rage"),
    (r"Glory", "Glory"), (r"Darkness", "Darkness"), (r"Remnant", "Remnant"), (r"Infusion", "Elemental Infusion"),
    (r"Totem", "Totem"), (r"Minion", "Minion"), (r"Curse", "Curse"), (r"Ignite", "Ignite"), (r"Shock", "Shock"),
    (r"Freeze|Frozen", "Freeze"), (r"Chill", "Chill"), (r"Electrocut", "Electrocute"), (r"Bleed", "Bleed"),
    (r"Poison", "Poison"), (r"Impale", "Impale"), (r"Daze", "Daze"), (r"Blind", "Blind"), (r"Stun", "Stun"),
    (r"ArmourBreak|BrokenArmour", "Armour Break"), (r"Exposure", "Exposure"), (r"Wither", "Wither"),
    (r"Cull", "Culling"), (r"Crit", "Critical Hit"), (r"Block", "Block"), (r"Evasion|Evade", "Evasion"),
    (r"Leech", "Leech"), (r"Projectile", "Projectile"), (r"Spirit", "Spirit"), (r"Onslaught", "Onslaught"),
    (r"Tailwind", "Tailwind"), (r"Volatility", "Volatility"), (r"Herald", "Herald"), (r"Banner", "Banner"),
    (r"Warcry", "Warcry"), (r"Mark", "Mark"), (r"Presence", "Presence"), (r"Cooldown", "Cooldown"),
]
_MOD_HINTS_RE = [(re.compile(p), m) for p, m in _MOD_HINTS]


def _role_for_mention(clause: str, start: int, end: int) -> set[str]:
    prefix = clause[:start]
    suffix = clause[end:end + 40]
    pl = prefix.lower()
    roles: set[str] = set()

    if re.match(r"^\w*\s*(?:are|is|be)\s+not\s+(?:consumed|expended|spent|lost|removed|destroyed)", suffix, re.I):
        return {"sustain"}
    if re.search(r"\b(?:refund|regain)\w*[^,]{0,30}$", pl):
        return {"sustain"}
    if re.search(r"(?:maximum|max\.?)\s+(?:number of\s+)?(?:\w+\s+){0,2}$", pl):
        return {"capacity"}
    if re.search(r"\b(?:instead of|count(?:s)? as)\s+(?:\w+\s+){0,3}$", pl) or re.match(r"^\w*\s*instead\b", suffix, re.I):
        roles.add("convert")
    if re.search(r"\b(?:per|for each|each)\s+(?:\w+\s+){0,3}$", pl):
        roles.add("payoff")
    if re.match(r"^\w*\s*(?:consumed|expended|spent|destroyed)\b", suffix, re.I):
        roles.add("consume")
    if re.search(r"\brecently\b", suffix, re.I) or re.search(r"\b(?:while|if)\s+(?:you\s+)?(?:have|are|at|on)\b[^,]{0,30}$", pl):
        roles.add("payoff")
    if re.search(r"\b(?:against|to|from|on)\s+(?:\w+\s+){0,2}$", pl) and re.match(r"^\w*\s*enem", suffix, re.I):
        roles.add("payoff")
    if re.match(r"^\w*\s*to\s+(?:\w+\s+)?(?:explode|detonate|burst)", suffix, re.I):
        roles.add("consume")
    if re.search(r"\bchance to\s+(?:\w+\s+)?$", pl) and not re.search(r"\bnot\s+(?:\w+\s+)?$", pl):
        roles.add("generate")
    if roles:
        return roles

    verbs = list(_VERB_RE.finditer(prefix))
    if verbs:
        v = verbs[-1]
        verb = v.group("verb").lower()
        neg = v.group("neg")
        is_con = bool(_CON_RE.match(verb))
        between = prefix[v.end():]
        trigger = re.search(r"\b(?:when|whenever|if|after|on)\s+(?:you(?:'ve| have)?|they|it|an? \w+)?\s*$", prefix[:v.start()].lower())
        if neg and is_con:
            roles.add("sustain")
        elif neg:
            roles.add("forbid")
        elif trigger and not re.search(r"\b(?:to|and)\s+\w+\s*$", between):
            roles.add("payoff")
        elif "instead" in clause.lower() and not is_con:
            roles.add("convert")
            roles.add("generate")
        elif is_con:
            roles.add("consume")
        else:
            roles.add("generate")
        if re.match(r"\s*(?:an?\s+)?additional\s+$", between, re.I):
            roles.add("generate")

    if not roles:
        if re.match(r"^\w*\s*(?:skills?|damage|deal|speed|effect|duration|area|chance|magnitude|attacks?|spells?|hits?)", suffix, re.I) \
                or re.search(r"\b(?:increased|more|reduced|less|with|while using)\s+(?:\w+\s+){0,4}$", pl):
            roles.add("scale")
    return roles or {"mention"}


def classify_text(text: str) -> set[tuple[str, str]]:
    """(mechanic, role) pairs found in a text line."""
    pairs: set[tuple[str, str]] = set()
    for clause in _CLAUSE_SPLIT.split(text):
        if not clause.strip():
            continue
        for mech, rx in _M.items():
            for m in rx.finditer(clause):
                for role in _role_for_mention(clause, m.start(), m.end()):
                    pairs.add((mech, role))
    # a mechanic with real roles does not also need a 'mention'
    real = {m for m, r in pairs if r != "mention"}
    return {(m, r) for m, r in pairs if r != "mention" or m not in real}


def classify_mods(mods: list[dict]) -> set[tuple[str, str]]:
    """(mechanic, role) pairs from PoB's structured parse of a line."""
    pairs = set()
    for mod in mods:
        name = mod.get("name") or ""
        for rx, mech in _MOD_HINTS_RE:
            if rx.search(name):
                pairs.add((mech, "capacity" if re.search(r"Max|Limit", name) else "scale"))
        for tag in mod.get("tags") or []:
            kind, _, var = tag.partition(":")
            for rx, mech in _MOD_HINTS_RE:
                if rx.search(var):
                    role = "payoff" if kind in ("Multiplier", "Condition", "PerStat", "ActorCondition", "StatThreshold") else "scale"
                    pairs.add((mech, role))
    return pairs


def classify_skill_types(skill_types: list[str]) -> set[tuple[str, str]]:
    """Structured facts from a gem's skill types."""
    pairs = set()
    st = set(skill_types)
    if "SkillConsumesPowerChargesOnUse" in st:
        pairs.add(("Power Charge", "consume"))
    if "SkillConsumesFrenzyChargesOnUse" in st:
        pairs.add(("Frenzy Charge", "consume"))
    if "SkillConsumesEnduranceChargesOnUse" in st:
        pairs.add(("Endurance Charge", "consume"))
    if "ConsumesCharges" in st:
        pairs.add(("Charges (any)", "consume"))
    if "CreatesMinion" in st or "Minion" in st:
        pairs.add(("Minion", "generate"))
    if "SummonsTotem" in st or "Totem" in st:
        pairs.add(("Totem", "generate"))
    if "Herald" in st:
        pairs.add(("Herald", "generate"))
    if "Warcry" in st:
        pairs.add(("Warcry", "generate"))
    for t in st:
        if "Corpse" in t:
            pairs.add(("Corpse", "consume" if re.search(r"Consume|Uses|Targets|Destroy", t) else "mention"))
    return pairs
