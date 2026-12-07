"""Reads a 320x224 frame the same way for the original and the remake: text, windows, difference.

The original draws its menu text from 8x8 tiles and its dialogue from an 8x16 one-bit font; the import's
bitmap fonts (assets_full/fonts/menu.png, dialogue.png) are those glyphs, and the remake draws with them
one file pixel a screen pixel. So the same glyph match reads both screens, with no knowledge of either
game's state: a frame is cut into 8x8 cells, each cell's light pixels are looked up among the glyphs.

    text_items(rgb)   -> [{"x", "y", "font", "text"}] runs of matched glyphs, reading order
    windows(rgb)      -> [[x, y, w, h]] boxes filled with the window colour (frame included); vehicle=True in a vehicle battle
    diff(a, b, mask)  -> share of differing pixels and their bounding box
"""
import json
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[3]
FONTS = ROOT / "source-material/import/assets_full/fonts"
FILLS = ((0, 36, 108), (0, 0, 108))   # window fill in the field and in battle, Mega Drive levels (0, 1, 3) and (0, 0, 3) x 36
VEHICLE_FILL = (0, 108, 72)           # a vehicle battle's windows, (0, 3, 2) x 36; its cockpit's screens share it
COCKPIT_TOP = 136                     # the vehicle battle's cockpit picture starts on this row: no window of the battle's below it
CURSOR = ((216, 0, 0), (252, 216, 36), (252, 36, 108))   # the red cursor and its highlight, in its grey outline
OUTLINE = (180, 180, 180)
LIGHT = 150                 # a text pixel: every channel at least this (white, and the grey of a disabled row)
DAC = np.array([0, 52, 87, 116, 144, 172, 206, 255])   # the levels the import's pictures use for Mega Drive levels 0 to 7


class Font:
	def __init__(self, name: str):
		meta = json.loads((FONTS / f"{name}.json").read_text())
		self.w, self.h = meta["cell"]
		img = np.array(Image.open(FONTS / f"{name}.png").convert("RGBA"))
		self.glyphs = {}
		for r, row in enumerate(meta["rows"]):
			for c, ch in enumerate(row):
				cell = img[r * self.h:(r + 1) * self.h, c * self.w:(c + 1) * self.w]
				mask = (cell[..., 3] > 127) & (cell[..., :3].min(axis=-1) >= LIGHT)
				if mask.any():
					self.glyphs.setdefault(np.packbits(mask).tobytes(), ch)


_fonts = {}


def font(name: str) -> Font:
	if name not in _fonts:
		_fonts[name] = Font(name)
	return _fonts[name]


def normalize(rgb: np.ndarray, source: str) -> np.ndarray:
	"""Both sides as Mega Drive level x 36: the harness writes level x 36 already (shadow and highlight fall on
	the nearest level), the import's pictures and the sample's own colours use the console's measured ramp."""
	if source == "orig":
		level = (rgb.astype(int) + 18) // 36
	else:
		level = np.abs(rgb.astype(int)[..., None] - DAC).argmin(axis=-1)
	return (np.minimum(level, 7) * 36).astype(np.uint8)


def load(path, source: str) -> np.ndarray:
	return normalize(np.array(Image.open(path).convert("RGB")), source)


def _cells(rgb: np.ndarray):
	"""Per 8x8 cell: the light pixels packed (8 bytes), and whether every other pixel is one flat dark colour."""
	h, w = rgb.shape[0] // 8, rgb.shape[1] // 8
	light = rgb.min(axis=-1) >= LIGHT
	# a list's rows in a state colour are text too: the guild board's pending jobs in yellow, its paid ones in red
	r, g, b = (rgb[..., i].astype(int) for i in range(3))
	light |= (r >= 216) & (b <= 72) & ((g >= 180) | (g <= 72))
	packed = np.packbits(light[:h * 8, :w * 8].reshape(h, 8, w, 8).transpose(0, 2, 1, 3).reshape(h, w, 64), axis=-1)
	return packed, h, w


