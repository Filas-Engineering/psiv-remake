"""The original's field motion (motion.json, written by build.py) as the sample's map motion: palette tracks, frame
runs and layers on `maps.areas[]` (docs/assets.md, "Motion").

convert_assets.py calls `plan` before drawing the maps, so every picture of an area with palette tracks is drawn
with the colors the tracks name, `render` from each map job (the layer, belt and streamed-tile pictures) and
`entries` once the maps are drawn. Nothing here reads the recordings; verify_assets.py checks the result against
them. ASSETS.md, "Field motion", says what each part comes from and what is left out.
"""
from __future__ import annotations

import json
import struct
from collections import Counter
from itertools import product
from pathlib import Path

# Palette line 2 of every field map comes from this block (loc_53F14), between the map's own lines.
FIELD_SHARED_PALETTE = 0x296300
# The loader puts the camera this far up and left of the leader (loc_53860), the screen 320x224.
CAMERA_OFFSET = (0x98, 0x58)
SCREEN = (320, 224)
# MapUpdate_GaruberkTowerPart4: three frames of $9E0 bytes from RAM_Start, DMA'd to VRAM $4060 (tile $203) on frames
# with Main_Frame_Count % 8 == 0, 0 1 2 2 1 0 over and over.
STREAM_RAM = 0xFFFF0000
STREAM_BYTES = 0x9E0
STREAM_TILE = 0x4060 // 32
STREAM_ORDER = [0, 1, 2, 2, 1, 0]
STREAM_TICKS = 8
# The Rykros crystals' flash holds its last color for 1 to 256 random frames (UpdateRNGSeed2's low byte, 0 = 256).
FLASH_HOLD_TICKS = {"min": 1, "max": 256}
# People are drawn with palette line 3 of the map as the loader leaves it (assets_people.map_object_sprites).
PEOPLE_LINE = 3


def name_of(slot) -> str:
	return f"l{slot[0]}c{slot[1]}"


def palette_words(rom: bytes, map_id: int) -> list[list[int]]:
	"""The map's four palette lines as the loader leaves them: lines 0, 1 and 3 from the map, line 2 shared."""
	from map_parse import parse_map

	src = parse_map(rom, map_id).palette_rom
	if not src or src >= len(rom):
		return [[0] * 16 for _ in range(4)]
	blob = rom[src : src + 64] + rom[FIELD_SHARED_PALETTE : FIELD_SHARED_PALETTE + 32] + rom[src + 64 : src + 96]
	blob = blob.ljust(128, b"\0")
	return [list(struct.unpack_from(">16H", blob, 32 * i)) for i in range(4)]


def hexrgb(rgb) -> str:
	return "#%02x%02x%02x" % tuple(rgb[:3])


def word(text: str) -> int:
	return int(text.lstrip("$"), 16)


# ---------------------------------------------------------------- flag conditions

def decision_list(outcomes: dict, tested: list[str]) -> list[tuple[dict, object]] | None:
	"""Rules (condition, outcome), first match wins, reproducing `outcomes` (frozenset of set flags -> outcome)
	over every setting of `tested`, each condition at most one `flag` and one `unless_flag`. None when no such list
	is found."""
	settings = [frozenset(f for f, on in zip(tested, bits) if on) for bits in product((0, 1), repeat=len(tested))]
	conds = [{}] + [{"flag": f} for f in tested] + [{"unless_flag": f} for f in tested] + \
		[{"flag": f, "unless_flag": u} for f in tested for u in tested if f != u]

	def holds(cond, s):
		return ("flag" not in cond or cond["flag"] in s) and ("unless_flag" not in cond or cond["unless_flag"] not in s)

	left, rules = list(settings), []
	while left:
		best = None
		for cond in conds:
			hit = [s for s in left if holds(cond, s)]
			if not hit:
				continue
			values = {outcomes[s] for s in hit}
			if len(values) == 1 and (best is None or len(hit) > len(best[2]) or (len(hit) == len(best[2]) and len(cond) < len(best[0]))):
				best = (cond, values.pop(), hit)
		if best is None:
			return None
		rules.append((best[0], best[1]))
		left = [s for s in left if s not in best[2]]
	# What the rules leave unmatched keeps the picture's colors: a trailing "no change" is not written.
	while rules and rules[-1][1] is None:
		rules.pop()
	return rules


# ---------------------------------------------------------------- the plan

