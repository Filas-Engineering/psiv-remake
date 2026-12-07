#!/usr/bin/env python3
"""Where each map object's and party member's sprite lies around its position (the object's curr_x/curr_y).

assets_people renders every frame on a canvas cut to the pieces' bounding box and keeps only the horizontal
origin (the canvas is widened so it is the middle column); the sample stands the canvas's bottom row on the
bottom of the actor's cell. This prints, per object, the bottom of the canvas relative to the origin, so the
drawn sprite can be compared with the party's (whose sheets are drawn the same way).

python3 -I tools/import/investigate/sprite_origins.py --rom ROM --disasm DIR --dump DIR [-o OUT.json]
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import assets_people as people  # noqa: E402

_last: dict = {}
_render = people.FrameSet.render


def render(self, pad_to=None):
	w, h, frames, origin = _render(self, pad_to)
	_last["box"] = (origin[0], origin[1], origin[0] + w, origin[1] + h)
	return w, h, frames, origin


people.FrameSet.render = render
_entry = people._object_entry


def entry(*args, **kw):
	_last.pop("box", None)
	e = _entry(*args, **kw)
	if e is not None:
		e = dict(e, box=_last.get("box"))
	return e


people._object_entry = entry


def main() -> int:
	ap = argparse.ArgumentParser()
	ap.add_argument("--rom", type=pathlib.Path, required=True)
	ap.add_argument("--disasm", type=pathlib.Path, required=True)
	ap.add_argument("--dump", type=pathlib.Path, required=True)
	ap.add_argument("-o", type=pathlib.Path)
	args = ap.parse_args()
	sys.path.insert(0, str(args.dump))
	rom = args.rom.read_bytes()
	objs = people.map_object_sprites(rom, args.disasm, args.dump)
	party = {}
	arts, maps = people._party_field_tables(rom, args.disasm)
	for i, pid in enumerate(people.PARTY):
		boxes = []
		for f in range(4):
			mlist, _ = people.anim_list(rom, people._l(rom, maps[i] + 4 * f))
			for m in mlist:
				boxes.append(people.sprite_bbox(people.field_pieces(rom, m)))
		party[pid] = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
	out = {
		"party": party,
		"objects": {f"{mid:03X}:{k}": {"box": e.get("box"), "width": e["width"], "height": e["height"]} for (mid, k), e in objs.items()},
	}
	text = json.dumps(out, indent=1)
	if args.o:
		args.o.write_text(text)
	print("party boxes (x0, y0, x1, y1) around the position:")
	for pid, b in party.items():
		print(f"  {pid}: {b}")
	from collections import Counter
	bottoms = Counter(e["box"][3] for e in out["objects"].values() if e["box"])
	print("object canvas bottom relative to the position (px), count:", sorted(bottoms.items()))
	return 0


if __name__ == "__main__":
	sys.exit(main())
