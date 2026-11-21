# Playthroughs of the imported game

Scripted runs of `game_full` (built by `build_all.py`), chapter by chapter in the original's order. Each script continues the one before it, so a chapter is played by concatenating the scripts:

```bash
cat tools/import/opening.txt tools/import/zio_fort.txt tools/import/ladea_nurvus.txt tools/import/zelan_dezolis.txt > RUN.txt
game/build/game_cli --data source-material/import/game_full --seed 2 --auto-battle --script RUN.txt --saves EMPTY_DIR
```

Battles are auto-battle (core's policy: revive and heal with techniques, otherwise the strongest damage ability). The scripts play to the original's own demands: rounds of battles near a town with a night at its inn after each, gear bought with the money those battles pay, Dimates and an Escapipe. Developer commands appear only as marked `SCAFFOLDING` lines, each with the reason. A refused Dimate on a member at full health (the Juza room) makes the run's exit code 3; it is not a failure of the chapter. Results are for rules version 14 (`origin/main` 6a96126).

## Chapters

| Script | From, to | Seeds of 1 to 16 that reach its end | Developer commands |
|---|---|---|---|
| `opening.txt` | New game to Rika at the Bio-plant | all 16 | none |
| `zio_fort.txt` | Aiedo, Kadary, Zio's Fort and Juza, Alys wounded at Krup, the Machine Center, the Land Rover to Ladea Tower | 13 (seed 9 falls on Motavia, seeds 5 and 6 to Juza) | none |
| `ladea_nurvus.txt` | Ladea Tower (Rune in his Ladea gear, Gy-Laguiah, the Psyco-Wand), Alys's death, the Land Rover to Zio's Fort, the barrier, Nurvus, Zio's defeat | 9 (seeds 4, 7, 11 and 14 fall to Gy-Laguiah) | `dev level` 24 at Ladea Tower (the script does not grind for it yet); `dev flag story.zio_nurvus on` for the Nurvus Zio (change 28) |
| `zelan_dezolis.txt` | The Mota spaceport, Zelan (Wren, the Canceller), the Chaos Sorcerer, the crash landing (Raja), Ryuon, Tyler (snowfield rounds, silver gear), Tyler's grave, the Landale, the Dezolis spaceport, Kuran to the first Dark Force | 7 reach Dark Force on Kuran F3 (seeds 1, 3, 8, 10, 12, 15, 16); seeds 2 and 13 fall on Kuran F1 | none |

**Furthest point:** the first Dark Force on Kuran F3, on 7 of 16 seeds, now without the level scaffolding the Kuran chapter needed under rules version 13 (it raised the party to 36 because changes 31 and 32 doubled his physical skills). The party arrives at levels 21 to 26 and loses: Dark Force (4,540 HP) takes about 200 to 600 damage in two or three rounds while his Burstroc and Phonon Maser deal about 120 to every member a turn, which is the ROM's damage (`neutral_affinity`, INTEGRATION.md's evidence for 31). Winning needs more levels or a party that plays his weaknesses (anti-evil, water); auto-battle spends turns on basic attacks and on Res at an android. Without any developer command the furthest point is Ladea Tower's entrance (13 of 16).

Levels reached without developer commands, with the ROM's experience tables (change 26): about 8 to 9 at the Bio-plant (Rika joins at 1 and catches up within a few battles, her table is the cheapest), 15 to 16 at Juza and Ladea Tower, 21 to 26 at Kuran. The rules version 13 runs reached the same places a few levels higher on core's placeholder curve.

## What changed with rules version 14

* The scripts grind longer: three more rounds outside Tonoe before its basement (seeds 4 and 11 fell there), six more rounds outside Kadary before Zio's Fort, six rounds on the snowfield outside Tyler and a silver helm and mantle before Kuran.
* The menu after the Alshline's chest is gone: opening a chest now runs its flag hooks (change 29).
* The Kuran levels are gone. The Ladea levels stay: they were never an engine workaround, and the floors beat a party of 16 to 17.
* Enemy hits deal half of what they did (`neutral_affinity` 100) and the encounter grace is back (9 steps), so early chapters are easier per battle; the ROM's experience tables make every level dearer.

