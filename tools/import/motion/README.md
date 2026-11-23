# Field motion of the original

These scripts decode what moves in Phantasy Star IV's field maps (palette cycles, scroll rates, per-line waves, streamed tiles, conveyor belts, moving platforms, the load-time object, tile and palette changes by flag, and the field objects' movement) into data, record the original on the headless Genesis Plus GX harness to check the decoding frame by frame, and say what the engine can express. Everything they write stays in `source-material/import/motion/`, which git ignores; never commit it.

The schema, the counts, the checks and the coverage by map: `source-material/import/motion/SPEC.md` (written by `build.py`; local only, like everything in `source-material/`).

## Run

Needs the disassembly at `~/ps4-sega/psivrecomp/disasm/ps4disasm` with psivrecomp's `analysis/functions.json`, the USA ROM at `source-material/import/rom/psiv-usa.bin`, psiv-dump's map records (`~/opencode/psiv-dump/out/handoff/maps`), the maps import's `source-material/import/areas/meta/extras.json` (area ids), and for the recordings the capture harness (`tools/import/capture/README.md`) with its checkpoint `motavia_trees`.

```bash
python3 -I tools/import/motion/build.py targets                    # decode; writes work/*.json and targets.json
~/tools/venv/bin/python -I tools/import/motion/record.py           # about 20 s: 75 maps, 240 idle frames each
python3 -I tools/import/motion/build.py                            # about 1 min: decode, check, motion.json, SPEC.md
```

`record.py --only AREA,AREA` records some targets again; `--frames N` sets the length; `--state NAME` the starting checkpoint; `--targets FILE` another list (`targets_assets.json`: walks, which hold a pad direction through the recording with `pad`, and flag cases, whose `flags` it reads by name). The decoding is deterministic; so are the recordings.

`build_all.py` runs `build.py` after the first maps run; `convert_assets.py` turns `motion.json` into the asset manifest's map motion with `assets_motion.py` (ASSETS.md, "Field motion"), and `verify_assets.py ASSETS_DIR` checks that manifest against the recordings:

```bash
~/tools/venv/bin/python -I tools/import/motion/record.py --targets tools/import/motion/targets_assets.json
python3 -I tools/import/motion/verify_assets.py source-material/import/assets   # writes verification_assets.json
```

## How it works

* `asm.py`: the disassembly as data: labels, routine bodies, jump tables, constants, RAM names, build options, `dc` blobs. A named table's ROM address is found by looking its bytes up in the ROM between the nearest labels with known addresses.
* `m68k.py`: a small 68000 interpreter that runs a routine's source against a RAM image and the ROM, following calls into other routines' source. Flag tests are answered from a set of held flags; flag writes, decompression, DMA and VDP writes are logged instead of run. Every RAM write is logged.
* `maps.py`: per map, the map update list (walking the map header the way `GameMode_LoadFieldMap` reads it), the data manager list, the layout sizes, the palette pointer and psiv-dump's objects.
* `updates.py`: the 64 map update routines. Palette routines are played frame by frame for every setting of the flags they test and reduced to tracks (slots, steps, frames per step, global or entry clock); the others are read by pattern (scroll rates, bands, sine waves, streamed tiles, conveyors, flag setters).
* `managers.py`: the map data manager routines, played once per map that lists them with RAM set up as the loader leaves it (the palette buffer included, so a line copy shows), for every setting of the flags they test. The RAM they change becomes effects (palette, layout chunks, object slots, camera, flags) with the flags each needs.
* `objects.py`: the field object routines: what the first frame sets (mappings, move box) and which shared driver picks each step (random with or without a pause, a fixed course, a fixed facing, the leader, a velocity table), with the speed table.
* `transport.py`: the conveyor belts (animated chunk cells, the run-event's trigger boxes, the directions and the terminal flags that reverse them) and the moving platforms' tables.
* `record.py`: loads each target map from a field checkpoint as a door does (map id, start position from a door into it, `Game_Mode_Index` 8), sets the flags its routines need, clears any arrival dialogue and records CRAM, VSRAM, the horizontal scroll table, the camera and every object slot per frame.
* `verify.py`: the recordings against the decoding: every palette track frame by frame (global tracks at one fixed offset from the frame counter, entry tracks at some phase; routines that write the same slots played together), the waves' spread over lines, the movers' frames per step.
* `assets_motion.py`: `motion.json` as `maps.areas[]` palette tracks (on the pictures, layers and people), layers, frame runs and idle loops (called by `convert_assets.py`).
* `verify_assets.py`: the manifest's tracks (the people's against palette line 3), layer offsets, rates, bands and waves against the recordings.
* `capabilities.json`: what the engine can express today and the generic requests for the rest (read from the engine's docs; written by hand).
* `spec.py`: SPEC.md.

## What is written to the game's RAM

`record.py` writes the target's map id, start position, facing and party alignment, clears `Map_Load_Flags`, sets `Game_Mode_Index` to 8, and sets the event or temporary flags listed in the target (the ones a palette routine needs to cycle: `EventFlag_ZemaOldMan` for Vahal Fort, `EventFlag_WreckageSystem` for the Wreckage engine room). Nothing else.

## Limits

* The scroll-rate routines scale the camera's step while the leader walks; `build.py`'s recordings are idle, so they check the waves and bands but not the rates (`targets_assets.json`'s walks check three).
* `record.py` writes psiv-dump's door spawn (16-pixel units) into Map_Start_X_Pos and _Y_Pos (8-pixel units), so a recording arrives at half the door's position; the checks read the position it wrote.
* Objects move only while on screen; 240 idle frames catch the walkers near the start position.
* `MapDataMan_Dezolis` writes the world map's chunk patches through code the maps import already converts; here it shows no effect.
* The talk facing (`$F3` keeps it) is the disassembly's script documentation; the turn itself is not located in the code here.
