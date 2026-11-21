# Battle data import

`convert_battle.py` turns the battle data of Phantasy Star IV (USA) into the ten core files ([core/README.md, "Data formats"](../../core/README.md#data-formats)) and a game data directory around them, so `game_cli --check` can load the result. Python 3 standard library only. Converted data stays in `source-material/`, which git ignores; never commit it.

```bash
python3 -I tools/import/convert_battle.py --dump PSIV_DUMP/out/handoff --rom PATH/psiv-usa.md [--out source-material/import]
make -C game
game/build/game_cli --check source-material/import/game --core source-material/import/core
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

## What maps directly

* Techniques (40), skills (54), enemy skills (112), vehicle skills: cost, uses, target, power and threshold bytes as stored. A heal's power is the ROM value, since the remake's heal formula is the original's. Damage resisted by defense becomes `physical_damage`, the rest `elemental_damage`.
* Items: heal power is the item's power plus its second value, the original formula at the average roll. Telepipe and Escapipe, Ryuka and Hinas are `travel` effects.
* Enemies (153): HP, agility, dexterity, defense, experience and meseta as stored; strength is the enemy's attack value (the remake's physical attack stat). The eight action slots and up to four condition overrides as stored. Basic attacks that poison or paralyze roll against 112, the constant in `Effect_DoPhysicalAttack`.
* Encounters: the 504 regular formations as `formation_NNN` (the game's formation number, bank × 128 + slot) and the 27 boss formations as `boss_NN` (the event battle index). Awareness, escape rating and drop rate are the formation header bytes; enemies are read up to the record's end marker, as the game does.
* Characters: join level, stats at that level, starting techniques and skills, starting equipment, techniques and skills learned by level (all at level 50 or below). Strength is the strength stat and defense the agility stat, which is what the original adds equipment to for attack and defense.
* Equipment (130): strength bonus plus attack bonus as strength, agility bonus plus defense bonus as defense, mental, agility and dexterity bonuses. Who can wear a piece is exact: each piece's category is the list of characters its bitmask names.
* Combos: every component sequence of the ROM's combo table that the remake can hold, in table order, longer recipes first.
* Statuses: poison, paralysis, sleep and seal follow docs/research/original-battle-rules.md (paralysis removes sleep, ends at round end on enemies only, counts toward defeat; sleep wakes on an even roll each round; seal survives defeat; agility and dexterity to 1).
* Rever revives with a quarter of maximum HP and every other revive with all of it (`BattleObj_Rever`).
* Prices in `game.json` are the ROM prices; join levels are the ROM's.

## What is approximated

* Elements. The remake has four; the original fourteen properties. Heat is fire, chill is water, shock is electric, and gale is the physical property, which also stands in for every property the remake has no element for (energy, gravity, anti-evil, psychic, efess and the rest). So Tsu, Megid, Gra and laser attacks deal gale damage, and every weapon whose element is physical or unmapped has element gale (the battle log shows "(gale)" on plain weapon hits). Affinity is 50 × property, so normal (2) is 100.
* Status resistance is exact against the remake's roll: 100 - 25 × property. The property is the element the abilities that inflict the status use most: psychic for sleep and seal, efess for poison and paralysis. The fixed properties enemy basic attacks use were not traced.
* Damage scale: in the ROM a normal property multiplies damage by 2/4, where the remake's normal 100 multiplies by 1, so remake hits land about twice as hard before defense. That is a formula question for core, not something the data can fix.
* The remake has no magic defense: enemy mental is the mental stat, armor magic-defense bonuses are dropped, and magic-defense-up effects raise mental. Enemy skills that use strength roll their damage and status rolls with the remake's single physical stat or mental.
* Stats at a level: the ROM stores absolute values per level; the remake has base + growth × (level - 1) in whole numbers. Base and growth are exact at the join level and the closest whole-number slope up to level 50.
* Skill uses grow with level per character in the ROM; the remake has one count per skill: the uses its earliest learner has when it learns it (1 for skills nobody learns).
* Enemy skills are skills with 99 uses, which seal does not block (the original's enemies ignore seal except in an AI condition).
* An enemy skill with no effect the remake can express (instant death, splitting, calling help, waiting, element barriers) is kept in its slots so the enemy still spends those turns, with a harmless placeholder effect (cure poison on itself). 16 such skills.
* Human-only and android-only targets become any ally.
* Item and technique powers of 0 on an elemental or heal effect are written as 1 (the remake's minimum); this touches Sar and Th.Grid.

## What is missing

* Instant death and android death, element resistance up, restore stats, stats +20, wake-up bit semantics beyond curing sleep, and Medic PW: party abilities and items with only these effects are left out (Brose, Vol, Savol, Feeve, Explode, Eliminat, Diem, Spark, Death, Holyword, Dthspell, Negatis, Crash, Medic PW, Ataraxia, Pengu-Feed, N-Spher) and so are the combos built on them (Holocaust, Black Hole, Circuitbrk, Purfylight, Lethal Img).
* Silent Wave, Shootinstr and Destruct: their components (Phonon, Burstroc, Posibolt, Megid) are not learned by level by anyone, so the remake's loader would refuse the recipes. A 4-member combo keeps only its first order; the remake allows one recipe per set of abilities.
* AI conditions the remake has no condition for are dropped (58 entries): adjacent empty slot, adjacent particular enemies, three Xe-A-Thouls, ambush, Nightmare.
* Use effects of equipment (Wood Cane, Psyco-Wand, Flame Sword and 10 more), weapon death-on-hit, armor elements, dual wielding and two-handed weapons. Slot mapping: weapons to `weapon`, shields to `arms`, headgear and rings to `head`, body armor to `body`.
* Full Heal effects (Regen, Sol-Dew, Repair-Kit) on a living target: they are written as a full revive.
* 59 formation drops that are equipment or key items; enemy formation placement and name groups; elements of enemy basic attacks; vehicle skill uses carried between battles.
* The map-to-formation tables (`Battle_EnemyFormationIndexes`, `Battle_FormationIndexes`): areas are the placeholder's here.
* Key items and field-only items (vehicles, rings, the Aero-Prism and the like) are not battle data and are not written.

## Placeholder values (not in the ROM data read here)

* `rules.json`: `surprise_rounds` 1 is the disassembly reading (an ambush queues one side for one round); `rest_revives` true is unmeasured (FLD-035).
* `difficulties.json`: only `original`. The game has no difficulty setting.
* `text_en.json`: the placeholder's English templates plus status lines written by the converter. Status names (Poison, Paralysis, Sleep, Seal) are the converter's, not ROM text.
* `party.json`: lineup Chaz and Alys, empty inventory, no macros.
* `OUT/game`: the placeholder adventure, with placeholder ids replaced by imported ones (`PLACEHOLDER_IDS` in the script: the fighter is Chaz, the warden fight is `boss_00`, a tonic is a Monomate, and so on), descriptions dropped, start lineup Chaz at level 1, and the placeholder's start money, vehicle field rules and encounter tables.
