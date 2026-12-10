# How to design a build with the PoB tools

PoB's DPS number is a measurement, not a design. It only counts what PoB models, under the
conditions set in the Configuration tab. Many strong mechanics are conditional, partly modelled,
or not modelled at all. Design the build around mechanics and interactions first, then use PoB to
measure and tune.

## 0. Decide the build's priority first

Every build has one priority mechanic that everything else serves (e.g. "keep corpses alive" for a corpse
consumer, "never run out of Power Charges" for Flicker Strike, "Ward never runs dry" for a Ward spender).
Ask the user if it is not obvious, and write it down. Then:
- pick items, ascendancy, supports and passives that secure the priority **first**, even if a DPS-only
  comparison prefers something else;
- optimise damage and defence only inside that constraint (never trade the priority away for DPS);
- report how well the priority is met (e.g. "61% chance to not destroy corpses: each corpse lasts ~2.6
  uses") and what is still missing.

### Scenario coverage checklist (do not skip a dimension)

You cannot brute-force every combination, but you must not miss a *kind* of option. For the priority
mechanic and for every key piece, go through each dimension and record what you checked:

1. **All sources of the mechanic** - `mech_loops` / `mech_who` over every kind: passives, keystones, *all*
   ascendancies, uniques, craftable affixes, runes/soul cores/idols, skill and support gems
   (including quality and alternative quality lines), jewels and tree-pathing jewels.
2. **Roll values** - uniques and affixes have ranges; use the best roll when the budget is unlimited
   (`{range:1}` in item text), the budget-appropriate roll otherwise.
3. **Corruption** - a corrupted unique scales each line by 0.78-1.22 (write `{corruptedRange:1.22}` before
   the line plus a `Corrupted` line; e.g. Enezun's Charge 25% -> 30%). Also check corruption implicits
   (`mech_who(..., kinds=["affix"])` with group "Corruption") and corrupted gems (+1 level, 23% quality).
4. **Item variants** - Runemastered / Runeforged base variants and unique variants (`Selected Base Variant`,
   `Selected Variant`) can add Ward, quality or completely different lines.
5. **Gem quality** - normal and alternative quality (Advanced Thaumaturgy), and every quality source
   ("+% to Quality of all Skills", Dialla's Desire...).
6. **Interactions with other skills** - generators/feeders, triggers, minions used as resources.
7. **Ascendancy alternatives** - compare every ascendancy that has a source for the priority, not only the
   one with the highest DPS.
8. **Tree pathing** - alternate starts, connect-then-refund, prune.
9. **Configuration assumptions** - `pob_config_impact`; set realistic values for the scenario
   (mapping vs. boss, number of corpses/minions available...).

Measure each candidate with `pob_try_changes` (or snapshot/restore) against the priority first and the
secondary score second, and report the alternatives you rejected and why.

## 1. Understand the core skill (`pob_gem_info`)

Read the gem's full text, not just its tags:
- skill types (Attack, Melee, Strike, ConsumesCharges, Projectile, Area, Duration...) decide which
  supports, passives and uniques can affect it;
- weapon restrictions;
- what it **consumes or needs** (charges, Combo, Rage, Glory, corpses, ground effects...);
- what it **forbids** ("cannot gain Power Charges while using this skill", "cannot be supported by...").

Write down the skill's scaling axes (e.g. Flicker Strike: hits per charge consumed, attack speed,
crit, melee/strike damage) and its constraints (Flicker cannot generate its own Power Charges, so the
build needs an outside charge source and benefits from more maximum Power Charges).

## 2a. Start from the interaction graph (`mech_*` tools)

`ai/cache/mechanics.db` maps every passive, keystone, ascendancy node (all classes), unique and gem to
the mechanics it touches and its role: **generate, consume, sustain, capacity, payoff, forbid, convert,
scale**. Roles come from PoB's parser where it understands the line and from a text classifier otherwise,
so treat them as leads to verify, not facts.

- `mech_loops(skill)` - first call for any main skill: what it consumes and forbids, and for each
  consumed mechanic the generators, sustainers, capacity raisers and payoffs. Also "Charges (any)" covers
  generic charge effects (e.g. supports with a chance to not consume charges).
- `mech_who(mechanic, role)` - e.g. who generates Combo, who sustains Corpses, who pays off from Shock.
- `mech_entity(name)` - what a unique/keystone/ascendancy/gem does mechanically, line by line, and
  whether PoB calculates each line.
- `mech_search(query)` - full-text search (FTS5) when the mechanic is not in `mech_list()`.

Then confirm candidates in the real build (`pob_search_nodes` for path distance, `pob_try_changes`).

## 2b. Find interactions in every layer (`pob_find_mechanics`)

Search with the skill's mechanics as keywords (e.g. "power charge", "strike", "teleport",
"quarterstaff", "consume", "maximum power charges", "crit"). It searches:
- passive notables and keystones (whole tree, with path distance from the current tree),
- **all ascendancies** (compare them by mechanics, not only by the DPS they show),
- unique items (mod lines that mention the keywords),
- skill and support gems (including other skills that can *feed* the main skill, e.g. a skill that
  generates Power Charges for a skill that consumes them).

### Resource loops: keep the skill running

Every skill that **consumes or needs** something must have a loop that sustains it. For each resource
the skill uses, search for all three sides and build at least one of them in:

| Skill consumes / needs | Find a **generator** | Find a **sustain** (consume less / chance not to consume) | Find a **payoff** (bigger pool or bonus per unit) |
|---|---|---|---|
| Power/Frenzy/Endurance Charges | other skills, supports, ascendancy, uniques, charms that grant charges ("gain a Power Charge", "on kill", "on crit") | "chance to not consume", "consume ... fewer" | "+1 to Maximum Power Charges", "per Power Charge" |
| Corpses | skills/minions/mods that create corpses ("create a corpse", "on kill") | "chance to not consume corpses", "corpses are not destroyed" | "per corpse consumed" |
| Combo, Rage, Glory, Darkness, Remnants, Flames... | skills and nodes that build them | reduced cost / retention | "per X", "while at maximum X" |
| Life/Mana/Spirit costs | regen, leech, on-hit recovery | cost efficiency, reduced cost | effects scaling with spending |

**Sustain is not always "more is better".** Consuming often *is* a benefit: "on consume", "per X consumed",
"if you've consumed X recently", flask charges per corpse, Profanity-style "more damage if consuming", etc.
Read the exact wording of each sustain effect:
- "chance to **not destroy** Corpses **when Consuming** Corpses" - the consumption still happens (payoffs still
  fire) and the corpse stays: stacking towards 100% is pure gain.
- "X **is not consumed**" / "chance to **not consume** X" - the consumption is skipped, so on-consume payoffs
  do not fire: if the build has such payoffs, stop *below* 100% (e.g. ~99%) so they still trigger, or weigh
  the payoff against the resource saved. Check `mech_who(<resource>, "payoff")` before maxing a sustain.

Search keywords like: `"<resource>"`, `"gain a <resource>"`, `"not consume"`, `"maximum <resource>"`,
`"per <resource>"`, `"consumed recently"`. If the main skill forbids generating its own resource
(Flicker Strike: "You cannot gain Power Charges while using this Skill"), the generator **must** come
from another skill, item or passive that works while the main skill is in use — check that the generator
is not itself blocked by the same rule. A second skill in the build that exists only to feed the main
skill is normal and should be included and explained.

Look for chains: generator -> resource -> consumer -> payoff. A unique or keystone that changes a rule
(conversion, "count as", "cannot", "instead", "also", "per X") is usually worth more than a flat %.

## 3. Check what PoB does not calculate (`pob_unsupported_mods`)

Every allocated node or equipped item line reported here is ignored or only partly applied by PoB.
Reason about those effects yourself and say so explicitly. Never pick a node or unique *because* it
looks strong in PoB if its real effect is unmodelled, and never drop one only because PoB shows no gain.

## 4. Check conditional mechanics (`pob_config_impact`)

PoB shows Configuration options only for conditions the build references. This tool toggles each one
and reports the change in DPS/EHP. For each relevant condition decide whether it is realistic in play
(e.g. "enemy is Shocked" needs a shock source; "consumed a Power Charge recently" is true for a
charge-consuming skill; "Purple Flames collected" depends on Chayula flames). Set realistic values
with `pob_set_config`, and report the uptime assumptions to the user.

## 5. Choose supports by mechanics, then measure

Reject supports whose condition for use clashes with the skill (e.g. "can only be used after moving",
"gain a Glory requirement" without a way to build Glory, "maximum crit chance" on a crit build that
needs more). Then compare valid sets with `pob_try_changes`. Only one support of each family/tier
(Brutality I/II/III) and only one copy of a Lineage gem.

## 6. Tree and ascendancy

`pob_node_power` is greedy and optimises one stat; it overvalues stacking one multiplier and ignores
defences and unmodelled effects. Use it to find efficient small paths, but pick keystones, notables
and ascendancy nodes deliberately from step 2, and keep defences in mind (life/ES/evasion, resists
capped at 75% with the endgame penalty, chaos resistance, ailment and stun protection).

### Tree pathing: you are not stuck with your class start

If the notables/keystones a build needs are far away (large `pathDist`), check tree-pathing effects before
paying the travel cost: `mech_who("Tree Pathing", "generate")` lists them (e.g. Split Personality jewel
variants "Can Allocate Passive Skills from the X's starting point", From Nothing / Controlled Metamorphosis
"allocated without being connected", Pathfinder "Path of the X", Oracle "Entwined Realities"). Socket a jewel
with `pob_list_jewel_sockets` + `pob_socket_jewel`, then re-run `pob_node_power` / `pob_search_nodes`:
paths are recomputed from the new start points. Compare points saved vs. the socket's own path cost.

**Connect-then-refund trick.** After the alternate start's branch connects to the original tree, the
original class start's path is no longer needed for connectivity: `pob_prune_candidates` lists every
allocated node that can be removed without disconnecting anything (alternate starts count as roots).
Repeatedly deallocate the lowest-value candidate (new leaves appear after each removal) and reinvest the
refunded points with `pob_node_power`. The socket holding the jewel must stay connected, so the nodes
between the socket and the junction are never offered for removal. `pob_prune_candidates` is also useful
on any finished tree to find travel/filler nodes worth reallocating.

## 7. Report honestly

Tell the user: the key interactions the build relies on, which parts PoB does not model, which
Configuration assumptions inflate the DPS, and the defensive weak points.
