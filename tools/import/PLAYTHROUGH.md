# Playthroughs of the imported game

Scripted runs of `game_full` (built by `build_all.py`), chapter by chapter in the original's order. Each script continues the one before it, so a chapter is played by concatenating the scripts:

```bash
cat tools/import/opening.txt tools/import/zio_fort.txt tools/import/ladea_nurvus.txt tools/import/zelan_dezolis.txt > RUN.txt
game/build/game_cli --data source-material/import/game_full --seed 1 --auto-battle --script RUN.txt --saves EMPTY_DIR
```

Battles are auto-battle (core's policy: revive and heal with techniques, otherwise the strongest damage ability). The scripts play to the original's own demands: rounds of battles near a town with a night at its inn after each, gear bought with the money those battles pay, Dimates and an Escapipe. Developer commands appear only as marked `SCAFFOLDING` lines, each in front of a blocker the change list of [INTEGRATION.md](INTEGRATION.md) names.

## Chapters

| Script | From, to | Seeds that reach its end | Developer commands |
|---|---|---|---|
| `opening.txt` | New game to Rika at the Bio-plant | 15 of 1 to 16 (seed 7 falls in the Bio-plant) | none |
| `zio_fort.txt` | Aiedo, Kadary, Zio's Fort and Juza, Alys wounded at Krup, the Machine Center, the Land Rover to Ladea Tower | 10 of 1 to 12 (seed 7 in the opening, seed 3 on Zio's Fort F4) | none |
| `ladea_nurvus.txt` | Ladea Tower (Rune, Gy-Laguiah, the Psyco-Wand), Alys's death, the Land Rover to Zio's Fort, the barrier, Nurvus, Zio's defeat | seed 1 | `dev level` 22 at Ladea Tower; `dev flag story.zio_nurvus on` for the Nurvus Zio (change 27, 28) |
| `zelan_dezolis.txt` | The Mota spaceport, Zelan (Wren, the Canceller), the Chaos Sorcerer, the crash landing at Raja's temple | seed 1 | none |

Levels reached without developer commands: about 9 at the Bio-plant, 13 to 14 when leaving Aiedo, 16 to 17 at Juza and Ladea Tower. The original's join levels (Gryz 6, Demi 12, Wren 20) put its party a little lower, since its experience table asks more than core's placeholder curve (change 26).

## Converter fixes the playthroughs found

* Maps: talk points were placed beside floor reached only through an exit cell, where the party cannot stand (the rusted door of Tonoe's storage room could not be talked to, so Gryz could not open it). The party now talks from floor it reaches, and an object none of whose cells passes (a door in its doorway, a keeper behind a counter that holds the shop, an extra walled in) takes a wall next to it: 1,312 talk points instead of 1,237, 156 without a cell instead of 231.
* Events: the map updates that set a story flag from chest flags (`MapUpdate_ZelanCanceller`, `MapUpdate_StrengthTwChests`, `MapUpdate_CourageTwChests`) were not converted, so the Canceller never set `story.canceller` and the spaceship's sabotage never came. They are flag hooks now.
* Events: `RunEvent_CrashLanding` is polled only by `ZelanSpace`, the flight backdrop the sabotage cutscene puts the party on, which is no area here; it had no hook, and the story stopped after the Chaos Sorcerer. A backdrop's triggers are now polled by the map its flight leaves from, and a flags-only trigger that nothing blocks fires once, blocked by the first flag its event sets.
* Routes: `opening.txt` skipped Grandfather Dorin, so Rune (level 17) carried the party through Tonoe's basement, the Bio-plant and Zio's Fort, and Gryz never joined; the Land Rover then refused the party. The script now meets Dorin (Rune leaves, Gryz joins and opens the basement door) as the original requires.

## Blockers (engine changes, INTEGRATION.md change list)

* 27, 28: the Nurvus Zio (boss_06) opens with Mag.Barrir and Nightmare and turns into Zio 2 when the Psyco-Wand is used on him. Without both, his Black Wave fells one member a turn from the first round and the battle cannot be won.
* 29: a chest's flag starts its flag hook only when the field settles again; the scripts close a menu after the Alshline's and the Canceller's chests.
* 23 (open): flag hooks that fire once. Lashiec's aftermath, D-Elm-Lars's aftermath, the Climate Center's after-battle scene and the ending stay load hooks and wait for the next entry into their area.
