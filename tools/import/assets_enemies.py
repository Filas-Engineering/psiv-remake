#!/usr/bin/env python3
"""Phantasy Star IV (USA) enemy battle figures, rendered from the ROM.

How the original draws an enemy (ASSETS.md has the labels and addresses):

* EnemyGfxTable (loc_27F3AE, 20 bytes per enemy id):
	+0  word  tile count of the action art
	+2  long  Nemesis action/attack art (loaded at fighter $10; not part of the idle figure)
	+6  long  Nemesis "frame bank" art (animated pieces, kept in RAM)
	+10 long  Nemesis base art (first tiles of the figure's VRAM block)
	+14 long  Enigma plane map of the figure
	+18 byte  half width in cells (figure is 2*w cells wide)
	+19 byte  height in cells
* EnemySpriteMappingsOffs (loc_10FCE) -> per-enemy piece list: word count-1,
	then 6-byte pieces (vram tile offset, tile count, long anim-list pointer;
	bit 31 set = static copy, no animation object). loc_7C56 builds the VRAM
	block as base art + each piece's first animation frame copied from the
	frame bank; the Enigma map indexes that block.
* The figure is plane A only. "Enemy sprites" (Enemy_Sprites) are not
	hardware sprites: EnemySprites_Animate/DrawAnimTile DMA a new run of
	frame-bank tiles over the piece's VRAM tiles, which animates the plane.
* Palette: Palette line $20 or $40 (fighter $1E) gets $EEE, $000 at colors 1-2
	and 11 colors from loc_27FFA2 (22 bytes per enemy) at colors 3-13
	(loc_10ED4). Colors 14-15 of that line are the battle-wide $600/$CC4
	(loc_7634). Some enemies add palette-cycling objects in EnemyInit_*.
"""
from __future__ import annotations

import math
import os
import pathlib
import re
import struct
import sys
import zlib


ENEMY_COUNT = 153
TICK_MS = 1000.0 / 60.0  # NTSC frame; battle object and palette updates run once per frame

# Retail ROM addresses (USA). The labels in this range assemble at the same
# address in the patched disassembly; each one is content-checked at runtime.
GFX_TABLE = 0x27F3AE  # loc_27F3AE
MAPPINGS_OFFS = 0x10FCE  # EnemySpriteMappingsOffs
PALETTE_TABLE = 0x27FFA2  # loc_27FFA2
PARTY_PALETTE = 0x76A4  # loc_76A4, palette line 3 in battle (no vehicle)
DF2_PALETTE = 0x317DC  # loc_317DC, Dark Force 2 reveal target line
PD2_PALETTE = 0x2F898  # loc_2F898, Profound Darkness 2 target line
PD3_PALETTE = 0x2ED98  # loc_2ED98, Profound Darkness 3 target line
PD1_PLANEB_ART = 0x22EDD6  # loc_22EDD6 (EnemyInit_ProfoundDarkness1)
PD1_PLANEB_MAP = 0x22F82C  # loc_22F82C, Kosinski map

DAC = (0, 52, 87, 116, 144, 172, 206, 255)

ID_DARKFORCE2 = 131
ID_PD1, ID_PD2, ID_PD3 = 133, 134, 135
ZIO_IDS = (139, 140, 152)
# loc_343AA: the two lines BattleObj_MagBarrir's loc_34352 writes from Palette_Line_2 (Zio's opening turn); the second
# is the line EnemyInit_Zio moves the body's rows to.
ZIO_BODY_PALETTE = 0x343AA + 32
ZIO_HEAD_ROWS = 8
RAW_MAP_IDS = (ID_PD2, ID_PD3)  # loc_2F9BA / loc_2EEAA read a raw 40x15 word map

