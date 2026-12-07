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
import re
import struct
import sys
import zlib
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ROM_SHA1 = "bc7ff6d6a8408f38562bc610f24645cad6c42629"

# The Mega Drive DAC: a CRAM component (0-7) to an 8-bit level.
DAC = (0, 52, 87, 116, 144, 172, 206, 255)

# The original's 320x224 screen, which convert_ui.py's layouts draw one pixel a pixel. Battle figures are drawn at their
# natural size for a 224-line screen. The front stage draws its backdrop from 8 pixels above and left of the screen,
# 16 wider than it (the shake's room), `backdrop_h` (232) tall: a backdrop is the battle's plane B with that margin, and
# reaches the screen's bottom, so no ground is drawn again under it. A vehicle overlay covers the screen.
REFERENCE_HEIGHT = 224
SCREEN = (320, 224)
BACKDROP = (SCREEN[0] + 16, SCREEN[1] + 8)
TICK_MS = 1000 / 60

# Battle_SetupBackground: BattleBGArtPtrs rows (art, Enigma map, palette) by index; Battle_BackgroundIndexes by map;
# EventBattleBGIndexes by event battle (the boss_NN encounters); Motavia uses Mota_Battle_BG_Index (the terrain the
# party stands on), Dezolis's desert row 4 becomes 5 after EventFlag_DarkForce2.
MOTAVIA_BACKDROP = 0  # desert, the most common Motavian ground
WORLD_MAPS = (0, 1)
MOTAVIA_BG_BANDS = 0x10BE02  # loc_10BE02: 16 pointers to uncompressed 128x8 chunk bands (convert_maps.py)
DEZOLIS_BG_BANDS = 0x1175C4
# loc_107DC2, loc_115584: the same for plane A, the trees, palms and rocks drawn over the walk layer (loc_53B0A).
MOTAVIA_FG_BANDS = 0x107DC2
DEZOLIS_FG_BANDS = 0x115584
# The band routines after each plane's copy (loc_53BB6, loc_53CAE): plane A's write only plane A, the walk layer's
# write plane A $1000 below their chunk (Map_Layout_FG).
WORLD_FG_PATCH_TABLES = {0: "loc_53BDC", 1: "loc_53BFC"}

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

	def save_indexed(self, path: Path, palette: list) -> None:
		"""As an indexed PNG: this image holds each pixel's index in red (alpha 0 for a clear pixel, index 0), and
		`palette` the RGBA color of each index."""
		raw = bytearray()
		for y in range(self.h):
			raw.append(0)
			row = self.px[y * self.w * 4 : (y + 1) * self.w * 4]
			raw += bytes(row[x * 4] if row[x * 4 + 3] else 0 for x in range(self.w))

		def chunk(tag: bytes, body: bytes) -> bytes:
			return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF)

		data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", self.w, self.h, 8, 3, 0, 0, 0))
		data += chunk(b"PLTE", b"".join(bytes(c[:3]) for c in palette)) + chunk(b"tRNS", bytes(c[3] for c in palette))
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

# TileAnimJmpTbl: per handler (its offset), the RAM art the frames come from, the VRAM tile they are copied to, how
# many tiles, and the loc_5175E script (frame count, ticks a frame less one, each frame's tile offset in the art).
TILE_ANIMS = {
	0x04: (0xFFFF0000, 0x28D, 0x10, 0),  # TileAnim_ZemaWaterfallBase
	0x08: (0xFFFF0000, 0x203, 0x20, 1),  # TileAnim_KadaryWallCandleFlame
	0x0C: (0xFFFF0C00, 0x263, 0x10, 2),  # TileAnim_KadaryCandleFlame
	0x10: (0xFFFF0000, 0x246, 0x10, 3),  # TileAnim_JutFlames
	0x14: (0xFFFF0800, 0x256, 0x10, 0),  # TileAnim_JutFlame
	0x18: (0xFFFF1000, 0x266, 0x20, 4),  # TileAnim_GumbiousFlame
}
TILE_ANIM_SCRIPTS = 0x5175E


def tile_anim_scripts(rom: bytes) -> list[tuple[int, list[int]]]:
	out = []
	for i in range(5):
		a = struct.unpack_from(">I", rom, TILE_ANIM_SCRIPTS + 4 * i)[0]
		out.append((rom[a + 1], list(rom[a + 2 : a + 2 + rom[a]])))
	return out


def ram_art(rom: bytes, map_id: int) -> dict[int, bytes]:
	"""The map's art in RAM, by RAM address: the Nemesis entries ($FFFE) of its sprite upload list (loc_51A3E) and
	its Kosinski list (loc_51A5C), both as the packed 4-bit tiles RAM holds. The tile animations copy their frames from
	it, and DMA-mode map objects (assets_people.map_object_sprites) their tiles."""
	import assets_enemies as enemies
	import map_parse
	from lzvar import kosinski_psiv

	word = lambda a: struct.unpack_from(">H", rom, a)[0]  # noqa: E731
	pos = map_parse.map_ptr(rom, map_id) + 2
	while word(pos) < 0x8000:
		pos += 6
	pos += 2
	out = {}
	while True:
		w = word(pos)
		if w == 0xFFFE:
			dest = (word(pos + 2) << 5) & 0xFFFF
			px = enemies.nem_decompress(rom[struct.unpack_from(">I", rom, pos + 4)[0] :])
			out[0xFFFF0000 | dest] = bytes(a << 4 | b for a, b in zip(px[::2], px[1::2]))
			pos += 8
		elif w >= 0x8000:
			pos += 2
			break
		else:
			pos += 6
	while word(pos) != 0xFFFF:
		data, _ = kosinski_psiv(rom, struct.unpack_from(">I", rom, pos + 2)[0])
		out[0xFFFF0000 | word(pos)] = data
		pos += 6
	return out


