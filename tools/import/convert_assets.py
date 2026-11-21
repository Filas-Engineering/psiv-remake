#!/usr/bin/env python3
"""Build an asset directory for the MonoGame sample from the Phantasy Star IV (USA) ROM's art.

	python3 -I tools/import/convert_assets.py --dump ~/opencode/psiv-dump --disasm PATH/ps4disasm --rom ROM \\
		[--data source-material/import/game_full] [--areas source-material/import/areas] [-o source-material/import/assets]

Writes `assets.json` and PNG sheets in the layout of docs/assets.md, plus `maps/` (every area drawn whole, for the
manifest change ASSETS.md asks for) and `original/` (the battle figures at the ROM's own resolution). See ASSETS.md.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import multiprocessing
import struct
import sys
import zlib
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ROM_SHA1 = "bc7ff6d6a8408f38562bc610f24645cad6c42629"

# The Mega Drive DAC: a CRAM component (0-7) to an 8-bit level.
DAC = (0, 52, 87, 116, 144, 172, 206, 255)

# The sample draws a battle figure's file pixel at size / 16 screen pixels (`Art.Stand`): members seen from behind
# at 144 (9x), enemies at 176 (11x) for up to three. The original's 320-pixel screen fills the 1280-pixel window at
# 4x, so figures are resampled to draw at about 4x until the manifest can give a scale (ASSETS.md).
SCREEN_SCALE = 4
BACK_FIGURE_CELL = 144
ENEMY_FIGURE_CELL = 176

# Battle_SetupBackground: BattleBGArtPtrs rows (art, Enigma map, palette) by index; Battle_BackgroundIndexes by map;
# EventBattleBGIndexes by event battle (the boss_NN encounters); Motavia uses Mota_Battle_BG_Index (the terrain the
# party stands on), Dezolis's desert row 4 becomes 5 after EventFlag_DarkForce2.
MOTAVIA_BACKDROP = 0  # desert, the most common Motavian ground
WORLD_MAPS = (0, 1)
MOTAVIA_BG_BANDS = 0x10BE02  # loc_10BE02: 16 pointers to uncompressed 128x8 chunk bands (convert_maps.py)
DEZOLIS_BG_BANDS = 0x1175C4

# LoadTreasureChests: Nemesis chest art at tile $4DC, mappings loc_51462 (closed) and loc_5146A (open), palette line 0.
CHEST_ART = 0x2975AE
CHEST_ART_PLANT = 0x2976FA  # Map_General_Var $32 (the plants' white chests)
CHEST_CLOSED_MAP = 0x51462
CHEST_OPEN_MAP = 0x5146A


# ---------------------------------------------------------------- pictures

def cram(word: int) -> tuple[int, int, int, int]:
	return DAC[(word >> 1) & 7], DAC[(word >> 5) & 7], DAC[(word >> 9) & 7], 255


class Image:
	def __init__(self, w: int, h: int, px: bytes | bytearray | None = None):
		self.w, self.h = w, h
		self.px = bytearray(px) if px is not None else bytearray(w * h * 4)
		if len(self.px) != w * h * 4:
			raise ValueError(f"image {w}x{h} with {len(self.px)} bytes")

	def crop(self, x: int, y: int, w: int, h: int) -> Image:
		out = Image(w, h)
		for row in range(h):
			sy = y + row
			if not 0 <= sy < self.h:
				continue
			x0, x1 = max(x, 0), min(x + w, self.w)
			if x0 >= x1:
				continue
			s = (sy * self.w + x0) * 4
			d = (row * w + x0 - x) * 4
			out.px[d : d + (x1 - x0) * 4] = self.px[s : s + (x1 - x0) * 4]
		return out

	def paste(self, src: Image, x: int, y: int, over: bool = False) -> None:
		for row in range(src.h):
			dy = y + row
			if not 0 <= dy < self.h:
				continue
			x0, x1 = max(x, 0), min(x + src.w, self.w)
			if x0 >= x1:
				continue
			s = (row * src.w + x0 - x) * 4
			d = (dy * self.w + x0) * 4
			if not over:
				self.px[d : d + (x1 - x0) * 4] = src.px[s : s + (x1 - x0) * 4]
				continue
			for k in range(x1 - x0):
				if src.px[s + 4 * k + 3]:
					self.px[d + 4 * k : d + 4 * k + 4] = src.px[s + 4 * k : s + 4 * k + 4]

	def reduce(self, factor: float) -> Image:
		"""Downscale that keeps pixel art crisp: each output pixel takes the color covering most of its area, or stays
		clear when less than half of it is opaque, so no blended colors appear."""
		w, h = max(1, round(self.w * factor)), max(1, round(self.h * factor))
		out = Image(w, h)
		fx, fy = self.w / w, self.h / h
		for oy in range(h):
			y0, y1 = oy * fy, (oy + 1) * fy
			for ox in range(w):
				x0, x1 = ox * fx, (ox + 1) * fx
				votes: dict[bytes, float] = {}
				clear = 0.0
				for sy in range(int(y0), min(self.h, int(y1 + 0.999))):
					wy = min(y1, sy + 1) - max(y0, sy)
					for sx in range(int(x0), min(self.w, int(x1 + 0.999))):
						a = (min(x1, sx + 1) - max(x0, sx)) * wy
						if a <= 0:
							continue
						o = (sy * self.w + sx) * 4
						if self.px[o + 3]:
							c = bytes(self.px[o : o + 4])
							votes[c] = votes.get(c, 0.0) + a
						else:
							clear += a
				if votes and sum(votes.values()) >= clear:
					o = (oy * w + ox) * 4
					out.px[o : o + 4] = max(votes.items(), key=lambda kv: kv[1])[0]
		return out

	def resample(self, factor: float) -> Image:
		"""Area-weighted downscale (premultiplied), so small figures keep their colors and outline."""
		w, h = max(1, round(self.w * factor)), max(1, round(self.h * factor))
		out = Image(w, h)
		fx, fy = self.w / w, self.h / h
		for oy in range(h):
			y0, y1 = oy * fy, (oy + 1) * fy
			for ox in range(w):
				x0, x1 = ox * fx, (ox + 1) * fx
				acc = [0.0, 0.0, 0.0, 0.0]
				area = 0.0
				for sy in range(int(y0), min(self.h, int(y1 + 0.999))):
					wy = min(y1, sy + 1) - max(y0, sy)
					if wy <= 0:
						continue
					for sx in range(int(x0), min(self.w, int(x1 + 0.999))):
						wx = min(x1, sx + 1) - max(x0, sx)
						if wx <= 0:
							continue
						a = wx * wy
						o = (sy * self.w + sx) * 4
						al = self.px[o + 3] / 255.0
						acc[0] += self.px[o] * al * a
						acc[1] += self.px[o + 1] * al * a
						acc[2] += self.px[o + 2] * al * a
						acc[3] += al * a
						area += a
				if acc[3] <= 0:
					continue
				alpha = acc[3] / area
				o = (oy * w + ox) * 4
				out.px[o : o + 4] = bytes((round(acc[0] / acc[3]), round(acc[1] / acc[3]), round(acc[2] / acc[3]), min(255, round(alpha * 255))))
		return out

	def flip_h(self) -> Image:
		out = Image(self.w, self.h)
		for y in range(self.h):
			for x in range(self.w):
				s = (y * self.w + x) * 4
				d = (y * self.w + self.w - 1 - x) * 4
				out.px[d : d + 4] = self.px[s : s + 4]
		return out

	def opaque_box(self) -> tuple[int, int, int, int] | None:
		xs, ys = [], []
		for y in range(self.h):
			row = self.px[y * self.w * 4 : (y + 1) * self.w * 4]
			if any(row[3::4]):
				ys.append(y)
				alphas = row[3::4]
				xs.append(next(i for i, a in enumerate(alphas) if a))
				xs.append(len(alphas) - 1 - next(i for i, a in enumerate(reversed(alphas)) if a))
		if not ys:
			return None
		return min(xs), min(ys), max(xs) + 1, max(ys) + 1

	def save(self, path: Path) -> None:
		raw = bytearray()
		stride = self.w * 4
		for y in range(self.h):
			raw.append(0)
			raw += self.px[y * stride : (y + 1) * stride]

		def chunk(tag: bytes, body: bytes) -> bytes:
			return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF)

		data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", self.w, self.h, 8, 6, 0, 0, 0))
		data += chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b"")
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_bytes(data)


def sheet(frames: list[Image], columns: int = 0) -> tuple[Image, list[int]]:
	"""Equal frames in a grid, numbered left to right then top to bottom."""
	w, h = frames[0].w, frames[0].h
	columns = columns or min(len(frames), 16)
	rows = (len(frames) + columns - 1) // columns
	out = Image(w * columns, h * rows)
	for i, f in enumerate(frames):
		out.paste(f, (i % columns) * w, (i // columns) * h)
	return out, list(range(len(frames)))


def frames_of(entry: dict) -> list[Image]:
	return [Image(entry["width"], entry["height"], f) for f in entry["frames"]]


def recenter(frames: list[Image], anchor_x: int) -> list[Image]:
	"""Widen frames so the original's anchor column is the middle (the sample stands a frame on its bottom middle)."""
	w = frames[0].w
	half = max(anchor_x, w - anchor_x)
	out = []
	for f in frames:
		g = Image(2 * half, f.h)
		g.paste(f, half - anchor_x, 0)
		out.append(g)
	return out