def text_items(rgb: np.ndarray) -> list[dict]:
	"""Runs of two or more glyphs on the 8 px grid. A dialogue line (8x16) wins over menu rows (8x8) it covers."""
	packed, h, w = _cells(rgb)
	menu, dlg = font("menu"), font("dialogue")
	empty = bytes(8)
	rows8 = [[packed[r, c].tobytes() for c in range(w)] for r in range(h)]

	def read(r, tall):
		out = []
		for c in range(w):
			key = rows8[r][c] + (rows8[r + 1][c] if tall else b"")
			if key == (empty * 2 if tall else empty):
				out.append(" ")
			else:
				out.append((dlg if tall else menu).glyphs.get(key))
		return out

	def score(chars):
		return sum(1 for ch in chars if ch and ch != " ")

	items, r = [], 0
	while r < h:
		tall = read(r, True) if r + 1 < h else []
		small = read(r, False)
		small2 = read(r + 1, False) if r + 1 < h else []
		if score(tall) >= 2 and score(tall) >= score(small) + score(small2):
			chars, kind, step = tall, "dialogue", 2
		else:
			chars, kind, step = small, "menu", 1
		c = 0
		while c < w:
			if chars[c] and chars[c] != " ":
				d, gap = c, 0
				run = []
				while d < w and chars[d] is not None and gap < 2:
					gap = gap + 1 if chars[d] == " " else 0
					run.append(chars[d])
					d += 1
				text = "".join(run).rstrip()
				if len(text) >= 2 and any(ch.isalnum() for ch in text):
					items.append({"x": c * 8, "y": r * 8, "font": kind, "text": text})
				c = d
			else:
				c += 1
		r += step
	return items


def text_lines(rgb: np.ndarray) -> list[str]:
	"""The frame's text as lines: items of one row joined left to right."""
	rows = {}
	for it in text_items(rgb):
		rows.setdefault(it["y"], []).append(it)
	return ["  ".join(i["text"] for i in sorted(v, key=lambda i: i["x"])) for _, v in sorted(rows.items())]


def windows(rgb: np.ndarray, vehicle: bool = False) -> list[list[int]]:
	"""Boxes of window fill (a normalized frame): connected 8x8 cells that are mostly fill, grown by the 8 px frame around them.
	`vehicle`: a vehicle battle, whose windows have a fill of their own, read above the cockpit picture."""
	if vehicle:
		return [b for b in windows_of(rgb, FILLS + (VEHICLE_FILL,), frames=False) if b[1] + b[3] <= COCKPIT_TOP]
	return windows_of(rgb, FILLS)


def windows_of(rgb: np.ndarray, fills, frames: bool = True) -> list[list[int]]:
	"""`frames`: only boxes with a window's frame (`framed`); a vehicle battle's windows have a frame of their own."""
	h, w = rgb.shape[0] // 8, rgb.shape[1] // 8
	fill = np.zeros(rgb.shape[:2], bool)
	for colour in fills:
		fill |= (rgb == np.array(colour, dtype=rgb.dtype)).all(axis=-1)
	cells = lambda m: m[:h * 8, :w * 8].reshape(h, 8, w, 8).transpose(0, 2, 1, 3).reshape(h, w, 64).sum(axis=-1)       # noqa: E731
	share = cells(fill) / 64
	# a lit cursor fills its cell (36 px in a 24 px outline): the cell is its window's whichever phase of the blink it is in
	lit = np.zeros(rgb.shape[:2], bool)
	for colour in CURSOR:
		lit |= (rgb == np.array(colour, dtype=rgb.dtype)).all(axis=-1)
	inside = (share >= 0.4) | ((cells(lit) >= 30) & (cells((rgb == np.array(OUTLINE, dtype=rgb.dtype)).all(axis=-1)) >= 20))
	seen = np.zeros_like(inside)
	out = []
	for r0 in range(h):
		for c0 in range(w):
			if not inside[r0, c0] or seen[r0, c0]:
				continue
			stack, cells = [(r0, c0)], []
			seen[r0, c0] = True
			while stack:
				r, c = stack.pop()
				cells.append((r, c))
				for rr, cc in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)):
					if 0 <= rr < h and 0 <= cc < w and inside[rr, cc] and not seen[rr, cc]:
						seen[rr, cc] = True
						stack.append((rr, cc))
			if len(cells) < 4:
				continue
			rs, cs = [r for r, _ in cells], [c for _, c in cells]
			x0, y0, x1, y1 = min(cs) * 8, min(rs) * 8, (max(cs) + 1) * 8, (max(rs) + 1) * 8
			# the frame is the cell ring outside the fill, unless the fill already reaches into it
			if share[min(rs), min(cs):max(cs) + 1].mean() > 0.9:
				y0 -= 8
			if share[max(rs), min(cs):max(cs) + 1].mean() > 0.9:
				y1 += 8
			if share[min(rs):max(rs) + 1, min(cs)].mean() > 0.9:
				x0 -= 8
			if share[min(rs):max(rs) + 1, max(cs)].mean() > 0.9:
				x1 += 8
			box = [max(x0, 0), max(y0, 0), min(x1, w * 8) - max(x0, 0), min(y1, h * 8) - max(y0, 0)]
			if not frames or framed(rgb, box):
				out.append(box)
			elif (inner := trimmed(rgb, box)) is not None:
				out.append(inner)
	return sorted(out, key=lambda b: (b[1], b[0]))


