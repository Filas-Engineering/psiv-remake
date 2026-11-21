# Battle data import

`convert_battle.py` turns the battle data of Phantasy Star IV (USA) into the ten core files ([core/README.md, "Data formats"](../../core/README.md#data-formats)) and a game data directory around them, so `game_cli --check` can load the result. Python 3 standard library only. Converted data stays in `source-material/`, which git ignores; never commit it.

```bash
python3 -I tools/import/convert_battle.py --dump PSIV_DUMP/out/handoff --rom PATH/psiv-usa.md [--out source-material/import]
make -C game
game/build/game_cli --check source-material/import/game --core source-material/import/core
core/build/battle_cli --data source-material/import/core --auto --encounter boss_26 --level 60
```

`--rom` is the USA cartridge dump (SHA1 `bc7ff6d6…`; the script refuses any other). It defaults to `source-material/usa/psiv-usa.md` of the checkout. The script prints what it left out and counts of the losses listed below.

Output: `OUT/core/` (the ten core files, in loader order) and `OUT/game/`, a copy of `game/data` with its references pointed at the imported data.

## Sources

psiv-dump's `items.json`, `techniques.json` and the raw formation records in `formations.json` match the ROM byte for byte and are read from the dump. The other tables are read from the ROM at the addresses the community disassembly gives, because the dump misreads them:

* `enemies.json` and `battle_tables.json` enemies start 2 bytes into each record (the HP of one enemy is read as the element and status of the previous one).
* `battle_tables.json` enemy skills start 8 bytes early: entry k is skill k - 1.
* `characters.json`: the initial stats are misread, and the level tables are right only for Chaz.
* `combos.json`: `combo_rows` are misread; `constants.json` maps several ids to one value.
* Skills, vehicles, vehicle skills and the boss formations are not in the dump.

Names come from the ROM's name tables, decoded with the window font. `source-material/extracted/names-usa.tsv` is not used: `tools/extract_names.py` stops at names with digits or a full stop (C-RAY TUBE, SAT.MINION, JR.OOZE), so its enemy list is shifted. Seven bosses whose name entry reads NOTHING (Carnivorous Tree, Dark Force 1 to 3, Profound Darkness 1 to 3) take the disassembly's label as their name.

Behavior that lives in code, not tables (per-enemy attack routines, the inn, the opening roll) is read from the disassembly; the routine is named next to each rule in the script.

## What maps directly

* Techniques (40), skills (54), enemy skills (112), vehicle skills: cost, uses, target, power and threshold bytes as stored. A heal's power is the ROM value, since the remake's heal formula is the original's. Damage resisted by defense (resistance stat 6) becomes `physical_damage`; every other damage row resists with magic defense (stat 7) and becomes `elemental_damage`, which subtracts the target's `magic_defense` (`rules.json` `magic_defense`).
* Instant death (Brose, Vol, Savol, Explode, Eliminat, Diem, Spark, Death, Holyword, Dthspell, Negatis, Crash, N-Spher, the enemies' Cyanicbomb, Spark, Vol and Dthspell, and the combos Holocaust, Black Hole, Purfylight and Lethal Img) is `instant_defeat` with the ROM threshold. Party members are `vulnerable` (every character has a nonzero death property, destroy 2 at least). The enemies' death skills (Cyanicbomb, Spark, Vol, Dthspell: biological or mechanical) carry `element` gale, so the roll's factor is the target's physical property (2 for every character), which is the property the ROM reads for the members the kind lets through: biological 2 on humans, mechanical 2 on androids. An enemy is `vulnerable` when any of its death properties (holyword, brose, biological, mechanical, destroy) is nonzero: the story bosses (Dark Force, Profound Darkness, Zio, Lashiec, Juza and the rest) are immune, while event fights against ordinary kinds (Igglanova, Carnivorous Tree, the Zombies, Spector, Servants, Dominators, D-Elm-Lars, Chaos Sorcerer) are not, as in the ROM.
* Creature kinds: an enemy with a mechanical property is a `machine`, one with a holyword property a `spirit` (the two never meet), the rest `living`. Demi and Wren (profession android) are machines. Death effects take the kind of their element: biological `living`, holyword `spirit`, mechanical `machine`; brose and destroy reach every kind.
* Human-only and android-only target codes (4 to 7) put `kinds: living` or `kinds: machine` on every effect: Res, Rever, the mates and Moon-Dew pass the androids by, Repair-Kit only reaches them.
* Fallen machines stand up with 1 HP after a win or an escape (`machine_recover_hp`, `Battle_AndroidRecover`).
* Summons (`EnemyInit_Igglanova`, `EnemyInit_Tower`, `loc_14CBE`): Igglanova, Guilgenova, Tower and Commnd Ball start with their side slots hidden and fill one when it is free (`free_slot_beside`), with the enemy the formation placed there at full HP: Xanafalgue, Gicefalgue, Float Mine. Their encounters list the summoner in the middle between two free places (`null`), and a summoner with both sides free picks one on a coin flip (`EnemyAI_EmptySpace`), as core's summon does. A FLOATMINE flank of Commnd Ball starts in view, as the init routine leaves it.
* Fusions and transforms (effect $1F: the row's target byte names the partner, 0 for none, and its value the result): two Zol Slugs into a Meta Slug, Arthropod and Wiredine into Life Deleter, Blade Right and Haken Left into Twin Arms (`merge`, `merges_with`, `merges_into`; the partner leaves without rewards), Infant Worm when alone into a Sand Worm and Profound Darkness 1 and 2 at half HP into the next form (`transform`, `transforms_into`), on their own turn, at the new form's full HP. The Arthropod's condition (`EnemyAI_WiredineExists`: Wiredine in the middle and the other Arthropod gone) is exact: its slots are all its basic attack, so a `group_intact` override that attacks holds the fusion back until the other Arthropod falls.
* Boss forms: Profound Darkness 1 and 2 also take the next form (`next_form`) if they fall before their turn, with the ROM HP (8240, 9240, 12999). Carnivorous Tree, which refills itself whenever it falls (`loc_27644`), is an encounter with `replace_fallen`.
* Fract Ooze's Fission at half HP (effect $25, `BattleObj_SlugFission`): it becomes four Jr. Oozes (`split`, `splits_into`, count from the row's value) and pays nothing, since the routine clears the enemy slots outside `Enemy_Dead` (`loc_2D960` adds experience and meseta).
* Self-destruction (`EnemyAttack_FloatMine`): Float Mine's Explosion (`loc_18478`) and Vopal Sphere's Cyanicbomb (`loc_1836A`) remove the user after the hit, without rewards (`self_destruct`).
* Lashiec's Reinforce (effect $2B, `AbilityEffect_IncreaseStats`): +20 to strength (the attack word), mental, agility, dexterity, defense and magic defense (`modify_stat` with `power` 20).
* AI conditions: empty slot beside (`free_slot_beside`), ambush (`ambushed`), C-Ray Tube between Sat.Minions and the minions beside it (`ally_present` of the other), two Zol Slugs, a Wiredine for the Arthropod, a Haken Left for the Blade Right and the reverse (`ally_present`), alone (`last_standing`), three Xe-A-Thouls hit by a group ability (`hit_by_group`). The trailing no-op condition and the one testing a flag nothing sets never hold in the ROM and are left out (Zio's Nightmare override is one: it never fires). Repeated entries are written once.
* Enemy skills the per-enemy routines run: ChargCnnon and Detonation deal their damage; Waiting does nothing (a no-op that spends the turn); Canceling (Profound Darkness 3) and the Psyco-Wand strip every stat change (`strip_modifiers`); Zio's Black Wave is instant death at threshold 0 (the ROM makes no roll), which now fells party members; the first Zio's (enemy 152, event battle 4) is a wait, since `EnemyAttack_Zio3` ends that battle on his third turn before any Black Wave (the events import ends it after two rounds).
* A skill (the party's, an enemy's, a vehicle's) attacks, heals, rolls and raises with the stat its row names (`Effect_SetupSkillParams`, `loc_26DA`): the skill's `attack_stat` (mental, agility, dexterity, the attack word as strength, defense, magic defense); a technique always with mental. The strength byte is no core stat: the 36 enemies whose skills read it get their own copy of the skill (`enemy_<skill>_<enemy>`) whose power adds the difference to the attack word, so the copy deals the ROM's damage at the average roll.
* Medic PW: cures poison, paralysis and sleep on every human ally, stands the fallen up and heals (its battle object; effect $17 itself is a no-op). Ataraxia wakes the party and heals.
* Items: heal and damage power is the item's power plus its second value (`Effect_DoItem` takes the power as the stat and the value as the bonus), the original formula at the average roll. Moon-Dew revives with a quarter of maximum HP, Sol-Dew and Repair-Kit with all of it. Telepipe and Escapipe, Ryuka and Hinas are `travel` effects.
* The Eclpstorch is a key item with its battle use (32 + 16 efess damage to every enemy) that is never used up (`consumed: false`: `Character_DoItem` disposes of consumables, type 8, alone).
* Key items and souvenirs (Alshline, Aero-Prism, Controlkey, Canceller, Rykr-Ring, Pennant, Woodcarvin) and Pengu-Feed are core key items (no `effects`) under their in-game names, so a chest, a shop or an event can name them. The Land-Rover, Ice-Digger and Hydrofoil items are key items with their vehicle's id, which the events import makes the vehicles' `call_item`.
* Equipment `use` (`Character_DoItem`): Wood-Cane, Psyco-Wand, Flamesword, Thundrclaw, Tornddaggr, Dream-Rod, Guard-Rod, Laco-Rod, Swift-Helm, Moonslashr, Pow-Shield, Mahlaydggr and Mahlayshld cast their row at no cost. Their raises are the piece's power byte (Swift-Helm 32, Pow-Shield 48, Mahlayshld 64, `modify_stat` `power`). Any member can use the raising pieces and the Psyco-Wand from the bag (`use_from_bag`; `Character_DoItem` looks in the user's equipment, then the inventory).
* Armor elements (`UpdateCharElems`): a shield, headgear or body armor sets the property of its element byte to 1 for the wearer (the Ceramic and Zircon pieces fire, the Psy pieces psychic, the Plasma Field energy, the Elastic, Laconian and Mahlay armor physical, the rings their planet's element): `affinities` at the percent that takes the wearers' property to 1 (50 for property 2, 33 for Wren's electric 3).
* Abilities events teach (`Event_ReFaze` Megid for Chaz, `Event_Phonon` Phonon for Demi, `Event_Hijammer`, `Event_Burstroc` and `Event_PosiBolt` for Wren) are the characters' `teachable`, so Silent Wave, Shootinstr, Destruct and Circuitbrk are recipes.
* Weapons that kill on a hit (Genocyclaw, Shadwblade, Elsydeon) have an attack ability with physical damage and `instant_defeat` at the weapon's threshold and element kind; weapons that put to sleep on a hit (Stun Shot, Dream-Rod, Defeat Axe) apply sleep.
* Enemies (153): HP, agility, dexterity, defense, magic defense (record byte 11, `Battle_FillEnemyStats`), experience and meseta as stored; strength is the enemy's attack value (the remake's physical attack stat). The eight action slots and up to four condition overrides as stored. Basic attacks that poison or paralyze roll against 112, the constant in `Effect_DoPhysicalAttack`.
* Encounters: the 504 regular formations as `formation_NNN` (the game's formation number, bank × 128 + slot) and the 27 boss formations as `boss_NN` (the event battle index). Awareness, escape rating and drop rate are the formation header bytes; enemies are read up to the record's end marker, as the game does. Equipment drops are the encounter's `drop` with `equipment`. An Enemy first opening marks the enemies for the ambush override (`ambush_opening` `enemy_first`, `loc_B62A`). The fortress Zio of Nurvus spends his first turn on Mag.Barrir and his second on Nightmare before his Black Wave (`EnemyAttack_Zio`): his slots hold Mag.Barrir and `after_turns` overrides the later turns.
* Characters: join level, stats at that level, starting techniques and skills, starting equipment in both hands, head and body, techniques and skills learned by level (all at level 50 or below). Strength is the strength stat, defense the agility stat and magic defense the mental stat, which is what the original adds equipment to for attack, defense and magic defense (`ModStatsUpdate_*`).
* Equipment (130): strength bonus plus attack bonus as strength, agility bonus plus defense bonus as defense, mental bonus plus magic-defense bonus as magic defense, mental, agility and dexterity bonuses. Who can wear a piece is exact: each piece's category is the list of characters its bitmask names. Slots (`EquipItemTypeJmpTbl`): item types 1 and 2 are one-handed weapons, 3 and 4 two-handed (`hands: 2`), 5 shields (`shield`, either hand), 6 headgear and rings (`head`), 7 body armor.
* Combos: every component sequence of the ROM's combo table that the remake can hold, in table order, longer recipes first.
* Statuses: poison, paralysis, sleep and seal follow docs/research/original-battle-rules.md (paralysis removes sleep, ends at round end on enemies only, counts toward defeat; sleep wakes on an even roll each round; seal survives defeat; agility and dexterity to 1).
* Prices in `game.json` are the ROM prices; join levels are the ROM's.

## Measured rules (`rules.json`)

* `surprise_rounds` 1: `Battle_OrderTurns` queues only one side after a won or lost opening and clears `Battle_Priority` at its end, so the next round is normal.
* `rest_revives` true: the inn (`RecoverStats`, `DoCharRecovery`), the recovery spots and the house rest set HP, TP and every skill use to full and clear every status bit, both death bits included, for each party slot.
* `machine_recover_hp` 1: `Battle_AndroidRecover` clears the android death bit and sets HP to exactly 1 after a victory and after a successful escape; defeat goes to the title.
* `affinity_divisor` 200: `Battle_CalculateDamage` multiplies by the property and shifts right by 2 after the spread step and before the defense; affinities are 50 × property, so `raw * 50p / 200` is `raw * p / 4` to the unit. In the ROM a physical hit with no weapon element reads property 2 (what every character has for the physical, energy and electric attacks of enemies but the androids' electric 3), and Defend property 1; rules version 13 takes such a hit at the divisor (property 4) and Defend at 50 ("What is approximated"). Party weapons always carry an element (every weapon's attack element byte is nonzero), so their hits read the enemy's property.
* `magic_defense` true: every elemental damage row resists with stat 7, `magic_dfs_battle`.

## What is approximated

* Elements. The original's fourteen properties are elements of their own (`rules.json` `elements`: physical, energy, fire, gravity, water, anti_evil, electric, holyword, brose, biological, psychic, mechanical, efess, destroy, named in the game's text table), and every combatant lists all fourteen affinities at 50 x property, because core takes an element left out as the divisor (property 4). Abilities, weapons, enemy basic attacks (`attack_element`, record byte 2) and instant defeat (the death property, so affinity 0 is immunity) name the property the ROM reads.
* Physical skills (Crosscut, Vortex, Air Slash, Acid Breath and 50 more) carry no element, since a `physical_damage` effect cannot name one, and core takes a physical hit without an element at the divisor: they deal twice the ROM's damage (rules version 13). Defend leaves the enemies' basic attacks alone, since core does not quarter a hit with an `attack_element`; the ROM sets the defender's physical property to 1. Both need core changes (INTEGRATION.md, change list).
* Effectiveness labels compare the affinity with the divisor, so a normal (property 2) hit reads "resisted" and only property 5 and up reads "weak". The original shows no such label.
* Status resistance is exact against the remake's roll: 100 - 25 × property. The property is the element the abilities that inflict the status use most: psychic for sleep and seal, efess for poison and paralysis. The fixed properties enemy basic attacks use were not traced.
* Party skills whose row names the strength byte (Flare, Burstroc, Posibolt, Phonon, Spark, Hijammer, Crash, Stasisbm, Barrier, War Cry, Recover, Medic PW) use core's default (strength with the attack and strength bonuses for damage, mental for heals and rolls); the ROM uses the battle strength alone. Shared by every learner, so no per-member copy fits.
* Instant death rolls mental against mental; the ROM rolls the ability's stat (strength for Cyanicbomb and Spark) against the same stat of the target. The party's death techniques, skills, weapons and combos roll with factor 4 (no `element`) where the ROM uses the enemy's death property (usually 2): `element` takes one of the five remake elements, none of which holds the death properties. One `vulnerable` flag and the kind stand in for five properties: biological death also reaches the 8 spirits and 6 living enemies whose biological property is 0, brose death the 9 enemies whose brose property is 0, destroy death Haunt, Spector and the Carnivorous Tree. Seth's biological property is 1, so the enemies' death skills roll against him at 2.
* Stats at a level: the ROM stores absolute values per level; the remake has base + growth × (level - 1) in whole numbers. Base and growth are exact at the join level and the closest whole-number slope up to level 50.
* Skill uses grow with level per character in the ROM; the remake has one count per skill: the uses its earliest learner has when it learns it (1 for skills nobody learns).
* Enemy skills are skills with 99 uses, which seal does not block (the original's enemies ignore seal except in an AI condition).
* Commnd Ball summons Float Mine (the flank of formation 292) also in formation 293, whose flanks are FLOATMINE.
* Fusions fire whenever the partner lives (`ally_present`): the ROM needs exactly two Zol Slugs and nothing else, and exactly one Blade Right and one Haken Left, so in formations 211, 212, 442 and 443 the remake fuses before the first kill. The Wiredine's own condition (exactly one Arthropod on the flanks) has no core condition and is left out, so only the Arthropod starts that fusion. Core needs an override whose conditions all hold, and a count on `ally_present` (INTEGRATION.md).
* Whether Profound Darkness 1 or 2 take the next form when they fall before their turn was not traced; the remake gives them `next_form`.
* The ambush condition reads core's `ambushed`, which core sets after a Party first opening; the ROM sets the bit on an Enemy first opening (`loc_B62A`, `bset #3` when `Battle_Priority` is negative). See the core changes.
* Equipment use casts with the wearer's stats (mental for damage and heals) where the ROM attacks and heals with the piece's power byte as the stat. Only the wearer can use the damaging, healing and sleeping pieces: from the bag core casts at flat power with no stat, which would lose the value byte and the sleep roll.
* Armor affinities scale the wearer's own: Gryz's fire 1 and Seth's psychic 0 do not become 1, and two pieces of one element halve twice where the ROM stays at 1.
* Medic PW and Ataraxia heal with power 1 (the ROM's power 0) and Medic PW revives at 1 percent before the heal.
* Item and technique powers of 0 on an elemental or heal effect are written as 1 (the remake's minimum); this touches Sar and Th.Grid.

## What is missing

* Feeve (element resistance up): it writes the innate water property byte of the target, not the battle one, so it does nothing in the battle it is cast in; it is left out.
* Commnd Ball's Detonation removes both its flanks without rewards (`loc_17B5E`: the fighters at slot - 1 and slot + 1); core's `self_destruct` removes the user, so the remake deals the damage and the flanks stay.
* The Psyco-Wand turning the fortress Zio into its weak form; Zio's scripted openers (Mag.Barrir, Nightmare); Zio's last Black Wave ending the battle; the forced Enemy first opening with a scripted first move of Zio, Dark Force 1 and 2, Profound Darkness 1 and Carnivorous Tree (`$EE87`). These are event behavior.
* A 4-member combo keeps only its first order; the remake allows one recipe per set of abilities.
* Full heal on a living target (Regen, Sol-Dew, Repair-Kit): a single-target revive must aim at a fallen ally, so they only revive.
* Enemy formation placement and name groups; elements of enemy basic attacks. `flying`: no enemy field or formation byte read so far says which enemies fly (the placement byte's top bit was not traced).
* The map-to-formation tables (`Battle_EnemyFormationIndexes`, `Battle_FormationIndexes`): the map converter writes them; areas here are the placeholder's.

## Core changes these need

Exact changes, for core's owner; the converter writes the data they would read. Rules version 13 landed the first round's fourteen (ambush on Enemy first, `merges_with` and `transform`, encounter gaps, `split` and `self_destruct`, fixed raises, `consumed` and `use_from_bag`, `teachable`, armor `affinities`, equipment drops, magic defense up, `attack_element`, open elements, `attack_stat`); all are used. Still open (numbers from INTEGRATION.md's change list):

1. (31) A `rules.json` `neutral_affinity` for elements a combatant leaves out and physical hits without an element (100 here, the ROM's normal property 2), with Defend at half of it.
2. (32) An `element` on `physical_damage` effects, for the 54 physical skills that read the target's property.
3. (33) Defend as an affinity (`physical` at 50 for the round), so it halves the physical-element basic attacks and leaves energy and electric alone.
4. (35) An override whose conditions must all hold, and a `count` on `ally_present` (exactly N others of that id), for the Zol Slugs (exactly two), the Wiredine (exactly one Arthropod) and Blade Right and Haken Left (exactly one of each).
5. (36) An effect that removes the enemies beside the user without rewards, for Commnd Ball's Detonation.
6. (37) Equipment `use` with the piece's power as the user's stat (for damage, heals and rolls) whether worn or from the bag, as `Effect_DoItem` reads it.
7. (38) Armor `affinities` that set the wearer's affinity (to 50 here) rather than scale it.
8. (13) Effectiveness labels against the normal affinity, not the divisor.

## Placeholder values (not in the ROM data read here)

* `difficulties.json`: only `original`. The game has no difficulty setting.
* `text_en.json`: the placeholder's English templates plus status lines written by the converter. Status names (Poison, Paralysis, Sleep, Seal) are the converter's, not ROM text.
* `party.json`: lineup Chaz and Alys, empty inventory, no macros.
* `OUT/game`: the placeholder adventure, with placeholder ids replaced by imported ones (`PLACEHOLDER_IDS` in the script: the fighter is Chaz, the Cogwright Wren, the warden fight is `boss_00`, the sentinel fight the Carnivorous Tree, a tonic is a Monomate, Gear Salve a Repair-Kit, and so on), descriptions dropped, start lineup Chaz at level 1, and the placeholder's start money, vehicle field rules and encounter tables.
