"""The field motion as the asset manifest gives it, against the emulator's recordings (record.py), frame by frame.

	python3 -I tools/import/motion/verify_assets.py ASSETS_DIR [--game GAME_DIR] [--out FILE]

For every recorded map with a `maps.areas` entry: each palette track (the first one showing for the recording's
flags, per color) played at 60 frames a second against the recorded CRAM, every recorded field frame, at the best
phase per clock (global tracks share one, entry tracks another); a plane B layer's offset against the cameras the
loader left (the layer lines up where the recording arrived); a wave against the recorded per-line scroll. Prints
a table and writes the results as JSON (default source-material/import/motion/verification_assets.json).
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MOTION = ROOT / "source-material/import/motion"
DAC = (0, 52, 87, 116, 144, 172, 206, 255)


def cram(w: int) -> tuple:
	return DAC[(w >> 1) & 7], DAC[(w >> 5) & 7], DAC[(w >> 9) & 7]


def rgb(text: str) -> tuple:
	return tuple(int(text[i : i + 2], 16) for i in (1, 3, 5))


def snap(c: tuple) -> tuple:
	"""A source color drawn a level off (to keep it apart from others) back to the console's level."""
	return tuple(min(DAC, key=lambda d: abs(d - v)) for v in c)


def shows(track: dict, flags: set) -> bool:
	need = track.get("flag", [])
	block = track.get("unless_flag", [])
	need, block = ([x] if isinstance(x, str) else x for x in (need, block))
	return all(f in flags for f in need) and not any(f in flags for f in block)


def slot_of(name: str) -> tuple[int, int]:
	"""A track's color name: `lLcI` (palette line L, color I) on the pictures, `pI` (line 3) on the people."""
	if name.startswith("p"):
		return 3, int(name[1:])
	line, idx = (int(x) for x in name[1:].split("c"))
	return line, idx


def random_length(track: dict) -> bool:
	ticks = track.get("ticks", 1)
	return any(isinstance(t, dict) for t in (ticks if isinstance(ticks, list) else [ticks]))


def step_at(track: dict, t: int) -> int:
	n = len(track["steps"])
	if n == 1:
		return 0
	ticks = track.get("ticks", 1)
	lengths = ticks if isinstance(ticks, list) else [ticks] * n
	t %= sum(lengths)
	for i, length in enumerate(lengths):
		if t < length:
			return i
		t -= length
	return n - 1


def check_palettes(entry: dict, frames: list, flags: set, people: bool = False) -> list[dict]:
	"""Per clock, the best phase and how many (frame, color) pairs match there: the tracks on the pictures, or with
	`people` those on the people's sheets (against palette line 3). A step of random length is not predicted."""
	owner = {}
	for k, track in enumerate(entry.get("palettes", [])):
		if ("actors" in track.get("targets", [])) != people or random_length(track):
			continue
		if not shows(track, flags):
			continue
		for name in track["colors"]:
			owner.setdefault(name, k)
	out = []
	tracks = entry.get("palettes", [])
	group = [t for t in tracks if ("actors" in t.get("targets", [])) == people and not random_length(t)]
	# Colors no track shows for these flags: the picture's own, as the console has them.
	off = {}
	for track in group:
		for name, color in track["colors"].items():
			if name not in owner:
				off[name] = snap(rgb(color))
	if off:
		hits = 0
		for f in frames:
			for name, want in off.items():
				line, idx = slot_of(name)
				hits += cram(f["cram"][line * 16 + idx]) == want
		out.append({"clock": "off", "colors": len(off), "frames": len(frames), "matching": hits, "of": len(frames) * len(off),
			"ok": hits == len(frames) * len(off)})
	for clock in ("global", "entry"):
		names = [n for n, k in owner.items() if (tracks[k].get("clock") or "global") == clock and len(tracks[k]["steps"]) > 1]
		still = [n for n, k in owner.items() if len(tracks[k]["steps"]) == 1]
		if clock == "global":
			names += still  # one-step tracks match at any phase
		if not names:
			continue
		period = 1
		for n in names:
			tr = tracks[owner[n]]
			ticks = tr.get("ticks", 1)
			total = sum(ticks) if isinstance(ticks, list) else ticks * len(tr["steps"])
			period = period * total // math.gcd(period, total)
		fc0 = frames[0]["fc"]
		obs = []
		for f in frames:
			row = {}
			for n in names:
				line, idx = slot_of(n)
				row[n] = cram(f["cram"][line * 16 + idx])
			obs.append((f["fc"] - fc0 if clock == "entry" else f["fc"], row))
		best = (-1, 0)
		for phase in range(min(period, 4096)):
			hits = 0
			for t, row in obs:
				for n in names:
					tr = tracks[owner[n]]
					step = tr["steps"][step_at(tr, t + phase)]
					want = rgb(step[n]) if n in step else snap(rgb(tr["colors"][n]))
					hits += want == row[n]
			if hits > best[0]:
				best = (hits, phase)
			if hits == len(obs) * len(names):
				break
		out.append({"clock": clock, "colors": len(names), "frames": len(obs), "matching": best[0],
			"of": len(obs) * len(names), "phase": best[1], "ok": best[0] == len(obs) * len(names)})
	return out