def plan(motion_path: Path, rom: bytes, extras: dict, area_files: dict, flag_names: dict, game_flags: set,
		people: dict | None = None) -> dict:
	"""Per area with motion: `lines` (the RGBA palette its pictures are drawn with), `palettes` (the tracks, as
	the manifest takes them), `layer` (the plane B layer's settings, when it scrolls apart), `belts` and `stream`
	(frame runs `render` draws). Areas without motion are left out. `people`: per area, the ids of the actors that
	stand for its map objects, whose sheets the tracks on palette line 3 recolor too."""
	import convert_assets as ca
	from layout_export import load_layout_layer

	data = json.loads(Path(motion_path).read_text())
	# psiv-dump's door records count 16-pixel units
	doors = {k: [(x * 16, y * 16) for x, y in v] for k, v in dump_doors().items()}
	entries_into = ways_in(area_files)
	out = {}
	for area_id in sorted(area_files):
		mp = data["maps"].get(area_id)
		extra = extras.get(area_id)
		if not mp or not extra:
			continue
		map_id = int(extra["map_id"].lstrip("$"), 16)
		notes = []

		def flag_of(name):
			game = flag_names.get(name)
			return game if game in game_flags else None

		words = palette_words(rom, map_id)
		loaded = [line[:] for line in words]
		gated = []
		for load in mp.get("on_load", []):
			for e in load["effects"]:
				if e["kind"] != "palette_set":
					continue
				cond = {k: e[k] for k in ("require_flag", "block_flag") if k in e}
				if not cond:
					# the data manager writes it at every load: the pictures are drawn with it
					words[e["slot"][0]][e["slot"][1]] = word(e["color"])
				else:
					gated.append((e, cond, load["label"]))

		tracks = []  # (slots, rules [(cond, track or None)], label), in the order the manifest lists them
		combined = mp.get("palette_combined")
		comb_track = combined and combined.get("track")
		comb_ok = comb_track and comb_track.get("kind") in ("cycle", "fixed")
		if combined and not comb_ok:
			notes.append(f"{'+'.join(combined['routines'])}: played together without a period; left still")
		for pc in mp.get("palette_cycles", []):
			if combined and pc["label"] in combined["routines"]:
				continue
			tested = list(pc.get("flags_tested", []))
			known = [f for f in tested if flag_of(f)]
			for f in tested:
				if f not in known:
					notes.append(f"{pc['label']}: {f} is no flag of the game data; taken as clear")
			outcomes = {}
			for v in pc["variants"]:
				held = frozenset(v["flags_set"])
				if held - set(known):
					continue
				t = v["track"]
				outcomes[frozenset(flag_of(f) for f in held)] = json.dumps(t, sort_keys=True) if t else None
			rules = decision_list(outcomes, [flag_of(f) for f in known])
			if rules is None:
				notes.append(f"{pc['label']}: its flag cases need more than one flag and one unless_flag a track; left still")
				continue
			slots = sorted({tuple(s) for v in pc["variants"] if v["track"] for s in v["track"]["slots"]})
			tracks.append((slots, [(c, json.loads(t) if t else None) for c, t in rules], pc["label"]))
		if comb_ok:
			tracks.insert(0, (sorted(tuple(s) for s in comb_track["slots"]), [({}, comb_track)], "+".join(combined["routines"])))
		for e, cond, label in gated:
			flags = {}
			for key, out_key in (("require_flag", "flag"), ("block_flag", "unless_flag")):
				if key in cond:
					game = flag_of(cond[key])
					if game:
						flags[out_key] = game
					elif key == "require_flag":
						flags = None
						break
			if flags is None:
				notes.append(f"{label}: needs {cond['require_flag']}, no flag of the game data; left out")
				continue
			track = {"kind": "fixed", "slots": [e["slot"]], "colors": [e["color"]]}
			tracks.append(([tuple(e["slot"])], [(flags, track)], label))

		spec: dict = {"map_id": map_id, "notes": notes}
		layer = scroll_layer(mp, map_id, rom, entries_into.get(area_id) or doors.get(map_id) or [], load_layout_layer, notes)
		if layer:
			spec["layer"] = layer
		if tracks:
			spec["lines"], spec["palettes"], sources = palette_tracks(words, tracks, notes, ca.cram)
			spec["sources"] = sources
			if layer:
				# plane B is drawn as a layer with the same colors: the tracks recolor it too
				for entry in spec["palettes"]:
					entry["targets"] = ["ground", "above", "runs", "layers"]
			who = sorted((people or {}).get(area_id, []))
			spec["palettes"] += people_tracks(loaded, words, tracks, who, notes, ca.cram)
			if any(s[0] == 2 for slots, _, _ in tracks for s in slots):
				notes.append("tracks on palette line 2, which the party is drawn with too; its sheets keep their colors")
		belts = mp.get("conveyors")
		if belts:
			spec["belts"] = []
			for belt in belts:
				for anim, cond in ((belt["animation"], {"unless_flag": belt["animation_flag"]} if belt.get("animation_flag") else {}),
						(belt.get("animation_when_flag"), {"flag": belt["animation_flag"]} if belt.get("animation_flag") else None)):
					if not anim or cond is None:
						continue
					cond = {k: flag_of(v) for k, v in cond.items()}
					if None in cond.values():
						notes.append(f"belt at chunk {belt['chunk_cell']}: its flag is no flag of the game data; drawn as it runs at first")
						if "flag" in cond:
							continue
						cond = {}
					spec["belts"].append({"chunk_cell": belt["chunk_cell"], "chunks": [word(c) for c in anim], "cond": cond})
		for other in mp.get("other_updates", []):
			if other.get("kind") == "tile_stream":
				blocks = [flag_of(f) for f in other["detail"]["block_flags"]]
				spec["stream"] = {"unless": [b for b in blocks if b]}
				for f, b in zip(other["detail"]["block_flags"], blocks):
					if not b:
						notes.append(f"{other['label']}: {f} (stops the stream) is no flag of the game data; it runs regardless")
		if len(spec) > 2 or notes:
			out[area_id] = spec
	return out


