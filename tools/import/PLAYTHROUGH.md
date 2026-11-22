# Playthroughs of the imported game

Scripted runs of `game_full` (built by `build_all.py`), chapter by chapter in the original's order, from the new game to the staff roll. Each script continues the one before it, so the story is played by concatenating the scripts:

```bash
cat tools/import/opening.txt tools/import/zio_fort.txt tools/import/ladea_nurvus.txt tools/import/zelan_dezolis.txt \
	tools/import/dezolis_kyra.txt tools/import/kyra_df2.txt tools/import/df2_df3.txt tools/import/df3_elsydeon.txt \
	tools/import/reunion_anger.txt tools/import/edge_ending.txt > RUN.txt
game/build/game_cli --data source-material/import/game_full --seed 9 --auto-battle --script RUN.txt --saves EMPTY_DIR
```

`origin/main`'s own `game_cli` (f83e4d4 and later) runs every script; the only developer commands are the balance scaffolds listed below (`# SCAFFOLD: balance`). Build `game_full` with `PSIV_IMPORT_STILL_TOWNSPEOPLE=1` for these runs: with the walking townspeople, `game_cli`'s `walk X Y` takes minutes or spins (INTEGRATION.md, 66). Random battles are auto-battle (core's policy, or a macro named on `autobattle on|random NAME`); battles aboard the Ice Digger and the Hydrofoil play the `aboard` macro (N-Spher, X-Burst; `autobattle on aboard` around each drive). The bosses are fought with macros the scripts build in the field menu, like a player of the original: a first-round macro for buffs (Barrier, Deban, War Cry, the Psyco-Wand), then `fight` rounds. A step that cannot be paid for, has no target or would be refused takes core's automatic choice for that member. Between walks the scripts heal with items and techniques the field menu refuses on a member at full health or keeps unused; those refusals make the run's exit code 3 and are not failures. The party is saved and restored around the Elsydeon cave and the Anger Tower's top by the converted events (`party save`, `party restore`).

A chapter counts as reached when its closing `status` shows the field in the area the chapter ends in.

## Chapters

| Script | From, to | Seeds 1 to 16 that reach its end: before | rules push | retuned | shut doors | named macros | scaffolds | scaffolds, rules 15 |
|---|---|---|---|---|---|---|---|---|
| `opening.txt` | New game to Rika at the Bio-plant | 16 | 15 | 15 | 15 | 15 | 15 | 15 |
| `zio_fort.txt` | Zema to the Land Rover at Ladea Tower | 15 | 15 | 15 | 15 | 15 | 15 | 15 |
| `ladea_nurvus.txt` | Ladea Tower (Gy-Laguiah), Alys's death, Nurvus and its Zio | 12 | 3 | 14 | 15 | 14 | 14 | 11 |
| `zelan_dezolis.txt` | Zelan to Kuran's Dark Force | 10 | 1 | 11 | 14 | 14 | 14 | 10 |
| `dezolis_kyra.txt` | Reshel to Kyra | 10 | 1 | 11 | 14 | 14 | 14 | 10 |
| `kyra_df2.txt` | The Esper Mansion to the second Dark Force | 6 | 0 | 4 | 3 | 1 | 12 | 9 |
| `df2_df3.txt` | The Gumbious crater to the third Dark Force | 2 | 0 | 2 | 0 | 0 | 11 | 8 |
| `df3_elsydeon.txt` | Meese, Rykros, the towers, the Elsydeon | 0 | 0 | 0 | 0 | 0 | 10 | 6 |
| `reunion_anger.txt` | The reunion and the Anger Tower | 0 | 0 | 0 | 0 | 0 | 10 | 6 |
| `edge_ending.txt` | Rykros, The Edge, The Profound Darkness, the staff roll | 0 | 0 | 0 | 0 | 0 | 4 | 2 |

Scaffolds, rules 15: the same scripts after `origin/main` 92d233f (rules version 15: enemy attack stat, skill uses by level, revive options) and the rules 15 battle data (6e68c4a), the still-townspeople build of that tree. More seeds stop early: the Nurvus Zio (2), Nurvus's Balduel and Blauzen (2), Kuran's Dark Force (1); then the Air Castle (1), the third Dark Force (1), Le-Faw-Gans in the Courage Tower (2) and The Profound Darkness (4); seeds 5 and 11 reach the staff roll. The scaffold levels below were set on the rules 14 data and are not yet retuned.

## Arrivals on door cells (6c3a847)

The scripts walk onto the door cells again and talk at every shut door first (Zema's and Meese's story doors too), and leave Zema for Birth Valley by (30,11) (its (31,11) exit cell is gone). Every seed now stops in Tonoe's basement: arriving on B2 lands the party on the 2x2 stairs block (28..29, 52..53) whose only floor neighbours are a dead-end corridor, and `walk` will not step across the block's other exit cells (an exit cell is passable only as the goal), so the walk to the B3 stairs has no path, and a single step north is itself an exit back to B1. Request (engine or maps): a party standing on a door crosses that door's own cells without being sent through it (or the arrival cell is the door's inner edge), as the original lets it walk off. Chapter numbers are not re-measured on this build yet.

