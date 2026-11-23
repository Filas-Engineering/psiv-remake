# Fast checks

Shows the remake's screen at a parity checkpoint in about 5 to 8 seconds, beside the original's. Nothing is played in real time and no window opens. Use these tools to check a layout, converter, text or timing change before you run a full build and the parity gate.

Run every command from the repository root with `~/.psiv-venv/bin/python -I`. Outputs go to `source-material/import/fast/` (ignored by git, never commit it). The default paths come from three variables:

* `PSIV_BIN`: the sample build. Default: `~/Code/psiv-remake-rules/bindings/monogame/Psiv.Sample/bin/Debug/net10.0`.
* `PSIV_TREE`: the converter tree. Its `source-material/import/game_full` and `assets_full` are the defaults for `--data` and `--assets`, and its `tools/import/convert_ui.py` is the default converter. Default: `~/Code/psiv-remake-integrate`.
* `PSIV_PARITY`: the parity tool and its recorded runs. Default: `~/Code/psiv-remake-import`.

## Commands

| To | Run |
| --- | --- |
| List the checkpoints | `tools/import/fast/fast_shot.py --list` |
| Show one or more checkpoints | `tools/import/fast/fast_shot.py s09_save/saved s12_battle_commands/command_bar` |
| Use other data or another build | add `--data DIR`, `--assets DIR` or `--bin DIR` |
| Put staged files over the assets or the data | add `--overlay DIR` or `--data-overlay DIR` |
| Run `convert_ui.py` alone, diff its output, then show checkpoints | `tools/import/fast/fast_ui.py s09_save/saved` (add `--converter FILE` to run your own copy) |
| Learn a scenario's key presses again on this build and data | `tools/import/fast/fast_shot.py --learn s09_save` |

For each checkpoint, `fast_shot.py` prints these lines:

* `MARK.remake.png`: the remake's screen.
* `vs original`: the percentage of pixels that differ from the original's recorded `MARK.orig.png`, by more than 24 levels on a channel (the parity tool's tolerance).
* `vs previous`: the percentage of pixels that changed since the last run, with the path of `MARK.prev.png`.
* `sheet`: `MARK.diff.png`, three panels: original, remake, and the remake dimmed with the differing pixels in red.
* `at`: where the run found the game (screen, area, cell), next to where the parity run found it. `OFF ROUTE` means the screen, the area or the names of the open windows are not the same. Run `--learn` for that scenario.

## How it works

* `shot/` is the sample's own headless script player, plus `shot FILE.png` lines. When the script reaches a `shot` line, that frame is drawn from the recording surface's draw list, at the layout's resolution. The result matches the window run's screenshot pixel for pixel: 0 differing pixels on `s01_opening/title` and `s09_save/saved`. `shot/` loads the sample from `--bin` at run time. `fast_shot.py` builds it into the cache again (in about 2 seconds) when the sample or `shot/` changes.
* The script is the parity run's pass-2 script, `runs/SCENARIO/remake.txt`, which holds the setup and every learned key press. `fast_shot.py` cuts the script after the checkpoint's `shot` line and changes each other `shot` line to `wait 1`, so the timing stays the same. A headless replay plays about 3,000 frames a second, so the setup is not a cost and the remake needs no saved state.
* At startup, about 14 of the 19 seconds go to the map pictures (`assets/maps`). The run reads a symlinked asset directory that has only the maps of the checkpoint's area. If the game is in another area at the checkpoint, the run adds that area's maps and runs again. Map pictures change no rule and no timing.
* For a `dev: on` scenario, the overlay sets the styles' `dev_draw` to 0, so the DEV badge does not appear in the diff.
* `--learn` runs the parity tool's two headless passes (`parity/remake.py`) with no map pictures. It takes 15 to 20 seconds, compared with about 60 seconds with every map. The script goes to `source-material/import/fast/runs/`, and `fast_shot.py` then uses it before the parity runs.

## Limits

* A checkpoint must be in a recorded parity run: a `remake.txt` for the script and a `MARK.orig.png` for the original. To get a new checkpoint, play its scenario once with `parity/gate.py`.
* The learned key presses fit the build and data they were learned on. A change before the checkpoint that changes the timing (a dialogue page more, a menu step) can move the run. The `at` line catches most of these cases, and `--learn` fixes them.
* The drawing comes from private fields of the sample's `RecordingSurface` (`_ops`, `_pixels`). If the sample changes them, `shot/` stops with an error that says so. Text in a system font (not a bitmap font) is not drawn. The imported data uses bitmap fonts for every role.
* A screen that draws the map picture of an area other than the leader's needs `--all-maps`, which adds about 14 seconds.
* `fast_ui.py` stages only `ui/*.json`. The text tables are merged into `game_full/text` by `build_all.py`, and the fonts are drawn by `convert_assets.py`. To try those files, write them to a directory and pass it with `--data-overlay` or `--overlay`.
