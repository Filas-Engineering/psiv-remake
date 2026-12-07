#!/usr/bin/env python3
"""Talk points of the imported game: does the drawn sprite, the actor's cell and the interact hook line up with the
original object, and can the party stand next to it?

Reads the merged game directory (areas with hooks), the map import's meta (extras.json, report.json), the asset
manifest (characters), sprite_origins.py's output and psiv-dump's map records (raw object positions). Writes a JSON
of every case and prints the counts per class.

python3 -I tools/import/investigate/talk_points.py --game DIR --meta DIR --assets DIR --origins FILE --dump DIR [-o OUT]
"""
from __future__ import annotations

import argparse
import collections
import json
import pathlib
import sys


def nbrs(c):
	x, y = c
	return ((x, y - 1), (x + 1, y), (x, y + 1), (x - 1, y))


def main() -> int:
	ap = argparse.ArgumentParser()
	ap.add_argument("--game", type=pathlib.Path, required=True)
	ap.add_argument("--meta", type=pathlib.Path, required=True)
	ap.add_argument("--assets", type=pathlib.Path, required=True)
	ap.add_argument("--origins", type=pathlib.Path, required=True)
	ap.add_argument("--dump", type=pathlib.Path, required=True)
	ap.add_argument("-o", type=pathlib.Path)
	args = ap.parse_args()

	game = json.loads((args.game / "game.json").read_text())
	extras = json.loads((args.meta / "extras.json").read_text())
	report = json.loads((args.meta / "report.json").read_text())
	manifest = json.loads((args.assets / "assets.json").read_text())
	origins = json.loads(args.origins.read_text())["objects"]
	chars = {c["id"]: c for c in manifest["characters"]}
	nameless = set(game.get("nameless_actors", []))

	counts = collections.Counter()
	cases = collections.defaultdict(list)
	per_area = {}
	for rel in game["areas"]:
		f = args.game / rel
		area_id = f.stem
		if not f.is_file():
			continue
		a = json.loads(f.read_text())
		ex = extras.get(area_id)
		if not ex:
			continue
		grid = a["map"]
		h, w = len(grid), len(grid[0])

		def floor(c):
			return 0 <= c[0] < w and 0 <= c[1] < h and grid[c[1]][c[0]] == "."

		exits = {tuple(e["at"]) for e in a.get("exits", [])}
		markers = {tuple(v) for v in a.get("markers", {}).values()}
		solid = set()
		for key in ("chests", "shops", "rests", "ports"):
			solid |= {tuple(o["at"]) for o in a.get(key, []) if "at" in o}
		hooks = [hk for hk in a.get("hooks", []) if hk.get("trigger") == "interact"]
		solid |= {tuple(hk["at"]) for hk in hooks if hk.get("solid", "always") == "always"}
		seen, todo = set(), [m for m in markers if floor(m) and m not in solid]
		while todo:
			c = todo.pop()
			if c in seen:
				continue
			seen.add(c)
			if c in exits and c not in markers:
				continue
			todo += [n for n in nbrs(c) if floor(n) and n not in solid and n not in seen]
		stand_ok = {c for c in seen if c not in exits or c in markers}

		mid = int(ex["map_id"].lstrip("$"), 16)
		raw_file = args.dump / "out" / "handoff" / "maps" / f"map_{mid:03X}.json"
		raw = json.loads(raw_file.read_text())["objects"] if raw_file.is_file() else []
		for hk in hooks:
			hid = hk["id"]
			at = tuple(hk["at"])
			stands = [n for n in nbrs(at) if n in stand_ok]
			kind = "spot" if hid.startswith("spot_") else "actor" if hid in nameless else "npc" if hid.startswith("npc_") else "other"
			counts[f"hooks.{kind}"] += 1
			if not stands:
				counts[f"unreachable.{kind}"] += 1
				cases["unreachable"].append(f"{area_id}:{hid} at {list(at)}")
			if kind not in ("actor", "npc"):
				continue
			n = int(hid.split(".")[-1] if kind == "actor" else hid.removeprefix("npc_"))
			npc = ex["npcs"][n]
			orig = tuple(npc["at"])
			o = raw[n] if n < len(raw) else None
			half_x = bool(o and o["x_tile"] % 2)
			half_y = bool(o and o["y_tile"] % 2)
			if half_x or half_y:
				counts[f"half_cell.{kind}"] += 1
				cases["half_cell"].append(f"{area_id}:{hid} raw ({o['x_tile']}, {o['y_tile']}) -> {list(orig)}")
			if at != orig:
				code = grid[at[1]][at[0]]
				if not floor(at):
					why = "wall_or_counter"
				elif "solid" in hk and ("block_flag" in hk or "require_flag" in hk):
					why = "first_free_cell_flag"
				else:
					why = "moved_floor"
				dist = abs(at[0] - orig[0]) + abs(at[1] - orig[1])
				counts[f"moved.{kind}.{why}"] += 1
				cases[f"moved.{why}"].append(f"{area_id}:{hid} object at {list(orig)}, hook at {list(at)} ('{code}', {dist} away)")
			if kind != "actor":
				continue
			ch = chars.get(hid)
			box = origins.get(f"{mid:03X}:{n}", {}).get("box")
			if not ch or ch["image"].endswith("clear.png"):
				counts["actor.drawn_as_nothing"] += 1
				cases["drawn_as_nothing"].append(f"{area_id}:{hid} ({npc['object']})")
				continue
			if not box:
				counts["actor.no_box"] += 1
				continue
			x0, y0, x1, y1 = box
			# The sample: the frame bottom-centered on the actor's cell. assets_people widens the frame so the pieces'
			# x = 0 is its middle column, so the pieces start at the cell's middle + x0, and the frame's bottom row
			# (the pieces' y1) is the cell's bottom.
			drawn_left = at[0] * 16 + 8 + x0
			drawn_bottom = at[1] * 16 + 16
			ox = o["x_tile"] * 8 if o else orig[0] * 16
			oy = o["y_tile"] * 8 if o else (orig[1] - 1) * 16
			dx = drawn_left - (ox + x0)
			dy = drawn_bottom - (oy + y1)
			counts[f"actor.dx.{dx:+d}"] += 1
			counts[f"actor.dy.{dy:+d}"] += 1
			if dx or dy:
				cases["sprite_offset"].append(f"{area_id}:{hid} dx {dx:+d} dy {dy:+d} box {box}")
			# The cell to the right of a cell-aligned person shows half the sprite; when it is free floor the party can walk
			# into the drawn person.
			if dx == 8 and (at[0] + 1, at[1]) in stand_ok and (at[0] + 1, at[1]) not in {tuple(x["at"]) for x in hooks}:
				counts["actor.right_half_on_free_floor"] += 1
		per_area[area_id] = len(hooks)

	not_placed = [s for s in report["hooks_not_placed"] if ": npc_" in s]
	counts["not_placed.objects"] = len(not_placed)
	counts["not_placed.spots"] = len(report["hooks_not_placed"]) - len(not_placed)
	out = {"counts": dict(sorted(counts.items())), "cases": {k: v for k, v in sorted(cases.items())}, "not_placed_objects": not_placed}
	if args.o:
		args.o.write_text(json.dumps(out, indent=1))
	for k, v in sorted(counts.items()):
		print(f"{k}: {v}")
	return 0


if __name__ == "__main__":
	sys.exit(main())
