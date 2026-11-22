"""SPEC.md for source-material/import/motion/: the schema of motion.json, the counts, the checks against the
recordings and the coverage by map. Written by build.py."""
from __future__ import annotations

from collections import Counter

SCHEMA = """\
## motion.json

```
{
  "source", "schema", "frame_rate_hz": 59.92, "color_format",
  "routines": {
    "map_updates":   [MapUpdate],     # MapUpdateJmpTbl, 64 entries, run every field frame
    "data_managers": [DataManager],   # MapDataManagerJmpTbl, 160 entries, run once at map load
    "object_types":  [ObjectType],    # FieldObjectsJmpTbl, by type word ($4 x index)
    "platforms":     [Platform]
  },
  "maps": {AREA: Map},                # every map of FieldMapPtrs (dummy pointers left out), by area id
  "capabilities": {...},              # tools/import/motion/capabilities.json: what the engine can express
  "counts": {...}
}
```

Colours are the Mega Drive's `$0BGR` words as the game writes them (`$0EEE` white); `#RRGGBB` at level x 36
(the capture harness's convention) is `md_color` in `updates.py`. Frames are 59.92 Hz field frames.
Palette slots are `[line, index]` (line 0-3, index 0-15). Cells are the import's 16 px cells; a chunk is
32 px (2 x 2 cells), `chunk_cell` its column and row in the layout.

### MapUpdate

`index`, `hex`, `label` (the disassembly's), `line` (1-based in ps4.asm), `kind`:

* `palette_cycle`: `tables` (the colour tables it reads), `flags_tested`, `variants`: one per setting of the
  tested flags, `{"flags_set": [...], "track": Track | null}` (null: the routine writes nothing then and the
  map's own palette stays). Routines reading the map's palette data have `per_map` instead
  (`{AREA: {flags_tested, variants}}`).
* `scroll_rate`: `camera_step_scale` `{bg_x, bg_y}` or `{fg_x, fg_y}`: the layer moves that many pixels per
  pixel of the leader's step (the routine subtracts 1/2^n of the step counter every frame).
* `scroll_bands` (Zio fort tunnels: the BG's step set to 1/4, then cell-row scroll: FG rows at the camera, BG
  rows 0-15 at the BG camera and 16-31 at twice it), `line_wave` (per-line horizontal offset from a sine:
  `MapUpdate_GaruberkTower`, `$31`), `column_wave` (`$32`, vertical scroll of 20 columns).
* `conveyor` (chunk cycling; the belts themselves under `Map.conveyors`), `tile_stream` (art DMA'd from
  RAM, ping-pong over 3 frames, every 8 frames, while two temporary flags are clear), `flag_set`,
  `music`, `random_battles_by_position`, `chest_flag_clear`, `none`.

### Track

`slots`, `lines`, `kind`:

* `cycle`: `clock` (`global`: the step follows Main_Frame_Count, so every entry shows the same phase at the
  same frame count, steps starting where it is a multiple of the period; `entry`: the loader clears the
  counter, so step 0 begins `first_step_frame` frames after the first played frame, and `first_step_rule`
  says how the original aligns it), `period_frames`, `step_frames` (one number, or the distinct lengths),
  `steps` (per step the colour of each slot), `step_lengths`.
* `fixed`: `colors` written every frame (MapUpdate_AirCastlePal2 cycles nothing on the cartridge: without the
  disassembly's `bugfixes` it reads the masked frame counter, always 0, so its two slots stay `$0EEE`).
* `flash` (Rykros crystals): `steps` played one per frame with Main_Frame_Count % 4 == 0, then
  `hold_color` for a random 1-256 frames.

### DataManager

`index`, `hex`, `label`, `line`, `maps` (areas listing it), `shared_with` (other indexes on the same
routine), `kind` (the effect kinds joined by `+`, `unused_slot`, `none`, `unsupported`), and either the
result for every map (`flags_tested`, `settings_played`, `effects`) or `per_map` when maps differ. Each
effect is one of (see `managers.py`): `palette_set` (`slot`, `color`), `chunk_set` (`layer`, `chunk_cell`,
`cells`, `chunk`), `object_hide` (`object`: the map object's index), `object_set` (`object`, `field`,
`value`), `object_spawn`, `layout_load` (`layer`, `source`), `art_load`, `dma`, `vdp_write`,
`line_scroll_table`, `bg_position` (+ `camera_lines`), `bg_alternate_colors`, `camera_step`,
`flag_set`/`flag_clear`/`flag_toggle` (`flag`), `ram`/`ram_range`; and its condition: nothing (always),
`require_flag` and/or `block_flag`, or `when_flags` (the settings it happens under).

### ObjectType

`type` (the word in the map's object list), `label`, `line`, `kind` (`npc`, `animal`, `effect`, `prop`,
`party`, `vehicle`, `story`, `none`), `disasm_note`, `mappings_addr`, `mappings`, `anim_frames`
(frames per animation frame), `box_steps` (`{x: [min, max], y: [min, max]}` steps from the placed cell),
`calls`, `speed` (`px_per_frame`, `frames_per_step`), `movement`:

* `random` (`pause_frames` [0, mask], `move_chance` 0.5: the pause's low 3 bits pick north, south, west,
  east or stand), `random_no_pause`, `random_horizontal` (west or east only), `scurry` (the mouse),
  `course` (`course`: the step list it loops; `course_table`), `face_south` / `fixed_input` (`facing`: it
  pushes that way every frame, so it turns back after being talked to), `watch_leader`,
  `velocity_table` (`x_px_per_frame` per frame, `loop_frames`), `scripted` (events move it),
  `static_animated`, `static`.
* `after_talk`: what its facing does after the dialogue turned it toward the leader (the dialogue does
  that unless the message has `$F3`, the text import's `keep_facing`).

### Map

`map_id`, `map_label`, `listed` (in the game's areas), `map_updates`, `data_managers` (hex lists, in the
map's order), and when present: `palette_cycles` (per routine: `routine`, `label`, `flags_tested`,
`variants`), `scroll`, `other_updates`, `conveyors` (per belt chunk: `chunk_cell`, `cells`, `direction`,
`reverse_flag`, `direction_when_flag`, `animation`, `animation_when_flag`, `animation_flag`),
`conveyor_triggers` (the run-event's boxes), `platforms`, `on_load` (per data manager: `routine`, `label`,
`flags_tested`, `effects`), `ambient` (animals and effects placed in the map's object list: `object`,
`cell`, `facing`, `type`, `label`, `art`, `behavior`, `kind`), `npc_movers` (NPCs whose type moves or
turns), `verified` (what the recording of this map showed).

### Platform

`label`, `flag` (toggled at the end of a ride), `axis`, `tables`, `flag_clear` / `flag_set`: `start`
(`x`, `y` px, `chunks` under it at rest), `ride` (`px_per_frame`, `x`, `target_y`, `chunks_while_moving`),
`wait_frames_before`, `object`.
"""


