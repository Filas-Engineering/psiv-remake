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

* Techniques (40), skills (54), enemy skills (112), vehicle skills: cost, uses, target, power and threshold bytes as stored. A heal's power is the ROM value, since the remake's heal formula is the original's. Damage resisted by defense becomes `physical_damage`, the rest `elemental_damage`.
* Instant death (Brose, Vol, Savol, Explode, Eliminat, Diem, Spark, Death, Holyword, Dthspell, Negatis, Crash, N-Spher, the enemies' Cyanicbomb, Spark, Vol and Dthspell, and the combos Holocaust, Black Hole, Purfylight and Lethal Img) is `instant_defeat` with the ROM threshold. An enemy is `vulnerable` when any of its death properties (holyword, brose, biological, mechanical, destroy) is nonzero: the story bosses (Dark Force, Profound Darkness, Zio, Lashiec, Juza and the rest) are immune, while event fights against ordinary kinds (Igglanova, Carnivorous Tree, the Zombies, Spector, Servants, Dominators, D-Elm-Lars, Chaos Sorcerer) are not, as in the ROM.
* Creature kinds: an enemy with a mechanical property is a `machine`, one with a holyword property a `spirit` (the two never meet), the rest `living`. Demi and Wren (profession android) are machines. Death effects take the kind of their element: biological `living`, holyword `spirit`, mechanical `machine`; brose and destroy reach every kind.
* Human-only and android-only target codes (4 to 7) put `kinds: living` or `kinds: machine` on every effect: Res, Rever, the mates and Moon-Dew pass the androids by, Repair-Kit only reaches them.
* Fallen machines stand up with 1 HP after a win or an escape (`machine_recover_hp`, `Battle_AndroidRecover`).
* Summons (`EnemyInit_Igglanova`, `EnemyInit_Tower`, `loc_14CBE`): Igglanova, Guilgenova, Tower and Commnd Ball start with their side slots hidden and fill one when it is free (`free_slot_beside`), with the enemy the formation placed there at full HP: Xanafalgue, Gicefalgue, Float Mine. Their encounters list the summoner alone. A FLOATMINE flank of Commnd Ball starts in view, as the init routine leaves it.
* Merges: two Zol Slugs fuse into a Meta Slug at full HP (`ally_present` Zol Slug, `merge`); the partner leaves without rewards.
* Boss forms: Profound Darkness 1 and 2 take the next form (`next_form`) at that form's full HP. Carnivorous Tree, which refills itself whenever it falls (`loc_27644`), is an encounter with `replace_fallen`.
* AI conditions: empty slot beside (`free_slot_beside`), ambush (`ambushed`), C-Ray Tube between Sat.Minions and the minions beside it (`ally_present` of the other), two Zol Slugs (`ally_present`), three Xe-A-Thouls hit by a group ability (`hit_by_group`). The trailing no-op condition and the one testing a flag nothing sets never hold in the ROM and are left out (Zio's Nightmare override is one: it never fires). Repeated entries are written once.
* Enemy skills the per-enemy routines run: ChargCnnon, Explosion and Detonation deal their damage; Waiting does nothing (a no-op that spends the turn); Canceling (Profound Darkness 3) and the Psyco-Wand strip every stat change (`strip_modifiers`); Zio's Black Wave is instant death at threshold 0 (the ROM makes no roll).
* Medic PW: cures poison, paralysis and sleep on every human ally, stands the fallen up and heals (its battle object; effect $17 itself is a no-op). Ataraxia wakes the party and heals.
* Items: heal power is the item's power plus its second value, the original formula at the average roll. Moon-Dew revives with a quarter of maximum HP, Sol-Dew and Repair-Kit with all of it. Telepipe and Escapipe, Ryuka and Hinas are `travel` effects.
* Key items and souvenirs (Alshline, Eclpstorch, Aero-Prism, Controlkey, Canceller, Rykr-Ring, Pennant, Woodcarvin) and Pengu-Feed are items under their in-game names, with a no-op effect on the user, so a chest, a shop or an event can name them. The vehicles are not items.
* Equipment `use` (`Character_DoItem`): Wood-Cane, Psyco-Wand, Flamesword, Thundrclaw, Tornddaggr, Dream-Rod, Guard-Rod, Laco-Rod, Swift-Helm, Moonslashr, Pow-Shield, Mahlaydggr and Mahlayshld cast their row at no cost.
* Weapons that kill on a hit (Genocyclaw, Shadwblade, Elsydeon) have an attack ability with physical damage and `instant_defeat` at the weapon's threshold and element kind; weapons that put to sleep on a hit (Stun Shot, Dream-Rod, Defeat Axe) apply sleep.
* Enemies (153): HP, agility, dexterity, defense, experience and meseta as stored; strength is the enemy's attack value (the remake's physical attack stat). The eight action slots and up to four condition overrides as stored. Basic attacks that poison or paralyze roll against 112, the constant in `Effect_DoPhysicalAttack`.
* Encounters: the 504 regular formations as `formation_NNN` (the game's formation number, bank × 128 + slot) and the 27 boss formations as `boss_NN` (the event battle index). Awareness, escape rating and drop rate are the formation header bytes; enemies are read up to the record's end marker, as the game does.
* Characters: join level, stats at that level, starting techniques and skills, starting equipment, techniques and skills learned by level (all at level 50 or below). Strength is the strength stat and defense the agility stat, which is what the original adds equipment to for attack and defense.
* Equipment (130): strength bonus plus attack bonus as strength, agility bonus plus defense bonus as defense, mental, agility and dexterity bonuses. Who can wear a piece is exact: each piece's category is the list of characters its bitmask names.
* Combos: every component sequence of the ROM's combo table that the remake can hold, in table order, longer recipes first.
* Statuses: poison, paralysis, sleep and seal follow docs/research/original-battle-rules.md (paralysis removes sleep, ends at round end on enemies only, counts toward defeat; sleep wakes on an even roll each round; seal survives defeat; agility and dexterity to 1).
* Prices in `game.json` are the ROM prices; join levels are the ROM's.

## Measured rules (`rules.json`)

* `surprise_rounds` 1: `Battle_OrderTurns` queues only one side after a won or lost opening and clears `Battle_Priority` at its end, so the next round is normal.
* `rest_revives` true: the inn (`RecoverStats`, `DoCharRecovery`), the recovery spots and the house rest set HP, TP and every skill use to full and clear every status bit, both death bits included, for each party slot.
* `machine_recover_hp` 1: `Battle_AndroidRecover` clears the android death bit and sets HP to exactly 1 after a victory and after a successful escape; defeat goes to the title.

## What is approximated

* Elements. The remake has five; the original fourteen properties. Fire is heat, water chill, electric shock, anti-evil and efess holy (efess matches the enemies' anti-evil property in 43 of 153 enemies, more than any other kept element), and gale is the physical property, which matches energy, gravity and the death properties better than any other kept element does. So Tsu, Megid, Efess and Laco-Rod deal holy damage, and Gra, lasers and Flare gale. Affinity is 50 × property, so normal (2) is 100.
* Damage scale: in the ROM a property multiplies damage by property / 4, so a normal one halves it; the remake's normal 100 multiplies by 1, so remake hits land about twice as hard before defense. Elemental damage also subtracts the target's mental where the ROM subtracts magic defense. Both are core changes (below). A level-40 party loses to the three Xe-A-Thouls in one Thndrblast round because of them.
* Status resistance is exact against the remake's roll: 100 - 25 × property. The property is the element the abilities that inflict the status use most: psychic for sleep and seal, efess for poison and paralysis. The fixed properties enemy basic attacks use were not traced.
* The remake has no magic defense: enemy mental is the mental stat, armor magic-defense bonuses are dropped, and magic-defense-up effects (Barrier) raise mental. Enemy skills that use strength roll their damage and status rolls with the remake's single physical stat or mental.
* Instant death rolls the remake's way (mental against mental against the threshold); the ROM rolls the ability's stat against the target's resistance stat times its property. One `vulnerable` flag and the kind stand in for five properties: biological death also reaches the 8 spirits and 6 living enemies whose biological property is 0, brose death the 9 enemies whose brose property is 0, destroy death Haunt, Spector and the Carnivorous Tree.
* Stats at a level: the ROM stores absolute values per level; the remake has base + growth × (level - 1) in whole numbers. Base and growth are exact at the join level and the closest whole-number slope up to level 50.
* Skill uses grow with level per character in the ROM; the remake has one count per skill: the uses its earliest learner has when it learns it (1 for skills nobody learns).
* Enemy skills are skills with 99 uses, which seal does not block (the original's enemies ignore seal except in an AI condition).
* Summoners stand at formation position 0, so they fill one side slot (position 1) where the ROM fills either side of the middle slot: at most one summoned enemy at a time. Commnd Ball summons Float Mine (the flank of formation 292) also in formation 293, whose flanks are FLOATMINE.
* Fract Ooze turns into four Jr. Oozes at half HP and leaves without rewards; it is written as a summon of one Jr. Ooze while it is at half HP or below, so the Fract Ooze stays.
* Profound Darkness changes form at half HP; `next_form` fires at 0, so forms 1 and 2 have half their ROM HP (4120 and 4620), which takes the same damage to move on.
* Zol Slugs fuse whenever another Zol Slug lives; the ROM needs exactly two Zol Slugs and nothing else.
* The ambush condition reads core's `ambushed`, which core sets after a Party first opening; the ROM sets the bit on an Enemy first opening (`loc_B62A`, `bset #3` when `Battle_Priority` is negative). See the core changes.
* Equipment use casts with the wearer's stats: mental for damage, strength for stat raises (the ROM uses the item's own power byte and raises by a fixed 32, 48 or 64). Only the wearer can use it; in the ROM any member can use any piece, worn or in the bag.
* Medic PW and Ataraxia heal with power 1 (the ROM's power 0) and Medic PW revives at 1 percent before the heal.
* Item and technique powers of 0 on an elemental or heal effect are written as 1 (the remake's minimum); this touches Sar and Th.Grid.

## What is missing

* Feeve (element resistance up): it writes the innate water property byte of the target, not the battle one, so it does nothing in the battle it is cast in; it is left out.
* Fusions of two different enemies (Arthropod and Wiredine into Life Deleter, Blade Right and Haken Left into Twin Arms) and Infant Worm turning into a Sand Worm when alone: `merge` needs a partner of the user's own id. Their overrides are left out (28 condition entries, with Profound Darkness's half-HP change written as `next_form`), so these enemies attack instead.
* Self-destruction: Float Mine's Explosion and Vopal Sphere's Cyanicbomb remove the user without rewards, and Commnd Ball's Detonation removes both its flanks; the remake deals the damage and everyone stays.
* Instant death on the party: core gives party members no `vulnerable` flag, so the enemies' death skills and Zio's Black Wave always meet immunity.
* Lashiec's Reinforce (all seven stats +20, once at 25% HP) is a no-op that spends the turn: an ability's stat raise moves by the user's strength, which would be far more than 20.
* The Psyco-Wand turning the fortress Zio into its weak form; Zio's scripted openers (Mag.Barrir, Nightmare); Zio's last Black Wave ending the battle; the forced Enemy first opening with a scripted first move of Zio, Dark Force 1 and 2, Profound Darkness 1 and Carnivorous Tree (`$EE87`). These are event behavior.
* Eclpstorch's battle use (flat 32 damage to every enemy, efess, never used up): remake items are used up, which would lose the key item, so it does nothing.
* Silent Wave, Shootinstr, Destruct and Circuitbrk: nobody learns Phonon, Burstroc, Posibolt, Megid or Hijammer by level (the starting skills and level tables never name them), so core's loader refuses the recipes (14 sequences). A 4-member combo keeps only its first order; the remake allows one recipe per set of abilities.
* Full heal on a living target (Regen, Sol-Dew, Repair-Kit): a single-target revive must aim at a fallen ally, so they only revive.
* Equipment drops (59 formation drops): core drops only items. Armor elements (Ceramic, Zircon, Psy and Elastic pieces, the rings), dual wielding and two-handed weapons. Slot mapping: weapons to `weapon`, shields to `arms`, headgear and rings to `head`, body armor to `body`.
* Enemy formation placement and name groups; elements of enemy basic attacks.
* The map-to-formation tables (`Battle_EnemyFormationIndexes`, `Battle_FormationIndexes`): the map converter writes them; areas here are the placeholder's.

## Core changes these need

Exact changes, for core's owner; the converter writes the data they would read.

1. Damage scale. `formulas::damage`: multiply by `affinity / 200` instead of `/ 100`, and give a physical hit without a weapon element affinity 100 (Defend 50) instead of 100 (Defend 25). With data at 50 × property this is the ROM's property / 4 for every hit, Defend's property 1 included. Bump `kRulesVersion`.
2. Magic defense. A `magic_defense` stat (enemies: byte 11 of the ROM record; equipment: the magic-defense bonus) that elemental damage subtracts in place of the target's mental, and that magic-defense-up effects raise.
3. Instant death on the party: `vulnerable` for characters (party.json), or party members vulnerable by default. Better still, the ROM's rule: an effect field naming the element whose affinity scales the roll, with affinity 0 as immunity, in place of the flag and the kinds.
4. `ambushed`: set on an Enemy first opening, not Party first (`loc_B62A`), and keep the flag until an ambush, hit-by-attack, hit-by-ability or hit-by-technique override reads it, as the ROM clears the whole reaction byte then.
5. `merge` with a partner of another id: an enemy field `merges_with` (enemy id) naming the partner; and a transform with no partner (`merge` when `merges_with` is empty, or a `transform` effect) for Infant Worm.
6. `next_form_at` (percent of maximum HP, default 0) so a form changes at half HP as Profound Darkness does; the converter would then write the ROM HP.
7. Encounter gaps: `null` entries in an encounter's `enemies` as free formation positions, so a summoner stands in the middle with both sides free.
8. A `split` effect (the user leaves without rewards and N enemies of its `summons` take free positions) for Fract Ooze, and a `self_destruct` flag on an ability (the user leaves without rewards after it) for Explosion and Cyanicbomb.
9. A fixed `power` on an ability's `modify_stat` raise, for Reinforce (+20 to all) and the equipment raises (+32, +48, +64).
10. Items that are not used up (`consumed: false`) for Eclpstorch; equipment `use` with the piece's own power as the actor stat, usable by any member from the bag.
11. The combo loader's castability check counting abilities a character can gain outside the level table (a character field listing them, as events and `teach` items give them), for Silent Wave, Shootinstr, Destruct and Circuitbrk.
12. Elemental affinities on armor (the piece sets that element to property 1, affinity 50).
13. Equipment drops.

## Placeholder values (not in the ROM data read here)

* `difficulties.json`: only `original`. The game has no difficulty setting.
* `text_en.json`: the placeholder's English templates plus status lines written by the converter. Status names (Poison, Paralysis, Sleep, Seal) are the converter's, not ROM text.
* `party.json`: lineup Chaz and Alys, empty inventory, no macros.
* `OUT/game`: the placeholder adventure, with placeholder ids replaced by imported ones (`PLACEHOLDER_IDS` in the script: the fighter is Chaz, the Cogwright Wren, the warden fight is `boss_00`, the sentinel fight the Carnivorous Tree, a tonic is a Monomate, Gear Salve a Repair-Kit, and so on), descriptions dropped, start lineup Chaz at level 1, and the placeholder's start money, vehicle field rules and encounter tables.
