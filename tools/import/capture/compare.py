"""Hold the converter's reconstructed UI frames against captured frames.

    ~/tools/venv/bin/python -I tools/import/capture/compare.py [--import-dir source-material/import]

For each pair in PAIRS, every window of the reference (a connected group of
the window colours) is looked for in the capture, shifted up to 24 px either
way, by its frame pixels (#6C6C6C, #B4B4B4). Printed per window: its rectangle
in the reference, the best shift, the share of frame pixels that match there,
each edge's match on its own (a lower right or bottom edge means the size
differs), the share of the reference's text pixels (#FCFCFC) found in the
capture, and the text extent against the reference's magenta text boxes.
Writes capture/compare/<name>.png: reference | capture | difference (red:
reference pixel not in the capture, green: capture pixel not in the reference,
inside the reference's windows only).
"""
import argparse
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[3]
PAIRS = [
	("battle", "ui/reference/battle_reconstructed.png", "capture/battle_comd_macr_run.png"),
	("field_menu", "ui/reference/field_menu_reconstructed.png", "capture/menu_field_b.png"),
	("dialogue", "ui/reference/dialogue_reconstructed.png", "capture/newgame_dialogue.png"),
	("dialogue_yes_no", "ui/reference/dialogue_reconstructed.png", "capture/inn_yes_no.png"),
	("title_menu", "ui/reference/title_menu_reconstructed.png", "capture/title_menu_continue_b.png"),
]
FILL, DARK, LIGHT, WHITE, MAGENTA = (0x00, 0x24, 0x6C), (0x6C,) * 3, (0xB4,) * 3, (0xFC,) * 3, (0xFF, 0x00, 0xFF)


def eq(a, c):
	return np.all(a == np.array(c, dtype=np.uint8), axis=-1)


def components(mask):
	"""Bounding boxes (x0, y0, x1, y1 inclusive) of 4-connected groups."""
	h, w = mask.shape
	seen = np.zeros_like(mask, dtype=bool)
	boxes = []
	for y, x in zip(*np.nonzero(mask)):
		if seen[y, x]:
			continue
		stack, box = [(y, x)], [x, y, x, y]
		seen[y, x] = True
		while stack:
			cy, cx = stack.pop()
			box = [min(box[0], cx), min(box[1], cy), max(box[2], cx), max(box[3], cy)]
			for ny, nx in ((cy + 1, cx), (cy - 1, cx), (cy, cx + 1), (cy, cx - 1)):
				if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not seen[ny, nx]:
					seen[ny, nx] = True
					stack.append((ny, nx))
		boxes.append(tuple(box))
	return boxes


def shifted(cap, dx, dy):
	out = np.zeros_like(cap)
	h, w = cap.shape[:2]
	ys, yd = (slice(dy, h), slice(0, h - dy)) if dy >= 0 else (slice(0, h + dy), slice(-dy, h))
	xs, xd = (slice(dx, w), slice(0, w - dx)) if dx >= 0 else (slice(0, w + dx), slice(-dx, w))
	out[yd, xd] = cap[ys, xs]
	return out


def window_report(ref, cap, box):
	x0, y0, x1, y1 = box
	sub = ref[y0:y1 + 1, x0:x1 + 1]
	frame = eq(sub, DARK) | eq(sub, LIGHT)
	if frame.sum() < 16:
		return None
	best = (-1, 0, 0)
	for dy in range(-24, 25):
		for dx in range(-24, 25):
			c = shifted(cap, dx, dy)[y0:y1 + 1, x0:x1 + 1]
			score = np.all(c == sub, axis=-1)[frame].mean()
			if score > best[0]:
				best = (score, dx, dy)
	score, dx, dy = best
	c = shifted(cap, dx, dy)[y0:y1 + 1, x0:x1 + 1]
	match = np.all(c == sub, axis=-1)
	edges = {}
	for name, sl in (("left", np.s_[:, :8]), ("right", np.s_[:, -8:]), ("top", np.s_[:8, :]), ("bottom", np.s_[-8:, :])):
		f = frame[sl]
		edges[name] = match[sl][f].mean() if f.any() else float("nan")
	text = eq(sub, WHITE)
	text_found = (match[text].mean() if text.any() else float("nan"))
	cap_text = eq(c, WHITE)
	ext = None
	if cap_text.any():
		ys, xs = np.nonzero(cap_text)
		ext = (x0 + xs.min() + dx, y0 + ys.min() + dy, x0 + xs.max() + dx, y0 + ys.max() + dy)
	mag = eq(sub, MAGENTA)
	mbox = None
	if mag.any():
		ys, xs = np.nonzero(mag)
		mbox = (x0 + xs.min(), y0 + ys.min(), x0 + xs.max(), y0 + ys.max())
	return score, dx, dy, edges, text_found, ext, mbox


