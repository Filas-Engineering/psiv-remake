#!/usr/bin/env python3
"""Extract the user interface layout of Phantasy Star IV (USA) into an engine-neutral JSON.

Usage:
	python3 -I tools/import/extract_ui.py --disasm PS4DISASM [--rom ROM] [--out source-material/import/ui]

PS4DISASM is the community disassembly (ps4disasm, built with revision = 1 for
the USA game). ROM is the USA cartridge dump (SHA1 bc7ff6d6...); it defaults to
source-material/usa/psiv-usa.md of the checkout. OUT gets original-ui.json and
art/ (the window tiles and both fonts as PNG); it stays inside source-material/,
which git ignores. --reference also writes reconstructed screens to
OUT/reference/ (composed from the extracted tables and art, not emulator
captures). The schema, coverage and which numbers are measured are in
tools/import/UI.md.

Every number carries its source: tables (window groups, palettes, art, strings,
cursor and window position tables, enemy formations) are read from the ROM at
run time; behaviour that lives in code is the FACTS knowledge base at the end of
this file, each entry naming the routine, its line in ps4.asm and its ROM
address. The script checks every cited label against the disassembly.
"""
import argparse
import hashlib
import json
import re
import struct
import sys
import zlib
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ROM_SHA1 = "bc7ff6d6a8408f38562bc610f24645cad6c42629"

SCREEN_W, SCREEN_H, CELL = 320, 224, 8

# LoadWindowGroup: `lea (WinGroupOffsets).l,a0` and `lea (WinGroup_Other).l,a0`.
LOAD_WINDOW_GROUP = 0x68976
# loc_53F14 copies loc_296300 into palette line 2 on every field map load.
FIELD_WINDOW_PALETTE = 0x296300
# loc_7634 copies loc_76A4 (15 words) into palette line 3, indices 1 to 15.
BATTLE_WINDOW_PALETTE = 0x76A4
TITLE_PALETTE = 0x1D29BC
# Art, located by the disassembly's binclude files.
ART_FILES = {
	"window_tiles": ("ArtNem_WindowTiles", "graphics/windows/Tiles Nemesis.bin", "nemesis"),
	"menu_font": ("ArtNem_Font", "graphics/font/Font nemesis.bin", "nemesis"),
	"dialogue_font": ("Art_DialogueFont", "graphics/font/Dialogue Font.bin", "1bpp"),
}
# Title_ArtPtrs loads ArtNem_WindowTiles at tile $680 and ArtNem_Font at $7C0 and $681.
WINDOW_TILE_BASE = 0x680
FONT_TILE_BASES = (0x7C0, 0x681)
# Battle tables, indexed by party slot 0 to 4.
BATTLE_TABLES = {
	"command_window_x": (0x17A4, "loc_17A4", "b", 5, "byte offsets into a plane row: column = value / 2"),
	"tech_window_x": (0x19D0, "loc_19D0", "b", 5, "byte offsets: column = value / 2"),
	"skill_window_x": (0x1D5E, "loc_1D5E", "b", 5, "byte offsets: column = value / 2"),
	"item_window_x": (0x2154, "loc_2154", "b", 5, "byte offsets: column = value / 2"),
	"action_window_x": (0x4A3A, "loc_4A3A", "b", 5, "byte offsets: column = value / 2"),
	"command_cursor_x": (0x369C6, "Battle_ComdCursorInitPos", "w", 5, "VDP sprite x: screen x = value - 128"),
	"ally_cursor_x": (0x36AF2, "Battle_AllyCursorInitPos", "w", 5, "VDP sprite x by panel section, left to right"),
	"ally_cursor_start": (0x36AFC, "Battle_AllyCursorPosIndex", "b", 5, "first section by party size 1 to 5"),
}
# Battle_FormationData1-4 and Battle_BossFormationData (Kosinski).
FORMATION_BANKS = [(0x283E6C, "Battle_FormationData1"), (0x2842BC, "Battle_FormationData2"),
	(0x28471C, "Battle_FormationData3"), (0x284B8C, "Battle_FormationData4"), (0x284F7C, "Battle_BossFormationData")]
SPRITE_MAPPINGS = {
	"red_cursor": (0x4653A, "Mappings_RedCursor", 8),
	"scroll_arrow": (0x46532, "Mappings_ScrollTextArrow", 8),
	"battle_command_cursor": (0x369D0, "Mappings_ComdCursor", 22),
}
# Window tiles $6D8-$6FF survive the font load at $681, so text bytes $66-$7A show them
# (decoded art in OUT/art/window_tiles.png): $66 page arrow (left; mirrored = right),
# $67 empty option box, $68 red box (chosen option), $77 slash, $78-$7A the small H, P, T.
WINDOW_GLYPH_NAMES = {0x66: "{arrow}", 0x67: "{box}", 0x68: "{chosen}", 0x77: "/", 0x78: "H", 0x79: "P", 0x7A: "T"}


# ------------------------------------------------------------------ inputs

def load_rom(path):
	data = Path(path).read_bytes()
	sha = hashlib.sha1(data).hexdigest()
	if sha != ROM_SHA1:
		sys.exit(f"{path}: SHA1 {sha}, expected the USA ROM {ROM_SHA1}")
	return data


def word(rom, a):
	return int.from_bytes(rom[a:a + 2], "big")


def long(rom, a):
	return int.from_bytes(rom[a:a + 4], "big")


def hx(v, digits=0):
	return f"${v:0{digits}X}"


class Disasm:
	"""ps4.asm with the build options resolved and every label's line."""

	def __init__(self, root):
		self.root = Path(root)
		self.lines = (self.root / "ps4.asm").read_text(encoding="latin-1").splitlines()
		self.options = {}
		for ln in (self.root / "ps4.options.asm").read_text(encoding="latin-1").splitlines():
			m = re.match(r"\s*(\w+)\s*=\s*(\d+)", ln)
			if m:
				self.options[m.group(1)] = int(m.group(2))
		if self.options.get("revision") != 1:
			sys.exit(f"{self.root}: ps4.options.asm must build the USA game (revision = 1)")
		self.label_line = {}
		for i, ln in enumerate(self.lines, 1):
			m = re.match(r"([A-Za-z_]\w*):", ln)
			if m and m.group(1) not in self.label_line:
				self.label_line[m.group(1)] = i

	def cond(self, expr):
		expr = expr.split(";")[0].strip()
		m = re.match(r"(\w+)\s*(=|==|<>|!=|>=|<=|>|<)\s*(\d+)$", expr)
		if not m:
			return bool(self.options.get(expr, 0))
		a, op, b = self.options.get(m.group(1), 0), m.group(2), int(m.group(3))
		return {"=": a == b, "==": a == b, "<>": a != b, "!=": a != b, ">=": a >= b, "<=": a <= b, ">": a > b, "<": a < b}[op]

	def active(self, start, end):
		"""(line number, text) for lines start..end-1 that the USA build assembles."""
		stack = []
		for i in range(start, end):
			s = self.lines[i - 1].strip()
			if re.match(r"if\s", s):
				stack.append([self.cond(s[3:]), False])
				stack[-1][1] = stack[-1][0]
				continue
			if s.startswith("else"):
				top = stack[-1]
				top[0] = not top[1]
				continue
			if s.startswith("endif"):
				stack.pop()
				continue
			if all(t[0] for t in stack):
				yield i, self.lines[i - 1]

	def check_cite(self, src):
		"""True when the cited label exists and the cited line lies at or after it."""
		m = re.match(r"\s*([A-Za-z_]\w*)(?::(\d+))?", src or "")
		if not m:
			return False
		label = m.group(1)
		line = self.label_line.get(label)
		if line is None:
			return False
		return m.group(2) is None or int(m.group(2)) >= line


def charset(path):
	"""Byte -> character from a disassembly charset file (`charset 'A','Z',1`)."""
	out = {}
	for ln in Path(path).read_text(encoding="latin-1").splitlines():
		m = re.match(r"\s*charset\s+'(.)'\s*,\s*'(.)'\s*,\s*(\$?\w+)", ln)
		if m:
			base = num(m.group(3))
			for k in range(ord(m.group(2)) - ord(m.group(1)) + 1):
				out[base + k] = chr(ord(m.group(1)) + k)
			continue
		m = re.match(r"\s*charset\s+('(.)'|\$[0-9A-Fa-f]+)\s*,\s*(\$?\w+)", ln)
		if m:
			ch = m.group(2) if m.group(2) is not None else chr(num(m.group(1)))
			if ch.isprintable() and ord(ch) < 128:
				out[num(m.group(3))] = ch
	return out


def num(s):
	s = s.strip()
	return int(s[1:], 16) if s.startswith("$") else int(s, 0)


# ------------------------------------------------------------------ codecs

def nemesis(rom, a):
	"""Nemesis decompression: list of tiles, each 8 rows of 8 colour indices."""
	p = a
	hdr = word(rom, p)
	p += 2
	xor = bool(hdr & 0x8000)
	ntiles = hdr & 0x7FFF
	codes = {}
	b = rom[p]
	p += 1
	nyb = 0
	while b != 0xFF:
		if b & 0x80:
			nyb = b & 0x0F
			b = rom[p]
			p += 1
		codes[(b & 0x0F, rom[p])] = (nyb, ((b >> 4) & 7) + 1)
		p += 1
		b = rom[p]
		p += 1
	bit = p * 8

	def take(n):
		nonlocal bit
		v = 0
		for _ in range(n):
			v = v << 1 | (rom[bit >> 3] >> (7 - (bit & 7))) & 1
			bit += 1
		return v
	out = []
	total = ntiles * 64
	while len(out) < total:
		code = ln = 0
		while True:
			code = code << 1 | take(1)
			ln += 1
			if ln == 6 and code == 0x3F:
				cnt = take(3) + 1
				out += [take(4)] * cnt
				break
			if (ln, code) in codes:
				n, c = codes[(ln, code)]
				out += [n] * c
				break
			if ln > 8:
				raise ValueError(f"bad Nemesis code in art at {hx(a)}")
	rows = []
	for i in range(0, total, 8):
		v = 0
		for n in out[i:i + 8]:
			v = v << 4 | n
		rows.append(v)
	if xor:
		for i in range(1, len(rows)):
			rows[i] ^= rows[i - 1]
	return [[[(r >> (28 - 4 * x)) & 15 for x in range(8)] for r in rows[t * 8:t * 8 + 8]] for t in range(ntiles)]


def glyphs_1bpp(rom, a, count, height=16, ink=15, paper=14):
	"""ParseText: each set bit of an 8-pixel row becomes colour 15, each clear bit 14."""
	return [[[ink if rom[a + g * height + y] >> (7 - x) & 1 else paper for x in range(8)] for y in range(height)]
		for g in range(count)]


def kosinski(rom, a):
	p = a
	out = bytearray()

	def rd():
		nonlocal p
		p += 1
		return rom[p - 1]
	desc = rd() | rd() << 8
	rem = 16

	def bit():
		nonlocal desc, rem
		b = desc & 1
		desc >>= 1
		rem -= 1
		if rem == 0:
			desc = rd() | rd() << 8
			rem = 16
		return b
	while True:
		if bit():
			out.append(rd())
			continue
		if bit():
			lo, hi = rd(), rd()
			off = ((hi & 0xF8) << 5 | lo) - 0x2000
			n = hi & 7
			if n == 0:
				n = rd()
				if n == 0:
					break
				if n == 1:
					continue
				cnt = n + 1
			else:
				cnt = n + 2
		else:
			cnt = bit() * 2 + bit() + 2
			off = rd() - 0x100
		for _ in range(cnt):
			out.append(out[off])
	return bytes(out), p


def colour(w):
	"""Mega Drive $0BGR word: 3 bits per channel; sRGB = level * 36 (0..252)."""
	r, g, b = (w >> 1) & 7, (w >> 5) & 7, (w >> 9) & 7
	return {"cram": hx(w, 4), "rgb3": [r, g, b], "rgb8": [r * 36, g * 36, b * 36], "hex": "#%02X%02X%02X" % (r * 36, g * 36, b * 36)}


# ------------------------------------------------------------------ window text

def decode_window_text(rom, a, chars, limit=400):
	"""Run LoadWindowTiles' control codes over the text at a.

	Returns cells {(col, row): byte} relative to the start cell, in the order the
	routine writes them: $FB moves to the next row at the line start, $FC two rows
	down from the line start without moving the line start, $FE/$FF end.
	"""
	cells = {}
	col = row = 0
	line_row = 0
	waits = []
	p = a
	while p < a + limit:
		b = rom[p]
		p += 1
		if b < 0xF0:
			cells[(col, row)] = b
			col += 1
			continue
		if b in (0xFE, 0xFF, 0xF7, 0xF3):
			break
		if b == 0xFB:
			line_row += 1
			row, col = line_row, 0
		elif b == 0xFC:
			row, col = line_row + 2, 0
		elif b == 0xFD:
			waits.append((col, row))
		elif b == 0xF8:
			cells[(col, row)] = rom[p] | 0x1000
			p += 1
			col += 1
		elif b in (0xF2, 0xF4, 0xF6):
			p += 1
		elif b == 0xFA:
			p += 2
	return {"cells": cells, "end": p, "waits": waits}


def text_lines(rom, a, chars):
	dec = decode_window_text(rom, a, chars)
	rows = {}
	for (c, r), b in dec["cells"].items():
		rows.setdefault(r, {})[c] = b
	out = []
	for r in sorted(rows):
		cols = rows[r]
		s = "".join(glyph_char(cols.get(c, 0), chars) for c in range(max(cols) + 1))
		out.append({"row": r, "text": s.rstrip()})
	return out, dec


def glyph_char(b, chars):
	if b & 0x1000:
		return glyph_char(b & 0xFF, chars)
	if b in WINDOW_GLYPH_NAMES:
		return WINDOW_GLYPH_NAMES[b]
	if b in chars:
		return chars[b]
	if b >= 0x80 and (b - 0x80 + 1) in chars:
		return chars[b - 0x80 + 1]
	return "{%02X}" % b


# ------------------------------------------------------------------ extraction

def src(label, line=None, rom=None, what=None):
	s = label
	if line:
		s += f":{line}"
	if rom is not None:
		s += f"@{hx(rom)}"
	if what:
		s += f" {what}"
	return s


def rect(x, y, w, h):
	return {"tiles": {"x": x, "y": y, "w": w, "h": h}, "px": {"x": x * CELL, "y": y * CELL, "w": w * CELL, "h": h * CELL}}


def window_groups(rom, dis):
	"""Every Window_Create table: ROM bytes, paired with the disassembly's entries."""
	a = LOAD_WINDOW_GROUP
	if word(rom, a) != 0x0C78:
		sys.exit("LoadWindowGroup not at its USA address")
	leas = [i for i in range(a, a + 48, 2) if word(rom, i) == 0x41F9]
	offsets_at, other_at = long(rom, leas[0] + 2), long(rom, leas[1] + 2)
	start = dis.label_line["WinGroupOffsets"]
	end = dis.label_line["Window_Update"]
	order = []
	groups = {}
	cur = None
	pending = None
	for i, ln in dis.active(start, end):
		m = re.match(r"(WinGroup_\w+):", ln)
		if m:
			cur = m.group(1)
			groups[cur] = {"line": i, "entries": []}
			continue
		m = re.match(r"\s*dc\.w\s+(WinGroup_\w+)-WinGroupOffsets", ln)
		if m:
			order.append(m.group(1))
			continue
		m = re.match(r"\s*dc\.b\s+([^;]+?)\s*(;.*)?$", ln)
		if m and cur:
			pending = ([num(x) for x in m.group(1).split(",")], i, (m.group(2) or "").lstrip("; ").strip())
			continue
		m = re.match(r"\s*dc\.l\s+(\w+)", ln)
		if m and cur and pending:
			groups[cur]["entries"].append((pending[0], m.group(1), pending[1], pending[2]))
			pending = None
	order.append("WinGroup_Other")
	addr = {name: offsets_at + word(rom, offsets_at + 2 * k) for k, name in enumerate(order[:-1])}
	addr["WinGroup_Other"] = other_at
	out = {}
	mism = []
	for k, name in enumerate(order):
		base = addr[name]
		g = groups[name]
		entries = []
		for idx, (bytes_, handler, line, comment) in enumerate(g["entries"]):
			e = base + idx * 8
			rb = list(rom[e:e + 4])
			if rb != bytes_:
				mism.append((name, idx, rb, bytes_))
			w, h, x, y = rb
			target = long(rom, e + 4)
			if re.match(r"(loc|sub)_[0-9A-F]+$", handler) and int(handler[4:], 16) != target:
				mism.append((name, idx, handler, hx(target)))
			entries.append({
				"index": idx,
				"id": f"{name[9:]}.${idx:X}",
				"table_bytes": [hx(v, 2) for v in rb],
				"rect": rect(x, y, w + 1, h + 1),
				"handler": handler,
				"handler_rom": hx(target),
				"note": comment or None,
				"src": src(name, line, e),
			})
		out[name[9:]] = {"label": name, "rom": hx(base), "src": src(name, g["line"], base),
			"selected_when": selection_rule(name, k), "entries": entries}
	if mism:
		sys.exit(f"window tables differ from the disassembly: {mism[:3]}")
	return out


def selection_rule(name, k):
	if name == "WinGroup_Other":
		return "Game_Mode_Index is not $C (title screen, any mode outside the field)"
	return f"field (Game_Mode_Index $C) with Game_Mode_Routine {hx(2 * k)}"


def palettes(rom):
	field = [word(rom, FIELD_WINDOW_PALETTE + 2 * i) for i in range(16)]
	battle = [0] + [word(rom, BATTLE_WINDOW_PALETTE + 2 * i) for i in range(15)]
	title = [[word(rom, TITLE_PALETTE + 32 * ln + 2 * i) for i in range(16)] for ln in range(4)]
	return {
		"window_field": {"line": 2, "colours": [colour(w) for w in field],
			"src": src("loc_296300", rom=FIELD_WINDOW_PALETTE, what="copied to palette line 2 by loc_53F14 (ps4.asm:111266)")},
		"window_battle": {"line": 3, "colours": [colour(w) for w in battle],
			"src": src("loc_76A4", rom=BATTLE_WINDOW_PALETTE, what="15 words to palette line 3 indices 1-15 by loc_7634 (ps4.asm:11227)")},
		"title": {"lines": [[colour(w) for w in ln] for ln in title], "src": src("Pal_TitleScreen", rom=TITLE_PALETTE)},
		"roles": {"0": "transparent", "2": "frame inner line (light)", "3": "frame outer line (dark)",
			"13": "red cursor box body", "14": "window fill and text paper", "15": "text ink"},
	}


def locate_art(rom, dis):
	out = {}
	for key, (label, rel, kind) in ART_FILES.items():
		blob = (dis.root / rel).read_bytes()
		a = rom.find(blob)
		if a < 0 or rom.find(blob, a + 1) >= 0:
			sys.exit(f"{rel}: not found once in the ROM")
		out[key] = {"label": label, "file": rel, "rom": a, "size": len(blob), "kind": kind,
			"line": dis.label_line.get(label)}
	return out


def vram_tiles(rom, art):
	"""Window tiles and menu font as Title_ArtPtrs leaves them in VRAM ($680-$7FF)."""
	win = nemesis(rom, art["window_tiles"]["rom"])
	font = nemesis(rom, art["menu_font"]["rom"])
	tiles = {WINDOW_TILE_BASE + i: t for i, t in enumerate(win)}
	for base in FONT_TILE_BASES:
		for i, t in enumerate(font):
			if base + i <= 0x7FF:
				tiles[base + i] = t
	return tiles, win, font


def tile_rows(t):
	return ["".join("%X" % c for c in row) for row in t]


def fonts(rom, dis, art, tiles, font):
	win_chars = charset(dis.root / "general/tables/wincharset.asm")
	dlg_chars = charset(dis.root / "script/charset.asm")
	dlg = art["dialogue_font"]
	count = dlg["size"] // 16
	return {
		"menu": {
			"glyph": {"w": 8, "h": 8}, "advance_px": 8, "line_step_px": 8, "ink": 15, "paper": 14, "shadow": None,
			"tile_formula": "tile = $680 + byte for bytes $00-$7F; $740 + byte for $80-$EF; $F0-$FF are control codes",
			"art": {"label": art["menu_font"]["label"], "rom": hx(art["menu_font"]["rom"]), "tiles": len(font),
				"vram_tiles": [hx(b) for b in FONT_TILE_BASES]},
			"charset": {hx(b, 2): ch for b, ch in sorted(win_chars.items())},
			"named_glyphs": {hx(b, 2): n for b, n in WINDOW_GLYPH_NAMES.items()},
			"control_codes": {"$FB": "next row at the line start", "$FC": "two rows below the line start (line start kept)",
				"$FD": "scroll arrow, wait for a button", "$FE": "end", "$FF": "end after one frame",
				"$F2 nn": "text action nn", "$F4 nn": "portrait nn", "$F8 nn": "glyph nn mirrored", "$FA ff nn": "jump if event flag ff"},
			"src": src("LoadWindowTiles", dis.label_line.get("LoadWindowTiles"), 0x69A64),
			"charset_src": "general/tables/wincharset.asm",
		},
		"dialogue": {
			"glyph": {"w": 8, "h": 16}, "advance_px": 8, "line_step_px": 16, "ink": 15, "paper": 14, "shadow": None,
			"format": "1 bit per pixel, 16 bytes per glyph, expanded at run time into tiles $580-$5FF (palette line 2)",
			"art": {"label": dlg["label"], "rom": hx(dlg["rom"]), "glyphs": count},
			"charset": {hx(b, 2): ch for b, ch in sorted(dlg_chars.items())},
			"src": src("GetFontGraphics", dis.label_line.get("GetFontGraphics"), 0x6A8F8, "andi.w #$7F / lsl.w #4; ParseText colours $F/$E"),
			"charset_src": "script/charset.asm",
		},
	}


def frames(tiles):
	parts = {"corner": 0x6E9, "edge_h": 0x6EA, "edge_v": 0x6F3, "fill": 0x680}
	return {
		"composition": {
			"top": ["corner", "edge_h*", "corner hflip"], "middle": ["edge_v", "fill*", "edge_v hflip"],
			"bottom": ["corner vflip", "edge_h* vflip", "corner hflip vflip"],
			"plane_words_field": {"top_left": "$C6E9", "top": "$C6EA", "top_right": "$CEE9", "left": "$C6F3", "fill": "$C680",
				"right": "$CEF3", "bottom_left": "$D6E9", "bottom": "$D6EA", "bottom_right": "$DEE9"},
			"src": src("Window_Draw", 139059, 0x68704, "loc_68704 writes the frame row by row"),
		},
		"field": {"palette_line": 2, "priority": True, "palette": "window_field"},
		"battle": {"palette_line": 3, "priority": True, "palette": "window_battle",
			"src": src("Battle_SetupWindow", 309866, 0x27DAF6, "same tiles with palette 3 ($E6E9...)")},
		"tiles": {name: {"tile": hx(t), "pixels": tile_rows(tiles[t])} for name, t in parts.items()},
		"other_tiles": {hx(t): tile_rows(tiles[t]) for t in (0x6E7, 0x6E8, 0x6E6, 0x6F4, 0x6F5, 0x6F8, 0x6F9, 0x6FA, 0x6FF, 0x7F6, 0x7F7)},
		"other_tiles_note": "$6E7 option box, $6E8 red cursor box, $6E6 page arrow, $6F4/$6F5 battle panel dividers, $6F8-$6FA battle HP/TP glyphs, $6FF skill-uses mark, $7F6/$7F7 scroll arrow",
	}


def sprite_mappings(rom):
	out = {}
	for key, (a, label, n) in SPRITE_MAPPINGS.items():
		out[key] = {"label": label, "rom": hx(a), "bytes": rom[a:a + n].hex(" ")}
	return out


def battle_tables(rom):
	out = {}
	for key, (a, label, kind, n, note) in BATTLE_TABLES.items():
		vals = list(rom[a:a + n]) if kind == "b" else [word(rom, a + 2 * i) for i in range(n)]
		out[key] = {"values": vals, "label": label, "rom": hx(a), "note": note}
	return out


def enemy_positions(rom):
	"""Distinct enemy x layouts over every formation (enemy id, position byte pairs)."""
	sets = {}
	total = 0
	for a, label in FORMATION_BANKS:
		data, _ = kosinski(rom, a)
		i = 0
		while i < len(data):
			j = data.index(0xFF, i + 7)
			e = data[i:j + 1]
			pos = []
			k = 7
			while e[k] != 0xFF:
				pos.append(e[k + 1] & 0x7F)
				k += 2
			sets.setdefault(tuple(pos), 0)
			sets[tuple(pos)] += 1
			total += 1
			i = j + 1
	layouts = [{"enemies": len(p), "position_bytes": list(p), "x_centre_px": [8 * v for v in p], "formations": c}
		for p, c in sorted(sets.items(), key=lambda kv: (len(kv[0]), kv[0]))]
	return {"formations": total, "layouts": layouts,
		"src": "; ".join(src(label, rom=a) for a, label in FORMATION_BANKS),
		"rule": "screen x centre = 8 * (position & $7F); position bit 7 selects palette line 2; enemy art bottom at y 120 (loc_7960, loc_10ED4)"}


# ------------------------------------------------------------------ facts

def fact_index(area):
	return {f["path"]: f for f in FACTS[area]}


def fv(idx, path):
	return idx[path]["value"]


def resolve_values(rom, chars, v):
	"""Decode the ROM text references that stand in for UI strings."""
	if isinstance(v, dict):
		if "rom_text" in v:
			lines, _ = text_lines(rom, num(v["rom_text"]), chars)
			return dict(v, lines=[ln["text"] for ln in lines])
		if "rom_text_list" in v:
			a = num(v["rom_text_list"])
			out = []
			for _ in range(v["count"]):
				lines, dec = text_lines(rom, a, chars)
				out.append(" ".join(ln["text"] for ln in lines))
				a = dec["end"]
			return dict(v, lines=out)
		return {k: resolve_values(rom, chars, x) for k, x in v.items()}
	if isinstance(v, list):
		return [resolve_values(rom, chars, x) for x in v]
	return v


def facts_map(rom, chars, area, prefixes=None):
	out = {}
	for f in FACTS[area]:
		if prefixes and not f["path"].startswith(prefixes):
			continue
		e = {k: f[k] for k in ("value", "unit", "basis", "src", "note") if k in f}
		e["value"] = resolve_values(rom, chars, e["value"])
		out[f["path"]] = e
	return out


def index_list(spec):
	"""Window indices from the research notation ("$07-$2E", "2..6 (party 5..1)", "$DB / $E0")."""
	if isinstance(spec, int):
		return [spec]
	s = re.sub(r"\([^)]*\)", "", spec).split("=")[0]
	out = []
	for part in re.split(r"[/,+]", s):
		part = part.strip()
		if not part:
			continue
		m = re.match(r"(\$?[0-9A-Fa-f]+)\s*(?:-|\.\.)\s*(\$?[0-9A-Fa-f]+)$", part)
		if m:
			a, b = num(m.group(1)), num(m.group(2))
			out += list(range(a, b + 1))
		elif re.match(r"\$?[0-9A-Fa-f]+$", part):
			out.append(num(part))
	return out


def menu_screens(rom, chars, groups):
	out = {}
	for sid, s in MENUS["screens"].items():
		wins = []
		for w in s["windows"]:
			w = dict(w)
			g = groups[w.pop("group")]
			spec = w.pop("index")
			idxs = index_list(spec)
			refs = [g["entries"][i] for i in idxs if i < len(g["entries"])]
			for k in ("rect_cells", "w", "h", "x", "y"):
				w.pop(k, None)
			for k in ("options", "options_alone", "options_found_item"):
				if k in w:
					w[k] = resolve_values(rom, chars, w[k])
			win = {"id": refs[0]["id"] if refs else f"{g['label'][9:]}.{spec}", "role": w.pop("role")}
			if refs:
				win["rect"] = refs[0]["rect"]
				win["handler"] = refs[0]["handler"]
				if len(refs) > 1:
					win["variants"] = [{"id": r["id"], "rect": r["rect"]["tiles"]} for r in refs]
			win["index_spec"] = spec
			win.update(w)
			wins.append(win)
		scr = {k: v for k, v in s.items() if k != "windows"}
		scr["windows"] = wins
		out[sid] = scr
	return out