def trim_shared(frames: list[Image], keep_bottom: bool = True) -> list[Image]:
	"""Crops the empty border every frame shares, keeping the bottom edge (the feet) and the horizontal middle."""
	boxes = [b for b in (f.opaque_box() for f in frames) if b]
	if not boxes:
		return frames
	w = frames[0].w
	x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
	x1 = max(b[2] for b in boxes)
	half = max(w // 2 - x0, x1 - w // 2)
	left = w // 2 - half
	bottom = frames[0].h if keep_bottom else max(b[3] for b in boxes)
	return [f.crop(left, y0, 2 * half, bottom - y0) for f in frames]


# ---------------------------------------------------------------- field maps

def render_map(rom: bytes, map_id: int) -> tuple[Image, Image]:
	"""The map's two planes drawn as the original draws them (Plane B, then Plane A), and its high-priority pixels."""
	import map_vram
	from layout_export import iter_layout_cells, load_layout_layer
	from map_chunks import load_chunk_table
	from map_parse import parse_map
	from map_render import load_pattern_tiles

	map_vram.md_rgb555_to_rgba = lambda word, transparent_index=False: cram(word)
	chunk_table = load_chunk_table(rom, map_id)
	patterns = load_pattern_tiles(rom, map_id)
	vram = map_vram.build_vram_tiles(rom, map_id)
	lines = map_vram.load_map_palette(rom, map_id)
	pm = parse_map(rom, map_id)
	layers = []
	if map_id in WORLD_MAPS:
		bands = MOTAVIA_BG_BANDS if map_id == 0 else DEZOLIS_BG_BANDS
		ptrs = [struct.unpack_from(">I", rom, bands + 4 * i)[0] for i in range(16)]
		layers.append(("bg", b"".join(rom[p : p + 1024] for p in ptrs), 128, 128))
	else:
		for name in ("bg", "fg"):
			loaded = load_layout_layer(rom, map_id, name)
			if loaded and loaded[1] > 0 and loaded[2] > 0 and loaded[0]:
				layers.append((name, *loaded))
	width = max(stride for _, _, stride, _ in layers) * 32
	height = max(rows for _, _, _, rows in layers) * 32
	cache: dict[tuple, list[bytes]] = {}

	def rows_of(tile: int, line: int, hf: bool, vf: bool) -> list[bytes] | None:
		key = (tile, line, hf, vf)
		if key not in cache:
			pixels = vram.get(tile) or patterns.get(tile)
			if pixels is None:
				cache[key] = None
			else:
				pal = lines[line] if line < len(lines) else lines[0]
				out = []
				for y in range(8):
					sy = 7 - y if vf else y
					row = bytearray()
					for x in range(8):
						sx = 7 - x if hf else x
						row += bytes(pal[pixels[sy * 8 + sx] & 15])
					out.append(bytes(row))
				cache[key] = out
		return cache[key]

	planes = {}
	above = Image(width, height)
	for name, layout, stride, nrows in layers:
		img = Image(width, height)
		alt_bg = name == "bg" and pm.map_data_manager == 8
		for cx, cy, cells in iter_layout_cells(layout, stride, nrows, chunk_table):
			for local, cell in enumerate(cells):
				rows = rows_of(cell.tile, 0 if alt_bg else cell.palette_line, cell.h_flip, cell.v_flip)
				if rows is None:
					continue
				ox, oy = (cx * 4 + local % 4) * 8, (cy * 4 + local // 4) * 8
				target = [img] + ([above] if cell.word & 0x8000 else [])
				for t in target:
					for y in range(8):
						o = ((oy + y) * width + ox) * 4
						t.px[o : o + 32] = rows[y]
		planes[name] = img
	out = Image(width, height)
	backdrop = lines[0][0] if lines else (0, 0, 0, 0)
	out.px[:] = bytes((*backdrop[:3], 255)) * (width * height)
	for name in ("bg", "fg"):
		if name in planes:
			out.paste(planes[name], 0, 0, over=True)
	return out, above


def chest_pictures(rom: bytes, map_id: int, plant: bool) -> tuple[Image, Image]:
	import map_vram
	import assets_people as people

	map_vram.md_rgb555_to_rgba = lambda word, transparent_index=False: cram(word)
	lines = map_vram.load_map_palette(rom, map_id)
	tiles = people.tiles_nem(rom, CHEST_ART_PLANT if plant else CHEST_ART)
	pals = [[(0, 0, 0, 0)] + [tuple(c) for c in line[1:]] for line in lines]
	out = []
	for mapping in (CHEST_CLOSED_MAP, CHEST_OPEN_MAP):
		pieces = people.field_pieces(rom, mapping)
		x0, y0, x1, y1 = people.sprite_bbox(pieces)
		cv = people.Canvas(x1 - x0, y1 - y0)
		people.draw_sprite(cv, -x0, -y0, pieces, lambda i: tiles[i] if 0 <= i < len(tiles) else None, pals)
		img = Image(cv.w, cv.h, cv.rgba())
		out.append(img.crop((img.w - 16) // 2, img.h - 16, 16, 16))
	return out[0], out[1]


def map_job(job: tuple) -> dict:
	rom_path, dump, area_id, map_id, grid, special, out_dir = job
	sys.path.insert(0, str(dump))
	sys.path.insert(0, str(Path(__file__).resolve().parent))
	rom = Path(rom_path).read_bytes()
	try:
		full, above = render_map(rom, map_id)
		full, above = (img.crop(0, 0, len(grid[0]) * 16, len(grid) * 16) for img in (full, above))
	except Exception as e:  # a map the decoders cannot read keeps the kind's tileset
		return {"area": area_id, "error": f"{type(e).__name__}: {e}"}
	full.save(Path(out_dir) / "maps" / f"{area_id}.png")
	if any(above.px[3::4]):
		above.save(Path(out_dir) / "maps" / f"{area_id}_above.png")
	result = build_tileset(full, grid, special)
	result["area"] = area_id
	result["size"] = [full.w, full.h]
	if special.get("chest"):
		closed, opened = chest_pictures(rom, map_id, special.get("plant", False))
		result["tiles"].extend([closed.px, opened.px])
		result["objects"]["chest_closed"] = len(result["tiles"]) - 2
		result["objects"]["chest_open"] = len(result["tiles"]) - 1
	return result


def build_tileset(full: Image, grid: list[str], special: dict) -> dict:
	"""The closest the hash-picking tileset gets to the map: its most common 16 px blocks per kind of cell."""
	h, w = len(grid), len(grid[0])
	counts: dict[str, Counter] = {"floor": Counter(), "wall_top": Counter(), "wall_face": Counter(), "water": Counter()}
	blocks: dict[bytes, bytes] = {}

	def block(x: int, y: int) -> bytes:
		b = bytes(full.crop(x * 16, y * 16, 16, 16).px)
		key = hashlib.sha1(b).digest()
		blocks[key] = b
		return key

	for y in range(h):
		for x in range(w):
			c = grid[y][x]
			if c == "#":
				below = grid[y + 1][x] if y + 1 < h else "#"
				counts["wall_face" if below != "#" else "wall_top"][block(x, y)] += 1
			elif c == "~":
				counts["water"][block(x, y)] += 1
			else:
				counts["floor"][block(x, y)] += 1
	tiles: list[bytes] = []
	index: dict[bytes, int] = {}

	def tile(key: bytes) -> int:
		if key not in index:
			index[key] = len(tiles)
			tiles.append(blocks[key])
		return index[key]

	result: dict = {"tiles": tiles, "objects": {}}
	floor = counts["floor"].most_common()
	if floor:
		total = sum(n for _, n in floor)
		# The floor list repeats a block by its share, so the hash picks blocks as often as the map shows them.
		# The ground: the few blocks that cover most of the floor. Buildings, furniture and paths are single blocks
		# that only make sense in their place, so they are left out rather than scattered by the hash.
		main = []
		covered = 0
		for k, n in floor:
			if main and (len(main) == 4 or covered >= 0.6 * total or n < 0.05 * total):
				break
			main.append((k, n))
			covered += n
		slots = []
		for k, n in main:
			slots += [tile(k)] * max(1, round(12 * n / covered))
		result["floor"] = slots
		rest = [(k, n) for k, n in floor[len(main) : len(main) + 6] if n >= 0.01 * total]
		if rest:
			result["decor"] = [tile(k) for k, _ in rest]
			result["decor_one_in"] = max(4, min(99, round(total / max(1, sum(n for _, n in rest)))))
	for kind in ("wall_top", "wall_face"):
		common = counts[kind].most_common(4)
		if common:
			result[kind] = [tile(k) for k, _ in common]
			total = sum(counts[kind].values())
			result[f"{kind}_alt_one_in"] = max(1, min(99, round(total / max(1, total - common[0][1]))))
	water = counts["water"].most_common(4)
	if water:
		result["water"] = [tile(k) for k, _ in water]
	for name, cells in special.get("cells", {}).items():
		c = Counter(block(x, y) for x, y in cells if 0 <= x < w and 0 <= y < h)
		if c:
			result["objects"][name] = tile(c.most_common(1)[0][0])
	return result


# ---------------------------------------------------------------- battle backdrops

def asm_tables(disasm: Path) -> tuple[dict[str, str], dict[str, list[int]], list[tuple[str, str, str]]]:
	"""binclude paths by label, the byte tables the backdrop code reads, and BattleBGArtPtrs rows."""
	labels: dict[str, str] = {}
	tables: dict[str, list[int]] = {}
	rows: list[tuple[str, str, str]] = []
	current = None
	ptrs: list[str] = []
	for line in (disasm / "ps4.asm").read_text(errors="replace").splitlines():
		code = line.split(";")[0]
		if "binclude" in code and ":" in code:
			label = code.split(":")[0].strip()
			labels[label] = code.split('"')[1]
		stripped = code.strip()
		if stripped.endswith(":") and not code.startswith(("\t", " ")):
			current = stripped[:-1]
			continue
		if current in ("Battle_BackgroundIndexes", "EventBattleBGIndexes") and stripped.startswith("dc.b"):
			tables.setdefault(current, []).extend(int(v.strip().replace("$", "0x"), 0) for v in stripped[4:].split(","))
		elif current == "BattleBGArtPtrs" and stripped.startswith("dc.l"):
			ptrs.append(stripped[4:].strip())
		elif current and current != "BattleBGArtPtrs" and ptrs and not rows:
			rows = [tuple(ptrs[i : i + 3]) for i in range(0, len(ptrs) - 2, 3)]
	if not rows:
		rows = [tuple(ptrs[i : i + 3]) for i in range(0, len(ptrs) - 2, 3)]
	return labels, tables, rows


def label_bytes(rom: bytes, disasm: Path, labels: dict[str, str], label: str) -> tuple[bytes, int]:
	"""The data of a binclude'd label and where it sits in the retail ROM (found by content)."""
	data = (disasm / labels[label]).read_bytes()
	at = rom.find(data)
	if at < 0:
		raise ValueError(f"{label} not in the ROM")
	return data, at


def render_backdrop(rom: bytes, disasm: Path, labels: dict[str, str], row: tuple[str, str, str]) -> Image:
	import assets_enemies as enemies

	art, _ = label_bytes(rom, disasm, labels, row[0])
	tiles_raw = enemies.nem_decompress(art)
	tiles = [tiles_raw[i : i + 64] for i in range(0, len(tiles_raw) - 63, 64)]
	words = enemies.eni_decompress((disasm / labels[row[1]]).read_bytes())
	pal_data, _ = label_bytes(rom, disasm, labels, row[2])
	# Palette_Table_Buffer: color 0 cleared, then 13 colors from the table into line 0 (trap #1, d7 = $C).
	colors = [0] + [struct.unpack_from(">H", pal_data, 2 * i)[0] for i in range(len(pal_data) // 2)]
	colors += [0] * (64 - len(colors))
	lines = [[cram(c) for c in colors[16 * k : 16 * k + 16]] for k in range(4)]
	cols = 64
	rows = (len(words) + cols - 1) // cols
	img = Image(cols * 8, rows * 8)
	img.px[:] = bytes(lines[0][0]) * (cols * 8 * rows * 8)
	for i, wd in enumerate(words):
		t = wd & 0x7FF
		if t >= len(tiles):
			continue
		pal = lines[(wd >> 13) & 3]
		hf, vf = bool(wd & 0x800), bool(wd & 0x1000)
		ox, oy = (i % cols) * 8, (i // cols) * 8
		for y in range(8):
			sy = 7 - y if vf else y
			for x in range(8):
				sx = 7 - x if hf else x
				c = tiles[t][sy * 8 + sx]
				o = ((oy + y) * img.w + ox + x) * 4
				img.px[o : o + 4] = bytes(pal[c])
	# The screen shows 40 of the plane's 64 columns; the outdoor rows wider than that are not scrolled in battle.
	return img.crop(0, 0, 320, img.h)


# ---------------------------------------------------------------- main

def main() -> int:
	ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
	ap.add_argument("--dump", type=Path, required=True, help="a psiv-dump checkout (its decoders)")
	ap.add_argument("--disasm", type=Path, required=True, help="the ps4disasm directory")
	ap.add_argument("--rom", type=Path, required=True, help="the USA ROM")
	ap.add_argument("--data", type=Path, default=REPO / "source-material/import/game_full", help="the game data the assets are for")
	ap.add_argument("--areas", type=Path, default=REPO / "source-material/import/areas", help="convert_maps.py's output (meta/extras.json)")
	ap.add_argument("-o", type=Path, default=REPO / "source-material/import/assets")
	ap.add_argument("--jobs", type=int, default=max(1, multiprocessing.cpu_count() - 1))
	ap.add_argument("--only", default="", help="comma list of sections to rebuild (maps, backdrops, figures, people, ui); the rest is read back from the existing assets.json")
	args = ap.parse_args()

	dump = args.dump.expanduser().resolve()
	sys.path.insert(0, str(dump))
	sys.path.insert(0, str(Path(__file__).resolve().parent))
	rom = args.rom.read_bytes()
	if hashlib.sha1(rom).hexdigest() != ROM_SHA1:
		print(f"{args.rom}: not the USA ROM (SHA1 {ROM_SHA1})", file=sys.stderr)
		return 1
	out: Path = args.o
	out.mkdir(parents=True, exist_ok=True)
	only = set(filter(None, args.only.split(",")))
	previous = json.loads((out / "assets.json").read_text()) if (out / "assets.json").exists() and only else {}
	report: dict = {"missing": [], "notes": []}

	game = json.loads((args.data / "game.json").read_text())
	core_dir = (args.data / game["core_data"]).resolve()
	enemies_core = json.loads((core_dir / "enemies.json").read_text())
	area_files = {Path(p).stem: args.data / p for p in game["areas"]}
	extras = json.loads((args.areas / "meta" / "extras.json").read_text())
	manifest: dict = {"version": 1}
	want = lambda section: not only or section in only  # noqa: E731

	# ---- field maps and tilesets
	if want("maps"):
		manifest["tilesets"] = build_tilesets(args, rom, dump, out, area_files, extras, report)
	else:
		manifest["tilesets"] = previous.get("tilesets", [])

	# ---- people, portraits, vehicles, party figures
	if want("people"):
		people_section(rom, args.disasm, dump, out, game, core_dir, manifest, report)
	else:
		for key in ("characters", "portraits", "vehicles"):
			manifest[key] = previous.get(key, [] if key != "portraits" else {})
		manifest["figures"] = [f for f in previous.get("figures", []) if f["side"] == "party"]

	# ---- enemy figures
	if want("figures"):
		manifest.setdefault("figures", []).extend(enemy_section(rom, args.disasm, dump, out, enemies_core, report))
	else:
		manifest.setdefault("figures", []).extend(f for f in previous.get("figures", []) if f["side"] == "enemy")

	# ---- battle backdrops
	if want("backdrops"):
		manifest["backdrops"] = backdrop_section(rom, args.disasm, out, area_files, extras, enemies_core, report)
	else:
		manifest["backdrops"] = previous.get("backdrops", [])

	# ---- sprites and UI
	if want("ui"):
		ui_section(rom, args.disasm, out, manifest, report)
	else:
		for key in ("sprites", "ui"):
			if key in previous:
				manifest[key] = previous[key]

	order = ["version", "tilesets", "characters", "portraits", "figures", "field_enemies", "vehicles", "backdrops",
		"effects", "sprites", "status_icons", "ui", "audio"]
	manifest = {k: manifest[k] for k in order if k in manifest}
	(out / "assets.json").write_text(json.dumps(manifest, indent="\t") + "\n")
	(out / "report.json").write_text(json.dumps(report, indent="\t") + "\n")
	counts = {k: len(v) for k, v in manifest.items() if isinstance(v, (list, dict))}
	print(f"wrote {out / 'assets.json'}: {counts}")
	for line in report["notes"]:
		print("note:", line)
	return 0


def build_tilesets(args, rom: bytes, dump: Path, out: Path, area_files: dict, extras: dict, report: dict) -> list:
	jobs = []
	for area_id, path in area_files.items():
		extra = extras.get(area_id)
		if not extra:
			report["missing"].append(f"tileset {area_id}: no map id in extras.json")
			continue
		area = json.loads(path.read_text())
		grid = area["map"]
		cells: dict[str, list] = {}
		# Doorways: exits inside the map into another town or dungeon map (the gates out to a world map are open ground).
		interior = [e["at"] for e in area.get("exits", []) if 0 < e["at"][0] < len(grid[0]) - 1 and 0 < e["at"][1] < len(grid) - 1
			and e["to"] not in ("motavia", "dezolis", "rykros")]
		if interior:
			cells["door"] = interior
		if area.get("shops"):
			cells["stall"] = [s["at"] for s in area["shops"]]
		if area.get("rests"):
			cells["bed"] = [r["at"] for r in area["rests"]]
		special = {"cells": cells, "chest": bool(area.get("chests")), "plant": extra.get("general_var") == 0x32}
		jobs.append((str(args.rom.resolve()), dump, area_id, int(extra["map_id"].lstrip("$"), 16), grid, special, str(out)))
	signs = townsperson_signs(rom, args.disasm, dump, extras, area_files)
	ctx = multiprocessing.get_context("fork")
	with ctx.Pool(args.jobs) as pool:
		results = pool.map(map_job, jobs, chunksize=1)
	tilesets = []
	clear = Image(16, 16)
	for result in sorted(results, key=lambda r: r["area"]):
		area_id = result["area"]
		if "error" in result:
			report["missing"].append(f"tileset {area_id}: {result['error']}")
			continue
		tiles = [Image(16, 16, t) for t in result["tiles"]]
		sign = None
		if area_id in signs:
			tiles.append(signs[area_id])
			sign = len(tiles) - 1
		# The original draws no arrows on map edges, no rune on step hooks and no marker on signs and spots.
		tiles.append(clear)
		blank = len(tiles) - 1
		img, _ = sheet(tiles, 16)
		img.save(out / "tilesets" / f"{area_id}.png")
		entry: dict = {"area": area_id, "image": f"tilesets/{area_id}.png", "tile": 16}
		for key in ("floor", "decor", "decor_one_in", "wall_top", "wall_top_alt_one_in", "wall_face", "wall_face_alt_one_in", "water"):
			if key in result:
				entry[key] = result[key]
		# Every group needs a picture; a kind of cell the map does not have gets one that is never drawn.
		entry.setdefault("floor", [blank])
		if "decor" not in entry:
			entry["decor"], entry["decor_one_in"] = entry["floor"][:1], 1000
		entry.setdefault("wall_top", entry.get("wall_face", [blank]))
		entry.setdefault("wall_face", entry["wall_top"])
		entry.setdefault("water", [blank])
		entry["water_frame_ms"] = 400
		entry["edge"] = "#00000000"
		entry["bank"] = "#00000000"
		objects = dict(result["objects"])
		for name in ("rune", "exit_north", "exit_east", "exit_south", "exit_west"):
			objects[name] = blank
		objects["sign"] = blank if sign is None else sign
		objects.setdefault("door", blank)
		objects.setdefault("chest_closed", blank)
		objects.setdefault("chest_open", blank)
		entry["objects"] = objects
		tilesets.append(entry)
	return tilesets


def townsperson_signs(rom: bytes, disasm: Path, dump: Path, extras: dict, area_files: dict) -> dict[str, Image]:
	"""A talk point that is no actor draws the tileset's `sign`: the map's most common townsperson, standing in its cell
	at half size (the original's 16x32 sprite would not fit a 16 px tile)."""
	import assets_people as people

	field = people.field_sprites(rom, disasm, dump)
	kinds = people.npc_kind_for_object(rom, disasm, dump)
	by_map: dict[int, Counter] = {}
	for (map_id, _), kind in kinds.items():
		by_map.setdefault(map_id, Counter())[kind] += 1
	pictures: dict[str, Image] = {}
	out = {}
	for area_id in area_files:
		extra = extras.get(area_id)
		if not extra:
			continue
		counts = by_map.get(int(extra["map_id"].lstrip("$"), 16))
		if not counts:
			continue
		kind = counts.most_common(1)[0][0]
		if kind not in field:
			continue
		if kind not in pictures:
			e = field[kind]
			person = Image(e["width"], e["height"], e["frames"][e["walk"]["south"][0]]).resample(0.5)
			cell = Image(16, 16)
			cell.paste(person, (16 - person.w) // 2, 16 - person.h)
			pictures[kind] = cell
		out[area_id] = pictures[kind]
	return out


def window_frame(rom: bytes, disasm: Path, labels: dict[str, str]) -> Image:
	"""Window_Draw's border: corner $6E9, top $6EA, side $6F3 and fill $680 (Window Tiles at $680), palette line 2
	(the field's shared line at $296300), the bottom and right the same tiles flipped."""
	import assets_enemies as enemies

	art, _ = label_bytes(rom, disasm, labels, "ArtNem_WindowTiles")
	raw = enemies.nem_decompress(art)
	tile = lambda i: raw[i * 64 : i * 64 + 64]  # noqa: E731
	pal = [cram(struct.unpack_from(">H", rom, 0x296300 + 2 * i)[0]) for i in range(16)]
	layout = [[(0x69, 0, 0), (0x6A, 0, 0), (0x69, 1, 0)], [(0x73, 0, 0), (0x00, 0, 0), (0x73, 1, 0)], [(0x69, 0, 1), (0x6A, 0, 1), (0x69, 1, 1)]]
	img = Image(24, 24)
	for ty, row in enumerate(layout):
		for tx, (t, hf, vf) in enumerate(row):
			px = tile(t)
			for y in range(8):
				for x in range(8):
					c = px[(7 - y if vf else y) * 8 + (7 - x if hf else x)]
					o = ((ty * 8 + y) * 24 + tx * 8 + x) * 4
					img.px[o : o + 4] = bytes(pal[c]) if c else b"\0\0\0\0"
	return img


def people_section(rom: bytes, disasm: Path, dump: Path, out: Path, game: dict, core_dir: Path, manifest: dict, report: dict) -> None:
	import assets_people as people

	field = people.field_sprites(rom, disasm, dump)
	known = character_ids(game, core_dir)
	characters = []
	for cid in sorted(known):
		e = field.get(cid)
		if not e:
			report["missing"].append(f"character {cid}: no field sprite found")
			continue
		frames = frames_of(e)
		img, _ = sheet(frames, 12)
		img.save(out / "characters" / f"{cid}.png")
		characters.append({"id": cid, "image": f"characters/{cid}.png", "frame": [e["width"], e["height"]], "walk": e["walk"]})
	manifest["characters"] = characters

	shots = people.portraits(rom, disasm, dump)
	portraits = {}
	for cid in sorted(known):
		if cid in shots:
			w, h, px = shots[cid]
			Image(w, h, px).save(out / "portraits" / f"{cid}.png")
			portraits[cid] = f"portraits/{cid}.png"
	manifest["portraits"] = portraits

	figures = []
	factor = SCREEN_SCALE * 16 / BACK_FIGURE_CELL
	for cid, e in sorted(people.party_back_figures(rom, disasm, dump).items()):
		if cid not in known:
			continue
		frames = recenter(frames_of(e), e["anchor"][0])
		big, _ = sheet(frames, len(frames))
		big.save(out / "original" / "figures" / f"party_back_{cid}.png")
		small = [f.reduce(factor) for f in frames]
		img, _ = sheet(small, len(small))
		img.save(out / "figures" / f"party_back_{cid}.png")
		poses = e["poses"]
		ms = e.get("ms", {})

		def run(name: str, default_ms: int) -> dict:
			frames_ = poses[name]
			return {"frames": frames_, "ms": ms.get(name) or [default_ms] * len(frames_)}

		anims = {}
		for name, default in (("attack", 140), ("cast", 400), ("item", 400), ("defend", 400), ("hurt", 300), ("defeat", 400)):
			if name in poses:
				anims[name] = run(name, default)
		entry = {"id": cid, "side": "party", "view": "back", "image": f"figures/party_back_{cid}.png",
			"frame": [small[0].w, small[0].h], "idle": run("idle", 400), "animations": anims}
		figures.append(entry)
		# The side layout has no original art (the original shows the party only from behind): the same frames.
		figures.append({**entry, "view": "side"})
	manifest["figures"] = figures

	vehicles = []
	for vid, e in sorted(people.vehicles(rom, disasm, dump).items()):
		frames = frames_of(e)
		img, _ = sheet(frames, len(frames))
		img.save(out / "vehicles" / f"{vid}.png")
		vehicles.append({"id": vid, "image": f"vehicles/{vid}.png", "frame": [e["width"], e["height"]],
			"facings": e["facings"], "ms": e.get("ms", 240)})
	manifest["vehicles"] = vehicles

	kinds = people.npc_kind_for_object(rom, disasm, dump)
	report["notes"].append(f"{len(field)} field sprite sets, {len(shots)} portraits, {len(kinds)} map objects with a townsperson kind")


def character_ids(game: dict, core_dir: Path) -> set[str]:
	ids = {a if isinstance(a, str) else a.get("id") for a in game.get("actors", [])}
	core = json.loads((core_dir / "party.json").read_text())
	for c in core.get("characters", []):
		ids.add(c["id"] if isinstance(c, dict) else c)
	return {i for i in ids if i}


def enemy_section(rom: bytes, disasm: Path, dump: Path, out: Path, enemies_core: dict, report: dict) -> list:
	import assets_enemies as enemies

	ids = [e["id"] for e in enemies_core["enemies"]]
	figs = enemies.enemy_figures(rom, disasm, dump)
	factor = SCREEN_SCALE * 16 / ENEMY_FIGURE_CELL
	entries = []
	for f in figs:
		if f["index"] >= len(ids):
			continue
		eid = ids[f["index"]]
		frames = frames_of(f)
		anchor = f["anchor"]["x"]
		frames = trim_shared(recenter(frames, anchor))
		big, _ = sheet(frames, min(len(frames), 8))
		big.save(out / "original" / "figures" / f"enemy_{eid}.png")
		small = [fr.reduce(factor) for fr in frames]
		img, _ = sheet(small, min(len(small), 8))
		img.save(out / "figures" / f"enemy_{eid}.png")
		idle = f["idle"]
		entries.append({"id": eid, "side": "enemy", "image": f"figures/enemy_{eid}.png", "frame": [small[0].w, small[0].h],
			"idle": {"frames": idle["frames"], "ms": [max(1, round(m)) for m in idle["ms"]]}})
		if f.get("notes"):
			report["notes"].append(f"enemy {eid}: {f['notes']}")
	return entries


def backdrop_section(rom: bytes, disasm: Path, out: Path, area_files: dict, extras: dict, enemies_core: dict, report: dict) -> list:
	labels, tables, rows = asm_tables(disasm)
	by_map = tables["Battle_BackgroundIndexes"]
	by_event = tables["EventBattleBGIndexes"]
	pictures: dict[int, str] = {}

	def picture(index: int) -> str | None:
		if index in pictures:
			return pictures[index]
		if not 0 <= index < len(rows):
			return None
		try:
			img = render_backdrop(rom, disasm, labels, rows[index])
		except (KeyError, ValueError) as e:
			report["missing"].append(f"backdrop {index:02X}: {e}")
			pictures[index] = None
			return None
		name = rows[index][2].removeprefix("Pal_").removesuffix("BattleBG")
		path = f"backdrops/{index:02d}_{name}.png"
		img.save(out / path)
		pictures[index] = path
		return path

	entries = []
	for kind, index in (("field", MOTAVIA_BACKDROP), ("town", 0x0D), ("dungeon", 0x11)):
		if (p := picture(index)) is not None:
			entries.append({"kind": kind, "image": p})
	for area_id in sorted(area_files):
		extra = extras.get(area_id)
		if not extra:
			continue
		map_id = int(extra["map_id"].lstrip("$"), 16)
		index = MOTAVIA_BACKDROP if map_id == 0 else by_map[map_id] if map_id < len(by_map) else 0xFF
		if index == 0xFF:
			continue
		if (p := picture(index)) is not None:
			entries.append({"area": area_id, "image": p})
	for enc in enemies_core["encounters"]:
		if enc["id"].startswith("boss_"):
			n = int(enc["id"][5:])
			if n < len(by_event) and (p := picture(by_event[n])) is not None:
				entries.append({"encounter": enc["id"], "image": p})
	return entries


def ui_section(rom: bytes, disasm: Path, out: Path, manifest: dict, report: dict) -> None:
	# The original casts no shadows under people or enemies.
	Image(16, 16).save(out / "sprites" / "shadow.png")
	manifest["sprites"] = {"shadow": "sprites/shadow.png"}
	labels, _, _ = asm_tables(disasm)
	frame = window_frame(rom, disasm, labels)
	frame.save(out / "ui" / "frame.png")
	manifest["ui"] = {"enabled": True, "frame": {"image": "ui/frame.png", "border": 8, "scale": 3},
		"panel_frames": [{"image": "ui/frame.png", "border": 8, "scale": 3}]}


if __name__ == "__main__":
	raise SystemExit(main())