def palette_tracks(words, tracks, notes, cram):
	"""The RGBA lines the pictures are drawn with and the manifest's tracks. Each cycled slot needs a color of its
	own in the picture, since a track recolors by exact color: a slot whose color another slot (or the backdrop)
	shares is drawn one level off, which every step then replaces."""
	lines = [[cram(w) for w in line] for line in words]
	cycled = sorted({s for slots, _, _ in tracks for s in slots if s[1] or s == (0, 0)})  # color 0 of lines 1-3 is never drawn
	drawn = [(l, i) for l in range(4) for i in range(1, 16)]
	used = {lines[l][i][:3] for l, i in drawn}
	if (0, 0) not in cycled:
		used.add((0, 0, 0))  # the backdrop, drawn black as the whole-area pictures are
	sources = {}
	for slot in cycled:
		l, i = slot
		rgb = lines[l][i][:3]
		clash = any(s != slot and lines[s[0]][s[1]][:3] == rgb for s in drawn) or rgb in sources.values() or \
			((0, 0) not in cycled and rgb == (0, 0, 0))
		if clash:
			rgb = unique_near(rgb, used | set(sources.values()))
		sources[slot] = rgb
		lines[l][i] = (*rgb, 255)
	# Color 0 of every line is clear in the tiles; line 0's is the backdrop (its color, when a track cycles it).
	for l in range(4):
		lines[l][0] = (*(sources[(0, 0)] if l == 0 and (0, 0) in sources else (0, 0, 0)), 0)
	out = []
	for slots, rules, label in tracks:
		names = {s: name_of(s) for s in slots if s in sources}
		out += track_entries(rules, slots, names, {s: hexrgb(rgb) for s, rgb in sources.items()}, {}, label, notes, cram)
	return lines, out, {name_of(s): list(v) for s, v in sources.items()}