## Performance

`opening.txt` (762 lines, seed 1, `--auto-battle` on, as every chapter run), timed per line by driving `game_cli` one line at a time (wall time to the next prompt), on `origin/main` 92d233f with the rules 15 data:

| Build | Total | plain `walk` (count, s) | `walk` with battles | `walk` into another area | talk, face, rest, menus, shops (all) | autosaves |
|---|---|---|---|---|---|---|
| still townspeople, `step_timing` `exact`, saves on | 29 s | 393, 19.3 | 78, 7.9 | 56, 1.8 | under 0.3 s | 201 (every first entry of an area since the last one) |
| the same, saves off (no `--saves`) | 29 s | 393, 19.4 | 78, 7.9 | 56, 1.8 | under 0.3 s | none |
| the same, `step_timing` `ticks` | 30 s | 387, 19.2 | 81, 8.2 | 59, 2.5 | under 0.3 s | 197 |
| wandering townspeople (the normal build) | stopped at 120 s on line 76 | 34, 78.9 | 12, 37.5 | 5, 3.8 | 0.03 s | 35 |
| the earlier engine and data (the w1 build) | 1.5 s (script mode) | | | | | |

Walking is the whole cost: about 50 ms a walk with still townspeople (2.3 s with walkers) against about 2 ms before; battles, events, saves and the menus cost nothing measurable. A `sample` of the still build during the opening puts 90% of the time in `Session::tickField` → `pathActors` → `actorsHere` → `actorHome` → `GameConfig::actorDef`, a lookup of every actor by name (string compares) on every tick of every step.

## Balance scaffolds

The scripts cover the converted content to the credits; battle fidelity is verified apart against the real game. Where a static script cannot play a climb as a player would (heal when hurt, keep technique points for the boss), a marked scaffold stands in: `dev level MEMBER N  # SCAFFOLD: balance`, which sets the level and rests the member (hit and technique points, skill uses, statuses, revives). The climbs before these bosses use core's choice (plain `autobattle on`), and the boss fights keep their macros; no data is changed. The levels are the best levels the scripts' own grinding reaches at that point on seeds 1 to 16 (Lashiec, the Xe-A-Thouls, the second Dark Force), two to three above it (the third Dark Force, Sa-Lews), and 70 at The Profound Darkness (60 and 65 win on 0 and 1 of the seeds that reach him, 70 on 4). They are not yet checked against a real player's levels from the emulator harness (no recorded playthrough there).