def check_layer(entry: dict, rec: dict, frames: list, offset) -> list[dict]:
	"""`offset(scroll, spawn)`: the `at` the converter computes for a leader arriving at `spawn` (pixels)."""
	out = []
	for layer in entry.get("layers", []):
		res = {"layer": layer["image"]}
		cam = frames[0]["camera"]
		sx, sy = layer.get("scroll", [1, 1])
		at = layer.get("at", [0, 0])
		if "wave" not in layer:
			# Where the recording arrived, the converter's rule against the cameras the loader left.
			want = [round(sx * cam[0] - cam[2]), round(sy * cam[1] - cam[3])]
			spawn = [rec["spawn"][0] * 8, rec["spawn"][1] * 8]  # Map_Start_X_Pos and _Y_Pos count 8 pixels
			rule = offset([sx, sy], spawn)
			res.update(at=at, at_rule_at_recorded_spawn=rule, at_from_recording=want, ok=want == rule)
			# A recording that walks: plane B's camera against the ground's over the walk, per axis, and each band's
			# line scroll against the ground's camera.
			last = frames[-1]["camera"]
			for axis, factor in ((0, sx), (1, sy)):
				moved = last[axis] - cam[axis]
				if abs(moved) >= 32:
					rate = (last[axis + 2] - cam[axis + 2]) / moved
					res[f"rate_{'xy'[axis]}"] = [round(rate, 4), factor]
					res["ok"] = res["ok"] and abs(rate - factor) < 0.02
			moved = last[0] - cam[0]
			bands = layer.get("bands", [])
			for band in bands if abs(moved) >= 32 else []:
				line = band["lines"][0] + 4  # the bands are screen lines, as the original's line scroll
				if 0 <= line < 224:
					a, b = frames[0]["hscroll"][line][1], frames[-1]["hscroll"][line][1]
					shift = -(((b - a) + 512) % 1024 - 512)
					res.setdefault("band_rates", []).append([band["lines"], round(shift / moved, 4), band["scroll"]])
					res["ok"] = res["ok"] and abs(shift / moved - band["scroll"]) < 0.02
		else:
			w = layer["wave"]
			fc0 = frames[0]["fc"]
			best = None
			for phase in range(0, 256 * 4):
				diff = n = 0
				for f in frames[::4]:
					t = (f["fc"] - fc0 + phase / 4) / 60
					for line in range(0, 224, 3):
						v = f["hscroll"][line][1]
						v = v - 1024 if v >= 512 else v
						row = line + f["camera"][3]
						pred = round(w["amplitude"] * math.sin(2 * math.pi * (row - w["speed"] * t) / w["wavelength"])) + at[0]
						d = abs(((v - pred) + 16) % 32 - 16) if w["amplitude"] == 16 else abs(v - pred)
						diff += d <= 1
						n += 1
				if best is None or diff > best[0]:
					best = (diff, phase, n)
			res.update(wave_lines_within_1px=best[0], of=best[2], phase_quarter_frames=best[1], ok=best[0] >= 0.95 * best[2])
		out.append(res)
	return out


