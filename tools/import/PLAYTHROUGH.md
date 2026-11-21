# Playthroughs of the imported game

Scripted runs of `game_full` (built by `build_all.py`), chapter by chapter in the original's order. Each script continues the one before it, so a chapter is played by concatenating the scripts:

```bash
cat tools/import/opening.txt tools/import/zio_fort.txt tools/import/ladea_nurvus.txt tools/import/zelan_dezolis.txt > RUN.txt
game/build/game_cli --data source-material/import/game_full --seed 2 --auto-battle --script RUN.txt --saves EMPTY_DIR
```

Battles are auto-battle (core's policy: revive and heal with techniques, otherwise the strongest damage ability). The scripts play to the original's own demands: rounds of battles near a town with a night at its inn after each, gear bought with the money those battles pay, Dimates and an Escapipe. Developer commands appear only as marked `SCAFFOLDING` lines, each with the reason. Results are for rules version 13 (`origin/main` 6f4feb7).

## Chapters

| Script | From, to | Seeds that reach its end | Developer commands |
|---|---|---|---|
| `opening.txt` | New game to Rika at the Bio-plant | 15 of 1 to 16 (seed 5 falls in the Bio-plant) | none |
| `zio_fort.txt` | Aiedo, Kadary, Zio's Fort and Juza, Alys wounded at Krup, the Machine Center, the Land Rover to Ladea Tower | 13 of 1 to 16 (seed 5 in the opening, seed 3 in Zio's Fort, seed 7 to Juza) | none |
| `ladea_nurvus.txt` | Ladea Tower (Rune in his Ladea gear, Gy-Laguiah, the Psyco-Wand), Alys's death, the Land Rover to Zio's Fort, the barrier, Nurvus, Zio's defeat | seeds 2 and 4 of 1, 2, 4 | `dev level` 24 at Ladea Tower; `dev flag story.zio_nurvus on` for the Nurvus Zio (change 28) |
| `zelan_dezolis.txt` | The Mota spaceport, Zelan (Wren, the Canceller), the Chaos Sorcerer, the crash landing (Raja), Ryuon, Tyler's grave, the Landale, the Dezolis spaceport, Kuran to the first Dark Force | seeds 2 and 4 reach Dark Force; seed 1 falls in the hangar | `dev level` 36 before Kuran (changes 31, 32) |

**Furthest point:** the first Dark Force on Kuran F3 (seeds 2 and 4). The party loses to him: his Flare Shot and Phonon Maser are physical skills, which rules version 13 lets deal twice the ROM's damage (changes 31 and 32). Without developer commands the furthest point is Ladea Tower's entrance (13 of 16 seeds).

Levels reached without developer commands: about 9 at the Bio-plant, 13 to 14 when leaving Aiedo, 16 to 17 at Juza and Ladea Tower. The original's join levels (Gryz 6, Demi 12, Wren 20) put its party a little lower, since its experience table asks more than core's placeholder curve (change 26).

## Converter fixes the playthroughs found

* Maps: talk points were placed beside floor reached only through an exit cell, where the party cannot stand (the rusted door of Tonoe's storage room could not be talked to, so Gryz could not open it). The party now talks from floor it reaches, an object none of whose cells passes takes a wall next to it, and an object standing on an exit cell (Tyler's grave, the rusted door, the rock that seals Birth Valley) takes that cell when the rest of its door stays reached. Tyler's grave could not be opened before, so the Landale was out of reach.
* Maps: the rest of a door an object stands on now opens with the flag the object's event sets (the hangar under Tyler's grave with `story.tyler_grave`, Tonoe's basement with `story.tonoe_door_open`), and the world maps' doors that appear or go with a flag (the spaceports, the Machine Center, The Edge, Garuberk Tower, Gumbious) follow it (`require_flag`, `block_flag`). The Air Castle's port closes on `story.lashiec`.
* Events: the map updates that set a story flag from chest flags (`MapUpdate_ZelanCanceller`, `MapUpdate_StrengthTwChests`, `MapUpdate_CourageTwChests`) were not converted, so the Canceller never set `story.canceller` and the spaceship's sabotage never came. They are flag hooks now.
* Events: `RunEvent_CrashLanding` is polled only by `ZelanSpace`, the flight backdrop the sabotage cutscene puts the party on, which is no area here; the story stopped after the Chaos Sorcerer. A backdrop's triggers are now polled by the map its flight leaves from.
* Events: run-events whose cells are an exit row (the Landale's launch row in the hangar, both Anger Tower tops) were not hooked; they are step hooks on the floor beside those cells now.
* Events: aftermath triggers (Lashiec, D-Elm-Lars, the Climate Center, the ending) waited for the next entry into their area; they are flag hooks that fire once. Money changes and tests and the 21 equipment changes are script commands now (Rune joins wearing his Ladea gear).
* Battle: the fourteen properties are elements, so instant death, enemy basic attacks and every elemental hit read the ROM's property; enemy skills attack with the stat their row names (`attack_stat`); equipment drops; the fortress Zio's opening turns; enemy-first ambushes.
* Routes: `opening.txt` skipped Grandfather Dorin, so Rune (level 17) carried the party through Tonoe's basement, the Bio-plant and Zio's Fort, and Gryz never joined; the Land Rover then refused the party. The script now meets Dorin as the original requires.

## Blockers (INTEGRATION.md change list)

* 31, 32: the ROM's normal property is 2; rules version 13 takes a hit without an element at the divisor (property 4), and physical skills cannot name an element, so 54 physical skills deal twice the ROM's damage (Dark Force's Flare Shot and Phonon Maser, the Command Ball's Detonation, Air Slash, the Acid Breaths). This stops the Kuran chapter.
* 28: the Psyco-Wand used on the fortress Zio (boss_06) turns him into Zio 2. Core's `transform` is the user's own, so the Nurvus Zio cannot be won.
* 34: `grace_steps` never ends, so the maps import leaves the 10 grace steps out.
* 29: a chest's flag starts its flag hook only when the field settles again; the scripts close a menu after the Alshline's and the Canceller's chests.
* 33: Defend leaves hits with an element alone.