| Script | Before | Lines | Levels | Without it |
|---|---|---|---|---|
| `kyra_df2.txt` | the Xe-A-Thouls | 5 | Chaz 35, Rika 38, Rune 33, Wren 33, Kyra 34 | with Lashiec's: 0 through `kyra_df2.txt` |
| `kyra_df2.txt` | Lashiec | 5 | Chaz 37, Rika 40, Rune 35, Wren 35, Kyra 36 | (with the Xe-A-Thouls') |
| `kyra_df2.txt` | the second Dark Force | 5 | Chaz 38, Rika 41, Rune 36, Wren 36, Kyra 36 | 3 through `kyra_df2.txt` |
| `df2_df3.txt` | the third Dark Force | 4 | Chaz 50, Rika 52, Rune 47, Wren 47 | 1 through `df2_df3.txt` |
| `df3_elsydeon.txt` | Sa-Lews | 4 | Chaz 50, Rika 54, Rune 46, Wren 46 | 1 through `df3_elsydeon.txt` |
| `edge_ending.txt` | The Profound Darkness | 5 | Chaz 70, Rika 72, Rune 66, Wren 66, Hahn 70 | 0 staff rolls (65: 1) |

28 lines. Removed: De-Vars's (no seed lost without it). `auto_policy` `expected` (a copy of the data with `rules.json` `auto_policy: "expected"`, no `auto` hints) as the non-scaffold alternative for the climbs: 16, 16, 13, 13, 12, 10, 9, 9, 9 and 3 with every scaffold, and 3 through `kyra_df2.txt` without the Xe-A-Thouls' and Lashiec's (0 with `power`); it saves technique points on the climbs but loses more seeds earlier, so the data keeps `power`. Where seeds stop with the scaffolds: The Profound Darkness (6), the Air Castle's halls (1), Le-Faw-Gans in the Courage Tower (1), the second Dark Force (1), a Biter Fly on Dezolis (1), Nurvus (1) and the Bio-plant (1); seeds 5, 7, 11 and 16 reach the staff roll.

Before: the branch's converters before the rules push, on the scaffold runner (`dev vehicle_wins`, `dev party add`), seeds 1 to 16 (the older table, on an earlier build, had 16, 16, 16, 16, 16, 14, 10, 8, 8 and 5). Rules push: the converters on the rules push and `origin/main`'s `game_cli`, with the scripts tuned to the easier numbers. Retuned: the same data with the scripts played like the original asks for now (no scaffold): the battle drops sold for ceramic mail at Aiedo, rounds of battles in Ladea's first hall (Rune reaches Rever), the Dezolis spaceport's snowfield, Garuberk Tower's first hall and the island cave; towers climbed with attacks (an auto macro) so techniques and skills are left for the boss; Moon Dews, Dimates and status cures carried and used between walks; boss macros on each boss's weakness (Githu and Giwat on Gy-Laguiah, Githu and Gifoi on Zio, St. Fire and Githu on Dark Force, Nathu, Nafoi and Efess on Lashiec, Telele, Nathu and Nawat on the second Dark Force, Nathu and Nawat on the third). Where seeds stop now: Kuran's Dark Force (3, close fights), Garuberk Tower and the second Dark Force (5), Lashiec (3), the third Dark Force (2), Sa-Lews in the Courage Tower (2), the Bio-plant (1) and the Nurvus Zio (1).

Shut doors: the integrated converters with the doors shut as the original keeps them (`build_all.py` with `PSIV_IMPORT_STILL_TOWNSPEOPLE=1`, `origin/main` a0656b0's `game_cli`). The scripts talk to each sliding door (the elevators of the Bio-plant, the Climate Center, Kuran, Nurvus, Garuberk Tower) and walk one cell on to its exit; they walk the extra cell into Zema's four doors, which open with `story.igglanova_zema`, and skip Zema's inn on the way to Molcum, locked until then. Meese's shop with Moon Dews stays closed until the second Dark Force, so `kyra_df2.txt` buys none. Every seed that beats the second Dark Force stops at the Gumbious crater: after `story.dark_force2` all eight of its door cells close on Dezolis and the middle of the door is plain floor, so the crater cannot be entered (converter request below). Where the others stop: Garuberk Tower's climb (5) and its second Dark Force (3), the Air Castle's halls (2) and Lashiec (2), Kuran's Dark Force (1), the Bio-plant (1).

Named macros: `origin/main` 7d5abd3 (an auto macro named on `autobattle on|random NAME` is kept every round, each step falling back to core's choice, a fallen member's included; saves with vehicle steps load) and the Gumbious entrance fixed (c63c8f4). Every `set auto NAME` became `autobattle on NAME` and every unnamed `autobattle on|random` while a macro is active names it, so the climbs keep their macro for the whole battle. Before, the save's own auto macro stopped when a member fell and core's choice (techniques, heals) finished that battle; that rescue is gone, and the attack-only climb macros (the Air Castle's inner castle, Garuberk Tower, Nurvus) now lose whole battles: seeds stop at the inner castle's Spectors and Frostsabers (5), Garuberk Tower's climb (4), Lashiec (3), the third Dark Force (1), the second Dark Force (1), Nurvus (1) and the Bio-plant (1). Tried and dropped: core's choice on the climbs (every seed then reaches the bosses with too few technique points: 8 of 8 lose to the second Dark Force), Kyra's Medice and Rika's Gires in the climb macros (the bosses then lack them), a macro naming only some members (the others attack).

Levels after the retune: 16 to 17 at Gy-Laguiah (Rune 20 to 21 after Ladea's first hall), 19 to 22 at the Nurvus Zio, 25 to 30 at Kuran's Dark Force, 33 to 38 at Lashiec, 37 to 41 at the second Dark Force, 43 to 47 at the third, 44 to 52 at Sa-Lews.

**Furthest point, before the rules push:** the staff roll after The Profound Darkness, on 9 of seeds 1 to 48 (7, 9, 10, 14, 16, 30, 35, 44 and 45), on an earlier build with the scaffolds; after it, no seed of 1 to 16 passes Kuran's Dark Force but seed 8 (stopped in `kyra_df2.txt`). The final boss's converted fight was checked apart from the chain: its third form opens with MEGID on every seed (a copy of the data with the first two forms at 900 HP, `battle_cli --encounter boss_26 --opening enemy_first`, 8 of 8), as the original's 78 of 78.

Levels reached before the rules push: 17 to 18 at Gy-Laguiah, 20 to 21 at the Nurvus Zio, 27 to 28 at Kuran's Dark Force, 32 to 39 at Lashiec, 36 to 40 at the second Dark Force, 42 to 44 at the third, 47 to 50 at the Rykros towers, 58 to 63 at The Profound Darkness.

## Boss tactics

* Juza: Gires from Rika and Hahn on whoever is hurt most, Gifoi, attacks; Dimates in the fort.
* Gy-Laguiah (2,580 HP, weak to water and anti-evil): ceramic mail (paid for by the sold drops) sets fire to 50 against his Firebreath; Barrier, Deban and War Cry first; Githu (Tsu before Chaz learns it), Giwat, Gires, attacks; Demi's Medic Pw before the room. The macros are made at the top, after the climb's level-ups. At the Climate Center: Barrier and Deban, then Flare, Nawat, Githu, Sar and Raja's Rever.
* Nurvus Zio: Rika swings the Psyco-Wand from the bag in the first macro (a piece step) while Demi casts Barrier and Gryz cries; then Githu, Gifoi, Gires and Demi's Dimates on whoever is hurt most; paralysis and poison cured before the room; Nurvus crossed with attacks so the techniques are left for him.
* Kuran's Dark Force (4,540 HP, weak to anti-evil and efess): Wren's Barrier, Rika's Deban and Raja's St. Fire, then Githu, Flare, Nawat, Rika's Sar and Raja's Rever on whoever falls (Res otherwise); silver shields and mail from Tyler, the ceramic pieces sold.
* The Xe-A-Thouls (three of 1,520 HP): a group hit makes all three cast Thndrblast (`hit_by_group`), so single-target techniques only: Barrier and Deban first, then Githu, Nafoi, Flare, Gisar and Kyra's Medice.
* Lashiec (6,383 HP, weak to fire): Barrier, Deban, Efess and Kyra's Nafoi first, then Flare, Nathu, Rune's and Kyra's Nafoi and Gisar (Nawat, the automatic fallback, is resisted); the inner castle is crossed with attacks and Rune's Gigra (an auto macro); heals between the walks to the Xe-A-Thouls.
* The second Dark Force (7,524 HP): Barrier, Deban, Kyra's Telele (his strength, which Lightshowr reads, down), Nawat and Nathu, then Flare, Nawat, Nathu, Gisar and Kyra's Medice (it heals Wren too); Garuberk Tower levelled in its first hall and climbed with attacks, Rever, Dimates and cures between walks (Meese's shop with Moon Dews opens only after him).
* The third Dark Force (8,240 HP): Barrier, Deban, Nathu and Efess, then Flare, Gisar, Nathu and Nawat; Moon Dews, Rever, cures and Dimates before; the island cave with attacks so Chaz keeps his technique points.
* Sa-Lews answers attacks with Legeon and De-Vars answers techniques with Disrupt Arm: Barrier or Deban first, then Nathu, Nawat, Gisar and Moon Dews.
* The carnivorous trees grow back for good: the party runs, as in the original.
* Ryre (Alys's illusion at the top of the Anger Tower, 420 HP): Chaz alone, auto-battle; Re-Faze's offer refused, so he teaches Chaz Megid without a fight (`Event_ReFaze`).
* The Profound Darkness (8,240, 9,240 and 12,999 HP; each form changes at half health, on its own turn): Barrier, Deban, Efess and Nawat in round 1; attacks and Nawat for eight rounds; then four-round cycles of Megid with attacks and Nawat, Gisar and Gires, and Barrier and Deban again; last, `fight` with Megid, Flare and Nawat, a Moon Dew and Rever for whoever is down. Trimates before the room; The Edge crossed with attacks (an auto macro) so Chaz keeps his technique points; a hundred rounds on Rykros first.

## Converter fixes the playthroughs found

Late chapters:

* Maps: map data managers are played for every setting of the flags they test, so compound tests, `move.w d0` clears and absolute clears gate objects. The reunion's five companions at the Mota spaceport stand there only after `story.reunion`, each until picked; the five greeters only between the Elsydeon and the reunion; 57 talk points changed gates (Kadary's inn while the student is ill, Zema's rocks before Rika joins, the Vahal Fort robots, the Tonoe door). The old reading also ran past `rts` into the next routine (Uzo's house took the rappy cave's `story.sekreas_reason`).
* Events: `Event_PickingFifthCharacter` converted per companion (greeting, question, the leaving member's goodbye, the swap, the picked flags), so the reunion works without an engine command (was request 54).
* Events: a technique written to a numbered slot is learned (`move.b #TechID_Megid, $61(a0)`): Chaz learns Megid when he refuses Re-Faze.
* Scripts: the five rings from the tower chests worn; Monomates instead of Gisar on the Strength Tower's floors (11 of 12 seeds then beat De-Vars, from none); heals before the third Dark Force and between The Edge's parts; a hundred rounds on Rykros and a fight plan for The Profound Darkness after the final boss verification (9 of 22 wins, from 1); the bosses' macros deleted after their fights so the last chapter has room for six; Jut's purchases cut to what the money allows, so the night at the inn is never refused.

Earlier rounds:

This round:

* Battle: vehicle skills read the vehicle's strength byte (every vehicle skill row names stat code 1), N-Spher's death roll included, and vehicles carry the record's magic defense (`loc_77AE`); before, Napalm attacked with mental 1. Th.Grid's power is 0, a vehicle's attack reads the energy property, the first Zio has his Black Wave (the battle verification).
* Maps: vehicles roll for battles at 1 in 32 per step, as the game runs (`tst.b` on the word `Vehicle_Index` skips the 1-in-128 branch).
* Battle: the rules options of ae44b48 ([README.md](README.md), "Measured rules"), the strength-byte copies in thousandths, items that roll the spread; Vision's raise by Hahn's name byte, the first Zio's counted turns, Siren's Barrier by its strength byte (the battle verification's findings).
* Maps: Garuberk Tower's eyeballs swap the walls in (`MapDataMan_GaruberkTowerPart2` and `Part6` decompress other layouts while a temporary flag holds), as changes by flag; without them the tower could not be crossed.
* Maps: the Gumbious entrance leads to B2 after the second Dark Force (`AdjustGumbiousMap`), as a load hook; before, the world map's patch closed the door for good.
* Maps: maps with an Escapipe exit in their header are dungeons (the Air Castle's hub and boss rooms), so the Escapipe works there and leads back to the spaceport.
* Maps: talk points beside their object stay plain talk points instead of actors drawn off the object's cell.
* Events: the first flight to Rykros plays `Cutscene_Rykros` at the landing (`loc_64C1E`); the academy basement's Xanafalgue runs off (`FieldObj_Xanafalgue`).
* Scripts: inns where the original's party would rest (Zema after the Bio-plant), items and techniques between walks, Wren's Recover, longer rounds of battles where the original's levels are higher (outside Tonoe, the Dezolis spaceport, the Air Castle, the island cave, Rykros), boss macros deleted after use (eight macros at most).

Earlier rounds: the vehicles' battles and their physical property; the ROM's normal property and Defend; the grace after battles; the run-event triggers that set `Event_Index` twice; event battles the party may run from; talk points beside floor reached only through an exit cell; doors objects stand on; the world maps' appearing doors; chest map updates; the English cartridge's conditional assembly; Grandfather Dorin before Tonoe's basement.

## Blockers and requests (INTEGRATION.md change list)

* 66: `walk X Y` around wanderers and with solid actors (the walking townspeople are off for the chapter runs).
* 65: an enemy's strength byte apart from its attack word.
* 55: doors that shrink on the world map (`closed_tile` not adopted yet).
* ~~Found with the shut doors~~ (fixed in c63c8f4): the Gumbious entrance on Dezolis is a ring of eight exit cells around floor, and with `story.dark_force2` every one of them closes (`block_flag`), so after the second Dark Force the crater, and `AdjustGumbiousMap`'s way to B2, cannot be reached; the middle cells the shrunken door keeps need exits (or the ring's inner cells stay open).
* ~~Found by the retune (engine): a save holding a macro with a vehicle step does not load~~: fixed in 7d5abd3.
* Found by the retune (engine): a named auto macro now keeps every step every round (7d5abd3). The plan a player of the original follows on a climb is attacks until the battle turns, then techniques and heals; a named macro with a switch to core's choice once a member falls (the save's auto macro's own stop rule, kept on the named path) or core's choice for members the macro does not name would let the climbs keep both the boss's resources and the party alive.
* Found by the retune (to check against the original): Demi's Medic Pw has a `revive` effect on `all_allies`, which reaches only living members, so it never revives; a Rever whose default target is a fallen android turns to a living member and is lost ("has no target").