def main() -> int:
	ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
	ap.add_argument("assets", type=Path)
	ap.add_argument("--game", type=Path, default=ROOT / "source-material/import/game_full")
	ap.add_argument("--recordings", type=Path, default=MOTION / "recordings")
	ap.add_argument("--out", type=Path, default=MOTION / "verification_assets.json")
	args = ap.parse_args()
	sys.path.insert(0, str(ROOT / "tools/import"))
	import convert_maps

	sys.path[:0] = [str(Path.home() / "opencode/psiv-dump"), str(Path(__file__).resolve().parent)]
	import assets_motion
	from layout_export import load_layout_layer

	rom = (ROOT / "source-material/import/rom/psiv-usa.bin").read_bytes()
	motion = json.loads((MOTION / "motion.json").read_text())["maps"]
	manifest = json.loads((args.assets / "assets.json").read_text())
	entries = {e["area"]: e for e in manifest.get("maps", {}).get("areas", [])}
	names = convert_maps.flag_names(Path.home() / "ps4-sega/psivrecomp/disasm/ps4disasm/ps4.constants.asm")
	results = []
	for path in sorted(args.recordings.glob("*.json.gz")):
		rec = json.loads(gzip.open(path).read())
		area = rec["target"]["area"]
		if not rec.get("loaded") or area not in entries:
			continue
		frames = [f for f in rec["frames"] if f["mode"] == 0x0C and f.get("routine", 0) == 0]
		if len(frames) < 120:
			frames = [f for f in rec["frames"] if f["mode"] == 0x0C]
		flags = {names.get(f) for f in rec["target"]["flags"]}
		res = {"recording": path.name.split(".")[0], "area": area, "flags": sorted(f for f in flags if f)}
		res["palettes"] = check_palettes(entries[area], frames, flags) + \
			[dict(p, clock="people " + p["clock"]) for p in check_palettes(entries[area], frames, flags, people=True)]
		res["random"] = sum(random_length(t) for t in entries[area].get("palettes", []))
		mid = int(rec["target"]["map_id"].lstrip("$"), 16)
		fg, bg = load_layout_layer(rom, mid, "fg"), load_layout_layer(rom, mid, "bg")
		sizes = [(lay[1] * 32, lay[2] * 32) if lay and lay[1] else None for lay in (fg, bg)]
		sizes[0] = sizes[0] or sizes[1]
		res["layers"] = check_layer(entries[area], rec, frames,
			lambda scroll, spawn: assets_motion.layer_at(motion[area], scroll, sizes[0], sizes[1], spawn))
		results.append(res)
	args.out.write_text(json.dumps(results, indent="\t") + "\n")
	bad = 0
	for r in results:
		parts = [f"{p['clock']} {p['matching']}/{p['of']}" + ("" if p["ok"] else " MISMATCH") for p in r["palettes"]]
		if r["random"]:
			parts.append(f"{r['random']} with a random step not played")
		for l in r["layers"]:
			if "wave_lines_within_1px" in l:
				parts.append(f"wave {l['wave_lines_within_1px']}/{l['of']}" + ("" if l["ok"] else " OFF"))
			else:
				parts.append(f"layer rule {l['at_rule_at_recorded_spawn']} recorded {l['at_from_recording']}"
					+ "".join(f" rate {k[-1]} {v[0]} (layer {v[1]})" for k, v in l.items() if k.startswith("rate_"))
					+ "".join(f" band {b[0]} {b[1]} (layer {b[2]})" for b in l.get("band_rates", []))
					+ ("" if l["ok"] else " OFF"))
		bad += any(not p["ok"] for p in r["palettes"]) + any(not l["ok"] for l in r["layers"])
		print(f"{r['recording']:28} {' '.join(r['flags']) or '-':28} {'; '.join(parts) or 'nothing to check'}")
	print(f"{len(results)} recordings, {bad} with a difference; {args.out}")
	return 0


if __name__ == "__main__":
	sys.exit(main())
