# Reference captures from the original

These scripts run Phantasy Star IV (USA) on Genesis Plus GX, the libretro core, without a window, drive it with scripted pad input, and write reference frames (PNG at 320x224 and 3x), battery saves, save states and battle logs. The run is deterministic: the same recipe from power-on gives the same frames, byte for byte. Captures, states and logs stay in `source-material/import/capture/`, which git ignores; never commit them.

The differences found between these frames, the converter's reconstructed UI frames and the remake: [source-material/import/capture/REPORT.md](../../../source-material/import/capture/REPORT.md) (local only, like everything in `source-material/`).

## Setup

Needs the core built as a dylib, and Python with Pillow and numpy. The ones used here (see `~/tools/INSTALLED.md`):

```bash
git clone --depth 1 https://github.com/libretro/Genesis-Plus-GX.git ~/tools/src/gpgx
make -C ~/tools/src/gpgx -f Makefile.libretro -j8
mkdir -p ~/tools/lib && cp ~/tools/src/gpgx/genesis_plus_gx_libretro.dylib ~/tools/lib/
python3 -m venv ~/tools/venv && ~/tools/venv/bin/pip install pillow numpy
mkdir -p source-material/import/rom
cp PATH/psiv-usa.md source-material/import/rom/psiv-usa.bin    # SHA1 bc7ff6d6...
```

`goto` reads the converted areas (`source-material/import/game_full/areas`, from `build_all.py`) and the map ids from the disassembly's `ps4.constants.asm` (`--disasm`, default `~/ps4-sega/psivrecomp/disasm/ps4disasm`).

## Run

```bash
~/tools/venv/bin/python -I tools/import/capture/capture.py > source-material/import/capture/run.log
~/tools/venv/bin/python -I tools/import/capture/compare.py --json > source-material/import/capture/compare.txt
```

The whole recipe takes about 13 seconds (56,000 frames). `--resume NAME` starts from a checkpoint state of an earlier run; `--stop NAME` ends at a checkpoint; `-e "cmd; cmd"` runs more commands after that, for exploring from a state (shots go to the same folder; use a subfolder name like `x/test`).

* `gpgx.py`: the libretro frontend (ctypes). Frame buffer, pad, 68K RAM (`r8`, `r16`, `r32`, `w8`), battery RAM, save states, optional audio capture to WAV.
* `capture.py`: plays a recipe. Its docstring lists the commands (`hold`, `tap`, `goto`, `talk`, `clear`, `until`, `encounter`, `fight`, `shot`, `shot2`, `checkpoint`, `load`, `party`, `battle`, `poke`, ...).
* `recipe.txt`: power-on to the captured screens, with the input written out. Section comments name the maps and what each step does.
* `nav.py`: `goto X Y` walks the leader to a cell of the import's grids (one cell per 16 px, the leader's feet, the same cells as `tools/import/opening.txt`), planning on the converted collision and treating a cell that does not let the leader through as blocked.
* `psivram.py`: the RAM map used (from `ps4.constants.asm`).
* `compare.py`: windows of the reconstructed frames looked for in the captures; with `--json`, every window found in every capture checked against `original-ui.json`. Writes `capture/compare/*.png` (reference, capture, difference).

## Colours

The core renders RGB565 from 4-bit channels. `gpgx.py` writes level4 x 18, so a normal Mega Drive level L is L x 36, the convention of `extract_ui.py` and `original-ui.json` (window fill `#00246C`, frame `#6C6C6C` and `#B4B4B4`, text `#FCFCFC`). Shadow and highlight levels come out as the odd multiples of 18.

## Reading RAM during a battle

68K RAM is read at any frame with `Emu.r8/r16` (`$FFxxxx` addresses, given as `xxxx`). `battle` prints the party's and the enemies' HP and battle stats; `fight` prints a line at every frame where an HP changes, for example:

```
@20894 enemy0 16->5 (-11); enemy1 16->4 (-12); enemy2 16->3 (-13) | actor 1 target -1 dmg [-1, -1, -1, -1, 0, 11, 12, 13, 0, 0] hits FFFFFFFFFF000000FFFF ...
```

* Party: `Character_Stats` `$F500` + `$80` x character id (0 Chaz, 1 Alys, 2 Hahn, ...); `curr_hp` `+$0E`, `max_hp` `+$10`, `curr_tp` `+$12`, the battle copies of the stats at `+$1A` (strength), `+$1D`, `+$20`, `+$23`, `atk_pow_battle` `+$26`, `dfs_pow_battle` `+$2A`.
* Enemies: `Enemy_Stats` `$4200` + `$80` x slot, same offsets. HP goes negative on the killing blow.
* `Battle_Heal_Damage_List` `$415A`: a word per fighter, party slots 0 to 4 then enemy slots 0 to 4; -1 for fighters not hit.
* `Fighters_Hit_Flags` `$4150`: a byte per fighter in the same order; 0 hit, 1 critical, `$FF` not targeted or missed.
* `Current_Actor_Index` `$4142` and `Current_Target_Index` `$4144`: 1 to 5 the party slots, 6 to 10 the enemy slots; target -1 for every enemy (Alys's boomerang).
* `Current_Party_Slots` `$F40A` (character ids), `Game_Mode_Index` `$EF00` (`$C` field, `$14` battle), `Battle_Routine_2` `$4108`.

The game mixes the VDP beam counter into its battle random numbers (`UpdateRNGSeed2`), so the core's timing, not the hardware's, decides each roll: the formulas can be checked against the logged numbers, but a given battle will not repeat on a console.

## What the recipe does not do

* The game over is reached with the recipe's only RAM write: every member's HP set to 1 before a battle on Motavia. PSIV has no game over screen of its own; the defeat window stays 120 frames, then the game resets to the SEGA logo.
* Commands in `fight` are C on everything: COMD, then the first command (attack) for every member.