## Converter fixes the playthroughs found

* Maps: talk points were placed beside floor reached only through an exit cell, where the party cannot stand (the rusted door of Tonoe's storage room could not be talked to, so Gryz could not open it). The party now talks from floor it reaches, an object none of whose cells passes takes a wall next to it, and an object standing on an exit cell (Tyler's grave, the rusted door, the rock that seals Birth Valley) takes that cell when the rest of its door stays reached. Tyler's grave could not be opened before, so the Landale was out of reach.
* Maps: the rest of a door an object stands on now opens with the flag the object's event sets (the hangar under Tyler's grave with `story.tyler_grave`, Tonoe's basement with `story.tonoe_door_open`), and the world maps' doors that appear or go with a flag (the spaceports, the Machine Center, The Edge, Garuberk Tower, Gumbious) follow it (`require_flag`, `block_flag`). The Air Castle's port closes on `story.lashiec`.
* Maps: objects the map data managers clear by flag (Alys at the academy, Hahn before the basement, Rune at Molcum, the petrified Zema) come and go with it (`solid: "while_active"`).
* Events: the map updates that set a story flag from chest flags (`MapUpdate_ZelanCanceller`, `MapUpdate_StrengthTwChests`, `MapUpdate_CourageTwChests`) were not converted, so the Canceller never set `story.canceller` and the spaceship's sabotage never came. They are flag hooks now.
* Events: `RunEvent_CrashLanding` is polled only by `ZelanSpace`, the flight backdrop the sabotage cutscene puts the party on, which is no area here; the story stopped after the Chaos Sorcerer. A backdrop's triggers are now polled by the map its flight leaves from.
* Events: run-events whose cells are an exit row (the Landale's launch row in the hangar, both Anger Tower tops) were not hooked; they are step hooks on the floor beside those cells now.
* Events: aftermath triggers (Lashiec, D-Elm-Lars, the Climate Center, the ending) waited for the next entry into their area; they are flag hooks that fire once. Money changes and tests and the 21 equipment changes are script commands now (Rune joins wearing his Ladea gear).
* Events: the disassembly's conditional assembly is read as the English cartridge builds (`ps4.options.asm`), so Japanese-only code no longer leaks into the scripts (a doubled Megid, a dialogue that does not exist, an unknown condition).
* Battle: the fourteen properties are elements, so instant death, enemy basic attacks and every elemental hit read the ROM's property; skills attack, heal and roll with their row's stat; equipment drops; the fortress Zio's opening turns; enemy-first ambushes; fusions, Fract Ooze's split, self-destruction, Reinforce.
* Routes: `opening.txt` skipped Grandfather Dorin, so Rune (level 17) carried the party through Tonoe's basement, the Bio-plant and Zio's Fort, and Gryz never joined; the Land Rover then refused the party. The script now meets Dorin as the original requires.

## Blockers and requests (INTEGRATION.md change list)

* 28: the Psyco-Wand used on the fortress Zio (boss_06) turns him into Zio 2, but the wand is equipment and core's equipment `use` cannot carry `transform`, so the Nurvus Zio cannot be won (the script sets his flag).
* 35: the fusions' exact counts (two Zol Slugs, one Arthropod, one Blade Right and one Haken Left).
* 36, 37, 38: Commnd Ball's Detonation removing its flanks; equipment use at the piece's power; armor that sets an affinity.
* 39: the data check walks as if every talk point stood, so Hahn and the basement blocks cannot stand in their corridors.
* 40, 41, 42, 43: the strength byte as a stat (enemy copies keep the average, not the spread); physical party skills reading the weapon's element; Defend for the physical element alone; the grace restarting after each battle.
* Not engine blockers: Dark Force on Kuran and Gy-Laguiah at Ladea Tower are lost on levels and tactics; the next chapters (the Ice Digger and Dezolis after Kuran) have no script yet.