def battle_screen(rom, chars, tables):
	f = fact_index("battle")
	slot_cols = lambda key: [v // 2 for v in tables[key]["values"]]
	cmd, tech, skill, item, act = (slot_cols(k) for k in ("command_window_x", "tech_window_x", "skill_window_x", "item_window_x", "action_window_x"))
	panel = fv(f, "party_status.panel.rect_tiles")
	mo = fv(f, "command.main_options.rect_tiles")
	tr = fv(f, "message.transient.rect_tiles")
	res = fv(f, "end.results_window.rect_tiles")
	wins = [
		{"id": "battle.party_panel", "role": "party status panel (5 sections)", "rect": rect(panel["x"], panel["y"], panel["w"], panel["h"]),
			"palette": "window_battle", "dividers_cols": fv(f, "party_status.panel.dividers")["cols"],
			"src": [f["party_status.panel.rect_tiles"]["src"], f["party_status.panel.dividers"]["src"]]},
	]
	for slot in range(5):
		r = fv(f, f"party_status.member[{slot}].rect_tiles")
		wins.append({"id": f"battle.party_section.slot{slot}", "role": f"party slot {slot} status section interior",
			"rect": rect(r["x"], r["y"], r["w"], r["h"]),
			"anchors": {"name": {"col": r["x"], "row": r["y"], "max_chars": 4},
				"command_icon": {"col": r["x"] + 4, "row": r["y"], "w": 2, "h": 2},
				"hp_label": {"col": r["x"], "row": r["y"] + 2}, "hp_value": {"col": r["x"] + 3, "row": r["y"] + 2, "digits": 3, "align": "right", "pad": "blank"},
				"tp_label": {"col": r["x"], "row": r["y"] + 3}, "tp_value": {"col": r["x"] + 3, "row": r["y"] + 3, "digits": 3, "align": "right", "pad": "blank"}},
			"src": [f[f"party_status.member[{slot}].rect_tiles"]["src"], f["party_status.member.hp_value"]["src"]]})
	wins.append({"id": "battle.main_options", "role": "COMD / MACR / RUN", "rect": rect(mo["x"], mo["y"], mo["w"], mo["h"]),
		"text": {"origin_tiles": {"col": 6, "row": 6}, "cursor_col": 4, "row_step_tiles": 2,
			"lines": resolve_values(rom, chars, fv(f, "command.main_options.items")).get("lines")},
		"cursor": fv(f, "command.main_options.cursor"),
		"src": [f["command.main_options.rect_tiles"]["src"], f["command.main_options.text_origin"]["src"], f["command.main_options.items"]["src"]]})
	cw = fv(f, "command.char_window.rect_tiles")
	for name, cols, w, h, y, key in (("command", cmd, cw["w"], cw["h"], cw["y"], "command.char_window.rect_tiles"),
			("tech", tech, 12, 9, 12, "submenu.tech.rect_tiles"), ("skill", skill, 15, 9, 12, "submenu.skill.rect_tiles"),
			("item", item, 14, 9, 12, "submenu.item.rect_tiles"), ("action_name", act, 12, 3, 18, "message.defend.rect_tiles")):
		fr = fv(f, key)
		w, h, y = fr.get("w", w), fr.get("h", h), fr.get("y", y)
		wins.append({"id": f"battle.{name}", "role": f"{name} window, placed by party slot", "rect": rect(cols[0], y, w, h),
			"variants": [{"slot": s, "rect": {"x": c, "y": y, "w": w, "h": h}} for s, c in enumerate(cols)],
			"src": [f[key]["src"], src(tables[f'{name if name != "action_name" else "action"}_window_x']["label"], rom=num(tables[f'{name if name != "action_name" else "action"}_window_x']["rom"]))]})
	wins.append({"id": "battle.message", "role": "one-line battle message", "rect": rect(tr["x"], tr["y"], tr["w"], tr["h"]),
		"text": fv(f, "message.transient.text_origin"), "src": [f["message.transient.rect_tiles"]["src"]]})
	wins.append({"id": "battle.results", "role": "victory / level-up / defeat messages", "rect": rect(res["x"], res["y"], res["w"], res["h"]),
		"text": fv(f, "end.results_window.text_lines"), "src": [f["end.results_window.rect_tiles"]["src"]]})
	for i, r in enumerate(fv(f, "enemy.group_name_windows")["rect_tiles"]):
		wins.append({"id": f"battle.enemy_group_name.{i}", "role": "enemy group name", "rect": rect(r["x"], r["y"], r["w"], r["h"]),
			"src": [f["enemy.group_name_windows"]["src"]]})
	dmg = fv(f, "damage.box.rect_tiles")
	return {
		"mode": "battle", "plane": "A (VRAM $C000), background on plane B", "window_palette": "window_battle",
		"windows": wins,
		"damage_box": {"size_tiles": dmg, "position": fv(f, "damage.box.position"), "src": f["damage.box.position"]["src"]},
		"sprites": {
			"command_cursor": {"x_vdp_by_slot": tables["command_cursor_x"]["values"],
				"x_px_by_slot": [v - 128 for v in tables["command_cursor_x"]["values"]], "y_px": 160, "step_px": 24,
				"src": src(tables["command_cursor_x"]["label"], rom=num(tables["command_cursor_x"]["rom"]))},
			"ally_cursor": {"x_px": [v - 128 for v in tables["ally_cursor_x"]["values"]], "y_px": 208,
				"start_section_by_party_size": tables["ally_cursor_start"]["values"],
				"src": src(tables["ally_cursor_x"]["label"], rom=num(tables["ally_cursor_x"]["rom"]))},
			"enemy_cursor": fv(f, "target.enemy_cursor.position"),
		},
		"enemy_layouts": enemy_positions(rom),
		"facts": facts_map(rom, chars, "battle"),
	}


def dialogue_screen(rom, chars, groups):
	f = fact_index("dialogue")
	dg = groups["Dialogue"]["entries"]
	ev = groups["Event"]["entries"]
	box = dg[1]["rect"]["tiles"]
	org = fv(f, "dialogue.text_origin")
	return {
		"mode": "field",
		"windows": [
			{"id": dg[1]["id"], "role": "dialogue text box", "rect": dg[1]["rect"],
				"text": {"font": "dialogue", "origin_tiles": {"col": box["x"] + org["col"], "row": box["y"] + org["row"]},
					"origin_px": {"x": (box["x"] + org["col"]) * CELL, "y": (box["y"] + org["row"]) * CELL},
					"chars_per_line": fv(f, "dialogue.chars_per_line"), "lines_per_page": fv(f, "dialogue.lines_per_page"),
					"line_step_px": fv(f, "dialogue.line_spacing")["px_per_line"]},
				"open": fv(f, "dialogue.flow.open_mode"), "src": [dg[1]["src"], f["dialogue.text_origin"]["src"], f["dialogue.chars_per_line"]["src"]]},
			{"id": dg[2]["id"], "role": "portrait (field)", "rect": dg[2]["rect"], "portrait": fv(f, "portrait.window_field"), "src": [dg[2]["src"], f["portrait.window_field"]["src"]]},
			{"id": ev[4]["id"], "role": "portrait (cutscene)", "rect": ev[4]["rect"], "portrait": fv(f, "portrait.window_cutscene"), "src": [ev[4]["src"], f["portrait.window_cutscene"]["src"]]},
			{"id": dg[3]["id"], "role": "yes / no", "rect": dg[3]["rect"], "text": fv(f, "yesno.text"), "cursor": fv(f, "yesno.cursor"), "src": [dg[3]["src"], f["yesno.window"]["src"]]},
			{"id": dg[0]["id"], "role": "short message box (26x5)", "rect": dg[0]["rect"], "src": [dg[0]["src"]]},
		],
		"more_arrow": {"position": fv(f, "dialogue.more_arrow.sprite_pos"), "blink": FACT_OVERRIDES["blink"], "src": f["dialogue.more_arrow.sprite_pos"]["src"]},
		"text_speed": {"frames_per_char": "Message_Speed + 1 (setting 0..4 -> 1..5 frames)", "default_setting": fv(f, "text_speed.default"),
			"hold_fast_forward": fv(f, "text_speed.hold_fast_forward"), "src": f["text_speed.setting_values"]["src"]},
		"facts": facts_map(rom, chars, "dialogue"),
	}


def chrome_facts(rom, chars, prefixes):
	return facts_map(rom, chars, "chrome", prefixes)


def cursors(rom, chars, maps):
	c = facts_map(rom, chars, "chrome", ("cursor.",))
	return {
		"red": {"tile": "$6E8", "size_px": {"w": 8, "h": 8}, "palette_line": 2, "priority": True,
			"position": "sprite x = d0 - (camera_x & 7), y = d1 - (camera_y & 7) + 16 * option; screen = sprite - 128",
			"blink": FACT_OVERRIDES["blink"], "step_px": 16, "mapping": maps["red_cursor"],
			"src": src("FieldObj_RedCursor", 91765, 0x463DC)},
		"scroll_arrow": {"tiles": ["$7F6", "$7F7"], "size_px": {"w": 16, "h": 8}, "palette_line": 2, "blink": FACT_OVERRIDES["blink"],
			"positions_px": {"window_text": {"x": 240, "y": 202}, "dialogue": {"x": 264, "y": 202}}, "mapping": maps["scroll_arrow"],
			"src": src("FieldObj_ScrollTextArrow", 91741, 0x4638A)},
		"battle_command": {"mapping": maps["battle_command_cursor"], "size_px": {"w": 16, "h": 16}, "offset_px": {"x": -8, "y": -4},
			"frames": [{"tile": "$17C", "duration": 6}, {"tile": "$180", "duration": 6}], "palette_line": 3,
			"src": src("Mappings_ComdCursor", 70482, 0x369D0)},
		"facts": c,
	}


# Blink of FieldObj_RedCursor / FieldObj_ScrollTextArrow (ps4.asm:91741-91790): timer $19 counts down
# while non-negative (26 frames shown), then $F with $A added when hiding (26 hidden), then 16 shown.
FACT_OVERRIDES = {
	"blink": {"first_visible_frames": 26, "hidden_frames": 26, "visible_frames": 16,
		"src": "FieldObj_RedCursor:91765@$463DC move.w #$19,timer / move.w #$F,timer / addi.w #$A,timer"},
}


def animations(rom, chars):
	d = fact_index("dialogue")
	return {
		"window_open": fv(d, "window.anim.open"), "window_close": fv(d, "window.anim.close"),
		"render_mode_bits": fv(d, "window.anim.render_mode_bits"),
		"instant": fv(d, "window.which_open_instantly"),
		"battle_window_open": fv(fact_index("battle"), "windows.open_animation"),
		"battle_window_close": fv(fact_index("battle"), "windows.close_animation"),
		"src": [d["window.anim.open"]["src"], d["window.anim.close"]["src"], fact_index("battle")["windows.open_animation"]["src"]],
	}


def title_screens(rom, chars, groups):
	other = groups["Other"]["entries"]
	c = chrome_facts(rom, chars, ("title.", "sega.", "gameover."))
	return {
		"title": {"mode": "title", "windows": [{"id": e["id"], "role": role, "rect": e["rect"], "src": [e["src"]]} for e, role in
			zip(other, ["save slot 1", "save slot 2", "save slot 3", "menu (saves present)", "menu (no save)",
				"erase prompt", "erase YES/NO", "sound test help", "sound test number", "sound test title"])],
			"facts": {k: v for k, v in c.items() if k.startswith("title.")}},
		"sega": {"mode": "sega", "facts": {k: v for k, v in c.items() if k.startswith("sega.")}},
		"game_over": {"mode": "battle", "facts": {k: v for k, v in c.items() if k.startswith("gameover.")},
			"window": fv(fact_index("battle"), "end.defeat")},
	}


def citations(dis):
	cites = []
	for area, fl in FACTS.items():
		cites += [(area, f["path"], f.get("src")) for f in fl]
	for sid, s in MENUS["screens"].items():
		for w in s["windows"]:
			cites += [("menus", sid, c) for c in w.get("cites", [])]
	ok = [c for c in cites if dis.check_cite(c[2])]
	bad = [c for c in cites if not dis.check_cite(c[2])]
	return {"checked": len(cites), "label_found_at_or_before_line": len(ok),
		"unresolved": [{"area": a, "where": p, "src": s} for a, p, s in bad]}


def coverage():
	return {
		"window_tables": {"status": "complete", "basis": "rom_table", "note": "all 11 Window_Create groups, every entry, compared byte for byte with the disassembly"},
		"frames_palettes_fonts": {"status": "complete", "basis": "rom_table", "note": "tile pixels decoded from the ROM art; colours from the palette tables"},
		"dialogue": {"status": "complete", "basis": "code", "note": "box, origin, 32x2 text, page arrow, speed, portrait, yes/no; open/close animation"},
		"battle": {"status": "mostly complete", "basis": "code + rom_table", "note": "panel, commands, submenus, targets, enemy layouts, damage box, messages, timings; technique flashes and vehicle battles partial"},
		"field_menu": {"status": "complete for main, items, equip, status, tech, skill, order, talk, macro", "basis": "code + rom_table"},
		"system_save_options": {"status": "complete", "basis": "code + rom_table"},
		"shop_inn_chest": {"status": "complete", "basis": "code + rom_table", "note": "PS4 has no church or clinic service: the inn heals and revives"},
		"title_sega_game_over": {"status": "complete", "basis": "code + rom_table"},
		"level_up_rewards": {"status": "complete", "basis": "code", "note": "battle results window; see screens.battle.facts end.*"},
		"name_entry": {"status": "not in the game", "basis": "code"},
		"reference_frames": {"status": "reconstructed only", "note": "no emulator on this machine; --reference composes screens from the extracted tables"},
	}


# ------------------------------------------------------------------ PNG and reference screens

def write_png(path, w, h, rgb):
	raw = b"".join(b"\x00" + bytes(rgb[y * w * 3:(y + 1) * w * 3]) for y in range(h))

	def chunk(t, d):
		return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
	Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
		+ chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


class Canvas:
	def __init__(self, w=SCREEN_W, h=SCREEN_H, bg=(0, 0, 0)):
		self.w, self.h = w, h
		self.px = bytearray(bytes(bg) * (w * h))

	def put(self, x, y, c):
		if 0 <= x < self.w and 0 <= y < self.h:
			i = (y * self.w + x) * 3
			self.px[i:i + 3] = bytes(c)

	def tile(self, cx, cy, pixels, pal, hflip=False, vflip=False, transparent=True):
		for y, row in enumerate(pixels):
			for x, v in enumerate(row):
				if v == 0 and transparent:
					continue
				xx = len(row) - 1 - x if hflip else x
				yy = len(pixels) - 1 - y if vflip else y
				self.put(cx + xx, cy + yy, pal[v])

	def outline(self, r, c):
		x, y, w, h = r["x"], r["y"], r["w"], r["h"]
		for i in range(w):
			self.put(x + i, y, c)
			self.put(x + i, y + h - 1, c)
		for j in range(h):
			self.put(x, y + j, c)
			self.put(x + w - 1, y + j, c)

	def save(self, path):
		write_png(path, self.w, self.h, self.px)


def pal_rgb(p):
	return [tuple(c["rgb8"]) for c in p["colours"]]


def draw_window(cv, tiles, t, pal):
	x0, y0, w, h = t["x"], t["y"], t["w"], t["h"]
	for j in range(h):
		for i in range(w):
			top, bot, left, right = j == 0, j == h - 1, i == 0, i == w - 1
			if (top or bot) and (left or right):
				n, hf, vf = 0x6E9, right, bot
			elif top or bot:
				n, hf, vf = 0x6EA, False, bot
			elif left or right:
				n, hf, vf = 0x6F3, right, False
			else:
				n, hf, vf = 0x680, False, False
			cv.tile((x0 + i) * CELL, (y0 + j) * CELL, tiles[n], pal, hf, vf, transparent=False)


def draw_text(cv, tiles, rom, a, col, row, pal):
	dec = decode_window_text(rom, a, {})
	for (c, r), b in dec["cells"].items():
		hf = bool(b & 0x1000)
		b &= 0xFF
		n = WINDOW_TILE_BASE + b + (0xC0 if b >= 0x80 else 0)
		if n in tiles:
			cv.tile((col + c) * CELL, (row + r) * CELL, tiles[n], pal, hf, transparent=False)


def draw_bytes(cv, tiles, data, col, row, pal):
	for i, b in enumerate(data):
		cv.tile((col + i) * CELL, row * CELL, tiles[WINDOW_TILE_BASE + b], pal, transparent=False)


def reference_screens(out, rom, tiles, pals, groups, screens, chars):
	ref = out / "reference"
	ref.mkdir(parents=True, exist_ok=True)
	field = pal_rgb(pals["window_field"])
	battle = pal_rgb(pals["window_battle"])
	guide = (255, 0, 255)
	g = lambda gid, i: groups[gid]["entries"][i]["rect"]["tiles"]
	written = []

	# Field menu: options, meseta, party panel for a party of five; red cursor on ITEM.
	cv = Canvas()
	draw_window(cv, tiles, g("Menu", 0), field)
	draw_text(cv, tiles, rom, 0x2A9F7E, g("Menu", 0)["x"] + 1, g("Menu", 0)["y"] + 1, field)
	draw_window(cv, tiles, g("Menu", 1), field)
	draw_text(cv, tiles, rom, 0x2A9FF6, g("Menu", 1)["x"] + 1, g("Menu", 1)["y"] + 1, field)
	draw_window(cv, tiles, g("Menu", 2), field)
	cv.tile(40, 24, tiles[0x6E8], field)
	cv.save(ref / "field_menu_reconstructed.png")
	written.append("field_menu_reconstructed.png")

	# Dialogue: text box, field portrait box, text area guide, page arrow.
	d = screens["dialogue"]
	cv = Canvas()
	box = d["windows"][0]
	draw_window(cv, tiles, box["rect"]["tiles"], field)
	draw_window(cv, tiles, d["windows"][1]["rect"]["tiles"], field)
	o = box["text"]["origin_px"]
	cv.outline({"x": o["x"], "y": o["y"], "w": box["text"]["chars_per_line"] * 8, "h": box["text"]["lines_per_page"] * 16}, guide)
	arrow = d["more_arrow"]["position"]["screen_px"]
	cv.tile(arrow["x"], arrow["y"], tiles[0x7F6], field)
	cv.tile(arrow["x"] + 8, arrow["y"], tiles[0x7F7], field)
	draw_window(cv, tiles, d["windows"][3]["rect"]["tiles"], field)
	draw_text(cv, tiles, rom, 0x2AA126, d["windows"][3]["rect"]["tiles"]["x"] + 1, d["windows"][3]["rect"]["tiles"]["y"] + 1, field)
	cv.save(ref / "dialogue_reconstructed.png")
	written.append("dialogue_reconstructed.png")

	# Battle: party panel with dividers, main options, command window of slot 0, cursors.
	b = screens["battle"]
	cv = Canvas()
	wins = {w["id"]: w for w in b["windows"]}
	pr = wins["battle.party_panel"]["rect"]["tiles"]
	draw_window(cv, tiles, pr, battle)
	for c in wins["battle.party_panel"]["dividers_cols"]:
		for j in range(pr["h"]):
			n = 0x6F4 if j in (0, pr["h"] - 1) else 0x6F5
			cv.tile(c * CELL, (pr["y"] + j) * CELL, tiles[n], battle, vflip=j == pr["h"] - 1, transparent=False)
	for slot in range(5):
		a = wins[f"battle.party_section.slot{slot}"]["anchors"]
		cv.tile(a["hp_label"]["col"] * CELL, a["hp_label"]["row"] * CELL, tiles[0x6F8], battle, transparent=False)
		cv.tile((a["hp_label"]["col"] + 1) * CELL, a["hp_label"]["row"] * CELL, tiles[0x6F9], battle, transparent=False)
		cv.tile(a["tp_label"]["col"] * CELL, a["tp_label"]["row"] * CELL, tiles[0x6FA], battle, transparent=False)
		cv.tile((a["tp_label"]["col"] + 1) * CELL, a["tp_label"]["row"] * CELL, tiles[0x6F9], battle, transparent=False)
	mo = wins["battle.main_options"]
	draw_window(cv, tiles, mo["rect"]["tiles"], battle)
	a = 0x27E6E8
	for k in range(3):
		dec = decode_window_text(rom, a, {})
		for (c, r), byte in dec["cells"].items():
			cv.tile((4 + c) * CELL, (6 + 2 * k) * CELL, tiles[WINDOW_TILE_BASE + byte], battle, transparent=False)
		a = dec["end"]
	cmdw = wins["battle.command"]["rect"]["tiles"]
	draw_window(cv, tiles, cmdw, battle)
	for lay in b["enemy_layouts"]["layouts"]:
		if lay["enemies"] == 4:
			for x in lay["x_centre_px"]:
				cv.outline({"x": x - 16, "y": 88, "w": 32, "h": 32}, guide)
	cv.save(ref / "battle_reconstructed.png")
	written.append("battle_reconstructed.png")

	# Title menu with saves present.
	cv = Canvas()
	t = g("Other", 3)
	draw_window(cv, tiles, t, field)
	draw_text(cv, tiles, rom, 0x2A9EE0, t["x"] + 1, t["y"] + 1, field)
	cv.tile(112, 88, tiles[0x6E8], field)
	cv.save(ref / "title_menu_reconstructed.png")
	written.append("title_menu_reconstructed.png")
	return written


def art_sheets(out, tiles, win, font, rom, art, pals):
	d = out / "art"
	d.mkdir(parents=True, exist_ok=True)
	field = pal_rgb(pals["window_field"])
	cv = Canvas(16 * 8, 8 * 8)
	for i in range(128):
		cv.tile((i % 16) * 8, (i // 16) * 8, win[i], field, transparent=False)
	cv.save(d / "window_tiles.png")
	cv = Canvas(16 * 8, ((len(font) + 15) // 16) * 8)
	for i, t in enumerate(font):
		cv.tile((i % 16) * 8, (i // 16) * 8, t, field, transparent=False)
	cv.save(d / "menu_font.png")
	dl = art["dialogue_font"]
	gl = glyphs_1bpp(rom, dl["rom"], dl["size"] // 16)
	cv = Canvas(16 * 8, ((len(gl) + 15) // 16) * 16)
	for i, t in enumerate(gl):
		cv.tile((i % 16) * 8, (i // 16) * 16, t, field, transparent=False)
	cv.save(d / "dialogue_font.png")
	return ["art/window_tiles.png", "art/menu_font.png", "art/dialogue_font.png"]


# ------------------------------------------------------------------ main

def main():
	ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
	ap.add_argument("--disasm", type=Path, required=True, help="ps4disasm directory (revision = 1)")
	ap.add_argument("--rom", type=Path, default=REPO / "source-material/usa/psiv-usa.md")
	ap.add_argument("--out", type=Path, default=REPO / "source-material/import/ui")
	ap.add_argument("--reference", action="store_true", help="also write reconstructed reference screens")
	args = ap.parse_args()
	rom = load_rom(args.rom)
	dis = Disasm(args.disasm)
	win_chars = charset(dis.root / "general/tables/wincharset.asm")
	groups = window_groups(rom, dis)
	pals = palettes(rom)
	art = locate_art(rom, dis)
	tiles, win, font = vram_tiles(rom, art)
	tables = battle_tables(rom)
	maps = sprite_mappings(rom)
	screens = {
		"dialogue": dialogue_screen(rom, win_chars, groups),
		"battle": battle_screen(rom, win_chars, tables),
	}
	screens.update(menu_screens(rom, win_chars, groups))
	screens.update(title_screens(rom, win_chars, groups))
	screens["name_entry"] = {"exists": False, **{k: v for k, v in MENUS["name_entry"].items() if k != "exists"}}
	screens["place_name"] = {"mode": "field", "windows": [{"id": e["id"], "rect": e["rect"], "src": [e["src"]]} for e in groups["PlaceName"]["entries"]],
		"facts": facts_map(rom, win_chars, "dialogue", ("placename.",))}
	screens["narration"] = {"mode": "field", "facts": facts_map(rom, win_chars, "dialogue", ("narration.",))}
	doc = {
		"format": "psiv-original-ui", "version": 1,
		"generated_by": "tools/import/extract_ui.py",
		"source": {"rom_sha1": ROM_SHA1, "disassembly": "ps4disasm, revision = 1 (USA)",
			"citation": "Label:line@$ROM = label in ps4.asm, its line in that file, and the ROM address (of the table entry, or of the routine that holds the instruction)"},
		"logical_resolution": {"w": SCREEN_W, "h": SCREEN_H}, "cell": {"w": CELL, "h": CELL}, "grid": {"cols": 40, "rows": 28},
		"conventions": {
			"rect": "rect.tiles = frame rectangle in 8x8 cells (x, y = top-left cell; w, h include the frame); rect.px = the same in pixels of the 320x224 screen",
			"window_table": "table_bytes = width-1, height-1, x, y as stored; the frame drawn is (width+1) x (height+1) cells",
			"camera": "field windows sit on plane A, which scrolls: on screen they move by -(camera & 7) px, and the cursor sprites subtract the same amount",
			"sprites": "sprite coordinates in the game are VDP (128,128 = screen top-left); *_px values here are screen pixels",
			"time": "frames at 60 Hz (NTSC)",
			"basis": "rom_table = read from a ROM table at run time; code = immediate or computation read in the cited routine; inferred = interpretation, see note",
			"menu_text": MENUS["conventions"],
		},
		"palettes": pals,
		"fonts": fonts(rom, dis, art, tiles, font),
		"frames": frames(tiles),
		"cursors": cursors(rom, win_chars, maps),
		"animations": animations(rom, win_chars),
		"window_groups": groups,
		"screens": screens,
		"chrome_facts": chrome_facts(rom, win_chars, ("art.", "frame.", "palette.", "glyph.")),
		"coverage": coverage(),
		"open_questions": OPEN_QUESTIONS,
		"verification": citations(dis),
	}
	args.out.mkdir(parents=True, exist_ok=True)
	doc["files"] = art_sheets(args.out, tiles, win, font, rom, art, pals)
	if args.reference:
		doc["files"] += ["reference/" + n for n in reference_screens(args.out, rom, tiles, pals, groups, screens, win_chars)]
	path = args.out / "original-ui.json"
	path.write_text(json.dumps(doc, indent="\t", ensure_ascii=False) + "\n")
	v = doc["verification"]
	n = sum(len(g["entries"]) for g in groups.values())
	print(f"wrote {path}: {len(groups)} window groups ({n} windows), {len(screens)} screens, "
		f"{v['label_found_at_or_before_line']}/{v['checked']} citations resolved")
	return 0


# ------------------------------------------------------------------ knowledge base
# Read from the disassembly by hand. Each entry: path, value, basis, note and src
# (Label:line@$ROM). UI strings are not stored: {"rom_text": "$addr"} entries are
# decoded from the ROM at run time.

FACTS = {
	"battle": [
		{"path": "layering.plane_a_vram", "value": {"vram": "$C000", "size_cells": {"w": 64, "h": 32}}, "basis": "code", "note": "Reg $8230 sets Plane A at VRAM $C000; reg $9001 (line 290) = 64x32 planes. GameMode_LoadBattle never rewrites regs 2/3/4/$11/$12.", "src": "VDPInitValues:277@$2CA"},
		{"path": "layering.plane_b_vram", "value": {"vram": "$E000"}, "basis": "code", "note": "Reg $8407 sets Plane B at VRAM $E000.", "src": "VDPInitValues:279@$2CC"},
		{"path": "layering.window_plane", "value": "unused (reg $9100/$9200 = 0, window disabled)", "basis": "code", "note": "Window H/V base 0 => no window plane area; battle code never writes $91/$92.", "src": "VDPInitValues:292@$2D9"},
		{"path": "layering.plane_a_contents", "value": "status panel, all battle windows/menus, enemy bodies, party bodies, damage numbers, enemy-name windows", "basis": "code", "note": "Battle frame DMAs Plane_A_Buffer ($FFFF8000, line 2055 of constants) to $C000 every frame via DMA_PlaneA (line 84508). Enemy and character bodies are Enigma tilemaps written into the Plane A buffer (loc_10ED4 line 23686, loc_8684 line 12892), not sprites.", "src": "GameMode_Battle:973@$93A"},
		{"path": "layering.plane_b_contents", "value": "battle background", "basis": "code", "note": "Background Enigma map decompressed into Plane_B_Buffer ($FFFF9000), sent to $E000 by DMA_PlaneB.", "src": "Battle_SetupBackground:10164@$6BFC"},
		{"path": "layering.sprites", "value": "cursors (command/enemy/ally) and technique/attack effect objects; sprite tiles from VRAM $2F80 (tile $17C), palette 3, priority", "basis": "code", "note": "$1E=$2F80 (tile base), $13=$60 (palette 3), render_flags bit4 = priority (Battle_FillSpriteAttributes line 70386-70392).", "src": "BattleObj_ComdCursor:70456@$36974"},
		{"path": "layering.scroll_mode", "value": {"hscroll": "full screen", "vscroll": "full screen"}, "basis": "code", "note": "Reg $8B00; battle code only switches to $8B03 for certain effect objects (e.g. loc_B05E line 16859).", "src": "VDPInitValues:286@$2D3"},
		{"path": "layering.intro_slide", "value": {"plane_a_start_vscroll": -224, "plane_b_start_vscroll": 224, "step_px_per_frame": 16, "steps": 14, "direction": "Plane A slides up from below, Plane B slides down from above"}, "basis": "code", "note": "loc_6B20 sets Camera_Y_Pos_FG=$FF20, Camera_Y_Pos_BG=$E0, counter $FFFF4104=$E; loc_6BA4 (line 10096) adds/subtracts $10 per frame and DMAs 2 rows of each plane per step. Runs alongside a fade from all-white ($EEE, lines 9911-9916 and 10052-10057) to the battle palette (each 4-bit channel -1 per frame).", "src": "GameMode_LoadBattle:10058@$6B20"},
		{"path": "layering.enemy_area", "value": {"rows": "0-14", "bottom_edge_px": 120, "x_anchor": "enemy X = horizontal centre"}, "basis": "code", "note": "Enemy map anchored at $FFFF8780 (row 15) + (X-$80)/4 bytes; top-left = anchor - w cells - h rows, map is 2w x h cells (w,h bytes from per-enemy table loc_27F3BC). So enemy art occupies rows 15-h..14, cols X/8-w .. X/8+w-1.", "src": "loc_10ED4:23709@$10ED4"},
		{"path": "layering.party_bodies", "value": {"rect_tiles_each": {"w": 6, "h": 6}, "row": 15, "slot_col": {"slot0": 17, "slot1": 11, "slot2": 23, "slot3": 5, "slot4": 29}, "slot_x_vdp": {"slot0": 288, "slot1": 240, "slot2": 336, "slot3": 192, "slot4": 384}, "slot_x_screen_centre": {"slot0": 160, "slot1": 112, "slot2": 208, "slot3": 64, "slot4": 256}}, "basis": "code", "note": "loc_8684..loc_86C4 write a 6x6 Enigma map at $FFFF87A2/$8796/$87AE/$878A/$87BA and store fighter X ($C) $120/$F0/$150/$C0/$180. Drawn when the member inputs a command or acts (Character_SetupCommands/Character_Draw), and rows 15-20 are cleared after each action (loc_66B8 line 9716-9720).", "src": "loc_8684:12892@$8684"},
		{"path": "layering.party_status_panel_rows", "value": {"rows": "21-26", "y_px": "168-215"}, "basis": "code", "note": "Panel map copied to $FFFF8A84 = row 21, col 2.", "src": "loc_7382:10990@$7382"},
		{"path": "party_status.panel.rect_tiles", "value": {"x": 2, "y": 21, "w": 36, "h": 6}, "unit": "tiles", "basis": "code", "note": "Battle_SetupWindow d1=$24 (width incl. frame), d2=6, then PlaneMapToRAM to $FFFF8A84 ($A84 = row 21*$80 + col 2*2).", "src": "loc_7382:10987@$7382"},
		{"path": "party_status.panel.frame_tiles", "value": {"corner_tl": "$E6E9", "corner_tr": "$EEE9", "corner_bl": "$F6E9", "corner_br": "$FEE9", "top_edge": "$E6EA", "bottom_edge": "$F6EA", "left_side": "$E6F3", "right_side": "$EEF3", "fill": "$E680"}, "basis": "code", "note": "All battle windows: priority + palette 3 (field windows use palette 2). Flips via ori $800 (H) / $1000 (V) at lines 309899-309928.", "src": "Battle_SetupWindow:309866@$27DAF6"},
		{"path": "party_status.panel.dividers", "value": {"cols": [9, 16, 23, 30], "rows": "21-26", "tiles": {"top": "$E6F4", "middle": "$E6F5", "bottom": "$F6F4"}}, "basis": "code", "note": "Start $FFFF8A92 (row 21 col 9), +$E bytes (7 cells) per divider, 1 top + 4 middle + 1 bottom tile (loc_73EA line 11002).", "src": "loc_7382:10992@$7382"},
		{"path": "party_status.section_order_left_to_right", "value": ["slot3", "slot1", "slot0", "slot2", "slot4"], "basis": "code", "note": "Party slot 0 (leader) is drawn in the middle section; slot1 left of it, slot2 right, slot3 far left, slot4 far right. Matches ally-cursor mapping loc_D94/loc_D9A (line 1427-1435).", "src": "Battle_DrawCommandIcons:11061@$74A2"},
		{"path": "party_status.member[0].rect_tiles", "value": {"x": 17, "y": 22, "w": 6, "h": 4}, "unit": "tiles", "basis": "code", "note": "Interior of the section for party slot 0; base address $8B22 = row 22, col 17.", "src": "Battle_DrawCommandIcons:11061@$74A2"},
		{"path": "party_status.member[1].rect_tiles", "value": {"x": 10, "y": 22, "w": 6, "h": 4}, "unit": "tiles", "basis": "code", "note": "Interior of the section for party slot 1; base address $8B14 = row 22, col 10.", "src": "Battle_DrawCommandIcons:11063@$74A2"},
		{"path": "party_status.member[2].rect_tiles", "value": {"x": 24, "y": 22, "w": 6, "h": 4}, "unit": "tiles", "basis": "code", "note": "Interior of the section for party slot 2; base address $8B30 = row 22, col 24.", "src": "Battle_DrawCommandIcons:11065@$74A2"},
		{"path": "party_status.member[3].rect_tiles", "value": {"x": 3, "y": 22, "w": 6, "h": 4}, "unit": "tiles", "basis": "code", "note": "Interior of the section for party slot 3; base address $8B06 = row 22, col 3.", "src": "Battle_DrawCommandIcons:11067@$74A2"},
		{"path": "party_status.member[4].rect_tiles", "value": {"x": 31, "y": 22, "w": 6, "h": 4}, "unit": "tiles", "basis": "code", "note": "Interior of the section for party slot 4; base address $8B3E = row 22, col 31.", "src": "Battle_DrawCommandIcons:11069@$74A2"},
		{"path": "party_status.member.name", "value": {"dx": 0, "dy": 0, "max_chars": 4, "tile": "$680+char + status palette"}, "basis": "code", "note": "Name read from Character_Stats+0 and drawn at section base (row 22). Char codes <$80 -> tile $680+code; $80-$EF -> $740+code; $FE/$FF end. 4 chars max is inferred from the icon at dx=4.", "src": "loc_27DB9C:309955@$27DB9C"},
		{"path": "party_status.member.command_icon", "value": {"dx": 4, "dy": 0, "w": 2, "h": 2}, "basis": "code", "note": "Writes $8(a1),$A(a1),$88(a1),$8A(a1): cols base+4..5, rows 22-23. Icon = last chosen command or status: table loc_771C.", "src": "loc_75D8:11179@$75D8"},
		{"path": "party_status.member.hp_label", "value": {"dx": 0, "dy": 2, "tiles": ["$6F8", "$6F9", "$7F3"]}, "basis": "code", "note": "Row 24: tiles $6F8,$6F9 (HP glyphs) then $7F3, each + status palette.", "src": "Battle_DrawCommandIcons:11125@$74A2"},
		{"path": "party_status.member.hp_value", "value": {"dx": 3, "dy": 2, "digits": 3, "align": "right", "pad": "blank tile $E680", "max": 999, "digit_tile_0": "$7E4", "negative": "clamped to 0"}, "basis": "code", "note": "d0 += $7E3, digit n tile = $7E4+n (+palette); hundreds blank if value<=99, tens blank if value<=9 (310081, 310093). curr_hp clamped at line 11134-11137.", "src": "loc_27DC62:310030@$27DC62"},
		{"path": "party_status.member.tp_label", "value": {"dx": 0, "dy": 3, "tiles": ["$6FA", "$6F9", "$7F3"]}, "basis": "code", "note": "Row 25: $6FA,$6F9 (TP glyphs) then $7F3.", "src": "Battle_DrawCommandIcons:11142@$74A2"},
		{"path": "party_status.member.tp_value", "value": {"dx": 3, "dy": 3, "digits": 3, "align": "right", "pad": "blank tile $E680", "max": 999, "digit_tile_0": "$7E4"}, "basis": "code", "note": "curr_tp (stats+$12) clamped at 0 (11152-11154) then loc_27DC62.", "src": "Battle_DrawCommandIcons:11151@$74A2"},
		{"path": "party_status.member.level_shown", "value": False, "basis": "code", "note": "No level is drawn in battle; only name, icon, HP, TP.", "src": "Battle_DrawCommandIcons:11055@$74A2"},
		{"path": "party_status.member.redraw", "value": "every frame", "basis": "code", "note": "GameMode_Battle calls Battle_DrawCommandIcons each frame, so values update live.", "src": "GameMode_Battle:949@$93A"},
		{"path": "party_status.member.status_palette", "value": {"normal": {"tile_bits": "$E000", "palette_line": 3}, "poisoned(bit0)": {"tile_bits": "$8000", "palette_line": 0}, "paralyzed_or_asleep(mask $2A)": {"tile_bits": "$A000", "palette_line": 1}, "dead(mask $44)": {"tile_bits": "$C000", "palette_line": 2}}, "basis": "code", "note": "Name, HP/TP labels and digits use this palette; blanks and icons stay palette 3. Priority: dead > paralyzed/asleep > poisoned.", "src": "Battle_DrawCommandIcons:11088@$74FA"},
		{"path": "party_status.member.status_text_colours", "value": {"line3_c14": "$600", "line3_c15": "$EEE", "line0_c15": "$2CE", "line1_c15": "$CC4", "line2_c15": "$62E", "lines0-2_c14": "$600"}, "basis": "code", "note": "Mega Drive $0BGR values. Assumes the font uses colour 14 as shade and 15 as ink (inferred): normal white, poisoned orange-yellow ($2CE), paralysed/asleep cyan ($CC4), dead red-pink ($62E).", "src": "loc_7634:11230@$7634"},
		{"path": "party_status.member.status_icon", "value": {"paralyzed": 6, "asleep": 7, "dead": 8, "empty_slot": 9}, "basis": "code", "note": "Command byte forced to 8 for mask $44, 7 for asleep (bit3/bit5), 6 for paralyzed (bit1 wins); a live member with no ailment and command >5 resets to 0.", "src": "Battle_DrawCommandIcons:11091@$74FA"},
		{"path": "party_status.empty_slot", "value": {"icon": 9, "labels": "HP/TP labels drawn, no numbers", "palette": 3}, "basis": "code", "note": "Slots with no member still show the section frame and HP/TP labels.", "src": "loc_75F8:11185@$75F8"},
		{"path": "command.main_options.rect_tiles", "value": {"x": 3, "y": 5, "w": 8, "h": 7}, "unit": "tiles", "basis": "code", "note": "Battle_SetupWindow d1=8 d2=7, created at $FFFF8286 (row 5, col 3).", "src": "Battle_OpenMainOptions:1906@$117E"},
		{"path": "command.main_options.items", "value": {"rom_text_list": "$27E6E8", "count": 3}, "basis": "rom_table", "note": "USA strings; each starts with byte $67 = tile $6E7 (blue cursor tile) then a space. Located by label name and bytes 67 00 03 0F 0D 04 FF in ROM.", "src": "loc_27E6E8:311316@$27E6E8"},
		{"path": "command.main_options.text_origin", "value": {"cursor_col": 4, "text_col": 6, "rows": [6, 8, 10]}, "basis": "code", "note": "Text at $0308 (row 6 col 4) and +$100 (2 rows) per item; cursor tile occupies col 4, space col 5, letters from col 6.", "src": "Battle_OpenMainOptions:1862@$117E"},
		{"path": "command.main_options.cursor", "value": {"type": "tile in Plane A", "blue": "$E6E7", "red": "$E6E8", "red_frames": 25, "blue_frames": 15, "red_while_button_held": True, "wrap": True}, "basis": "code", "note": "Up/Down move by $100 (2 rows) with wrap (1581-1597). Blink timer $FFFF41D2: $19 frames red, $F frames blue (1604-1610). Holding any button shows red.", "src": "Battle_UpdateRedCursor2:1572@$EE2"},
		{"path": "command.main_options.result", "value": {"COMD": "Battle_Routine 8", "MACR": "Battle_Routine $A (refused if only 1 member)", "RUN": "Battle_Routine $C"}, "basis": "code", "note": "Routine = index*2+8; MACR check at 1922-1925.", "src": "Battle_MainOptionSelected:1951@$127C"},
		{"path": "command.char_window.rect_tiles", "value": {"w": 16, "h": 4, "y": 17, "x_by_slot": {"slot0": 3, "slot1": 15, "slot2": 9, "slot3": 9, "slot4": 15}}, "unit": "tiles", "basis": "rom_table", "note": "Base $FFFF8880 (row 17) + byte table loc_17A4 = $06,$1E,$12,$12,$1E (bytes; /2 = cols) indexed by party slot (Battle_Total_Comd_Input). ROM $17A4 verified.", "src": "loc_178A:2386@$178A"},
		{"path": "command.char_window.icons", "value": {"order": ["ATTACK", "TECH", "SKILL", "ITEM", "DEFEND"], "dx": [1, 4, 7, 10, 13], "dy": 1, "size": {"w": 2, "h": 2}}, "basis": "code", "note": "Offsets $82,$88,$8E,$94,$9A from window origin. Attack hidden if no weapon (only shields/empty hands), Tech/Skill/Item hidden when the list is empty; the slot stays blank but keeps its cursor position.", "src": "Battle_OpenCharComd:2128@$145A"},
		{"path": "command.char_window.icon_tiles", "value": {"ATTACK": ["$E15E", "$E15F", "$E16E", "$E16F"], "TECH": ["$E160", "$E161", "$E170", "$E171"], "SKILL": ["$E162", "$E962", "$F162", "$F962"], "ITEM": ["$E163", "$E164", "$E172", "$E173"], "DEFEND": ["$E165", "$E166", "$E174", "$E974"], "none(0)": ["$E167", "$E168", "$E175", "$E176"], "paralyzed(6)": ["$E169", "$E16A", "$E177", "$E178"], "asleep(7)": ["$E16B", "$E16C", "$E179", "$E17A"], "dead(8)": ["$E16D", "$E96D", "$E17B", "$E97B"], "empty(9)": ["$F17B", "$F97B", "$E17B", "$E97B"]}, "basis": "rom_table", "note": "Order TL,TR,BL,BR; same table feeds the status-panel icon (index = command byte). ROM bytes at $771C verified.", "src": "loc_771C:11255@$771C"},
		{"path": "command.cursor_sprite.position", "value": {"y_vdp": 288, "y_screen": 160, "x_vdp_base_by_slot": {"slot0": 168, "slot1": 264, "slot2": 216, "slot3": 216, "slot4": 264}, "x_screen_base_by_slot": {"slot0": 40, "slot1": 136, "slot2": 88, "slot3": 88, "slot4": 136}, "x_step_px": 24}, "basis": "rom_table", "note": "$2E=$120 (line 70459); $3C from table (ROM $369C6, found by bytes 00A8 0108 00D8 00D8 0108); X = base + 24*index (Battle_CharCommand 2201-2207). Base equals centre of the first icon (window col+1).", "src": "Battle_ComdCursorInitPos:70472@$369C6"},
		{"path": "command.cursor_sprite.mapping", "value": {"pieces": 1, "size": "2x2 cells (16x16)", "y_offset": -4, "x_offset": -8, "frames": [{"tile": "$17C", "duration": 6}, {"tile": "$180", "duration": 6}], "flip": "none", "palette": 3, "priority": True}, "basis": "rom_table", "note": "Piece bytes FC 05 00 00 F8 F8 / FC 05 00 04 F8 F8 (ROM $369D6/$369DE). Screen box = (x-8, y-4)..(x+7, y+11), i.e. y 156-171, overlapping the window bottom under the icon.", "src": "Mappings_ComdCursor:70482@$369D0"},
		{"path": "command.cursor_sprite.movement", "value": {"keys": "Left/Right", "count": 5, "wrap": True, "cancel": "back to previous member (routine $A)"}, "basis": "code", "note": "d1=4 (Battle_CharCommand line 2198). Index kept per member in Battle_Char_Comd_Index. After choosing, cursor becomes BattleObj_ComdCursorFixed (static frame 0).", "src": "Battle_UpdateCursor:70631@$36B02"},
		{"path": "command.flow", "value": "main options (COMD/MACR/RUN) -> per member (slot0..4, skipping incapacitated) command window -> optional submenu/target -> next member", "basis": "code", "note": "BattleRoutines2 table lines 1138-1204.", "src": "RunBattleRoutines2:1137@$AE2"},
		{"path": "submenu.tech.rect_tiles", "value": {"w": 12, "h": 9, "y": 12, "x_by_slot": {"slot0": 4, "slot1": 16, "slot2": 10, "slot3": 10, "slot4": 16}}, "unit": "tiles", "basis": "rom_table", "note": "$FFFF8600 (row 12) + loc_19D0 bytes $08,$20,$14,$14,$20 (ROM $19D0 verified).", "src": "loc_199E:2563@$199E"},
		{"path": "submenu.tech.layout", "value": {"rows_per_page": 4, "columns": 1, "entry_rows_dy": [1, 3, 5, 7], "cursor_dx": 1, "name_dx": 3, "tp_cost_dx": 8, "tp_cost_digits": 3, "tp_digit_tile_0": "$7DA", "max_pages": 4}, "basis": "code", "note": "Cursor tile $66E7 at $82/$182/$282/$382; name at cursor+4 bytes; cost at name+$A bytes via loc_27DC7A (3 digits, right aligned, blanks $E680). Unusable (TP too low) techs drawn with palette 2 ($C000).", "src": "loc_18F2:2506@$18F2"},
		{"path": "submenu.skill.rect_tiles", "value": {"w": 15, "h": 9, "y": 12, "x_by_slot": {"slot0": 4, "slot1": 16, "slot2": 10, "slot3": 10, "slot4": 16}}, "unit": "tiles", "basis": "rom_table", "note": "loc_1D5E bytes $08,$20,$14,$14,$20.", "src": "loc_1D2C:2905@$1D2C"},
		{"path": "submenu.skill.layout", "value": {"rows_per_page": 4, "entry_rows_dy": [1, 3, 5, 7], "cursor_dx": 1, "name_dx": 3, "uses_symbol_dx": 11, "uses_symbol_tile": "$6FF", "uses_digits_dx": 12, "uses_digits": 2, "max_pages": 2}, "basis": "code", "note": "3-digit field at name+$10 bytes, then hundreds cell overwritten by tile $6FF (+palette) at line 2897. Skills with 0 uses or needing a weapon drawn palette 2.", "src": "loc_1CC8:2893@$1CC8"},
		{"path": "submenu.item.rect_tiles", "value": {"w": 14, "h": 9, "y": 12, "x_by_slot": {"slot0": 4, "slot1": 16, "slot2": 10, "slot3": 10, "slot4": 16}}, "unit": "tiles", "basis": "rom_table", "note": "loc_2154 bytes $08,$20,$14,$14,$20.", "src": "loc_2122:3288@$2122"},
		{"path": "submenu.item.layout", "value": {"rows_per_page": 4, "entry_rows_dy": [1, 3, 5, 7], "cursor_dx": 1, "name_dx": 3, "numbers": "none", "max_pages": 11, "order": "4 equipped items first, then inventory (40)"}, "basis": "code", "note": "Pages at $FFFF3600..$FFFF4000 (loc_215A). Items already queued in this turn's macro slots shown palette 2.", "src": "loc_204E:3200@$204E"},
		{"path": "submenu.paging", "value": {"more_right_tile": "$6EE6 (hflip arrow) at top-right frame corner", "more_left_tile": "$66E6 at top-left frame corner", "keys": "Right/Left only when that arrow is present", "index_change": "(idx & ~3) +/- 4", "next_anim": "window re-opens from width 2", "prev_anim": "previous page drawn, empty frame shrinks over it"}, "basis": "code", "note": "Arrow written at $16 (tech, col 11), $1C (skill, col 14), $1A (item, col 13); checked via low byte $E6 (2604, 2609). Next/Prev: loc_1B0C/Battle_TechNextWin 2725-2745, loc_1B58/Battle_TechPrevWin 2746-2766.", "src": "Battle_TechWindow:2602@$19E6"},
		{"path": "submenu.cursor", "value": {"type": "tile", "rule": "same as main options (blue $E6E7 / red $E6E8 blink), Up/Down by 2 rows, wrap over 4 entries"}, "basis": "code", "note": "Battle_UpdateRedCursor2 with d1=3, a0 = window+$82.", "src": "Battle_TechWindow:2601@$19E6"},
		{"path": "windows.open_animation", "value": {"type": "empty frame grows from centre", "step_cells_per_frame": 2, "start_width": 2, "contents": "appear on the frame the full width is reached", "height": "constant"}, "basis": "code", "note": "Width $FFFF418C += 2 per frame; frame drawn at x + (w-cur)/2 (rounded to even bytes). Frames to open = ceil(w/2).", "src": "Battle_CreateWindow:1657@$FBE"},
		{"path": "windows.close_animation", "value": {"type": "background restored, then an empty frame shrinks from centre", "step_cells_per_frame": 2}, "basis": "code", "note": "Width -= 2 per frame until <= 0.", "src": "Battle_DestroyWindow:1678@$FF8"},
		{"path": "target.enemy_cursor.position", "value": {"y_vdp": 176, "y_screen": 48, "x": "X of the selected enemy (fighter $C, VDP)", "x_screen": "enemy centre (8*pos)"}, "basis": "code", "note": "$2E=$B0; Battle_PickTargetEnemy copies enemy $C into cursor $2C each frame (line 1229).", "src": "BattleObj_EnemyTargetCursor:70537@$36A08"},
		{"path": "target.enemy_cursor.mapping", "value": {"size": "16x16", "y_offset": -4, "x_offset": -8, "frames": [{"tile": "$17C", "duration": 6}, {"tile": "$180", "duration": 6}], "flip": "vertical"}, "basis": "rom_table", "note": "Same arrow as the command cursor, V-flipped (tile high byte $10). Box y 44-59.", "src": "loc_369E6:70499@$369E6"},
		{"path": "target.enemy_cursor.movement", "value": {"keys": "Left/Right", "wrap": True, "order": "living enemy slots in slot order = left to right", "start_index": 0}, "basis": "code", "note": "Battle_UpdateCursor with d1 = count-1 (set at 70559-70560). Skipped entirely when only one enemy (line 2273).", "src": "Battle_PickTargetEnemy:1217@$B84"},
		{"path": "target.ally_cursor.position", "value": {"y_vdp": 336, "y_screen": 208, "x_vdp_table": [176, 232, 288, 344, 400], "x_screen_table": [48, 104, 160, 216, 272]}, "basis": "rom_table", "note": "x = table[PosIndex[members-1] + index]; these are the centres of the five status sections. ROM $36AF2 (bytes 00B0 00E8 0120 0158 0190).", "src": "Battle_AllyCursorInitPos:70608@$36AF2"},
		{"path": "target.ally_cursor.start_index_by_party_size", "value": {"1": 2, "2": 1, "3": 1, "4": 0, "5": 0}, "basis": "rom_table", "note": "Bytes 02 01 01 00 00 (ROM $36AFC). Position p maps to fighter via loc_D9A = 4,2,1,3,5 (party slot 3,1,0,2,4).", "src": "Battle_AllyCursorPosIndex:70618@$36AFC"},
		{"path": "target.ally_cursor.mapping", "value": "Mappings_ComdCursor (unflipped arrow, 2 frames x 6)", "basis": "code", "note": "Box y 204-219, over the status panel bottom.", "src": "BattleObj_AllyTargetCursor:70576@$36A88"},
		{"path": "enemy.x_formula", "value": {"x_vdp": "$80 + 8*(pos & $7F)", "x_screen": "8*(pos & $7F)", "pos_bit7": "enemy uses palette line 2 ($1E=$40) instead of line 1"}, "basis": "code", "note": "Position byte follows the enemy id in Enemy_Formation_Data ($FFFF41F7.., 4 pairs).", "src": "loc_7960:11461@$7960"},
		{"path": "enemy.y_baseline", "value": {"bottom_row": 15, "bottom_px": 120}, "basis": "code", "note": "See layering.enemy_area.", "src": "loc_10ED4:23709@$10ED4"},
		{"path": "enemy.group_name_windows", "value": {"rect_tiles": [{"x": 2, "y": 1, "w": 12, "h": 3}, {"x": 26, "y": 1, "w": 12, "h": 3}], "text": {"dx": 1, "dy": 1}, "anim": "grow/shrink 2 cells per frame"}, "basis": "code", "note": "Group 1 window offset $84 (row 1, col 2), group 2 $B4 (row 1, col 26) (line 11618); drawn by EnemyGroup_SetupNames/ShowNames (17124-17195) with enemy name at +$82.", "src": "loc_7B94:11603@$7B94"},
		{"path": "damage.box.rect_tiles", "value": {"w": 5, "h": 2}, "unit": "tiles", "basis": "code", "note": "loc_255C builds [cap][hundreds][tens][ones][cap], each digit 1x2 tiles (8x16).", "src": "Fighter_TakeDamage:3583@$2410"},
		{"path": "damage.box.position", "value": {"col": "(X_vdp - $98)/8 = (x_screen-24)/8", "row_enemy": 5, "row_party": 18, "vehicle_enemy_actor": {"row": 15, "col": 18}}, "basis": "code", "note": "Base $FFFF8280 (row 5) + 13 rows ($680) for fighters 0-4 (party). Box spans x_screen-24 .. x_screen+15, so its centre is 4 px left of the target centre.", "src": "loc_29B4:4185@$29B4"},
		{"path": "damage.box.tiles", "value": {"caps": ["$E5E4", "$F5E4", "$EDE4", "$FDE4"], "blank": ["$F5E5", "$E5E5"], "digits_set_a_top_bottom": [["$E5E6", "$F5E6"], ["$E5E7", "$E5E8"], ["$E5E9", "$E5EA"], ["$E5EB", "$F5E9"], ["$E5EC", "$E5ED"], ["$E5EE", "$F5E9"], ["$E5EF", "$F5E6"], ["$E5F0", "$E5F1"], ["$E5F2", "$F5E6"], ["$EDE6", "$FDEF"]], "digits_set_b_top_bottom": [["$E5F3", "$F5F3"], ["$E5F4", "$E5F5"], ["$E5F6", "$E5F7"], ["$E5F8", "$F5F6"], ["$E5F9", "$E5FA"], ["$E5FB", "$F5F6"], ["$E5FC", "$F5F3"], ["$E5FD", "$E5FE"], ["$E5FF", "$F5F3"], ["$EDF3", "$FDFC"]], "palette": 3, "priority": True}, "basis": "rom_table", "note": "Set B used when $FFFF4183 != 0 (technique/ability-effect path, e.g. loc_9954 line 15049); set A for plain attacks. Leading zeros -> blank pair. ROM $25EC verified.", "src": "loc_25EC:3730@$25EC"},
		{"path": "damage.value", "value": {"digits": 3, "max": 999, "min": 1, "align": "right, blank padded"}, "basis": "code", "note": "Damage forced >=1 and capped at 999 (3755-3757).", "src": "loc_266C:3753@$266C"},
		{"path": "damage.open", "value": {"frames": 3, "sequence": ["centre column", "3 columns", "5 columns"]}, "basis": "code", "note": "Phase counter $14: loc_248A (1 col), loc_2498 (3 cols), loc_24BE (5 cols).", "src": "Fighter_OpenDamageWindow:3590@$2460"},
		{"path": "damage.hold_frames", "value": "Battle_Speed timer $FFFFEE66 (+1 frame), = 12*(Battle_Speed+1)", "basis": "code", "note": "loc_24BE stores $FFFFEE66 in the window timer; Fighter_ShowDamage counts it down (4128-4129).", "src": "Fighter_OpenDamageWindow:3634@$2460"},
		{"path": "damage.close", "value": {"frames": 3, "sequence": ["3 columns", "1 column", "removed; HP subtracted"]}, "basis": "code", "note": "Each close frame restores the background from the $FFFF2400 shadow (loc_297C) then redraws narrower; HP is subtracted only after the box disappears (FighterShowDamage_DecreaseHP 3639).", "src": "Fighter_ShowDamage:4137@$2934"},
		{"path": "damage.motion", "value": "none (static Plane A tiles, no rise or bounce)", "basis": "code", "note": "Box is drawn into the Plane A buffer at a fixed cell; no position change over time.", "src": "Fighter_OpenDamageWindow:3586@$2460"},
		{"path": "message.transient.rect_tiles", "value": {"x": 11, "y": 18, "w": 18, "h": 3}, "unit": "tiles", "basis": "code", "note": "WindowSize_CombatTransient=$12 (constants line 1902), d2=3, created at $FFFF8916 (row 18, col 11). Vehicle battles use $FFFF8616 (row 12).", "src": "Battle_ShowTransientWindow:6729@$4928"},
		{"path": "message.transient.text_origin", "value": {"x": 12, "y": 19, "lines": 1, "max_chars": 16}, "basis": "code", "note": "Text at $0998. Used for Surprise Attack!, Cannot escape!, '<name> retreated!', '<name> recovered!', and technique side-effect lines (ATK POW is DOWN! etc., Battle_OpenTechEffectMsg 4233-4238).", "src": "Battle_ShowTransientWindow:6731@$4928"},
		{"path": "message.transient.duration", "value": "$FFFFEE66+1 frames = 12*(Battle_Speed+1)+1", "basis": "code", "note": "$FFFFEE46 = $FFFFEE66, decremented until negative (Battle_SurpriseAttackMsg 6741-6742). Technique effect messages can be skipped with A/B/C (4341-4345).", "src": "Battle_ShowTransientWindow:6724@$4928"},
		{"path": "message.action_name.rect_tiles", "value": {"w": 12, "h": 3, "y": 18, "x": "(X_vdp-$68)/8 if X<$120; (X_vdp-$F8)/8 if X>=$120; 14 if X<0", "x_by_party_slot": {"slot0": 5, "slot1": 17, "slot2": 11, "slot3": 11, "slot4": 17}}, "unit": "tiles", "basis": "code", "note": "Technique/skill/item/combo name (loc_27DE4E..66) at +$82 (row 19, col+1). Shown for $FFFFEE66 frames (6793).", "src": "loc_4A94:6833@$4A94"},
		{"path": "message.defend.rect_tiles", "value": {"w": 12, "h": 3, "y": 18, "x_by_party_slot": {"slot0": 5, "slot1": 17, "slot2": 11, "slot3": 11, "slot4": 17}, "text": "DEFENSE", "text_origin": {"dx": 1, "dy": 1}}, "unit": "tiles", "basis": "rom_table", "note": "loc_4A3A bytes $0A,$22,$16,$16,$22 (ROM $4A3A verified) indexed by fighter id 1-5.", "src": "loc_49AC:6797@$49AC"},
		{"path": "message.attack_text", "value": "no 'X attacks' message exists; a plain attack shows no window", "basis": "inferred", "note": "Only technique/skill/item/combo names and DEFENSE get a name window; 'ATTACK' (loc_27E756) is only used by the macro screen (line 7227).", "src": "loc_4A94:6826@$4A94"},
		{"path": "timing.battle_speed_timer", "value": {"formula": "$FFFFEE66 = 12*(Battle_Speed+1)", "values_by_setting": {"0": 12, "1": 24, "2": 36, "3": 48, "4": 60}, "default_setting": 2}, "basis": "code", "note": "(speed+1)*4 -> d0; d0*2+d0*1 = 12*(speed+1) (9994-10001). Range 0-4 from Win_UpdateCursorLeftRight d0=4 (line 119494); default 2 at line 88632.", "src": "GameMode_LoadBattle:9994@$6902"},
		{"path": "timing.message_speed_in_battle", "value": "not used", "basis": "inferred", "note": "Message_Speed is only read by field text routines (lines 141076, 141718) and the options window; battle uses $FFFFEE66 only.", "src": "GameMode_LoadBattle:9994@$6902"},
		{"path": "timing.enemy_hit_blink", "value": {"frames": 15, "toggle_every_frames": 2, "effect": "enemy art swapped with a half-intensity copy"}, "basis": "code", "note": "timer $F set by CloseRangeObjs_DoDamage (line 71094); bit1 of timer picks normal ($18) or alternate ($20) art. Technique hits copy the attacker's timer (loc_9848 line 14963).", "src": "Enemy_DamageAnimation:18346@$C034"},
		{"path": "timing.critical_flash", "value": {"colour": "$EEE", "palette": "line 0 colours 1-13", "toggle_every_frames": 2, "duration": "the hit timer (15 for melee)"}, "basis": "code", "note": "Started by Enemy_DamageAnimation when Fighters_Hit_Flags is positive (18329-18343). light_sensitivity_patch=0 in this build.", "src": "PalObj_CriticalHit:69406@$35CB6"},
		{"path": "timing.party_critical_flash", "value": {"colour": "$00E (red)", "palette": "line 0 colours 1-13", "toggle_every_frames": 2}, "basis": "code", "note": "Palette object 2 (loc_35CB0, colour $E) with the character's timer.", "src": "Character_DamageAnimation:12683@$83EC"},
		{"path": "timing.party_hit_blink", "value": {"toggle_every_frames": 2}, "basis": "code", "note": "Art swaps every 2 frames for the timer length.", "src": "Character_DamageAnimation:12692@$83EC"},
		{"path": "timing.party_death_blink", "value": {"frames": 32, "toggle_every_frames": 2, "then": "body erased, status dead set"}, "basis": "code", "note": "$1C=$20; bit1 toggles draw/erase (12745-12752).", "src": "Character_Dead:12734@$849E"},
		{"path": "timing.post_action_delay", "value": {"frames": 15, "when": "enemy normal attack that missed every member"}, "basis": "code", "note": "Otherwise no fixed delay: next action starts when no fighter is in damage/dead routines (loc_66B8 9708-9730).", "src": "loc_6672:9703@$6672"},
		{"path": "timing.battle_start_delay", "value": {"frames": 8}, "basis": "code", "note": "$FFFF4104=8 before routine $1C (command phase).", "src": "loc_52D6:7563@$52D6"},
		{"path": "end.results_window.rect_tiles", "value": {"x": 10, "y": 16, "w": 20, "h": 5}, "unit": "tiles", "basis": "code", "note": "Battle_SetupWindow $14x5, placed at $FFFF8814 (row 16, col 10); vehicle $FFFF8514 (row 10).", "src": "loc_4624:6504@$4624"},
		{"path": "end.results_window.text_lines", "value": {"line1": {"x": 11, "y": 17}, "line2": {"x": 11, "y": 19}, "max_chars": 18}, "basis": "code", "note": "$0896 and $0996.", "src": "Battle_VictoryMessage:4712@$2FD6"},
		{"path": "end.victory_sequence", "value": ["'Victory!' (wait A/B/C)", "'Each got <exp> EXP' / '<meseta> meseta!' (wait A/B/C)", "item drop messages", "per member: '<name> LV increased!' then stat pages, two stats per page (wait A/B/C each)", "'Technique <name>' / 'has been mastered!' or 'Skill <name>' ..."], "basis": "code", "note": "Strings at loc_27E5B0/5BA/5C3/5C8 (USA block 311224-311242), loc_27E7EE.. (311452-311506). All pages are button-gated, no timeout. Music MusicID_Winners at 4697.", "src": "Battle_OpenVictoryMessage:4680@$2F64"},
		{"path": "end.reward_numbers", "value": {"digits": 5, "align": "left (leading blanks removed)", "exp_split": "total / living members (halved in vehicles)", "caps": 9999999}, "basis": "code", "note": "loc_27DC92 (5 digits) then loc_3138 shifts the number left.", "src": "Battle_VictoryMessage:4790@$2FD6"},
		{"path": "end.levelup_stat_line", "value": {"format": "'Strength is NN UP' (2-digit, Str/Men/Agi/Dex), 'Max HP is NNN UP' (3-digit, HP/TP)"}, "basis": "code", "note": "Number written at the first blank after 'is' (revision>0 skips the blank after the first word).", "src": "BattleResults_LevelUpStats:6150@$4104"},
		{"path": "end.defeat", "value": {"text": "'<slot0 name> defeated...!'", "window": {"x": 10, "y": 16, "w": 20, "h": 5}, "wait_frames": 120, "then": "palette fade out, VRAM planes cleared, Game_Mode_Index=0 (SEGA logo)"}, "basis": "code", "note": "$FFFF4184=$78 counted down in Battle_DefeatedMsg (6458); GameModePtrs line 419.", "src": "Battle_OpenDefeatedMsg:6454@$44E8"},
		{"path": "end.exit", "value": "after last message + A/B/C: PalFadeOut, planes cleared, Game_Mode_Index=8 (load field)", "basis": "code", "src": "Battle_LastMessage:6389@$4426"},
	],
	"dialogue": [
		{"path": "dialogue.flow.talk_entry", "value": {"routine": "FieldRoutine_Interaction (Game_Mode_Routine = 8)", "handler": "Interaction_DisplayDialogue", "window_group": "WinGroup_Dialogue"}, "basis": "code", "note": "LoadWindowGroup (139328, ROM $68976) picks WinGroupOffsets[Game_Mode_Routine/2]; routine 8 -> byte offset 4 -> WinGroup_Dialogue ($69380). Events (routine $C) use WinGroup_Event ($693A0), whose entries 0-3 are identical to WinGroup_Dialogue. Menu Talk (Win_TalkDialogue, 125059, ROM $5DEB0) runs under routine 4 / WinGroup_Menu.", "src": "FieldRoutinePtrs / Interaction_DisplayDialogue:107254@$58844"},
		{"path": "dialogue.flow.printer", "value": "RunText", "basis": "code", "note": "All talk/event dialogue goes through RunText with d4=0 (letter by letter). Callers: Interaction_DisplayDialogue (117874), Event_RunDialogue/2/3/5 (120940, 120975, 121005, 121065), Win_TalkDialogue (125101). LoadWindowTiles (141018, $69A64) is the separate 8x8 tile-text printer used for menus, yes/no labels, place names.", "src": "RunText:141665@$6A090"},
		{"path": "dialogue.flow.window_entry", "value": {"group": "WinGroup_Dialogue", "index": 1, "width_byte": 33, "height_byte": 5, "x": 3, "y": 20, "frame_cells": {"w": 34, "h": 6}, "frame_px": {"x": 24, "y": 160, "w": 272, "h": 48}}, "unit": "cells / screen px", "basis": "code", "note": "Same in Event_RunDialogue (moveq #1,d0, 120934) and menu group entry $DC (also $21,$05,$03,$14, ROM $689C0+$DC*8). Entry 0 (26x5 at 7,21) is NOT used by RunText. Windows are written into the Plane A RAM buffer at cell (camX>>3 + x, camY>>3 + y) (GetPlaneAOffset, ps4.asm 139301, ROM $6893A), and plane A scrolls with the field camera, so on screen every window cell is shifted by -(Camera_X_Pos_FG & 7), -(Camera_Y_Pos_FG & 7) px. Screen-pixel values in this file assume fine scroll 0.", "src": "Interaction_DisplayDialogue: move.w #1,d0; Window_Create:117868@$58844"},
		{"path": "dialogue.flow.open_mode", "value": {"Window_Render_Mode_bit": 1, "meaning": "animated horizontal open, 2 steps per displayed frame"}, "basis": "code", "note": "Event_RunDialogue comments it 'slide open' (120935).", "src": "Interaction_DisplayDialogue: bset #1,(Window_Render_Mode):117869@$58844"},
		{"path": "dialogue.text_origin", "value": {"col": 1, "row": 1, "abs_cell": {"col": 4, "row": 21}, "screen_px": {"x": 32, "y": 168}}, "unit": "tiles relative to window frame top-left (window 1 at 3,20)", "basis": "code", "note": "Text area is a fixed plane-A map of 32x4 cells (PlaneMapToRAM d1=$20, d2=4; 142286-142287) placed at absolute cell (4,21) independent of the window opened; it exactly fills window 1's interior. Windows are written into the Plane A RAM buffer at cell (camX>>3 + x, camY>>3 + y) (GetPlaneAOffset, ps4.asm 139301, ROM $6893A), and plane A scrolls with the field camera, so on screen every window cell is shifted by -(Camera_X_Pos_FG & 7), -(Camera_Y_Pos_FG & 7) px. Screen-pixel values in this file assume fine scroll 0.", "src": "TextBufferToPlane: move.w #4,d3 / move.w #$15,d4:142281@$6A7D8"},
		{"path": "dialogue.text_area", "value": {"cols": 32, "rows": 4, "px": {"w": 256, "h": 32}}, "unit": "cells", "basis": "code", "note": "PlaneMapToRAM (85373, $41CBA) uses d1/d2 as exact width/height (subq #1 then dbf).", "src": "TextBufferToPlane d1=$20,d2=4:142286@$6A7D8"},
		{"path": "dialogue.glyph_size", "value": {"w": 8, "h": 16}, "unit": "px", "basis": "code", "note": "16 bytes per glyph, 1 bit per pixel, 16 rows -> each character is 1 cell wide x 2 cells tall (ParseText converts to 16 4bpp rows = 2 tiles, 142395 'move.w #$F,d7').", "src": "GetFontGraphics (rev1): andi.w #$7F,d1; lsl.w #4,d1:142355@$6A8F8"},
		{"path": "dialogue.line_spacing", "value": {"rows_per_line": 2, "px_per_line": 16, "gap_px": 0}, "unit": "cells", "basis": "rom_table", "note": "Line 0 = cell rows 21-22, line 1 = rows 23-24. Map rows: row0 $C580,$C582..$C5BE (top halves), row1 $C581..$C5BF (bottom halves), row2 $C5C0.., row3 $C5C1... Any visual leading comes from blank rows inside the 8x16 glyph (capitals occupy glyph rows 3-12, descenders to row 14; measured from Art_DialogueFont in ROM at $2A3542).", "src": "TextBufferPlaneMaps (rev1):142305@$6A7F8"},
		{"path": "dialogue.chars_per_line", "value": 32, "unit": "characters", "basis": "code", "note": "Japanese rev0 was 16 (andi #$F, 141693). On reaching 32 the line wraps automatically; if the next byte is $F5 the yes/no prompt fires (141699-141702); in rev1 a $FC immediately after an auto-wrap is swallowed (141707-141709) so it does not double-advance.", "src": "RunText: andi.w #$1F,d1 (revision>0 branch):141695@$6A0D0"},
		{"path": "dialogue.lines_per_page", "value": 2, "unit": "lines", "basis": "code", "note": "Only the auto-wrap path checks the page; $FC (newline, 141950) increments d2 without a check, so scripts must place $FD after the second line.", "src": "RunText: andi.w #1,d2 / beq TextCtrlCode_Interrupt:141713@$6A0F0"},
		{"path": "dialogue.page_end", "value": {"action": "show blinking arrow sprite, wait for a NEW press of Cancel/Speak/Camp/Start (Joypad_Pressed), then clear the whole text area and restart at line 0 col 0", "scroll": False}, "basis": "code", "note": "Wait loop 141987-142007 polls Joypad_Pressed (not Held) masked with ButtonCancel|Speak|Camp|Start (141989). After the press: arrow object cleared, one VInt, FillTextBackground (fills VRAM $B000 with colour $E for $800 words and the RAM Text_Buffer) and TextBufferToPlane re-map (142022-142027). No scrolling. If $FD is directly followed by $FF or $F7 the dialogue terminates without an arrow (141963-141971); $FD $FD collapses to one (141973-141975).", "src": "TextCtrlCode_Interrupt:141962@$6A3D6"},
		{"path": "dialogue.more_arrow.sprite_pos", "value": {"vdp": {"x": 392, "y": 330}, "screen_px": {"x": 264, "y": 202}, "rel_window1_frame_px": {"x": 240, "y": 42}}, "unit": "px", "basis": "code", "note": "Object id $30 written to Text_Scroll_Arrow ($FFFFC2C0) at $6A400. The code subtracts (Camera_X_Pos_FG&7) and (Camera_Y_Pos_FG&7) (141981-141986) so the sprite stays locked to the window cells. Sprite covers screen x 264-279, y 202-209: frame columns 33-34, overlapping the bottom border row (25) and 2 px below the frame.", "src": "TextCtrlCode_Interrupt: move.w #$188,$2C(a4); move.w #$14A,$2E(a4):141979@$6A404"},
		{"path": "dialogue.more_arrow.sprite", "value": {"tiles": ["$7F6", "$7F7"], "size_cells": {"w": 2, "h": 1}, "size_px": {"w": 16, "h": 8}, "palette_line": 2, "priority": True, "map_offset": {"x": 0, "y": 0}}, "basis": "code", "note": "$16(a4)=$7F6 (91747), $13(a4)=$40 -> attr byte palette bits 01 = line 2 (91746), render_flags bit4 -> priority (91748). Mappings_ScrollTextArrow (91895, ROM $46532) = count 0 (1 piece), y 0, size $04 (2x1 cells), tile +0, x 0, xflip-x $F0. Format y,size,tile.w,x,x_flipped read by Field_FillSpriteAttributes (89212). Tiles $7F6/$7F7 lie in the second window-font copy at $7C0; decoded they are a 16x8 down-pointing triangle using colours 1 (black outline), F (white), 2 (grey), 0 transparent.", "src": "FieldObj_ScrollTextArrow / Mappings_ScrollTextArrow:91741@$46388"},
		{"path": "dialogue.more_arrow.blink", "value": {"first_visible_frames": 26, "hidden_frames": 26, "visible_frames": 16, "period_frames": 42}, "unit": "frames (object runs once per wait-loop frame)", "basis": "code", "note": "timer $19 counts down while non-negative: 26 frames shown, then $F+$A = 26 hidden, then $F = 16 shown", "src": "FieldObj_ScrollTextArrowMain:91752@$46388"},
		{"path": "dialogue.more_arrow.loadwindowtiles_variant", "value": {"vdp": {"x": 368, "y": 330}, "screen_px": {"x": 240, "y": 202}, "fine_scroll_compensated": False}, "unit": "px", "basis": "code", "note": "Used by tile-text message boxes (window entry 0 = 26x5 at 7,21: arrow at columns 30-31 over the bottom border). After the press this path redraws the window instantly (Window_Draw with bit0, 141450-141452) rather than clearing a bitmap.", "src": "LoadWindowTiles $FD (loc_69EAE): move.w #$170,$2C(a4); move.w #$14A,$2E(a4):141415@$69EB6"},
		{"path": "dialogue.end_of_text", "value": {"code": "$FF", "action": "one VInt then return; caller waits for a NEW press of Cancel/Speak/Camp (no arrow shown)"}, "basis": "code", "note": "Interaction_DisplayDialogue mask = ButtonCancel|Speak|Camp (117878, no Start); Win_TalkDialogue also accepts Start (125106). $FE/$F7 terminate without the VInt (141737, 141929).", "src": "loc_588D8:117876@$588D8 TextCtrlCode_Terminate / Interaction_DisplayDialogue loc_588D8"},
		{"path": "dialogue.close", "value": {"steps": ["Panel_DestroyAll", "if portrait shown: Window_Destroy with bit0 (instant)", "Window_Destroy of dialogue window with bit1 (animated shrink, 2 steps per frame)"]}, "basis": "code", "note": "117880-117888; Event_RunDialogue identical (120949-120956). The first close step restores the saved map and redraws a blank full-width frame, so the text disappears on the first close frame.", "src": "Interaction_DisplayDialogue close:117880@$588D8"},
		{"path": "text_speed.setting_values", "value": [{"index": 0, "label": "1 (next to FST)", "frames_per_char": 1}, {"index": 1, "label": "2", "frames_per_char": 2}, {"index": 2, "label": "3", "frames_per_char": 3}, {"index": 3, "label": "4", "frames_per_char": 4}, {"index": 4, "label": "5 (next to SLW)", "frames_per_char": 5}], "unit": "Message_Speed value -> frames", "basis": "code", "note": "Message_Speed ($FFFFF440) stores the option index 0-4 directly (Win_MessageSpeed uses Win_UpdateCursorLeftRight with d0=4 on Message_Speed+1, 119425-119427). Wait = Message_Speed+1 VInts per character. Option strip text (USA, ROM $2AA53E): 'FST 1 2 3 4 5 SLW' with five cursor slots ($67) on the next row under the digits; index i sits under digit i+1.", "src": "RunText: move.w (Message_Speed),d0 ... DMAPlane_A_VInt / dbf d0:141718@$6A0FE"},
		{"path": "text_speed.default", "value": 2, "unit": "Message_Speed index (3 frames/char)", "basis": "code", "note": "Set at boot/new game next to Battle_Speed=2.", "src": "loc_4442A:88631@$44444 move.w #2,(Message_Speed)"},
		{"path": "text_speed.hold_fast_forward", "value": {"buttons": ["Cancel", "Speak", "Camp", "Start"], "frames_per_char": 1, "skips_page_wait": False}, "basis": "code", "note": "Holding any of these forces 1 VInt per character; page breaks still need a new press (Joypad_Pressed). Logical buttons are bits 4-7 of the remapped joypad byte (ps4.constants.asm 1871-1874).", "src": "RunText: Joypad_Held & mask -> moveq #0,d0:141719@$6A0FE"},
		{"path": "text_speed.per_page_delay", "value": 0, "unit": "frames", "basis": "inferred", "note": "RunText has no automatic per-page delay; the page wait is purely input driven.", "src": "RunText:141713@$6A0F0"},
		{"path": "text_speed.option_cursor", "value": {"vdp": {"x": 256, "y": 272}, "screen_px": {"x": 128, "y": 144}, "step_px": {"x": 16}}, "unit": "px (minus camera fine scroll)", "basis": "code", "note": "loc_69868 (140846) adds index*16 to x. Left/right moves by 16 px with wrap (Win_UpdateCursorLeftRight 140919).", "src": "Win_MessageSpeed: move.w #$100,d0; move.w #$110,d1; loc_69868:119420@$598FE"},
		{"path": "text_speed.auto_text_RunText3", "value": {"frames_per_char": 1, "page_end_wait_frames": "9*n+1 (n = characters printed since page start)", "input": "none"}, "unit": "frames", "basis": "code", "note": "Auto-advancing cutscene text (Event_RunDialogue4, 121038; also 157215). rev1 'moveq #0,d0' (142862) = 1 VInt per char regardless of Message_Speed (rev0 was 3). Page end/terminate wait d2 = n*12-3n = 9n then dbf (142869-142879, 143064-143075): 9n+1 frames. No arrow, no button.", "src": "RunText3:142823@$6AD00"},
		{"path": "portrait.control_code", "value": {"code": "$F4", "param": "portrait id (0 = remove)", "extra_param_in_menu_mode": "slot byte when Game_Mode_Routine=4"}, "basis": "code", "note": "If a portrait is already up it is destroyed first (instant) and one VInt passes (141789-141792). Flag $FFFFECA4 = portrait shown.", "src": "TextCtrlCode_Portrait:141777@$6A190"},
		{"path": "portrait.window_field", "value": {"group": "WinGroup_Dialogue/WinGroup_Event", "index": 2, "frame_cells": {"x": 5, "y": 13, "w": 6, "h": 6}, "screen_px": {"x": 40, "y": 104, "w": 48, "h": 48}}, "unit": "cells / px", "basis": "code", "note": "Window entry bytes $05,$05,$05,$0D (WinGroup_Dialogue+16, ROM $69390). The 6x6 map is written at (5,13), covering the whole window frame including its border cells (rows 13-18; dialogue box starts at row 20, so one row gap). Windows are written into the Plane A RAM buffer at cell (camX>>3 + x, camY>>3 + y) (GetPlaneAOffset, ps4.asm 139301, ROM $6893A), and plane A scrolls with the field camera, so on screen every window cell is shifted by -(Camera_X_Pos_FG & 7), -(Camera_Y_Pos_FG & 7) px. Screen-pixel values in this file assume fine scroll 0.", "src": "loc_6A1BA:141805@$6A238 moveq #2,d0 ... move.w #5,d3 / move.w #$D,d4"},
		{"path": "portrait.window_cutscene", "value": {"group": "WinGroup_Event", "index": 4, "frame_cells": {"x": 3, "y": 14, "w": 6, "h": 6}, "screen_px": {"x": 24, "y": 112, "w": 48, "h": 48}}, "unit": "cells / px", "basis": "code", "note": "Used when Game_Mode_Routine=$C (event) AND Event_Index bit7 AND Render_Sprites_In_Cutscenes!=0 (141806-141812, 141830-141837). Entry $05,$05,$03,$0E at WinGroup_Event+32 (ROM $693C0). Rows 14-19: sits directly on top of the dialogue box (row 20).", "src": "loc_6A21E:141836@$6A256 Portrait: moveq #4,d0 / move.w #3,d3 / move.w #$E,d4"},
		{"path": "portrait.window_menu_talk", "value": {"group": "WinGroup_Menu", "indices": ["$DD", "$DE", "$DF"], "frame_cells_x": [5, 17, 29], "y": 13, "w": 6, "h": 6}, "unit": "cells", "basis": "code", "note": "d0 = 2+$DB+slot; x = 5 + 12*slot (141839-141844). Menu entries verified in ROM at $689C0+$DD*8: 05 05 05 0D / 05 05 11 0D / 05 05 1D 0D.", "src": "loc_6A202:141819@$6A190 Portrait in routine 4: addi.b #$DB,d0; add.b ($FFFFEC9D),d0 ; d3 += slot*12"},
		{"path": "portrait.open_mode", "value": "instant (Window_Render_Mode bit0)", "basis": "code", "note": "Window_Create backs up the 6x6 map then draws a frame; the portrait map immediately overwrites all 36 cells. Removal is also instant (loc_6A29C, 141859).", "src": "loc_6A21E:141822@$6A190 bset #0,(Window_Render_Mode); bsr Window_Create"},
		{"path": "portrait.vram_tile", "value": "$55C", "unit": "tile index (36 tiles $55C-$57F)", "basis": "code", "note": "Portrait art is Nemesis-compressed; header word $8024 (XOR mode, 36 tiles) for every pointer checked (ids 1-7). Decompressed synchronously to VRAM, no DMA queue.", "src": "loc_6A1BA:141799@$6A1CC move.w #$55C,d0; NemDecomp"},
		{"path": "portrait.map", "value": {"cols": 6, "rows": 6, "order": "row-major", "first_word": "$C55C", "attr": "priority=1, palette line 2, no flip"}, "basis": "rom_table", "note": "36 words $C55C..$C57F row-major (read from ROM $2A2B36; asm data at 328458). So the 48x48 portrait image replaces the whole frame; the border seen around portraits must be part of the portrait art itself (open question to confirm visually).", "src": "loc_6A272:141848@$2A2B36 loc_2A2B36 (PlaneMapToRAM d1=6,d2=6)"},
		{"path": "portrait.palette_line", "value": 2, "unit": "CRAM line (0-based)", "basis": "rom_table", "note": "Same line as window frames and dialogue text, so portraits are limited to field line 2 colours (loc_296300).", "src": "loc_2A2B36 words $C5xx:328459@$2A2B36"},
		{"path": "window.anim.render_mode_bits", "value": {"bit0": "instant: draw/erase whole frame in one go, no VInt inside Window_Draw/Destroy (one-shot, cleared by bclr)", "bit1": "animated, but VInt only on every other step (2 steps per frame); bit2 is the toggle", "none": "animated, 1 step per frame", "bit3": "preserved by andi #9 but never set anywhere (only #0/#1/#2 values written)"}, "basis": "code", "note": "bclr #0 + beq (138981-138982) selects instant; btst #1 / bchg #2 / bne skip DMAPlane_A_VInt (139015-139020); andi.b #9 at exit (139042). Window_Render_Mode = $FFFFEC9C.", "src": "Window_Draw / loc_68690:138981@$68658"},
		{"path": "window.anim.open", "value": {"axis": "horizontal only (full height from the first step)", "origin": "centre", "start_width_cells": 2, "start_col_rel": "floor(W/2)-1", "growth_per_step_cells": 2, "left_edge_per_step_cells": -1, "last_step": "if width would exceed W (odd W) it is clamped to W", "frames_per_step": {"mode0": 1, "bit1": 0.5}}, "unit": "W = frame width in cells = width_byte+1", "basis": "code", "note": "d3 = (W>>1)*2; a0 = left + d3 - 2 bytes -> column floor(W/2)-1 (139002-139005); d0 starts at 2 (139012); after each step d0 += 2, clamp (139024-139027), a0 moves one cell left unless at the left edge (139029-139038). Each step redraws a complete bordered frame (loc_68704, 139052) of the current width; the step's map is uploaded by DMAPlane_A_VInt (DMA plane A + VInt_Prepare, 84500, $41682). Dialogue window W=34: 17 steps -> 9 frames with bit1.", "src": "loc_68690:138994@$68690"},
		{"path": "window.anim.close", "value": {"axis": "horizontal", "towards": "centre", "start_width": "W (first step redraws full width)", "shrink_per_step_cells": 2, "left_edge_per_step_cells": 1, "min_width": 2, "end": "restore saved map + one more VInt"}, "basis": "code", "note": "Each step: loc_688E6 restores all saved cells, then loc_68704 draws a frame of width d0 at a0 (139222-139226); d0 -= 2, if below 2 then +1 (139236-139239); a0 moves right until it reaches the centre column (139241-139249); finish 139252-139256. Dialogue window W=34 with bit1: 17 draws -> 9 VInts + 1 final = 10 frames.", "src": "loc_6885A:139202@$6885A"},
		{"path": "window.frame_tiles", "value": {"top_left": "$C6E9", "top": "$C6EA", "top_right": "$CEE9 (hflip)", "left": "$C6F3", "interior": "$C680", "right": "$CEF3 (hflip)", "bottom_left": "$D6E9 (vflip)", "bottom": "$D6EA (vflip)", "bottom_right": "$DEE9 (h+v flip)"}, "unit": "plane A map words (priority, palette line 2)", "basis": "code", "note": "Decoded from ArtNem_WindowTiles (ROM $2A2B7E, header $8080 = XOR, 128 tiles at VRAM $680): $680 = solid colour $E; $6EA top edge rows = E,3,2,3,E,E,E,E (1 px margin, 3 px border); $6F3 side cols = E,3,2,2,3,E,E,E; corner $6E9 combines both. Colours 2=$0AAA, 3=$0666, E=$0620 of line 2.", "src": "loc_68704:139059@$68704"},
		{"path": "window.which_open_instantly", "value": ["portrait windows (TextCtrlCode_Portrait, bit0)", "place-name window (move.b #1,(Window_Render_Mode), 135840)", "LoadWindowTiles $FD page redraw (141451)", "yes/no follow-up redraw in LoadWindowTiles (141345)"], "basis": "code", "note": "Dialogue box uses bit1 (fast slide). The yes/no window is created and destroyed with whatever mode is current (normally 0 after the previous draw), i.e. 1 step per frame: W=7 -> widths 2,4,6,7 = 4 frames.", "src": "loc_6A21E:141822@$6A190 bset #0,(Window_Render_Mode) sites"},
		{"path": "dialogue.control_codes", "value": {"$F0": "rts (abort RunText, dialogue pointer not saved) - JP dakuten slot", "$F1": "rts (abort) - JP handakuten slot", "$F2 nn": "TextAction nn (TextActionsOffs); no name/number printing", "$F3": "rts (abort)", "$F4 nn [slot]": "portrait nn (0 = remove); slot byte only when Game_Mode_Routine=4", "$F5 yy nn": "yes/no prompt; then jump to text id yy (Yes) or nn (No) and clear the page", "$F6 xx": "skip 1 byte (event hook consumed by Interaction_DisplayDialogue before printing)", "$F7": "terminate (no VInt)", "$F8": "rts (abort)", "$F9 nn": "wait nn frames (nn=0 -> 256)", "$FA ff id": "if event flag ff is set jump to text id, else continue", "$FB": "rts (abort)", "$FC": "newline: col 0, next 16 px line (no page check)", "$FD": "page break: arrow, wait for press, clear text", "$FE": "terminate (no VInt)", "$FF": "terminate after one VInt"}, "basis": "code", "note": "Handlers 141765-142028. In rev0 $FC $FC collapsed (141952-141957). Text bytes $E0-$EF in rev1 are a prefix: GetFontGraphics takes the next byte as the glyph (142350-142352). Glyph index = byte & $7F; Art_DialogueFont holds 80 glyphs (1280 bytes, ROM $2A3542).", "src": "TextCtrlCodesJmpTbl (RunText):141745@$6A090"},
		{"path": "window_text.control_codes", "value": {"$F0/$F1": "JP dakuten/handakuten: write tile $16E/$16F(+d2) into the cell above; special-cased when that cell is a top border tile ($6EA/$6F1/$6F2)", "$F2 nn": "TextAction nn", "$F3": "rts (unbalanced stack; never used)", "$F4 nn": "portrait (same as RunText)", "$F5": "yes/no prompt (same window 3 + cursor)", "$F6 xx": "skip 1 byte", "$F7/$FE": "end without VInt", "$F8 cc": "print character cc horizontally flipped (bset #11)", "$F9 nn": "wait - BUG: reads the count from (a1)+ (the plane buffer) instead of (a0)+", "$FA ff id": "conditional jump on event flag", "$FB": "newline: 1 cell row down from the current line start (a3 updated)", "$FC": "2 cell rows down from the current line start (a3 NOT updated)", "$FD": "arrow at VDP ($170,$14A), wait, instant window redraw, continue at current line start", "$FF": "end after one VInt"}, "basis": "code", "note": "Normal bytes: tile = byte + $680 + d2, bytes >= $80 get +$C0 (141061-141067). Menus double-space with '$FB,$FB' (e.g. yes/no text at $2AA126).", "src": "Win_CtrlCodesJmpTbl (LoadWindowTiles):141094@$69B0A"},
		{"path": "window_text.line_advance", "value": {"$FB": 1, "$FC": 2}, "unit": "cell rows", "basis": "code", "src": "loc_69E74 / loc_69E8A:141388@$69E74"},
		{"path": "dialogue.textactions", "value": ["0 LoadPanel (2-byte panel id)", "1 DestroyLastPanel", "2 DestroyAllPanels", "3 LoadSound (1 byte, 0=none)", "4 LoadSound2 (1 byte)", "5 Null", "6 UpdatePalette (reload map palette)", "7 ZioEyesRed", "8 PauseMusic", "9 ResumeMusic", "$A SabotageAlarmRedPal", "$B SetEventFlag (1 byte)", "$C ElsydeonBroken"], "basis": "rom_table", "note": "Located after DialoguePortraitArtPtrs ($6A4B0 + 40*4). None print names or numbers; the dialogue engine has no variable substitution.", "src": "TextActionsOffs:142076@$6A550"},
		{"path": "window_text.number_format", "value": {"routines": {"Decimal_ThreeDigits": 3, "Decimal_FiveDigits": 5, "Decimal_TenDigits": 10}, "alignment": "right-aligned, leading zeros replaced by $00 (blank), at least one '0'", "terminator": "$FE", "buffer": "Win_Tile_Buffer ($FFFFE220)"}, "unit": "digits", "basis": "code", "note": "Digit code sets: DecimalVRAMOffset1 $9A-$A3 (ROM $6A060) -> tile $7DA.. = window font '0'-'9' via the $7C0 font copy; Offset2 $A4.. ($6A070); Offset3 rev1 $40.. ($6A080). Selected by d1 = 0 / other / 2 (141525-141532). For menus, not dialogue.", "src": "Decimal_StartProcess:141521@$69FC0"},
		{"path": "yesno.window", "value": {"group": "WinGroup_Dialogue", "index": 3, "bytes": "$06,$04,$1B,$0E", "frame_cells": {"x": 27, "y": 14, "w": 7, "h": 5}, "screen_px": {"x": 216, "y": 112, "w": 56, "h": 40}}, "unit": "cells / px", "basis": "code", "note": "Entry at ROM $69398. Windows are written into the Plane A RAM buffer at cell (camX>>3 + x, camY>>3 + y) (GetPlaneAOffset, ps4.asm 139301, ROM $6893A), and plane A scrolls with the field camera, so on screen every window cell is shifted by -(Camera_X_Pos_FG & 7), -(Camera_Y_Pos_FG & 7) px. Screen-pixel values in this file assume fine scroll 0.", "src": "TextCtrlCode_YesNo: moveq #3,d0; Window_Create:141867@$6A2BC"},
		{"path": "yesno.text", "value": {"origin_cell_rel": {"col": 1, "row": 1}, "abs_cells": {"YES_row": 15, "NO_row": 17, "slot_col": 28, "label_first_letter_col": 30}, "bytes": "$67,' YES',$FB,$FB,$67,' NO',$FE"}, "unit": "cells", "basis": "rom_table", "note": "USA bytes at $2AA126: 67 00 19 05 13 FB FB 67 00 0E 0F FE (asm 339031). $67 -> tile $6E7 = empty option box outline (colour 2). Options are 16 px apart.", "src": "TextCtrlCode_YesNo:141880@$2AA126 loc_2AA126 via LoadWindowTiles(x+1,y+1,d4=1)"},
		{"path": "yesno.cursor", "value": {"vdp": {"x": 352, "y": 248}, "screen_px": {"x": 224, "y": 120}, "step_px_y": 16, "covers": "the $6E7 slot cell of the selected row (text col 0)", "label_offset_px_x": 16}, "unit": "px (minus camera fine scroll)", "basis": "code", "note": "InitWindowCursor (140824, $6982C) spawns object $34 (FieldObj_RedCursor) in Red_Cursor, subtracts camera fine scroll and adds index<<4 to y (140837-140840). Win_UpdateCursorUpDown (140885, $698DA) with d0=1: +/-16 px, wraps, SFX MovingCursor, resets blink (timer $19, visible).", "src": "TextCtrlCode_YesNo: move.w #$160,d0; move.w #$F8,d1; InitWindowCursor:141882@$6A2F8"},
		{"path": "yesno.cursor_sprite", "value": {"tile": "$6E8", "size_px": {"w": 8, "h": 8}, "palette_line": 2, "priority": True, "map_offset": {"x": 0, "y": 0}, "blink": {"first_visible_frames": 25, "hidden_frames": 26, "visible_frames": 16}}, "basis": "code", "note": "$16=$6E8 (91773), $13=$40 (91772), Mappings_RedCursor (91902, ROM $4653A): 1 piece, size 0, tile +0, x 0. Tile $6E8 decoded: box outline colour 2 filled with colours D/B/C (line 2: $000C red, $02CE, $062E) = red filled box.", "src": "FieldObj_RedCursor / Mappings_RedCursor:91765@$463DA"},
		{"path": "yesno.result", "value": {"confirm": "Speak or Camp (new press) -> index (0=Yes,1=No)", "cancel": "Cancel -> 1 (No)", "store": "Yes_No_Option ($FFFFED53)", "after": "cursor cleared, window destroyed (animated), jump to script id, text area cleared"}, "basis": "code", "note": "141890-141925.", "src": "loc_6A308..loc_6A35A:141886@$6A308"},
		{"path": "font.dialogue", "value": {"label": "Art_DialogueFont", "rom": "$2A3542", "format": "uncompressed 1bpp, 16 bytes per glyph (8x16)", "glyphs": 80, "rendered_to": "VRAM $B000 (tile $580) as a 32x2-character bitmap, 2 tiles per char", "colours": {"ink": "$F", "paper": "$E"}}, "basis": "code", "note": "Address from GetFontGraphics 'lea $2A3542,a1' at $6A90C. ParseText: move.w #$F,d0 (text) / #$E,d1 (background) (142389-142390, ROM $6A938). TextCharacterToVRAM DMA: dest $B000 + col*64 + line*$800, length $20 words = 64 bytes = 2 tiles per character (142425-142446). Map attr $C5xx = priority, palette line 2.", "src": "Art_DialogueFont / ParseText:328497@$2A3542"},
		{"path": "font.window", "value": {"label": "ArtNem_Font", "rom": "$2A303A", "format": "Nemesis, 87 tiles 8x8", "vram": ["$681 (code 1 = 'A')", "$7C0 (second copy, reached by bytes >= $80)"], "colours": {"ink": "$F", "paper": "$E"}}, "basis": "rom_table", "note": "List at ROM $429CE: $680 ArtNem_WindowTiles ($2A2B7E, 128 tiles), $7C0 ArtNem_Font, $681 ArtNem_Font (86636-86643). Font overwrites window-tile slots $681-$6D7; frame/cursor tiles $6E7-$6FF survive.", "src": "Title_ArtPtrs:86640@$429CE title/field art list (rev1 else branch)"},
		{"path": "font.charsets", "value": {"dialogue": "script/charset.asm: ' '=0, A-Z=1-26, a-z=27-52, '.'=$35, apostrophe=$36, ','=$37, ':'=$39, '!'=$3A, '?'=$3B, '-'=$3C, '%'=$3F, '0'-'9'=$40-$49", "window": "general/tables/wincharset.asm: ' '=0, A-Z=1-26, '0'-'9'=$1B-$24, '-'=$31, '!'=$32, '?'=$33, ':'=$34, a-z=$39-$52, '.'=$53, apostrophe=$54, ','=$55"}, "basis": "rom_table", "note": "The two fonts use different code maps. Verified in ROM: 'Choose message speed.' at $2AA55E starts 03 40 47 47 (window map, a=$39); dialogue glyph $21 in Art_DialogueFont is 'g' (dialogue map, a=$1B). $38, $3D, $3E in the dialogue map are non-ASCII glyphs (likely quote marks).", "src": "TitleText2:340061 charset includes"},
		{"path": "palette.field_line2", "value": {"source": "loc_296300 (ROM $296300, 16 words)", "words": ["$0000", "$0000", "$0AAA", "$0666", "$06AE", "$026A", "$0026", "$02C2", "$0282", "$0A62", "$0CC4", "$02CE", "$062E", "$000C", "$0620", "$0EEE"], "rgb_0_7": [[0, 0, 0], [0, 0, 0], [5, 5, 5], [3, 3, 3], [7, 5, 3], [5, 3, 1], [3, 1, 0], [1, 6, 1], [1, 4, 1], [1, 3, 5], [2, 6, 6], [7, 6, 1], [7, 1, 3], [6, 0, 0], [0, 1, 3], [7, 7, 7]], "text_ink_F": {"word": "$0EEE", "rgb": [7, 7, 7]}, "text_paper_E": {"word": "$0620", "rgb": [0, 1, 3]}}, "unit": "CRAM word ----BBB-GGG-RRR-, rgb as [R,G,B] 0-7", "basis": "code", "note": "Map palettes supply lines 0,1,3; line 2 always comes from loc_296300 (111273-111275). Frame colours: 2 = light grey, 3 = dark grey, E = dark blue.", "src": "loc_53F14: lea loc_296300,a3; 8 longs -> line 2:111266@$53F14"},
		{"path": "palette.battle_line2", "value": {"index_E": {"word": "$0600", "rgb": [0, 0, 3]}, "index_F": {"word": "$062E", "rgb": [7, 1, 3]}, "index_9": {"word": "$0EEE", "rgb": [7, 7, 7]}, "index_A": {"word": "$0000", "rgb": [0, 0, 0]}, "vehicle_override_E_F": ["$0460", "$08A0"]}, "unit": "CRAM words", "basis": "code", "note": "Battle setup copies loc_76A4 into line 3 (not 2) and only pokes line-2 entries 9,A,E,F (11230-11245); the rest of line 2 is whatever was loaded before. The battle dialogue/message renderer was not traced, so which indices battle text uses is an open question.", "src": "loc_7634:11211@$7634"},
		{"path": "narration.renderer", "value": {"routine": "RunText2", "mode": "d4=1 (whole line at once)", "colours": {"ink": "$F", "paper": "$0 (transparent)"}, "line": "32 chars x 8x16, no window"}, "basis": "code", "note": "Used for title fading text (FadingText_DoFirstLine 86748) and the Event_GameStart narration over the Motavia background (152300).", "src": "RunText2 / loc_6AC54:142465@$6A9B0"},
		{"path": "narration.game_start_layout", "value": {"lines": [{"abs_cell": {"col": 5, "row": 8}, "tile_base": "$4200"}, {"abs_cell": {"col": 5, "row": 11}, "tile_base": "$4280"}, {"abs_cell": {"col": 5, "row": 14}, "tile_base": "$4300"}, {"abs_cell": {"col": 5, "row": 17}, "tile_base": "$4380"}], "line_pitch_rows": 3, "palette_line": 2}, "unit": "cells (camera reset to 0, so equals screen cells)", "basis": "code", "note": "Plane A buffer $FFFF8000: offset $40A = row 8 col 5, $58A = row 11, $70A = row 14, $88A = row 17. Colour F starts at $0666 (152499) and GameStart_FadeToWhite adds $222 every 4 frames up to $0EEE; rev1: 20 fade steps (moveq #$13, 152541), hold VInt_PrepareLoop $383 (152546), then GameStart_PlaneAFadeOut.", "src": "Event_GameStart: lea ($FFFF840A),a1 ... ($FFFF888A):152504"},
		{"path": "placename.window", "value": {"group": "WinGroup_PlaceName", "index": "N-2 (N = characters in the name)", "frame_w": "N+4 cells", "frame_h": 3, "y": 7, "x": "$11 - floor((N-2)/2)", "text_origin_rel": {"col": 2, "row": 1}}, "unit": "cells", "basis": "code", "note": "Entries ROM $695F8: 05 02 11 07, 06 02 11 07, 07 02 10 07, ... 0D 02 0D 07 (N=2..10). Opens instantly (Window_Render_Mode=1, 135840).", "src": "FieldRoutine_PlaceName loc_66434: d0 = count-2; Window_Create; LoadWindowTiles(x+2,y+1):135837@$66434"},
		{"path": "placename.duration", "value": {"frames": 120, "early_close": "any button held (Joypad_Held != 0, d-pad included) once timer <= $72, i.e. from the 6th frame", "close_mode": "instant"}, "unit": "frames", "basis": "code", "note": "Win_PlaceName (136190, ROM $66632) runs once per frame from the loop at 135857: subq timer; at 0 or (held and timer <= $72, $6663E) -> Window_Render_Mode=1, Window_Destroy.", "src": "loc_66434:135856@$66476 move.w #$78,($FFFFE200) / Win_PlaceName"},
	],
	"chrome": [
		{"path": "art.window_tiles.source", "value": "ArtNem_WindowTiles (graphics/windows/Tiles Nemesis.bin), Nemesis, 128 tiles, XOR mode", "basis": "rom_table", "note": "Located by byte-matching the binclude file in the ROM; header word $807F... decoded with a Python Nemesis decoder: 128 tiles = $680-$6FF", "src": "ArtNem_WindowTiles:328482@$2A2B7E"},
		{"path": "art.window_tiles.vram_tile", "value": "$680", "unit": "tile index", "basis": "code", "note": "USA else-branch entry 'dc.w $680 / dc.l ArtNem_WindowTiles'; VRAM byte address = tile*32 = $D000", "src": "Title_ArtPtrs:86637"},
		{"path": "art.window_tiles.only_loader", "value": "Title_ArtPtrs is the only reference to ArtNem_WindowTiles (pointer $002A2B7E occurs once in the ROM, at $429D0 inside Title_ArtPtrs). No field or battle code reloads $680-$6FF; GameMode_LoadBattle clears only VRAM $C000-$CFFF, $E000-$EFFF, $F400-$F7FF.", "basis": "inferred", "note": "The tiles loaded on the title stay resident in VRAM for field and battle. Battle VRAM fills are at ps4.asm 9937-9975.", "src": "Title_ArtPtrs / GameMode_LoadBattle:86637@$429D0"},
		{"path": "art.window_font.source", "value": "ArtNem_Font (graphics/font/Font nemesis.bin, USA branch), Nemesis, 87 tiles, no XOR", "basis": "rom_table", "note": "Font glyph 0 is 'A'", "src": "ArtNem_Font:328491@$2A303A"},
		{"path": "art.window_font.vram_tile.primary", "value": "$681", "unit": "tile index", "basis": "code", "note": "USA-only second load of ArtNem_Font at $681, so text byte $01 ('A') + $680 = $681 = glyph 0. Covers $681-$6D7 and overwrites window-tile slots 1..$57. Window tiles $6D8-$6FF (frame, cursor box and other icons) survive.", "src": "Title_ArtPtrs:86642"},
		{"path": "art.window_font.vram_tile.secondary", "value": "$7C0", "unit": "tile index", "basis": "code", "note": "Second copy at $7C0 (VRAM $F800), used by text bytes >= $80 (LoadWindowTiles adds $C0 to them) and by the scroll-text arrow sprite (tile $7F6). 87 tiles from $7C0 run past $7FF and wrap to VRAM $0000; field art overwrites that part later.", "src": "Title_ArtPtrs:86640"},
		{"path": "art.dialogue_font.source", "value": "Art_DialogueFont (graphics/font/Dialogue Font.bin, USA), uncompressed 1bpp, 16 bytes per glyph = 8x16 px, 80 glyphs", "basis": "rom_table", "note": "GetFontGraphics (USA branch) does glyph*16 (lsl #4) into Art_DialogueFont", "src": "Art_DialogueFont:328502@$2A3542"},
		{"path": "art.dialogue_font.glyph_size", "value": [8, 16], "unit": "px", "basis": "code", "note": "andi #$7F, lsl #4: 16 bytes per glyph; ParseText expands each bit to a 4bpp pixel", "src": "GetFontGraphics:142355@$6A8F8"},
		{"path": "art.dialogue_font.ink_index", "value": 15, "unit": "palette index", "basis": "code", "note": "move.w #$F,d0 ; white color (for text)", "src": "ParseText:142389@$6A91C"},
		{"path": "art.dialogue_font.bg_index", "value": 14, "unit": "palette index", "basis": "code", "note": "move.w #$E,d1 ; blue color (for background)", "src": "ParseText:142390@$6A91C"},
		{"path": "art.dialogue_font.tiles", "value": "Rendered at runtime into tiles $580-$5FF, palette line 2, priority (plane words $C580..$C5FF)", "basis": "rom_table", "note": "USA else-branch tile table just above GetFontGraphics", "src": "TextBufferPlaneMaps:142305 GetFontGraphics table"},
		{"path": "frame.tile.corner_tl", "value": "$C6E9", "unit": "plane word", "basis": "code", "note": "tile $6E9, palette 2, priority", "src": "Window_Draw:139059@$68658"},
		{"path": "frame.tile.top_edge", "value": "$C6EA", "unit": "plane word", "basis": "code", "src": "Window_Draw:139066@$68658"},
		{"path": "frame.tile.corner_tr", "value": "$CEE9", "unit": "plane word", "basis": "code", "note": "h-flip of $6E9", "src": "Window_Draw:139071@$68658"},
		{"path": "frame.tile.left_edge", "value": "$C6F3", "unit": "plane word", "basis": "code", "src": "Window_Draw:139080@$68658"},
		{"path": "frame.tile.fill", "value": "$C680", "unit": "plane word", "basis": "code", "note": "tile $680 is solid colour 14", "src": "Window_Draw:139087@$68658"},
		{"path": "frame.tile.right_edge", "value": "$CEF3", "unit": "plane word", "basis": "code", "note": "h-flip of $6F3", "src": "Window_Draw:139092@$68658"},
		{"path": "frame.tile.corner_bl", "value": "$D6E9", "unit": "plane word", "basis": "code", "note": "v-flip of $6E9", "src": "Window_Draw:139100@$68658"},
		{"path": "frame.tile.bottom_edge", "value": "$D6EA", "unit": "plane word", "basis": "code", "note": "v-flip of $6EA", "src": "Window_Draw:139107@$68658"},
		{"path": "frame.tile.corner_br", "value": "$DEE9", "unit": "plane word", "basis": "code", "note": "h+v flip of $6E9", "src": "Window_Draw:139112@$68658"},
		{"path": "frame.colour_indices", "value": {"outer_margin_and_fill": 14, "outer_line": 3, "inner_line": 2}, "unit": "palette index", "basis": "rom_table", "note": "From decoded pixels: edge rows are E,3,2,3 (top, 3 px of line, 1 px margin) and side cols are E,3,2,2,3 (4 px of line, 1 px margin). The corner is rounded (see glyph_pixels $6E9).", "src": "ArtNem_WindowTiles:328482@$2A2B7E"},
		{"path": "frame.window_record", "value": "WinGroup entry = 8 bytes: width-1, height-1, X cell, Y cell, dc.l update routine", "basis": "code", "note": "Window_Draw adds 1 to width and height (138999-139000); X/Y are plane-A cells relative to the coarse camera cell (GetPlaneAOffset adds Camera>>3)", "src": "Window_BackupTiles / Window_Draw:138941@$685B6"},
		{"path": "frame.screen_position_formula", "value": "screen_px = cell*8 - (Camera_FG & 7) for both axes", "unit": "px", "basis": "inferred", "note": "GetPlaneAOffset adds (Camera_X_Pos_FG>>3) to X and (Camera_Y_Pos_FG>>3) to Y. The plane scrolls with the camera, so on screen a window sits at cell*8 minus the camera's fine scroll. Camera is 0 on the title.", "src": "GetPlaneAOffset:139301@$6893A"},
		{"path": "frame.open_animation", "value": "Grows horizontally from the centre: drawn width 2,4,6..(full) cells, one step per frame (DMAPlane_A_VInt), full height at once; ceil(W/2) frames. Window_Render_Mode bit0 set = draw instantly; bit1 = one step every other frame.", "unit": "frames", "basis": "code", "note": "Title menu windows 3/4 animate (7 frames for 14-wide). Slot/erase/sound-test windows set bit0 and draw at once.", "src": "loc_68690:138994"},
		{"path": "frame.window_vs_battle_palette", "value": "Battle windows use the same tiles $6E9/$6EA/$6F3/$680 but palette line 3 (plane words $E6E9/$E6EA/$E6F3, fill $E680). In a vehicle battle they use tiles $198/$199/$19A.", "basis": "code", "note": "USA (revision>0) Battle_SetupWindow", "src": "Battle_SetupWindow:313977@$27DAF6"},
		{"path": "frame.selected_marker", "value": "$C6E8", "unit": "plane word", "basis": "code", "note": "On confirm, the cursor's cell is overwritten in plane A with tile $6E8 (the filled red box), so the choice stays marked in the window. Cell = ((sprite - 128) rounded up to a multiple of 8) / 8", "src": "loc_69A32:141006"},
		{"path": "frame.option_slot_glyph", "value": "$67", "unit": "text byte", "basis": "rom_table", "note": "Menu items start with byte $67 = tile $6E7, an empty grey-outlined box. The red cursor sprite sits on top of it.", "src": "WinTiles_ContStartEraseString:338762"},
		{"path": "palette.window_line", "value": 2, "unit": "palette line (0-based)", "basis": "code", "note": "$C6E9: bits 13-14 = 2 (line 2 = Palette_Line_3 at RAM $FFFFFB40)", "src": "Window_Draw:139059@$68658"},
		{"path": "palette.field.line2_source", "value": "loc_296300 copied into palette line 2 on every field map load; map palettes supply lines 0, 1 and 3", "basis": "code", "note": "Map palette words 0-31 go to lines 0-1, loc_296300 to line 2, map words 32-47 to line 3", "src": "loc_53F14:111266"},
		{"path": "palette.title_menu.line2_source", "value": "loc_296300 copied into Palette_Line_3 (line 2) after PRESS START", "basis": "code", "src": "TitleRoutine_PressStartButton (loc_42C90):86975"},
		{"path": "palette.battle.line3_source", "value": "loc_76A4 words 0-14 copied to palette line 3 indices 1-15", "basis": "code", "note": "trap #1 with d7=$E copies 15 words to Palette_Table_Buffer+$62. Same as the field window palette except index 14 = $0600 (field $0620). Vehicle battles offset the table and set line 3 idx 14/15 = $0460/$08A0.", "src": "loc_7634:11227@$7634"},
		{"path": "palette.window.fill_index", "value": 14, "unit": "palette index", "basis": "rom_table", "src": "ArtNem_WindowTiles tile $680:328482@$2A2B7E"},
		{"path": "palette.window.text_ink_index", "value": 15, "unit": "palette index", "basis": "rom_table", "note": "Glyph pixels use only F (ink) and E (bg); a few icon glyphs use 0/1/2", "src": "ArtNem_Font:328491@$2A303A"},
		{"path": "palette.window.cursor_box_indices", "value": {"border": 2, "body": 13, "highlight": [11, 12], "corners": 14}, "unit": "palette index", "basis": "rom_table", "note": "Line 2: 13=$000C red, 11=$02CE, 12=$062E", "src": "ArtNem_WindowTiles:328482@$2A2B7E tile $6E8"},
		{"path": "glyph.window.cell", "value": [8, 8], "unit": "px", "basis": "code", "note": "one plane word per text byte (move.w d1,(a1)+)", "src": "LoadWindowTiles:141066@$69A64"},
		{"path": "glyph.window.advance", "value": 8, "unit": "px", "basis": "code", "note": "fixed advance, one cell per byte", "src": "LoadWindowTiles:141067@$69A64"},
		{"path": "glyph.window.tile_formula", "value": "tile = byte + d2 + $680 (d2 usually $C000 = line 2 + priority); bytes $80-$EF add a further $C0 (-> $7C0 + byte-$80); bytes $F0-$FF are control codes", "basis": "code", "note": "addi #$680 at 141037; addi #$C0 for negative bytes at 141064; $F0 check at 141053", "src": "LoadWindowTiles:141037@$69A64"},
		{"path": "glyph.window.ink_bg_shadow", "value": {"ink": 15, "background": 14, "shadow": None}, "unit": "palette index", "basis": "rom_table", "note": "Decoded font: 1777 px of F, 3702 px of E, no third text colour, so no drop shadow. Capitals and digits fill rows 0-6 and cols 0-6. Row 7 and col 7 are blank (1 px spacing built into the cell). Lowercase descenders reach row 7.", "src": "ArtNem_Font:328491@$2A303A"},
		{"path": "glyph.window.control_codes", "value": {"$FB": "new line (next row at line start)", "$FC": "skip two rows (line start not updated)", "$FD": "show scroll arrow at VDP (368,330) and wait for a button", "$FE": "end (no extra frame)", "$FF": "end + one DMAPlane_A_VInt frame"}, "basis": "code", "note": "$FB=loc_69E74, $FC=loc_69E8A, $FD=loc_69EAE", "src": "Win_CtrlCodesJmpTbl:141094"},
		{"path": "glyph.window.typing_speed", "value": "If d4=0, one character every Message_Speed+1 frames; holding A/B/C/Start makes it one per frame. d4=1 draws the whole string in one frame.", "unit": "frames", "basis": "code", "src": "LoadWindowTiles:141074@$69A64"},
		{"path": "glyph.dialogue.cell", "value": [8, 16], "unit": "px", "basis": "code", "note": "USA dialogue/intro text font: 8x16, 1bpp, fixed 8 px advance. Cap height rows 3-12, descenders to row 14.", "src": "GetFontGraphics:142356@$6A8F8"},
		{"path": "cursor.red.object_id", "value": "$34", "basis": "code", "note": "FieldObjectsJmpTbl entry $34 -> FieldObj_RedCursor (ps4.asm 98005). The object sits in RAM at Red_Cursor ($FFFFC280).", "src": "InitWindowCursor:140827@$6982C"},
		{"path": "cursor.red.code_addr", "value": "$463DC", "basis": "rom_table", "note": "Found by matching 'move.l #SprMapsPtrs_RedCursor($46504),8(a4)' bytes", "src": "FieldObj_RedCursor:91765@$463DC"},
		{"path": "cursor.red.art_tile", "value": "$6E8", "unit": "tile", "basis": "code", "note": "Window tile $6E8: 8x8 red box with grey border", "src": "FieldObj_RedCursor:91773@$463DC"},
		{"path": "cursor.red.palette", "value": 2, "unit": "palette line", "basis": "code", "note": "move.b #$40,$13(a4) is OR'd into the high attribute byte, which selects line 2", "src": "FieldObj_RedCursor:91772@$463DC"},
		{"path": "cursor.red.priority", "value": True, "basis": "code", "note": "bset #4,render_flags makes Field_FillSpriteAttributes set attribute bit 15. Sprite attribute = $C6E8", "src": "FieldObj_RedCursor:91771@$463DC"},
		{"path": "cursor.red.mapping", "value": {"pieces": 1, "y": 0, "size": "1x1 cell (8x8)", "tile_add": 0, "x": 0, "x_hflip": -8}, "basis": "rom_table", "note": "Piece = 6 bytes: y(s8), VDP size byte, tile hi, tile lo, x(s8), x-when-flipped(s8). Read by Field_FillSpriteAttributes at ps4.asm 89212.", "src": "Mappings_RedCursor:91902@$4653A"},
		{"path": "cursor.red.anim", "value": {"frames": 1, "duration_byte": 4}, "basis": "rom_table", "note": "dc.b $01,$04: one frame, so no visible animation", "src": "SprMapsData_RedCursor:91874@$4651A"},
		{"path": "cursor.red.blink", "value": {"initial_visible_frames": 26, "hidden_frames": 26, "visible_frames": 16}, "unit": "frames", "basis": "code", "note": "timer=$19 on init. Each update does timer-1; on underflow timer=$F and visibility toggles; when it becomes hidden, timer += $A (=$19). So visible 26, then repeat hidden 26 / visible 16. Win_UpdateCursorUpDown resets timer=$19 and shows the cursor on every move (140897-140898). One update per frame in menu loops (loc_69F3C).", "src": "FieldObj_RedCursor:91774@$463DC"},
		{"path": "cursor.red.position_formula", "value": "VDP_x = d0 - (Camera_X_Pos_FG & 7); VDP_y = d1 - (Camera_Y_Pos_FG & 7) + 16*option_index; screen = VDP - 128", "unit": "px", "basis": "code", "note": "d0/d1 are caller immediates in VDP sprite space (128,128 origin), normally (textX*8+128, textY*8+128) of the item's first cell", "src": "InitWindowCursor:140824@$6982C"},
		{"path": "cursor.red.step", "value": 16, "unit": "px", "basis": "code", "note": "Up/Down move by 16 px (two text rows) and wrap: Up past index 0 nets +16*max (y goes to the last row); Down past max nets -16*max", "src": "Win_UpdateCursorUpDown:140899@$698DA"},
		{"path": "cursor.red.sfx_move", "value": "SFXID_MovingCursor", "basis": "code", "src": "Win_UpdateCursorUpDown:140896@$698DA"},
		{"path": "cursor.scroll_arrow.object_id", "value": "$30", "basis": "code", "note": "FieldObjectsJmpTbl $30 -> FieldObj_ScrollTextArrow (98004). The object sits in RAM at Text_Scroll_Arrow ($FFFFC2C0).", "src": "loc_69EAE:141414"},
		{"path": "cursor.scroll_arrow.code_addr", "value": "$4638A", "basis": "rom_table", "src": "FieldObj_ScrollTextArrow:91741@$4638A"},
		{"path": "cursor.scroll_arrow.art_tile", "value": "$7F6", "unit": "tile", "basis": "code", "note": "= font copy at $7C0 + glyph $36/$37: a 16x8 down-pointing triangle in colours 1/2/F (see glyph_pixels font:$37,$38)", "src": "FieldObj_ScrollTextArrow:91747@$4638A"},
		{"path": "cursor.scroll_arrow.palette_priority", "value": {"palette": 2, "priority": True}, "basis": "code", "src": "FieldObj_ScrollTextArrow:91746@$4638A"},
		{"path": "cursor.scroll_arrow.mapping", "value": {"pieces": 1, "y": 0, "size": "2x1 cells (16x8)", "tile_add": 0, "x": 0, "x_hflip": -16}, "basis": "rom_table", "src": "Mappings_ScrollTextArrow:91895@$46532"},
		{"path": "cursor.scroll_arrow.blink", "value": {"initial_visible_frames": 26, "hidden_frames": 26, "visible_frames": 16}, "unit": "frames", "basis": "code", "note": "Same timer logic as the red cursor", "src": "FieldObj_ScrollTextArrow:91749@$4638A"},
		{"path": "cursor.scroll_arrow.pos.window_text", "value": {"vdp": [368, 330], "screen": [240, 202]}, "unit": "px", "basis": "code", "note": "$FD code in LoadWindowTiles. No camera fine-scroll correction.", "src": "loc_69EAE:141415"},
		{"path": "cursor.scroll_arrow.pos.dialogue", "value": {"vdp": [392, 330], "screen": [264, 202], "minus_camera_fine": True}, "unit": "px", "basis": "code", "note": "RunText dialogue wait. VDP x/y minus (Camera_FG & 7).", "src": "loc_6A3FC:141979"},
		{"path": "cursor.save_slot.object_id", "value": "$358", "basis": "code", "note": "FieldObjectsJmpTbl $358 -> FieldObj_SaveSlotCursor (98206)", "src": "Title_ContinueOption:87570"},
		{"path": "cursor.save_slot.code_addr", "value": "$46434", "basis": "rom_table", "src": "FieldObj_SaveSlotCursor:91789@$46434"},
		{"path": "cursor.save_slot.art", "value": "ArtNem_SaveBlockGlowingCursor, 11 tiles, loaded at tile $5E4, palette line 0, no priority flag set", "basis": "code", "note": "art_tile=$5E4 (87586); $13=0 so palette 0 (91796)", "src": "TitleRoutine_PickOption:87430@$1D2096"},
		{"path": "cursor.save_slot.mapping", "value": "19 pieces forming a 96x80 px (12x10 cell) outline in colour 2, with the slot number '1'/'2'/'3' (tile +2/+9/+A) in the top-left run. Corner and edge pieces use flip bits ($0800 h, $1000 v).", "basis": "rom_table", "note": "One mapping per slot, picked by facing_dir = slot*4 (loc_46508). Same footprint as slot windows 0-2.", "src": "loc_46542/loc_465B6/loc_4662A:91909@$46542"},
		{"path": "cursor.save_slot.position", "value": "curr_x = $10 + slot*$60, curr_y = $80 (world px). Sprite = curr + 128 - camera, so screen (16+96*slot, 128).", "unit": "px", "basis": "code", "note": "Matches slot windows at cells (2|14|26, 16)", "src": "Title_ContinueOption:87583"},
		{"path": "cursor.save_slot.move", "value": "Left/Right: slot +-1 (clamped 0..2, no wrap), x jumps by 48 px and x-velocity is set to +-5.0 px/frame, which decays by 0.25 each frame to 0 (glide of about 47.5 px over 19 frames). On confirm, x snaps to $10+slot*$60.", "basis": "code", "note": "The two moves sum to about 95.5 px rather than 96; the confirm snap at 87605 fixes this", "src": "FieldObj_SaveSlotCursor:91803@$46434"},
		{"path": "cursor.save_slot.glow", "value": "Palette line 0 index 2 cycles $02EE,$04EA,$06E6,$04EA lasting 3,1,5,1 frames (10-frame loop)", "basis": "code", "note": "The duration and colour pointers both use loc_4415E, so the durations come from the colour bytes ($02,$EE,$04,$EA as signed bytes). The $09,$04,$09,$04 bytes after them are never read. Effective timing worked out by hand, so this is inferred.", "src": "loc_44130:88364"},
		{"path": "sega.logo.placement", "value": {"cell": [12, 11], "size_cells": [17, 5], "art_tile_base": "$10", "plane": "A"}, "basis": "code", "note": "Plane buffer $FFFF8598: row 11, col 12; USA width $11=17 (84266)", "src": "GameMode_Sega:84260@$4103A"},
		{"path": "sega.fade_in_target", "value": "Whole palette = $0E00 (pure blue 7)", "basis": "code", "note": "Pal_FadeIn: each frame every channel steps +1 toward the target (14 frames max for $E)", "src": "GameMode_Sega:84274@$4103A"},
		{"path": "sega.hold_frames", "value": 180, "unit": "frames", "basis": "code", "note": "d1=$B3 with dbne, so 180 frames; Start skips", "src": "GameMode_Sega:84285@$4103A"},
		{"path": "sega.music", "value": "MusicID_EndOfTheMillennium starts after the fade-in", "basis": "code", "src": "GameMode_Sega:84286@$4103A"},
		{"path": "sega.palette_cycle", "value": "One step every 5 frames. Steps 0-7: colours 0,1 = $E00,$C00,..,$000 (blue fades out). Steps 8-13: colours 2-6 take blues from loc_411C0, colours 13..8 take low bytes from loc_411C8. Steps 14-20: colour 1 += $222 (to white). After step 20 it stops.", "basis": "code", "note": "Tables loc_411B8/loc_411C0/loc_411C8 at 84396-84407", "src": "DoSegaPaletteCycling:84331@$41110"},
		{"path": "sega.exit", "value": "loc_410E2 writes the final palette, then PalFadeOut_ClrSpriteTbl (each frame every channel -1 to black, display off) and Game_Mode_Index += 4 (Title)", "basis": "code", "src": "GameMode_Sega:84297@$4103A"},
		{"path": "title.routines", "value": ["0 FadingText", "4 PressStartButton", "8 CharPortraits", "$C ScrollingText", "$10 PickOption"], "basis": "code", "src": "TitleRoutinePtrs:86194"},
		{"path": "title.art", "value": [{"tile": "$CA", "art": "ArtNem_TitleCopyrightText"}, {"tile": "$D8", "art": "ArtNem_PressStartButton"}, {"tile": "$E3", "art": "ArtNem_TitleBackground"}, {"tile": "$680", "art": "ArtNem_WindowTiles"}, {"tile": "$7C0", "art": "ArtNem_Font"}, {"tile": "$681", "art": "ArtNem_Font"}], "basis": "code", "note": "USA else-branch", "src": "Title_ArtPtrs:86629"},
		{"path": "title.palette", "value": "Pal_TitleScreen (64 words) is loaded. Line 1 and line 2 index 15 start at 0 and are faded in by the intro text.", "basis": "code", "note": "Line 1 and line 2 index 15 are set to 0 at 86307-86308", "src": "TitleRoutine_FadingText:86237@$424F2"},
		{"path": "title.intro.bg_scroll", "value": "Camera_Y_Pos_BG starts at $FF20.0000 (-224 px) and gains $2280/65536 = 0.13477 px per frame. TextCounter counts whole pixels. The intro ends when TextCounter = $E0 (frame ~1663, about 27.7 s).", "basis": "code", "note": "Frame of counter n = ceil(n*65536/8832)", "src": "TitleRoutine_FadingText:86321@$424F2"},
		{"path": "title.intro.text_rows", "value": {"line1": {"cell": [9, 11], "palette": 1, "plane": "A"}, "line2": {"cell": [9, 15], "palette": 2, "plane": "A"}}, "basis": "code", "note": "Plane buffer $FFFF8592 / $FFFF8792. Drawn with RunText2 using the 8x16 dialogue font, so each line covers 2 cell rows.", "src": "FadingText_DoFirstLine/DoSecondLine:86752"},
		{"path": "title.intro.fade_step", "value": "Index 15 of the line's palette changes by $222 when (Main_Frame_Count & 7) == 0: 7 steps 0->$EEE (~56 frames). Fade-out goes $EEE->0 in 7 steps, and the next step clears the two text rows.", "basis": "code", "src": "FadingText_DoFadeInLine1:86813"},
		{"path": "title.skip_intro", "value": "Start during the intro (or during the attract scroll) jumps to loc_427DA: full title with logo, no fading text", "basis": "code", "src": "TitleRoutine_FadingTextLoop:86316"},
		{"path": "title.bg_reveal", "value": "After the intro, a 27-step side wipe (one plane-A DMA per step) reveals the left part (6 cols at col 0) and right part (26 cols at col 14) of the background around the 8-col bar (cols 6-13)", "basis": "inferred", "note": "Loop d7=$1A; the plane maps go in at 86376-86385", "src": "loc_4276A:86405"},
		{"path": "title.logo.placement", "value": {"cell": [11, 3], "size_cells": [17, 13], "plane": "A", "art_tile_base": "$10"}, "basis": "code", "note": "Plane buffer $FFFF8196", "src": "loc_427DA:86477"},
		{"path": "title.millennium.placement", "value": {"cell": [5, 17], "size_cells": [29, 3], "plane": "A", "art_tile_base": "$92"}, "basis": "code", "note": "Plane buffer $FFFF888A; USA tile base $92 (86487)", "src": "loc_427DA:86492"},
		{"path": "title.logo.reveal", "value": "Dissolve-in of logo+millennium art: 23 frames, pixel mask widened 11 times (every 2nd frame)", "basis": "code", "note": "Stops at count $18. Each step ANDs the decompressed art with a nibble mask (d0 |= rol(d0,3)) and DMAs $BA0 words to VRAM $200.", "src": "loc_428E0:86513"},
		{"path": "title.press_start.placement", "value": {"cell": [11, 22], "size_cells": [18, 1], "palette": 2, "art_tile_base": "$D8"}, "basis": "code", "note": "USA: plane word base $40D8, plane buffer $FFFF8B16, width $12", "src": "loc_4295C:86594"},
		{"path": "title.copyright.placement", "value": {"cell": [12, 25], "size_cells": [17, 1], "palette": 1, "art_tile_base": "$CA"}, "basis": "code", "note": "USA: plane word base $20CA, plane buffer $FFFF8C98, width $11", "src": "loc_4295C:86603"},
		{"path": "title.press_start.idle_timeout", "value": 564, "unit": "frames", "basis": "code", "note": "USA d0=$233 with dbf, then fade out to CharPortraits (attract)", "src": "TitleRoutine_PressStartButton:86903@$42BDA"},
		{"path": "title.press_start.colour_cycle", "value": "Palette line 2 index 5 = PressStartButtonCyclingPal[(frame>>2)&31], updated every 4 frames (128-frame loop)", "basis": "code", "note": "Table at 87003: 8x$04EE, ramp to $000A, 8x$000A, ramp back", "src": "DoPressStartButtonCyclingPal:86987@$42CC0"},
		{"path": "title.press_start.on_start", "value": "Logo dissolves out over 8 frames, plane A cleared, loc_296300 goes into palette line 2, music stops, wait 10 frames, then PickOption (SFXID_Selection)", "basis": "code", "note": "DoDMAPlanesLoop d0=9 waits 10 frames (86981)", "src": "loc_42C0E:86920"},
		{"path": "title.attract.portraits", "value": "Rune portrait (40x11 at cell row 1) shows for 20 frames. Wren (14x28 at col 22) for 30 frames, Rika (40x11 at row 14) for 24, Chaz (14x28 at col 4) for 25. Each new portrait darkens the earlier palette lines (DarkenPalettes: -2 per channel). Then fade out and wait 60 frames.", "basis": "code", "note": "VInt_PrepareLoop counts $13,$1D,$17,$18 then $3B (+1 each)", "src": "TitleRoutine_CharPortraits:87040@$42D26"},
		{"path": "title.attract.scroll_text", "value": "Letterboxed text crawl on plane A: scrolls up 0.25 px per frame, a new line every 96 frames at col 6, rows 3 apart, 8x16 font on palette 2. Stops after Title_ScrollDelay=$2C (44) lines (~4224 frames), dissolves out (16 steps, every 4 frames), stops music, fades and soft-resets to the Sega screen.", "basis": "code", "note": "Constant at ps4.constants.asm 1907 (USA). Text is TitleText2 at 340112.", "src": "TitleRoutine_ScrollingText:87338@$43252"},
		{"path": "title.menu.window_saved", "value": {"winGroupOther": 3, "cell": [13, 10], "size_cells": [14, 7], "pixels": [104, 80, 112, 56]}, "basis": "rom_table", "note": "dc.b $0D,$06,$0D,$0A. Pixels = x,y,w,h", "src": "WinGroup_Other:140754"},
		{"path": "title.menu.text_saved", "value": {"rom_text": "$2A9EE0", "count": 3}, "basis": "rom_table", "note": "Drawn at cell (14,11). Rows 11/13/15 ($FB,$FB between items). □ = byte $67, tile $6E7.", "src": "WinTiles_ContStartEraseString:338762"},
		{"path": "title.menu.cursor_saved", "value": {"vdp": [240, 216], "screen": [112, 88], "options": 3, "wrap": True}, "unit": "px", "basis": "code", "note": "InitWindowCursor d0=$F0, d1=$D8; Win_UpdateCursorUpDown d0=2", "src": "TitleRoutine_PickOption:87476@$43354"},
		{"path": "title.menu.window_nodata", "value": {"winGroupOther": 4, "cell": [13, 12], "size_cells": [14, 3], "pixels": [104, 96, 112, 24]}, "basis": "rom_table", "note": "Used when no slot has data (Title_NoSavedData)", "src": "WinGroup_Other:140757"},
		{"path": "title.menu.text_nodata", "value": {"rom_text": "$2A9ED8", "count": 1}, "basis": "rom_table", "note": "At cell (14,13)", "src": "WinTiles_StartString:338756"},
		{"path": "title.menu.cursor_nodata", "value": {"vdp": [240, 232], "screen": [112, 104]}, "unit": "px", "basis": "code", "note": "After confirm, the marker is stamped and the game waits 20 frames before starting", "src": "Title_NoSavedData:87530"},
		{"path": "title.menu.confirm_buttons", "value": "A, C or Start confirm (ButtonSpeak|ButtonCamp|ButtonStart). B (Cancel) opens the Sound Test only when SRAM Game_Cleared_Flag == 1.", "basis": "code", "note": "Default button map: bit4 B=Cancel, bit5 C=Speak, bit6 A=Camp", "src": "TitleRoutine_PickOption:87484@$43354"},
		{"path": "title.slots.windows", "value": [{"winGroupOther": 0, "cell": [2, 16]}, {"winGroupOther": 1, "cell": [14, 16]}, {"winGroupOther": 2, "cell": [26, 16]}], "basis": "rom_table", "note": "Each 12x10 cells (96x80 px) at y=128 px, drawn instantly (Window_Render_Mode bit0)", "src": "WinGroup_Other:140745"},
		{"path": "title.slots.content", "value": {"slot_number": "bold digit '1'..'3' (text byte $A5+slot -> tile $7E5+) on the top frame row at (X+2, Y)", "filled": {"name_level": "'Chaz:LV' at (X+1,Y+6) + 3-digit level at (X+8,Y+6)", "money": "digits at (X+1,Y+8) + 'M' at (X+9,Y+8)", "party_sprites": "up to 5 field sprites at world x=$18,$28,$38,$48,$58 (+slot offset), y=$88"}, "empty": "'NO DATA' at (X+2,Y+4)"}, "basis": "code", "note": "(X,Y) = the window's cell. USA uses X+1 for 'Chaz:LV' (87979). Party sprite table loc_43D0C at 88072.", "src": "loc_43B18:87928"},
		{"path": "title.erase.prompt_window", "value": {"winGroupOther": 5, "cell": [6, 10], "size_cells": [21, 5]}, "basis": "rom_table", "note": "USA else-branch $14,$04,$06,$0A", "src": "WinGroup_Other:140764"},
		{"path": "title.erase.prompt_text", "value": ["<slot digit>:LV<2 digits> Are you sure", "you want to erase?"], "basis": "code", "note": "Typed letter by letter (d4=0) at (7,11), second line at (7,13) via $FC. String loc_2A9F1A at 338796.", "src": "loc_43922:87799"},
		{"path": "title.erase.yesno_window", "value": {"winGroupOther": 6, "cell": [28, 9], "size_cells": [7, 5], "text": ["□ YES", "□ NO"], "default": "NO"}, "basis": "code", "note": "Cursor VDP ($168,$D0) + 16*1, so screen (232, 96) on NO; Window_Option_Index_3 = 1", "src": "loc_43922:87855"},
		{"path": "title.erase.confirm", "value": "YES: stamp marker, wait 20 frames, SFXID_EnemyKilled, erase slot, close all windows, back to the menu. NO or B: close the prompt windows and pick a slot again.", "basis": "code", "src": "loc_43A4C:87886"},
		{"path": "title.continue.confirm", "value": "SFXID_Selection, party sprites of the chosen slot animate, wait 30 frames (DoMapUpdateLoop $1D), close windows, fade out, load the save. Empty slots are ignored. B returns to the menu.", "basis": "code", "src": "loc_4368E:87641"},
		{"path": "title.sound_test.layout", "value": {"help_window": {"winGroupOther": 7, "cell": [4, 22], "size_cells": [22, 3], "text": "START BUTTON to exit", "text_palette": 1}, "keys_window": {"winGroupOther": 8, "cell": [27, 18], "size_cells": [9, 7], "text": ["C: PLAY", "B: FADE", "A: STOP"], "text_palette": 1}, "track_window": {"winGroupOther": 9, "cell": [0, 10], "size_cells": [40, 4], "number": "3 digits at (3,10) on the top frame, between tiles $C6E6 at (2,10) and $CEE6 at (5,10)", "title": "song name at (4,11)", "composer": "'GAKI CHAN' or '     IPPO' at (27,12)"}}, "basis": "code", "note": "Help/key text uses d2=$A000 (palette line 1). The code sets line 1 idx 14/15 = $0620/$0CC4 (88390). Shadow/highlight mode is on ($8C89, 88446). 48 tracks (0-$2F), Up/Left and Down/Right wrap.", "src": "Title_SoundTest:88449"},
		{"path": "title.start.new_game", "value": "PalFadeOut, then Game_Mode_Index += 8 (Field) with Event_Index $9F (opening)", "basis": "code", "src": "Title_StartOption:87692"},
		{"path": "gameover.window", "value": {"cell": [10, 16], "size_cells": [20, 5], "vehicle_cell": [10, 10], "palette": 3}, "basis": "code", "note": "Plane-A offset $8814 (vehicle $8514), d1=$14, d2=5; tiles from Battle_SetupWindow", "src": "Battle_OpenDefeatedMsg:6424@$44E8"},
		{"path": "gameover.text", "value": "<name> defeated...!", "basis": "rom_table", "note": "The name is copied from the pointer at RAM $FFFF4404 (probably the party leader). Text starts at window interior (+1,+1).", "src": "loc_27E732:311346"},
		{"path": "gameover.open_anim", "value": "Window grows 2 cells per battle frame, centred (Battle_CreateWindow): 10 steps", "basis": "code", "src": "Battle_CreateWindow:1656@$FBE"},
		{"path": "gameover.hold", "value": 120, "unit": "frames", "basis": "code", "note": "Timer $78; Battle_DefeatedMsg counts it down", "src": "Battle_OpenDefeatedMsg:6454@$44E8"},
		{"path": "gameover.exit", "value": "Game_Mode_Index = 0 (Sega screen), PalFadeOut_ClrSpriteTbl, clear planes and VRAM $C000-$CFFF/$E000-$EFFF. There is no continue option: the player goes through Sega logo and title and must CONTINUE from a save.", "basis": "code", "src": "Battle_DefeatedMsg:6460@$4572"},
		{"path": "gameover.music", "value": "USA keeps the battle music playing (only revision 0 stops it). In a vehicle, USA plays MusicID_Explosion when the party is wiped.", "basis": "code", "note": "Vehicle sound at 12768-12770", "src": "Battle_OpenDefeatedMsg:6419@$44E8"},
	],
}

MENUS = {
	"conventions": {
		"coordinates": "8x8 cells on the 40x28 screen (320x224). Window rects are (w,h,x,y) as stored in the window table; the frame is (w+1)x(h+1) cells with its top-left at (x,y), so the interior is cols x+1..x+w-1, rows y+1..y+h-1 and the bottom frame row is y+h.",
		"text_origin_tiles": "absolute screen cell where the first LoadWindowTiles call of the window starts (usually x+1,y+1).",
		"columns": "col_offset = cells from text_origin_tiles; col_rel (tech/skill/order/talk/macro part) = cells from the window's x; numbers[].col/row are absolute screen cells unless written as a formula.",
		"row_step_tiles": "rows advance with control byte $FB (1 row) or $FC (2 rows); menu lists use 2 rows per item.",
		"cursor": "x_px/y_px = screen pixels of the red cursor sprite (object $34, tile $6E8) = raw VDP sprite coordinate minus 128; 'raw' or raw_px keeps the immediate from the code. Cursor y = base + index*16 (InitWindowCursor, ROM $6982C); horizontal pickers use x += index*16 (loc_69868) or index*24 (loc_6989E). The sprite position is also corrected by -(camera_fg & 7).",
		"bottom_border_label": "several lists print a short caption (ITEM, TO?, WHO?, WHOSE?, EQUIP, TECH, SKILL, ORDER...) directly on the bottom frame row.",
		"page_marks": "multi-page lists stack each page as a new window one cell to the right; tile $66 / $69 on the top frame row mark the stacked edge and an h-flipped $66 at the top-right corner means more pages follow.",
		"digits": "Decimal_ThreeDigits/FiveDigits/TenDigits (ROM $69FC0/$69FCC/$69FD8) write right-aligned digits into Win_Tile_Buffer $FFFFE220 with leading zeros as blank tile 0 (a value of 0 still prints '0'); callers draw from $E220+k to show the last N-k digits. Digit glyph set chosen by d1: 0 = DecimalVRAMOffset1, 1 = DecimalVRAMOffset2, 2 = DecimalVRAMOffset3.",
		"text_speed": "d4=1 draws a string in one frame; d4=0 draws letter by letter, waiting Message_Speed frames per character unless A/B/C/Start is held.",
		"buttons": "A and C (ButtonSpeak/ButtonCamp) confirm, B (ButtonCancel) cancels, Start usually closes every menu window (DestroyAllWindows).",
		"window_charset": "general/tables/wincharset.asm: A-Z=$01-$1A, a-z=$39-$52, 0-9=$1B-$24, space=0, '-'=$31 '!'=$32 '?'=$33 ':'=$34 '.'=$53 \"'\"=$54 ','=$55; $67 = blank cursor-slot tile; $66/$69 page-edge tiles; $68 static arrow; $77 separator; $78/$79/$7A HP/TP glyphs (meaning of $66-$7A inferred from use, art not decoded).",
		"basis": "code = immediate operands read in the handler; rom_table = data table; inferred = interpretation",
		"window_table_rom": "WinGroup_Menu starts at ROM $689C0 (8 bytes per entry), checked against the ROM. Index numbers here follow the USA branch of the if revision=0/else blocks in the table (e.g. Menu $E1 Win_MacroLabel is the USA w=6 entry).",
	},
	"screens": {
		"field_menu.main": {
			"windows": [
				{
					"group": "Menu",
					"index": 0,
					"role": "options list",
					"rect_cells": {"w": 8, "h": 14, "x": 4, "y": 2},
					"options": {"rom_text": "$2A9F7E", "count": 7},
					"options_alone": {"rom_text": "$2A9FBA", "count": 7},
					"text_origin_tiles": {"col": 5, "row": 3},
					"row_step_tiles": 2,
					"columns": [{"what": "cursor slot tile $67", "col_offset": 0}, {"what": "label (after one blank)", "col_offset": 2}],
					"cursor": {
						"x_px": 40,
						"y_px": 24,
						"raw": "$A8,$98",
						"cell": [5, 3],
						"step_px": 16,
						"axis": "y",
						"wrap": True,
						"count": 7,
						"index_var": "Window_Option_Index",
					},
					"numbers": [],
					"cites": [
						"WinGroup_Menu entry $0:139384@$689C0 rect (w,h,x,y)+handler",
						"Win_MenuOptions:116726@$57C12 text origin = window x+1,y+1",
						"WinTiles_MainOptions:338843@$2A9F7E strings (WinTiles_MainOptions)",
						"Win_MenuOptions:116732@$57C12 MUMBL variant when Current_Party_Slot_2 is empty",
						"WinTiles_MainOptionsAlone:338861@$2A9FBA MUMBL strings",
						"Win_MenuOptions:116764@$57C12 cursor $A8,$98",
						"Win_MenuOptionsMain:116771@$57C12 7 options, up/down wrap",
						"InitWindowCursor:140837@$6982C cursor y=index*16 (lsl #4)",
						"Win_UpdateCursorUpDown:140899@$698DA wrap rule",
					],
					"basis": "code",
					"notes": "Each row is: $67 cursor-slot tile, space, label; rows separated by $FB,$FB (2 cells). Text drawn instantly (d4=1). The red cursor is sprite object $34 (tile $6E8) placed on the $67 cell; on confirm, loc_69A32 stamps tile $68 (word $C6E8) into Plane A at the cursor cell so the parent menu keeps a static arrow on the chosen option while the child window is open.",
				},
				{
					"group": "Menu",
					"index": 1,
					"role": "meseta box",
					"rect_cells": {"w": 12, "h": 2, "x": 3, "y": 23},
					"options": {"description": []},
					"text_origin_tiles": {"col": 4, "row": 24},
					"columns": [{"what": "meseta digits", "col_offset": 0, "width": 7}, {"what": "'MST' label", "col_offset": 8}],
					"numbers": [
						{
							"field": "meseta (Current_Money)",
							"col": 4,
							"row": 24,
							"digits": 7,
							"align": "right",
							"pad": "space",
							"digit_set": "DecimalVRAMOffset1 (d1=0)",
							"note": "Decimal_TenDigits computes 10 digits; drawing starts at Win_Tile_Buffer+3 ($FFFFE223), so only the low 7 digits are shown, at col_offset 0-6 (absolute cols 4-10); col_offset 7 stays blank and 'MST' sits at col_offset 8-10 (cols 12-14)",
						},
					],
					"cites": [
						"WinGroup_Menu entry $1:139387@$689C8 rect (w,h,x,y)+handler",
						"WinTiles_Meseta:338879@$2A9FF6 label string '        MST'",
						"Win_MenuMeseta:117013@$57F8C TenDigits of Current_Money",
						"Win_MenuMeseta:117027@$57F8C draw from $FFFFE223 at x+1,y+1",
						"Decimal_StartProcess:141546@$69FD8 leading zeros -> blank byte 0; last digit always printed",
					],
					"basis": "code",
					"notes": "Background string is 8 spaces + 'MST' (MST at col_offset 8-10); the 7 meseta digits overwrite col_offset 0-6.",
				},
				{
					"group": "Menu",
					"index": "2..6 (party 5..1)",
					"role": "party status panel (Win_CharStatsOverview)",
					"rect_cells": {"w": 11, "h": "25,20,15,10,5", "x": 26, "y": 1},
					"variant_rule": "index = 2 + number of empty party slots (CalcWinIDAndCharNum), i.e. h = 5*party_size",
					"text_origin_tiles": {"col": 27, "row": 2},
					"row_step_tiles": 5,
					"block_layout": {
						"rows_per_member": 5,
						"row0": "name at col_offset 0 (Character_Stats name bytes, up to 6 cells); 'LV' at col_offset 6-7; level digits at col_offset 8-9; status word DYIN/PARA/POIS overwrites col_offset 6-9 when set",
						"row2": "HP glyphs $78,$79 at col_offset 0-1, ':' at 2, current HP at 3-5, glyph $77 (separator, probably '/') at 6, max HP at 7-9",
						"row3": "TP glyphs $7A,$79 at 0-1, ':' at 2, current TP at 3-5, $77 at 6, max TP at 7-9",
						"rows1,4": "blank",
					},
					"numbers": [
						{
							"field": "level",
							"col": 35,
							"row": "2+5k",
							"digits": 2,
							"align": "right",
							"pad": "space",
							"digit_set": "DecimalVRAMOffset1 (d1=0)",
							"palette_word": "$C000 always",
						},
						{
							"field": "curr_hp",
							"col": 30,
							"row": "4+5k",
							"digits": 3,
							"align": "right",
							"pad": "space",
							"digit_set": "DecimalVRAMOffset2 (d1=1)",
						},
						{
							"field": "max_hp",
							"col": 34,
							"row": "4+5k",
							"digits": 3,
							"align": "right",
							"pad": "space",
							"digit_set": "DecimalVRAMOffset2 (d1=1)",
						},
						{
							"field": "curr_tp",
							"col": 30,
							"row": "5+5k",
							"digits": 3,
							"align": "right",
							"pad": "space",
							"digit_set": "DecimalVRAMOffset2 (d1=1)",
						},
						{
							"field": "max_tp",
							"col": 34,
							"row": "5+5k",
							"digits": 3,
							"align": "right",
							"pad": "space",
							"digit_set": "DecimalVRAMOffset2 (d1=1)",
						},
					],
					"palette_by_status": {
						"normal": "$C000 (pal 2)",
						"dead": "$A000 (pal 1)",
						"paralyzed": "$8000 (pal 0)",
						"poisoned": "$E000 (pal 3)",
						"priority_bit": "set in all",
						"applies_to": "labels, name, HP/TP digits and status word of that member (level digits always $C000)",
					},
					"cites": [
						"WinGroup_Menu entry $2:139390@$689D0 rect (w,h,x,y)+handler",
						"CalcWinIDAndCharNum:117071@$5803A variant index = 2 + empty slots",
						"Win_MenuOptions:116739@$57C12 index+2 used by main menu",
						"WinTiles_CharStatsOverview:338885@$2AA002 label string",
						"Win_CharStatsOverview_Main:117108@$5805C labels per member, +5 rows",
						"Win_CharStatsOverview_Main:117137@$5805C names at x+1,y+1, +5 rows",
						"Win_CharStatsOverview_Main:117153@$5805C level at x+9,y+1 from $FFFFE223 (2 digits), d1=0",
						"Win_CharStatsOverview_Main:117186@$5805C curr HP x+4,y+3 from $FFFFE222 (3 digits), d1=1",
						"Win_CharStatsOverview_Main:117221@$5805C max HP x+8,y+3",
						"Win_CharStatsOverview_Main:117256@$5805C curr TP x+4,y+4",
						"Win_CharStatsOverview_Main:117291@$5805C max TP x+8,y+4",
						"Win_CharStatsOverview_Main:117328@$5805C status word at x+7,y+1",
						"loc_5838C:117364 status palette words",
						"loc_583E2:117404 status strings DYIN/PARA/POIS, priority dead>para>poison",
						"DyingString:338895@$2AA01C DYIN/PARA/POIS strings",
						"DecimalVRAMOffset1:141579 digit glyph tables",
					],
					"basis": "code",
					"notes": "Absolute rows given for member k (0-based) as y+1+5k etc. Level is printed by Decimal_FiveDigits but drawn from buffer+3, so only 2 digits; HP/TP drawn from buffer+2 (3 digits). Glyphs $77/$78/$79/$7A are window-font tiles outside the ASCII charset (meaning inferred from context: $78$79='HP', $7A$79='TP', $77=separator).",
				},
			],
			"flow": "Field (button that enters FieldRoutine_Menu) -> Window_Create 0 (options). On first open (Windows_Opened_Num<=1) it also creates the party panel (index 2+empty slots) and the meseta box (index 1). Confirm (A/C = Speak/Camp) dispatches through MenuOptionsOffs: ITEM -> item list $07+(8-n) or $35 'Can't have any items!' if inventory empty; TECH -> $4D+empty (caster list) or straight to tech list if alone; SKILL -> $7C+empty; EQUIP -> $93+empty (alone: $93+4 = $97, equip stats directly); STATE -> $C4; TALK -> $DB (alone: $E0, MUMBL label; also destroys the 3 menu windows first); MACRO -> $E1.. (alone: $137 'Cannot be used when alone!'). B on the options list: if exactly 3 windows open (options+panel+meseta) all 3 are destroyed and the menu closes; otherwise only the top window. Start on the options list closes every window (DestroyAllWindows). Exit flags after closing: bit0 teleport (Telepipe/Ryuka), bit1 run event, bit2 open map.",
			"scroll": "none; 7 fixed rows, cursor wraps top<->bottom",
			"flow_cites": [
				{"what": "menu entry, creates window 0", "label": "FieldRoutine_Menu", "asm_line": 116655, "rom": "$57B32"},
				{"what": "creates panel + meseta", "label": "Win_MenuOptions", "asm_line": 116737, "rom": "$57C12"},
				{"what": "confirm/cancel/start handling", "label": "Win_MenuOptionsMain", "asm_line": 116774, "rom": "$57C12"},
				{"what": "dispatch table", "label": "MenuOptionsOffs", "asm_line": 116827},
				{"what": "child window ids", "label": "MenuOptions_ChildWindows", "asm_line": 117428},
				{"what": "exit flags", "label": "Field_MenuExit", "asm_line": 116666, "rom": "$57B32"},
			],
			"cursor_blink": {
				"initial_visible_frames": 26,
				"then": "invisible 26 frames, visible 16 frames, repeating; any cursor move resets to visible for 26 frames",
				"basis": "code",
				"cites": [
					{"what": "timer $19, toggle $F(+$A when going invisible)", "label": "FieldObj_RedCursor", "asm_line": 91765},
					{"what": "move resets timer $19", "label": "Win_UpdateCursorUpDown", "asm_line": 140897, "rom": "$698DA"},
				],
			},
		},
		"field_menu.items": {
			"windows": [
				{
					"group": "Menu",
					"index": "$07-$2E",
					"role": "inventory list (5 pages x 8 size variants)",
					"rect_cells": {"w": 13, "h": "17,15,13,11,9,7,5,3 (8..1 rows)", "x": "2+page (pages 0..4 -> x=2..6)", "y": 3},
					"variant_rule": "window = $07 + 8*page + (on the last page: 7 - (count-1)%8, else 0). count = number of non-zero bytes in Inventory (40 slots).",
					"text_origin_tiles": {"col": "3+page", "row": 4},
					"row_step_tiles": 2,
					"items_per_page": 8,
					"max_items": 40,
					"max_pages": 5,
					"columns": [{"what": "cursor slot $67", "col_offset": 0}, {"what": "item name (InventoryNames, <=10 chars)", "col_offset": 2}],
					"bottom_border_label": {"text": "ITEM", "col": "x+5", "row": "y+1+2*rows (the bottom frame row)"},
					"page_marks": "on the top frame row (y=3): if page>0, tile $66 (word $C6E6) at col 2+page (this window's top-left corner) and tile $69 ($C6E9) at col 1+page; if this is not the last page, tile $66 h-flipped ($CEE6) at col 15+page (this window's top-right corner)",
					"cursor": {
						"x_px": "24+8*page",
						"y_px": 32,
						"raw": "$98+page*8,$A0",
						"cell": ["3+page", 4],
						"step_px": 16,
						"axis": "y",
						"wrap": True,
						"count": "8, or remainder on last page",
						"index_var": "Window_Option_Index_2",
					},
					"numbers": [],
					"cites": [
						"WinGroup_Menu entry $7:139405@$689F8 rect (w,h,x,y)+handler",
						"MenuOptions_Item:116838@$57DB8 count/page vars ($E200 count, $E202 last page, $E204 last-page rows-1)",
						"MenuOptions_Item:116858 variant choice",
						"Win_ItemList:121563@$5B39A $67 slots at x+1,y+1 step 2",
						"Win_ItemList:121585@$5B39A ITEM label at x+5, row y+1+2*rows",
						"WinTiles_ItemString:338987@$2AA0C8 ITEM string",
						"Win_ItemList:121600@$5B39A page marks",
						"Win_ItemList:121630@$5B39A names at x+3",
						"Win_ItemList:121655@$5B39A cursor $98+page*8,$A0",
						"Win_ItemListMain:121662@$5B39A paging and buttons",
					],
					"basis": "code",
					"notes": "Paging: Right (tested on Joypad_Held, so it repeats while held) opens the next page as an additional window 1 cell right/stacked over the previous; Left (held) destroys the top page window. No page wrap. Cursor resets to row 0 on every page change. Up/Down wraps inside the page. A/C opens Win_ItemAction ($2F). B destroys all page windows (page+1 of them) and returns to the main options. Start closes all windows.",
				},
				{
					"group": "Menu",
					"index": "$2F",
					"role": "item action (USE/LOOK/DSCD)",
					"rect_cells": {"w": 7, "h": 6, "x": 19, "y": 2},
					"options": {"rom_text": "$2AA0D6", "count": 3},
					"text_origin_tiles": {"col": 20, "row": 3},
					"row_step_tiles": 2,
					"columns": [{"what": "cursor slot $67 (WinTiles_ThreeOptions)", "col_offset": 0}, {"what": "label", "col_offset": 2}],
					"cursor": {
						"x_px": 160,
						"y_px": 24,
						"raw": "$120,$98",
						"cell": [20, 3],
						"step_px": 16,
						"axis": "y",
						"wrap": True,
						"count": 3,
						"index_var": "Window_Option_Index_3",
					},
					"numbers": [],
					"cites": [
						"WinGroup_Menu entry $2F:139525@$68B38 rect (w,h,x,y)+handler",
						"Win_ItemAction:121769@$5B632 slots x+1,y+1",
						"Win_ItemAction:121781@$5B632 labels x+3,y+1",
						"WinTiles_ItemAction:339001@$2AA0D6 strings",
						"Win_ItemAction:121787@$5B632 cursor $120,$98",
						"Win_ItemActionMain:121792@$5B632 buttons",
					],
					"basis": "code",
					"notes": "USE: Telepipe -> place list $36..; Escapipe -> $45 message; equipment/other -> loc_5C0B0 special-use check, else $35 'Can't have any items!'-window id reused with a 'no use here' text (loc_5C1E0, not traced); healing items (type 8): all-ally -> item consumed, $46; single-target -> target list $30+empty (alone: consumed, $46). LOOK -> description. DSCD -> discard confirm. B closes this window only. Start closes all.",
				},
				{
					"group": "Menu",
					"index": "$30-$33 (party 5..2)",
					"role": "item target list (TO?)",
					"rect_cells": {"w": 8, "h": "11,9,7,5", "x": 18, "y": 13},
					"variant_rule": "$30 + empty party slots; skipped when party size is 1",
					"text_origin_tiles": {"col": 19, "row": 14},
					"row_step_tiles": 2,
					"columns": [{"what": "cursor slot $67", "col_offset": 0}, {"what": "character name", "col_offset": 2}],
					"bottom_border_label": {"text": "TO?", "col": "x+2", "row": "y+1+2*party"},
					"cursor": {
						"x_px": 152,
						"y_px": 112,
						"raw": "$118,$F0",
						"cell": [19, 14],
						"step_px": 16,
						"axis": "y",
						"wrap": True,
						"count": "party size",
						"index_var": "Window_Option_Index_4",
					},
					"numbers": [],
					"cites": [
						"WinGroup_Menu entry $30:139528@$68B40 rect (w,h,x,y)+handler",
						"Win_ItemActionSingleTarget:121865 variant $30+empty",
						"Win_ItemUseCharList:121964@$5B8AC slots",
						"Win_ItemUseCharList:121988@$5B8AC TO? label at x+2,y+1+2n",
						"loc_2AA846:339688@$2AA846 TO? string",
						"Win_ItemUseCharList:122004@$5B8AC names x+3",
						"Win_ItemUseCharList:122023@$5B8AC cursor $118,$F0",
						"Win_ItemUseCharListMain:122028@$5B8AC buttons",
					],
					"basis": "code",
					"notes": "A/C: item removed from inventory, $46 result message. B: closes this list (back to USE/LOOK/DSCD).",
				},
				{
					"group": "Menu",
					"index": "$35/$45/$46",
					"role": "message box (2 lines)",
					"rect_cells": {"w": 25, "h": 4, "x": 7, "y": 21},
					"text_origin_tiles": {"col": 8, "row": 22},
					"row_step_tiles": 2,
					"messages": {
						"$35 empty inventory": "Can't have any items!",
						"$35 LOOK": "<InventoryDescriptions2 entry, 2 lines>",
						"$35 discard ask": "<item name> / Do You want to discard?",
						"$35 discarded": "(prompt arrow, clear) <item name> has / been discarded!",
						"$35 cannot discard": "<item name> cannot / be discarded!",
						"$45 teleport": [
							"Somehow the body / has become lighter.  (E284=0, then teleport)",
							"Cannot be used here!  (E284=1)",
							"Not enough TP!  (E284=2, tech path)",
						],
						"$46 used": "<item name> is used! / <result line>",
						"result lines (HealingTextPtrs, all start with $FC = line 2)": [
							"HP has increased!",
							"HP fully recovered!",
							"Android's HP increased!",
							"Humanoid HP increased!",
							"Everybody HP ecovered! (sic)",
							"Poison neutralized!",
							"Paralysis recovered!",
							"Dying recovered!",
							"Completely recovered!",
							"But there is no effect.",
							"No effect on Android.",
							"No effect on Humanoid.",
						],
					},
					"timing": "messages $46/$35-discard print letter by letter (d4=0, Message_Speed frames per char, any of A/B/C/Start held = instant). $46: after '<item> is used!' waits up to $78=120 frames or a button press, then prints the result line, waits up to $3B=60 frames, then redraws the party panel. Discard/cannot-discard result waits up to 120 frames.",
					"cites": [
						"WinGroup_Menu entry $35:139543@$68B68 rect (w,h,x,y)+handler",
						"WinGroup_Menu entry $45:139591@$68BE8 rect (w,h,x,y)+handler",
						"WinGroup_Menu entry $46:139594@$68BF0 rect (w,h,x,y)+handler",
						"Win_MenuItemMessage:122065@$5BA1E empty-inventory text",
						"loc_2AA0E6:339011@$2AA0E6 string",
						"Win_ItemUsedMsg:122102@$5BA98 is used + 120f wait",
						"loc_5BD2A:122330 result line pick",
						"loc_5BDDE:122391 60f wait, panel refresh",
						"WinTiles_HPRecoveredStr:339742@$2AA8E2 result strings",
						"loc_5CB66:123543 teleport msgs table",
						"loc_2AA896:339722@$2AA896 teleport strings",
						"Win_ItemActionLook:122930 LOOK",
						"Win_ItemActionDiscard:123053 discard",
						"Win_ItemActionCannotDiscard:123215 cannot discard",
					],
					"basis": "code",
				},
				{
					"group": "Menu",
					"index": "$34",
					"role": "discard YES/NO",
					"rect_cells": {"w": 6, "h": 4, "x": 20, "y": 14},
					"options": {"rom_text": "$2AA126", "count": 2},
					"text_origin_tiles": {"col": 21, "row": 15},
					"row_step_tiles": 2,
					"columns": [{"what": "cursor slot $67", "col_offset": 0}, {"what": "label", "col_offset": 2}],
					"cursor": {
						"x_px": 168,
						"y_px": 136,
						"raw": "$128,$F8 with index preset to 1 (NO): y = $F8+16 -> screen y 136",
						"cell": [21, 17],
						"default_index": 1,
						"step_px": 16,
						"axis": "y",
						"wrap": True,
						"count": 2,
					},
					"cites": [
						"WinGroup_Menu entry $34:139540@$68B60 rect (w,h,x,y)+handler",
						"Win_ItemActionDiscard:123064 YES/NO text at x+1,y+1",
						"loc_2AA126:339031@$2AA126 string",
						"Win_ItemActionDiscard:123076 default NO + cursor",
					],
					"basis": "code",
					"notes": "Only items with type <9 and non-zero price ($14 word) can be discarded. YES: item removed, message, then all item windows close and the item list reopens (EC4D bit0 makes the options menu re-select ITEM). NO or B: closes YES/NO, message and action windows, back to the item list.",
				},
				{
					"group": "Menu",
					"index": "$4C",
					"role": "LOOK 'equip' panel (who can equip)",
					"rect_cells": {"w": 8, "h": 11, "x": 25, "y": 9},
					"text_origin_tiles": {"col": 26, "row": 10},
					"row_step_tiles": 2,
					"columns": [
						{"what": "can-equip mark: tile $66 h-flipped ($CEE6) at absolute col 26", "col_offset": 0},
						{"what": "party member name", "col_offset": 2},
					],
					"bottom_border_label": {"text": "equip", "col": "x+1", "row": "y+11"},
					"cites": [
						"WinGroup_Menu entry $4C:139612@$68C20 rect (w,h,x,y)+handler",
						"LookOpt_ChkCreateEquipWindow:122975 shown only for item type <=7",
						"LookOpt_ChkCreateEquipWindow:122995 label at x+1,y+$B",
						"loc_2AE1BC:343734@$2AE1BC 'equip' string",
						"LookOpt_ChkCreateEquipWindow:123009 names x+3,y+1 step 2",
						"LookOpt_ChkCreateEquipWindow:123033 mark at col $1A, rows $A+2i, if equip-by bit set",
					],
					"basis": "code",
					"notes": "Fixed size for any party size; rows past the party are blank. Description goes in $35 at the same time; any of A/B/C/Start closes both.",
				},
				{
					"group": "Menu",
					"index": "$36-$44",
					"role": "Telepipe destination list (3 pages x 5 variants)",
					"rect_cells": {"w": 13, "h": "11,9,7,5,3 (5..1 rows)", "x": "18+page", "y": 13},
					"variant_rule": "$36 + 5*page + (last page: 4 - (count-1)%5). Places = visited towns of the current planet (Motavia 16 flags, Dezolis 9, Rykros 1); outside a town-teleport planet or in a dungeon -> $45 'Cannot be used here!'",
					"text_origin_tiles": {"col": "19+page", "row": 14},
					"row_step_tiles": 2,
					"items_per_page": 5,
					"columns": [{"what": "cursor slot $67", "col_offset": 0}, {"what": "place name (PlaceNames)", "col_offset": 2}],
					"bottom_border_label": {"text": "TO?", "col": "x+5", "row": "y+1+2*rows"},
					"page_marks": "top frame row 13: page>0 -> $66 at col 18+page, $69 at col 17+page; not last page (and page<3) -> h-flipped $66 at col 31+page",
					"cursor": {
						"x_px": "152+8*page",
						"y_px": 112,
						"raw": "$118+page*8,$F0",
						"cell": ["19+page", 14],
						"step_px": 16,
						"axis": "y",
						"wrap": True,
						"index_var": "Window_Option_Index_4",
					},
					"cites": [
						"WinGroup_Menu entry $36:139546@$68B70 rect (w,h,x,y)+handler",
						"ProcessTownTeleportData:128224 place list build",
						"Win_TelepipePlaceList:123283@$5C7E6 slots",
						"Win_TelepipePlaceList:123312@$5C7E6 TO? at x+5",
						"loc_2AA892:339716@$2AA892 TO? string",
						"Win_TelepipePlaceList:123327 page marks",
						"Win_TelepipePlaceList:123357 names x+3",
						"Win_TelepipePlaceList:123381 cursor",
						"loc_5C946:123387 paging Right/Left held",
					],
					"basis": "code",
					"notes": "A/C: Telepipe consumed, destination stored, $45 'Somehow the body has become lighter.', any button -> teleport (Routine_Exit_Flags bit0). B: destroys all list pages. Same paging rules as the item list (held Right/Left, stacked windows, no wrap).",
				},
			],
			"flow": "Main ITEM -> list ($07..) -> A: USE/LOOK/DSCD ($2F) -> USE: target list ($30..) / Telepipe list ($36..) / message ($45,$46,$35); LOOK: $4C (equipment only) + $35 description; DSCD: $34 YES/NO + $35. B always closes the top window (list B closes every page). Start anywhere closes all menu windows.",
			"scroll": "paged, 8 rows per page, up to 5 pages; pages are separate stacked windows offset +1 cell in x; Right/Left (held) change page, no wrap; Up/Down wrap within page",
		},
		"field_menu.equip": {
			"windows": [
				{
					"group": "Menu",
					"index": "$93-$96 (party 5..2)",
					"role": "character list (WHO?)",
					"rect_cells": {"w": 8, "h": "11,9,7,5", "x": 2, "y": 13},
					"variant_rule": "$93 + empty slots; party of 1 -> $93+4 = $97 opens equip stats directly",
					"text_origin_tiles": {"col": 3, "row": 14},
					"row_step_tiles": 2,
					"columns": [{"what": "cursor slot $67", "col_offset": 0}, {"what": "name", "col_offset": 2}],
					"bottom_border_label": {"text": "WHO?", "col": "x+2", "row": "y+1+2*party"},
					"cursor": {
						"x_px": 24,
						"y_px": 112,
						"raw": "$98,$F0",
						"cell": [3, 14],
						"step_px": 16,
						"axis": "y",
						"wrap": True,
						"index_var": "Window_Option_Index_2",
					},
					"cites": [
						"WinGroup_Menu entry $93:139825@$68E58 rect (w,h,x,y)+handler",
						"MenuOptions_EquipState:116986 variant",
						"Win_EquipCharList:125871@$5E7CA slots/label/names",
						"loc_2AA02E:338913@$2AA02E WHO? string",
						"Win_EquipCharList:125935@$5E7CA cursor $98,$F0",
						"Win_EquipCharListMain:125941@$5E7CA A -> $97, B -> close",
					],
					"basis": "code",
				},
				{
					"group": "Menu",
					"index": "$97",
					"role": "equip stats (current -> preview)",
					"rect_cells": {"w": 16, "h": 8, "x": 2, "y": 2},
					"options": {"rom_text": "$2AA034", "count": 4},
					"text_origin_tiles": {"col": 3, "row": 3},
					"row_step_tiles": 2,
					"columns": [
						{"what": "label", "col_offset": 0},
						{"what": "current value (3 digits)", "col_offset": 8},
						{"what": "arrow: tile $66 h-flipped (via $F8 code)", "col_offset": 11},
						{"what": "preview value (3 digits)", "col_offset": 12},
					],
					"numbers": [
						{"field": "atk_pow", "col": 11, "row": 3, "digits": 3, "align": "right", "pad": "space", "digit_set": "DecimalVRAMOffset1"},
						{"field": "dfs_pow", "col": 11, "row": 5, "digits": 3, "align": "right", "pad": "space"},
						{"field": "agility_mod", "col": 11, "row": 7, "digits": 3, "align": "right", "pad": "space"},
						{"field": "mental_mod (labelled MTL POW)", "col": 11, "row": 9, "digits": 3, "align": "right", "pad": "space"},
						{
							"field": "preview atk/dfs/agility_mod/mental_mod with the highlighted item (or with the highlighted slot emptied)",
							"col": 15,
							"row": "3,5,7,9",
							"digits": 3,
							"align": "right",
							"pad": "space",
							"digit_set": "DecimalVRAMOffset1",
						},
					],
					"cites": [
						"WinGroup_Menu entry $97:139837@$68E78 rect (w,h,x,y)+handler",
						"loc_2AA034:338919@$2AA034 labels string",
						"Win_EquipStats:126011@$5E946 values at x+9, rows y+1/3/5/7, from $FFFFE222",
						"loc_5F880:127254 preview at absolute col $F rows 3/5/7/9",
						"LoadWindowTiles:141354@$69A64 $F8 = tile with H-flip bit",
					],
					"basis": "code",
				},
				{
					"group": "Menu",
					"index": "$C0",
					"role": "equipped slots",
					"rect_cells": {"w": 14, "h": 9, "x": 3, "y": 12},
					"options": {"description": ["HEAD", "R.HAND", "L.HAND (or '2-HAND')", "BODY"]},
					"text_origin_tiles": {"col": 4, "row": 13},
					"row_step_tiles": 2,
					"rows": {
						"0 (row 13)": "head item",
						"1 (row 15)": "right hand item",
						"2 (row 17)": "left hand item, or glyph $77 + '2-HAND' at col_offset 1 if the right-hand weapon is type 3/4 (two-handed)",
						"3 (row 19)": "body item",
					},
					"columns": [
						{"what": "cursor slot $67 (slot-select mode only)", "col_offset": 0},
						{"what": "item name, empty slot = 11 spaces", "col_offset": 2},
					],
					"bottom_border_label": {"text": "<character name>", "col": "x+5", "row": "y+9"},
					"cursor": {
						"x_px": 32,
						"y_px": 96,
						"raw": "$A0,$E8",
						"cell": [4, 13],
						"step_px": 16,
						"axis": "y",
						"wrap": True,
						"count": 4,
						"index_var": "Window_Option_Index_4",
						"slot_order": "0 head, 1 right hand, 2 left hand, 3 body (EquippedItems_EquipOffset)",
					},
					"hand_choice": {
						"when": "equipping item type 1, 2 or 5",
						"slots": "$67 at absolute (4,15) and (4,17)",
						"cursor": {"x_px": 32, "y_px": 112, "raw": "$A0,$F8", "count": 2},
						"options": ["right hand", "left hand"],
					},
					"cites": [
						"WinGroup_Menu entry $C0:139960@$68FC0 rect (w,h,x,y)+handler",
						"Win_EquippedItems:126130@$5EAF2 name on bottom border x+5,y+9",
						"EquippedItems_PrintHead:126159 head x+3,y+1",
						"EquippedItems_PrintBody:126188 body x+3,y+7",
						"EquippedItems_PrintRightHand:126217 right hand x+3,y+3",
						"EquippedItems_PrintLeftHand:126260 left hand x+3,y+5",
						"EquippedItems_Print2Hand:126275 2-HAND at x+4,y+5",
						"WinTiles_2HandString:338931@$2AA070 '2-HAND' string",
						"loc_5F00C:126520@$5F00C slot mode: $67 x4, cursor $A0,$E8",
						"EquippedItems_EquipOffset:126624 slot order",
						"loc_5F966:127330 hand choice",
					],
					"basis": "code",
				},
				{
					"group": "Menu",
					"index": "$98-$BF",
					"role": "equippable item list (5 pages x 8 variants)",
					"rect_cells": {"w": 13, "h": "17..3", "x": "20+page", "y": 2},
					"variant_rule": "$98 + 8*page + (last page: 7-(count-1)%8). List = inventory items of type <=7 whose equip-by mask has the character's bit",
					"text_origin_tiles": {"col": "21+page", "row": 3},
					"row_step_tiles": 2,
					"items_per_page": 8,
					"columns": [{"what": "cursor slot $67", "col_offset": 0}, {"what": "item name", "col_offset": 2}],
					"bottom_border_label": {"text": "EQUIP", "col": "x+3", "row": "y+1+2*rows"},
					"page_marks": "top frame row 2: page>0 -> $66 at col 20+page, $69 at 19+page; not last page -> h-flipped $66 at col 33+page",
					"cursor": {
						"x_px": "168+8*page",
						"y_px": 24,
						"raw": "$128+page*8,$98",
						"cell": ["21+page", 3],
						"step_px": 16,
						"axis": "y",
						"wrap": True,
						"index_var": "Window_Option_Index_3",
					},
					"cites": [
						"WinGroup_Menu entry $98:139840@$68E80 rect (w,h,x,y)+handler",
						"loc_5EF46:126455 list build + variant",
						"Win_EquipItemList:126632@$5F17E slots/label/marks/names/cursor",
						"loc_2AA0B2:338957@$2AA0B2 EQUIP string",
						"loc_5F2E2:126738 buttons, live preview (UpdateEquipment)",
					],
					"basis": "code",
				},
				{
					"group": "Menu",
					"index": "$C1/$C3",
					"role": "equip messages",
					"rect_cells": {"w": 25, "h": 4, "x": 7, "y": 21},
					"text_origin_tiles": {"col": 8, "row": 22},
					"messages": {
						"$C1": "No equippable item.",
						"$C3": "There are / a lot of items!  (unequip with full inventory; closes after 120 frames or A/B/C)",
					},
					"cites": [
						"WinGroup_Menu entry $C1:139963@$68FC8 rect (w,h,x,y)+handler",
						"WinGroup_Menu entry $C3:139969@$68FD8 rect (w,h,x,y)+handler",
						"Win_EquipMessage:126849@$5F460 $C1",
						"loc_5F53A:126909@$5F53A $C3",
						"loc_2AA084:338943@$2AA084 strings",
					],
					"basis": "code",
				},
			],
			"flow": "EQUIP -> WHO? list (party>1) -> A: $97 stats, then $C0 slots, then the equippable list $98.. (or $C1 'No equippable item.'). In the item list Up/Down previews stats in the right column; A equips (one-handed type 1/2/5 asks right/left hand first) and the windows refresh; Left on page 0 moves the cursor into the slot column ($C0 slot mode). In slot mode Up/Down previews the stats with that slot emptied, A on a filled slot unequips (refused with $C3 if inventory is full), Right or B returns to the item list (or, if no equippable items, closes stats+slots). B in the item list closes pages+slots+stats and returns to WHO? (alone: to the options). On $C1: A/B/C close message+slots+stats, Left goes to slot mode. Start anywhere: recompute stats and close all windows.",
			"scroll": "item list paged like the inventory list (8 per page, up to 5 pages, Right/Left held, stacked windows); other windows fixed",
			"flow_cites": [
				{"what": "slot/list switching", "label": "loc_5F062", "asm_line": 126544},
				{"what": "unequip", "label": "loc_5FC36", "asm_line": 127542},
				{"what": "equip commit", "label": "loc_5FBAA", "asm_line": 127500},
				{"what": "Left from page 0 -> slot mode", "label": "loc_5F380", "asm_line": 126788},
			],
		},
		"field_menu.status": {
			"windows": [
				{
					"group": "Menu",
					"index": "$C4",
					"role": "STATE sub-menu",
					"rect_cells": {"w": 9, "h": 4, "x": 2, "y": 5},
					"options": {"rom_text": "$2AA3B4", "count": 2},
					"text_origin_tiles": {"col": 3, "row": 6},
					"row_step_tiles": 2,
					"columns": [{"what": "cursor slot $67", "col_offset": 0}, {"what": "label", "col_offset": 2}],
					"cursor": {
						"x_px": 24,
						"y_px": 48,
						"raw": "$98,$B0",
						"cell": [3, 6],
						"step_px": 16,
						"axis": "y",
						"wrap": True,
						"count": 2,
						"index_var": "Window_Option_Index_2",
					},
					"cites": [
						"WinGroup_Menu entry $C4:139972@$68FE0 rect (w,h,x,y)+handler",
						"loc_2AA3B4:339235@$2AA3B4 string",
						"Win_StateOptions:123613@$5CBB6 text + cursor",
						"loc_5CC2E:123631 dispatch",
					],
					"basis": "code",
					"notes": "STATUS -> $C5+empty (alone: status pages directly). ORDER -> $D2+empty (alone: $DA message). B closes it. Entering recomputes all members' mod stats (UpdateCharModStats).",
				},
				{
					"group": "Menu",
					"index": "$C5-$C8 (party 5..2)",
					"role": "status character list (WHOSE?)",
					"rect_cells": {"w": 8, "h": "11,9,7,5", "x": 2, "y": 11},
					"text_origin_tiles": {"col": 3, "row": 12},
					"row_step_tiles": 2,
					"columns": [{"what": "cursor slot $67", "col_offset": 0}, {"what": "name", "col_offset": 2}],
					"bottom_border_label": {"text": "WHOSE?", "col": "x+2", "row": "y+1+2*party"},
					"cursor": {
						"x_px": 24,
						"y_px": 96,
						"raw": "$98,$E0",
						"cell": [3, 12],
						"step_px": 16,
						"axis": "y",
						"wrap": True,
						"index_var": "Window_Option_Index_3",
					},
					"cites": [
						"WinGroup_Menu entry $C5:139975@$68FE8 rect (w,h,x,y)+handler",
						"Win_StatusCharList:123687@$5CD04 slots/label/names/cursor",
						"loc_2AA42E:339285@$2AA42E WHOSE? string",
					],
					"basis": "code",
				},
				{
					"group": "Menu",
					"index": "$C9",
					"role": "portrait",
					"rect_cells": {"w": 9, "h": 9, "x": 3, "y": 2},
					"content": "10x10-cell portrait tilemap (loc_5D574 table, art loc_5D548 Nemesis-decompressed to tile $580) written over the whole frame area starting at cell (3,2)",
					"cites": ["WinGroup_Menu entry $C9:139987@$69008 rect (w,h,x,y)+handler", "loc_5CE74:123791 portrait art + map"],
					"basis": "code",
				},
				{
					"group": "Menu",
					"index": "$CA",
					"role": "name/profession/level/age/HP/TP",
					"rect_cells": {"w": 11, "h": 11, "x": 13, "y": 2},
					"text_origin_tiles": {"col": 14, "row": 3},
					"rows": {
						"row 3 (y+1)": "name at col 15 (x+2)",
						"row 5 (y+3)": "profession (ProfessionNameData) at col 15",
						"row 7 (y+5)": "' LV  :' at col 14",
						"row 9 (y+7)": "' AGE :'",
						"row 11 (y+9)": "HP glyphs ':   ' $77",
						"row 12 (y+10)": "TP glyphs ':   ' $77",
					},
					"numbers": [
						{"field": "level", "col": 20, "row": 7, "digits": 3, "align": "right", "pad": "space", "digit_set": "DecimalVRAMOffset1"},
						{
							"field": "age (word table loc_2A8E12; 0 -> three $B2 glyphs, used for Alys and Rune)",
							"col": 20,
							"row": 9,
							"digits": 3,
							"align": "right",
							"pad": "space",
						},
						{"field": "curr_hp", "col": 17, "row": 11, "digits": 3, "digit_set": "DecimalVRAMOffset2", "align": "right", "pad": "space"},
						{"field": "max_hp", "col": 21, "row": 11, "digits": 3, "digit_set": "DecimalVRAMOffset2", "align": "right", "pad": "space"},
						{"field": "curr_tp", "col": 17, "row": 12, "digits": 3, "digit_set": "DecimalVRAMOffset2", "align": "right", "pad": "space"},
						{"field": "max_tp", "col": 21, "row": 12, "digits": 3, "digit_set": "DecimalVRAMOffset2", "align": "right", "pad": "space"},
					],
					"cites": [
						"WinGroup_Menu entry $CA:139990@$69010 rect (w,h,x,y)+handler",
						"loc_5CE74:123818 labels at x+1,y+5",
						"loc_2AA3C6:339243@$2AA3C6 label string",
						"loc_5CE74:123831 name x+2,y+1",
						"loc_5CE74:123848 profession x+2,y+3",
						"ProfessionNameData:335420 profession strings",
						"loc_5CE74:123863 level x+7,y+5",
						"loc_5CE74:123881 age x+7,y+7",
						"loc_2A8E12:335438@$2A8E12 age table",
						"loc_5CE74:123908 HP x+4/x+8,y+9; TP y+$A",
					],
					"basis": "code",
				},
				{
					"group": "Menu",
					"index": "$CB",
					"role": "attributes",
					"rect_cells": {"w": 12, "h": 12, "x": 25, "y": 2},
					"options": {"rom_text": "$2AA3E6", "count": 6},
					"text_origin_tiles": {"col": 26, "row": 3},
					"row_step_tiles": 2,
					"numbers": [
						{
							"field": "strength_mod / mental_mod / agility_mod / dexterity_mod / atk_pow / dfs_pow",
							"col": 34,
							"row": "3,5,7,9,11,13",
							"digits": 3,
							"align": "right",
							"pad": "space",
							"digit_set": "DecimalVRAMOffset1",
						},
					],
					"cites": [
						"WinGroup_Menu entry $CB:139993@$69018 rect (w,h,x,y)+handler",
						"loc_2AA3E6:339255@$2AA3E6 labels",
						"loc_5CE74:123980 values at x+9, rows y+1..y+$B",
					],
					"basis": "code",
				},
				{
					"group": "Menu",
					"index": "$CC",
					"role": "equipment",
					"rect_cells": {"w": 11, "h": 8, "x": 3, "y": 14},
					"text_origin_tiles": {"col": 4, "row": 15},
					"row_step_tiles": 2,
					"rows": {"row 15": "head", "row 17": "right hand", "row 19": "left hand, or $77+'2-HAND' at col 5", "row 21": "body"},
					"columns": [{"what": "item name; empty = 9 spaces", "col_offset": 0}],
					"cites": [
						"WinGroup_Menu entry $CC:139996@$69020 rect (w,h,x,y)+handler",
						"loc_5CE74:124110 slots at x+1, y+1/3/5/7; 2-HAND at x+2",
						"loc_2AA43C:339297@$2AA43C empty string",
					],
					"basis": "code",
				},
				{
					"group": "Menu",
					"index": "$CD",
					"role": "experience",
					"rect_cells": {"w": 11, "h": 4, "x": 25, "y": 21},
					"options": {"rom_text": "$2AA422", "count": 2},
					"text_origin_tiles": {"col": 26, "row": 22},
					"row_step_tiles": 2,
					"numbers": [
						{"field": "exp (capped 9999999)", "col": 29, "row": 22, "digits": 7, "align": "right", "pad": "space"},
						{
							"field": "exp to next level (level table - exp; 0 at level 99)",
							"col": 29,
							"row": 24,
							"digits": 7,
							"align": "right",
							"pad": "space",
						},
					],
					"cites": [
						"WinGroup_Menu entry $CD:139999@$69028 rect (w,h,x,y)+handler",
						"loc_2AA422:339271@$2AA422 labels",
						"Win_StatusExp:124293@$5D5A0 EX at x+4,y+1 from $FFFFE223",
						"Win_StatusExp:124331@$5D5A0 NX calc + x+4,y+3",
					],
					"basis": "code",
					"notes": "This window owns input for page 1: A/C -> tech pages, B -> close $CD..$C9 (5 windows) back to WHOSE?, Start -> close all.",
				},
				{
					"group": "Menu",
					"index": "$CE/$CF",
					"role": "techniques (battle / camp), opened together",
					"rect_cells": {"$CE": {"w": 12, "h": 17, "x": 10, "y": 8}, "$CF": {"w": 12, "h": 17, "x": 23, "y": 8}},
					"text_origin_tiles": {"$CE": {"col": 11, "row": 9}, "$CF": {"col": 24, "row": 9}},
					"row_step_tiles": 2,
					"columns": [{"what": "tech names 1-8", "col_offset": 0}, {"what": "tech names 9-16", "col_offset": 6}],
					"bottom_border_label": {"$CE": "TECH-BTL at x+2,y+17", "$CF": "TECH-CAMP at x+2,y+17"},
					"cites": [
						"WinGroup_Menu entry $CE:140002@$69030 rect (w,h,x,y)+handler",
						"WinGroup_Menu entry $CF:140005@$69038 rect (w,h,x,y)+handler",
						"Win_StatusTechBattle:124459@$5D766 split by TechniqueData+2 high nibble ($10 battle, $20 camp, $30 both)",
						"loc_5D814:124495 columns x+1 and x+7",
						"loc_2AA446:339303@$2AA446 labels",
						"loc_5D8AA:124549 $CE immediately opens $CF",
						"Win_StatusTechCamp:124554@$5D8BC camp list",
						"loc_5D98E:124623 input",
					],
					"basis": "code",
					"notes": "No numbers (no TP costs). Names are compacted (empty entries skipped). Input on $CF: A/C -> skill pages, B -> close $CF+$CE back to EXP page, Start -> close all.",
				},
				{
					"group": "Menu",
					"index": "$D0/$D1",
					"role": "skills (battle / camp), opened together",
					"rect_cells": {"$D0": {"w": 15, "h": 17, "x": 5, "y": 8}, "$D1": {"w": 15, "h": 17, "x": 21, "y": 8}},
					"text_origin_tiles": {"$D0": {"col": 6, "row": 9}, "$D1": {"col": 22, "row": 9}},
					"row_step_tiles": 2,
					"columns": [
						{"what": "skill name", "col_offset": 0},
						{"what": "remaining uses (2 digits)", "col_offset": 9},
						{"what": "glyph $77 separator", "col_offset": 11},
						{"what": "max uses (2 digits)", "col_offset": 12},
					],
					"numbers": [
						{
							"field": "curr_skill_uses[i]",
							"col": "x+10",
							"digits": 2,
							"align": "right",
							"pad": "space",
							"note": "ThreeDigits drawn from buffer+1",
						},
						{"field": "max_skill_uses[i]", "col": "x+13", "digits": 2, "align": "right", "pad": "space"},
					],
					"bottom_border_label": {"$D0": "SKILL BTL at x+3,y+17", "$D1": "SKILL CAMP at x+3,y+17"},
					"cites": [
						"WinGroup_Menu entry $D0:140008@$69040 rect (w,h,x,y)+handler",
						"WinGroup_Menu entry $D1:140011@$69048 rect (w,h,x,y)+handler",
						"Win_StatusSkillBattle:124645@$5D9DE split + counts",
						"loc_5DB2E:124766 $77 at x+$C",
						"loc_5DB74:124790 uses x+$A / x+$D",
						"loc_5DB5C:124779 loop guard d6=8 stops after 7 entries",
						"loc_2AA45A:339315@$2AA45A labels",
						"Win_StatusSkillCamp:124842@$5DC20 camp",
						"loc_5DDB6:124970 input",
					],
					"basis": "code",
					"notes": "Input on $D1: A/C -> close $D1..$CA (8) and $C9 back to WHOSE? list; B -> close $D1+$D0 back to the tech pages; Start -> close all.",
				},
			],
			"flow": "STATE -> $C4 (STATUS/ORDER). STATUS -> WHOSE? ($C5..) -> A: page 1 = $C9 portrait + $CA + $CB + $CC + $CD (all drawn at once). A/C -> page 2 = $CE + $CF techs. A/C -> page 3 = $D0 + $D1 skills. A/C on page 3 closes all status pages back to WHOSE?. B goes back one page. Party of 1 skips WHOSE?.",
			"scroll": "none; three fixed pages",
		},
		"field_menu.tech": {
			"conventions": "Coordinates: *_abs = absolute screen cells (40x28 grid) for the named variant; *_rel = cells relative to the window table (x,y) so the frame's top-left corner is rel (0,0) and the first interior cell is rel (1,1). text_origin_tiles is absolute. Cursor px = screen pixels = sprite coord minus $80 (InitWindowCursor ROM $6982C also subtracts camera fine-scroll &7, so it stays on the tile grid). 'bottom-border label' = text drawn at rel row 2*rows+1, i.e. ON the bottom frame row (frame is height+1 rows tall).",
			"windows": [
				{
					"group": "Menu",
					"index": "$4D-$50",
					"role": "tech caster select (WHO?)",
					"variants": [
						{"index": "$4D", "w": 8, "h": 11, "x": 2, "y": 13, "rows": 5},
						{"index": "$4E", "h": 9, "rows": 4},
						{"index": "$4F", "h": 7, "rows": 3},
						{"index": "$50", "h": 5, "rows": 2},
					],
					"options": {"description": ["<party member names in party order>"]},
					"text_origin_tiles": {"col": 3, "row": 14},
					"row_step_tiles": 2,
					"columns": [{"what": "cursor slot $67", "col_rel": 1}, {"what": "name", "col_rel": 3}],
					"bottom_border_label": {"text": "WHO?", "col_rel": 2, "row_rel": "2*rows+1"},
					"cursor": {"x_px": 24, "y_px": 112, "step_px": 16, "axis": "y", "wrap": True, "index_var": "Window_Option_Index_2"},
					"numbers": [],
					"cites": [
						"WinGroup_Menu entries $4D-$50:139615 window rects",
						"Win_TechCharList:127730@$5FDEE slot/name/label draw offsets",
						"Win_TechCharList:127748 WHO? at x+2,y+2n+1",
						"loc_2AA83A:339676@$2AA83A WHO? string",
						"Win_TechCharList:127765 names at x+3,y+1",
						"Win_TechCharList:127784 cursor $98,$F0",
						"Win_UpdateCursorUpDown:140885@$698DA up/down wrap",
						"MenuOptions_Tech / MenuOptions_ChildWindows:116877@$57E16 variant = $4D+empty slots",
					],
					"basis": "code",
					"notes": "Rows: one per party member, row step 2. $67 cursor-slot tile at rel col 1; character name (Character_Stats+id*$80, $FE-terminated) at rel col 3. Variant chosen by party size: index = base + CalcWinIDAndCharNum d0 (number of EMPTY party slots, 0..4), so 5 members -> h=11, 4 -> 9, 3 -> 7, 2 -> 5. Skipped entirely when the party has 1 member (MenuOptions_Tech goes straight to the tech list, asm 116883-116906).",
				},
				{
					"group": "Menu",
					"index": "$51-$60",
					"role": "tech list (camp-usable techs only)",
					"variants": [
						{"index": "$51-$58", "page": 0, "w": 11, "x": 8, "y": 3, "h": "17,15,13,11,9,7,5,3 (8..1 rows)"},
						{"index": "$59-$60", "page": 1, "w": 11, "x": 9, "y": 3, "h": "17..3"},
					],
					"options": {"description": ["<tech names from TechniqueNames, only techs whose TechniqueData+2 target byte has bit 5 set>"]},
					"text_origin_tiles": {"col": 9, "row": 4},
					"row_step_tiles": 2,
					"columns": [{"what": "cursor slot $67", "col_rel": 1}, {"what": "tech name", "col_rel": 3}],
					"bottom_border_label": {"text": "TECH", "col_rel": 3, "row_rel": "2*rows+1"},
					"cursor": {"x_px": "72 + 8*page", "y_px": 32, "step_px": 16, "axis": "y", "wrap": True, "index_var": "Window_Option_Index_3"},
					"numbers": [],
					"paging": {
						"items_per_page": 8,
						"max_items": 16,
						"max_pages": 2,
						"next": "Right (Joypad_Pressed) opens the next page as a NEW window 1 cell to the right, stacked over the previous one",
						"prev": "Left (Pressed) destroys the top page window",
						"wrap_pages": False,
						"page_index_formula": "$51 + page*8 + (on last page: 7 - (count-1)%8, else 0)",
						"decoration": "top border row y=3: if page>0, tile $66 (pal2, word $C6E6) at col 8+page and tile $69 ($C6E9) at col 7+page; if not last page, tile $66 h-flipped ($CEE6) at col 19+page (top-right corner of the 11-wide window)",
					},
					"cites": [
						"Win_LoadTechList:127875@$5FFC6 list build (bit5, 16 slots, count/last-page vars $E200/$E202/$E204)",
						"Win_TechList:127929@$6002A slot rows (8 or remainder)",
						"Win_TechList:127945 TECH label at x+3, row y+1+2*rows",
						"loc_2AA840:339682@$2AA840 TECH string",
						"Win_TechList:127960 page decoration tiles",
						"Win_TechList:127990 names at x+3,y+1",
						"Win_TechList:128015 cursor $C8+page*8,$A0",
						"Win_TechListMain:128031 Right/Left paging",
						"Win_TechCharList:127817 variant select from caster list",
						"WinGroup_Menu $51-$60:139627 rects",
					],
					"basis": "code",
					"notes": "No TP cost is drawn in the field tech list (only names; code draws no numbers). TP is checked on confirm (SubtractTP with d2=1 = test only, asm 128097-128099).",
				},
				{
					"group": "Menu",
					"index": "$61-$64",
					"role": "tech target select (TO?)",
					"variants": [
						{"index": "$61", "w": 8, "h": 11, "x": 18, "y": 13},
						{"index": "$62", "h": 9},
						{"index": "$63", "h": 7},
						{"index": "$64", "h": 5},
					],
					"options": {"description": ["<party member names>"]},
					"text_origin_tiles": {"col": 19, "row": 14},
					"row_step_tiles": 2,
					"columns": [{"what": "cursor slot $67", "col_rel": 1}, {"what": "name", "col_rel": 3}],
					"bottom_border_label": {"text": "TO?", "col_rel": 2, "row_rel": "2*rows+1"},
					"cursor": {"x_px": 152, "y_px": 112, "step_px": 16, "axis": "y", "wrap": True, "index_var": "Window_Option_Index_4"},
					"cites": [
						"Win_TechTargetChar:128327@$60552 draw",
						"loc_2AA846:339688@$2AA846 TO? string",
						"Win_TechTargetChar:128389 cursor $118,$F0",
						"Win_TechActionSingleAlly:128149 opened as $61+empty slots for single-ally techs",
					],
					"basis": "code",
					"notes": "Only for single-ally techs (TechniqueData+2 low nibble bit0 clear) with >1 party member; all-ally techs and solo parties go straight to the result window $76.",
				},
				{
					"group": "Menu",
					"index": "$65",
					"role": "tech refusal message",
					"w": 25,
					"h": 4,
					"x": 7,
					"y": 21,
					"text_origin_tiles": {"col": 8, "row": 22},
					"options": {
						"description": [
							"<name> cannot use / the Technique!  ($E284=0: no camp techs)",
							"<name> is paralysed!  ($E284=1)",
							"<name> is on the verge / of Death!  ($E284=2)",
						],
					},
					"row_step_tiles": 2,
					"render": "letter by letter (d4=0); $FC = second line 2 rows down",
					"cites": [
						"Win_TechMessage:128435@$606CE name + message composed in Win_Tile_Buffer, $1F+1 bytes copied (USA)",
						"loc_60772:128496 message table",
						"loc_2AA84A / loc_2AA866 / loc_2AA876:339694@$2AA84A/$2AA866/$2AA876 strings",
						"loc_5FF98:127851@$5FF98 status test dead=2, paralysed=1",
					],
					"basis": "code",
					"notes": "A, B or C closes it and returns to the previous window.",
				},
				{
					"group": "Menu",
					"index": "$66-$74",
					"role": "Ryuka destination list",
					"variants": [
						{"index": "$66-$6A", "page": 0, "w": 13, "x": 18, "y": 13, "h": "11,9,7,5,3 (5..1 rows)"},
						{"index": "$6B-$6F", "page": 1, "x": 19},
						{"index": "$70-$74", "page": 2, "x": 20},
					],
					"options": {"description": ["<visited town names from PlaceNames, filtered by Town_Flags; Motavia 16 candidates, Dezolis 9, Rykros 1>"]},
					"text_origin_tiles": {"col": 19, "row": 14},
					"row_step_tiles": 2,
					"columns": [{"what": "cursor slot $67", "col_rel": 1}, {"what": "place name", "col_rel": 3}],
					"bottom_border_label": {"text": "TO?", "col_rel": 5, "row_rel": "2*rows+1"},
					"cursor": {"x_px": "152 + 8*page", "y_px": 112, "step_px": 16, "axis": "y", "wrap": True, "index_var": "Window_Option_Index_4"},
					"paging": {
						"items_per_page": 5,
						"next": "Right HELD (Joypad_Held, so it repeats every frame) opens next page window 1 cell right",
						"prev": "Left HELD destroys top page",
						"wrap_pages": False,
						"page_index_formula": "$66 + page*5 + (on last page: 4 - (count-1)%5, else 0)",
						"decoration": "row 13 (top border): if page>0 tile $66 at col 18+page, $69 at col 17+page; if not last page and page<3, h-flipped $66 at col 31+page",
					},
					"cites": [
						"ProcessTownTeleportData:128224@$6042E place filtering, /5 paging",
						"Win_RyukaPlaceList:128502@$6077E draw",
						"Win_RyukaPlaceList:128531 TO? at x+5",
						"loc_2AA892:339716@$2AA892 TO? string",
						"Win_RyukaPlaceList:128546 decoration",
						"Win_RyukaPlaceList:128600 cursor $118+page*8,$F0",
						"Win_RyukaPlaceList:128615 Held Left/Right",
					],
					"basis": "code",
					"notes": "Confirm: subtract TP, set destination, open $75 with message 0. B destroys all page windows at once (loop over $E256) back to the tech list.",
				},
				{
					"group": "Menu",
					"index": "$75",
					"role": "teleport / TP message",
					"w": 25,
					"h": 4,
					"x": 7,
					"y": 21,
					"text_origin_tiles": {"col": 8, "row": 22},
					"options": {
						"description": [
							"Somehow the body / has become lighter.  ($E284=0, then any of A/B/C/Start teleports: Routine_Exit_Flags=1)",
							"Cannot be used here!  ($E284=1: Ryuka in dungeon/no-teleport map, Hinas outside a dungeon)",
							"Not enough TP!  ($E284=2; 'TP' = glyphs $7A,$79)",
						],
					},
					"render": "letter by letter (d4=0)",
					"cites": [
						"Win_TechTeleportMsg:128730@$60A92 draw/close",
						"loc_60B26:128772 table",
						"loc_2AA896 / loc_2AA8BC / loc_2AA8D2:339722@$2AA896/$2AA8BC/$2AA8D2 strings",
						"Win_TechListMain loc_60396:128170 not-enough-TP path",
						"ProcessDungeonTeleportData:128297@$604F0 Hinas",
					],
					"basis": "code",
				},
				{
					"group": "Menu",
					"index": "$76",
					"role": "tech effect result",
					"w": 25,
					"h": 4,
					"x": 7,
					"y": 21,
					"text_origin_tiles": {"col": 8, "row": 22},
					"options": {
						"description": [
							"line 1: <TECH NAME> is used!",
							"line 2 (row 24, via leading $FC): one of 'HP has increased!', 'HP fully recovered!', \"Android's HP increased!\", 'Humanoid HP increased!', 'Everybody HP ecovered!' (sic), 'Poison neutralized!', 'Paralysis recovered!', 'Dying recovered!', 'Completely recovered!', 'But there is no effect.', 'No effect on Android.', 'No effect on Humanoid.'",
						],
					},
					"render": "line 1 letter by letter; then waits $78=120 frames or any button before the result",
					"cites": [
						"loc_60B32:128776@$60B32 name + ' is used!'",
						"loc_60B32:128815 120-frame wait",
						"WinTiles_HPRecoveredStr..WinTiles_NoEffectHumanStr:339742@$2AA8E2-$2AA9DE result strings",
					],
					"basis": "code",
					"notes": "Which result string is shown per tech/target is decided after asm 128828 (not traced here).",
				},
			],
			"flow": "Main menu TECH -> (party>1) $4D+empty caster list -> confirm: dead/paralysed -> $65 message; no camp techs -> $65 '<name> cannot use the Technique!'; else tech list $51+.. . Tech list confirm: not enough TP -> $75 'Not enough TP!'; Ryuka -> $66.. town list (or $75 'Cannot be used here!'); Hinas -> $75 (lighter -> teleport, or cannot); all-ally tech -> $76; single-ally tech -> $61+empty target list (solo party -> $76 directly) -> $76. Start in any of these windows closes every menu window (DestroyAllWindows).",
			"cancel": "B: caster list -> back to main menu (Window_Index=0, asm 127838-127845); tech list -> destroys the top page window and steps back one page (on page 0 returns to caster list; with a solo party Windows_Opened_Num==3 -> main menu, asm 128176-128190); target list -> back to tech list; Ryuka list -> destroys all its pages, back to tech list; message windows close on A/B/C.",
			"scroll": "Vertical cursor wraps within the visible page (Win_UpdateCursorUpDown). Pages switch only with Left/Right, no wrap; tech list uses Pressed, Ryuka list uses Held. Each page is its own window stacked 1 cell to the right.",
		},
		"field_menu.skill": {
			"conventions": "Coordinates: *_abs = absolute screen cells (40x28 grid) for the named variant; *_rel = cells relative to the window table (x,y) so the frame's top-left corner is rel (0,0) and the first interior cell is rel (1,1). text_origin_tiles is absolute. Cursor px = screen pixels = sprite coord minus $80 (InitWindowCursor ROM $6982C also subtracts camera fine-scroll &7, so it stays on the tile grid). 'bottom-border label' = text drawn at rel row 2*rows+1, i.e. ON the bottom frame row (frame is height+1 rows tall).",
			"windows": [
				{
					"group": "Menu",
					"index": "$7C-$7F",
					"role": "skill user select (WHO?)",
					"variants": [
						{"index": "$7C", "w": 8, "h": 11, "x": 2, "y": 13},
						{"index": "$7D", "h": 9},
						{"index": "$7E", "h": 7},
						{"index": "$7F", "h": 5},
					],
					"options": {"description": ["<party member names>"]},
					"text_origin_tiles": {"col": 3, "row": 14},
					"row_step_tiles": 2,
					"columns": [{"what": "cursor slot $67", "col_rel": 1}, {"what": "name", "col_rel": 3}],
					"bottom_border_label": {"text": "WHO?", "col_rel": 2, "row_rel": "2*rows+1"},
					"cursor": {"x_px": 24, "y_px": 112, "step_px": 16, "axis": "y", "wrap": True, "index_var": "Window_Option_Index_2"},
					"cites": [
						"Win_SkillCharList:129539@$61322 draw",
						"loc_2AA9F6:339826@$2AA9F6 WHO? string",
						"Win_SkillCharList:129602 cursor $98,$F0",
						"MenuOptions_Skill:116915@$57E8A variant",
					],
					"basis": "code",
					"notes": "Rows: one per party member, row step 2. $67 cursor-slot tile at rel col 1; character name (Character_Stats+id*$80, $FE-terminated) at rel col 3. Variant chosen by party size: index = base + CalcWinIDAndCharNum d0 (number of EMPTY party slots, 0..4), so 5 members -> h=11, 4 -> 9, 3 -> 7, 2 -> 5. Skipped for a 1-member party (MenuOptions_Skill asm 116922-116943).",
				},
				{
					"group": "Menu",
					"index": "$80-$87",
					"role": "skill list (camp-usable skills)",
					"variants": [{"index": "$80-$87", "w": 17, "x": 8, "y": 3, "h": "17,15,...,3 (8..1 rows)"}],
					"options": {"description": ["<skill names from SkillNames, only skills whose SkillData+2 has bit 5 set>"]},
					"text_origin_tiles": {"col": 9, "row": 4},
					"row_step_tiles": 2,
					"columns": [
						{"what": "cursor slot $67", "col_rel": 1},
						{"what": "skill name", "col_rel": 3},
						{"what": "remaining uses", "col_rel": 12},
						{"what": "'/' glyph $77", "col_rel": 14},
						{"what": "max uses", "col_rel": 15},
					],
					"bottom_border_label": {"text": "SKILL", "col_rel": 6, "row_rel": "2*rows+1"},
					"cursor": {"x_px": 72, "y_px": 32, "step_px": 16, "axis": "y", "wrap": True, "index_var": "Window_Option_Index_3"},
					"numbers": [
						{
							"field": "curr_skill_uses",
							"col_rel": 12,
							"row": "same as name",
							"digits": 2,
							"align": "right",
							"pad": "space",
							"glyph_set": "DecimalVRAMOffset1 (Decimal_ThreeDigits d1=0, drawn from $FFFFE221 = last 2 of 3 digits)",
						},
						{"field": "max_skill_uses", "col_rel": 15, "digits": 2, "align": "right", "pad": "space", "glyph_set": "DecimalVRAMOffset1"},
					],
					"paging": {"items_per_page": 8, "max_items": 8, "max_pages": 1, "page_index_formula": "$80 + 7 - (count-1)%8"},
					"cites": [
						"loc_614C8:129660@$614C8 list build (8 slots, bit5)",
						"Win_SkillList:129714@$61532 slots",
						"Win_SkillList:129726 SKILL label x+6",
						"loc_2AA9FC:339832@$2AA9FC SKILL string",
						"Win_SkillList:129742 names x+3",
						"Win_SkillList:129766 '/' at x+$E",
						"loc_2AAA44:339860@$2AAA44 '/' string",
						"Win_SkillList:129808 curr uses at x+$C from $E221",
						"Win_SkillList:129827 max uses at x+$F",
						"Win_SkillList:129846 cursor $C8,$A0",
						"Win_SkillCharList:129636 variant $80+7-rem",
					],
					"basis": "code",
					"notes": "Code quirk: the uses loop starts d6=8 and exits when d6 hits 0 after decrement (asm 129787-129793), so an 8th listed skill gets no numbers drawn. Uses are looked up by matching the skill id in the character's skills array (index i -> curr at curr_skill_uses+2i, max at +2i+1).",
				},
				{
					"group": "Menu",
					"index": "$88-$8B",
					"role": "skill target select (TO?)",
					"variants": [
						{"index": "$88", "w": 8, "h": 11, "x": 18, "y": 13},
						{"index": "$89", "h": 9},
						{"index": "$8A", "h": 7},
						{"index": "$8B", "h": 5},
					],
					"options": {"description": ["<party member names>"]},
					"text_origin_tiles": {"col": 19, "row": 14},
					"row_step_tiles": 2,
					"columns": [{"what": "cursor slot $67", "col_rel": 1}, {"what": "name", "col_rel": 3}],
					"bottom_border_label": {"text": "TO?", "col_rel": 2, "row_rel": "2*rows+1"},
					"cursor": {"x_px": 152, "y_px": 112, "step_px": 16, "axis": "y", "wrap": True, "index_var": "Window_Option_Index_4"},
					"cites": [
						"Win_SkillTargetChar:129966@$618A4 draw",
						"loc_2AAA02:339838@$2AAA02 TO? string",
						"Win_SkillTargetChar:130028 cursor $118,$F0",
						"Win_SkillListMain:129895 opened as $88+empty",
					],
					"basis": "code",
				},
				{
					"group": "Menu",
					"index": "$8C",
					"role": "skill refusal message",
					"w": 25,
					"h": 4,
					"x": 7,
					"y": 21,
					"text_origin_tiles": {"col": 8, "row": 22},
					"options": {
						"description": [
							"<name> cannot use / the special skill!  ($E284=0: no camp skills)",
							"<name> is paralysed!  (1)",
							"<name> is on the verge / of Death!  (2)",
							"Not enough / remaining charges!  (3; no name prefix)",
						],
					},
					"render": "letter by letter",
					"cites": [
						"Win_SkillMessage:130074@$61A1A draw",
						"loc_61AC4:130136 table",
						"loc_2AAA26:339852@$2AAA26 charges string",
						"Win_SkillListMain:129915 charges path sets 3",
					],
					"basis": "code",
					"notes": "A/B/C closes.",
				},
				{
					"group": "Menu",
					"index": "$8D",
					"role": "skill effect result",
					"w": 25,
					"h": 4,
					"x": 7,
					"y": 21,
					"text_origin_tiles": {"col": 8, "row": 22},
					"options": {"description": ["line 1: <SKILL NAME> is used!", "line 2: result string (same WinTiles_* set as techs)"]},
					"render": "line 1 letter by letter; SFXID_Recovery; waits $78=120 frames or a button",
					"cites": ["loc_61AD4:130142@$61AD4 draw", "loc_61AD4:130181 wait"],
					"basis": "code",
				},
			],
			"flow": "Main menu SKILL -> (party>1) $7C+empty user list -> dead/paralysed/no skills -> $8C; else skill list $80+(7-rem). Confirm: no charges -> $8C 'Not enough remaining charges!'; all/self-target skill (target low nibble bit0 set) -> $8D; single target -> $88+empty target list (solo -> $8D) -> $8D.",
			"cancel": "B: user list -> main menu; skill list -> user list (or main menu for a solo party); target list -> skill list. Start closes all windows.",
			"scroll": "Single page, max 8 rows; vertical wrap.",
		},
		"field_menu.order": {
			"conventions": "Coordinates: *_abs = absolute screen cells (40x28 grid) for the named variant; *_rel = cells relative to the window table (x,y) so the frame's top-left corner is rel (0,0) and the first interior cell is rel (1,1). text_origin_tiles is absolute. Cursor px = screen pixels = sprite coord minus $80 (InitWindowCursor ROM $6982C also subtracts camera fine-scroll &7, so it stays on the tile grid). 'bottom-border label' = text drawn at rel row 2*rows+1, i.e. ON the bottom frame row (frame is height+1 rows tall).",
			"windows": [
				{
					"group": "Menu",
					"index": "$C4",
					"role": "STATE sub-options",
					"w": 9,
					"h": 4,
					"x": 2,
					"y": 5,
					"options": {"rom_text": "$2AA3B4", "count": 2},
					"text_origin_tiles": {"col": 3, "row": 6},
					"row_step_tiles": 2,
					"columns": [{"what": "cursor slot $67", "col_rel": 1}, {"what": "label", "col_rel": 3}],
					"cursor": {"x_px": 24, "y_px": 48, "step_px": 16, "axis": "y", "wrap": True, "index_var": "Window_Option_Index_2"},
					"cites": [
						"Win_StateOptions:123594@$5CBB6 draw",
						"loc_2AA3B4:339235@$2AA3B4 string",
						"Win_StateOptions:123626 cursor $98,$B0",
						"loc_5CC2E:123662 ORDER branch",
					],
					"basis": "code",
					"notes": "Opened from main menu STATE (MenuOptions_ChildWindows $C4). ORDER with a solo party -> $DA; else $D2+empty slots. STATUS branch is out of this file's scope. B -> main menu.",
				},
				{
					"group": "Menu",
					"index": "$D2-$D5",
					"role": "order: remaining members (left)",
					"variants": [
						{"index": "$D2", "w": 8, "h": 11, "x": 2, "y": 13},
						{"index": "$D3", "h": 9},
						{"index": "$D4", "h": 7},
						{"index": "$D5", "h": 5},
					],
					"options": {"description": ["<members not yet placed, in current party order>"]},
					"text_origin_tiles": {"col": 3, "row": 14},
					"row_step_tiles": 2,
					"columns": [{"what": "cursor slot $67", "col_rel": 1}, {"what": "name", "col_rel": 3}],
					"bottom_border_label": {"text": "ORDER", "col_rel": 2, "row_rel": "2*party_size+1 (fixed, does not shrink)"},
					"cursor": {
						"x_px": 24,
						"y_px": 112,
						"step_px": 16,
						"axis": "y",
						"wrap": True,
						"wrap_count": "remaining members",
						"index_var": "Window_Option_Index_3",
						"reset": "to row 0 after every pick/undo",
					},
					"cites": [
						"Win_OrderCharList:125205@$5DFB4 draw",
						"WinTiles_OrderString:339291@$2AA436 ORDER string",
						"Win_OrderCharList:125278 cursor $98,$F0",
						"loc_5E1EE:125383@$5E1EE pick: frame redrawn full size, remaining list redrawn",
					],
					"basis": "code",
				},
				{
					"group": "Menu",
					"index": "$D6-$D9",
					"role": "order: new order (right)",
					"variants": [
						{"index": "$D6", "w": 6, "h": 11, "x": 11, "y": 13},
						{"index": "$D7", "h": 9},
						{"index": "$D8", "h": 7},
						{"index": "$D9", "h": 5},
					],
					"options": {"description": ["<members picked so far, top = new leader>"]},
					"text_origin_tiles": {"col": 13, "row": 14},
					"row_step_tiles": 2,
					"columns": [{"what": "name (no cursor slot)", "col_rel": 2}],
					"cites": ["Win_OrderCharList:125273 created as $D6+empty", "loc_5E1EE:125512 names at x+2"],
					"basis": "code",
				},
				{
					"group": "Menu",
					"index": "$DA",
					"role": "order alone message",
					"w": 25,
					"h": 4,
					"x": 7,
					"y": 21,
					"text_origin_tiles": {"col": 8, "row": 22},
					"options": {"description": ["There's only / one of you!"]},
					"render": "instant (d4=1); auto-closes after $78=120 frames or A/B/C",
					"cites": ["Win_OrderAloneMsg:125345@$5E188 draw", "loc_2AA470:339327@$2AA470 string", "loc_5E1C2:125366 120-frame wait"],
					"basis": "code",
				},
			],
			"flow": "STATE -> ORDER -> left list $D2+empty and right list $D6+empty open together. Each A/C moves the highlighted member to the end of the right list. When only one member is left (Selected == Total-1) it is appended automatically, Current_Party_Slots is rewritten, the right window is redrawn with the final order, field sprites are reloaded, then after $3C=60 frames or A/B/C all three windows (left, right, STATE options) close and control returns to the main menu (Window_Index = 7 - party_size = the stats-overview variant).",
			"cancel": "B with picks made: undo the last pick (member returns to its saved slot in the left list). B with no picks: close both order windows, back to STATE options. Start: close everything.",
			"cites": [
				{"what": "commit", "label": "loc_5E5A0", "asm_line": 125688, "rom": "$5E5A0"},
				{"what": "60-frame wait", "label": "loc_5E5A0", "asm_line": 125762},
				{"what": "undo", "label": "loc_5E3C4", "asm_line": 125537, "rom": "$5E3C4"},
				{"what": "B/Start handling", "label": "Win_OrderCharListMain", "asm_line": 125327},
			],
			"scroll": "none",
		},
		"field_menu.talk": {
			"conventions": "Coordinates: *_abs = absolute screen cells (40x28 grid) for the named variant; *_rel = cells relative to the window table (x,y) so the frame's top-left corner is rel (0,0) and the first interior cell is rel (1,1). text_origin_tiles is absolute. Cursor px = screen pixels = sprite coord minus $80 (InitWindowCursor ROM $6982C also subtracts camera fine-scroll &7, so it stays on the tile grid). 'bottom-border label' = text drawn at rel row 2*rows+1, i.e. ON the bottom frame row (frame is height+1 rows tall).",
			"windows": [
				{
					"group": "Menu",
					"index": "$DB / $E0",
					"role": "TALK / MUMBL label",
					"variants": [
						{"index": "$DB", "w": 5, "h": 2, "x": 4, "y": 2, "text": "TALK"},
						{"index": "$E0", "w": 6, "h": 2, "x": 4, "y": 2, "text": "MUMBL (solo party)"},
					],
					"text_origin_tiles": {"col": 5, "row": 3},
					"cursor": None,
					"cites": [
						"WinGroup_Menu $DB/$E0:140041 rects",
						"Win_TalkLabel:125036@$5DE5C draw",
						"WinTiles_TalkString / WinTiles_MumblString:338969@$2AA0BA/$2AA0C0 strings",
						"MenuOptions_Talk:116954@$57EF6 solo -> +5",
					],
					"basis": "code",
				},
				{
					"group": "Menu",
					"index": "$DC",
					"role": "talk dialogue box",
					"w": 33,
					"h": 5,
					"x": 3,
					"y": 20,
					"text_origin_tiles": None,
					"options": {"description": ["dialogue text from DialogueTree31 (ids < $1A) or DialogueTree32 (ids >= $1A)"]},
					"cites": [
						"Win_TalkLabel:125054 created by label",
						"Win_TalkDialogue:125059@$5DEB0 dialogue select + RunText",
						"TalkOption_DialogueIDs:125140 event-flag -> dialogue id table (first set flag wins, newest story event first; none -> id 0)",
						"Win_TalkDialogue:125081 Anger Tower F2 override id $32",
					],
					"basis": "code",
					"notes": "Text is rendered by the dialogue engine (RunText), not LoadWindowTiles; its layout belongs to the dialogue-box research. Closing: A/B/C/Start -> DestroyAllWindows, back to field.",
				},
			],
			"flow": "Main menu TALK -> the main options, meseta and stats-overview windows are destroyed first (MenuOptions_Talk asm 116958-116965), then the label window opens and immediately creates the dialogue box.",
			"cancel": "Any of A/B/C/Start after the text closes everything (no return to the main menu).",
			"scroll": "n/a",
		},
		"field_menu.macro": {
			"conventions": "Coordinates: *_abs = absolute screen cells (40x28 grid) for the named variant; *_rel = cells relative to the window table (x,y) so the frame's top-left corner is rel (0,0) and the first interior cell is rel (1,1). text_origin_tiles is absolute. Cursor px = screen pixels = sprite coord minus $80 (InitWindowCursor ROM $6982C also subtracts camera fine-scroll &7, so it stays on the tile grid). 'bottom-border label' = text drawn at rel row 2*rows+1, i.e. ON the bottom frame row (frame is height+1 rows tall).",
			"index_warning": "wins.txt indices are off by +1 from Menu $E1 onward: the window table has an if revision=0/else pair at asm 140059-140065 ($E1 Win_MacroLabel, USA w=6) and wins.py counted both branches. USA indices used here were re-parsed honoring the conditional and match the asm's own '; $xx' comments.",
			"windows": [
				{
					"group": "Menu",
					"index": "$E1",
					"role": "MACRO label",
					"w": 6,
					"h": 2,
					"x": 2,
					"y": 3,
					"text": "MACRO",
					"text_origin_tiles": {"col": 3, "row": 4},
					"cites": [
						"WinGroup_Menu $E1:140063 USA rect (rev0 was w=8)",
						"Win_MacroLabel:130650@$62114 draw + creates $E2,$E3; loads icon art (Nemesis loc_2977F6 -> tile $580)",
						"WinTiles_MACROString:339134@$2AA2DE string",
					],
					"basis": "code",
				},
				{
					"group": "Menu",
					"index": "$E2",
					"role": "macro letter list",
					"w": 4,
					"h": 16,
					"x": 11,
					"y": 2,
					"options": {"rom_text": "$891F", "count": 8},
					"text_origin_tiles": {"col": 12, "row": 3},
					"row_step_tiles": 2,
					"columns": [{"what": "cursor slot $67", "col_rel": 1}, {"what": "letter", "col_rel": 3}],
					"colors": {
						"empty slot": "palette 1 ($A000)",
						"slot containing an unusable step (tech without TP, skill without charges, item no longer owned/equipped)": "palette 3 ($E000)",
						"otherwise": "palette 2 ($C000)",
					},
					"cursor": {"x_px": 96, "y_px": 24, "step_px": 16, "axis": "y", "wrap": True, "count": 8, "index_var": "Window_Option_Index_2"},
					"cites": [
						"WinGroup_Menu $E2:140067 rect",
						"loc_63976:132538@$63976 letters/slots draw",
						"loc_2AA2F4:339160@$2AA2F4 letter strings",
						"loc_63A0A / loc_63A30 / loc_63ABC:132588@$63A0A/$63A30/$63ABC palette tests",
						"Win_MacroLetters:130687@$62192 cursor $E0,$98",
						"Win_MacroLetters:130720 cursor move redraws preview",
					],
					"basis": "code",
				},
				{
					"group": "Menu",
					"index": "$E3",
					"role": "macro preview panel",
					"w": 19,
					"h": 15,
					"x": 17,
					"y": 2,
					"handler": "Win_Generic",
					"row_step_tiles": 3,
					"rows": 5,
					"columns": [
						{"what": "character name", "col_abs": 18, "row_abs": "3+3*step"},
						{
							"what": "2x2 command icon (plane map loc_297938, icon = command type-1)",
							"col_abs": 23,
							"row_abs": "3+3*step (2 rows tall)",
						},
						{"what": "tech/skill/item name (types 2/3/4 only)", "col_abs": 26, "row_abs": "4+3*step"},
					],
					"colors": {"step flagged unusable (bit step of $FFFFE326[letter])": "palette 3 ($E000)", "else": "palette 2 ($C000)"},
					"cites": [
						"WinGroup_Menu $E3:140070 rect",
						"loc_62320:130788@$62320 saved-macro preview",
						"loc_62490:130915@$62490 in-progress preview ($FFFFE310)",
						"loc_62320:130814 name x+1, y+1+3*step",
						"loc_62320:130846 icon at x+1+5",
						"loc_62320:130896 item name x+1+8, row+1",
					],
					"basis": "code",
					"notes": "Macro_Data: 8 letters x $14 bytes = 5 steps x 4 bytes (char id, command type 1-5, tech/skill/item id, 0).",
				},
				{
					"group": "Menu",
					"index": "$E7-$EB",
					"role": "macro step: member select",
					"variants": [
						{"index": "$E7", "w": 8, "h": 3, "x": 2, "y": 13, "rows": 1},
						{"index": "$E8", "h": 5, "rows": 2},
						{"index": "$E9", "h": 7, "rows": 3},
						{"index": "$EA", "h": 9, "rows": 4},
						{"index": "$EB", "h": 11, "rows": 5},
					],
					"options": {"description": ["<party members not yet assigned in this macro>"]},
					"text_origin_tiles": {"col": 3, "row": 14},
					"row_step_tiles": 2,
					"columns": [{"what": "cursor slot $67", "col_rel": 1}, {"what": "name", "col_rel": 3}],
					"bottom_border_label": {"text": "step number '1'..'5' (current step)", "col_rel": 3, "row_rel": "2*rows+1"},
					"cursor": {"x_px": 24, "y_px": 112, "step_px": 16, "axis": "y", "wrap": True, "index_var": "Window_Option_Index_3"},
					"cites": [
						"Win_MacroCharList:131135@$6273A draw",
						"loc_2AA32A:339188@$2AA32A step digit strings",
						"Win_MacroCharList:131203 cursor $98,$F0",
						"Win_MacroLetters:130761 index $E7+(remaining-1)",
					],
					"basis": "code",
					"notes": "Index ascends with row count here, unlike the other character lists.",
				},
				{
					"group": "Menu",
					"index": "$E4",
					"role": "macro command icons",
					"w": 15,
					"h": 5,
					"x": 13,
					"y": 19,
					"options": {
						"description": [
							"icon 0 -> type 1 (no list)",
							"icon 1 -> TECH list",
							"icon 2 -> SKILL list",
							"icon 3 -> ITEM list",
							"icon 4 -> type 5 (no list)",
						],
					},
					"columns": [{"what": "2x2 icon", "col_abs": "14+3*i", "row_abs": 20}, {"what": "cursor slot $67", "col_abs": "14+3*i", "row_abs": 23}],
					"cursor": {"x_px": 112, "y_px": 184, "step_px": 24, "axis": "x", "wrap": True, "count": 5, "index_var": "Window_Option_Index_4"},
					"cites": [
						"Win_MacroCommands:131255@$628E0 draw",
						"Win_MacroCommands:131303@$628E0 cursor via loc_6989E $F0,$138 (cursor set via loc_6989E, ROM $6989E)",
						"loc_699BE:140953@$699BE 24px horizontal step + wrap",
						"Win_MacroCommands:131336 type 1 / type 5 stored directly",
					],
					"basis": "code",
					"notes": "Meaning of types 1 and 5 inferred as battle ATTACK and DEFEND (icons match the battle command set); not verified here.",
				},
				{
					"group": "Menu",
					"index": "$EC-$FB",
					"role": "macro tech list (battle techs)",
					"variants": [{"index": "$EC-$F3", "page": 0, "w": 11, "x": 3, "y": 2, "h": "17..3"}, {"index": "$F4-$FB", "page": 1, "x": 4}],
					"options": {"description": ["<techs with TechniqueData+2 bit 4 set>"]},
					"text_origin_tiles": {"col": 4, "row": 3},
					"row_step_tiles": 2,
					"columns": [{"what": "cursor slot $67", "col_rel": 1}, {"what": "tech name", "col_rel": 3}],
					"bottom_border_label": {"text": "TECH", "col_rel": 3, "row_rel": "2*rows+1"},
					"cursor": {"x_px": "32 + 8*page", "y_px": 24, "step_px": 16, "axis": "y", "wrap": True, "index_var": "Window_Option_Index_5"},
					"paging": {
						"items_per_page": 8,
						"max_items": 16,
						"next": "Right (Pressed)",
						"prev": "Left (Pressed)",
						"decoration": "row 2: page>0 -> $66 at col 3+page, $69 at col 2+page; not last page -> h-flipped $66 at col 14+page",
					},
					"cites": [
						"loc_62BB6:131460@$62BB6 list build (bit 4)",
						"Win_MacroTechList:131640@$62DC2 draw",
						"Win_MacroTechList:131739 cursor $A0+page*8,$98",
						"Win_MacroCommands:131365 index $EC+..",
					],
					"basis": "code",
				},
				{
					"group": "Menu",
					"index": "$FC-$103",
					"role": "macro skill list (battle skills)",
					"w": 14,
					"x": 3,
					"y": 2,
					"h": "17..3 (8..1 rows)",
					"options": {"description": ["<skills with SkillData+2 bit 4 set>"]},
					"text_origin_tiles": {"col": 4, "row": 3},
					"row_step_tiles": 2,
					"columns": [{"what": "cursor slot $67", "col_rel": 1}, {"what": "skill name", "col_rel": 3}, {"what": "remaining uses", "col_rel": 12}],
					"bottom_border_label": {"text": "SKILL", "col_rel": 6, "row_rel": "2*rows+1"},
					"numbers": [{"field": "curr_skill_uses", "col_rel": 12, "digits": 2, "align": "right", "pad": "space", "glyph_set": "DecimalVRAMOffset1"}],
					"cursor": {"x_px": 32, "y_px": 24, "step_px": 16, "axis": "y", "wrap": True, "index_var": "Window_Option_Index_5"},
					"cites": [
						"loc_62C40:131507@$62C40 list build (bit 4)",
						"Win_MacroSkillList:131872@$630D0 draw",
						"Win_MacroSkillList:131972 uses at x+$C (no max shown)",
						"Win_MacroSkillList:131985 cursor $A0,$98",
					],
					"basis": "code",
					"notes": "Same 8th-entry quirk as the field skill list (asm 131944-131950).",
				},
				{
					"group": "Menu",
					"index": "$104-$133",
					"role": "macro item list",
					"variants": [{"index": "$104+8*page..", "w": 13, "y": 2, "x": "3+page (pages 0-5)", "h": "17..3"}],
					"options": {
						"description": [
							"<character's equipped items first (right hand; left hand unless the right-hand item is two-handed type 3/4; head; body), then the whole inventory (40 slots)>",
						],
					},
					"text_origin_tiles": {"col": 4, "row": 3},
					"row_step_tiles": 2,
					"columns": [{"what": "cursor slot $67", "col_rel": 1}, {"what": "item name", "col_rel": 3}],
					"bottom_border_label": {"text": "ITEM", "col_rel": 5, "row_rel": "2*rows+1"},
					"cursor": {"x_px": "32 + 8*page", "y_px": 24, "step_px": 16, "axis": "y", "wrap": True, "index_var": "Window_Option_Index_5"},
					"paging": {
						"items_per_page": 8,
						"max_pages": 6,
						"next": "Right HELD",
						"prev": "Left HELD",
						"decoration": "row 2: page>0 -> $66 at col 3+page, $69 at col 2+page; not last page and page<6 -> h-flipped $66 at col 16+page",
					},
					"cites": [
						"loc_62CC6:131552@$62CC6 list build",
						"Win_MacroItemList:132061@$6333E draw",
						"Win_MacroItemList:132090 ITEM label x+5",
						"Win_MacroItemList:132175 Held paging",
					],
					"basis": "code",
				},
				{
					"group": "Menu",
					"index": "$134",
					"role": "macro: nothing to choose",
					"w": 25,
					"h": 4,
					"x": 7,
					"y": 21,
					"text_origin_tiles": {"col": 8, "row": 22},
					"options": {"description": ["<name> cannot use / the Technique!", "<name> cannot use / the special skill!", "Can't have any items!"]},
					"render": "letter by letter; A/B/C -> back to command icons",
					"cites": ["Win_MacroMessage:132294@$63668 draw", "loc_2AA84A / loc_2AAA06 / loc_2AA0E6:339694@$2AA84A/$2AAA06/$2AA0E6 strings"],
					"basis": "code",
				},
				{
					"group": "Menu",
					"index": "$E5 + $E6",
					"role": "erase existing macro",
					"rects": [{"index": "$E5", "w": 25, "h": 4, "x": 7, "y": 21}, {"index": "$E6", "w": 6, "h": 4, "x": 3, "y": 15}],
					"options": {"description": ["$E5 text at (8,22): '<L>-MACRO will be erased.' / (row 24) 'Are you sure?'", "$E6 at (4,16): YES / NO"]},
					"cursor": {"x_px": 32, "y_px": 128, "step_px": 16, "axis": "y", "wrap": True, "count": 2, "index_var": "Window_Option_Index_3"},
					"cites": [
						"Win_MacroEraseMsg:131041@$625F8 msg",
						"loc_2AA304:339180@$2AA304 msg string",
						"Win_MacroEraseConfirm:131070@$62654 confirm",
						"loc_2AA126:339031@$2AA126 YES/NO string",
						"Win_MacroEraseConfirm:131085 cursor $A0,$100",
					],
					"basis": "code",
					"notes": "Letter is written as byte $80+letter_index (asm 131043-131045), a different glyph range than the A-H list; see open questions.",
				},
				{
					"group": "Menu",
					"index": "$135 + $136",
					"role": "confirm new macro",
					"rects": [{"index": "$135", "w": 25, "h": 4, "x": 7, "y": 21}, {"index": "$136", "w": 6, "h": 4, "x": 3, "y": 15}],
					"options": {"description": ["$135 at (8,22): '<L>-MACRO will set up.' / 'Are you sure?'", "$136 at (4,16): YES / NO"]},
					"cursor": {"x_px": 32, "y_px": 128, "step_px": 16, "axis": "y", "wrap": True, "count": 2, "index_var": "Window_Option_Index_3"},
					"cites": [
						"Win_MacroSetupMsg:132373@$63758 msg",
						"loc_2AA334:339200@$2AA334 string",
						"Win_MacroSetupConfirm:132402@$637B4 confirm",
						"Win_MacroSetupConfirm:132417 cursor $A0,$100",
					],
					"basis": "code",
					"notes": "YES copies the 5 steps to Macro_Data; NO or B removes the LAST step and returns to letters (which reopens that member's step).",
				},
				{
					"group": "Menu",
					"index": "$137",
					"role": "macro alone message",
					"w": 25,
					"h": 4,
					"x": 7,
					"y": 21,
					"text_origin_tiles": {"col": 8, "row": 22},
					"options": {"description": ["Cannot be used / when alone!"]},
					"render": "letter by letter; A/B/C closes it (back to main menu), Start closes all",
					"cites": ["MenuOptions_Macro:116969@$57F3A opened when solo", "Win_MacroAloneMsg:132503@$638FC draw", "loc_2AA356:339208@$2AA356 string"],
					"basis": "code",
				},
			],
			"flow": "Main menu MACRO -> solo: $137. Else $E1 label + $E2 letters + $E3 preview. Letter confirm: letter used -> $E5/$E6 erase prompt; empty -> step loop: $E7+(remaining-1) member list -> $E4 command icons -> (tech/skill/item list or direct) -> step stored, member removed, back to letters which immediately opens the next member list; after one step per party member -> $135/$136 confirm. One step per party member, in pick order, max 5.",
			"cancel": "Letters B: close label, letters and preview -> main menu (asm 130771-130781). Member list B: with steps recorded, undo the last step and reopen the list; with none, back to letters. Command icons B: back to member list. Tech/skill/item list B: back to command icons (all item/tech pages destroyed). Erase/Setup confirm B = NO. Start anywhere: close all windows.",
			"scroll": "Vertical wrap in every list; horizontal wrap in command icons; tech pages with Pressed Left/Right, item pages with Held Left/Right, skill list single page.",
		},
		"system.menu": {
			"flow": "Field: Start opens it (FieldControls_GetInput ps4.asm 114462-114481, table loc_56014 114497-114504: logical Speak->routine 8 talk, Camp->4 field menu, Start->$10 FieldRoutine_Settings; Start wins if several pressed). Window group = WinGroup_System because LoadWindowGroup (139328) indexes WinGroupOffsets by Game_Mode_Routine/2. A/C on option i creates System window i+1 (1 SaveSlots, 2 MessageSpeed, 3 BattleSpeed, 4 ButtonSettings) (WinSystem_Main 118996-119003). SAVE is refused (System window 6 'Game cannot be saved here.') when Dungeon_Teleport_Index!=0 or on maps AcademyBasement/B1/B2, AngerTower_F2, InnerSanctuary_B1 (118982-118995, 119016-119020). B or Start closes the System window and returns to the field (118006-119013 range: loc_592F0 119006-119013).",
			"scroll": "none; 4 options, up/down wrap (Win_UpdateCursorUpDown 140885-140917 wraps index and cursor y).",
			"windows": [
				{
					"group": "System",
					"index": 0,
					"rect_cells": {"w": 11, "h": 9, "x": 4, "y": 2},
					"role": "system options list",
					"options": {"rom_text": "$2AA48A", "count": 4},
					"text_origin_tiles": {"col": 5, "row": 3},
					"row_step_tiles": 2,
					"columns": [{"what": "cursor slot tile $67", "col_offset": 0}, {"what": "label", "col_offset": 2}],
					"labels_on_frame": [{"text": "SYS", "abs_col": 8, "abs_row": 11, "note": "window x+4, y+9 = bottom frame row (y+h)"}],
					"cursor": {
						"x_px": 40,
						"y_px": 24,
						"cell": [5, 3],
						"step_px": 16,
						"axis": "y",
						"index_var": "Window_Option_Index",
						"count": 4,
						"wrap": True,
						"raw_px": [168, 152],
					},
					"numbers": [],
					"cites": [
						"WinGroup_System:140385@$69400 rect",
						"Win_System:118940@$591DA text_origin x+1,y+1",
						"SystemTileData:339335@$2AA48A option strings",
						"Win_System:118955@$591DA SYS label at x+4,y+9",
						"SYSTileData:339347@$2AA4B2 SYS string",
						"Win_System:118962@$591DA cursor $A8,$98",
						"WinSystem_Main:118972 4 options (d0=3)",
					],
					"basis": "code",
					"notes": "Cursor px are VDP sprite coords incl. +$80 offset; screen px = value-$80; cell = px/8. InitWindowCursor adds index*16 to y (ROM $6982C, ps4.asm 140824-140841). Strings: each row is $67 (blank cursor-slot tile), space, label; $FB,$FB = 2 rows.",
				},
			],
		},
		"system.save": {
			"flow": "System SAVE -> Win_SaveSlots (System 1) + message window System 6 'Save in number- ?' (119048-119063). Cursor starts on Save_Slot (last used slot, 119052-119053). A/C on empty slot (header byte <=0) saves immediately; on used slot opens Win_SaveOverwriteConfirm (System 5) with 'Previous Data / will be erased. OK?' (119083-119089, 119288-119298). Save writes SRAM via TransferToSRAM, redraws slot levels, prints '<n>-File has been saved.' letter by letter, waits for A/B/C then DestroyAllWindows -> back to field (119091-119133; same in confirm YES path 119318-119358). B in slot list destroys slot list + message (2 windows) back to System menu (119134-119143). Confirm: NO or B destroys only the confirm window, Window_Index=1 (slot list) (119359-119368). Confirm default = YES (Window_Option_Index_3 cleared, 119300).",
			"scroll": "none; 3 slots, wrap.",
			"windows": [
				{
					"group": "System",
					"index": 1,
					"rect_cells": {"w": 9, "h": 6, "x": 26, "y": 11},
					"role": "save slot list",
					"options": {"rom_text": "$2AA4B6", "count": 3},
					"text_origin_tiles": {"col": 27, "row": 12},
					"row_step_tiles": 2,
					"columns": [
						{"what": "slot digit", "col_offset": 0},
						{"what": "cursor slot tile $67", "col_offset": 2},
						{"what": "'LV' (only if slot used)", "col_offset": 4},
						{"what": "level, 2 digits", "col_offset": 6},
					],
					"cursor": {
						"x_px": 232,
						"y_px": 96,
						"cell": [29, 12],
						"step_px": 16,
						"axis": "y",
						"index_var": "Window_Option_Index_2",
						"count": 3,
						"wrap": True,
						"start": "Save_Slot",
						"raw_px": [360, 224],
					},
					"numbers": [
						{
							"field": "slot level",
							"abs_col": 33,
							"abs_rows": [12, 14, 16],
							"digits": 2,
							"align": "right",
							"pad": "space",
							"source": "SRAM slot header byte at +$811 (movep) read per slot $200200/$201600/$202A00",
							"routine": "Decimal_ThreeDigits d1=1 drawn from $FFFFE221 (last 2 of 3 digits)",
						},
					],
					"cites": [
						"WinGroup_System:140388@$69408 rect",
						"loc_2AA4B6:339353@$2AA4B6 slot strings '1 '/$67",
						"loc_594F2:119161@$594F2 'LV' at x+5,y+1/+3/+5",
						"loc_2AA4C4:339363@$2AA4C4 LV string",
						"loc_595EA:119220@$595EA level digits at abs (33,12/14/16)",
						"loc_595EA:119228@$595EA ThreeDigits d1=1, buffer+1",
						"Win_SaveSlots:119065@$59326 cursor $168,$E0",
						"Win_SaveSlots:119070@$59326 3 slots (d0=2)",
					],
					"basis": "code",
					"notes": "Used/empty test: header byte bmi/beq = empty (no LV, no number). Slot digit in the saved message is $9B+slot (DecimalVRAMOffset1 glyph set) (119106-119109).",
				},
				{
					"group": "System",
					"index": 6,
					"rect_cells": {"w": 25, "h": 4, "x": 7, "y": 21},
					"role": "system message window",
					"text_origin_tiles": {"col": 8, "row": 22},
					"row_step_tiles": 2,
					"messages": {
						"save_prompt": "Save in number- ?",
						"overwrite": "Previous Data / will be erased. OK?",
						"saved": "<n>-File has been saved.",
						"cannot_save": "Game cannot be / saved here.",
						"msg_speed": "Choose message speed.",
						"btl_speed": "Choose battle speed.",
						"buttons": "Choose button settings.",
						"buttons_done": "Button settings / has been changed.",
					},
					"cites": [
						"WinGroup_System:140403@$69430 rect",
						"Win_SaveSlots:119057@$59326 abs text pos 8,$16",
						"loc_2AA4C8:339369@$2AA4C8 Save in number",
						"loc_2AA4DC:339376@$2AA4DC Previous Data",
						"loc_2AA50C:339393@$2AA50C File has been saved",
						"loc_2AA522:339399@$2AA522 cannot be saved",
						"Win_SettingsMessage:119372@$59848 Win_SettingsMessage waits A/B/C then closes",
					],
					"basis": "code",
					"notes": "Strings starting with $FD: $FD = wait-for-button + redraw (clear) window d3, then continue; callers pre-set Joypad_Pressed so it clears immediately (119055-119056, LoadWindowTiles $FD handler loc_69EAE 141412-141454). $FC = skip 2 rows (second line at row 24). 'saved' and 'buttons_done' are drawn letter by letter (d4=0), the rest instantly (d4=1).",
				},
				{
					"group": "System",
					"index": 5,
					"rect_cells": {"w": 6, "h": 4, "x": 4, "y": 15},
					"role": "overwrite YES/NO",
					"options": {"rom_text": "$2AA500", "count": 2},
					"text_origin_tiles": {"col": 5, "row": 16},
					"row_step_tiles": 2,
					"cursor": {
						"x_px": 40,
						"y_px": 128,
						"cell": [5, 16],
						"step_px": 16,
						"axis": "y",
						"index_var": "Window_Option_Index_3",
						"count": 2,
						"wrap": True,
						"start": 0,
						"raw_px": [168, 256],
					},
					"cites": [
						"WinGroup_System:140400@$69428 rect",
						"loc_2AA500:339385@$2AA500 YES/NO string",
						"Win_SaveOverwriteConfirm:119301@$596D6 cursor $A8,$100",
					],
					"basis": "code",
				},
			],
		},
		"system.options": {
			"flow": "MESSAGE / BTL SPD: Win_MessageSpeed / Win_BattleSpeed (System 2/3) + message window 6. Left/Right moves the value live (the cursor index IS Message_Speed+1 / Battle_Speed+1 low byte). A/C destroys 3 windows (speed, message, System) -> back to field; B destroys 2 -> back to System menu but the value already changed is kept (119425-119458, 119492-119525). BUTTONS: Win_ButtonSettings (System 4); cursor starts at Button_Mappings_Index/2; A/C stores index*2, prints 'Button settings / has been changed.' letter by letter, waits A/B/C, destroys 3 windows -> field; B destroys 2 -> System menu (119567-119632). Defaults on new game: Message_Speed=2, Battle_Speed=2 (loc_44414 ps4.asm 88631-88632); Button_Mappings_Index cleared (87429).",
			"scroll": "none; speed rows wrap left/right (Win_UpdateCursorLeftRight 140919-140951), button rows wrap up/down.",
			"windows": [
				{
					"group": "System",
					"index": "2 (message speed) / 3 (battle speed)",
					"rect_cells": {"w": 18, "h": 3, "x": 11, "y": 16},
					"role": "speed selector (horizontal)",
					"options": {"rom_text": "$2AA53E", "count": 7},
					"text_origin_tiles": {"col": 12, "row": 17},
					"row_step_tiles": 1,
					"rows_text": ["FST 1 2 3 4 5 SLW", "    [ ] [ ] [ ] [ ] [ ]  ($67 slots under digits)"],
					"columns": [{"what": "digit 1..5 (row 0) and $67 slot (row 1)", "col_offsets": [4, 6, 8, 10, 12]}],
					"cursor": {
						"x_px": 128,
						"y_px": 144,
						"cell": [16, 18],
						"step_px": 16,
						"axis": "x",
						"index_var": "Message_Speed+1 / Battle_Speed+1",
						"count": 5,
						"wrap": True,
						"routine": "loc_69868 (x += index*16)",
						"raw_px": [256, 272],
					},
					"cites": [
						"WinGroup_System:140391@$69410 rect",
						"WinGroup_System:140394@$69418 rect battle",
						"loc_2AA53E:339407@$2AA53E string",
						"Win_MessageSpeed:119420@$59892 cursor $100,$110 msg",
						"Win_BattleSpeed:119487@$59992 cursor $100,$110 btl",
						"Win_MessageSpeed:119425 5 values (d0=4)",
						"loc_2AA55E:339415@$2AA55E prompt msg",
						"loc_2AA574:339421@$2AA574 prompt btl",
					],
					"basis": "code",
					"notes": "Second row is $FB (single row step) so the slots sit directly under the digits 1-5. Message speed meaning: LoadWindowTiles waits Message_Speed+1 frames per character (dbf) unless A/B/C/Start held (141076-141083), so index 0 (FST) = 1 frame/char, 4 = 5 frames/char (inferred from dbf count).",
				},
				{
					"group": "System",
					"index": 4,
					"rect_cells": {"w": 20, "h": 15, "x": 15, "y": 4},
					"role": "button mapping list",
					"header": "     A    B    C",
					"options": {"rom_text": "$2AA58A", "count": 6},
					"text_origin_tiles": {"col": 16, "row": 5},
					"row_step_tiles": 2,
					"columns": [
						{"what": "header row (A at +5, B at +10, C at +15)", "row_offset": 0},
						{"what": "cursor slot $67", "col_offset": 0, "first_row_offset": 2},
						{"what": "A,B,C function names", "col_offsets": [2, 8, 14]},
					],
					"labels_on_frame": [{"text": "BUTTONS", "abs_col": 22, "abs_row": 19, "note": "x+7, y+15 = bottom frame row"}],
					"cursor": {
						"x_px": 128,
						"y_px": 56,
						"cell": [16, 7],
						"step_px": 16,
						"axis": "y",
						"index_var": "Window_Option_Index_3",
						"count": 6,
						"wrap": True,
						"start": "Button_Mappings_Index/2",
						"raw_px": [256, 184],
					},
					"cites": [
						"WinGroup_System:140397@$69420 rect",
						"loc_2AA58A:339427@$2AA58A strings",
						"Win_ButtonSettings:119549@$59A92 BUTTONS label at x+7,y+$F",
						"loc_2AA618:339445@$2AA618 label string",
						"Win_ButtonSettings:119570@$59A92 cursor $100,$B8",
						"Win_ButtonSettings:119575 6 options (d0=5)",
						"loc_2AA638:339457@$2AA638 done msg",
					],
					"basis": "code",
				},
			],
		},
		"system.load_title": {
			"flow": "Title (not field; window group WinGroup_Other via LoadWindowGroup 139328-139343). If SRAM has saves: Other 3 'CONTINUE/START/ERASE DATA' (TitleRoutine_PickOption 87461-87512); else Other 4 'START' only (87514-87552). B on that menu opens Sound Test only if Game_Cleared_Flag==1 (87486-87493). CONTINUE/ERASE draw three slot windows Other 0..2; a glowing-block sprite (obj $358) marks the slot, x=$10+slot*$60 (87569-87586, 87606-87608), start slot = SRAM $200027 (last used). Selecting a slot whose valid bit is clear is ignored (87635-87640). B returns to the title option menu (87618-87633). ERASE: picking a slot opens Other 5 with '<n>:LV<lv> Are you sure / you want to erase?' (letter by letter) and YES/NO in Other 6, default NO (87799-87875); YES erases, NO/B back to slot pick (87886-87925).",
			"scroll": "slot pick is left/right (loc_44130, not read).",
			"windows": [
				{
					"group": "Other",
					"index": 3,
					"rect_cells": {"w": 13, "h": 6, "x": 13, "y": 10},
					"role": "title options",
					"options": {"rom_text": "$2A9EE0", "count": 3},
					"text_origin_tiles": {"col": 14, "row": 11},
					"row_step_tiles": 2,
					"cursor": {"x_px": 112, "y_px": 88, "cell": [14, 11], "step_px": 16, "axis": "y", "count": 3, "wrap": True, "raw_px": [240, 216]},
					"cites": [
						"WinGroup_Other:140754@$69798 rect",
						"WinTiles_ContStartEraseString:338762@$2A9EE0 strings",
						"TitleRoutine_PickOption:87476@$43354 cursor $F0,$D8",
					],
					"basis": "code",
				},
				{
					"group": "Other",
					"index": 4,
					"rect_cells": {"w": 13, "h": 2, "x": 13, "y": 12},
					"role": "title START only",
					"options": {"rom_text": "$2A9ED8", "count": 1},
					"text_origin_tiles": {"col": 14, "row": 13},
					"cursor": {"x_px": 112, "y_px": 104, "cell": [14, 13], "count": 1, "raw_px": [240, 232]},
					"cites": ["WinGroup_Other:140757@$697A0 rect", "TitleRoutine_PickOption:87530@$43354 cursor $F0,$E8"],
					"basis": "code",
				},
				{
					"group": "Other",
					"index": "0,1,2",
					"rect_cells": [{"w": 11, "h": 9, "x": 2, "y": 16}, {"w": 11, "h": 9, "x": 14, "y": 16}, {"w": 11, "h": 9, "x": 26, "y": 16}],
					"role": "title save slot blocks",
					"contents": [
						{
							"what": "slot number digit '1'/'2'/'3' (tile $A5/$A6/... = DecimalVRAMOffset2 glyph)",
							"col_offset_from_x": 2,
							"row_offset_from_y": 0,
							"note": "on the top frame row",
						},
						{"what": "'Chaz:LV' (USA; rev0 at x+2)", "col_offset_from_x": 1, "row_offset_from_y": 6},
						{"what": "level, 2 digits, Decimal_ThreeDigits d1=1 from $E221", "col_offset_from_x": 8, "row_offset_from_y": 6},
						{"what": "meseta, 7 digits right-aligned, Decimal_TenDigits d1=0 from $E223", "col_offset_from_x": 1, "row_offset_from_y": 8},
						{"what": "'M'", "col_offset_from_x": 9, "row_offset_from_y": 8},
						{
							"what": "party field sprites (5 max), positions table loc_43D0C ($18,$88),($28,$88),...,($58,$88) for slot 0",
							"note": "coordinate space not verified",
						},
						{"what": "'NO DATA' when slot invalid", "col_offset_from_x": 2, "row_offset_from_y": 4},
					],
					"cites": [
						"WinGroup_Other:140745@$69780 rects",
						"loc_43B18:87935@$43B18 slot digit $A5FE at x+2,y",
						"loc_43B18:87957@$43B18 level at x+8,y+6",
						"loc_43B18:87979@$43B18 Chaz:LV at x+1 (else branch)",
						"loc_43B18:87994@$43B18 meseta at x+1,y+8",
						"loc_43B18:88012@$43B18 M at x+9,y+8",
						"loc_43B18:88063@$43B18 NO DATA at x+2,y+4",
						"loc_2A9F04:338772@$2A9F04 strings",
						"loc_2A9F0E:338784@$2A9F0E NO DATA string",
					],
					"basis": "code",
					"notes": "Slot 1/2 drawn by loc_43D20/loc_43F28 with the same offsets (88075-88140 checked for slot 1). Note: Other group has an if revision=0/else at index 5 (140760-140766); USA index 5 = w20 h4 x6 y10, 6 = YES/NO w6 h4 x28 y9.",
				},
				{
					"group": "Other",
					"index": "5 (msg) / 6 (YES/NO)",
					"rect_cells": [{"w": 20, "h": 4, "x": 6, "y": 10}, {"w": 6, "h": 4, "x": 28, "y": 9}],
					"role": "erase confirm",
					"text_origin_tiles": {"col": 7, "row": 11},
					"options": {"rom_text": "$2AA126", "count": 2},
					"cursor": {"x_px": 232, "y_px": 80, "cell": [29, 10], "step_px": 16, "axis": "y", "count": 2, "start": 1, "raw_px": [360, 208]},
					"cites": [
						"WinGroup_Other:140764 USA rect 5",
						"WinGroup_Other:140768 rect 6",
						"Title_EraseOption:87803 message build",
						"Title_EraseOption:87871 cursor $168,$D0, start NO",
					],
					"basis": "code",
				},
			],
		},
		"shop.main": {
			"flow": "Talking to a counter NPC whose map+position is in loc_68394 sets $FFFFECD0 word = type<<8|index (type 0 inn, 1 weapon/armor/tool shop, 2 special) (loc_65D12 135292-135311, table 138691-138896; caller 118843) -> Interaction_ChkShop sets Game_Mode_Routine $18 (117784-117789); Interaction_DoShop forces type 1 (118011-118016). FieldRoutine_Shop creates Shop 0 (meseta) (135313-135319); Win_ShopMeseta then creates Shop 1 (portrait frame) and loads a 6x6-cell portrait mapping at cell (6,7) (135366-135394), then Shop 2 (message) (135395-135398). Win_ShopMessage prints the welcome via RunText (dialogue engine); type 1 then immediately opens Shop 3 BUY/SELL (135518-135521); type 0 (inn) waits for A/B/C then shows price and Shop 4 YES/NO (135482-135517); type 2 index $1D (Naura cake shop) waits 18 frames then opens the buy list directly (135522-135542), other type-2 (Bayamare gift store, Termi $021E) opens BUY/SELL. Welcome text: variant byte (hi byte of loc_68136[index]) 0 -> 'Welcome! This is / the <Weapons|Armor|Tool> store.', 1 -> 'Welcome to the <kind> store! / What do you need?'; kind = loc_68198[lo byte].",
			"scroll": "none",
			"windows": [
				{
					"group": "Shop",
					"index": 0,
					"rect_cells": {"w": 12, "h": 2, "x": 2, "y": 2},
					"role": "meseta",
					"text_origin_tiles": {"col": 3, "row": 3},
					"numbers": [
						{
							"field": "meseta",
							"col": 3,
							"row": 3,
							"digits": 7,
							"align": "right",
							"pad": "space",
							"routine": "Decimal_TenDigits d1=0 drawn from $FFFFE223 (last 7 of 10)",
						},
					],
					"static_text": [{"text": "MST", "col": 11, "row": 3}],
					"cites": [
						"WinGroup_Shop:140420@$69448 rect",
						"WinTiles_Meseta:338879@$2A9FF6 string '        MST'",
						"Win_ShopMeseta:135349@$65D8A TenDigits from $E223",
						"loc_659D4:135037 redraw after buy",
						"Win_ShopSellConfirm:134892@$656B8 redraw after sell, cap 9999999",
					],
					"basis": "code",
				},
				{
					"group": "Shop",
					"index": 1,
					"rect_cells": {"w": 5, "h": 5, "x": 6, "y": 7},
					"role": "shopkeeper portrait frame (6x6 cells incl. frame)",
					"notes": "Portrait art = ShopPortraitGroupsPtrs[type (2->1)][index] Nemesis -> VRAM tile $55C; mapping loc_2A2B36 6x6 cells at cell (6,7) (PlaneMapToRAM subtracts 1 from d1/d2=6, so 6x6).",
					"cites": [
						"WinGroup_Shop:140423@$69450 rect",
						"Win_ShopMeseta:135369@$65D8A portrait load",
						"Win_ShopMeseta:135387@$65D8A mapping pos d3=6,d4=7",
						"ShopPortraitGroupsPtrs:138135 portrait table",
					],
					"basis": "code",
				},
				{
					"group": "Shop",
					"index": 2,
					"rect_cells": {"w": 33, "h": 5, "x": 3, "y": 20},
					"role": "shop message (RunText dialogue engine, 32 chars/line USA, 2 lines then arrow)",
					"cites": ["WinGroup_Shop:140426@$69458 rect", "RunText:141665 RunText 32-char line limit (else branch)"],
					"basis": "code",
					"notes": "Numbers inside messages (inn price, sell price) use Decimal_FiveDigits d1=2 (DecimalVRAMOffset3 USA = $40.., i.e. the dialogue charset digits '0'=64 per script/charset.asm), with leading blanks stripped (135485-135498, 134832-134843).",
				},
				{
					"group": "Shop",
					"index": 3,
					"rect_cells": {"w": 7, "h": 4, "x": 5, "y": 14},
					"role": "BUY/SELL",
					"options": {"description": ["buy", "sell"]},
					"text_origin_tiles": {"col": 6, "row": 15},
					"row_step_tiles": 2,
					"cursor": {
						"x_px": 48,
						"y_px": 120,
						"cell": [6, 15],
						"step_px": 16,
						"axis": "y",
						"index_var": "Window_Option_Index_2",
						"count": 2,
						"wrap": True,
						"raw_px": [176, 248],
					},
					"cites": [
						"WinGroup_Shop:140429@$69460 rect",
						"loc_2AE1AE:343726@$2AE1AE strings (lower case, $FC)",
						"Win_ShopBuySell:134247@$64F62 cursor $B0,$F8",
					],
					"basis": "code",
					"notes": "USA strings are lower case 'buy'/'sell' separated by $FC (2 rows). B: farewell (loc_682A4[variant], e.g. 'Thank you very much. / Please stop by again.'), wait A/B/C, close all windows (134279-134311).",
				},
			],
		},
		"shop.buy": {
			"flow": "BUY -> Shop list window index 7+(6-count) (count = items in ShopInventories[index], max 6) (loc_658F6 134956-134969, 134265-134273). Moving the cursor prints the item description (InventoryDescriptions, instant) in the message window (loc_65BCC) and, for equipment (InventoryData+$A type 1..7, not item $8A), opens Shop window $35 'equip' listing party names with a mark beside those who can equip (loc_65BF2 135202-135290). A/C: message '<item>. / Is this what you want?' (variant 0) then Shop 5 YES/NO (134422-134437, loc_65A60). YES: 40 items -> 'can't carry' then 'Do you need anything else?'; money<price -> 'not enough money' then 'Will you buy something else?'; else item appended, meseta redrawn, 'Thank you very much. / Anything else?' and stay in list (134511-134534, 134970-135069). NO/B: 'No? Then, you'll / buy something else?' (134535-134560). B in list: close list (+equip window), 'Do you need anything else?', back to BUY/SELL; at the cake shop ($1D) farewell + DestroyAllWindows (134438-134473).",
			"scroll": "none: one page, max 6 items; up/down wrap.",
			"windows": [
				{
					"group": "Shop",
					"index": "7..12 (count 6..1)",
					"rect_cells": {"w": 19, "h": "12,10,8,6,4,2", "x": 14, "y": 6},
					"role": "buy list",
					"text_origin_tiles": {"col": 15, "row": 7},
					"row_step_tiles": 2,
					"visible_rows": "count (1..6)",
					"columns": [
						{"what": "cursor slot $67", "col_offset": 0},
						{"what": "item name (InventoryNames)", "col_offset": 2},
						{"what": "price", "col_offset": 13},
					],
					"numbers": [
						{
							"field": "price",
							"col": 28,
							"row": "7+2i",
							"digits": 5,
							"align": "right",
							"pad": "space",
							"source": "InventoryData+$16*(id-1)+$14",
							"routine": "Decimal_FiveDigits d1=0 from Win_Tile_Buffer (all 5)",
						},
					],
					"cursor": {
						"x_px": 120,
						"y_px": 56,
						"cell": [15, 7],
						"step_px": 16,
						"axis": "y",
						"index_var": "Window_Option_Index_3",
						"count": "count",
						"wrap": True,
						"raw_px": [248, 184],
					},
					"cites": [
						"WinGroup_Shop:140441@$69480 rects",
						"Win_ShopBuyList:134328@$65084 $67 at x+1",
						"Win_ShopBuyList:134341@$65084 names at x+3",
						"Win_ShopBuyList:134368@$65084 prices at x+$E",
						"Win_ShopBuyList:134388@$65084 FiveDigits d1=0",
						"Win_ShopBuyList:134395@$65084 cursor $F8,$B8",
						"loc_658F6:134966@$658F6 size variant 7+(6-n)",
						"ShopInventories:138240 inventories",
					],
					"basis": "code",
				},
				{
					"group": "Shop",
					"index": 53,
					"rect_cells": {"w": 8, "h": 11, "x": 4, "y": 7},
					"role": "who-can-equip panel (Win_Generic frame, filled by loc_65BF2)",
					"text_origin_tiles": {"col": 7, "row": 8},
					"row_step_tiles": 2,
					"columns": [{"what": "can-equip mark: tile $6E6 h-flipped ($CEE6), palette 2", "abs_col": 5}, {"what": "party member name", "abs_col": 7}],
					"labels_on_frame": [{"text": "equip", "abs_col": 5, "abs_row": 18, "note": "x+1, y+$B = bottom frame row"}],
					"cites": [
						"WinGroup_Shop:140579@$69618 rect",
						"loc_65BF2:135234@$65BF2 label at x+1,y+$B",
						"loc_2AE1BC:343734@$2AE1BC label string",
						"loc_65BF2:135247@$65BF2 names at x+3,y+1",
						"loc_65BF2:135273@$65BF2 mark col 5 rows 8+2i, bit charID of InventoryData+8",
					],
					"basis": "code",
					"notes": "Overlaps the portrait frame (Shop 1 at 6,7).",
				},
				{
					"group": "Shop",
					"index": 5,
					"rect_cells": {"w": 6, "h": 4, "x": 7, "y": 13},
					"role": "buy YES/NO",
					"options": {"rom_text": "$2AA126", "count": 2},
					"text_origin_tiles": {"col": 8, "row": 14},
					"row_step_tiles": 2,
					"cursor": {
						"x_px": 64,
						"y_px": 112,
						"cell": [8, 14],
						"step_px": 16,
						"axis": "y",
						"index_var": "Window_Option_Index_4",
						"count": 2,
						"start": 0,
						"raw_px": [192, 240],
					},
					"cites": ["WinGroup_Shop:140435@$69470 rect", "Win_ShopBuyConfirm:134492@$652A0 cursor $C0,$F0"],
					"basis": "code",
				},
			],
		},
		"shop.sell": {
			"flow": "SELL (loc_65AC2 135103-135190): empty inventory -> 'Excuse me,but / you are not carrying anything.', then 'Do you need anything else?', back to BUY/SELL. Else message 'What would you like to sell?' and sell list page 0. A/C on item: type 9 or price 0 -> 'I'm very sorry, but / I can't take that.' then the sell prompt again (134715-134752); else Shop 6 YES/NO with '<item>? / <price/2> meseta. / How about that?' (134800-134861). YES: remove item, ReorderInventory, add price/2 (cap 9,999,999), redraw meseta; if inventory now empty: farewell + close all; else reopen list from page 0 with 'Thank you very much. / Something else?' (134870-134933). NO/B: 'No? Then, would you / sell me something else?' and stay (134934-134953). B in list: close list pages, 'Do you need anything else?', back to BUY/SELL (134753-134777).",
			"scroll": "8 rows per page; page = 8 inventory slots; Right/Left (Joypad_Held, not Pressed) open the next page as a NEW window on top (pages cascade, each 1 cell further right) / destroy the top page; Up/Down wrap within the page (134647-134697). Pages: last = (n-1)>>3, last-page rows = ((n-1)&7)+1.",
			"windows": [
				{
					"group": "Shop",
					"index": "13..52 = 13 + 8*page + (7-lastRow on the last page)",
					"rect_cells": {"w": 13, "h": "16,14,..,2", "x": "18+page", "y": 2},
					"role": "sell list (inventory pages)",
					"text_origin_tiles": {"col": "x+1", "row": 3},
					"row_step_tiles": 2,
					"visible_rows": "8 (or remaining on last page)",
					"columns": [{"what": "cursor slot $67", "col_offset": 0}, {"what": "item name", "col_offset": 2}],
					"numbers": [],
					"page_indicators": [
						{"tiles": "$6E9 at col x-1 and $6E6 at col x, row 2 (top frame)", "when": "page>0"},
						{"tiles": "$6E6 h-flipped at col x+13 (top-right frame cell), row 2", "when": "more pages follow and page<5"},
					],
					"cursor": {
						"x_px": "152+8*page",
						"y_px": 24,
						"cell": ["19+page", 3],
						"step_px": 16,
						"axis": "y",
						"index_var": "Window_Option_Index_3",
						"wrap": True,
						"raw_px": ["280+8*page", 152],
					},
					"cites": [
						"WinGroup_Shop:140459@$694B0 rects",
						"Win_SellItemList:134576@$653B8 $67 rows",
						"Win_SellItemList:134586@$653B8 page markers",
						"Win_SellItemList:134616@$653B8 names at x+3",
						"Win_SellItemList:134641@$653B8 cursor page*8+$118,$98",
						"loc_65AC2:135136@$65AC2 page/size calc",
						"Win_SellItemList:134656 Right/Left held",
					],
					"basis": "code",
					"notes": "No prices in the list; the sell price (buy price/2, lsr #1) appears only in the confirm message (134829-134831).",
				},
				{
					"group": "Shop",
					"index": 6,
					"rect_cells": {"w": 6, "h": 4, "x": 7, "y": 13},
					"role": "sell YES/NO",
					"options": {"rom_text": "$2AA126", "count": 2},
					"text_origin_tiles": {"col": 8, "row": 14},
					"cursor": {
						"x_px": 64,
						"y_px": 112,
						"cell": [8, 14],
						"step_px": 16,
						"axis": "y",
						"index_var": "Window_Option_Index_4",
						"count": 2,
						"raw_px": [192, 240],
					},
					"cites": ["WinGroup_Shop:140438@$69478 rect", "Win_ShopSellConfirm:134796@$656B8 cursor $C0,$F0"],
					"basis": "code",
				},
			],
		},
		"inn.rest": {
			"flow": "Shop type 0 = inn (18 inns, loc_68112). Price = loc_68112[index].byte1 * party size (135408-135416). Welcome 'Welcome! / This is the inn.' then on A/B/C: '<price> meseta. / Would you care to stay?' (variant 1: 'Will you want to stay?') and Shop 4 YES/NO (135482-135517). YES: money<price -> 'Thank...,oh, no. / You don't have enough money!' (both variants use loc_2AC11A), close all (135713-135727); else 'Please have a relaxing stay.', 12 frames, RecoverStats (HP/TP to max, status cleared incl. dead, skill uses refilled, vehicles too) (135729-135776), fade out, music stop, subtract price, redraw meseta, 60 frames, fade in, 'Thank you very much. / Please come again.', wait, close all (135599-135710). NO/B: 'That's too bad. / Please come again.', wait, close all (135580-135598). Inn index 6 (Aiedo) can trigger Event_GirlsSneakingOut (135623-135642). No church/clinic service exists: 'church'/'clinic' appear only as map-object/NPC handlers for story locations (e.g. MapDataMan_KadaryChurchPeople 108339, MapDataMan_MeeseClinicKyra 109276) and the shop types are only 0 inn / 1 shop / 2 special (Win_ShopMessage 135403-135406). Revival is done by the inn (status cleared) or items/techs.",
			"scroll": "none",
			"inn_price_per_person": [5, 10, 20, 15, 15, 25, 50, 40, 45, 50, 80, 90, 100, 110, 120, 130, 140, 150],
			"inn_variant": [0, 0, 1, 0, 1, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 1, 0],
			"windows": [
				{
					"group": "Shop",
					"index": 4,
					"rect_cells": {"w": 6, "h": 4, "x": 6, "y": 14},
					"role": "inn YES/NO",
					"options": {"rom_text": "$2AA126", "count": 2},
					"text_origin_tiles": {"col": 7, "row": 15},
					"row_step_tiles": 2,
					"cursor": {
						"x_px": 56,
						"y_px": 120,
						"cell": [7, 15],
						"step_px": 16,
						"axis": "y",
						"index_var": "Window_Option_Index_2",
						"count": 2,
						"wrap": True,
						"raw_px": [184, 248],
					},
					"cites": [
						"WinGroup_Shop:140432@$69468 rect",
						"loc_2AA126:339031@$2AA126 YES/NO",
						"Win_RestConfirm:135561@$6603E cursor $B8,$F8",
						"loc_68112:138220@$68112 price table",
						"loc_2AC0DE:341675@$2AC0DE messages",
					],
					"basis": "code",
					"notes": "Meseta window and portrait/message windows are the same as shop.main (Shop 0..2).",
				},
			],
		},
		"chest": {
			"flow": "Opening a chest/box (or a scripted find) runs FieldRoutine_ItemFound (Game_Mode_Routine $24, group TreasureChest). Already-open chest: 'It is already open.' in window 0, wait A/B/C (136709-136733). Otherwise chest anim + window 0 shows line 1 '<Chest|Box> has been opened!' (only when Found_Item_Location==0) and on row 3: meseta finds '<found*?>00 meseta procured!' (money += found*100) or items '<name> is procured!' (136501-136578, 136654-136682); wait A/B/C, close (136702-136708). Inventory full (40): row 3 'Itempack is full!', any button, 'Discard one of / your items.', any button, then the swap UI loops until $FFFFECD0==$FF (136597-136653).",
			"swap_ui_flow": "Window 4 (inventory page 0) is drawn, then window 1 (the found item) takes focus with the cursor on it (Win_ChestItemList 136734-136751, Win_ChestFoundItem 136830-136837). Found item: A/C -> handle the found item (E3F8=$FFFF); B or Down -> focus to the inventory list page 0 (136851-136872). List: Up from row 0 (wraps to 7) or B -> back to the found item (136787-136807, 136825-136827); Right/Left (held) pages 0..4 as cascading windows 4..8 (136756-136786); A/C picks that item (E3F8=0) (136808-136823). Handling (loc_67ABA 137666-137727): list item with type 9 or price 0 -> 'This item may / become necessary.' then back to 'Discard one of...'; consumables (type 8) except Telepipe/Escapipe/Dynamite -> window 2 (DSC/USE for list item, RET/USE for found item); others -> window 3 YES/NO 'Are you sure you want / to discard it?' (list) or '... / to give up?' (found). USE on a single-target item with party>1 -> window 9+(5-n) 'TO?' char list; else applied at once (137134-137507). Confirm YES -> loc_67B96: found item: '<found> is discarded.' (chest closes); list item: '<item> discarded ' / '<found> is procured.' (item swapped), wait, end (137728-137843). NO/B -> back to 'Discard one of your items.'.",
			"scroll": "inventory list: 8 rows/page, always full (40 items) so all 5 pages have 8 rows; up/down wrap except Up-wrap leaves the list.",
			"windows": [
				{
					"group": "TreasureChest",
					"index": 0,
					"rect_cells": {"w": 25, "h": 4, "x": 7, "y": 21},
					"role": "chest message",
					"text_origin_tiles": {"col": 8, "row": 22},
					"row_step_tiles": 2,
					"messages": {
						"opened": "Chest has been opened! / Box has been opened!",
						"item": "<item> is procured! (row 24; row 22 when not from a chest)",
						"meseta": "<n>00 meseta procured! (row 24)",
						"full": "Itempack is full!",
						"discard_prompt": "Discard one of / your items.",
						"keep": "This item may / become necessary.",
						"confirm_discard": "Are you sure you want / to discard it?",
						"confirm_giveup": "Are you sure you want / to give up?",
						"given_up": "<found> is discarded.",
						"swapped": "<item> discarded / <found> is procured.",
						"used": "<item> is used!",
						"used_swap": "<found> procured / <item> is used!",
						"already_open": "It is already open.",
					},
					"numbers": [
						{
							"field": "chest meseta (hundreds)",
							"col": 8,
							"row": 24,
							"digits": "1-3 (Decimal_ThreeDigits d1=0, up to 2 leading blanks skipped, then literal '00')",
							"align": "left",
						},
					],
					"cites": [
						"WinGroup_TreasureChest:140627@$69650 rect",
						"FieldRoutine_ItemFound:136507@$66B10 line1 build",
						"FieldRoutine_ItemFound:136560@$66B10 meseta row y+3",
						"FieldRoutine_ItemFound:136576@$66B10 meseta*100",
						"loc_2AA70A:339562@$2AA70A strings",
						"loc_2AAACA:339971@$2AAACA 00 meseta",
					],
					"basis": "code",
				},
				{
					"group": "TreasureChest",
					"index": 1,
					"rect_cells": {"w": 13, "h": 2, "x": 20, "y": 2},
					"role": "found item (swap UI)",
					"text_origin_tiles": {"col": 21, "row": 3},
					"columns": [{"what": "cursor slot $67", "col_offset": 0}, {"what": "found item name", "col_offset": 2}],
					"cursor": {"x_px": 168, "y_px": 24, "cell": [21, 3], "index_var": "Window_Option_Index_2", "count": 1, "raw_px": [296, 152]},
					"cites": ["WinGroup_TreasureChest:140630@$69658 rect", "loc_679EA:137601@$679EA draw", "Win_ChestFoundItem:136834@$66FB2 cursor $128,$98"],
					"basis": "code",
				},
				{
					"group": "TreasureChest",
					"index": "4..8 (page 0..4)",
					"rect_cells": {"w": 13, "h": 16, "x": "20+page", "y": 4},
					"role": "inventory pages (swap UI)",
					"text_origin_tiles": {"col": "x+1", "row": 5},
					"row_step_tiles": 2,
					"visible_rows": 8,
					"columns": [{"what": "cursor slot $67", "col_offset": 0}, {"what": "item name", "col_offset": 2}],
					"page_indicators": [
						{"tiles": "$6E9 at col $13+page, $6E6 at col $14+page, row 4", "when": "page>0"},
						{"tiles": "$6E6 h-flipped at col $21+page (x+13), row 4", "when": "page<4"},
					],
					"cursor": {
						"x_px": "168+8*page",
						"y_px": 40,
						"cell": ["21+page", 5],
						"step_px": 16,
						"axis": "y",
						"index_var": "Window_Option_Index",
						"count": 8,
						"wrap": True,
						"raw_px": ["296+8*page", 168],
					},
					"cites": [
						"WinGroup_TreasureChest:140639@$69670 rects",
						"loc_6791A:137535@$6791A draw",
						"loc_6791A:137552@$6791A page markers",
						"Win_ChestItemList:136738@$66E66 cursor $128+8p,$A8",
					],
					"basis": "code",
				},
				{
					"group": "TreasureChest",
					"index": 2,
					"rect_cells": {"w": 6, "h": 4, "x": 6, "y": 2},
					"role": "discard/use decide",
					"options": {"rom_text": "$2AA81E", "count": 2},
					"options_found_item": {"rom_text": "$2AA82C", "count": 2},
					"text_origin_tiles": {"col": 7, "row": 3},
					"row_step_tiles": 2,
					"cursor": {
						"x_px": 56,
						"y_px": 24,
						"cell": [7, 3],
						"step_px": 16,
						"axis": "y",
						"index_var": "Window_Option_Index_4",
						"count": 2,
						"raw_px": [184, 152],
					},
					"cites": [
						"WinGroup_TreasureChest:140633@$69660 rect",
						"loc_2AA81E:339660@$2AA81E DSC/USE",
						"loc_2AA82C:339668@$2AA82C RET/USE",
						"Win_ChestItemDecide:136909@$67054 cursor $B8,$98",
					],
					"basis": "code",
					"notes": "B: 'Discard one of your items.' and close this window (136929-136936).",
				},
				{
					"group": "TreasureChest",
					"index": 3,
					"rect_cells": {"w": 6, "h": 4, "x": 7, "y": 4},
					"role": "discard YES/NO",
					"options": {"rom_text": "$2AA126", "count": 2},
					"text_origin_tiles": {"col": 8, "row": 5},
					"cursor": {
						"x_px": 64,
						"y_px": 40,
						"cell": [8, 5],
						"step_px": 16,
						"axis": "y",
						"index_var": "Window_Option_Index_3",
						"count": 2,
						"start": 1,
						"raw_px": [192, 168],
					},
					"cites": ["WinGroup_TreasureChest:140636@$69668 rect", "Win_ChestItemConfirm:136999@$67198 cursor $C0,$A8, default NO"],
					"basis": "code",
				},
				{
					"group": "TreasureChest",
					"index": "9..12 (party 5..2)",
					"rect_cells": {"w": 8, "h": "11,9,7,5", "x": 4, "y": 8},
					"role": "use target char list",
					"text_origin_tiles": {"col": 5, "row": 9},
					"row_step_tiles": 2,
					"columns": [{"what": "cursor slot $67", "col_offset": 0}, {"what": "name", "col_offset": 2}],
					"labels_on_frame": [{"text": "TO?", "abs_col": 6, "abs_row": "8+2n+1 (bottom frame row)"}],
					"cursor": {
						"x_px": 40,
						"y_px": 72,
						"cell": [5, 9],
						"step_px": 16,
						"axis": "y",
						"index_var": "Window_Option_Index_5",
						"count": "party size",
						"raw_px": [168, 200],
					},
					"cites": [
						"WinGroup_TreasureChest:140654@$69698 rects",
						"Win_ChestCharList:137063@$67276 TO? at x+2,y+2n+1",
						"Win_ChestCharList:137098@$67276 cursor $A8,$C8",
					],
					"basis": "code",
					"notes": "Also opens the party stats panel (TreasureChest 13+(5-n), drawn by Win_CharStatsOverview_Main = same layout as the field menu party panel). B closes both (137119-137128).",
				},
				{
					"group": "TreasureChest",
					"index": "13..17",
					"rect_cells": {"w": 11, "h": "25,20,15,10,5", "x": 26, "y": 1},
					"role": "party panel + item effect (Win_ChestMessage)",
					"cites": ["WinGroup_TreasureChest:140666@$696B8 rects", "Win_ChestMessage:137131@$673DC handler"],
					"basis": "code",
					"notes": "Effect text (e.g. 'HP has increased!') in window 0 at (8,22); per healed member a popup window TreasureChest 18+slot (x22, y 3/8/13/18/23, w4 h2) shows the HP gained: Decimal_FiveDigits d1=1 from $E222 (3 digits) at (23, y+1), palette bits $E000 (137456-137487).",
				},
				{
					"group": "TreasureChest",
					"index": "23..37",
					"role": "unknown (Win_Generic, x18..20 y13)",
					"cites": ["WinGroup_TreasureChest:140696 rects"],
					"basis": "rom_table",
					"notes": "No caller found in the routines read.",
				},
			],
		},
	},
	"name_entry": {
		"exists": False,
		"basis": "code",
		"evidence": [
			"GameModePtrs (ps4.asm 418-425) has only Sega, Title, LoadFieldMap, Field, LoadBattle, Battle, JmpToVInt_Prepare: no naming mode.",
			"Title_StartOption (87692-87701) goes straight to event $9F with no input screen.",
			"New-game init loc_44414 (88618+, ROM $44414) copies fixed names from CharNameData (USA 335405: Chaz, Alys, Hahn, Rune, Gryz, Rika, Demi, Wren, Raja, Kyra, Seth) into Character_Stats.",
			"No name-entry strings or letter grid found (grep for name/entry/naming in ps4.asm returned nothing relevant).",
		],
	},
}

OPEN_QUESTIONS = {
	"battle": [
		"Glyphs of tiles $6F8/$6F9/$6FA (assumed H,P,T), $7F3 (separator after HP/TP) and $6FF (skill-uses prefix) were not decoded from VRAM art; check the battle font art loaded at loc_7382 (loc_27D860 -> VRAM $6BC0... / loc_27DA70).",
		"Which palette colour indices the battle font uses (status colours assume colour 14 = shade, 15 = ink).",
		"Exact meaning of $FFFF4183 (digit set B vs A): set on technique/ability-effect damage and heal paths; whether heals always use set B was not traced end to end.",
		"Per-enemy map size (w,h bytes in loc_27F3BC records) not tabulated, so each enemy's top edge is unknown.",
		"Technique-specific screen flashes (palette objects $3-$2E, e.g. loc_35D06 cycles) and their durations were not enumerated; only critical-hit flashes are documented.",
		"Exact frame order of a full action (name window -> effect object -> damage boxes -> next actor) beyond the gating rules was not timed.",
		"Macro screen (Battle_OpenMacroLetters 5x17 window at row 4 col 4, detail 17x11 at row 9 col 10) is only partly covered.",
		"Vehicle battles use a different panel and window rows (e.g. $FFFF8616, $FFFF8514); only noted where seen.",
		"In-function ROM addresses are given as the containing label's entry address, not the exact instruction address.",
	],
	"dialogue": [
		"Portrait border: the 6x6 portrait map overwrites every cell of the portrait window frame, so any border must be drawn inside the 36-tile portrait art. Not visually confirmed (portrait art not decoded).",
		"Battle text: which renderer and palette indices battle messages use was not traced; loc_7634 sets line-2 E/F to $0600/$062E, which does not match the field's white-on-blue.",
		"Window_Render_Mode at the yes/no Window_Create/Window_Destroy is assumed 0 (1 step per frame). Nothing sets it right before, and the previous draw's andi #9 leaves bit0 clear, but a leftover bit1 from another caller was not ruled out.",
		"Glyphs at dialogue codes $38/$3D/$3E and window codes $25-$30/$35-$38/$56 (charset.asm shows them as mojibake) were not identified; $7F6/$7F7 (window font tiles 54/55) are the arrow.",
		"DecimalVRAMOffset2 ($A4..) and Offset3 ($40..) digit sets: which glyphs/callers use them was not checked (menus only).",
		"Menu-mode (Game_Mode_Routine=4) portrait slot byte ($FFFFEC9D) semantics were inferred from the code (x = 5+12*slot) and not checked against Win_TalkDialogue scripts.",
		"The DMA-and-VInt timing per animation step assumes VInt_Prepare waits exactly one frame; lag frames were not modelled.",
	],
	"chrome": [
		"In the attract crawl and the intro text, ParseText writes background index 14 into the 8x16 glyph tiles, and Pal_TitleScreen lines 1/2 index 14 = $0620. Not checked whether RunText2's tile path makes index 14 transparent there.",
		"Window close animation (Window_Destroy -> loc_6885A) looks like the reverse of the open (shrinking from the edges to the centre). Not traced step by step.",
		"Decimal_ThreeDigits d1 'VRAM offset index' (=1 for slot levels and the sound-test number) probably picks the alt digit glyphs (bytes $25-$2E) over the plain ones ($1B-$24). Not verified.",
		"Message_Speed value on the title screen (it sets the erase-prompt typing speed): loc_44414 sets it to 2 from SRAM init, but when that runs relative to PickOption was not traced.",
		"Game-over text name source: RAM pointer $FFFF4404 is assumed to point at the lead character's name string. Not traced.",
		"The title background reveal wipe (loc_4276A, 27 steps) is described only roughly: exact column order per frame not derived.",
		"Battle command/target cursors (Mappings_ComdCursor, BattleObj_EnemyTargetCursor at $36A08) not covered; left to the battle researcher.",
		"Sega screen: exact colours per cycling step (loc_411C0/loc_411C8 indexing runs backwards and clamps at 0) are summarised, not tabulated per frame.",
		"Window tiles $6D8-$6E6 and $6EB-$6FF (other icons and frame variants, e.g. $6F0-$6F2 with small marks and $6F4/$6F5 T-junctions) are included as pixels but their in-game use was not checked.",
	],
	"menus": [
		"wins.txt (scratchpad) is off by +1 for every Menu entry from $E1 on, and possibly in other groups after the second if revision=0/else at asm 140760-140766: re-parse wins.py honoring if/else before using any index >= $E1.",
		"Glyphs: what tiles $66/$69 (page-stack decoration on list top borders) and $77/$78/$79/$7A look like in the window font; and which glyph byte $80+n renders in the '<L>-MACRO' messages (LoadWindowTiles adds $C0 to bytes >= $80, so this is tile base+$140+n, not the A-H used in the letter list).",
		"Ryuka paging: Motavia has 16 candidate towns, which allows a 4th page ($66+15.. overlaps $75 Win_TechTeleportMsg) but only 3 x-variants exist; whether 16 visited towns is reachable was not checked.",
		"Which WinTiles_* result string the $76/$8D effect window shows per tech/skill/target (logic after asm 128828 / 130194) was not traced.",
		"Macro command types 1 and 5 assumed ATTACK and DEFEND (icon art loc_297938 not decoded).",
		"Exact meaning of Window_Render_Mode bits (0/1/2) used when windows are created/destroyed was not researched; it affects redraw, not layout.",
		"Generic windows $DD/$DE/$DF (5x5 at x=5/17/29, y=13) sit between Talk entries; no caller found in this pass.",
		"Battle_Speed meaning (what the 5 values change) not traced.",
		"Title slot-pick: left/right handler loc_44130 and the glowing-block sprite coordinate space (obj $358, x=$10+slot*$60, y=$80) not verified; party sprite positions loc_43D0C likewise.",
		"Shop message window text placement is done by RunText (dialogue engine); exact origin/line spacing inside Shop 2 belongs to the dialogue-window research.",
		"Sell list / chest list paging uses Joypad_Held for Right/Left: whether the Window_Create animation throttles repeat is not measured.",
		"Tiles $6E6/$6E9 (page arrows) and $6E6 h-flipped (can-equip mark) glyph art not decoded.",
		"Digit glyph sets: DecimalVRAMOffset1 ($9A..) vs 2 ($A4..) vs 3 ($40.., dialogue font) art not compared; the chest meseta mixes set 1 digits with literal wincharset '00'.",
		"TreasureChest windows 23..37 and Shop 'Win_Generic' handler text 'DUMMY' (loc_69826) appear unused.",
		"wins.txt parser bug: it emits both branches of `if revision=0` (Menu $E1 Win_MacroLabel appears twice, shifting all later Menu indices by +1 in wins.txt; Other index 5 too). USA Menu $E1 = w6 h2 x2 y3 (140063).",
		"Art of window-font tiles $66, $68, $69, $77, $78-$7A and the three digit glyph sets (DecimalVRAMOffset1/2/3) was not decoded; their meanings (page edge, arrow, '/', 'HP', 'TP') are inferred from use.",
		"Glyph $B2 printed three times as the age of Alys and Rune (age word 0 in loc_2A8E12) was not decoded; probably '???' or dashes.",
		"Palettes 0-3 used by the party panel status colours ($8000 paralyzed, $A000 dead, $C000 normal, $E000 poisoned) were not resolved to RGB here.",
		"Item USE on equipment/key items goes through loc_5C0B0 / loc_5C1E0 (special-use checks and their messages such as 'It's a waste to use it...'); those branches and which item maps to which string were not traced.",
		"Item and equip list paging read Right/Left from Joypad_Held, so a held direction can advance one page per handler pass; the effective repeat rate depends on how many frames Window_Create takes and was not measured.",
		"Telepipe on Motavia with all 16 town flags would need a 4th list page, but only 3 page window groups ($36-$44) exist and $36+15 = $45 is the message window; reachability not checked (same issue reported for the Ryuka list).",
	],
}

if __name__ == "__main__":
	sys.exit(main())