# Palette-cycling objects created for the idle figure.
# ("A", offsets_addr, data_addr): PaletteObj_Update. data = dur, frames, ncolors, colors[color][frame].
# ("B", color_index, data_addr): loc_257E4 + loc_25836. data = n, durs[n], pad, colors[n].
PALETTE_ANIMS = {
	2: [("A", 0x35E50, 0x35E52, "PalObj_GunnerBit")],
	3: [("A", 0x35E50, 0x35E52, "PalObj_GunnerBit")],
	4: [("A", 0x35E8A, 0x35E8C, "PalObj_ProtectBit")],
	6: [("A", 0x35EC4, 0x35EC6, "PalObj_NeoWhistle")],
	7: [("A", 0x35EC4, 0x35EC6, "PalObj_NeoWhistle")],
	8: [("A", 0x35EC4, 0x35EC6, "PalObj_NeoWhistle")],
	12: [("B", 0xB, 0x35E1C, "palobj 6 loc_35DF6")],
	13: [("B", 0xB, 0x35E1C, "palobj 6 loc_35DF6")],
	17: [("A", 0x35DE0, 0x35DE2, "palobj 7 loc_35DBC")],
	18: [("A", 0x35DE0, 0x35DE2, "palobj 7 loc_35DBC")],
	26: [("A", 0x35DA6, 0x35DA8, "palobj 8 loc_35D82")],
	70: [("B", 0xC, 0x35C9C, "palobj $E loc_35C76")],
	71: [("B", 0xC, 0x35C62, "palobj $F loc_35C3C")],
	72: [("B", 0xC, 0x35C28, "palobj $10 loc_35C02")],
	104: [("A", 0x35BBA, 0x35BBC, "palobj $18 loc_35B96")],
	105: [("A", 0x35BF0, 0x35BF2, "palobj $19 loc_35BCC")],
	114: [("B", 0xD, 0xBEF2, "palobj $1C EnemyInit_Juza")],
	115: [("B", 0xD, 0xBEBE, "palobj $1C EnemyInit_Greneris")],
	116: [("B", 0xD, 0xBE8A, "palobj $1C EnemyInit_Radhin")],
	120: [("A", 0x35B58, 0x35B5C, "palobj $1F loc_35B34")],
	121: [("B", 0xB, 0xBE36, "palobj $1C EnemyInit_SaLews")],
	127: [("A", 0xBDDA, 0xBDDE, "palobj $22 EnemyInit_ReFaze")],
	128: [("B", 0x9, 0xBD96, "palobj $1C EnemyInit_Lashiec")],
	135: [
		("B", 0xA, 0x2ED36, "palobj $2C loc_2ECDA"),
		("B", 0xB, 0x2ED4A, "palobj $2C loc_2ECDA"),
		("B", 0xC, 0x2ED5E, "palobj $2C loc_2ECDA"),
	],
}

MAX_TICKS = 3600  # cap on one idle loop (60 s); longer combined loops are truncated
MAX_FRAMES = 64  # cap on distinct frames per enemy; the loop is cut before the 65th


def _w(rom: bytes, a: int) -> int:
	return (rom[a] << 8) | rom[a + 1]


def _l(rom: bytes, a: int) -> int:
	return struct.unpack_from(">I", rom, a)[0]


def cram_rgba(word: int) -> tuple[int, int, int, int]:
	return (DAC[(word >> 1) & 7], DAC[(word >> 5) & 7], DAC[(word >> 9) & 7], 255)