def trimmed(rgb: np.ndarray, box, reach: int = 4):
	"""A window whose fill runs into a background of the same colour (Zio's battle: the dark blue of the battle's window
	fill in the clouds beside the command window) is one box of fill with the background's cells: the largest box inside
	it, up to `reach` cells off each side, with a window's whole frame (a light line along most of each of its four
	edges, which the clouds' light pixels are not), or None."""
	x, y, w, h = box
	best = None
	for left in range(reach + 1):
		for right in range(reach + 1):
			for top in range(reach + 1):
				for bottom in range(reach + 1):
					if not left + right + top + bottom:
						continue
					inner = [x + 8 * left, y + 8 * top, w - 8 * (left + right), h - 8 * (top + bottom)]
					if inner[2] < 32 or inner[3] < 24 or (best and inner[2] * inner[3] <= best[2] * best[3]):
						continue
					if framed(rgb, inner, share=0.8, edges=4):
						best = inner
	return best


def framed(rgb: np.ndarray, box, share: float = 0.15, edges: int = 3) -> bool:
	"""Whether a box of fill has a window's frame: a light line along at least three of its edges (each edge's best row or
	column of its 8 px band, 15% of its length at least; one too short to measure counts). A map's tiles in the fill's
	colour (the Climate Center's walls) have one such line at most."""
	x, y, w, h = box
	light = rgb.min(axis=-1) >= LIGHT
	def line(band, length):
		return length <= 0 or max(band[i].mean() for i in range(band.shape[0])) >= share
	lit = [line(light[y:y + 8, x + 8:x + w - 8], w - 16), line(light[y + h - 8:y + h, x + 8:x + w - 8], w - 16),
		line(light[y + 8:y + h - 8, x:x + 8].T, h - 16), line(light[y + 8:y + h - 8, x + w - 8:x + w].T, h - 16)]
	return sum(lit) >= edges


def diff(a: np.ndarray, b: np.ndarray, mask: np.ndarray | None = None, tolerance: int = 24):
	"""Share of pixels (outside mask) whose colour differs by more than tolerance on any channel, and their box."""
	if a.shape != b.shape:
		return {"share": 1.0, "box": None, "note": f"sizes {a.shape[1]}x{a.shape[0]} and {b.shape[1]}x{b.shape[0]}"}
	bad = (np.abs(a.astype(int) - b.astype(int)).max(axis=-1) > tolerance)
	if mask is not None:
		bad &= ~mask
	total = bad.size if mask is None else int((~mask).sum())
	if not bad.any():
		return {"share": 0.0, "box": None}
	ys, xs = np.nonzero(bad)
	return {"share": round(float(bad.sum()) / max(total, 1), 4),
		"box": [int(xs.min()), int(ys.min()), int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)]}


def best_shift(a: np.ndarray, b: np.ndarray, reach: int = 64, step: int = 8, rows: int = 152, tolerance: int = 24):
	"""The move of b (dx, dy in pixels, on the 8 px grid) that makes the field part of the screens (the rows above
	the dialogue box) agree best, and the share of pixels still differing there: a camera that centres elsewhere."""
	best = None
	h, w = min(rows, a.shape[0]), a.shape[1]
	for dy in range(-reach, reach + 1, step):
		for dx in range(-reach, reach + 1, step):
			ya, yb = max(0, dy), max(0, -dy)
			xa, xb = max(0, dx), max(0, -dx)
			hh, ww = h - abs(dy), w - abs(dx)
			part = np.abs(a[ya:ya + hh, xa:xa + ww].astype(int) - b[yb:yb + hh, xb:xb + ww].astype(int)).max(axis=-1) > tolerance
			share = float(part.mean())
			if best is None or share < best[2] - 1e-9 or (abs(share - best[2]) < 1e-9 and abs(dx) + abs(dy) < abs(best[0]) + abs(best[1])):
				best = (dx, dy, share)
	return best


def side_by_side(a: np.ndarray, b: np.ndarray, path: Path, mask: np.ndarray | None = None, tolerance: int = 24):
	"""original | remake | difference (red where they differ, grey where masked), at 2x."""
	h, w = a.shape[:2]
	if b.shape != a.shape:
		b = np.array(Image.fromarray(b).resize((w, h), Image.NEAREST))
	bad = np.abs(a.astype(int) - b.astype(int)).max(axis=-1) > tolerance
	d = (a // 3).astype(np.uint8)
	d[bad] = (255, 40, 40)
	if mask is not None:
		d[mask] = (90, 90, 90)
	sheet = np.concatenate([a, np.zeros((h, 4, 3), np.uint8), b, np.zeros((h, 4, 3), np.uint8), d], axis=1)
	im = Image.fromarray(sheet)
	path.parent.mkdir(parents=True, exist_ok=True)
	im.resize((im.width * 2, im.height * 2), Image.NEAREST).save(path)