def track_entries(rules, slots, names, source, fill, label, notes, cram) -> list[dict]:
	"""The manifest's tracks for one routine's rules: `names` and `source` per slot, `fill` the color a slot takes in
	a step that leaves it out (none: the picture's own)."""
	out = []

	for cond, whole in rules:
		for track in split_track(whole):
			mine = [tuple(s) for s in (track["slots"] if track else slots) if tuple(s) in names]

			def colors_of(pairs):
				got = {tuple(s): hexrgb(cram(word(c))) for s, c in pairs if tuple(s) in mine}
				return {names[s]: got.get(s, fill.get(s)) for s in mine if s in got or s in fill}

			entry = {"colors": {names[s]: source[s] for s in mine}}
			if track is None:
				entry["steps"] = [{names[s]: fill[s] for s in mine if s in fill}]
			elif track["kind"] == "fixed":
				entry["steps"] = [colors_of(zip(track["slots"], track["colors"]))]
			elif track["kind"] in ("cycle", "flash"):
				steps = [colors_of(zip(track["slots"], step)) for step in track["steps"]]
				if track["kind"] == "flash":
					ticks = [4] * len(steps) + [FLASH_HOLD_TICKS]
					steps.append(colors_of((s, track["hold_color"]) for s in track["slots"]))
				else:
					ticks = track["step_lengths"]
				entry["steps"] = steps
				entry["ticks"] = ticks[0] if all(t == ticks[0] for t in ticks) else ticks
				entry["clock"] = track.get("clock") or "entry"
				rule = track.get("first_step_rule") or ""
				if entry["clock"] == "entry" and rule == "frames after entry" and track.get("first_step_frame"):
					# the map's own colors show until the routine's first write
					entry["delay"] = round(track["first_step_frame"] * 1000 / 60)
				elif entry["clock"] == "entry" and "% 8 == 0" in rule:
					# the first write waits for a frame count multiple of 8: 0 to 7 frames after arrival
					entry["delay"] = {"min": 0, "max": round(7 * 1000 / 60)}
			else:
				notes.append(f"{label}: a {track['kind']} track; left still")
				continue
			if not entry["colors"]:
				continue
			entry.update(cond)
			out.append(entry)
	return out


def people_tracks(loaded, words, tracks, who, notes, cram) -> list[dict]:
	"""The tracks again for the people standing for the map's objects, whose sheets convert_assets.py writes as
	indexed PNGs (index line x 16 + color): each line-3 slot a track writes, and each a data manager writes at every
	load, by its index (the `actors` target, `people` the area's object actors)."""
	if not who:
		return []
	touched = {s for slots, _, _ in tracks for s in slots if s[0] == PEOPLE_LINE and s[1]}
	touched |= {(PEOPLE_LINE, i) for i in range(1, 16) if words[PEOPLE_LINE][i] != loaded[PEOPLE_LINE][i]}
	if not touched:
		return []
	source = {s: hexrgb(cram(loaded[PEOPLE_LINE][s[1]])) for s in touched}
	names = {s: f"p{s[1]}" for s in touched}
	base = {s: hexrgb(cram(words[PEOPLE_LINE][s[1]])) for s in touched}
	out = []
	for slots, rules, label in tracks:
		mine = {s: names[s] for s in slots if s in names}
		if mine:
			out += track_entries(rules, slots, mine, source, base, label, notes, cram)
	loads = {names[s]: base[s] for s in sorted(touched) if base[s] != source[s]}
	if loads:
		out.append({"colors": {n: source[s] for s, n in names.items() if n in loads}, "steps": [loads]})
	index = {n: 16 * s[0] + s[1] for s, n in names.items()}
	for entry in out:
		entry["indexes"] = {n: index[n] for n in entry.pop("colors")}
		entry["targets"] = ["actors"]
		entry["people"] = who
	return out


def split_track(track):
	"""A long cycle (routines played together) as one track per group of slots that repeat together, each over its
	own period: the joint period is their least common multiple, which would write every frame of it out."""
	if not track or track.get("kind") != "cycle" or len(track["steps"]) <= 32:
		return [track]
	frames = [step for step, n in zip(track["steps"], track["step_lengths"]) for _ in range(n)]
	total = len(frames)
	groups: dict[int, list[int]] = {}
	for j in range(len(track["slots"])):
		seq = [f[j] for f in frames]
		period = next(p for p in range(1, total + 1) if total % p == 0 and all(seq[k] == seq[k % p] for k in range(total)))
		groups.setdefault(period, []).append(j)
	out = []
	for period, cols in sorted(groups.items()):
		steps, lengths = [], []
		for f in frames[:period]:
			values = [f[j] for j in cols]
			if steps and steps[-1] == values:
				lengths[-1] += 1
			else:
				steps.append(values)
				lengths.append(1)
		out.append({"kind": "cycle" if len(steps) > 1 else "fixed", "slots": [track["slots"][j] for j in cols],
			"steps": steps, "step_lengths": lengths, "colors": steps[0], "clock": track.get("clock")})
	return out


