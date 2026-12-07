# Battle animations of the original

These scripts play Phantasy Star IV (USA) on the headless Genesis Plus GX harness (`tools/import/capture`), make the game perform every battle action, record each one frame by frame and turn the recordings into data: sprite sheets, one 60 Hz timeline per action, and a mapping from the converted ability ids. Everything they write stays in `source-material/import/anim/`, which git ignores; never commit it.

What the game does and how the data is laid out: `source-material/import/anim/SPEC.md` (local, written by hand from the disassembly and the recordings).

## Run

Needs the capture harness and its checkpoint `motavia_trees` (`tools/import/capture/README.md`, run `capture.py` once), the converted data (`source-material/import/core`, from `build_all.py`), the disassembly at `~/ps4-sega/psivrecomp/disasm/ps4disasm` with psivrecomp's `analysis/functions.json`, and `clang` (for `hook.c`).

```bash
PY=~/tools/venv/bin/python
# four recorders at once, about 4 minutes; each needs its own --tag
$PY -I tools/import/anim/record.py --tag a --only tech,skill,combo,attack,reaction,vehicle,system &
$PY -I tools/import/anim/record.py --tag b --only item,enemy/8,enemy/9 &
$PY -I tools/import/anim/record.py --tag c --only enemy/0,enemy/1,enemy/2,enemy/3 &
$PY -I tools/import/anim/record.py --tag d --only enemy/4,enemy/5,enemy/6,enemy/7 &
wait
$PY -I tools/import/anim/build.py       # sheets, animations.json, ability_map.json, the drafts, RECONCILE.md, COVERAGE.md
$PY -I tools/import/anim/verify.py      # the timelines drawn again and compared with the frames
$PY -I tools/import/anim/to_schema.py [--data GAME_DATA]   # battle_animation.json and the asset plan for the sample's built schema
$PY -I tools/import/anim/install.py --dir source-material/import/assets --dir source-material/import/assets_full
```

`install.py` builds a hard-linked copy of each directory with the scripts, the recorded sheets (`effects/anim/`) and the figures the poses need (`figures/anim/`), adds them to `assets.json` and swaps the copy in (the old directory stays as `DIR.prev-anim`). `convert_assets.py` merges the same into a new art import. Then `--check-assets` (`docs/battle-animation.md`).

To compare the sample with the recordings frame by frame, `validate.py` previews each party action with `preview anim` and `anim seek`, takes a shot of every Nth script frame and writes contact sheets and scores to `source-material/import/previews/anim/`. The run swaps in a copy of the layouts' styles with `dev_draw` 0, so the previewer's frame ruler and track list (most of a 320x224 frame) stay off the shots; `--sample` is an absolute path and `--data` the game data the scripts are for:

```bash
$PY -I tools/import/anim/validate.py --assets DIR --sample /abs/path/to/Psiv.Sample.dll [--data GAME_DATA] [--only tech.,combo.] [--step 4]
```

`record.py --list` prints the party's sequences; `--only PREFIX,PREFIX` picks some; a sequence with a complete `meta.json` is kept unless `--force`. One recorder alone (no `--only`) takes about 12 minutes. The same commands give the same frames on this core.

## Files

* `hook.c`: write handlers for the core's work RAM banks (built to `source-material/import/anim/build/hook.dylib`). They hold chosen bytes at a value while the game writes them, log writes to watched addresses, and keep a copy of RAM as it was at the end of the game's last main-loop pass that reached the screen.
* `rec.py`: the harness's emulator with those hooks and the core's VDP memory (VRAM, CRAM, VSRAM, registers).
* `psiv.py`: ids, battle object names, labels and tables from the disassembly and the ROM.
* `battle.py`: brings the game into a battle with a chosen party and formation, replaces a round's turn order and commands, and records frames with everything each shows.
* `record.py`: the catalog of sequences.
* `build.py`, `verify.py`, `to_schema.py`: the data.
* `sheetlib.py`: the recorded pictures in the art import's colour levels (the emulator's are multiples of 36), and the figure sheets with recorded pictures appended, which `to_schema.py` plans and `install.py` draws.
* `install.py`, `validate.py`: into an asset directory, and against the recordings.

## What is written to the game's RAM

The recordings are the game's own animation, timing, damage and messages. The writes that set a sequence up are listed in its `meta.json` under `setup`:

* the party slots, and each member's HP and TP (999), status, hands and skill list, before the battle loads;
* the next battle's formation (the 16 bytes of `Enemy_Formation_Data`, held while the game copies the one it drew), or `Event_Battle_Index` for an event battle, and `Battle_Priority` (normal, surprise, ambush);
* an enemy's HP (9999 to outlive a technique, 1 to fall), a member's HP or status (to fall, or to be revived), the inventory's first slot (for an item);
* an enemy's eight ability slots and its AI bytes, so that it uses one ability;
* the round's turn order and command data, the frame before the first turn runs: who acts, with what, on whom.

## Outputs

Under `source-material/import/anim/`:

* `frames/CATEGORY/NAME/`: `0000.png` ... (320 by 224, one per frame; a frame equal to the one before it is a hard link), `strip.png` (a contact sheet), `trace.json.gz` (per frame: battle objects, fighters, sprite table, palette changes, scroll, sounds, window rectangles, the pictures of members and enemies) and `meta.json` (start frame, frame count, the ROM ids, the setup writes).
* `sheets/NAME.png` and `sheets.json`: a grid per battle object, member and enemy with every picture it showed, in the palette it had; the last cell is empty.
* `animations.json`: the timelines.
* `ability_map.json`: converted ability, item, enemy action, combination and attack ids to animation ids; `to_schema.py` writes it again from the core data of `--data` (default `game_full`), so the scripts follow the battle import's current ids.
* `battle_presentation.draft.json`, `assets_effects.draft.json`: the same in the sample's presentation table vocabulary.
* `battle_animation.json`, `battle_animation.assets.json`, `battle_animation.report.json`: the same as the sample's battle animation scripts (`docs/battle-animation.md`) at 59.92 Hz, what `install.py` adds to an asset directory (effects, figure sheets and poses), and the coverage with what the schema could not take.
* `RECONCILE.md`, `COVERAGE.md`.

Sounds: each script plays the sounds its take recorded, but a miss's and a felled enemy's (`sfx_attack_miss`, `sfx_enemy_killed`), which are the sample's `miss` and `enemy_down` event cues and play when the event happens. A script with sounds of its own turns the `hit`, `heal` and `status` event cues off (its sound is the action's), and `critical` too when it plays the slasher's whoosh itself (the audio import's `critical`); `miss` and `enemy_down` stay on everywhere.