def diff_image(ref, cap, boxes):
	inside = np.zeros(ref.shape[:2], dtype=bool)
	for x0, y0, x1, y1 in boxes:
		inside[y0:y1 + 1, x0:x1 + 1] = True
	d = (cap // 3).copy()
	differ = np.any(ref != cap, axis=-1) & inside
	refwin = ~eq(ref, (0, 0, 0)) & ~eq(ref, MAGENTA)
	d[differ & refwin] = (255, 40, 40)
	d[differ & ~refwin] = (40, 255, 40)
	return d


def find_windows(img):
	"""Window rectangles (x, y, w, h) by the frame: a light ring (#B4B4B4) with
	the dark line (#6C6C6C) inside the outermost fill-coloured column."""
	found = []
	for b in components(eq(img, LIGHT)):
		x, y, w, h = int(b[0]) - 2, int(b[1]) - 2, int(b[2] - b[0]) + 5, int(b[3] - b[1]) + 5
		if w < 16 or h < 16 or x < 0 or y < 0 or x + w > img.shape[1] or y + h > img.shape[0]:
			continue
		mid = y + h // 2
		if tuple(img[mid, x + 1]) == DARK and tuple(img[mid, x]) in (FILL, (0, 0, 0x6C)):
			found.append((x, y, w, h))
	return sorted(set(found), key=lambda r: (r[1], r[0]))


def json_rects(path):
	import json
	d = json.loads(path.read_text())
	out = []
	for sk, sc in d["screens"].items():
		for w in sc.get("windows", []):
			for r in [w.get("rect", {}).get("px")] + [v.get("rect", {}).get("px") for v in w.get("variants", [])]:
				if r:
					out.append(((r["x"], r["y"], r["w"], r["h"]), f"{sk}:{w.get('id')}"))
	return out


def check_json(base):
	known = json_rects(base / "ui" / "original-ui.json")
	print("== every captured window against original-ui.json (rects in px: x, y, w, h)")
	for f in sorted((base / "capture").glob("*.png")):
		if f.stem.endswith("_b") or "@" in f.stem:
			continue
		img = np.array(Image.open(f).convert("RGB"))
		for r in find_windows(img):
			hits = [n for k, n in known if k == r]
			if hits:
				print(f"  {f.stem}: {r} = {hits[0]}")
			else:
				near = min(known, key=lambda k: sum(abs(a - b) for a, b in zip(k[0], r)))
				print(f"  {f.stem}: {r} NOT IN JSON (nearest {near[1]} {near[0]})")


def main():
	ap = argparse.ArgumentParser()
	ap.add_argument("--import-dir", default=str(ROOT / "source-material/import"))
	ap.add_argument("--json", action="store_true", help="also check every capture's windows against original-ui.json")
	args = ap.parse_args()
	base = Path(args.import_dir)
	if args.json:
		check_json(base)
	outdir = base / "capture" / "compare"
	outdir.mkdir(parents=True, exist_ok=True)
	for name, rp, cp in PAIRS:
		ref = np.array(Image.open(base / rp).convert("RGB"))
		cap = np.array(Image.open(base / cp).convert("RGB"))
		win = eq(ref, FILL) | eq(ref, DARK) | eq(ref, LIGHT) | eq(ref, WHITE) | eq(ref, MAGENTA)
		boxes = [b for b in components(win) if (b[2] - b[0]) >= 15 and (b[3] - b[1]) >= 15]
		print(f"== {name}: {rp} vs {cp}")
		for b in sorted(boxes, key=lambda b: (b[1], b[0])):
			r = window_report(ref, cap, b)
			w, h = b[2] - b[0] + 1, b[3] - b[1] + 1
			if r is None:
				print(f"  window {b[0]},{b[1]} {w}x{h}: no frame pixels")
				continue
			score, dx, dy, edges, text, ext, mbox = r
			e = " ".join(f"{k}={v:.2f}" for k, v in edges.items())
			line = f"  window x={b[0]} y={b[1]} {w}x{h} (cells {b[0] / 8:g},{b[1] / 8:g} {w / 8:g}x{h / 8:g}): best shift {dx:+d},{dy:+d} frame match {score:.2f} [{e}]"
			if text == text:
				line += f" text found {text:.2f}"
			if ext:
				line += f" capture text extent {ext}"
			if mbox:
				line += f" ref text box {mbox}"
			print(line)
		img = np.concatenate([ref, np.full((224, 4, 3), 255, np.uint8), cap, np.full((224, 4, 3), 255, np.uint8),
			diff_image(ref, cap, boxes)], axis=1)
		Image.fromarray(img).resize((img.shape[1] * 2, img.shape[0] * 2), Image.NEAREST).save(outdir / f"{name}.png")


if __name__ == "__main__":
	main()