def unique_near(rgb, taken):
	for d in range(1, 8):
		for ch in (2, 1, 0):
			for sign in (1, -1):
				c = list(rgb)
				c[ch] += sign * d
				if 0 <= c[ch] <= 255 and tuple(c) not in taken:
					return tuple(c)
	raise ValueError(f"no free color near {rgb}")


# ---------------------------------------------------------------- scrolling plane B

def ways_in(area_files: dict) -> dict[str, list[tuple[int, int]]]:
	"""Where the game data's exits into each area put the leader, in pixels, first by the source area's id: the
	marker's cell, whose top is a cell below the original's position (convert_maps.py)."""
	out: dict[str, list[tuple[int, int]]] = {}
	for src in sorted(area_files):
		area = json.loads(Path(area_files[src]).read_text())
		for ex in area.get("exits", []):
			to, marker = ex.get("to"), ex.get("marker", "")
			parts = marker.split("_")
			if to and len(parts) == 3 and parts[0] == "spawn" and parts[1].isdigit() and parts[2].isdigit():
				spot = (int(parts[1]) * 16, (int(parts[2]) - 1) * 16)
				if spot not in out.setdefault(to, []):
					out[to].append(spot)
	return out


def dump_doors() -> dict[int, list[tuple[int, int]]]:
	"""psiv-dump's doors by destination map: where each puts the leader, in 16-pixel units."""
	import map_parse  # psiv-dump, on the path

	root = Path(map_parse.__file__).resolve().parent / "out" / "handoff" / "maps"
	out: dict[int, list[tuple[int, int]]] = {}
	for f in sorted(root.glob("map_*.json")):
		for door in json.loads(f.read_text()).get("doors", []):
			out.setdefault(door["dest_map_id"], []).append((door["spawn_x"], door["spawn_y"]))
	return out


def scroll_layer(mp: dict, map_id: int, rom: bytes, spawns: list, load_layout_layer, notes: list) -> dict | None:
	"""Plane B as a back layer when it scrolls apart from the ground: its scroll factors, its drift or wave, and
	the alignment and offset that line it up with the ground at the ways in (`spawns`, pixels)."""
	scroll = mp.get("scroll") or []
	if not scroll:
		return None
	fg, bg = load_layout_layer(rom, map_id, "fg"), load_layout_layer(rom, map_id, "bg")
	if not (bg and bg[0] and bg[1] and bg[2]):
		notes.append("plane B scrolls but the map has no plane B layout")
		return None
	layer: dict = {"scroll": [1, 1]}
	for s in scroll:
		kind = s["kind"]
		if kind == "scroll_rate":
			rate = s["camera_step_scale"]
			if "bg_x" not in rate:
				notes.append(f"{s['label']}: moves plane A apart from the camera; no layer for it")
				return None
			layer["scroll"] = [rate["bg_x"], rate["bg_y"]]
		elif kind == "scroll_bands":
			k = s["detail"]["bg_step_scale"]
			layer["scroll"] = [k, k]
			layer["bands"] = []
			for row in s["detail"]["rows"]:
				if "bg" not in row:
					continue
				times = 2 if row["bg"].startswith("-2") else 1
				first, last = row["rows"]
				# cell-row scroll: one entry per 8 screen lines
				layer["bands"].append({"lines": [first * 8, min(last * 8 + 7, SCREEN[1] - 1)], "scroll": k * times})
		elif kind == "line_wave":
			d = s["detail"]
			per_line = int(d["phase_per_line"].split("/")[0]) / 256
			wavelength = 1 / per_line
			# The BG's horizontal scroll is the wave alone: plane B holds still sideways and follows the camera
			# up and down.
			layer["scroll"] = [0, 1]
			if "lsr 3" in d["value"]:
				# the sine byte read unsigned, over 8: on a picture that repeats every 32 pixels, a sine of 16
				amplitude, offset = 16, 0
			else:
				amplitude, offset = 8, -16
			# The phase gains 1/256 of a cycle a frame; the sample's wave moves its phase back as `speed` grows.
			layer["wave"] = {"axis": "lines", "amplitude": amplitude, "wavelength": round(wavelength, 4),
				"speed": -round(wavelength * 60 / 256, 4)}
			layer["wave_offset"] = offset
		else:
			notes.append(f"{s['label']}: {kind}; no layer for it")
	bg_w, bg_h = bg[1] * 32, bg[2] * 32
	fg_w, fg_h = (fg[1] * 32, fg[2] * 32) if fg and fg[1] else (bg_w, bg_h)
	if not spawns:
		notes.append("plane B layer: no way into the map found; lined up for the camera at the top left")
	# Plane B starts where the loader and the data managers put its camera. Mostly that is where the ground's camera
	# is (`align: ground` keeps the offset at every way in); a data manager can make the offset follow the camera
	# instead (MapDataMan_ScrollValues pulls the BG camera 1/16 of the way to 600 on maps that scroll it at 15/16:
	# `align: origin`). The alignment whose offset is the same at the most ways in wins, then its commonest offset.
	# A wave is plane B's whole horizontal scroll, held to the screen.
	sizes = ((fg_w, fg_h), (bg_w, bg_h))
	choices = ["origin"] if "wave_offset" in layer else ["ground", "origin"]
	tally = {a: Counter(tuple(layer_at(mp, layer["scroll"], *sizes, sp, a)) for sp in spawns or [None]) for a in choices}
	align = min(choices, key=lambda a: len(tally[a]))
	at = list(tally[align].most_common(1)[0][0])
	if len(tally[align]) > 1:
		notes.append(f"plane B layer: its offset differs by the way in ({len(tally[align])} offsets over {len(spawns)} ways in); the commonest is used")
	if align == "ground":
		layer["align"] = "ground"
	if "wave_offset" in layer:
		at[0] = layer.pop("wave_offset")
	if at != [0, 0]:
		layer["at"] = at
	layer["size"] = [bg_w, bg_h]
	return layer


