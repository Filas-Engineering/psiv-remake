#!/usr/bin/env python3
"""Phantasy Star IV (USA) people and vehicle art, rendered from the ROM as RGBA frames.

Public API (every function takes rom: bytes, disasm_dir: pathlib.Path, dump_dir: pathlib.Path):
	party_back_figures, field_sprites, npc_kind_for_object, portraits, vehicles
plus write_png(path, w, h, rgba). `python3 -I assets_people.py --rom ROM --disasm DIR --dump DIR -o DIR` writes previews.
ASSETS.md describes the formats, the retail addresses, and what is exact or approximate.
"""
from __future__ import annotations

import os
import pathlib
import re
import struct
import sys
import zlib

_HERE = pathlib.Path(__file__).resolve().parent

DAC = (0, 52, 87, 116, 144, 172, 206, 255)
TICK_MS = 1000.0 / 60.0

PARTY = ("chaz", "alys", "hahn", "rune", "gryz", "rika", "demi", "wren", "raja", "kyra", "seth")
PARTY_FILE = ("Chaz", "Alys", "Hahn", "Rune", "Gryz", "Rika", "Demi", "Wren", "Raja", "Kyra", "Seth")

# Retail addresses. Each is content-checked at runtime (_check).
FIELD_PARTY_PAL = 0x296300  # loc_296300, field palette line 2 (party sprites, dialogue portraits)
BATTLE_PARTY_PAL = 0x76A4  # loc_76A4, battle palette line 3 colors 1-15 (+30 bytes per vehicle)
PORTRAIT_LAYOUT = 0x2A2B36  # loc_2A2B36, 6x6 plane words, tile $55C upward
VEHICLE_FIELD_ART = 0x51AA6  # loc_51AA6, 3 Nemesis pointers (decoded to RAM_Start)
VEHICLE_FIELD_PAL = (0x29754E, 0x29756E, 0x29758E)  # loc_53F6C targets, field palette line 3
VEHICLE_BATTLE_ART = 0x748A  # loc_748A, (Nemesis art, Enigma map) per vehicle
FIELD_OBJ_JMPTBL_REF = bytes.fromhex("02407FFC41F9")  # andi.w #$7FFC,d0 / lea (FieldObjectsJmpTbl).l,a0


def _w(rom: bytes, a: int) -> int:
	return (rom[a] << 8) | rom[a + 1]


def _l(rom: bytes, a: int) -> int:
	return struct.unpack_from(">I", rom, a)[0]


def _sb(v: int) -> int:
	return v - 256 if v & 0x80 else v


def cram_rgba(word: int) -> tuple[int, int, int, int]:
	return (DAC[(word >> 1) & 7], DAC[(word >> 5) & 7], DAC[(word >> 9) & 7], 255)


def palette_line(words) -> list[tuple[int, int, int, int]]:
	words = list(words) + [0] * (16 - len(words))
	pal = [cram_rgba(w) for w in words[:16]]
	pal[0] = (0, 0, 0, 0)
	return pal


def rom_words(rom: bytes, a: int, n: int) -> list[int]:
	return [_w(rom, a + 2 * i) for i in range(n)]


# ---------------------------------------------------------------- decoders
def nem_decompress(data: bytes, off: int = 0) -> bytes:
	"""Nemesis to one pixel index per byte (64 per tile).

	psiv-dump's nemesis.decompress cannot reach the 6-bit inline escape when the
	code table's longest code is shorter than 6 bits.
	"""
	hdr = _w(data, off)
	xor_mode = bool(hdr & 0x8000)
	total = (hdr & 0x7FFF) * 64
	i = off + 2
	lut: dict[tuple[int, int], tuple[int, int]] = {}
	pal = 0
	while data[i] != 0xFF:
		b = data[i]
		if b & 0x80:
			pal = b & 0x0F
			i += 1
			continue
		lut[(b & 0x0F, data[i + 1])] = (pal, ((b >> 4) & 7) + 1)
		i += 2
	pos = (i + 1) * 8
	out = bytearray(total)
	o = 0
	row: list[int] = []
	prev = [0] * 8

	def bit() -> int:
		nonlocal pos
		v = (data[pos >> 3] >> (7 - (pos & 7))) & 1
		pos += 1
		return v

	while o < total:
		code = n = 0
		while True:
			code = (code << 1) | bit()
			n += 1
			if n == 6 and code == 0x3F:
				rep = ((bit() << 2) | (bit() << 1) | bit()) + 1
				p = (bit() << 3) | (bit() << 2) | (bit() << 1) | bit()
				break
			if (n, code) in lut:
				p, rep = lut[(n, code)]
				break
			if n > 8:
				raise ValueError(f"bad nemesis code at ${off:06X}")
		for _ in range(rep):
			row.append(p)
			if len(row) == 8:
				if xor_mode:
					row = [a ^ b for a, b in zip(row, prev)]
					prev = row
				if o < total:
					out[o : o + 8] = bytes(row)
				o += 8
				row = []
	return bytes(out)


def eni_decompress(data: bytes, off: int = 0, start_tile: int = 0) -> list[int]:
	"""Enigma to nametable words (flag bits read priority first, like EniDecomp)."""
	plen = data[off]
	mask = data[off + 1]
	inc = _w(data, off + 2)
	com = _w(data, off + 4)
	pos = (off + 6) * 8

	def rd(n: int) -> int:
		nonlocal pos
		v = 0
		for _ in range(n):
			v = (v << 1) | ((data[pos >> 3] >> (7 - (pos & 7))) & 1)
			pos += 1
		return v

	def inline() -> int:
		f = 0
		for b, sh in ((0x10, 15), (0x08, 14), (0x04, 13), (0x02, 12), (0x01, 11)):
			if mask & b:
				f |= rd(1) << sh
		return f | rd(plen)

	out: list[int] = []
	while True:
		if rd(1):
			mode = rd(2)
			cnt = rd(4)
			if mode == 3:
				if cnt == 15:
					break
				for _ in range(cnt + 1):
					out.append((inline() + start_tile) & 0xFFFF)
			else:
				v = inline()
				d = (0, 1, -1)[mode]
				for _ in range(cnt + 1):
					out.append((v + start_tile) & 0xFFFF)
					v = (v + d) & 0xFFFF
		elif rd(1) == 0:
			for _ in range(rd(4) + 1):
				out.append((inc + start_tile) & 0xFFFF)
				inc = (inc + 1) & 0xFFFF
		else:
			for _ in range(rd(4) + 1):
				out.append((com + start_tile) & 0xFFFF)
	return out


