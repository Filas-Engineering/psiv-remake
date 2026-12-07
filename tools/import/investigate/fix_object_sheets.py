#!/usr/bin/env python3
"""A scratch asset directory with the object actors' sheets re-cut the way the original places them, to check the
proposed assets_people._object_entry fix in the sample without rebuilding the assets.

Each obj.AREA.N sheet in the asset manifest is widened around the pieces' x = 0; the original's x = 0 is the left
edge of the object's cell (the party's pieces span 0..16 too), so the frame is re-cut around x = 8, and the cell's
bottom (the pieces' y = 32, the position being 16 px above the feet cell) becomes the frame's ground row: rows are
added below when the pieces end higher, and `foot` is set when they hang lower. Every other file is linked.

~/tools/venv/bin/python -I tools/import/investigate/fix_object_sheets.py --assets DIR --meta DIR --origins FILE -o DIR
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from PIL import Image


def main() -> int:
	ap = argparse.ArgumentParser()
	ap.add_argument("--assets", type=Path, required=True)
	ap.add_argument("--meta", type=Path, required=True)
	ap.add_argument("--origins", type=Path, required=True)
	ap.add_argument("-o", type=Path, required=True)
	args = ap.parse_args()
	src = args.assets.resolve()
	out = args.o
	out.mkdir(parents=True, exist_ok=True)
	for p in src.iterdir():
		if p.name in ("assets.json", "characters"):
			continue
		link = out / p.name
		if not link.exists():
			link.symlink_to(p)
	chars = out / "characters"
	chars.mkdir(exist_ok=True)
	for p in (src / "characters").iterdir():
		if p.name != "obj" and not (chars / p.name).exists():
			(chars / p.name).symlink_to(p)
	(chars / "objfix").mkdir(exist_ok=True)
	manifest = json.loads((src / "assets.json").read_text())
	extras = json.loads((args.meta / "extras.json").read_text())
	origins = json.loads(args.origins.read_text())["objects"]
	fixed = 0
	for e in manifest["characters"]:
		if not e["id"].startswith("obj.") or "/obj/" not in e["image"]:
			continue
		_, area, n = e["id"].split(".")
		box = origins.get(f"{int(extras[area]['map_id'][1:], 16):03X}:{n}", {}).get("box")
		if not box:
			continue
		x0, y0, x1, y1 = box
		fw, fh = e["frame"]
		sheet = Image.open(src / e["image"]).convert("RGBA")
		cols = sheet.width // fw
		count = cols * (sheet.height // fh)
		half = fw // 2
		nhalf = max(8 - x0, x1 - 8)
		nw = 2 * nhalf
		shift = (nhalf - 8) - half  # new column of the pieces' x = 0 minus the old one
		nh = max(fh, 32 - y0)
		new = Image.new("RGBA", (nw * cols, nh * (sheet.height // fh)))
		for k in range(count):
			cx, cy = k % cols, k // cols
			frame = sheet.crop((cx * fw, cy * fh, cx * fw + fw, cy * fh + fh))
			cell = Image.new("RGBA", (nw, nh))
			cell.paste(frame, (shift, 0))
			new.paste(cell, (cx * nw, cy * nh))
		name = f"characters/objfix/{area}.{n}.png"
		new.save(out / name)
		e["image"] = name
		e["frame"] = [nw, nh]
		if 32 - y0 < nh:
			e["foot"] = 32 - y0
		fixed += 1
	(out / "assets.json").write_text(json.dumps(manifest, indent="\t"))
	print(f"{fixed} object sheets re-cut into {out}")
	return 0


if __name__ == "__main__":
	sys.exit(main())