# Data managers that move the BG camera after the loader set it (MapDataMan_ScrollValues pulls it a sixteenth of the
# way toward 600; the Zio fort tunnels snap it to 0 or 128; Zelan and Kuran set 352).
BG_CAMERA_SET = {
	"MapDataMan_ScrollValues": lambda c: [c[0] - ((c[0] - 0x258) >> 4), c[1] - ((c[1] - 0x258) >> 4)],
	"MapDataMan_ZioFortTunnels": lambda c: [0 if c[0] < 0x160 else 0x80, c[1]],
	"MapDataMan_ZelanKuranScrollValues": lambda c: [0x160, 0x160],
}


def layer_at(mp: dict, scroll, fg_size, bg_size, spawn, align: str = "origin") -> list[int]:
	"""The layer's `at` that puts plane B where the original shows it with the leader at `spawn` (pixels): with
	`align: origin` the sample draws a layer's top left at `at` minus the camera times `scroll`; with `ground` at
	`at` on the ground on arrival, moving at `scroll` from there."""
	cam, bgcam = entry_cameras(mp, fg_size, bg_size, spawn)
	if align == "ground":
		return [cam[i] - bgcam[i] for i in range(2)]
	return [round(scroll[i] * cam[i] - bgcam[i]) for i in range(2)]


def entry_cameras(mp: dict, fg_size, bg_size, spawn) -> tuple[list[int], list[int]]:
	"""The FG and BG cameras on arrival with the leader at `spawn` (pixels): the loader puts both 152 and 88 pixels
	up and left of the leader, each within its plane, then the data managers may move the BG camera."""
	cam, bgcam = [0, 0], [0, 0]
	if spawn:
		for axis in range(2):
			want = spawn[axis] - CAMERA_OFFSET[axis]
			cam[axis] = min(max(want, 0), max(fg_size[axis] - SCREEN[axis], 0))
			bgcam[axis] = min(max(want, 0), max(bg_size[axis] - SCREEN[axis], 0))
	for load in mp.get("on_load", []):
		if load["label"] in BG_CAMERA_SET and any(e["kind"] == "bg_position" and not ({"require_flag", "block_flag"} & set(e)) for e in load["effects"]):
			bgcam = BG_CAMERA_SET[load["label"]](bgcam)
	return cam, bgcam


# ---------------------------------------------------------------- pictures, from a map job