def vram_art(rom: bytes, map_id: int) -> dict[int, list[int]]:
	"""The map's Nemesis uploads to VRAM (loc_51A3E's entries with a tile number), by tile. Its $FFFE entries go to RAM
	(ram_art), not to VRAM tile 0, so they never cover the map's own patterns."""
	import assets_enemies as enemies
	import map_parse

	word = lambda a: struct.unpack_from(">H", rom, a)[0]  # noqa: E731
	pos = map_parse.map_ptr(rom, map_id) + 2
	while word(pos) < 0x8000:
		pos += 6
	pos += 2
	tiles = {}
	while True:
		w = word(pos)
		if w == 0xFFFE:
			pos += 8
		elif w >= 0x8000:
			break
		else:
			px = enemies.nem_decompress(rom[struct.unpack_from(">I", rom, pos + 2)[0] :])
			tiles.update({w + i: list(px[i * 64 : i * 64 + 64]) for i in range(len(px) // 64)})
			pos += 6
	return tiles


def tile_anim_frames(rom: bytes, map_id: int, anims: list[dict]) -> list[tuple[int, list[dict[int, list[int]]]]]:
	"""Per tile animation of the map: (milliseconds a frame, [VRAM patch per frame]), the frames as the game copies
	them from RAM art into VRAM (loc_45430)."""
	import assets_people as people

	scripts = tile_anim_scripts(rom)
	ram = ram_art(rom, map_id)
	out = []
	for anim in anims:
		spec = TILE_ANIMS.get(anim["anim_id"] & 0xFC)
		if spec is None:
			continue
		addr, vram_tile, count, script = spec
		delay, offsets = scripts[script]
		base = max((a for a in ram if a <= addr), default=None)
		if base is None:
			continue
		data = ram[base]
		frames = []
		for off in offsets:
			start = addr - base + off * 32
			chunk = data[start : start + count * 32]
			tiles = people.tiles_4bpp(chunk)
			frames.append({vram_tile + i: list(t) for i, t in enumerate(tiles)})
		out.append((round((delay + 1) * TICK_MS), frames))
	return out


def render_map(rom: bytes, map_id: int, vram_patch: dict | None = None, chunk_patch: list | None = None,
		lines: list | None = None, info: dict | None = None) -> tuple[Image, Image]:
	"""The map's two planes drawn as the original draws them (Plane B, then Plane A), and its high-priority pixels.
	`vram_patch` replaces tiles (a tile animation's frame), `chunk_patch` writes chunks into the planes ((plane,
	chunk x, chunk y, chunk), a flag's band patch or a belt's frame), `lines` replaces the map's four palette lines
	(16 RGBA colors each). `info`, when given, receives each plane alone (`planes`) and its high-priority pixels
	(`above_planes`), the planes with high-priority tiles (`priority`) and the backdrop color."""
	import map_vram
	from layout_export import iter_layout_cells, load_layout_layer
	from map_chunks import load_chunk_table
	from map_parse import parse_map
	from map_render import load_pattern_tiles

	map_vram.md_rgb555_to_rgba = lambda word, transparent_index=False: cram(word)
	chunk_table = load_chunk_table(rom, map_id)
	patterns = load_pattern_tiles(rom, map_id)
	vram = vram_art(rom, map_id)
	if vram_patch:
		vram = {**vram, **vram_patch}
	lines = lines or map_vram.load_map_palette(rom, map_id)
	pm = parse_map(rom, map_id)
	layers = []
	if map_id in WORLD_MAPS:
		for name, bands in (("bg", MOTAVIA_BG_BANDS if map_id == 0 else DEZOLIS_BG_BANDS), ("fg", MOTAVIA_FG_BANDS if map_id == 0 else DEZOLIS_FG_BANDS)):
			ptrs = [struct.unpack_from(">I", rom, bands + 4 * i)[0] for i in range(16)]
			layout = bytearray(b"".join(rom[p : p + 1024] for p in ptrs))
			for plane, cx, cy, chunk in chunk_patch or []:
				if plane == name and 0 <= cx < 128 and 0 <= cy < 128:
					layout[cy * 128 + cx] = chunk
			layers.append((name, bytes(layout), 128, 128))
	else:
		for name in ("bg", "fg"):
			loaded = load_layout_layer(rom, map_id, name)
			if loaded and loaded[1] > 0 and loaded[2] > 0 and loaded[0]:
				layout, stride, nrows = loaded
				if chunk_patch:
					layout = bytearray(layout)
					for plane, cx, cy, chunk in chunk_patch:
						if plane == name and 0 <= cx < stride and 0 <= cy < nrows:
							layout[cy * stride + cx] = chunk
					layout = bytes(layout)
				layers.append((name, layout, stride, nrows))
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
		# The flag it sets makes Map_LoadChunks (loc_51AFC) set bit 13 of the first $1000 chunk words, plane A's: its
		# tiles take the next palette line (line 0's cells line 1's colors, Kuran F2's lit floor).
		alt_fg = name == "fg" and pm.map_data_manager == 8
		for cx, cy, cells in iter_layout_cells(layout, stride, nrows, chunk_table):
			for local, cell in enumerate(cells):
				rows = rows_of(cell.tile, 0 if alt_bg else cell.palette_line | 1 if alt_fg else cell.palette_line, cell.h_flip, cell.v_flip)
				if rows is None:
					continue
				ox, oy = (cx * 4 + local % 4) * 8, (cy * 4 + local // 4) * 8
				# MapDataMan_UseAlternateColors (data manager 8) reloads plane B on line 0 at low priority.
				high = cell.word & 0x8000 and not alt_bg
				target = [img] + ([above] if high else [])
				if info is not None and high:
					info.setdefault("priority", set()).add(name)
					if name not in info.setdefault("above_planes", {}):
						info["above_planes"][name] = Image(width, height)
					target.append(info["above_planes"][name])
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
	if info is not None:
		info["planes"] = planes
		info["backdrop"] = (*backdrop[:3], 255)
	return out, above


def chest_pictures(rom: bytes, map_id: int, plant: bool) -> tuple[Image, Image]:
	"""The closed and the open chest as LoadTreasureChests draws them, each standing on the bottom of a 16x32 frame
	(the open chest is 16x24)."""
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
		frame = Image(16, 32)
		frame.paste(img.crop((img.w - 16) // 2, max(0, img.h - 32), 16, min(32, img.h)), 0, 32 - min(32, img.h))
		out.append(frame)
	return out[0], out[1]


def cell_blocks(img: Image, w: int, h: int) -> list[list[bytes]]:
	return [[bytes(img.crop(x * 16, y * 16, 16, 16).px) for x in range(w)] for y in range(h)]


def map_job(job: tuple) -> dict:
	rom_path, dump, area_id, map_id, grid, special, out_dir, patches, motion = job
	sys.path.insert(0, str(dump))
	sys.path.insert(0, str(Path(__file__).resolve().parent))
	sys.path.insert(0, str(Path(__file__).resolve().parent / "motion"))
	rom = Path(rom_path).read_bytes()
	w, h = len(grid[0]), len(grid)
	at_load = list(special.get("chunk_patch", []))

	def draw(*args, chunk_patch=None, **kwargs):
		# A map data manager's writes at every load are in every picture of the map.
		return render_map(*args, chunk_patch=at_load + list(chunk_patch or []), **kwargs)
	# An area with field motion is drawn with the colors its palette tracks name (motion/assets_motion.py).
	lines = (motion or {}).get("lines")
	moving = None
	try:
		from map_parse import parse_map

		anims = tile_anim_frames(rom, map_id, parse_map(rom, map_id).tile_animations)
		first = {k: v for _ms, frames in anims for k, v in frames[0].items()}
		# A plane B that may become a layer is drawn apart too.
		info: dict | None = {} if (motion or {}).get("layer") else None
		full, above = draw(rom, map_id, vram_patch=first, lines=lines, info=info)
		full, above = (img.crop(0, 0, w * 16, h * 16) for img in (full, above))
		if motion:
			import assets_motion

			moving = assets_motion.render(rom, map_id, area_id, w, h, motion, Path(out_dir), draw, first, full, info)
			full = moving.pop("ground", full)
			above = moving.pop("above", above)
	except Exception as e:  # a map the decoders cannot read keeps the kind's tileset
		return {"area": area_id, "error": f"{type(e).__name__}: {e}"}
	full.save(Path(out_dir) / "maps" / f"{area_id}.png")
	above_path = Path(out_dir) / "maps" / f"{area_id}_above.png"
	if any(above.px[3::4]):
		above.save(above_path)
	else:
		above_path.unlink(missing_ok=True)
	result = build_tileset(full, grid, special)
	result["area"] = area_id
	result["size"] = [full.w, full.h]
	if moving is not None:
		result["motion"] = moving
	if special.get("chest"):
		closed, opened = chest_pictures(rom, map_id, special.get("plant", False))
		result["chest"] = [closed.px, opened.px]
		result["tiles"].extend([closed.crop(0, 16, 16, 16).px, opened.crop(0, 16, 16, 16).px])
		result["objects"]["chest_closed"] = len(result["tiles"]) - 2
		result["objects"]["chest_open"] = len(result["tiles"]) - 1
	# Each animated tile region becomes objects on its cells, one 16x16 frame run per cell.
	result["animated"] = []
	if anims:
		base = cell_blocks(full, w, h)
		for ms, frames in anims:
			pictures = [cell_blocks(draw(rom, map_id, vram_patch={**first, **f}, lines=lines)[0].crop(0, 0, w * 16, h * 16), w, h) for f in frames]
			for y in range(h):
				for x in range(w):
					if any(p[y][x] != base[y][x] for p in pictures):
						result["animated"].append({"at": [x, y], "ms": ms, "frames": [p[y][x] for p in pictures]})
	# The world maps' chunk patches by flag: the map as it looks once each flag of the area's changes is set.
	for flag, writes in patches.items():
		patched, _ = draw(rom, map_id, vram_patch=first, chunk_patch=writes, lines=lines)
		patched.crop(0, 0, w * 16, h * 16).save(Path(out_dir) / "maps" / f"{area_id}@{flag}.png")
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


def backdrop_colors(rom: bytes, disasm: Path, labels: dict[str, str], row: tuple[str, str, str]) -> list[int]:
	"""Palette_Table_Buffer as Battle_SetupBackground leaves it: color 0 cleared, then the table's colors from line 0's
	color 1 on (trap #1, d7 = $C), 64 words."""
	pal_data, _ = label_bytes(rom, disasm, labels, row[2])
	colors = [0] + [struct.unpack_from(">H", pal_data, 2 * i)[0] for i in range(len(pal_data) // 2)]
	return (colors + [0] * 64)[:64]


def render_backdrop(rom: bytes, disasm: Path, labels: dict[str, str], row: tuple[str, str, str], colors: list[int] | None = None) -> Image:
	"""A BattleBGArtPtrs row, in `colors` (64 words) or the row's own palette."""
	import assets_enemies as enemies

	art, _ = label_bytes(rom, disasm, labels, row[0])
	words = enemies.eni_decompress((disasm / labels[row[1]]).read_bytes())
	return render_plane_b(enemies.nem_decompress(art), words, colors or backdrop_colors(rom, disasm, labels, row))


def asm_data(disasm: Path, label: str, size: int) -> bytes:
	"""`size` bytes of the dc.b/dc.w/dc.l lines under a label of ps4.asm."""
	out = bytearray()
	lines = (disasm / "ps4.asm").read_text(errors="replace").splitlines()
	at = next(i for i, line in enumerate(lines) if line.split(";")[0].strip() == label + ":")
	for line in lines[at + 1 :]:
		code = line.split(";")[0].strip()
		width = {"dc.b": 1, "dc.w": 2, "dc.l": 4}.get(code[:4])
		if width is None or len(out) >= size:
			break
		for v in code[4:].split(","):
			out += int(v.strip().replace("$", "0x"), 0).to_bytes(width, "big")
	if len(out) < size:
		raise ValueError(f"{label}: {len(out)} bytes, wanted {size}")
	return bytes(out[:size])


def rom_label(rom: bytes, disasm: Path, label: str) -> int:
	"""The retail address of a `loc_XXXXXX` label, checked against the label's first bytes in the disassembly."""
	at = int(label.removeprefix("loc_"), 16)
	if rom[at : at + 16] != asm_data(disasm, label, 16):
		raise ValueError(f"{label} is not at ${at:X} in the ROM")
	return at


def render_plane_b(tiles_raw: bytes, words: list[int], colors: list[int]) -> Image:
	"""Plane B's 64-column map over art loaded at tile 0, in four palette lines, as a battle shows it."""
	tiles = [tiles_raw[i : i + 64] for i in range(0, len(tiles_raw) - 63, 64)]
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
	# The original's screen shows the plane's first 40 columns, with no scroll: the margin repeats the plane's columns
	# (all 64 where the art fills them, the outdoor rows; else the 40 shown), and under the plane's 24 rows, as in the
	# 8 rows above it, plane B is clear: the backdrop color.
	fill = bytes(lines[0][0])
	used = 512 if any(img.px[(y * img.w + x) * 4 : (y * img.w + x) * 4 + 4] != fill for y in range(img.h) for x in range(320, 512, 8)) else 320
	out = Image(*BACKDROP)
	out.px[:] = fill * (BACKDROP[0] * BACKDROP[1])
	for x in range(BACKDROP[0]):
		out.paste(img.crop((x - 8) % used, 0, 1, min(img.h, BACKDROP[1] - 8)), x, 8)
	return out


# ---------------------------------------------------------------- main

def main() -> int:
	ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
	ap.add_argument("--dump", type=Path, required=True, help="a psiv-dump checkout (its decoders)")
	ap.add_argument("--disasm", type=Path, required=True, help="the ps4disasm directory")
	ap.add_argument("--rom", type=Path, required=True, help="the USA ROM")
	ap.add_argument("--data", type=Path, default=REPO / "source-material/import/game_full", help="the game data the assets are for")
	ap.add_argument("--areas", type=Path, default=REPO / "source-material/import/areas", help="convert_maps.py's output (meta/extras.json)")
	ap.add_argument("--ui", type=Path, default=REPO / "source-material/import/ui", help="extract_ui.py's output (original-ui.json)")
	ap.add_argument("--events", type=Path, default=REPO / "source-material/import/events", help="convert_events.py's output (hooks.json)")
	ap.add_argument("--motion", type=Path, default=REPO / "source-material/import/motion/motion.json",
		help="motion/build.py's motion.json (the field's palette cycles, scrolling planes, belts and streamed tiles); without it the maps stay still")
	ap.add_argument("-o", type=Path, default=REPO / "source-material/import/assets")
	ap.add_argument("--jobs", type=int, default=max(1, multiprocessing.cpu_count() - 1))
	ap.add_argument("--only", default="", help="comma list of sections to rebuild (maps, backdrops, figures, people, ui, pictures); the rest is read back from the existing assets.json")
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

	# ---- field maps, tilesets and the objects the maps place, with the field motion of the original
	motion_areas, motion_field = [], {}
	if want("maps"):
		motion_plan = {}
		if args.motion.exists():
			import convert_maps

			sys.path.insert(0, str(Path(__file__).resolve().parent / "motion"))
			import assets_motion

			flags = convert_maps.flag_names(args.disasm / "ps4.constants.asm")
			game_flags = {f if isinstance(f, str) else f.get("id") for f in game.get("flags", [])}
			motion_plan = assets_motion.plan(args.motion, rom, extras, area_files, flags, game_flags, object_actors(game))
		else:
			report["notes"].append(f"no {args.motion}: the maps are drawn still (run motion/build.py)")
		(out / "motion").mkdir(exist_ok=True)
		manifest["tilesets"], manifest["objects"], moving = build_tilesets(args, rom, dump, out, area_files, extras, report, motion_plan)
		if motion_plan:
			motion_areas, motion_field = assets_motion.entries(moving, motion_plan, out / "maps", report)
	else:
		manifest["tilesets"], manifest["objects"] = previous.get("tilesets", []), previous.get("objects", [])
		motion_areas = previous.get("maps", {}).get("areas", [])
		motion_field = previous.get("field", {}).get("areas", {})
	# An object on a point stands on a chest, hook, shop, rest point, port or helm of its area's data: one whose point
	# the data no longer has (read back from a run against other data) goes.
	points = {}
	for area_id, path in area_files.items():
		area = json.loads(path.read_text())
		points[area_id] = {p["id"] for v in area.values() if isinstance(v, list) for p in v if isinstance(p, dict) and "id" in p}
	dropped = [o for o in manifest["objects"] if "point" in o and o["point"] not in points.get(o["area"], set())]
	for o in dropped:
		report["notes"].append(f"{o['area']}: object on {o['point']} left out: the area has no such point")
	manifest["objects"] = [o for o in manifest["objects"] if o not in dropped]
	manifest["maps"] = {"enabled": True, "cell": 16}
	if motion_areas:
		manifest["maps"]["areas"] = motion_areas
	# The original draws no shadows under walls, no foam on water edges and no marks on step triggers; belts whose
	# frame runs the motion draws are not marked again.
	manifest["field"] = {"wall_shadows": False, "water_foam": False, "tile_hooks": False}
	if motion_field:
		manifest["field"]["areas"] = motion_field

	# ---- people, portraits, vehicles, party figures, vehicle overlays, and the idle loops of map objects that animate
	# in place
	if want("people"):
		idle_types = set()
		if args.motion.exists():
			idle_types = {int(o["type"].lstrip("$"), 16) for o in json.loads(args.motion.read_text())["routines"]["object_types"]
				if (o.get("movement") or {}).get("behavior") == "static_animated"}
		indexed = {p for e in manifest["maps"].get("areas", []) for t in e.get("palettes", []) if "indexes" in t for p in t.get("people", [])}
		made_path = args.events / "made_objects.json"
		made = json.loads(made_path.read_text()) if made_path.exists() else {}
		idle, indexed = people_section(rom, args.disasm, dump, out, args.data, game, core_dir, extras, manifest, report, idle_types, indexed, made)
		# an index track reaches only indexed sheets: the people whose sheet is another (a party member's) drop out
		for e in manifest["maps"].get("areas", []):
			for t in e.get("palettes", []):
				if "indexes" in t:
					t["people"] = [p for p in t["people"] if p in indexed]
			e["palettes"] = [t for t in e.get("palettes", []) if "indexes" not in t or t["people"]]
			if not e["palettes"]:
				del e["palettes"]
	else:
		idle = {e["area"]: e["idle"] for e in previous.get("maps", {}).get("areas", []) if e.get("idle")}
		for key in ("characters", "portraits", "vehicles", "vehicle_overlays", "keepers"):
			manifest[key] = previous.get(key, {} if key in ("portraits", "keepers") else [])
		manifest["figures"] = [f for f in previous.get("figures", []) if f["side"] == "party"]
		# The keepers behind their counters are the people section's objects.
		manifest["objects"] = [o for o in manifest["objects"] if not o.get("image", "").startswith("objects/keepers/")] + \
			[o for o in previous.get("objects", []) if o.get("image", "").startswith("objects/keepers/")]
	sys.path.insert(0, str(Path(__file__).resolve().parent / "motion"))
	import assets_motion

	manifest["maps"]["areas"] = assets_motion.add_idle(manifest["maps"].get("areas", []), idle, out / "maps")
	if not manifest["maps"]["areas"]:
		del manifest["maps"]["areas"]

	# ---- enemy figures
	if want("figures"):
		manifest.setdefault("figures", []).extend(enemy_section(rom, args.disasm, dump, out, enemies_core, report))
	else:
		manifest.setdefault("figures", []).extend(f for f in previous.get("figures", []) if f["side"] == "enemy")
	manifest["battle_figures"] = {"reference_height": REFERENCE_HEIGHT, "shadows": False}

	# ---- battle backdrops
	if want("backdrops"):
		import convert_maps

		flags = convert_maps.flag_names(args.disasm / "ps4.constants.asm")
		manifest["backdrops"], manifest["backdrop_maps"] = backdrop_section(rom, args.disasm, out, area_files, extras, enemies_core, flags, report)
	else:
		manifest["backdrops"], manifest["backdrop_maps"] = previous.get("backdrops", []), previous.get("backdrop_maps", [])

	# ---- sprites, UI and fonts
	if want("ui"):
		ui_section(rom, args.disasm, args.ui, out, game, manifest, report)
	else:
		for key in ("sprites", "ui", "bitmap_fonts", "title_art", "command_icons"):
			if key in previous:
				manifest[key] = previous[key]

	# ---- the story panels, as pictures the dialogue's {panel:N} and the scripts show (convert_ui.py writes the tag's
	# value map), and the prologue's background
	if want("pictures"):
		manifest["pictures"], values = pictures_section(rom, args.disasm, out, args.data, args.events, report)
		(out / "pictures" / "panel_values.json").write_text(json.dumps(values, indent="\t") + "\n")
	else:
		manifest["pictures"] = previous.get("pictures", {})

	# ---- the recorded battle animations (anim/install.py), when anim/to_schema.py has written them
	anim_plan = REPO / "source-material/import/anim/battle_animation.assets.json"
	if anim_plan.exists():
		sys.path.insert(0, str(Path(__file__).resolve().parent / "anim"))
		import install as anim_install

		summary = anim_install.merge(manifest, out)
		report["notes"].append(f"battle animations: {summary['effects']} effect sheets, {summary['figures']} figures")
		report["notes"].extend(f"battle animations: skipped {line}" for line in summary["skipped"])

	order = ["version", "tilesets", "characters", "portraits", "figures", "battle_figures", "field_enemies", "vehicles",
		"backdrops", "backdrop_maps", "vehicle_overlays", "effects", "sprites", "status_icons", "ui", "bitmap_fonts", "maps",
		"objects", "field", "audio", "title_art", "command_icons", "pictures", "keepers", "battle_animation"]
	manifest = {k: manifest[k] for k in order if k in manifest}
	(out / "assets.json").write_text(json.dumps(manifest, indent="\t", ensure_ascii=False) + "\n")
	(out / "report.json").write_text(json.dumps(report, indent="\t") + "\n")
	counts = {k: len(v) for k, v in manifest.items() if isinstance(v, (list, dict))}
	print(f"wrote {out / 'assets.json'}: {counts}")
	for line in report["notes"]:
		print("note:", line)
	return 0


def object_actors(game: dict) -> dict[str, list[str]]:
	"""Per area, the nameless actors the map import stands for its map objects (obj.AREA.N)."""
	out: dict[str, list[str]] = {}
	for a in game.get("actors", []):
		parts = (a if isinstance(a, str) else a.get("id", "")).split(".")
		if len(parts) == 3 and parts[0] == "obj" and parts[2].isdigit():
			out.setdefault(parts[1], []).append(".".join(parts))
	return out


def flag_patches(disasm: Path) -> dict[int, dict[str, list]]:
	"""The world maps' band patches by map and by the flag's script name, as (plane, chunk x, chunk y, chunk): the
	walk layer's as convert_maps.py reads them, plane A's from both tables."""
	import convert_maps

	asm = (disasm / "ps4.asm").read_text(errors="replace").splitlines()
	names = convert_maps.flag_names(disasm / "ps4.constants.asm")
	out: dict[int, dict[str, list]] = {}
	for map_id, label in convert_maps.WORLD_PATCH_TABLES.items():
		for flag, writes in convert_maps.world_patches(asm, label):
			out.setdefault(map_id, {}).setdefault(names[flag], []).extend(("bg", x, y, c) for x, y, c in writes)
		for table, below in ((label, 0x1000), (WORLD_FG_PATCH_TABLES[map_id], 0)):
			for flag, writes in plane_a_patches(asm, table, below):
				out.setdefault(map_id, {}).setdefault(names[flag], []).extend(("fg", x, y, c) for x, y, c in writes)
	return out


def plane_a_patches(asm: list[str], table: str, below: int) -> list[tuple[str, list[tuple[int, int, int]]]]:
	"""Plane A's chunk writes of a world map's band routines: (EventFlag_ name, [(chunk x, chunk y, chunk)]). A routine
	addresses a chunk (`move.w #X, d0`, `#Y, d1`, GetMapLayoutChunkFG or BG) and writes bytes at offsets from it; plane
	A lies `below` bytes under the chunk a walk layer routine addresses."""
	from convert_maps import asm_number

	start = next(i for i, line in enumerate(asm) if line.startswith(f"{table}:"))
	routines = []
	for line in asm[start + 1 : start + 17]:
		m = re.match(rf"\s*dc\.w\s+(\w+)-{table}\s*$", line)
		if not m:
			raise SystemExit(f"{table}: expected 16 band routines, found {line.strip()!r}")
		if m.group(1) not in routines:
			routines.append(m.group(1))
	out = []
	for label in routines:
		i = next(i for i, line in enumerate(asm) if line.startswith(f"{label}:"))
		flag = x = y = d0 = None
		writes: list[tuple[int, int, int]] = []
		for line in asm[i + 1 :]:
			op = line.split(";")[0].strip()
			if op == "rts":
				break
			if m := re.match(r"move\.w\s+#EventFlag_(\w+),\s*d0$", op):
				if flag and writes:
					out.append((flag, writes))
				flag, x, y, d0, writes = f"EventFlag_{m.group(1)}", None, None, None, []
			elif m := re.match(r"move\.w\s+#(\$?[0-9A-Fa-f]+),\s*(d0|d1)$", op):
				x, y = (asm_number(m.group(1)), y) if m.group(2) == "d0" else (x, asm_number(m.group(1)))
			elif m := re.match(r"moveq\s+#(\$?[0-9A-Fa-f]+),\s*d0$", op):
				d0 = asm_number(m.group(1))
			elif m := re.match(r"move\.([bl])\s+(#\$?[0-9A-Fa-f]+|d0),\s*(-?\$?[0-9A-Fa-f]*)\(a1\)$", op):
				if flag is None or x is None or y is None or m.group(2) == "d0" and d0 is None:
					raise SystemExit(f"{label}: a write without its flag, chunk or value: {op}")
				value = d0 if m.group(2) == "d0" else asm_number(m.group(2))
				text = m.group(3)
				offset = (0 if not text else -asm_number(text[1:]) if text.startswith("-") else asm_number(text)) + below
				if below and offset > 0x800 or not below and offset < -0x800:
					continue
				size = 4 if m.group(1) == "l" else 1
				for k in range(size):
					dy, dx = divmod(offset + k, 0x80)
					writes.append((x + dx, y + dy, (value >> (8 * (size - 1 - k))) & 0xFF))
		if flag and writes:
			out.append((flag, writes))
	return out


def points_of(area: dict) -> set[tuple[int, int]]:
	cells = set()
	for key in ("hooks", "chests", "shops", "rests", "ports", "helms"):
		for p in area.get(key, []):
			if "at" in p:
				cells.add(tuple(p["at"]))
	return cells


def build_tilesets(args, rom: bytes, dump: Path, out: Path, area_files: dict, extras: dict, report: dict,
		motion: dict | None = None) -> tuple[list, list, dict]:
	patches = flag_patches(args.disasm)
	motion = motion or {}
	jobs = []
	areas = {}
	for area_id, path in area_files.items():
		extra = extras.get(area_id)
		if not extra:
			report["missing"].append(f"tileset {area_id}: no map id in extras.json")
			continue
		area = json.loads(path.read_text())
		areas[area_id] = area
		grid = area["map"]
		map_id = int(extra["map_id"].lstrip("$"), 16)
		special = {"cells": {}, "chest": bool(area.get("chests") or extra.get("event_chests")), "plant": extra.get("general_var") == 0x32}
		# A change's picture key: its flag, or "!" and its block flag for a change with only a block flag.
		flags = {c.get("flag") or "!" + c["block_flag"] for c in area.get("changes", [])}
		mine = {f: w for f, w in patches.get(map_id, {}).items() if f in flags}
		# The chunks a map data manager writes (convert_maps.py LAYOUT_WRITES): by the change they stand for, and at every
		# load into every picture of the map.
		for write in extra.get("layout_writes", []):
			if write["key"] is None:
				special.setdefault("chunk_patch", []).extend(tuple(w) for w in write["writes"])
			elif write["key"] in flags:
				mine.setdefault(write["key"], []).extend(tuple(w) for w in write["writes"])
		for f in sorted(flags - set(mine)):
			report["missing"].append(f"map {area_id}@{f}: no band patch for the change; its cells are drawn from the tileset")
		jobs.append((str(args.rom.resolve()), dump, area_id, map_id, grid, special, str(out), mine, motion.get(area_id)))
	ctx = multiprocessing.get_context("fork")
	with ctx.Pool(args.jobs) as pool:
		# The world maps are the slowest jobs; start them first.
		results = pool.map(map_job, sorted(jobs, key=lambda j: -len(j[4]) * len(j[4][0])), chunksize=1)
	tilesets = []
	objects = []
	moving = {r["area"]: r["motion"] for r in results if "motion" in r}
	clear = Image(16, 16)
	for result in sorted(results, key=lambda r: r["area"]):
		area_id = result["area"]
		if "error" in result:
			report["missing"].append(f"tileset {area_id}: {result['error']}")
			continue
		area = areas[area_id]
		# The whole-area picture draws every cell. The tileset only fills cells whose terrain a change without a
		# picture or a broken barrier has made other than written, so each kind of cell has one picture and no cell
		# is picked at random.
		tiles = [Image(16, 16, t) for t in result["tiles"]]
		tiles.append(clear)
		blank = len(tiles) - 1
		img, _ = sheet(tiles, 16)
		img.save(out / "tilesets" / f"{area_id}.png")
		entry: dict = {"area": area_id, "image": f"tilesets/{area_id}.png", "tile": 16}
		for key in ("floor", "wall_top", "wall_face", "water"):
			if result.get(key):
				entry[key] = result[key][:1]
		entry.setdefault("floor", [blank])
		entry["decor"], entry["decor_one_in"] = entry["floor"][:1], 1000
		entry.setdefault("wall_top", entry.get("wall_face", [blank]))
		entry.setdefault("wall_face", entry["wall_top"])
		entry.setdefault("water", [blank])
		entry["water_frame_ms"] = 400
		entry["edge"] = "#00000000"
		entry["bank"] = "#00000000"
		# Doors, counters and beds are in the picture; the original marks no talk point, step trigger or map edge.
		objs = {name: blank for name in ("door", "stall", "bed", "sign", "rune", "exit_north", "exit_east", "exit_south", "exit_west")}
		objs["chest_closed"] = result["objects"].get("chest_closed", blank)
		objs["chest_open"] = result["objects"].get("chest_open", blank)
		entry["objects"] = objs
		tilesets.append(entry)

		if result.get("chest") and (area.get("chests") or extras.get(area_id, {}).get("event_chests")):
			closed, opened = (Image(16, 32, px) for px in result["chest"])
			pic, _ = sheet([closed, opened], 2)
			name = f"objects/chest_{hashlib.sha1(bytes(pic.px)).hexdigest()[:10]}.png"
			if not (out / name).exists():
				pic.save(out / name)
			for chest in area.get("chests", []):
				objects.append({"area": area_id, "point": chest["id"], "image": name, "frame": [16, 32], "frames": [0],
					"size": [1, 2], "open": {"frames": [1]}})
			for chest in extras.get(area_id, {}).get("event_chests", []):
				# A chest an interaction area's event stands in for (convert_maps.py): on its cell, its lid open while its
				# flag is set, as the event's turns of the chest object show it.
				objects.append({"area": area_id, "at": chest["at"], "image": name, "frame": [16, 32], "frames": [0],
					"size": [1, 2], "open": {"frames": [1]}, "open_flag": chest["flag"]})
		if result.get("animated"):
			taken = points_of(area)
			cells = [a for a in result["animated"] if tuple(a["at"]) not in taken]
			if len(cells) < len(result["animated"]):
				report["notes"].append(f"{area_id}: {len(result['animated']) - len(cells)} animated cells under a talk point or chest are left still")
			frames = [Image(16, 16, px) for a in cells for px in a["frames"]]
			if frames:
				pic, _ = sheet(frames, 16)
				name = f"objects/anim_{area_id}.png"
				pic.save(out / name)
				k = 0
				for a in cells:
					objects.append({"area": area_id, "at": a["at"], "image": name, "frames": list(range(k, k + len(a["frames"]))), "ms": a["ms"]})
					k += len(a["frames"])
	return tilesets, objects, moving


def window_tiles(rom: bytes, disasm: Path, labels: dict[str, str]) -> list[bytes]:
	import assets_enemies as enemies

	art, _ = label_bytes(rom, disasm, labels, "ArtNem_WindowTiles")
	raw = enemies.nem_decompress(art)
	return [raw[i * 64 : i * 64 + 64] for i in range(len(raw) // 64)]


# Window palettes: the field's line 2 (loc_296300, 16 words) and the battle's line 3 (loc_76A4, 15 words into indices
# 1-15 by loc_7634), which differ only in the fill.
FIELD_WINDOW_PAL = 0x296300
BATTLE_WINDOW_PAL = 0x76A4


def window_palette(rom: bytes, battle: bool = False, vehicle: bool = False) -> list[tuple[int, int, int, int]]:
	"""`vehicle`: loc_7634 takes a vehicle battle's line 3 15 words a vehicle further (all three vehicles share the
	windows' green)."""
	if battle or vehicle:
		base = BATTLE_WINDOW_PAL + (30 if vehicle else 0)
		return [cram(0)] + [cram(struct.unpack_from(">H", rom, base + 2 * i)[0]) for i in range(15)]
	return [cram(struct.unpack_from(">H", rom, FIELD_WINDOW_PAL + 2 * i)[0]) for i in range(16)]


# The battle's command icons (loc_7382: Nemesis loc_27D860 at tile $15E, loc_27DA70 at $17C) and their plane words, four
# per icon (top left, top right, bottom left, bottom right) in loc_771C's order, which is the command byte's: the
# chosen-command slot of the party panel (0, the "?") and the command window's five, then the paralyzed, asleep and
# fallen marks and the empty slot's box.
BATTLE_ICON_ART, BATTLE_CURSOR_ART = 0x27D860, 0x27DA70
BATTLE_USES_MARK = 0x27D760
# A vehicle battle's window art (loc_740E: Nemesis loc_27D152 at tile $196): the main options' slot and its lit cursor,
# then the windows' corner, top and side.
VEHICLE_WINDOW_ART = 0x27D152
BATTLE_ICON_TABLE = 0x771C
BATTLE_ICONS = ("none", "attack", "technique", "skill", "item", "defend", "paralyzed", "asleep", "fallen", "empty")


def battle_icons(rom: bytes) -> dict[str, Image]:
	"""Each 16x16 icon of BATTLE_ICONS on the battle's palette line 3, and `cursor`: the command cursor's first frame
	(Mappings_ComdCursor, one 2x2 piece from tile $17C, column by column)."""
	import assets_enemies as enemies

	pal = window_palette(rom, battle=True)
	raw = enemies.nem_decompress(rom[BATTLE_ICON_ART:]) + enemies.nem_decompress(rom[BATTLE_CURSOR_ART:])
	tiles = {0x15E + i: raw[i * 64 : i * 64 + 64] for i in range(len(raw) // 64)}

	def draw(img: Image, x0: int, y0: int, word: int) -> None:
		hf, vf = word >> 11 & 1, word >> 12 & 1
		for i, c in enumerate(tiles[word & 0x7FF]):
			y, x = divmod(i, 8)
			if c:
				o = ((y0 + (7 - y if vf else y)) * img.w + x0 + (7 - x if hf else x)) * 4
				img.px[o : o + 4] = bytes(pal[c])

	out = {}
	for n, name in enumerate(BATTLE_ICONS):
		img = Image(16, 16)
		for k in range(4):
			draw(img, 8 * (k & 1), 8 * (k >> 1), struct.unpack_from(">H", rom, BATTLE_ICON_TABLE + 8 * n + 2 * k)[0])
		out[name] = img
	cursor = Image(16, 16)
	for k in range(4):
		draw(cursor, 8 * (k >> 1), 8 * (k & 1), 0x17C + k)
	out["cursor"] = cursor
	return out


def window_frame(tiles, rom: bytes, battle: bool = False, vehicle: bool = False, corner: int = 0x69, top: int = 0x6A, side: int = 0x73) -> Image:
	"""Window_Draw's border: corner $6E9, top $6EA, side $6F3 and fill $680 (Window Tiles at $680; `tiles` indexed from
	$680), palette line 2 (the field's shared line at $296300) or the battle's line 3, the bottom and right the same
	tiles flipped."""
	pal = window_palette(rom, battle, vehicle)
	layout = [[(corner, 0, 0), (top, 0, 0), (corner, 1, 0)], [(side, 0, 0), (0x00, 0, 0), (side, 1, 0)], [(corner, 0, 1), (top, 0, 1), (corner, 1, 1)]]
	img = Image(24, 24)
	for ty, row in enumerate(layout):
		for tx, (t, hf, vf) in enumerate(row):
			px = tiles[t]
			for y in range(8):
				for x in range(8):
					c = px[(7 - y if vf else y) * 8 + (7 - x if hf else x)]
					o = ((ty * 8 + y) * 24 + tx * 8 + x) * 4
					img.px[o : o + 4] = bytes(pal[c]) if c else b"\0\0\0\0"
	return img


def window_tile(tiles: list[bytes], rom: bytes, index: int, battle: bool = False, paper: bool = False, vehicle: bool = False) -> Image:
	"""A window tile; with `paper` its fill pixels (color 14) are kept, as the option slot draws them."""
	pal = window_palette(rom, battle, vehicle)
	img = Image(8, 8)
	for i, c in enumerate(tiles[index]):
		if c and (paper or c != 14):
			img.px[i * 4 : i * 4 + 4] = bytes(pal[c])
	return img


def title_background(rom: bytes, disasm: Path, labels: dict[str, str]) -> Image:
	"""The title's plane B once its side wipe has run (loc_426E0): the left part (6 columns) at column 0, the bar's
	bottom part (8) at column 6 and the right part (26) at column 14, 28 rows each, every scroll at 0. Art
	ArtNem_TitleBackground at tile $E3, maps from tile $60E3 (palette line 3 of Pal_TitleScreen)."""
	import assets_enemies as enemies

	art, _ = label_bytes(rom, disasm, labels, "ArtNem_TitleBackground")
	raw = enemies.nem_decompress(art)
	tiles = [raw[i : i + 64] for i in range(0, len(raw) - 63, 64)]
	pal_data, _ = label_bytes(rom, disasm, labels, "Pal_TitleScreen")
	lines = [[cram(struct.unpack_from(">H", pal_data, 2 * (16 * k + i))[0]) for i in range(16)] for k in range(4)]
	img = Image(320, 224)
	img.px[:] = bytes(lines[0][0]) * (320 * 224)
	for label, col, width in (("MapEni_TitleBGLeftPart", 0, 6), ("MapEni_TitleBarBGBottomPart", 6, 8), ("MapEni_TitleBGRightPart", 14, 26)):
		words = enemies.eni_decompress((disasm / labels[label]).read_bytes(), 0, 0x60E3)
		for i, wd in enumerate(words[: width * 28]):
			t = (wd & 0x7FF) - 0xE3
			if not 0 <= t < len(tiles):
				continue
			pal = lines[(wd >> 13) & 3]
			hf, vf = bool(wd & 0x800), bool(wd & 0x1000)
			ox, oy = (col + i % width) * 8, (i // width) * 8
			for y in range(8):
				for x in range(8):
					c = tiles[t][(7 - y if vf else y) * 8 + (7 - x if hf else x)]
					o = ((oy + y) * 320 + ox + x) * 4
					img.px[o : o + 4] = bytes(pal[c] if c else lines[0][0])
	return img


def title_art(rom: bytes, disasm: Path, labels: dict[str, str], out: Path) -> dict:
	"""The title's own pictures: the background (title_background), and as the logo plane A once the title has faded
	in (loc_427DA): MapEni_TitlePSTitle at cell (11, 3), 17x13, tiles from $10 (ArtNem_TitlePSTitle), and
	MapEni_TitleTheEndOfTheMillennium at cell (5, 17), 29x3, tiles from $92 (ArtNem_TitleTheEndOfTheMillennium),
	palette Pal_TitleScreen, cut to the cells they cover: (40, 24) 232x184 on the screen. The start screen's PRESS
	START BUTTON (MapEni_PressStartButton at cell (11, 22), 18x1, tiles from $D8 on line 2) and copyright line
	(MapEni_TitleCopyrightText at cell (12, 25), 17x1, tiles from $CA on line 1, loc_4295C) are art too, in the same
	picture: the title layout shows it on the start screen only. The original's title shows no traveler or creature:
	both are clear."""
	import assets_enemies as enemies

	# In the pristine disassembly these binclude lines sit under `if revision` blocks (asm_tables reads one-line
	# labels): the USA files. The retranslation's has the title's on one line.
	labels = {"ArtNem_TitlePSTitle": "graphics/title/Phantasy Star Title Nemesis.bin",
		"MapEni_TitlePSTitle": "plane mappings/title/Phantasy Star Title Enigma.bin",
		"ArtNem_PressStartButton": "graphics/title/Intro Press Start Button text Nemesis.bin",
		"MapEni_PressStartButton": "plane mappings/title/Press Start Button Enigma.bin",
		"ArtNem_TitleCopyrightText": "graphics/title/Copyright Text Nemesis.bin",
		"MapEni_TitleCopyrightText": "plane mappings/title/Copyright Text Enigma.bin", **labels}
	pal_data, _ = label_bytes(rom, disasm, labels, "Pal_TitleScreen")
	lines = [[cram(struct.unpack_from(">H", pal_data, 2 * (16 * k + i))[0]) for i in range(16)] for k in range(4)]
	logo = Image(232, 184)
	for name, base, cx, cy, w, h in (("TitlePSTitle", 0x10, 11, 3, 17, 13), ("TitleTheEndOfTheMillennium", 0x92, 5, 17, 29, 3),
			("PressStartButton", 0x40D8, 11, 22, 18, 1), ("TitleCopyrightText", 0x20CA, 12, 25, 17, 1)):
		art, _ = label_bytes(rom, disasm, labels, f"ArtNem_{name}")
		raw = enemies.nem_decompress(art)
		tiles = [raw[i : i + 64] for i in range(0, len(raw) - 63, 64)]
		words = enemies.eni_decompress((disasm / labels[f"MapEni_{name}"]).read_bytes(), 0, base)
		for i, wd in enumerate(words[: w * h]):
			t = (wd & 0x7FF) - (base & 0x7FF)
			if not 0 <= t < len(tiles):
				continue
			pal = lines[(wd >> 13) & 3]
			hf, vf = bool(wd & 0x800), bool(wd & 0x1000)
			ox, oy = (cx + i % w) * 8 - 40, (cy + i // w) * 8 - 24
			for y in range(8):
				for x in range(8):
					c = tiles[t][(7 - y if vf else y) * 8 + (7 - x if hf else x)]
					if c:
						o = ((oy + y) * logo.w + ox + x) * 4
						logo.px[o : o + 4] = bytes(pal[c])
	logo.save(out / "title" / "logo.png")
	Image(16, 16).save(out / "title" / "clear.png")
	clear = {"image": "title/clear.png", "frames": [0], "ms": 400}
	return {"background": "ui/title.png", "logo": "title/logo.png", "traveler": clear, "creature": clear, "reference_height": REFERENCE_HEIGHT}


# GameMode_Sega, in frames from the reset: the display comes on black at 20 (Pal_FadeIn's VDP_EnableDisplay), every
# colour nibble steps up to the all-blue table ($0E00) one a frame until 34, the music starts at 36 and
# GameMode_SegaLoop runs 180 frames from 36; loc_410E2's palette shows at 216 and PalFadeOut_ClrSpriteTbl takes every
# nibble down one a frame to black at 230; GameMode_Title starts at 231. Start during the loop goes on at once to
# loc_410E2 and the fade.
SEGA_ON, SEGA_LOOP, SEGA_FINAL, SEGA_END = 20, 36, 216, 231


def _nibbles_toward(word: int, target: int, up: bool) -> int:
	out = 0
	for shift in (0, 4, 8, 12):
		a, b = (word >> shift) & 0xF, (target >> shift) & 0xF
		out |= ((a + 1 if up and a < b else a - 1 if not up and a > 0 else a) & 0xF) << shift
	return out


def sega_palettes() -> list[tuple[int, ...]]:
	"""The 64 palette words of every frame from the reset to the title (SEGA_END frames); None-free, the display off
	frames black."""
	frames, pal = [], [0] * 64
	for f in range(SEGA_END):
		if SEGA_ON < f < SEGA_LOOP:
			pal = [_nibbles_toward(w, 0x0E00, True) for w in pal]
		elif SEGA_LOOP <= f < SEGA_FINAL:
			# DoSegaPaletteCycling: a step on every fifth call after the first five, 21 steps (RAM_Start 0 to $14).
			call = f - SEGA_LOOP + 1
			step = (call - 6) // 5 if call >= 6 and (call - 6) % 5 == 0 else -1
			if 0 <= step < 8:
				pal[0] = pal[1] = (0x0E, 0x0C, 0x0A, 0x08, 0x06, 0x04, 0x02, 0x00)[step] << 8
			elif 8 <= step < 14:
				d2 = step - 8 + 1
				for i in range(5):
					pal[2 + i] = (0x0E, 0x0C, 0x0C, 0x0A, 0x08, 0x06, 0x04)[d2] << 8
					d2 = max(0, d2 - 1)
				d2 = step - 8 + 1
				for i in range(6):
					pal[13 - i] = (pal[13 - i] & 0xFF00) | (0x00, 0x20, 0x40, 0x60, 0x80, 0xA0, 0xC0, 0x00)[d2]
					d2 = max(0, d2 - 1)
			elif 14 <= step < 21:
				pal[1] += 0x222
		elif f == SEGA_FINAL:
			# loc_410E2
			pal[:16] = [0, 0xEEE, 0, 0x400, 0x600, 0x800, 0xA00, 0xC00, 0xE00, 0xE00, 0xE20, 0xE40, 0xE60, 0xE80, 0, 0]
		elif f > SEGA_FINAL:
			pal = [_nibbles_toward(w, 0, False) for w in pal]
		frames.append(tuple(pal))
	return frames


def sega_strip() -> tuple[list[tuple[int, ...]], list[tuple[int, int]]]:
	"""The distinct palettes in order, and (first frame, palette index) for each run of frames that shows one."""
	states, runs = [], []
	for f, pal in enumerate(sega_palettes()):
		if not states or states[-1] != pal:
			states.append(pal)
			runs.append((f, len(states) - 1))
	return states, runs


def sega_logo(rom: bytes, disasm: Path, labels: dict[str, str], out: Path) -> None:
	"""GameMode_Sega's screen under each palette of sega_strip(), 320x224 frames one under another, title/sega.png:
	MapEni_SegaLogo (17x5 from tile $10, PlaneMapToRAM at plane A's $598: cell (12, 11)) over the backdrop, palette
	line 0's colour 0."""
	import assets_enemies as enemies

	labels = {"ArtNem_SegaLogo": "sega/art/nemesis/Sega.bin", "MapEni_SegaLogo": "sega/art/enigma/Sega.bin", **labels}
	raw = enemies.nem_decompress(label_bytes(rom, disasm, labels, "ArtNem_SegaLogo")[0])
	tiles = [raw[i : i + 64] for i in range(0, len(raw) - 63, 64)]
	words = enemies.eni_decompress((disasm / labels["MapEni_SegaLogo"]).read_bytes(), 0, 0x10)
	states, _ = sega_strip()
	strip = Image(320, 224 * len(states))
	for n, pal in enumerate(states):
		back = bytes(cram(pal[0]))
		strip.px[n * 320 * 224 * 4 : (n + 1) * 320 * 224 * 4] = back * (320 * 224)
		for i, wd in enumerate(words[: 17 * 5]):
			t = (wd & 0x7FF) - 0x10
			if not 0 <= t < len(tiles):
				continue
			line = (wd >> 13) & 3
			hf, vf = bool(wd & 0x800), bool(wd & 0x1000)
			ox, oy = (12 + i % 17) * 8, n * 224 + (11 + i // 17) * 8
			for y in range(8):
				for x in range(8):
					c = tiles[t][(7 - y if vf else y) * 8 + (7 - x if hf else x)]
					if c:
						o = ((oy + y) * 320 + ox + x) * 4
						strip.px[o : o + 4] = bytes(cram(pal[16 * line + c]))
	strip.save(out / "title" / "sega.png")


def people_section(rom: bytes, disasm: Path, dump: Path, out: Path, data: Path, game: dict, core_dir: Path, extras: dict, manifest: dict, report: dict,
		idle_types: set | None = None, indexed: set | None = None, made: dict | None = None) -> tuple[dict, set]:
	"""Returns per area the idle loops of the object actors whose routine animates them in place (`idle_types`, the
	object type words motion.json calls static_animated), and which of the actors in `indexed` (those palette tracks
	recolor by index) got an indexed sheet."""
	indexed_written: set[str] = set()
	import assets_people as people

	idle: dict[str, list] = {}
	field = people.field_sprites(rom, disasm, dump)
	known = character_ids(game, core_dir)
	characters = []
	objects = people.map_object_sprites(rom, disasm, dump)
	written: set[str] = set()
	missing_objects = 0
	unseen: Counter = Counter()
	ctx = people._ctx(rom, disasm)
	Image(16, 16).save(out / "characters" / "clear.png")
	for cid in sorted(known):
		e = field.get(cid)
		if e:
			frames = frames_of(e)
			img, _ = sheet(frames, 12)
			img.save(out / "characters" / f"{cid}.png")
			characters.append({"id": cid, "image": f"characters/{cid}.png", "frame": [e["width"], e["height"]], "walk": e["walk"]})
			continue
		# The map import's nameless actors stand for the original's map objects: obj.AREA.N is object N of the map.
		parts = cid.split(".")
		extra = extras.get(parts[1]) if len(parts) == 3 and parts[0] == "obj" and parts[2].isdigit() else None
		o = objects.get((int(extra["map_id"].lstrip("$"), 16), int(parts[2]))) if extra else None
		if cid in (made or {}):
			# An object an event makes in a slot the map leaves empty (convert_events.py, made_objects.json), and each
			# other look a later making of it gives it.
			m = made[cid]
			for eid, v in [(cid, m)] + [(look["id"], {**m, "art": None, "palette": None, "uploads": (), "copy": None, **look}) for look in m.get("looks", [])]:
				if v.get("hidden"):
					# Its routine hides it for good (FieldObj_InvisibleBlock): nothing to draw.
					characters.append({"id": eid, "image": "characters/clear.png", "frame": [16, 16], "walk": {f: [0, 0, 0] for f in people.FACINGS}})
					continue
				if v.get("copy") is not None:
					# A copy of one of the map's objects: its figure.
					o = objects.get((int(v["map_id"].lstrip("$"), 16), v["copy"]))
				else:
					o = people.made_object_sprite(rom, disasm, int(v["map_id"].lstrip("$"), 16), v["type"], v["art"], v["palette"], v["facing"],
						v.get("uploads") or ())
				if not o:
					characters.append({"id": eid, "image": "characters/clear.png", "frame": [16, 16], "walk": {f: [0, 0, 0] for f in people.FACINGS}})
					report["notes"].append(f"{eid}: made by {', '.join(m['events'])}, drawn as nothing (no art for type {v['type']:#x} in the map's uploads)")
					continue
				frames = frames_of(o)
				img, _ = sheet(frames, min(len(frames), 12))
				name = f"characters/obj/{hashlib.sha1(bytes(img.px) + bytes([img.w // 256, img.w % 256])).hexdigest()[:12]}.png"
				if name not in written:
					img.save(out / name)
					written.add(name)
				entry = {"id": eid, "image": name, "frame": [o["width"], o["height"]], "walk": o["walk"]}
				if "foot" in o:
					entry["foot"] = o["foot"]
				characters.append(entry)
			continue
		if not o and extra:
			mo = ctx.maps[int(extra["map_id"].lstrip("$"), 16)][0].objects[int(parts[2])]
			routine = ctx.names.get(mo.type_id, "")
			# A party member standing in a town (FieldObj_NPCHahn, FieldObj_RajaSpaceportWaiting) uses the party art.
			member = next((p for p in people.PARTY if p.capitalize() in routine.removeprefix("FieldObj_")), None)
			facing = people.FACINGS[mo.facing // 4] if mo.facing in (0, 4, 8, 0xC) else "south"
			if member in field:
				e = field[member]
				walk = {**e["walk"], "south": e["walk"][facing]}
				characters.append({"id": cid, "image": f"characters/{member}.png", "frame": [e["width"], e["height"]], "walk": walk})
			else:
				# Elevators and the like have no sprite in the original: nothing stands on their cell.
				characters.append({"id": cid, "image": "characters/clear.png", "frame": [16, 16],
					"walk": {f: [0, 0, 0] for f in people.FACINGS}})
				missing_objects += 1
				unseen[routine] += 1
			continue
		if not o:
			report["missing"].append(f"character {cid}: no field sprite found")
			continue
		frames = frames_of(o)
		img, _ = sheet(frames, min(len(frames), 12))
		name = f"characters/obj/{hashlib.sha1(bytes(img.px) + bytes([img.w // 256, img.w % 256])).hexdigest()[:12]}.png"
		if cid in (indexed or ()):
			# the same sheet, each pixel its palette entry (line x 16 + color), for tracks that recolor by index
			sheet([Image(o["width"], o["height"], px) for px in o["indexes"]], min(len(frames), 12))[0].save_indexed(out / name, o["palette"])
			written.add(name)
			indexed_written.add(cid)
		elif name not in written:
			img.save(out / name)
			written.add(name)
		entry = {"id": cid, "image": name, "frame": [o["width"], o["height"]], "walk": o["walk"]}
		# The game stands a script actor facing south until a script turns it; the map places the object facing this.
		if o["facing"] != "south":
			entry["facing"] = {"start": o["facing"]}
		if "foot" in o:
			entry["foot"] = o["foot"]
		characters.append(entry)
		mo = ctx.maps[int(extra["map_id"].lstrip("$"), 16)][0].objects[int(parts[2])]
		if o.get("idle") and mo.type_id in (idle_types or ()):
			ticks = o["idle"]["ticks"]
			idle.setdefault(parts[1], []).append({"actor": cid, "frames": o["idle"]["frames"],
				"ticks": ticks[0] if len(set(ticks)) == 1 else ticks, "clock": "entry"})
	if missing_objects:
		report["notes"].append(f"{missing_objects} object actors drawn as nothing (no art in the map's uploads): "
			+ ", ".join(f"{r} x{n}" for r, n in unseen.most_common()))
	manifest["characters"] = characters

	shots = people.portraits(rom, disasm, dump)
	for pid, (w, h, px) in shots.items():
		Image(w, h, px).save(out / "portraits" / f"{pid}.png")
	portraits: dict = {cid: f"portraits/{cid}.png" for cid in sorted(known) if cid in shots}
	# Xe-A-Thoul's second portrait (DialoguePortraitArtPtrs $1E and $1F) as an expression of his first.
	for pid, expressions in PORTRAIT_EXPRESSIONS.items():
		if pid in portraits:
			portraits[pid] = {"image": portraits[pid], "expressions": {e: f"portraits/{f}.png" for e, f in expressions.items()}}
	manifest["portraits"] = portraits
	keepers_section(disasm, out, data, game, extras, objects, written, manifest, report)

	figures = []
	for cid, e in sorted(people.party_back_figures(rom, disasm, dump).items()):
		if cid not in known:
			continue
		frames = recenter(frames_of(e), e["anchor"][0])
		img, _ = sheet(frames, len(frames))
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
			"frame": [frames[0].w, frames[0].h], "idle": run("idle", 400), "animations": anims}
		figures.append(entry)
		# The side layout has no original art (the original shows the party only from behind): the same frames.
		figures.append({**entry, "view": "side", "animations": dict(anims)})

	vehicles = []
	overlays = []
	party_core = json.loads((core_dir / "party.json").read_text())
	core_vehicles = {v["id"] if isinstance(v, dict) else v for v in party_core.get("vehicles", [])}
	Image(16, 16).save(out / "figures" / "clear.png")
	for vid, e in sorted(people.vehicles(rom, disasm, dump).items()):
		frames = frames_of(e)
		img, _ = sheet(frames, len(frames))
		img.save(out / "vehicles" / f"{vid}.png")
		vehicles.append({"id": vid, "image": f"vehicles/{vid}.png", "frame": [e["width"], e["height"]],
			"facings": e["facings"], "ms": e.get("ms", 240)})
		if vid not in core_vehicles:
			continue
		overlay, count, ticks = cockpit_overlay(e["back"])
		overlay.save(out / "overlays" / f"{vid}.png")
		entry = {"vehicle": vid, "image": f"overlays/{vid}.png"}
		if count > 1:
			# a step is 4 of the original's frames, 66.76 ms: the run goes round COCKPIT_ROUNDS times with each step's
			# milliseconds rounded from the time since the run's start, so the lights keep the original's period over a
			# long battle (a flat 67 ms drifts a step every 17 s)
			steps = count * COCKPIT_ROUNDS
			ends = [round((i + 1) * ticks * 1000 / 59.92) for i in range(steps)]
			entry |= {"frame": list(SCREEN), "frames": [i % count for i in range(steps)], "ms": [b - a for a, b in zip([0] + ends, ends)]}
		overlays.append(entry)
		# In a vehicle battle the original shows the cockpit (the overlay) and no vehicle figure.
		for view in ("back", "side"):
			figures.append({"id": vid, "side": "party", "view": view, "image": "figures/clear.png", "idle": {"frames": [0], "ms": [400]}})
	manifest["figures"] = figures
	manifest["vehicles"] = vehicles
	manifest["vehicle_overlays"] = overlays
	report["notes"].append(f"{len(field)} field sprite sets, {len(shots)} portraits, {len(objects)} map objects with a picture, "
		f"{len(written)} object sheets")
	return idle, indexed_written


PORTRAIT_EXPRESSIONS = {"xe_a_thoul": {"2": "xe_a_thoul_2"}}


def shop_portrait_groups(disasm: Path) -> dict[str, list[str]]:
	"""ShopPortrGroup_Innkeepers and ShopPortrGroup_Shopkeepers: per inn and per shop index, the portrait the shop
	window shows (people.portraits' ids: shopkeeper_N, baker)."""
	groups: dict[str, list[str]] = {}
	current = None
	for line in (disasm / "ps4.asm").read_text(errors="replace").splitlines():
		if line.startswith(("ShopPortrGroup_Innkeepers:", "ShopPortrGroup_Shopkeepers:")):
			current = "inn" if "Innkeepers" in line else "shop"
			groups[current] = []
		elif current and line.strip().startswith("dc.l"):
			art = line.split()[1]
			groups[current].append("baker" if art == "ArtNem_BakerDialPortrait" else "shopkeeper_" + art.removeprefix("ArtNem_ShopkeeperDialPortrait"))
		elif current and line.strip() and not line.startswith(";") and not line.strip().startswith(";"):
			current = None
	return groups


def keepers_section(disasm: Path, out: Path, data: Path, game: dict, extras: dict, objects: dict, written: set, manifest: dict, report: dict) -> None:
	"""The shop window's keeper portrait for every shop and inn (Win_ShopMain: the shop's type picks the innkeepers'
	or the shopkeepers' table, its index the portrait), and the keepers the map import leaves undrawn
	(areas/meta/keepers.json, the playthrough's: a keeper object behind its counter that is no actor) as objects.

	`keepers` must name a portrait the game data knows, and the data has no presentation.portraits: each keeper
	portrait goes under a nameless actor's id (a keeper's own when it is an actor), which no line names as a speaker."""
	groups = shop_portrait_groups(disasm)
	actors = {a if isinstance(a, str) else a.get("id") for a in game.get("actors", [])}
	nameless = [a for a in game.get("nameless_actors", []) if a in actors and a not in manifest["portraits"]]
	keepers_path = REPO / "source-material/import/areas/meta/keepers.json"
	keeper_list = json.loads(keepers_path.read_text())["keepers"] if keepers_path.exists() else []
	by_counter = {(k["area"], tuple(k["counter"])): k for k in keeper_list if k.get("counter")}
	carriers: dict[str, str] = {}
	keepers: dict[str, str] = {}
	shown_objects = []
	for path in game["areas"]:
		area = json.loads((data / path).read_text())
		for kind, key in (("inn", "rests"), ("shop", "shops")):
			for point in area.get(key, []):
				number = int(point["id"].rsplit("_", 1)[1])
				table = groups.get(kind, [])
				if number >= len(table):
					continue
				portrait = table[number]
				keeper = by_counter.get((area["id"], tuple(point.get("at", ()))))
				own = f"obj.{area['id']}.{keeper['object']}" if keeper else None
				if portrait not in carriers:
					carrier = own if own in actors and own not in manifest["portraits"] else next((a for a in nameless if a not in carriers.values()), None)
					if carrier is None:
						report["missing"].append(f"keeper {point['id']}: no actor id left to carry {portrait}")
						continue
					carriers[portrait] = carrier
					manifest["portraits"][carrier] = f"portraits/{portrait}.png"
				keepers[point["id"]] = carriers[portrait]
	manifest["keepers"] = dict(sorted(keepers.items()))
	# Keepers that are not actors stand on their own cell as an object, facing as the map places them.
	areas = {Path(p).stem: data / p for p in game["areas"]}
	for k in keeper_list:
		extra = extras.get(k["area"])
		if not extra or k["area"] not in areas or f"obj.{k['area']}.{k['object']}" in actors:
			continue
		if tuple(k["object_at"]) in points_of(json.loads(areas[k["area"]].read_text())):
			continue
		o = objects.get((int(extra["map_id"].lstrip("$"), 16), k["object"]))
		if not o:
			continue
		frame = Image(o["width"], o["height"], o["frames"][o["walk"][o["facing"]][0]])
		ground = o.get("foot", o["height"])
		cells_w = max(1, -(-o["width"] // 16)) | 1
		cells_h = max(1, -(-ground // 16))
		img = Image(cells_w * 16, cells_h * 16)
		img.paste(frame, (img.w - o["width"]) // 2, img.h - ground)
		name = f"objects/keepers/{hashlib.sha1(bytes(img.px) + bytes([img.w, img.h])).hexdigest()[:12]}.png"
		if name not in written:
			img.save(out / name)
			written.add(name)
		shown_objects.append({"area": k["area"], "at": k["object_at"], "image": name, "frame": [img.w, img.h], "frames": [0],
			"size": [cells_w, cells_h]})
	manifest["objects"] = [o for o in manifest.get("objects", []) if not o.get("image", "").startswith("objects/keepers/")] + shown_objects
	report["notes"].append(f"{len(keepers)} shop and inn keepers ({len(carriers)} portraits), {len(shown_objects)} keeper figures as objects")


COCKPIT_ROUNDS = 10


def cockpit_overlay(back: dict) -> tuple[Image, int, int]:
	"""loc_740E's cockpit, a 320-wide plane A picture over the bottom of the original's screen: one screen-sized frame per
	step of its lights' palette cycle (the palette object Character_Init starts with the battle), stacked, with the
	count and each step's frames."""
	cycle = back.get("cycle") or {"frames": back["frames"][:1], "ticks": 0}
	screen_x, screen_y = back["screen_pos"]
	out = Image(SCREEN[0], SCREEN[1] * len(cycle["frames"]))
	for i, frame in enumerate(cycle["frames"]):
		out.paste(Image(back["width"], back["height"], frame), screen_x, SCREEN[1] * i + screen_y)
	return out, len(cycle["frames"]), cycle["ticks"]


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
	entries = []
	for f in figs:
		if f["index"] >= len(ids):
			continue
		eid = ids[f["index"]]
		frames = trim_shared(recenter(frames_of(f), f["anchor"]["x"]))
		img, _ = sheet(frames, min(len(frames), 8))
		img.save(out / "figures" / f"enemy_{eid}.png")
		idle = f["idle"]
		entry = {"id": eid, "side": "enemy", "image": f"figures/enemy_{eid}.png", "frame": [frames[0].w, frames[0].h],
			"idle": {"frames": idle["frames"], "ms": [max(1, round(m)) for m in idle["ms"]]}}
		# Rows under the plane A figure's bottom (EnemyInit_ProfoundDarkness1's plane B body, rows 15-23) hang under the
		# ground line at y 120, where the original draws them; trim_shared keeps the bottom, so the top it cut comes off.
		if f["anchor"]["y"] < f["height"]:
			entry["foot"] = f["anchor"]["y"] - (f["height"] - frames[0].h)
		entries.append(entry)
		if f.get("notes"):
			report["notes"].append(f"enemy {eid}: {f['notes']}")
	return entries


# MotaBattleBGIndexes (after GetMotaBattleBGIndex): per chunk id of Motavia's layout under the leader, the backdrop
# row plus one (0 and 1 both give row 0). The routine reads a byte for any chunk id, past the table's 42 too.
MOTA_BG_TABLE = bytes.fromhex("000303030301010103030001000100010003000300030000000000000000000000040202020202020202")
MOTA_BACKDROP_IDS = ("mota_desert", "mota_beach", "mota_grass", "mota_sea")


def backdrop_section(rom: bytes, disasm: Path, out: Path, area_files: dict, extras: dict, enemies_core: dict, flags: dict,
		report: dict) -> tuple[list, list]:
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
	# Only Motavia has sand and only a vehicle stands on water, on Motavia; its backdrop map below names the ground
	# of every cell, these stand for cells it does not.
	for terrain, index in (("water", 3), ("soft", MOTAVIA_BACKDROP)):
		if (p := picture(index)) is not None:
			entries.append({"terrain": terrain, "image": p})
	for index, bid in enumerate(MOTA_BACKDROP_IDS):
		if (p := picture(index)) is not None:
			entries.append({"id": bid, "image": p})
	maps = []
	dark_force2 = flags.get("EventFlag_DarkForce2")
	for area_id in sorted(area_files):
		extra = extras.get(area_id)
		if not extra:
			continue
		map_id = int(extra["map_id"].lstrip("$"), 16)
		if map_id == 0:
			maps.append(motavia_backdrop_map(rom, out, area_id, area_files[area_id]))
			continue
		index = by_map[map_id] if map_id < len(by_map) else 0xFF
		if index == 0xFF:
			continue
		if (p := picture(index)) is not None:
			entries.append({"area": area_id, "image": p})
		# Row 4 (Dezolis) is drawn as row 5 once Dark Force 2 is beaten.
		if index == 4 and dark_force2 and (p := picture(5)) is not None:
			entries.append({"flag": dark_force2, "area": area_id, "image": p})
	import assets_enemies as enemies_mod

	(out / PD_LOOP_FILE).unlink(missing_ok=True)
	bosses = boss_backdrops(rom, disasm, labels, rows, out, report)
	ids = [e["id"] for e in enemies_core["enemies"]]
	for enc in enemies_core["encounters"]:
		own = next((bosses[ids.index(e)] for e in enc["enemies"] if e in ids and ids.index(e) in bosses), None)
		if own is not None:
			entries.append({"encounter": enc["id"], "image": own})
			if (out / PD_LOOP_FILE).exists() and own == bosses.get(enemies_mod.ID_PD1):
				loop = json.loads((out / PD_LOOP_FILE).read_text())
				loop["select"][f"battle:backdrop/encounter:{enc['id']}"] = loop["script"]
				(out / PD_LOOP_FILE).write_text(json.dumps(loop, indent="\t") + "\n")
		elif enc["id"].startswith("boss_"):
			n = int(enc["id"][5:])
			if n < len(by_event) and (p := picture(by_event[n])) is not None:
				entries.append({"encounter": enc["id"], "image": p})
	return entries, maps


# Enemies whose EnemyInit_ redraws the battle's backdrop over the one Battle_SetupBackground drew (the battle loads its
# backdrop first, then the enemies: Battle_SetupEnemyData after Battle_SetupBackground).
ZIO_ENEMIES = (139, 140, 152)
DARK_FORCE3 = 132


def boss_backdrops(rom: bytes, disasm: Path, labels: dict[str, str], rows: list, out: Path, report: dict) -> dict[int, str]:
	"""Enemy index -> backdrop picture, for the enemies that bring their own.

	EnemyInit_Zio loads its own plane B (Nemesis art loc_21D656 at tile 0, Enigma map loc_21E656) and its opening
	(BattleObj_MagBarrir's loc_34352, Zio's first turn: $EE87) puts loc_3438A in line 0 and loc_343AA in lines 1-2.
	EnemyInit_DarkForce3 keeps the event's backdrop (EventBattleBGIndexes: the beach) but puts loc_BC82 in line 0."""
	import assets_enemies as enemies

	found: dict[int, str] = {}
	try:
		art = rom_label(rom, disasm, "loc_21D656")
		words = enemies.eni_decompress(rom, rom_label(rom, disasm, "loc_21E656"))
		colors = list(struct.unpack(">48H", asm_data(disasm, "loc_3438A", 32) + asm_data(disasm, "loc_343AA", 64))) + [0] * 16
		img = render_plane_b(enemies.nem_decompress(rom, art), words, colors)
		path = "backdrops/zio.png"
		img.save(out / path)
		found.update({i: path for i in ZIO_ENEMIES})
	except (StopIteration, ValueError) as e:
		report["missing"].append(f"Zio's backdrop: {e}")
	try:
		row = rows[1]
		colors = list(struct.unpack(">16H", asm_data(disasm, "loc_BC82", 32))) + backdrop_colors(rom, disasm, labels, row)[16:]
		path = "backdrops/dark_force3.png"
		render_backdrop(rom, disasm, labels, row, colors).save(out / path)
		found[DARK_FORCE3] = path
	except (StopIteration, ValueError, KeyError) as e:
		report["missing"].append(f"Dark Force 3's backdrop: {e}")
	try:
		path, loop = profound_darkness_backdrop(rom, disasm, out)
		found[enemies.ID_PD1] = path
		(out / PD_LOOP_FILE).write_text(json.dumps(loop, indent="\t") + "\n")
	except (StopIteration, ValueError) as e:
		report["missing"].append(f"The Profound Darkness's backdrop: {e}")
	return found


# EnemyInit_ProfoundDarkness1 loads its own plane B (Nemesis loc_22EDD6 at tile 0, Kosinski map loc_22F82C): rows 0-14 in
# line 0 are the backdrop, rows 15-23 in line 1 its body (assets_enemies.py appends them to the figure). Its intro object
# ($864, loc_30376) fades line 0 in toward loc_306F4's and then (loc_3057E) starts nine palette objects $2C (loc_3594E,
# loc_257E4: a frame count, a hold per frame, the colors) on line 0's colors 3-11: loc_30600's 36 frames of 6 on colors
# 3-8, each one frame on from the one before, and loc_3066E, loc_30694 and loc_306BA's 12 on colors 9-11. Its object
# $868 (loc_30734) shifts plane B's lines 0-119 sideways every frame by sin8($10 + 4 * line) >> 11 ($10 one more a
# frame): a 64-line wave of 16 pixels each way that moves one wave every 256 frames. The picture draws colors 3-11 in
# colors of their own that the battle's backdrop loop swaps for each step's; the wave is the loop's.
PD_LOOP_FILE = "backdrops/profound_darkness.loop.json"
PD_CYCLED = (("loc_30600", 3, 6), ("loc_3066E", 9, 1), ("loc_30694", 10, 1), ("loc_306BA", 11, 1))
PD_WAVE = {"amplitude": 15.5, "wavelength": 64, "period": 256, "band": 2}


def palette_frames(rom: bytes, disasm: Path, label: str) -> tuple[list[int], list[int]]:
	"""loc_257E4's data under a `loc_XXXXXX` label: the frames' holds and colors (a count byte, a hold byte per frame,
	padded to a word, then the colors), checked against the label's count and holds in the disassembly."""
	at = int(label.removeprefix("loc_"), 16)
	count = rom[at]
	if rom[at : at + 1 + count] != asm_data(disasm, label, 1 + count):
		raise ValueError(f"{label} is not at ${at:X} in the ROM")
	holds = list(rom[at + 1 : at + 1 + count])
	first = at + 1 + count + (count % 2 == 0)
	return holds, [struct.unpack_from(">H", rom, first + 2 * k)[0] for k in range(count)]


def profound_darkness_backdrop(rom: bytes, disasm: Path, out: Path) -> tuple[str, dict]:
	"""The backdrop picture and its battle:backdrop loop script (a 36-step palette cycle and the wave)."""
	import math

	import assets_enemies as enemies
	from lzvar import kosinski_psiv

	tracks = []
	for label, first, objects in PD_CYCLED:
		holds, colors = palette_frames(rom, disasm, label)
		if set(holds) != {6}:
			raise ValueError(f"{label}: holds {sorted(set(holds))}, not 6 frames each")
		tracks += [(first + k, k, colors) for k in range(objects)]
	length = math.lcm(*(len(c) for _, _, c in tracks))
	steps = [{index: colors[(start + step) % len(colors)] for index, start, colors in tracks} for step in range(length)]
	line0 = list(struct.unpack(">16H", asm_data(disasm, "loc_306F4", 32)))
	# Each cycled color is drawn in its first step's color with the blue level changed until it is a color of its own
	# (blue moves the luminance least), so the swap starts at about the light the picture has: no flash at its start.
	markers: dict[int, int] = {}
	for index, first_color in sorted(steps[0].items()):
		taken = {cram(c) for k, c in enumerate(line0) if not 3 <= k <= 11} | {cram(c) for c in markers.values()}
		marker = next(c for c in ((first_color & 0x0FF) | (b << 9) for b in range(8)) if cram(c) not in taken)
		markers[index] = marker
		line0[index] = marker
	raw, _ = kosinski_psiv(rom, enemies.PD1_PLANEB_MAP)
	words = list(struct.unpack(f">{len(raw) // 2}H", raw))
	img = render_plane_b(enemies.nem_decompress(rom, enemies.PD1_PLANEB_ART), words, line0 + [0] * 48)
	path = "backdrops/profound_darkness.png"
	img.save(out / path)
	hexrgb = lambda w: "#%02x%02x%02x" % cram(w)[:3]  # noqa: E731
	palettes = [{"palette": [[hexrgb(markers[i]), hexrgb(c)] for i, c in sorted(step.items())]} for step in steps]
	frames = math.lcm(6 * length, PD_WAVE["period"])
	sid = "psiv.backdrop.profound_darkness"
	loop = {"select": {}, "scripts": {sid: {"length": frames, "tracks": [
		{"type": "backdrop", "effect": "wave", **PD_WAVE, "loop": True},
		{"type": "color", "on": "backdrop", "mode": "cycle", "colors": palettes, "period": 6, "length": frames},
	]}}, "script": sid}
	return path, loop


def motavia_backdrop_map(rom: bytes, out: Path, area_id: str, area_path: Path) -> dict:
	"""Motavia's backdrop per cell, as GetMotaBattleBGIndex picks it from the chunk under the leader (two cells a chunk
	of the static layout; the story's chunk patches change roads and buildings, not the ground's backdrop)."""
	at = rom.find(MOTA_BG_TABLE)
	if at < 0:
		raise ValueError("MotaBattleBGIndexes not in the ROM")
	table = rom[at : at + 256]
	layout = b"".join(rom[struct.unpack_from(">I", rom, MOTAVIA_BG_BANDS + 4 * i)[0] :][:1024] for i in range(16))
	area = json.loads(area_path.read_text())
	h, w = len(area["map"]), len(area["map"][0])
	colors = [(0xC8, 0xA0, 0x40), (0xE0, 0xD8, 0xA0), (0x40, 0xA0, 0x40), (0x20, 0x40, 0xC0)]
	img = Image(w, h)
	for y in range(h):
		for x in range(w):
			index = max(0, table[layout[(y // 2 % 128) * 128 + x // 2 % 128]] - 1)
			img.px[(y * w + x) * 4 : (y * w + x) * 4 + 4] = bytes((*colors[index], 255))
	path = f"backdrop_maps/{area_id}.png"
	img.save(out / path)
	return {"area": area_id, "image": path, "colors": {"#%02x%02x%02x" % c: bid for c, bid in zip(colors, MOTA_BACKDROP_IDS)}}


# ---------------------------------------------------------------- story panels

# PanelData_Part1's first entry (the principal), which finds the panel tables in the ROM; PanelPtrs follows the parts.
PANEL_FIRST = bytes.fromhex("01000007B780170A0302810000 09F37C0009DD78A1000009F39C0009DDBE".replace(" ", ""))


# Panels whose layer palette is all white because the event fades them in from white to colors of its own: Cutscene_AeroPrism
# draws panel $A5 (Dark Force over the sky) with Panel_Create's white line, puts loc_2B8F6E's 16 colors into
# Palette_2_Line_4 and fades toward them (loc_58666); the picture is drawn in the colors the fade ends on.
PANEL_PALETTES = {0xA5: 0x2B8F6E}


def panel_table(rom: bytes):
	"""Panel_GetData: a panel word's entry, 30 bytes in part (word >> 6) at (word & $3F): the VRAM tile its Nemesis art
	loads at ($FFFF: none), the art, its width and height and screen cell, and two layers (plane A, plane B), each the
	base tile word ($FFFF: none), the palette (16 colors into the base word's line) and the Enigma map."""
	first = rom.find(PANEL_FIRST)
	ptrs = rom.find(struct.pack(">I", first))
	if first < 0 or ptrs < 0:
		raise ValueError("PanelData_Part1 or PanelPtrs not in the ROM")
	parts = [struct.unpack_from(">I", rom, ptrs + 4 * i)[0] for i in range(7)]

	def entry(word: int) -> dict:
		a = parts[word >> 6] + (word & 0x3F) * 0x1E
		dest, art = struct.unpack_from(">HI", rom, a)
		w, h, x, y = rom[a + 6 : a + 10]
		layers = []
		for k in range(2):
			tile, pal, pattern = struct.unpack_from(">HII", rom, a + 10 + 10 * k)
			layers.append(None if tile == 0xFFFF else (tile, pal, pattern))
		return {"dest": dest, "art": art, "w": w, "h": h, "x": x, "y": y, "layers": layers}

	return entry


def strings_in_order(path: Path) -> list[tuple[str, str]]:
	"""(key, text) of a .strings file in order; a line not starting `key = ` goes on the previous text."""
	out: list[list[str]] = []
	for line in path.read_text().splitlines():
		head = line.split(" = ", 1)
		if len(head) == 2 and head[0] and " " not in head[0] and not head[0].startswith("#"):
			out.append([head[0], head[1]])
		elif out:
			out[-1][1] += "\n" + line
	return [(k, v) for k, v in out]


def pictures_section(rom: bytes, disasm: Path, out: Path, data: Path, events: Path, report: dict) -> tuple[dict, dict]:
	"""The story panels, each a 320x224 picture of its own cells, clear elsewhere, and the opening's prologue
	background. Panel_Create loads a panel's Nemesis art at its VRAM tile, copies each layer's 16 colors into its
	base word's palette line and draws its Enigma maps at its screen cell, layer 1 into plane A over layer 2 into
	plane B; Panel_Destroy puts back what the last one covered. A stack of these pictures, each shown on top of the
	ones up, makes the screen the original's planes make. The panels come in the text's order (`{panel:N}`), then the
	ones only code draws (convert_events.py's `pictures_needed`), VRAM tiles and palette lines carrying over as the
	art loads in the game. Returns the pictures and the `{panel:N}` value map."""
	import assets_enemies as enemies

	entry = panel_table(rom)
	vram: dict[int, bytes] = {}
	lines = [[(0, 0, 0, 0)] * 16 for _ in range(4)]
	words: list[int] = []
	for _, text in strings_in_order(data / "text" / "en.strings"):
		words += [int(n) for n in re.findall(r"\{panel:(\d+)\}", text)]
	hooks = events / "hooks.json"
	needed = json.loads(hooks.read_text()).get("pictures_needed", []) if hooks.exists() else []
	if not hooks.exists():
		report["missing"].append(f"panels only code draws: no {hooks} (convert_events.py)")
	words += sorted(int(name.split("_")[1]) for name in needed)
	pictures: dict[str, str] = {}
	for word in words:
		name = f"panel_{word}"
		if name in pictures:
			continue
		e = entry(word)
		if e["dest"] != 0xFFFF:
			try:
				raw = enemies.nem_decompress(rom[e["art"] :])
			except ValueError as err:
				report["missing"].append(f"panel {word}: {err}")
				continue
			for i in range(len(raw) // 64):
				vram[e["dest"] + i] = raw[i * 64 : i * 64 + 64]
		planes = []
		for layer in e["layers"]:
			plane: dict = {}
			if layer:
				tile, pal, pattern = layer
				pal = PANEL_PALETTES.get(word, pal)
				lines[(tile >> 13) & 3] = [cram(struct.unpack_from(">H", rom, pal + 2 * i)[0]) for i in range(16)]
				for i, wd in enumerate(enemies.eni_decompress(rom, pattern, tile)[: e["w"] * e["h"]]):
					plane[(e["x"] + i % e["w"], e["y"] + i // e["w"])] = wd
			planes.append(plane)
		img = Image(*SCREEN)
		for plane in reversed(planes):
			for (cx, cy), wd in plane.items():
				tile = vram.get(wd & 0x7FF)
				if tile is None or not (0 <= cx < 40 and 0 <= cy < 28):
					continue
				pal = lines[(wd >> 13) & 3]
				hf, vf = wd & 0x800, wd & 0x1000
				for y in range(8):
					for x in range(8):
						c = tile[(7 - y if vf else y) * 8 + (7 - x if hf else x)]
						if c:
							o = ((cy * 8 + y) * SCREEN[0] + cx * 8 + x) * 4
							img.px[o : o + 4] = bytes(pal[c])
		img.save(out / "pictures" / f"{name}.png")
		pictures[name] = f"pictures/{name}.png"
	values = {name.split("_")[1]: name for name in pictures}
	code = sum(1 for name in needed if name in pictures)
	report["notes"].append(f"{len(pictures)} story panels as pictures ({code} only code draws)")
	pictures["prologue_bg"] = prologue_picture(rom, disasm, out)
	return pictures, values


def prologue_picture(rom: bytes, disasm: Path, out: Path) -> str:
	"""The opening's prologue screen as Event_GameStart leaves it under the narration (loc_73C3C on): planes cleared,
	Pal_TitleScrollingText in all four lines, ArtNem_GameStartMotaBG at tile $10 and MapEni_GameStartMotaBG (base
	word $2010) into plane B at row 5, 40x16 cells; the rest of the screen is the backdrop, line 0's first color."""
	import assets_enemies as enemies

	labels = asm_tables(disasm)[0]
	pal_data, _ = label_bytes(rom, disasm, labels, "Pal_TitleScrollingText")
	lines = [[cram(struct.unpack_from(">H", pal_data, 2 * (16 * k + i))[0]) for i in range(16)] for k in range(4)]
	art, _ = label_bytes(rom, disasm, labels, "ArtNem_GameStartMotaBG")
	raw = enemies.nem_decompress(art)
	tiles = [raw[i : i + 64] for i in range(0, len(raw) - 63, 64)]
	words = enemies.eni_decompress((disasm / labels["MapEni_GameStartMotaBG"]).read_bytes(), 0, 0x2010)
	img = Image(*SCREEN)
	img.px[:] = bytes(lines[0][0]) * (SCREEN[0] * SCREEN[1])
	for i, wd in enumerate(words[: 40 * 16]):
		t = (wd & 0x7FF) - 0x10
		if not 0 <= t < len(tiles):
			continue
		pal = lines[(wd >> 13) & 3]
		hf, vf = wd & 0x800, wd & 0x1000
		ox, oy = (i % 40) * 8, (5 + i // 40) * 8
		for y in range(8):
			for x in range(8):
				c = tiles[t][(7 - y if vf else y) * 8 + (7 - x if hf else x)]
				if c:
					o = ((oy + y) * SCREEN[0] + ox + x) * 4
					img.px[o : o + 4] = bytes(pal[c])
	img.save(out / "pictures" / "prologue_bg.png")
	return "pictures/prologue_bg.png"


# Characters the remake's text uses that the original's menu font never shows, drawn in its style (two-pixel strokes,
# seven rows on an 8x8 cell); `/` is the font's own slash glyph ($77).
EXTRA_MENU = {
	"%": ["##...##.", "##..##..", "...##...", "..##....", ".##.....", "##..##..", "#...##..", "........"],
	"(": ["..##....", ".##.....", "##......", "##......", "##......", ".##.....", "..##....", "........"],
	")": ["##......", ".##.....", "..##....", "..##....", "..##....", ".##.....", "##......", "........"],
	"*": ["........", "#.##.#..", ".####...", "######..", ".####...", "#.##.#..", "........", "........"],
	"+": ["........", "..##....", "..##....", "######..", "######..", "..##....", "..##....", "........"],
	";": ["........", "..##....", "..##....", "........", "..##....", "..##....", ".##.....", "........"],
	">": ["##......", ".##.....", "..##....", "...##...", "..##....", ".##.....", "##......", "........"],
	"[": ["####....", "##......", "##......", "##......", "##......", "##......", "####....", "........"],
	"\\": ["##......", ".##.....", ".##.....", "..##....", "...##...", "...##...", "....##..", "........"],
	"]": ["####....", "..##....", "..##....", "..##....", "..##....", "..##....", "####....", "........"],
	"_": ["........", "........", "........", "........", "........", "........", "#######.", "........"],
}
# The same for the dialogue font (8x16, letters on rows 3 to 11).
EXTRA_DIALOGUE = {
	"\\": ["........"] * 3 + ["##......", "##......", ".##.....", ".##.....", "..##....", "...##...", "...##...", "....##..", "....##.."] + ["........"] * 4,
}


def add_glyphs(glyphs: dict[int, list[int]], chars: dict[int, str], extra: dict[str, list[str]]) -> None:
	have = set(chars.values())
	free = (b for b in range(max(glyphs) + 1, 0x100))
	for ch, rows in extra.items():
		if ch in have:
			continue
		b = next(free)
		glyphs[b] = [15 if c == "#" else 0 for row in rows for c in row]
		chars[b] = ch


def font_sheet(glyphs: dict[int, list[int]], gw: int, gh: int, chars: dict[int, str]) -> tuple[Image, list[str]]:
	"""Glyphs in a 16-column grid by byte, white where the original draws ink (color 15, or any color but the paper)."""
	top = max(glyphs) + 1
	rows = (top + 15) // 16
	img = Image(16 * gw, rows * gh)
	seen: set[str] = set()
	lines = []
	for r in range(rows):
		line = ""
		for c in range(16):
			b = r * 16 + c
			ch = chars.get(b, " ")
			if ch in seen or b not in glyphs:
				ch = " "
			if ch != " ":
				seen.add(ch)
				for i, v in enumerate(glyphs[b]):
					if v not in (0, 14):
						o = ((r * gh + i // gw) * img.w + c * gw + i % gw) * 4
						img.px[o : o + 4] = b"\xff\xff\xff\xff"
			line += ch
		lines.append(line)
	return img, lines


def ui_section(rom: bytes, disasm: Path, ui_dir: Path, out: Path, game: dict, manifest: dict, report: dict) -> None:
	import assets_enemies as enemies

	labels, _, _ = asm_tables(disasm)
	tiles = window_tiles(rom, disasm, labels)
	# The original casts no shadows and marks no talk point with a bubble. Its pointer over a finished page and a
	# target is the scroll arrow (FieldObj_ScrollTextArrow, tiles $7F6 and $7F7: the font loaded at $7C0).
	Image(16, 16).save(out / "sprites" / "shadow.png")
	Image(16, 16).save(out / "sprites" / "bubble.png")
	spec_path = ui_dir / "original-ui.json"
	manifest["sprites"] = {"shadow": "sprites/shadow.png", "bubble": "sprites/bubble.png"}
	if spec_path.exists():
		art = int(json.loads(spec_path.read_text())["fonts"]["menu"]["art"]["rom"].lstrip("$"), 16)
		font = enemies.nem_decompress(rom[art:])
		pal = [cram(struct.unpack_from(">H", rom, 0x296300 + 2 * i)[0]) for i in range(16)]
		arrow = Image(16, 8)
		for half, t in enumerate((0x7F6 - 0x7C0, 0x7F7 - 0x7C0)):
			for i, c in enumerate(font[t * 64 : t * 64 + 64]):
				if c not in (0, 14):
					o = ((i // 8) * 16 + half * 8 + i % 8) * 4
					arrow.px[o : o + 4] = bytes(pal[c])
		arrow.save(out / "sprites" / "pointer.png")
		manifest["sprites"]["pointer"] = "sprites/pointer.png"
		# The same arrow as the UI skin's page arrow (the dialogue's and the battle result's next-page mark).
		arrow.save(out / "ui" / "page_arrow.png")
	window_frame(tiles, rom).save(out / "ui" / "frame.png")
	# The red cursor (FieldObj_RedCursor, window tile $6E8). The original shows no HP or TP bars, only numbers.
	window_tile(tiles, rom, 0x68).save(out / "ui" / "cursor.png")
	Image(1, 1).save(out / "ui" / "clear.png")
	# For convert_ui.py's layouts: the battle windows' frame (palette line 3), the empty option slot ($67, under every
	# option; the red cursor covers the chosen one) in both palettes, the can-equip mark ($66 flipped) and the title's
	# background.
	window_frame(tiles, rom, battle=True).save(out / "ui" / "frame_battle.png")
	window_tile(tiles, rom, 0x67, paper=True).save(out / "ui" / "slot.png")
	window_tile(tiles, rom, 0x67, battle=True, paper=True).save(out / "ui" / "slot_battle.png")
	# A vehicle battle's windows in the vehicles' line 3: Battle_SetupWindow takes corner $198, top $199 and side $19A for
	# a vehicle (VEHICLE_WINDOW_ART), the fill still $680; the skill list's empty slots are $6E7 (Battle_VehOpenSkills),
	# the main options' $196 and the red cursor's lit phase $197 (Battle_VehOpenMainOptions, Battle_UpdateRedCursor).
	import assets_enemies as enemies

	vehicle_art = enemies.nem_decompress(rom[VEHICLE_WINDOW_ART:])
	vehicle_tiles = dict(enumerate(tiles)) | {0x196 - 0x680 + i: vehicle_art[i * 64 : i * 64 + 64] for i in range(len(vehicle_art) // 64)}
	window_frame(vehicle_tiles, rom, vehicle=True, corner=0x198 - 0x680, top=0x199 - 0x680, side=0x19A - 0x680).save(out / "ui" / "frame_vehicle.png")
	window_tile(tiles, rom, 0x67, paper=True, vehicle=True).save(out / "ui" / "slot_vehicle.png")
	window_tile(vehicle_tiles, rom, 0x196 - 0x680, paper=True, vehicle=True).save(out / "ui" / "slot_vehicle_menu.png")
	window_tile(vehicle_tiles, rom, 0x197 - 0x680, paper=True, vehicle=True).save(out / "ui" / "cursor_vehicle.png")
	mark = window_tile(tiles, rom, 0x66)
	flipped = Image(8, 8)
	for y in range(8):
		for x in range(8):
			flipped.paste(mark.crop(7 - x, y, 1, 1), x, y)
	flipped.save(out / "ui" / "mark.png")
	# The battle party panel's dividers: $6F4 on the top border row, $6F5 down the column, $6F4 flipped at the bottom,
	# a cell wide in the middle of a 24x24 nine-slice whose sides are clear.
	divider = Image(24, 24)
	for row, (t, vf) in enumerate(((0x74, False), (0x75, False), (0x74, True))):
		tile = window_tile(tiles, rom, t, battle=True, paper=True)
		for y in range(8):
			divider.paste(tile.crop(0, 7 - y if vf else y, 8, 1), 8, row * 8 + y)
	divider.save(out / "ui" / "divider_battle.png")
	title_background(rom, disasm, labels).save(out / "ui" / "title.png")
	for name, img in battle_icons(rom).items():
		img.save(out / "ui" / f"battle_{name}.png")
	# convert_ui.py's layouts draw the original's 320x224 screen one pixel a pixel, so the skin's frames draw at 1.
	manifest["ui"] = {"enabled": True, "frame": {"image": "ui/frame.png", "border": 8, "scale": 1},
		"battle_frame": {"image": "ui/frame_battle.png", "border": 8, "scale": 1},
		"panel_frames": [{"image": "ui/frame.png", "border": 8, "scale": 1}],
		"cursor": "ui/cursor.png", "bar_track": "ui/clear.png", "bar_fill": "ui/clear.png"}
	if (out / "ui" / "page_arrow.png").exists():
		manifest["ui"]["page_arrow"] = "ui/page_arrow.png"
	manifest["title_art"] = title_art(rom, disasm, labels, out)
	# The SEGA logo before the title (convert_ui.py's intro draws it by frame from sega_strip()).
	sega_logo(rom, disasm, labels, out)
	# The party panel's chosen-command slot shows the command window's icon of the command chosen; a combination is a
	# technique to the original, and its party-wide RUN has no icon of a member's own (the slot keeps the "?").
	manifest["command_icons"] = {c: f"ui/battle_{c}.png" for c in ("attack", "technique", "skill", "item", "defend")} | {
		"combo": "ui/battle_technique.png", "escape": "ui/battle_none.png"}

	if not spec_path.exists():
		report["missing"].append(f"bitmap fonts: no {spec_path} (extract_ui.py)")
		return
	spec = json.loads(spec_path.read_text())["fonts"]
	parse = lambda d: {int(k.lstrip("$"), 16): v for k, v in d.items() if len(v) == 1}  # noqa: E731
	# ArtNem_Font: tile $681 + n is text byte n + 1 (byte 0 is the space).
	menu = spec["menu"]
	raw = enemies.nem_decompress(rom[int(menu["art"]["rom"].lstrip("$"), 16) :])
	glyphs = {i + 1: list(raw[i * 64 : i * 64 + 64]) for i in range(len(raw) // 64)}
	# Text bytes $00-$7F are window tiles $680 + byte: the slash ($77) is a window tile past the font's art.
	glyphs[0x77] = list(tiles[0x77])
	chars = parse(menu["charset"]) | {0x77: "/"}
	# The windows' HP and TP (text bytes $78-$7A, window tiles $6F8-$6FA) are letters a row shorter than the font's:
	# private-use characters U+E000-U+E002 (H, P, T) that convert_ui.py's labels write.
	for i, t in enumerate((0x78, 0x79, 0x7A)):
		glyphs[t] = list(tiles[t])
		chars[t] = chr(0xE000 + i)
	# The battle skill list's uses mark (tile $6FF, loc_27D760, which the battle loads over the window tiles' blank one):
	# U+E003.
	glyphs[0x7B] = list(enemies.nem_decompress(rom[BATTLE_USES_MARK:])[:64])
	chars[0x7B] = chr(0xE003)
	add_glyphs(glyphs, chars, EXTRA_MENU)
	img, lines = font_sheet(glyphs, 8, 8, chars)
	img.save(out / "fonts" / "menu.png")
	# HP and TP numbers (the battle panel's, the status page's) take the font's second, bold digits (text bytes
	# $25-$2E, DecimalVRAMOffset2); money and experience the charset's thin ones. The bold set is the battle numbers'
	# font, which convert_ui.py's layouts switch to for HP and TP.
	bold = dict(glyphs) | {0x1B + d: glyphs[0x25 + d] for d in range(10)}
	font_sheet(bold, 8, 8, chars)[0].save(out / "fonts" / "menu_numbers.png")
	# The original sets menu text on an 8-pixel grid, as convert_ui.py's layouts do.
	(out / "fonts" / "menu.json").write_text(json.dumps({"size": 8, "line_height": 8, "baseline": 7, "space": 8, "advance": 8,
		"cell": [8, 8], "rows": lines}, indent="\t") + "\n")
	# Art_DialogueFont: one bit a pixel, 16 bytes a glyph, glyph n for text byte n.
	dialogue = spec["dialogue"]
	at, count = int(dialogue["art"]["rom"].lstrip("$"), 16), dialogue["art"]["glyphs"]
	glyphs = {g: [15 if rom[at + g * 16 + y] >> (7 - x) & 1 else 14 for y in range(16) for x in range(8)] for g in range(count)}
	chars = parse(dialogue["charset"])
	add_glyphs(glyphs, chars, EXTRA_DIALOGUE)
	img, lines = font_sheet(glyphs, 8, 16, chars)
	img.save(out / "fonts" / "dialogue.png")
	(out / "fonts" / "dialogue.json").write_text(json.dumps({"size": 16, "line_height": 16, "baseline": 12, "space": 8, "advance": 8,
		"cell": [8, 16], "rows": lines}, indent="\t") + "\n")
	# Text of size 8 draws both fonts one file pixel a pixel (8 x 1 / 8, 8 x 2 / 16), the size convert_ui.py's layouts
	# give every text at 320x224 (8 x their scale).
	language = game.get("languages", ["en"])[0]
	language = language if isinstance(language, str) else language.get("code", "en")
	manifest["bitmap_fonts"] = {"enabled": True, "fonts": [
		{"language": language, "role": "dialogue", "image": "fonts/dialogue.png", "metrics": "fonts/dialogue.json", "scale": 2},
		{"language": language, "role": "menu", "image": "fonts/menu.png", "metrics": "fonts/menu.json", "scale": 1},
		{"language": language, "role": "battle_numbers", "image": "fonts/menu_numbers.png", "metrics": "fonts/menu.json", "scale": 1},
	]}


if __name__ == "__main__":
	raise SystemExit(main())