def tiles_4bpp(data: bytes) -> list[bytes]:
	"""32-byte VDP tiles (high nibble first) to 64-byte index tiles."""
	out = []
	for t in range(len(data) // 32):
		px = bytearray(64)
		for i in range(32):
			b = data[t * 32 + i]
			px[2 * i] = b >> 4
			px[2 * i + 1] = b & 15
		out.append(bytes(px))
	return out


def tiles_nem(data: bytes, off: int = 0) -> list[bytes]:
	raw = nem_decompress(data, off)
	return [raw[i : i + 64] for i in range(0, len(raw), 64)]


# ---------------------------------------------------------------- drawing
class Canvas:
	def __init__(self, w: int, h: int):
		self.w, self.h = w, h
		self.px = bytearray(w * h * 4)

	def tile(self, x: int, y: int, tile: bytes | None, pal, hf: bool = False, vf: bool = False) -> None:
		if tile is None:
			return
		for ty in range(8):
			sy = 7 - ty if vf else ty
			yy = y + ty
			if yy < 0 or yy >= self.h:
				continue
			for tx in range(8):
				sx = 7 - tx if hf else tx
				c = tile[sy * 8 + sx]
				if not c:
					continue
				xx = x + tx
				if 0 <= xx < self.w:
					o = (yy * self.w + xx) * 4
					self.px[o : o + 4] = bytes(pal[c])

	def rgba(self) -> bytes:
		return bytes(self.px)


def blank(w: int, h: int) -> bytes:
	return bytes(w * h * 4)


def piece_tiles(size: int):
	"""Yields (col, row, k) for a VDP sprite of the given size byte; tiles are column-major."""
	w = ((size >> 2) & 3) + 1
	h = (size & 3) + 1
	for c in range(w):
		for r in range(h):
			yield c, r, c * h + r, w, h


def draw_sprite(cv: Canvas, ox: int, oy: int, pieces, tile_at, palettes) -> None:
	"""pieces: [(y, size, attr, x)]. tile_at(index) -> 64-byte tile; palettes[line]. Later pieces go under earlier ones."""
	for y, size, attr, x in reversed(pieces):
		hf = bool(attr & 0x0800)
		vf = bool(attr & 0x1000)
		line = (attr >> 13) & 3
		base = attr & 0x7FF
		w = ((size >> 2) & 3) + 1
		h = (size & 3) + 1
		for c in range(w):
			for r in range(h):
				k = c * h + r
				dc = w - 1 - c if hf else c
				dr = h - 1 - r if vf else r
				cv.tile(ox + x + dc * 8, oy + y + dr * 8, tile_at(base + k), palettes[line], hf, vf)


def sprite_bbox(pieces) -> tuple[int, int, int, int]:
	x0 = y0 = 1 << 30
	x1 = y1 = -(1 << 30)
	for y, size, attr, x in pieces:
		w = (((size >> 2) & 3) + 1) * 8
		h = ((size & 3) + 1) * 8
		x0, y0, x1, y1 = min(x0, x), min(y0, y), max(x1, x + w), max(y1, y + h)
	return x0, y0, x1, y1


def draw_plane(cv: Canvas, ox: int, oy: int, words: list[int], width: int, tile_at, palettes) -> None:
	for i, wd in enumerate(words):
		cv.tile(ox + (i % width) * 8, oy + (i // width) * 8, tile_at(wd & 0x7FF), palettes[(wd >> 13) & 3], bool(wd & 0x800), bool(wd & 0x1000))


def write_png(path, w: int, h: int, rgba: bytes) -> None:
	if len(rgba) != w * h * 4:
		raise ValueError("rgba size mismatch")
	raw = bytearray()
	stride = w * 4
	for y in range(h):
		raw.append(0)
		raw += rgba[y * stride : (y + 1) * stride]

	def chunk(tag: bytes, body: bytes) -> bytes:
		return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF)

	png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
	png += chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b"")
	path = pathlib.Path(path)
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_bytes(png)


def _find_unique(rom: bytes, blob: bytes, what: str) -> int:
	a = rom.find(blob)
	if a < 0:
		raise ValueError(f"{what} not found in ROM")
	return a


# lory90's ps4disasm keeps the same binaries under other names than the retranslation's copy.
_LORY90_PATHS = (
	(r"field/characters/art/uncompressed/(.+) Sprites\.bin", r"graphics/characters/\1 Field Sprites.bin"),
	(r"battle/characters/art/uncompressed/(.+) Long Range\.bin", r"graphics/characters/\1 Long Range.bin"),
	(r"field/portrait art/nemesis/(.+)\.bin", r"graphics/portraits/\1 Nemesis.bin"),
)


def _art_addr(rom: bytes, disasm_dir: pathlib.Path, rel: str) -> int:
	path = pathlib.Path(disasm_dir) / rel
	if not path.exists():
		for pattern, repl in _LORY90_PATHS:
			if re.fullmatch(pattern, rel):
				path = pathlib.Path(disasm_dir) / re.sub(pattern, repl, rel)
				break
	return _find_unique(rom, path.read_bytes(), rel)


def _check(rom: bytes) -> None:
	if rom[FIELD_PARTY_PAL : FIELD_PARTY_PAL + 8] != bytes.fromhex("000000000AAA0666"):
		raise ValueError("field party palette not at $296300 (not the USA ROM?)")
	if rom[BATTLE_PARTY_PAL : BATTLE_PARTY_PAL + 6] != bytes.fromhex("00000AAA0666"):
		raise ValueError("battle party palette not at $76A4")
	if _w(rom, PORTRAIT_LAYOUT) != 0xC55C:
		raise ValueError("portrait layout not at $2A2B36")
	if _l(rom, VEHICLE_FIELD_ART) != 0x296320 or _l(rom, VEHICLE_BATTLE_ART) != 0x27AE00:
		raise ValueError("vehicle art tables not at $51AA6/$748A")


def _ms(ticks) -> list[int]:
	return [int(round(t * TICK_MS)) for t in ticks]


# ---------------------------------------------------------------- D. portraits
PORTRAIT_IDS = {
	1: "chaz", 2: "alys", 3: "hahn", 4: "rune", 5: "gryz", 6: "rika", 7: "demi", 8: "wren",
	9: "raja", 0xA: "kyra", 0xB: "seth", 0xC: "saya", 0xD: "holt", 0xE: "principal", 0xF: "dorin",
	0x10: "pana", 0x11: "hunters_guild_receptionist", 0x12: "baker", 0x13: "zio", 0x14: "juza",
	0x15: "gyuna", 0x16: "esper", 0x17: "esper", 0x18: "esper_chief", 0x19: "esper_chief",
	0x1A: "gumbious_priest", 0x1B: "gumbious_bishop", 0x1C: "lashiec", 0x1D: "xe_a_thoul",
	0x1E: "xe_a_thoul_2", 0x1F: "xe_a_thoul_2", 0x20: "fortune_teller", 0x21: "d_elm_lars",
	0x22: "alys_wounded", 0x23: "re_faze", 0x24: "missing_student", 0x25: "tallas",
	0x26: "dying_boy", 0x27: "sekreas",
}
PORTRAIT_COUNT = 0x28


def _portrait_table(rom: bytes, disasm_dir) -> int:
	chaz = _art_addr(rom, disasm_dir, "field/portrait art/nemesis/Chaz.bin")
	return _find_unique(rom, b"\0\0\0\0" + struct.pack(">I", chaz), "DialoguePortraitArtPtrs")


def portrait_index(rom: bytes, disasm_dir: pathlib.Path, dump_dir: pathlib.Path | None = None) -> dict:
	"""{dialogue portrait number (the CTRL_PORTRAIT argument): id}. Shopkeepers are shop-window only."""
	return dict(PORTRAIT_IDS)


def _render_portrait(rom: bytes, art: int) -> tuple[int, int, bytes]:
	tiles = tiles_nem(rom, art)
	pal = palette_line(rom_words(rom, FIELD_PARTY_PAL, 16))
	words = rom_words(rom, PORTRAIT_LAYOUT, 36)
	cv = Canvas(48, 48)
	for i, wd in enumerate(words):
		t = (wd & 0x7FF) - 0x55C
		cv.tile((i % 6) * 8, (i // 6) * 8, tiles[t] if 0 <= t < len(tiles) else None, pal, bool(wd & 0x800), bool(wd & 0x1000))
	return 48, 48, cv.rgba()


def portraits(rom: bytes, disasm_dir: pathlib.Path, dump_dir: pathlib.Path | None = None) -> dict:
	"""All 43 portrait arts: 36 from DialoguePortraitArtPtrs plus 7 shopkeepers (shop window).

	Drawn as the game does: 6x6 tiles from VRAM $55C, plane words $C55C.. (loc_2A2B36),
	palette line 2 = loc_296300 (the field party line; Pal_TitleCharPortraits is the title screen's).
	"""
	_check(rom)
	table = _portrait_table(rom, disasm_dir)
	out: dict = {}
	for n in range(1, PORTRAIT_COUNT):
		pid = PORTRAIT_IDS[n]
		if pid not in out:
			out[pid] = _render_portrait(rom, _l(rom, table + 4 * n))
	for k in range(1, 8):
		out[f"shopkeeper_{k}"] = _render_portrait(rom, _art_addr(rom, disasm_dir, f"field/portrait art/nemesis/Shopkeeper {k}.bin"))
	return out


# ---------------------------------------------------------------- field sprite mappings
def field_pieces(rom: bytes, a: int) -> list[tuple[int, int, int, int]]:
	"""Field mapping: byte count-1, byte (sort key), 6-byte pieces y,size,attr hi,attr lo,x,x-if-flipped."""
	n = rom[a] + 1
	out = []
	for k in range(n):
		p = a + 2 + 6 * k
		out.append((_sb(rom[p]), rom[p + 1], _w(rom, p + 2), _sb(rom[p + 4])))
	return out


def battle_pieces(rom: bytes, a: int) -> list[tuple[int, int, int, int]]:
	"""Battle object mapping (loc_368B4): byte count-1, then 6-byte pieces."""
	n = rom[a] + 1
	out = []
	for k in range(n):
		p = a + 1 + 6 * k
		out.append((_sb(rom[p]), rom[p + 1], _w(rom, p + 2), _sb(rom[p + 4])))
	return out


def anim_list(rom: bytes, a: int) -> tuple[list[int], list[int]]:
	"""FieldObj_Animate2 list: (mapping addresses, ticks each). Each frame lasts duration+1 ticks."""
	c = rom[a]
	if c & 0x80:
		n = c & 0x7F
		durs = [rom[a + 1 + k] + 1 for k in range(n)]
		base = a + (n + 2 if n % 2 == 0 else n + 1)
		return [_l(rom, base + 4 * k) for k in range(n)], durs
	return [_l(rom, a + 2 + 4 * k) for k in range(c)], [rom[a + 1] + 1] * c


FACINGS = ("south", "north", "east", "west")  # facing_dir 0, 4, 8, $C
# Each palette entry drawn as its index (line x 16 + color) in red, for sheets written as indexed PNGs.
INDEX_PALETTES = [[(0, 0, 0, 0)] + [(16 * line + i, 0, 0, 255) for i in range(1, 16)] for line in range(4)]


class FrameSet:
	"""Collects sprite frames (lists of pieces + tile source) and renders them on one shared canvas."""

	def __init__(self):
		self.items: list = []  # (pieces, tile_at, palettes, dx, dy)
		self.keys: dict = {}

	def add(self, key, pieces, tile_at, palettes, dx: int = 0, dy: int = 0) -> int:
		if key in self.keys:
			return self.keys[key]
		self.keys[key] = len(self.items)
		self.items.append((pieces, tile_at, palettes, dx, dy))
		return self.keys[key]

	def render(self, pad_to=None, palettes=None):
		"""Every frame on one canvas size; `palettes` in place of each frame's own (INDEX_PALETTES: the indexes)."""
		x0 = y0 = 1 << 30
		x1 = y1 = -(1 << 30)
		for pieces, _t, _p, dx, dy in self.items:
			if not pieces:
				continue
			a, b, c, d = sprite_bbox(pieces)
			x0, y0, x1, y1 = min(x0, a + dx), min(y0, b + dy), max(x1, c + dx), max(y1, d + dy)
		if pad_to:
			x0, y0, x1, y1 = min(x0, pad_to[0]), min(y0, pad_to[1]), max(x1, pad_to[2]), max(y1, pad_to[3])
		w, h = x1 - x0, y1 - y0
		frames = []
		for pieces, tile_at, pals, dx, dy in self.items:
			cv = Canvas(w, h)
			draw_sprite(cv, dx - x0, dy - y0, pieces, tile_at, palettes or pals)
			frames.append(cv.rgba())
		return w, h, frames, (x0, y0)


# ---------------------------------------------------------------- B. party field sprites
def _party_field_tables(rom: bytes, disasm_dir) -> tuple[list[int], list[int]]:
	arts = [_art_addr(rom, disasm_dir, f"field/characters/art/uncompressed/{n} Sprites.bin") for n in PARTY_FILE]
	tbl = _find_unique(rom, b"".join(struct.pack(">I", a) for a in arts), "CharFieldArtPtrs")
	maps = [_l(rom, tbl + 44 + 4 * i) for i in range(11)]  # CharSpriteMappingsPtrs follows
	return arts, maps


def _walk_set(rom: bytes, sprmaps: int, tile_at, pals, fs: FrameSet, key):
	"""SprMapsPtrs-style table (4 facing anim lists) -> walk dict and per-facing tick lists."""
	walk, ticks = {}, {}
	for f, name in enumerate(FACINGS):
		maps, durs = anim_list(rom, _l(rom, sprmaps + 4 * f))
		idx = [fs.add((key, m), field_pieces(rom, m), tile_at, pals) for m in maps]
		walk[name] = idx
		ticks[name] = durs
	return walk, ticks


def _cycle_to_walk(seq: list[int]) -> list[int]:
	"""[stand, w1, stand, w2] -> [stand, w1, w2]."""
	if len(seq) == 4 and seq[0] == seq[2]:
		return [seq[0], seq[1], seq[3]]
	return seq


def _party_field(rom: bytes, disasm_dir) -> dict:
	arts, maps = _party_field_tables(rom, disasm_dir)
	pal = palette_line(rom_words(rom, FIELD_PARTY_PAL, 16))
	pals = [pal] * 4
	out = {}
	for i, pid in enumerate(PARTY):
		tiles = tiles_4bpp(rom[arts[i] : arts[i] + 72 * 32])
		fs = FrameSet()
		walk, ticks = _walk_set(rom, maps[i], lambda t, tiles=tiles: tiles[t] if t < len(tiles) else None, pals, fs, pid)
		w, h, frames, _o = fs.render()
		out[pid] = {
			"width": w, "height": h, "frames": frames,
			"walk": {k: _cycle_to_walk(v) for k, v in walk.items()},
			"cycle": walk,
			"ms": {k: _ms(v) for k, v in ticks.items()},
			"notes": (
				f"Art_{PARTY_FILE[i]}Field ${arts[i]:06X} (uncompressed, 9 frames of 2x4 tiles), "
				f"SprMapsPtrs_{PARTY_FILE[i]} ${maps[i]:06X}, palette line 2 loc_296300. "
				"East is the west art with the h-flip bit (Mappings_CharIdleRight). "
				"cycle = the original 4-step loop (stand, walk1, stand, walk2)."
			),
		}
	return out


# ---------------------------------------------------------------- A. party battle figures
# PLC_<Name>BattleLongRange: word art bytes, long art, then Enigma map pointers ("GUN" = a second
# art pointer: Demi/Wren DMA it over their own art before the gun maps).
BATTLE_PLC_LAYOUT = {
	"chaz": ["idle", "cast"],
	"alys": ["idle", "cast", "slasher", "throw_slasher", "two_slashers", "throw_two_slashers"],
	"hahn": ["idle", "cast", "arms_raised"],
	"rune": ["idle", "cast", "charge_magic"],
	"gryz": ["idle", "cast", "arms_raised"],
	"rika": ["idle", "cast"],
	"demi": ["idle", "cast", "charge", "GUN", "load_gun", "fire_gun"],
	"wren": ["idle", "cast", "charge", "GUN", "load_gun", "fire_gun"],
	"raja": ["idle", "cast", "arms_raised", "arms_raised_2"],
	"kyra": ["idle", "cast", "slasher", "throw_slasher", "two_slashers", "throw_two_slashers", "charge_magic", "cast_2"],
	"seth": ["idle", "cast"],
}
# AttackMappings_<Name> (close-range battle object $1C/$20): first entry of each 3-long table
# (one weapon in the right hand, one weapon in the left hand, two weapons).
CLOSE_RANGE_FIRST = {
	"chaz": (0x25F74E, ("sword", "one_knife", "two_knives")),
	"hahn": (0x25F8BA, ("one_knife", "one_knife", "two_knives")),
	"rune": (0x25F960, ("rod", "rod", "rod")),
	"gryz": (0x25FA1E, ("axe", "one_knife", "two_knives")),
	"rika": (0x25FBE2, ("one_claw", "one_claw", "two_claws")),
	"raja": (0x25FCE8, ("rod", "rod", "rod")),
	"seth": (0x25FD50, ("one_knife", "one_knife", "two_knives")),
}
FIGURE_TOP = 120  # plane A row 15 ($FFFF8780)
CLOSE_RANGE_ORIGIN = (24 + 0x12, 0x101 - 0x80 - FIGURE_TOP)  # sprite origin vs the 48x48 figure box (target above the figure)


def _close_range_frames(rom: bytes, table: int) -> tuple[list[int], list[int]]:
	"""Mappings_* list: word count, then (byte, byte ticks, word offset from base+4). Frame = long art + pieces."""
	n = _w(rom, table)
	frames, ticks = [], []
	for k in range(n):
		ticks.append(rom[table + 3 + 4 * k])
		frames.append(table + 4 + _sw(_w(rom, table + 4 + 4 * k)))
	return frames, ticks


def _sw(v: int) -> int:
	return v - 0x10000 if v & 0x8000 else v


def _party_back(rom: bytes, disasm_dir) -> dict:
	pal = palette_line([0] + rom_words(rom, BATTLE_PARTY_PAL, 15))
	pals = [pal] * 4
	out = {}
	for i, pid in enumerate(PARTY):
		art = _art_addr(rom, disasm_dir, f"battle/characters/art/uncompressed/{PARTY_FILE[i]} Long Range.bin")
		plc = _find_unique(rom, struct.pack(">I", art), f"PLC_{PARTY_FILE[i]}BattleLongRange") - 2
		nbytes = _w(rom, plc)
		base_tiles = tiles_4bpp(rom[art : art + nbytes])
		tiles = base_tiles
		maps: dict[str, tuple[list[int], int, list[bytes]]] = {}
		p = plc + 6
		for name in BATTLE_PLC_LAYOUT[pid]:
			a = _l(rom, p)
			p += 4
			if name == "GUN":
				tiles = tiles_4bpp(rom[a : a + nbytes])
				continue
			words = eni_decompress(rom, a, 0xE000)
			maps[name] = (words, 7 if len(words) == 42 else 6, tiles, a)

		# Every frame: list of draw ops on one canvas. Plane maps sit at (0,0) of the figure box.
		ops: list = []  # (kind, data)
		keys: dict = {}

		def add(key, op):
			if key not in keys:
				keys[key] = len(ops)
				ops.append(op)
			return keys[key]

		def plane(name, flash=False, hflip=False):
			words, w, t, _a = maps[name]
			if hflip:  # loc_9060: left-hand-only slasher throw mirrors the map
				rows = [words[r * w : (r + 1) * w] for r in range(len(words) // w)]
				words = [x ^ 0x800 for r in rows for x in reversed(r)]
			return add((name, flash, hflip), ("plane", words, w, t, flash))

		poses: dict[str, list[int]] = {}
		ms: dict[str, list[int]] = {}
		idle = plane("idle")
		flash = plane("idle", flash=True)
		empty = add("blank", ("blank",))
		poses["idle"] = [idle]
		poses["cast"] = [plane("cast")]
		poses["item"] = [plane("cast")]
		poses["defend"] = [idle]
		poses["hurt"] = [flash, idle] * 4
		ms["hurt"] = _ms([2] * 8)
		poses["defeat"] = [idle, empty] * 8 + [empty]
		ms["defeat"] = _ms([2] * 16 + [1])
		extra = [n for n in maps if n not in ("idle", "cast")]
		notes = [
			f"Art_{PARTY_FILE[i]}BattleLongRange ${art:06X} (${nbytes:X} bytes, uncompressed), PLC ${plc:06X}.",
			"Plane A figure, 6x6 tiles, palette line 3 = loc_76A4 (shared by the whole party).",
			"defend = idle (Character_Defend redraws the idle map); item = cast map (Character_DoItem);",
			"hurt = idle flashing with every pixel set to color 15 (loc_27DD38 copy), 2 ticks each;",
			"defeat = Character_Dead: idle/blank every 2 ticks for $20 ticks, then the figure is erased.",
		]
		if pid in CLOSE_RANGE_FIRST:
			first, names = CLOSE_RANGE_FIRST[pid]
			tbl = _find_unique(rom, struct.pack(">I", first), f"AttackMappings_{PARTY_FILE[i]}")
			for k, vname in enumerate(names):
				key = f"attack_{vname}" if k < 2 else f"attack_{vname}"
				if key in poses:
					continue
				seq, tk = [], []
				fr, ticks = _close_range_frames(rom, _l(rom, tbl + 4 * k))
				for f, t in zip(fr, ticks):
					ftiles = tiles_4bpp(rom[_l(rom, f) : _l(rom, f) + 0x480])
					pieces = [(y, s, a | 0x6000, x) for y, s, a, x in battle_pieces(rom, f + 4)]
					seq.append(add(("cr", f), ("sprite", pieces, ftiles)))
					tk.append(t)
				poses[key] = seq
				ms[key] = _ms(tk)
			poses["attack"] = poses[f"attack_{names[0]}"]
			ms["attack"] = ms[f"attack_{names[0]}"]
			notes.append(
				f"attack = close-range battle object frames (AttackMappings table ${tbl:06X}); each frame DMAs "
				"$480 bytes of its own art over the figure's tiles and is drawn as sprites at the target's "
				"x+$12, y=$101 (here placed as if the target stood straight above the figure)."
			)
		elif pid in ("alys", "kyra"):
			poses["attack"] = [plane("slasher"), plane("throw_slasher")]
			ms["attack"] = _ms([31, 30])
			poses["attack_two_slashers"] = [plane("two_slashers"), plane("throw_two_slashers")]
			ms["attack_two_slashers"] = _ms([31, 30])
			poses["attack_left_slasher"] = [plane("slasher", hflip=True), plane("throw_slasher", hflip=True)]
			ms["attack_left_slasher"] = _ms([31, 30])
			notes.append("attack = slasher plane maps (CharAttack_AlysKyra: hold $1F ticks, then throw; the slasher flies as a separate object).")
		else:
			poses["attack"] = [plane("load_gun"), plane("fire_gun")]
			ms["attack"] = _ms([31, 30])
			notes.append("attack = gun maps over the gun art (Art_*BattleGun replaces the figure art; the figure moves under the target).")
		for n in extra:
			if n not in poses:
				poses[n] = [plane(n)]

		# Render all ops on one canvas covering the figure box and every sprite frame.
		x0, y0, x1, y1 = 0, 0, 48, 48
		for op in ops:
			if op[0] == "plane":
				x1 = max(x1, op[2] * 8)
			elif op[0] == "sprite":
				a, b, c, d = sprite_bbox(op[1])
				ox, oy = CLOSE_RANGE_ORIGIN
				x0, y0, x1, y1 = min(x0, a + ox), min(y0, b + oy), max(x1, c + ox), max(y1, d + oy)
		w, h = x1 - x0, y1 - y0
		frames = []
		for op in ops:
			cv = Canvas(w, h)
			if op[0] == "plane":
				_k, words, pw, t, fl = op
				if fl:
					t = [bytes(15 if c else 0 for c in tl) for tl in t]
				draw_plane(cv, -x0, -y0, words, pw, lambda n, t=t: t[n] if n < len(t) else None, pals)
			elif op[0] == "sprite":
				ftiles = op[2]
				draw_sprite(cv, CLOSE_RANGE_ORIGIN[0] - x0, CLOSE_RANGE_ORIGIN[1] - y0, op[1], lambda n, t=ftiles: t[n] if n < len(t) else None, pals)
			frames.append(cv.rgba())
		out[pid] = {
			"width": w, "height": h, "frames": frames, "poses": poses, "ms": ms,
			"anchor": (24 - x0, 48 - y0),
			"figure_box": (-x0, -y0, 48, 48),
			"notes": " ".join(notes) + f" anchor = bottom-center of the 48x48 idle box (on screen: x = fighter x-$80, y = {FIGURE_TOP + 48}).",
		}
	return out


# ---------------------------------------------------------------- E. vehicles
VEHICLES = ("land_rover", "ice_digger", "hydrofoil")  # VehicleID 1, 2, 3
# Character_Init aboard loads a palette object of type Vehicle_Index + $27 on line 3 ($60): its Battle_PaletteObjsOffs
# routine (loc_362BC, loc_36386, loc_363FA) cycles the cockpit's lights through PaletteObj_Update.
COCKPIT_PAL_OBJ = 0x27


def cockpit_cycle(disasm_dir) -> dict[int, dict]:
	"""Per VehicleID, the cockpit's palette cycle: {"slots": colour indexes of line 3, "frames": per frame the CRAM words
	of those slots, "ticks": frames each lasts}. PaletteObj_Update holds a frame for the data's first byte's frames,
	steps through its second byte's frames, and writes the data's word count of slots (the routine's $C table, byte
	offsets into the line) from the words after it, a slot's frames together."""
	lines = (pathlib.Path(disasm_dir) / "ps4.asm").read_text(errors="replace").splitlines()
	labels = {m.group(1): i for i, ln in enumerate(lines) if (m := re.match(r"^(\w+):", ln))}

	def values(label: str) -> list[int]:
		out = []
		for ln in lines[labels[label] + 1:]:
			code = ln.split(";")[0].strip()
			if not code or code == "even":
				continue
			m = re.match(r"dc\.([bw])\s+(.*)", code)
			if not m:
				break
			out += [(m.group(1), int(v.strip().lstrip("$"), 16)) for v in m.group(2).split(",")]
		return out

	table = [re.search(r"(\w+)-Battle_PaletteObjsOffs", ln).group(1) for ln in lines[labels["Battle_PaletteObjsOffs"] + 1:]
		if "-Battle_PaletteObjsOffs" in ln]
	out = {}
	for vehicle in range(1, len(VEHICLES) + 1):
		routine = table[COCKPIT_PAL_OBJ + vehicle - 1]
		body = lines[labels[routine] + 1:labels[routine] + 12]
		offsets = next(re.search(r"#(\w+), \$C\(a4\)", ln).group(1) for ln in body if "$C(a4)" in ln)
		data = next(re.search(r"#(\w+), \$8\(a4\)", ln).group(1) for ln in body if "$8(a4)" in ln)
		words = [v for _, v in values(data)]
		ticks, count, slots = words[0], words[1], words[2]
		cycle = words[3:3 + slots * count]
		offs = [v for _, v in values(offsets)][:slots]
		out[vehicle] = {"slots": [o // 2 for o in offs], "ticks": ticks,
			"frames": [[cycle[k * count + f] for k in range(slots)] for f in range(count)]}
	return out


def _crop(w: int, h: int, px: bytes) -> tuple[int, int, int, int]:
	x0, y0, x1, y1 = w, h, 0, 0
	for y in range(h):
		for x in range(w):
			if px[(y * w + x) * 4 + 3]:
				x0, y0, x1, y1 = min(x0, x), min(y0, y), max(x1, x + 1), max(y1, y + 1)
	return x0, y0, x1, y1


def _sub(w: int, px: bytes, box) -> bytes:
	x0, y0, x1, y1 = box
	return b"".join(px[(y * w + x0) * 4 : (y * w + x1) * 4] for y in range(y0, y1))


def vehicles(rom: bytes, disasm_dir: pathlib.Path, dump_dir: pathlib.Path | None = None) -> dict:
	"""Field frames per facing (FieldObj_LandRover/IceDigger/Hydrofoil) and the battle figure.

	Field: Nemesis art decoded to RAM_Start (loc_51AA6), DMA-mode sprite mappings SprMapsPtrs_<Vehicle>,
	palette line 3 replaced by loc_29754E/56E/58E while driving. Battle: loc_740E decodes the
	Nemesis art to tile $19F and an Enigma map ($E19F, palette line 3 = loc_76A4 + 30*vehicle)
	into a 40x13-cell plane A block at row 15.
	"""
	_check(rom)
	_arts, maps = _party_field_tables(rom, disasm_dir)
	cycles = cockpit_cycle(disasm_dir)
	out = {}
	for v, vid in enumerate(VEHICLES):
		sprmaps = maps[0] + 16 * (11 + v)
		art = _l(rom, VEHICLE_FIELD_ART + 4 * v)
		tiles = tiles_nem(rom, art)
		pal = palette_line(rom_words(rom, VEHICLE_FIELD_PAL[v], 16))
		fs = FrameSet()
		facings, ticks = _walk_set(rom, sprmaps, lambda t, tiles=tiles: tiles[t] if t < len(tiles) else None, [pal] * 4, fs, vid)
		w, h, frames, _o = fs.render()

		# battle figure
		b_art = _l(rom, VEHICLE_BATTLE_ART + 8 * v)
		b_map = _l(rom, VEHICLE_BATTLE_ART + 8 * v + 4)
		btiles = tiles_nem(rom, b_art)
		bpal = palette_line([0] + rom_words(rom, BATTLE_PARTY_PAL + 30 * (v + 1), 15))
		words = eni_decompress(rom, b_map, 0xE19F)
		cv = Canvas(320, (len(words) + 39) // 40 * 8)

		def bt(n, t=btiles):
			n -= 0x19F
			return t[n] if 0 <= n < len(t) else None

		draw_plane(cv, 0, 0, words, 40, bt, [bpal] * 4)
		box = _crop(cv.w, cv.h, cv.px)
		bw, bh = box[2] - box[0], box[3] - box[1]
		# the lights' palette cycle, a frame of the picture per step, drawn on the same box
		cycle = cycles[v + 1]
		lit = []
		for step in cycle["frames"]:
			pal = list(bpal)
			for slot, word in zip(cycle["slots"], step):
				pal[slot] = cram_rgba(word)
			lcv = Canvas(cv.w, cv.h)
			draw_plane(lcv, 0, 0, words, 40, bt, [pal] * 4)
			lit.append(_sub(lcv.w, lcv.px, box))
		back = {
			"width": bw, "height": bh, "frames": [_sub(cv.w, cv.px, box)],
			"cycle": {"frames": lit, "ticks": cycle["ticks"]},
			"poses": {p: [0] for p in ("idle", "attack", "cast", "item", "defend", "hurt", "defeat")},
			"screen_pos": (box[0], FIGURE_TOP + box[1]),
			"notes": (
				f"loc_748A art ${b_art:06X} map ${b_map:06X}; one static plane A image (cropped; screen_pos = top-left "
				"on the 320-wide battle screen). The vehicle has no pose maps: attacks are battle objects "
				"$644/$648/$64C (BattleObj_*Atk) drawn over it, damage is a palette object ($27+vehicle). "
				"All poses point at the static frame."
			),
		}
		out[vid] = {
			"width": w, "height": h, "frames": frames,
			"facings": facings,
			"ms": _ms(ticks["south"])[0],
			"back": back,
			"notes": (
				f"Field art Nemesis ${art:06X}, SprMapsPtrs ${sprmaps:06X}, palette ${VEHICLE_FIELD_PAL[v]:06X}. "
				"facings: [idle, moving] for Land Rover / Ice Digger (2 frames, 5 ticks each), one frame for the Hydrofoil. "
				"East/west frames are 40 px wide (two pieces); all frames share one canvas."
			),
		}
	return out


# ---------------------------------------------------------------- C. map objects, actors, townspeople
STD_WALK_ADULT = 0x4A504  # loc_4A504: 4 facings of [stand, walk1, stand, walk2], 2x4-tile frames, 9-frame art
STD_WALK_CHILD = 0x4A514  # loc_4A514: same with 2x3-tile frames (54-tile art)


class FieldCtx:
	"""Parsed map objects, sprite art uploads and field object routine inits (cached per ROM)."""

	def __init__(self, rom: bytes, disasm_dir):
		import map_parse  # psiv-dump

		self.rom = rom
		self.mp = map_parse
		i = rom.find(FIELD_OBJ_JMPTBL_REF)
		if i < 0:
			raise ValueError("FieldObjectsJmpTbl reference not found")
		self.jt = _l(rom, i + 6)
		self.names = self._routine_names(disasm_dir)
		self.inits: dict[int, dict] = {}
		for rid in range(0, 0x378, 4):
			try:
				self.inits[rid] = self._init(rid)
			except Exception:
				self.inits[rid] = {}
		self.xs = sorted({v[8] for v in self.inits.values() if 8 in v})
		self.tbl_lens = self._table_lens(disasm_dir)
		self.nem: dict[int, list[bytes]] = {}
		self.maps: dict[int, tuple] = {}
		for mid in range(map_parse.MAP_PTR_COUNT):
			try:
				pm = map_parse.parse_map(rom, mid)
			except Exception:
				continue
			self.maps[mid] = (pm, self._uploads(mid), palette_line(rom_words(rom, pm.palette_rom + 64, 16)))

	@staticmethod
	def _routine_names(disasm_dir) -> dict[int, str]:
		text = (pathlib.Path(disasm_dir) / "ps4.asm").read_text(encoding="latin-1")
		start = text.index("FieldObjectsJmpTbl:")
		out = {}
		for k, m in enumerate(re.finditer(r"bra\.w\t(\w+)", text[start : start + 20000])):
			if k * 4 > 0x374:
				break
			out[k * 4] = m.group(1)
		return out

	@staticmethod
	def _table_lens(disasm_dir) -> dict[int, int]:
		"""loc_XXXXXX labels (retail addresses) followed by dc.l loc_ lines: pointer table lengths."""
		out = {}
		cur, n = None, 0
		for line in (pathlib.Path(disasm_dir) / "ps4.asm").read_text(encoding="latin-1").splitlines():
			m = re.match(r"^loc_([0-9A-F]{5,6}):", line)
			if m:
				if cur is not None and n:
					out[cur] = n
				cur, n = int(m.group(1), 16), 0
				continue
			if cur is not None and re.match(r"^\s+dc\.l\s+loc_[0-9A-F]+\s*(;.*)?$", line):
				n += 1
			elif line.strip() and not line.strip().startswith(";"):
				if n:
					out[cur] = n
				cur, n = None, 0
		return out

	def routine(self, rid: int) -> int:
		a = self.jt + rid
		if _w(self.rom, a) != 0x6000:
			raise ValueError(f"FieldObjectsJmpTbl entry {rid:X} is not bra.w")
		return a + 2 + _sw(_w(self.rom, a + 2))

	def _init(self, rid: int) -> dict:
		"""Immediate stores in the routine's init block: move.l #,$8/$C/$18(a4), move.b #,$13(a4), move.w #,$16(a4)."""
		rom = self.rom
		p = self.routine(rid)
		info: dict = {}
		for _ in range(60):
			op = _w(rom, p)
			if op == 0x297C:
				info.setdefault(_w(rom, p + 6), _l(rom, p + 2))
				p += 8
			elif op == 0x197C:
				info.setdefault("b%X" % _w(rom, p + 4), rom[p + 3])
				p += 6
			elif op == 0x397C:
				info.setdefault("w%X" % _w(rom, p + 4), _w(rom, p + 2))
				p += 6
			elif op == 0x4E75:
				break
			else:
				p += 2
		return info

	def _uploads(self, mid: int) -> list[tuple[int, int]]:
		"""Map header list 2 (loc_51A1A): (VRAM tile, Nemesis art) sprite uploads; $FFFE entries go to RAM."""
		rom = self.rom
		pos = self.mp.map_ptr(rom, mid) + 2
		while _w(rom, pos) < 0x8000:
			pos += 6
		pos += 2
		out = []
		while True:
			w = _w(rom, pos)
			if w == 0xFFFE:
				pos += 8
				continue
			if w >= 0x8000:
				break
			out.append((w, _l(rom, pos + 2)))
			pos += 6
		return out

	def tiles(self, art: int) -> list[bytes]:
		if art not in self.nem:
			self.nem[art] = tiles_nem(self.rom, art)
		return self.nem[art]

	def vram(self, uploads) -> dict[int, bytes]:
		v = {}
		for t, a in uploads:
			for i, tl in enumerate(self.tiles(a)):
				v[t + i] = tl
		return v

	def table_len(self, x: int) -> int:
		if x in self.tbl_lens:
			return self.tbl_lens[x]
		nxt = [a for a in self.xs if a > x]
		return max(1, min(4, (nxt[0] - x) // 4)) if nxt else 4

	def art_of(self, mid: int, obj) -> int | None:
		return dict(self.maps[mid][1]).get(obj.sub_id)


_CTX: dict = {}


def _ctx(rom: bytes, disasm_dir) -> FieldCtx:
	key = (id(rom), len(rom))
	if key not in _CTX:
		_CTX.clear()
		_CTX[key] = FieldCtx(rom, disasm_dir)
	return _CTX[key]


def _render_anims(ctx: FieldCtx, x: int, tile_base: int, vram: dict, pal_byte: int, pals, facings=None, nfac=None, keep_facing=None):
	"""Renders every frame of mapping table x. Returns (w, h, frames, {facing: (seq, ticks)})."""
	rom = ctx.rom
	fs = FrameSet()
	seqs = {}
	n = nfac or ctx.table_len(x)
	for f in range(n):
		maps, durs = anim_list(rom, _l(rom, x + 4 * f))
		pieces = []
		for m in maps:
			pcs = [(y, s, ((a + tile_base) & 0x7FF) | (a & 0xF800) | (pal_byte << 8), xx) for y, s, a, xx in field_pieces(rom, m)]
			pieces.append((m, pcs))
		if keep_facing is not None:
			# A facing whose frames need tiles the object's art does not have is never shown in the game.
			complete = all(vram.get((a & 0x7FF) + k) is not None for _m, pcs in pieces for _y, s, a, _x in pcs for k in range((((s >> 2) & 3) + 1) * ((s & 3) + 1)))
			if not complete and f != keep_facing:
				continue
		seq = [fs.add(m, pcs, lambda t: vram.get(t), pals) for m, pcs in pieces]
		seqs[FACINGS[f] if n == 4 else f"a{f}"] = (seq, durs)
	w, h, frames, _o = fs.render()
	return w, h, frames, seqs


def _entry_from(w, h, frames, seqs, notes, walk_ok=True) -> dict:
	e = {"width": w, "height": h, "frames": frames, "notes": notes}
	if walk_ok and len(seqs) == 4 and all(len(s[0]) == 4 and s[0][0] == s[0][2] for s in seqs.values()):
		e["walk"] = {k: _cycle_to_walk(v[0]) for k, v in seqs.items()}
		e["cycle"] = {k: v[0] for k, v in seqs.items()}
		e["ms"] = {k: _ms(v[1]) for k, v in seqs.items()}
	else:
		if all(k in seqs for k in FACINGS):
			e["walk"] = {k: v[0][:1] * 3 for k, v in seqs.items()}
		else:
			first = next(iter(seqs.values()))[0][:1] * 3
			e["walk"] = {k: first for k in FACINGS}
		e["poses"] = {"anim": {k: v[0] for k, v in seqs.items()}}
		e["ms"] = {k: _ms(v[1]) for k, v in seqs.items()}
	return e


def _merge_pose(entry: dict, name: str, other: dict) -> None:
	"""Adds another object's frames to an entry as a pose (frames re-rendered on the larger canvas)."""
	W, H = max(entry["width"], other["width"]), max(entry["height"], other["height"])

	def pad(px, w, h):
		cv = bytearray(W * H * 4)
		ox, oy = (W - w) // 2, H - h  # keep feet on the bottom line, centered
		for y in range(h):
			cv[((y + oy) * W + ox) * 4 : ((y + oy) * W + ox + w) * 4] = px[y * w * 4 : (y + 1) * w * 4]
		return bytes(cv)

	entry["frames"] = [pad(f, entry["width"], entry["height"]) for f in entry["frames"]]
	base = len(entry["frames"])
	entry["frames"] += [pad(f, other["width"], other["height"]) for f in other["frames"]]
	entry["width"], entry["height"] = W, H
	src = other.get("poses", {}).get("anim") or other.get("cycle") or {}
	entry.setdefault("poses", {})[name] = {k: [base + i for i in v] for k, v in src.items()}


# (id, source): ("map", map_id, routine id, art) uses that map object; ("event", art, tile, routine id).
ACTORS = {
	"alys_wounded": ("map", 0x3F, 0x298, 0x13B51C),
	"d_elm_lars": ("map", 0xC3, 0x274, 0x179070),
	"dorin": ("map", 0x43, 0x38, 0x1408EE),
	"dying_boy": ("map", 0xE7, 0x314, 0x1817E4),
	"esper": ("map", 0x16D, 0x104, 0x19E726),
	"esper_chief": ("map", 0x16E, 0x12C, 0x1B7970),
	"fortune_teller": ("map", 0x66, None, 0x13AF00),
	"gumbious_bishop": ("map", 0x165, 0x134, 0x1B26B0),
	"gumbious_priest": ("map", 0x165, 0x38, 0x1A5F38),
	"gyuna": ("map", 0x14A, 0x108, 0x1A9602),
	"holt": ("map", 0x14, 0x38, 0x1289FA),
	"hunters_guild_receptionist": ("map", 0x57, 0x108, 0x148BAE),
	"lashiec": ("event", 0x1D7710, 0x371, 0x33C),  # Event_LashiecAppearance
	"missing_student": ("map", 0x71, 0x324, 0x153B0E),
	"pana": ("map", 0x43, 0x134, 0x140D4A),
	"principal": ("map", 0x14, 0x38, 0x1285E8),
	"re_faze": ("map_tile", 0xFE, 0x2C0, 0x260),  # Event_ReFaze spawns $2C0; art at $260 of map $FE
	"saya": ("map", 0x3A, 0x104, 0x139FF8),
	"sekreas": ("map", 0xE9, 0x3C, 0x120D8C),
	"tallas": ("map", 0x78, 0x44, 0x133F0C),
	"xe_a_thoul": ("map", 0x173, 0x29C, 0x1B1D06),
	"zio": ("event", 0x1D4E86, 0x347, 0x1E8),  # Event_ZioNurvus
}
ACTOR_EXTRA = {  # extra poses: (pose, source)
	"dorin": [("chair", ("map", 0x43, 0x1B0, 0x140ECE))],
	"holt": [("petrified", ("map", 0x2C, 0x18C, 0x1289FA))],
}
ACTOR_NOTES = {
	"alys_wounded": "Alys lying in bed (FieldObj_NPCAlysInBed); no walk frames exist.",
	"dying_boy": "Patient in bed (loc_4BE38 'patient 2' in the house with the dying boy, Event_DyingBoy).",
	"gyuna": "Fixed-position NPC (FieldObj_NPCType32) whose dialogue runs Event_Gyuna (portrait $15).",
	"missing_student": "The student in bed (FieldObj_StudentInBed). The walking student uses a shared townsperson art.",
	"sekreas": "Uses a shared townsperson art (npc_man_brown_jacket); identified by its dialogue portrait $27.",
	"esper": "Shared by all Esper objects (also npc_esper_red for the guards).",
	"re_faze": "Event_ReFaze spawns object $2C0 with art tile $260 of map $FE.",
	"xe_a_thoul": "FieldObj_XeAThoulAirCastle (appearing animation, then standing).",
	"zio": "Event_ZioNurvus: art loc_1D4E86 at tile $347, palette line 2.",
	"lashiec": "Event_LashiecAppearance: art loc_1D7710 at tile $371, palette line 2.",
	"pana": "FieldObj_Pana (also used for the Gumbious bishop).",
}

# Townsperson kinds: art -> kind. Walk frames use loc_4A504 (72-tile art) or loc_4A514 (54-tile art).
NPC_KINDS = {
	0x120458: "man_red_coat", 0x12096C: "man_green_shirt", 0x120D8C: "man_brown_jacket",
	0x12118A: "woman_orange", 0x121600: "woman_blonde", 0x121A40: "student_blond",
	0x121EAC: "man_blue_shirt", 0x126C20: "old_man_scholar", 0x127FB6: "old_man_grey",
	0x12DBC4: "woman_green_hair", 0x12F614: "woman_black_hair", 0x12FC30: "child_boy",
	0x131B9A: "old_man_cane", 0x134278: "old_man_beard", 0x1349C6: "man_bald",
	0x134FF4: "child_straw_hat", 0x13A442: "child_girl", 0x13C4A0: "motavian",
	0x13C9BA: "motavian_blue", 0x13CE54: "motavian_child", 0x1472BE: "man_bandana",
	0x1477AA: "man_desert_robe", 0x14901E: "woman_red_bow", 0x14AB5E: "guard",
	0x14DEDA: "zio_believer", 0x14E2FA: "zio_believer_green", 0x192790: "man_hooded",
	0x192C2C: "woman_red_hair", 0x199CC0: "dezorian", 0x19A1CA: "dezorian_brown",
	0x19A684: "dezorian_basket", 0x19CD74: "dezorian_green", 0x19D1EE: "dezorian_child",
	0x19EBE0: "esper_red", 0x1AB8EE: "dezorian_priest", 0x1B57FC: "esper_woman_red",
	0x1B5CAA: "esper_woman_blond", 0x1B6180: "esper_green", 0x1B6D22: "esper_turban",
}


def _find_obj(ctx: FieldCtx, mid: int, rid, art=None, tile=None):
	pm, ups, pal = ctx.maps[mid]
	for k, o in enumerate(pm.objects):
		if rid is not None and o.type_id != rid:
			continue
		if art is not None and ctx.art_of(mid, o) != art:
			continue
		return k, o
	if tile is not None:
		return None, None
	raise ValueError(f"object rt {rid} art {art} not on map {mid:X}")


def _render_source(ctx: FieldCtx, src, walk_ok=True) -> tuple[dict, str]:
	party_pal = palette_line(rom_words(ctx.rom, FIELD_PARTY_PAL, 16))
	if src[0] == "event":
		_k, art, tile, rid = src
		vram = {tile + i: t for i, t in enumerate(ctx.tiles(art))}
		info = ctx.inits[rid]
		pals = [party_pal, party_pal, party_pal, party_pal]
		w, h, frames, seqs = _render_anims(ctx, info[8], tile, vram, info.get("b13", 0x60), pals)
		return _entry_from(w, h, frames, seqs, "", walk_ok), f"art ${art:06X} at tile ${tile:X}, {ctx.names.get(rid)} mappings ${info[8]:06X}"
	if src[0] == "map_tile":
		_k, mid, rid, tile = src
		pm, ups, pal = ctx.maps[mid]
		info = ctx.inits[rid]
		tile = info.get("w16", tile)
		vram = {tile + i: t for i, t in enumerate(ctx.tiles(dict(ups)[tile]))}
		pals = [pal, pal, party_pal, pal]
		w, h, frames, seqs = _render_anims(ctx, info[8], tile, vram, info.get("b13", 0x60), pals)
		return _entry_from(w, h, frames, seqs, "", walk_ok), f"map ${mid:X} tile ${tile:X} (art ${dict(ups).get(tile, 0):06X}), {ctx.names.get(rid)} mappings ${info[8]:06X}"
	_k, mid, rid, art = src
	k, o = _find_obj(ctx, mid, rid, art)
	pm, ups, pal = ctx.maps[mid]
	info = ctx.inits.get(o.type_id, {})
	x = info.get(8, STD_WALK_ADULT)
	tile = info.get("w16", o.sub_id)
	pals = [pal, pal, party_pal, pal]
	vram = {tile + i: t for i, t in enumerate(ctx.tiles(art))}
	w, h, frames, seqs = _render_anims(ctx, x, tile, vram, info.get("b13", 0x60), pals, keep_facing=o.facing // 4 if ctx.table_len(x) == 4 else None)
	return _entry_from(w, h, frames, seqs, "", walk_ok), (
		f"map ${mid:X} object {k} ({ctx.names.get(o.type_id)}), art Nemesis ${art:06X} at tile ${tile:X}, mappings ${x:06X}"
	)


def _kind_palette(ctx: FieldCtx, art: int):
	from collections import Counter

	c = Counter()
	first = {}
	for mid, (pm, ups, pal) in ctx.maps.items():
		d = dict(ups)
		for o in pm.objects:
			if d.get(o.sub_id) == art:
				key = tuple(pal)
				c[key] += 1
				first.setdefault(key, mid)
	key = c.most_common(1)[0][0]
	return list(key), first[key], len(c)


def _npc_kinds(ctx: FieldCtx) -> dict:
	out = {}
	for art, kind in NPC_KINDS.items():
		pal, mid, npal = _kind_palette(ctx, art)
		n = len(ctx.tiles(art))
		x = STD_WALK_ADULT if n >= 72 else STD_WALK_CHILD
		vram = {i: t for i, t in enumerate(ctx.tiles(art))}
		w, h, frames, seqs = _render_anims(ctx, x, 0, vram, 0x60, [pal] * 4)
		e = _entry_from(w, h, frames, seqs, "")
		e["notes"] = (
			f"Nemesis ${art:06X} ({n} tiles) drawn with loc_{x:X}; palette line 3 of map ${mid:X}"
			+ (f" (used with {npal} different map palettes; the most common one)" if npal > 1 else "")
		)
		e["art"] = art
		out["npc_" + kind] = e
	return out


def field_sprites(rom: bytes, disasm_dir: pathlib.Path, dump_dir: pathlib.Path | None = None) -> dict:
	"""Party, named script actors and townsperson kinds ("npc_<kind>") as field frames.

	walk[facing] = [stand, walk1, walk2]; cycle[facing] is the original 4-step loop; ms[facing] the
	per-frame times. Objects without a walk cycle put their animation in poses["anim"][facing]
	(walk then repeats the first frame).
	"""
	_check(rom)
	out = _party_field(rom, disasm_dir)
	ctx = _ctx(rom, disasm_dir)
	for aid, src in ACTORS.items():
		e, how = _render_source(ctx, src)
		for pose, s2 in ACTOR_EXTRA.get(aid, []):
			e2, how2 = _render_source(ctx, s2, walk_ok=False)
			_merge_pose(e, pose, e2)
			how += f"; pose '{pose}': {how2}"
		e["notes"] = (ACTOR_NOTES.get(aid, "") + " " + how).strip()
		out[aid] = e
	out.update(_npc_kinds(ctx))
	return out


def npc_kind_for_object(rom: bytes, disasm_dir: pathlib.Path, dump_dir: pathlib.Path | None = None) -> dict:
	"""{(map_id, object index): field_sprites id}. Index = position in the map's object list
	(map_parse.parse_map(...).objects). Only objects whose art is a known kind or actor are listed."""
	ctx = _ctx(rom, disasm_dir)
	art_to_id = {art: "npc_" + k for art, k in NPC_KINDS.items()}
	for aid, src in ACTORS.items():
		if src[0] == "map" and src[3] not in art_to_id:
			art_to_id[src[3]] = aid
	art_to_id[0x140ECE] = "dorin"
	out = {}
	for mid, (pm, ups, pal) in ctx.maps.items():
		d = dict(ups)
		for k, o in enumerate(pm.objects):
			art = d.get(o.sub_id)
			if art in art_to_id:
				out[(mid, k)] = art_to_id[art]
	# named actors that share a townsperson art
	for aid, src in ACTORS.items():
		if src[0] == "map":
			k, o = _find_obj(ctx, src[1], src[2], src[3])
			out[(src[1], k)] = aid
	return out


def map_object_sprites(rom: bytes, disasm_dir: pathlib.Path, dump_dir: pathlib.Path | None = None) -> dict:
	"""{(map_id, object index): {"width", "height", "frames", "walk", "facing", ["idle"]}}: each map object as the game draws it,
	its art from the map's sprite uploads with its routine's mappings and the map's palette. `walk` is per facing
	[stand, walk1, walk2] for walkers; an object without walk frames stands on its first frame of the facing it is
	placed with, every facing. `facing` is the one it is placed with. Frames share a canvas whose middle column is the
	sprite's origin. `idle`: the animation (frames, ticks each) a non-walker with more than one frame plays on its
	placed facing. `indexes`: the frames again with each pixel's palette index (line x 16 + color) in red, and
	`palette` the 64 colors those indexes stand for. Objects with no art in the uploads (handlers, invisible blocks) or nothing to draw are left out.

	Routines that set a RAM art_ptr and animate with FieldObj_Animate (FieldObj_NPCType27/28, the Aiedo supermarket's
	shoppers) DMA each frame's tiles from the map's RAM art (its Kosinski list, loc_51A5C) to their VRAM slot
	(loc_44C5E): a piece's tile is then a tile of that RAM art."""
	from convert_assets import ram_art

	_check(rom)
	ctx = _ctx(rom, disasm_dir)
	party_pal = palette_line(rom_words(rom, FIELD_PARTY_PAL, 16))
	cache: dict = {}
	out = {}
	for mid, (pm, ups, pal) in ctx.maps.items():
		arts = dict(ups)
		ram = None
		for k, o in enumerate(pm.objects):
			info = ctx.inits.get(o.type_id, {})
			art = arts.get(o.sub_id)
			tile = info.get("w16", o.sub_id)
			if art is None and info.get(0x18, 0) >= 0xFFFF0000:
				ram = ram_art(rom, mid) if ram is None else ram
				base = max((a for a in ram if a <= info[0x18]), default=None)
				if base is None:
					continue
				art = (base, info[0x18])
				tile = 0
			if art is None:
				continue
			x = info.get(8, STD_WALK_ADULT)
			facing = o.facing // 4 if o.facing in (0, 4, 8, 0xC) else 0
			key = (mid if isinstance(art, tuple) else None, art, x, tile, info.get("b13", 0x60), tuple(pal), facing)
			if key not in cache:
				tiles = tiles_4bpp(ram[art[0]][art[1] - art[0] :]) if isinstance(art, tuple) else ctx.tiles(art)
				cache[key] = _object_entry(ctx, tiles, x, tile, info.get("b13", 0x60), [pal, pal, party_pal, pal], facing)
			if cache[key] is not None:
				out[(mid, k)] = cache[key]
	return out


def made_object_sprite(rom: bytes, disasm_dir: pathlib.Path, map_id: int, type_id: int, art_tile: int | None, pal_byte: int | None,
		facing: str, uploads=()) -> dict | None:
	"""An object an event makes in a map slot (the type word, art tile and palette byte it writes), drawn as
	map_object_sprites draws a map object: its routine's init sets the art tile and palette byte when it has its own
	(RunSingleObject runs it after the event's writes), its art is whatever the map's sprite uploads put at that tile,
	with the event's own Nemesis uploads (`uploads`, VRAM tile and the art's loc_ label) over them."""
	ctx = _ctx(rom, disasm_dir)
	if map_id not in ctx.maps:
		return None
	_pm, ups, pal = ctx.maps[map_id]
	info = ctx.inits.get(type_id & 0x7FFF, {})
	tile = info.get("w16", art_tile)
	if tile is None:
		return None
	own = [(t, int(m.group(1), 16)) for t, label in uploads if (m := re.fullmatch(r"loc_([0-9A-F]{5,6})", label))]
	vram = ctx.vram(list(ups) + own)
	tiles = [vram.get(tile + i) for i in range(max(0, 0x800 - tile))]
	party_pal = palette_line(rom_words(rom, FIELD_PARTY_PAL, 16))
	return _object_entry(ctx, tiles, info.get(8, STD_WALK_ADULT), tile, info.get("b13", 0x60 if pal_byte is None else pal_byte),
		[pal, pal, party_pal, pal], FACINGS.index(facing) if facing in FACINGS else 0)


def _object_entry(ctx: FieldCtx, tiles: list[bytes], x: int, tile: int, pal_byte: int, pals, facing: int) -> dict | None:
	try:
		vram = {tile + i: t for i, t in enumerate(tiles)}
		keep = facing if ctx.table_len(x) == 4 else None
		rom = ctx.rom
		fs = FrameSet()
		seqs, ticks = {}, {}
		n = ctx.table_len(x)
		for f in range(n):
			maps, durs = anim_list(rom, _l(rom, x + 4 * f))
			pieces = [(m, [(y, s, ((a + tile) & 0x7FF) | (a & 0xF800) | (pal_byte << 8), xx) for y, s, a, xx in field_pieces(rom, m)]) for m in maps]
			if keep is not None and f != keep:
				complete = all(vram.get((a & 0x7FF) + j) is not None for _m, pcs in pieces for _y, s, a, _x in pcs for j in range((((s >> 2) & 3) + 1) * ((s & 3) + 1)))
				if not complete:
					continue
			seqs[FACINGS[f] if n == 4 else f"a{f}"] = [fs.add(m, pcs, lambda t: vram.get(t), pals) for m, pcs in pieces]
			ticks[FACINGS[f] if n == 4 else f"a{f}"] = durs
		w, h, frames, (x0, y0) = fs.render()
		indexes = fs.render(palettes=INDEX_PALETTES)[2]
	except Exception:
		return None
	if not seqs or w <= 0 or h <= 0:
		return None
	name = FACINGS[facing]
	key = name if name in seqs else next(iter(seqs))
	own = seqs[key]
	if not any(any(frames[i][3::4]) for i in own):
		return None
	walker = len(seqs) == 4 and all(len(s) == 4 and s[0] == s[2] for s in seqs.values())
	walk = {f: _cycle_to_walk(s) for f, s in seqs.items()} if walker else {f: own[:1] * 3 for f in FACINGS}
	# The pieces' x = 0 is the left edge of the object's cell and y = 32 its bottom (the position is 16 px above the
	# feet cell): widen around x = 8, the cell's middle, since the sample stands a frame on its middle, and make y = 32
	# the ground row, with rows added below when the pieces end higher and `foot` when they hang lower.
	half = max(8 - x0, x0 + w - 8)
	W = 2 * half
	ground = 32 - y0
	H = max(h, ground)
	ox = half - 8 + x0
	def pad(px):
		cv = bytearray(W * H * 4)
		for y in range(h):
			cv[(y * W + ox) * 4 : (y * W + ox + w) * 4] = px[y * w * 4 : (y + 1) * w * 4]
		return bytes(cv)

	entry = {"width": W, "height": H, "frames": [pad(px) for px in frames], "walk": walk, "facing": name,
		"indexes": [pad(px) for px in indexes], "palette": [c for line in pals for c in line]}
	if not walker and len(set(own)) > 1:
		# the animation FieldObj_Animate2 plays on the placed facing: frames and ticks each
		entry["idle"] = {"frames": own, "ticks": ticks[key]}
	if ground < H:
		entry["foot"] = max(1, ground)
	return entry


def party_back_figures(rom: bytes, disasm_dir: pathlib.Path, dump_dir: pathlib.Path | None = None) -> dict:
	"""Battle figures seen from behind, one shared canvas per character (see _party_back and ASSETS.md)."""
	_check(rom)
	return _party_back(rom, disasm_dir)


# ---------------------------------------------------------------- previews
def _strip(images, gap: int = 2, scale: int = 1, bg=(0, 0, 0, 0)) -> tuple[int, int, bytes]:
	"""images: [(w, h, rgba)] side by side (one row) or a list of rows."""
	rows = images if images and isinstance(images[0], list) else [images]
	W = max((sum(w + gap for w, _h, _p in r) for r in rows), default=1)
	H = sum(max((h for _w, h, _p in r), default=0) + gap for r in rows) or 1
	buf = bytearray(bytes(bg) * (W * H))
	y0 = 0
	for r in rows:
		x = 0
		for w, h, px in r:
			for y in range(h):
				for xx in range(w):
					o = (y * w + xx) * 4
					if px[o + 3]:
						d = ((y0 + y) * W + x + xx) * 4
						buf[d : d + 4] = px[o : o + 4]
			x += w + gap
		y0 += max((h for _w, h, _p in r), default=0) + gap
	if scale > 1:
		out = bytearray()
		for y in range(H):
			row = bytearray()
			for x in range(W):
				row += buf[(y * W + x) * 4 : (y * W + x) * 4 + 4] * scale
			out += row * scale
		return W * scale, H * scale, bytes(out)
	return W, H, bytes(buf)


def _main() -> None:
	import argparse

	ap = argparse.ArgumentParser(description="Preview the people and vehicle art: one PNG per id and contact sheets.")
	ap.add_argument("--rom", type=pathlib.Path, required=True)
	ap.add_argument("--disasm", type=pathlib.Path, required=True)
	ap.add_argument("--dump", type=pathlib.Path, required=True, help="a psiv-dump checkout (map_parse, lzvar)")
	ap.add_argument("-o", type=pathlib.Path, required=True)
	args = ap.parse_args()
	sys.path.append(str(args.dump.resolve()))
	rom = args.rom.read_bytes()
	disasm, dump = args.disasm, args.dump
	_HERE = args.o
	out = _HERE / "png"
	bg = (40, 40, 60, 255)

	backs = party_back_figures(rom, disasm, dump)
	rows = []
	for pid, e in backs.items():
		imgs = [(e["width"], e["height"], f) for f in e["frames"]]
		write_png(out / "party_back" / f"{pid}.png", *_strip(imgs))
		rows.append(imgs)
	write_png(_HERE / "sheet_party_back.png", *_strip(rows, scale=2, bg=bg))

	fs = field_sprites(rom, disasm, dump)
	groups = {"field_party": [], "field_actors": [], "field_npc": []}
	for fid, e in fs.items():
		imgs = [(e["width"], e["height"], f) for f in e["frames"]]
		write_png(out / "field" / f"{fid}.png", *_strip(imgs))
		g = "field_party" if fid in PARTY else "field_npc" if fid.startswith("npc_") else "field_actors"
		groups[g].append(imgs)
	for g, rows in groups.items():
		write_png(_HERE / f"sheet_{g}.png", *_strip(rows, scale=3 if g != "field_actors" else 2, bg=bg))

	po = portraits(rom, disasm, dump)
	for k, img in po.items():
		write_png(out / "portraits" / f"{k}.png", *img)
	items = list(po.values())
	write_png(_HERE / "sheet_portraits.png", *_strip([items[i : i + 11] for i in range(0, len(items), 11)], scale=2, bg=bg))

	vv = vehicles(rom, disasm, dump)
	rows = []
	for vid, e in vv.items():
		imgs = [(e["width"], e["height"], f) for f in e["frames"]]
		write_png(out / "vehicles" / f"{vid}.png", *_strip(imgs))
		b = e["back"]
		write_png(out / "vehicles" / f"{vid}_back.png", b["width"], b["height"], b["frames"][0])
		rows.append(imgs + [(b["width"], b["height"], b["frames"][0])])
	write_png(_HERE / "sheet_vehicles.png", *_strip(rows, scale=2, bg=bg))

	kinds = npc_kind_for_object(rom, disasm, dump)
	lines = [f"{m:03X} {k:3d} {v}" for (m, k), v in sorted(kinds.items())]
	(_HERE / "npc_kind_for_object.txt").write_text("map obj id\n" + "\n".join(lines) + "\n")
	print(f"party_back {len(backs)}, field {len(fs)}, portraits {len(po)}, vehicles {len(vv)}, object kinds {len(kinds)} -> {out}")


if __name__ == "__main__":
	_main()