def render(rom: bytes, map_id: int, area_id: str, w: int, h: int, spec: dict, out_dir: Path, render_map, first: dict,
		full, info: dict | None) -> dict:
	"""The layer, belt and streamed-tile pictures of one area, drawn with its palette. Returns the parts of its
	manifest entry and, under `ground`/`above`, the ground and above pictures to write in place of the whole ones
	(plane A alone when plane B is a layer)."""
	from layout_export import load_layout_layer

	Image = type(full)
	lines = spec.get("lines")
	out: dict = {"animated": [], "layers": [], "notes": []}
	motion = Path(out_dir) / "motion"
	motion.mkdir(exist_ok=True)

	layer = spec.get("layer")
	if layer:
		bg = info["planes"].get("bg")
		if bg is None:
			out["notes"].append("plane B layer: nothing drawn on plane B")
		else:
			bw, bh = layer["size"]
			back = Image(bw, bh)
			back.px[:] = bytes(info["backdrop"]) * (bw * bh)
			back.paste(bg.crop(0, 0, bw, bh), 0, 0, over=True)
			back.save(motion / f"{area_id}_back.png")
			entry = {"image": f"motion/{area_id}_back.png", "place": "back"}
			entry.update({k: v for k, v in layer.items() if k in ("scroll", "at", "align", "bands", "wave")})
			out["layers"].append(entry)
			fg = info["planes"].get("fg") or Image(full.w, full.h)
			out["ground"] = fg.crop(0, 0, w * 16, h * 16)
			if "bg" in info.get("priority", set()):
				# Plane B's high-priority tiles move with plane B and cover the people: a second layer of them alone,
				# drawn above everyone, and the above picture keeps plane A's.
				info["above_planes"]["bg"].crop(0, 0, bw, bh).save(motion / f"{area_id}_back_above.png")
				out["layers"].append({**entry, "image": f"motion/{area_id}_back_above.png", "above": True})
				front = info.get("above_planes", {}).get("fg") or Image(full.w, full.h)
				out["above"] = front.crop(0, 0, w * 16, h * 16)

	belts = spec.get("belts")
	if belts:
		layouts = {name: load_layout_layer(rom, map_id, name) for name in ("fg", "bg")}
		chunks = sorted({c for b in belts for c in b["chunks"]})
		frames = {}
		for chunk in chunks:
			patch = []
			for b in belts:
				cx, cy = b["chunk_cell"]
				for name, lay in layouts.items():
					if lay and lay[0] and cx < lay[1] and cy < lay[2] and lay[0][cy * lay[1] + cx] in chunks:
						patch.append((name, cx, cy, chunk))
			img, _ = render_map(rom, map_id, vram_patch=first, chunk_patch=patch, lines=lines)
			frames[chunk] = img
		sheet_frames, index = [], {}
		for b in belts:
			cx, cy = b["chunk_cell"]
			for chunk in b["chunks"]:
				key = (chunk, cx, cy)
				if key not in index:
					index[key] = len(sheet_frames)
					sheet_frames.append(frames[chunk].crop(cx * 32, cy * 32, 32, 32))
		# Frames that draw the same pixels are one frame of the sheet.
		uniq, remap = [], {}
		for k, img in enumerate(sheet_frames):
			px = bytes(img.px)
			found = next((j for j, u in enumerate(uniq) if bytes(u.px) == px), None)
			if found is None:
				uniq.append(img)
				found = len(uniq) - 1
			remap[k] = found
		pic = Image(32 * len(uniq), 32)
		for k, img in enumerate(uniq):
			pic.paste(img, 32 * k, 0)
		pic.save(motion / f"{area_id}_belts.png")
		for b in belts:
			cx, cy = b["chunk_cell"]
			run = {"cells": [cx * 2, cy * 2, 2, 2], "image": f"motion/{area_id}_belts.png",
				"frames": [remap[index[(c, cx, cy)]] for c in b["chunks"]], "ticks": 1, "clock": "global"}
			run.update(b["cond"])
			if run["cells"][0] + 2 <= w and run["cells"][1] + 2 <= h:
				out["animated"].append(run)
		out["belt_cells"] = True

	stream = spec.get("stream")
	if stream is not None:
		from convert_assets import ram_art
		import assets_people as people

		ram = ram_art(rom, map_id)

		def art_at(addr):
			base = max((a for a in ram if a <= addr), default=None)
			data = ram.get(base, b"")[addr - base :] if base is not None else b""
			# Each frame's art is a whole number of tiles short of the DMA's length: the copy's last tiles are
			# whatever RAM holds past it, left as the map loads them here.
			return data[: min(len(data), STREAM_BYTES) // 32 * 32] or None

		frames_art = [art_at(STREAM_RAM + f * STREAM_BYTES) for f in range(3)]
		if None in frames_art:
			out["notes"].append("streamed tiles: no art at RAM_Start in the map's lists")
		else:
			pictures = []
			for f in range(3):
				tiles = people.tiles_4bpp(frames_art[f])
				patch = {**first, **{STREAM_TILE + i: list(t) for i, t in enumerate(tiles)}}
				g, a = render_map(rom, map_id, vram_patch=patch, lines=lines)
				pictures.append((g.crop(0, 0, w * 16, h * 16), a.crop(0, 0, w * 16, h * 16)))
			for plane, k in (("ground", 0), ("above", 1)):
				changed = {(x, y) for y in range(h) for x in range(w)
					if len({bytes(p[k].crop(x * 16, y * 16, 16, 16).px) for p in pictures}) > 1}
				for n, (x0, y0, x1, y1) in enumerate(regions(changed)):
					cw, ch = (x1 - x0 + 1) * 16, (y1 - y0 + 1) * 16
					pic = Image(cw * 3, ch)
					for f, p in enumerate(pictures):
						pic.paste(p[k].crop(x0 * 16, y0 * 16, cw, ch), cw * f, 0)
					name = f"motion/{area_id}_stream_{plane}{n}.png"
					pic.save(Path(out_dir) / name)
					run = {"cells": [x0, y0, x1 - x0 + 1, y1 - y0 + 1], "image": name, "frames": STREAM_ORDER,
						"ticks": STREAM_TICKS, "clock": "global"}
					if plane == "above":
						run["layer"] = "above"
					if stream["unless"]:
						run["unless_flag"] = stream["unless"] if len(stream["unless"]) > 1 else stream["unless"][0]
					out["animated"].append(run)
	return out


def regions(cells: set) -> list[tuple[int, int, int, int]]:
	"""Bounding boxes of the 8-connected groups of cells."""
	left, out = set(cells), []
	while left:
		todo = [left.pop()]
		group = set(todo)
		while todo:
			x, y = todo.pop()
			for dx in (-1, 0, 1):
				for dy in (-1, 0, 1):
					n = (x + dx, y + dy)
					if n in left:
						left.remove(n)
						group.add(n)
						todo.append(n)
		xs, ys = [c[0] for c in group], [c[1] for c in group]
		out.append((min(xs), min(ys), max(xs), max(ys)))
	return sorted(out, key=lambda r: (r[1], r[0]))


# ---------------------------------------------------------------- the manifest

def entries(results: dict, plan_: dict, maps_dir: Path, report: dict) -> tuple[list, dict]:
	"""`maps.areas` entries for the areas with motion (each names its pictures, since an explicit entry replaces
	the file convention) and the `field.areas` switches (belts drawn by their frame runs)."""
	areas, field = [], {}
	for area_id in sorted(plan_):
		spec = plan_[area_id]
		res = results.get(area_id, {})
		for line in spec.get("notes", []) + res.get("notes", []):
			report["notes"].append(f"motion {area_id}: {line}")
		parts = {k: v for k, v in (("palettes", spec.get("palettes")), ("animated", res.get("animated")), ("layers", res.get("layers"))) if v}
		if not parts or not (maps_dir / f"{area_id}.png").exists():
			continue
		entry = picture_entry(area_id, maps_dir)
		entry.update(parts)
		areas.append(entry)
		if res.get("belt_cells"):
			field[area_id] = {"conveyors": False}
	return areas, field


def add_idle(areas: list, idle: dict, maps_dir: Path) -> list:
	"""`areas` (the `maps.areas` entries) with each area's idle loops, an area without an entry getting one that
	names its pictures."""
	by_area = {e["area"]: {k: v for k, v in e.items() if k != "idle"} for e in areas}
	for area_id, loops in sorted(idle.items()):
		if area_id not in by_area:
			if not (maps_dir / f"{area_id}.png").exists():
				continue
			by_area[area_id] = picture_entry(area_id, maps_dir)
		by_area[area_id]["idle"] = loops
	return [by_area[a] for a in sorted(by_area)]


def picture_entry(area_id: str, maps_dir: Path) -> dict:
	"""An explicit entry replaces the file convention for its area: it names the ground, above and change pictures."""
	entry = {"area": area_id, "image": f"maps/{area_id}.png"}
	if (maps_dir / f"{area_id}_above.png").exists():
		entry["above"] = f"maps/{area_id}_above.png"
	changes = {p.stem.split("@", 1)[1]: f"maps/{p.name}" for p in sorted(maps_dir.glob(f"{area_id}@*.png"))}
	if changes:
		entry["changes"] = changes
	return entry