def render(m: dict, checks: dict) -> str:
	c = m["counts"]
	lines = ["# Field motion of the original (Phantasy Star IV, USA)", "",
		"Decoded by `tools/import/motion/` (see its README) from the disassembly and checked frame by frame on "
		"Genesis Plus GX. ROM-derived: stays in `source-material/` (git-ignored).", "", SCHEMA, "## Counts", ""]
	lines += [f"* Map update routines: {c['map_update_routines']} ("
		+ ", ".join(f"{k} {v}" for k, v in sorted(c["map_update_kinds"].items(), key=lambda x: -x[1])) + ")."]
	lines += [f"* Map data manager entries: {c['data_manager_entries']}, {c['data_manager_routines']} distinct routines "
		"in use or reachable; effect kinds over the routines: "
		+ ", ".join(f"{k} {v}" for k, v in sorted(c["data_manager_kinds"].items(), key=lambda x: -x[1])) + "."]
	lines += [f"* Object types: {c['object_types']} (" + ", ".join(f"{k} {v}" for k, v in sorted(c["object_kinds"].items(), key=lambda x: -x[1]))
		+ "); movements: " + ", ".join(f"{k} {v}" for k, v in sorted(c["object_behaviors"].items(), key=lambda x: -x[1])) + "."]
	lines += [f"* Maps: {c['maps']} ({c['maps_listed']} in the game's areas). With palette cycles {c['maps_with_palette_cycles']}, "
		f"scroll effects {c['maps_with_scroll']}, conveyors {c['maps_with_conveyors']}, platforms {c['maps_with_platforms']}, "
		f"load-time effects {c['maps_with_on_load_effects']}, ambient objects {c['maps_with_ambient']} ({c['ambient_objects']} objects), "
		f"moving or turning NPCs {c['maps_with_npc_movers']} ({c['npc_movers']} objects).", ""]
	s = checks.get("summary", {})
	lines += ["## Checked on the emulator", "",
		f"{s.get('maps_recorded', 0)} maps recorded (240 idle frames each, `record.py`; {s.get('not_loaded', 0)} did not load: "
		+ ", ".join(checks.get("not_loaded", [])) + "). "
		f"Palette tracks: {s.get('palette_tracks_matching', 0)} of {s.get('palette_tracks_checked', 0)} match every recorded frame; "
		f"the global-clock tracks match at offset {s.get('global_offsets')} from the frame counter read after the frame. "
		f"Moving objects measured: {s.get('objects_checked', 0)}.", ""]
	bad = [p for p in checks.get("palette", []) if p.get("ok") is False]
	if bad:
		lines += ["Tracks that do not match:", ""] + [f"* {p['area']} {p['routine']} {p['label']}: {p.get('matching')}/{p.get('frames')}" for p in bad] + [""]
	lines += ["| area | routine | result |", "| --- | --- | --- |"]
	for p in checks.get("palette", []):
		res = "match" if p.get("ok") else ("no match" if p.get("ok") is False else p.get("why", ""))
		if p.get("ok") is not None:
			res += f" ({p.get('matching')}/{p.get('frames')} frames" + (f", offset {p['offset']}, {p.get('clock')}" if p.get("offset") is not None else "") + ")"
		lines.append(f"| {p['area']} | {p['routine']} {p['label']} | {res} |")
	lines += ["", "Scroll recordings (idle, so camera-rate effects do not show; waves do):", "",
		"| area | routine | FG spread across lines (px) | FG frames changed | BG spread (px) | BG frames changed |",
		"| --- | --- | --- | --- | --- | --- |"]
	for p in checks.get("scroll", []):
		lines.append(f"| {p['area']} | {p['routine']} {p['label']} | {p['fg_line_spread_px']} | {p['fg_frames_changed']}/{p['frames']} | "
			f"{p['bg_line_spread_px']} | {p['bg_frames_changed']}/{p['frames']} |")
	moved = [o for o in checks.get("objects", []) if o.get("moving_frames")]
	lines += ["", f"Moving objects: {len(checks.get('objects', []))} placed movers were on the recorded maps; objects only "
		"move while on screen (FieldObj_OnScreenTest), so the ones that moved in 240 idle frames are listed. Frames per "
		"step are counted between the frames the object stands exactly on a cell:", "",
		"| area | object | type | behavior | decoded frames/step | seen frames/step | seen pauses | x, y cells from start | box | ok |",
		"| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
	for o in moved:
		lines.append(f"| {o['area']} | {o['object']} | {o['label']} | {o['behavior']} | {o.get('decoded_frames_per_step')} | "
			f"{o.get('frames_per_step')} | {o.get('pause_frames')} | {o.get('x_cells')}, {o.get('y_cells')} | {o.get('decoded_box')} | {o.get('speed_ok')} |")
	lines += ["", "## What the engine can express", ""]
	caps = m["capabilities"]
	lines += [f"Read from {caps['engine_docs']}", "", "| feature | status | today |", "| --- | --- | --- |"]
	for f in caps["features"]:
		lines.append(f"| {f['feature']} | {f['status']}{' (' + f['request'] + ')' if f.get('request') else ''} | {f['today']} |")
	lines += ["", "Requests (generic):", ""]
	for r in caps["requests"]:
		lines += [f"* **{r['id']} {r['title']}.** {r['text']}"]
	lines += ["", "## Coverage by map", "",
		"Columns: palette cycle routines, scroll routines, belts / platforms, load-time effect kinds, ambient objects, "
		"moving NPCs, recorded. `now` lists what the engine can take today (conveyors, object gates, chunk swaps, "
		"random walkers, fixed facings); the rest waits for the requests above.", "",
		"| area | map | palette | scroll | belts/platforms | on load | ambient | NPC movers | recorded | now |",
		"| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
	for area, v in sorted(m["maps"].items(), key=lambda kv: kv[1]["map_id"]):
		pal = " ".join(p["routine"] for p in v.get("palette_cycles", []))
		scr = " ".join(p["routine"] for p in v.get("scroll", []))
		bp = (f"{len(v['conveyors'])} belts" if v.get("conveyors") else "") + (f" {len(v['platforms'])} platforms" if v.get("platforms") else "")
		kinds = Counter(e["kind"] for l in v.get("on_load", []) for e in l.get("effects", []))
		ol = " ".join(f"{k}{'x' + str(n) if n > 1 else ''}" for k, n in sorted(kinds.items()))
		amb = " ".join(f"{a['label'].replace('FieldObj_', '')}" for a in v.get("ambient", []))
		npc = Counter(n["behavior"] for n in v.get("npc_movers", []))
		npcs = " ".join(f"{k}x{n}" for k, n in sorted(npc.items()))
		now = []
		if v.get("conveyors"):
			now.append("conveyors")
		if kinds.get("object_hide") or kinds.get("chunk_set") or kinds.get("layout_load"):
			now.append("gates/changes")
		if npc.get("random") or npc.get("random_no_pause") or npc.get("face_south") or npc.get("fixed_input"):
			now.append("wander/facing")
		if not (pal or scr or bp or ol or amb or npcs):
			continue
		lines.append(f"| {area} | {v['map_id']} | {pal} | {scr} | {bp.strip()} | {ol} | {amb} | {npcs} | "
			f"{'yes' if v.get('verified') else ''} | {', '.join(now)} |")
	return "\n".join(lines) + "\n"