def nem_decompress(data: bytes, off: int = 0) -> bytes:
	"""Nemesis to one pixel index per byte (64 per tile).

	psiv-dump's nemesis.decompress cannot reach the 6-bit inline escape when the
	code table's longest code is shorter than 6 bits, which several enemy blobs hit.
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
	"""Enigma to nametable words.

	EniDecomp reads the flag bits priority first (mask bit 4 down to bit 0);
	psiv-dump's enigma.py reads them in the opposite order, which swaps
	h/v flip whenever a map uses both.
	"""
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


def enemy_labels(disasm_dir: pathlib.Path) -> list[str]:
	text = (pathlib.Path(disasm_dir) / "ps4.asm").read_text(encoding="latin-1")
	start = re.search(r"^EnemyData:", text, re.M)
	labels = re.findall(r"^Enemy_(\w+):", text[start.end() :] if start else text, re.M)
	return labels[:ENEMY_COUNT]


def _check_rom(rom: bytes) -> None:
	# EnemyGfxTable record 0 (Helex) and its piece list, plus Helex's palette row.
	if rom[GFX_TABLE : GFX_TABLE + 6] != bytes.fromhex("00170020D5F0"):
		raise ValueError("enemy gfx table not found at $27F3AE (not the USA ROM?)")
	if MAPPINGS_OFFS + _w(rom, MAPPINGS_OFFS) != 0x11964 or rom[0x11964:0x11968] != bytes.fromhex("00000318"):
		raise ValueError("EnemySpriteMappingsOffs not found at $10FCE")
	if rom[PALETTE_TABLE : PALETTE_TABLE + 4] != bytes.fromhex("00020026"):
		raise ValueError("enemy palette table not found at $27FFA2")
	if rom[ZIO_BODY_PALETTE : ZIO_BODY_PALETTE + 8] != bytes.fromhex("00000EEE000006AE"):
		raise ValueError("Zio's body palette not found at $343CA")
	for a in (0x35E50, 0x35E8A, 0x35EC4):
		if rom[a : a + 6] != bytes.fromhex("0C0E04040002"):
			raise ValueError(f"palette cycle data mismatch at ${a:06X}")


def _anim_script(rom: bytes, ptr_list: int) -> tuple[list[int], list[int]]:
	"""First animation of a piece: (frame tile indexes, ticks per frame)."""
	s = _l(rom, ptr_list)
	b = rom[s]
	if b & 0x80:
		n = b & 0x7F
		durs = [rom[s + 1 + k] + 1 for k in range(n)]
		frames = [rom[s + 1 + n + k] for k in range(n)]
	else:
		n = b
		durs = [rom[s + 1] + 1] * n
		frames = [rom[s + 2 + k] for k in range(n)]
	return frames, durs


def _palette_anim(rom: bytes, spec) -> list[tuple[int, list[tuple[int, int]]]]:
	"""Returns [(ticks, [(color index, cram word), ...]), ...] for one loop."""
	kind, a, data, _name = spec
	if kind == "A":
		dur, nframes, ncolors = rom[data], rom[data + 1], _w(rom, data + 2)
		idx = [rom[a + c] // 2 for c in range(ncolors)]
		out = []
		for f in range(nframes):
			out.append((dur, [(idx[c], _w(rom, data + 4 + 2 * (f + c * nframes))) for c in range(ncolors)]))
		return out
	n = rom[data]
	durs = [rom[data + 1 + k] for k in range(n)]
	cbase = data + 1 + (n if n & 1 else n + 1)
	return [(durs[k], [(a, _w(rom, cbase + 2 * k))]) for k in range(n)]


def _base_palette(rom: bytes, i: int) -> list[int]:
	if i == ID_DARKFORCE2:
		src = DF2_PALETTE
	elif i == ID_PD2:
		src = PD2_PALETTE
	elif i == ID_PD3:
		src = PD3_PALETTE
	else:
		src = None
	if src is not None:
		return [0] + [_w(rom, src + 2 * k) for k in range(1, 16)]
	pal = [0, 0xEEE, 0x000]
	pal += [_w(rom, PALETTE_TABLE + 22 * i + 2 * k) for k in range(11)]
	pal += [0x600, 0xCC4]
	return pal


def _render_indexed(words, wc, hc, vram: bytes, line_of_row) -> bytearray:
	"""Index image: value = line*16 + color (0 = transparent)."""
	W = wc * 8
	img = bytearray(W * hc * 8)
	ntiles = len(vram) // 64
	for cy in range(hc):
		lbase = line_of_row(cy) * 16
		for cx in range(wc):
			v = words[cy * wc + cx]
			t = v & 0x7FF
			if t >= ntiles:
				continue
			tile = vram[t * 64 : t * 64 + 64]
			hf = v & 0x800
			vf = v & 0x1000
			for y in range(8):
				sy = 7 - y if vf else y
				row = tile[sy * 8 : sy * 8 + 8]
				if hf:
					row = row[::-1]
				o = (cy * 8 + y) * W + cx * 8
				for x in range(8):
					p = row[x]
					if p:
						img[o + x] = lbase + p
	return img


def _to_rgba(index_img: bytes, lines: list[list[int]]) -> bytes:
	lut = [b"\x00\x00\x00\x00"] * 64
	for ln, pal in enumerate(lines):
		for c in range(1, 16):
			lut[ln * 16 + c] = bytes(cram_rgba(pal[c]))
	return b"".join(lut[v] for v in index_img)


def _from_first_call(frames: list[int], ms: list[int], start: int) -> tuple[list[int], list[int]]:
	"""The idle run from the battle's first EnemySprites_Animate call on: the objects start cleared (frame 0, timer 0), so
	that call already steps each piece to its second frame (loc_40F66: the timer goes under zero and reloads), the run's
	time `start` (the first piece's first frame time). The run turns to begin there, a frame split where it falls."""
	total = sum(ms)
	if not total or not 0 < start < total:
		return frames, ms
	out_f, out_ms, at = [], [], 0
	head_f, head_ms = [], []
	for f, m in zip(frames, ms):
		if at + m <= start:
			head_f.append(f)
			head_ms.append(m)
		elif at >= start:
			out_f.append(f)
			out_ms.append(m)
		else:
			head_f.append(f)
			head_ms.append(start - at)
			out_f.append(f)
			out_ms.append(at + m - start)
		at += m
	for f, m in zip(head_f, head_ms):
		if out_f and out_f[-1] == f:
			out_ms[-1] += m
		else:
			out_f.append(f)
			out_ms.append(m)
	return out_f, out_ms


def _each_from_first_call(tracks, loop: int, state_at, frame_of_state: dict, whole: bool):
	"""The idle run with every piece and palette object from its own first call: each track one first-frame time on, so
	all of them stand on their second frame at time 0 (the run in which the original's first call puts them). None when the
	loop was cut short or a state the run never showed turns up (its frames are already numbered and drawn)."""
	if not whole:
		return None
	firsts = {id(tr): tr[2][0][0] for tr in tracks}
	cuts = set([0])
	for tr in tracks:
		per = sum(t for t, _ in tr[2])
		acc = 0
		for dur, _ in tr[2]:
			for start in range(0, loop, per):
				cuts.add((start + acc - firsts[id(tr)]) % loop)
			acc += dur
	cuts = sorted(cuts) + [loop]

	out_f, out_ms = [], []
	for a, b in zip(cuts, cuts[1:]):
		key = state_at(a, offsets={id(tr): firsts[id(tr)] for tr in tracks})
		f = frame_of_state.get(key)
		if f is None:
			return None
		ms = round(b * TICK_MS) - round(a * TICK_MS)
		if out_f and out_f[-1] == f:
			out_ms[-1] += ms
		else:
			out_f.append(f)
			out_ms.append(ms)
	return out_f, out_ms


def _figure(rom: bytes, i: int, label: str) -> dict:
	notes: list[str] = []
	rec = GFX_TABLE + 20 * i
	frame_bank = nem_decompress(rom, _l(rom, rec + 6))
	base = nem_decompress(rom, _l(rom, rec + 10))
	map_ptr = _l(rom, rec + 14)
	hw, hc = rom[rec + 18], rom[rec + 19]
	wc = 2 * hw
	if i in RAW_MAP_IDS:
		words = [_w(rom, map_ptr + 2 * k) & 0x1FFF for k in range(wc * hc)]
		notes.append("raw 40x15 nametable (transformation code loc_2F9BA/loc_2EEAA), not Enigma")
	else:
		words = eni_decompress(rom, map_ptr)
	if len(words) < wc * hc:
		raise ValueError(f"map too short for {label}")

	mo = MAPPINGS_OFFS + _w(rom, MAPPINGS_OFFS + 2 * i)
	pieces = []
	for k in range(_w(rom, mo) + 1):
		p = mo + 2 + 6 * k
		ptr = _l(rom, p + 2)
		frames, durs = _anim_script(rom, ptr & 0x7FFFFFFF)
		pieces.append({"off": rom[p], "count": rom[p + 1], "animated": not (ptr & 0x80000000), "frames": frames, "durs": durs})

	def vram_for(state) -> bytes:
		buf = bytearray(base)
		for pc, f in zip(pieces, state):
			off, c = pc["off"], pc["count"]
			need = (off + c) * 64
			if len(buf) < need:
				buf += bytes(need - len(buf))
			src = pc["frames"][f] * 64
			chunk = frame_bank[src : src + c * 64]
			buf[off * 64 : off * 64 + len(chunk)] = chunk
		return bytes(buf)

	# palette lines: 0 = enemy line, 1 = the line Zio's body rows move to
	pal0 = _base_palette(rom, i)
	party = [0] + [_w(rom, PARTY_PALETTE + 2 * k) for k in range(15)]
	if i in ZIO_IDS:
		# EnemyInit_Zio clears the figure's top 8 rows (PlaneMapToRAM2 of tile 0 over 12x8 cells from the middle's
		# top) and adds $2000 to the 7 rows under them (loc_25552): the next line, which Zio's opening fills from
		# loc_343AA.
		words = [0 if k // wc < ZIO_HEAD_ROWS else w for k, w in enumerate(words)]
		party = [_w(rom, ZIO_BODY_PALETTE + 2 * k) for k in range(16)]
		line_of_row = lambda cy: 1 if cy >= ZIO_HEAD_ROWS else 0
		notes.append("top 8 rows cleared and the rest drawn in loc_343AA's second line (EnemyInit_Zio, BattleObj_MagBarrir)")
	else:
		line_of_row = lambda cy: 0

	extra = None
	if i == ID_PD1:
		import lzvar

		pb_art = nem_decompress(rom, PD1_PLANEB_ART)
		raw, _ = lzvar.kosinski_psiv(rom, PD1_PLANEB_MAP)
		pb = struct.unpack(f">{len(raw) // 2}H", raw)
		rows = [r for r in range(len(pb) // 64) if all((pb[r * 64 + c] >> 13) & 3 == 1 for c in range(40))]
		pwords = [pb[r * 64 + c] & 0x1FFF for r in rows for c in range(40)]
		extra = (pwords, len(rows), pb_art)
		notes.append(
			f"plane B rows {rows[0]}-{rows[-1]} of loc_22F82C (palette line 1 cells, art loc_22EDD6) appended under the plane A figure; vertical alignment assumes BG scroll 0"
		)

	W, H = wc * 8, hc * 8
	if extra:
		H += extra[1] * 8

	# Idle timeline: animated pieces cycle independently; palette objects too.
	tracks = []  # (kind, index, [(ticks, value)])
	for k, pc in enumerate(pieces):
		if pc["animated"] and len(pc["frames"]) > 1:
			tracks.append(("tile", k, list(zip(pc["durs"], range(len(pc["frames"]))))))
	pal_specs = PALETTE_ANIMS.get(i, [])
	for s in pal_specs:
		tracks.append(("pal", s, [(t, v) for t, v in _palette_anim(rom, s)]))
	periods = [sum(t for t, _ in tr[2]) for tr in tracks]
	loop = 1
	for p in periods:
		loop = loop * p // math.gcd(loop, p)
	truncated = loop > MAX_TICKS
	if truncated:
		notes.append(f"combined idle loop is {loop} ticks; truncated to {MAX_TICKS}")
		loop = MAX_TICKS

	def state_at(tick, offsets=None):
		tiles = [0] * len(pieces)
		pal = list(pal0)
		for track in tracks:
			kind, key, seq = track
			per = sum(t for t, _ in seq)
			t = (tick + (offsets or {}).get(id(track), 0)) % per
			for dur, val in seq:
				if t < dur:
					break
				t -= dur
			if kind == "tile":
				tiles[key] = val
			else:
				for ci, word in val:
					pal[ci] = word
		return tuple(tiles), tuple(pal)

	if tracks:
		cuts = set([0])
		for kind, key, seq in tracks:
			per = sum(t for t, _ in seq)
			for start in range(0, loop, per):
				acc = start
				for dur, _ in seq:
					if acc < loop:
						cuts.add(acc)
					acc += dur
		cuts = sorted(cuts)
	else:
		cuts = [0]

	index_cache: dict = {}
	frame_of_state: dict = {}
	frames: list[bytes] = []
	seq_frames: list[int] = []
	seq_ms: list[int] = []
	cuts.append(loop)
	for n in range(len(cuts) - 1):
		tick = cuts[n]
		tiles, pal = state_at(tick)
		key = (tiles, pal)
		if key not in frame_of_state and len(frames) >= MAX_FRAMES:
			notes.append(
				f"independent piece/palette cycles never re-align soon; idle loop cut at tick {tick} "
				f"({len(frames)} distinct frames), so the loop seam is not in phase"
			)
			break
		if tiles not in index_cache:
			img = _render_indexed(words, wc, hc, vram_for(tiles), line_of_row)
			if extra:
				img += _render_indexed(extra[0], 40, extra[1], extra[2], lambda cy: 0)
			index_cache[tiles] = img
		if key not in frame_of_state:
			frame_of_state[key] = len(frames)
			frames.append(_to_rgba(index_cache[tiles], [list(pal), party]))
		end = cuts[n + 1]
		f = frame_of_state[key]
		ms = round(end * TICK_MS) - round(tick * TICK_MS)
		if seq_frames and seq_frames[-1] == f:
			seq_ms[-1] += ms
		else:
			seq_frames.append(f)
			seq_ms.append(ms)
	if not tracks:
		seq_ms = [0]
	else:
		called = _each_from_first_call(tracks, loop, state_at, frame_of_state, not truncated and n == len(cuts) - 2)
		seq_frames, seq_ms = called or _from_first_call(seq_frames, seq_ms, round(tracks[0][2][0][0] * TICK_MS))
	if pal_specs:
		notes.append("idle includes palette cycling: " + ", ".join(s[3] for s in pal_specs))
	if i == ID_DARKFORCE2:
		notes.append("palette from the reveal object's target line loc_317DC (its loc_27FFA2 row is all black; EnemyInit_DarkForce2 starts it hidden)")
	if i in (ID_PD2, ID_PD3):
		notes.append("palette from the transformation's target line (loc_2F898 / loc_2ED98)")
	if i == 129:
		notes.append(
			"approximate: EnemyInit_CarnivorousTree (loc_25220) clears plane A rows 4-14 on the first tree's init, "
			"and the trees seen in battle are the CarnivorousTreesBattleBG background; this is the figure the generic loader draws"
		)
	if i in (73, 74):
		notes.append("frame 0 is the closed rift; the creature shows only in later idle frames")
	if i in ZIO_IDS or i >= 130 and i <= 135:
		notes.append("boss also has a plane B battle background, not included")

	return {
		"index": i,
		"label": label,
		"width": W,
		"height": H,
		"anchor": {"x": W // 2, "y": hc * 8},
		"frames": frames,
		"idle": {"frames": seq_frames, "ms": seq_ms},
		"animations": {},
		"notes": "; ".join(notes),
	}


def enemy_figures(rom: bytes, disasm_dir: pathlib.Path, dump_dir: pathlib.Path) -> list[dict]:
	"""One dict per enemy id 0..152. dump_dir is accepted for interface symmetry; nothing is read from it."""
	_check_rom(rom)
	labels = enemy_labels(disasm_dir)
	if len(labels) != ENEMY_COUNT:
		raise ValueError(f"expected {ENEMY_COUNT} Enemy_ labels, found {len(labels)}")
	return [_figure(rom, i, labels[i]) for i in range(ENEMY_COUNT)]


def _blit_scaled(dst: bytearray, dw: int, dh: int, ox: int, oy: int, src: bytes, sw: int, sh: int, scale: int) -> None:
	for y in range(0, sh, scale):
		dy = oy + y // scale
		if not 0 <= dy < dh:
			continue
		for x in range(0, sw, scale):
			o = (y * sw + x) * 4
			if src[o + 3] == 0:
				continue
			dx = ox + x // scale
			if 0 <= dx < dw:
				d = (dy * dw + dx) * 4
				dst[d : d + 4] = src[o : o + 4]


def main() -> int:
	import argparse

	ap = argparse.ArgumentParser(description="Preview the enemy figures: one PNG per enemy and a contact sheet.")
	ap.add_argument("--rom", type=pathlib.Path, required=True)
	ap.add_argument("--disasm", type=pathlib.Path, required=True)
	ap.add_argument("--dump", type=pathlib.Path, required=True, help="a psiv-dump checkout (lzvar)")
	ap.add_argument("-o", type=pathlib.Path, required=True)
	args = ap.parse_args()
	sys.path.append(str(args.dump.resolve()))
	figs = enemy_figures(args.rom.read_bytes(), args.disasm, args.dump)
	here = args.o
	out = here / "png"
	for f in figs:
		w, h, n = f["width"], f["height"], len(f["frames"])
		sheet = bytearray(w * n * h * 4)
		for k, fr in enumerate(f["frames"]):
			for y in range(h):
				d = (y * w * n + k * w) * 4
				sheet[d : d + w * 4] = fr[y * w * 4 : (y + 1) * w * 4]
		write_png(out / f"{f['index']:03d}_{f['label']}.png", w * n, h, bytes(sheet))
	cols, cw, ch = 12, 160, 136
	rows = (len(figs) + cols - 1) // cols
	SW, SH = cols * cw, rows * ch
	sheet = bytearray(b"\x28\x28\x3c\xff" * (SW * SH))
	for f in figs:
		scale = 1
		while f["width"] // scale > cw or f["height"] // scale > ch - 4:
			scale += 1
		gx, gy = (f["index"] % cols) * cw, (f["index"] // cols) * ch
		ox = gx + (cw - f["width"] // scale) // 2
		oy = gy + ch - 2 - f["height"] // scale
		_blit_scaled(sheet, SW, SH, ox, oy, f["frames"][0], f["width"], f["height"], scale)
	write_png(here / "contact_sheet.png", SW, SH, bytes(sheet))
	animated = sum(1 for f in figs if len(f["idle"]["frames"]) > 1)
	print(f"wrote {len(figs)} enemy PNGs to {out}, contact_sheet.png; {animated} with idle animation")
	return 0


if __name__ == "__main__":
	raise SystemExit(main())
