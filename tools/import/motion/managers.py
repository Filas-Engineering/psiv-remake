"""The map data manager routines (`MapDataManagerJmpTbl`, run once at map load for each word of a map's
manager list) as data.

Each routine is played on the interpreter (`m68k.py`) once per map that lists it, with RAM set up as the
loader leaves it before `MapDataManager` runs (map id, general var, layout sizes, the map's objects in their
`Field_Obj_Secondary` slots), for every setting of the flags it tests (all of them up to 6 flags; past that
each flag alone and every prefix of the flags in id order, which is story order). The RAM it changes and the
calls it makes become effects, each with the flags under which it happens:

* `palette_set`: a colour written to the palette buffer (line, index, $0BGR);
* `chunk_set`: a chunk id written into the FG or BG layout (chunk column and row, 32 px each);
* `object_hide`, `object_set`: a map object's slot cleared, or a field of it written (type, facing, dialogue,
  art tile, x, y in pixels);
* `object_spawn`: an object placed in a free slot (`Field_LoadObject`);
* `layout_load`, `art_load`: Kosinski data decompressed over the FG or BG layout, art sent to VRAM;
* `camera_step`: the camera step counters (the BG's scroll per step of the leader, 16.16);
* `flag_set` / `flag_clear` / `flag_toggle`; `ram`: any other RAM by name.
"""
from __future__ import annotations

import itertools
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import m68k  # noqa: E402
from asm import Asm  # noqa: E402

TABLE = "MapDataManagerJmpTbl"
# RAM the constants file leaves unnamed: what the code that reads it does.
RAM_NOTES = {0xECF4: "sprite_order ($FFECF4: Field_UpdateObjects builds sprites with Field_LoadSprites, not 2)"}
FIELD_SHARED_PALETTE = 0x296300
OBJ_FIELDS = {0x00: "type", 0x06: "facing", 0x14: "dialogue", 0x16: "art", 0x30: "x", 0x34: "y"}


def context(a: Asm, mp: dict) -> dict:
	"""RAM writes that stand for the loader's state when MapDataManager runs: {address: (size, value)}."""
	r = a.ram
	ram = {r["Field_Map_Index"]: ("w", int(mp["map_id"][1:], 16)), r["Map_General_Var"]: ("b", mp.get("general_var", 0))}
	for name, v in zip(("Map_Row_Size_FG", "Map_Column_Size_FG", "Map_Row_Size_BG", "Map_Column_Size_BG"), mp.get("layout_sizes", [0] * 4)):
		ram[r[name]] = ("b", v)
	if mp.get("palette_ptr_at"):
		ram[r["Map_Palettes_Addr"]] = ("l", int(mp["palette_ptr_at"][1:], 16))
	if mp.get("palette"):
		# the palette buffer as the loader leaves it (lines 0, 1 and 3 from the map, line 2 shared, loc_53F14), so a
		# manager that copies a line shows the colors it copies
		src = int(mp["palette"][1:], 16)
		blob = a.rom[src : src + 64] + a.rom[FIELD_SHARED_PALETTE : FIELD_SHARED_PALETTE + 32] + a.rom[src + 64 : src + 96]
		for k in range(0, len(blob) - 1, 2):
			ram[r["Palette_Table_Buffer"] + k] = ("w", blob[k] << 8 | blob[k + 1])
	ram[r["Camera_X_Pos_BG"]] = ("w", 0x358)          # a camera somewhere; see bg_position
	ram[r["Camera_Y_Pos_BG"]] = ("w", 0x358)
	base = r["Field_Obj_Secondary"]
	for o in mp.get("objects", []):
		s = base + 0x40 * o["n"]
		ram[s] = ("w", int(o["type"][1:], 16))
		ram[s + 0x06] = ("w", {"south": 0, "north": 4, "east": 8, "west": 12}.get(o["facing"], 0))
		ram[s + 0x14] = ("b", o["dialogue"] & 0xFF)
		ram[s + 0x16] = ("w", int(o["art"][1:], 16))
		ram[s + 0x30] = ("w", o["cell"][0] * 16)
		ram[s + 0x34] = ("w", (o["cell"][1] - 1) * 16)
	return ram


def play(a: Asm, label: str, flags: set, ram: dict) -> tuple[list, list, list, bytes, bytes]:
	m = m68k.Machine(a, label, flags)
	for addr, (size, val) in ram.items():
		m.write(0xFF0000 | addr, size, val)
	before = bytes(m.ram)
	m.log, m.calls = [], []
	m.run(0)
	return m.log, m.calls, m.tested, before, bytes(m.ram)


def effects(a: Asm, mp: dict, before: bytes, after: bytes, calls: list) -> list[tuple]:
	"""What a run changed, as hashable effect tuples."""
	out = []
	names = {v: k for k, v in a.ram.items()}
	rows = mp.get("layout_sizes", [0] * 4)
	world = int(mp["map_id"][1:], 16) < 3
	seen = set()
	for o in range(0x10000):
		if before[o] == after[o] or o in seen:
			continue
		if 0xFB00 <= o < 0xFB80:
			w = o & ~1
			seen |= {w, w + 1}
			line, idx = (w - 0xFB00) // 32, (w - 0xFB00) % 32 // 2
			out.append(("palette_set", line, idx, f"${after[w] << 8 | after[w + 1]:04X}"))
		elif 0xA000 <= o < 0xC000:
			layer = "fg" if o < 0xB000 else "bg"
			off = o - (0xA000 if layer == "fg" else 0xB000)
			stride = 128 if world else (rows[0 if layer == "fg" else 2] + 1)
			out.append(("chunk_set", layer, off % stride, off // stride, f"${after[o]:02X}"))
		elif 0xC300 <= o < 0xD000:
			slot, field = (o - 0xC300) // 0x40, (o - 0xC300) % 0x40
			fbase = next((f for f in sorted(OBJ_FIELDS, reverse=True) if f <= field and field < f + 2), None)
			if fbase is not None and fbase != field and (o - 1) in seen:
				continue
			start = 0xC300 + 0x40 * slot + (fbase if fbase is not None else field)
			seen |= {start, start + 1}
			val = after[start] << 8 | after[start + 1]
			if fbase == 0 and val == 0:
				out.append(("object_hide", slot))
			elif fbase == 0 and before[start] << 8 | before[start + 1] == 0:
				out.append(("object_spawn", slot, f"${val & 0x7FFC:X}"))
			else:
				out.append(("object_set", slot, OBJ_FIELDS.get(fbase, f"+${field:02X}"),
					val if fbase in (0x30, 0x34) else f"${val:X}"))
		elif 0xEC50 <= o < 0xEC60:
			l = o & ~3
			seen |= set(range(l, l + 4))
			name = names.get(0xFF0000 & 0 | l, f"${l:04X}")
			out.append(("camera_step", names.get(l, f"${l:04X}"), int.from_bytes(after[l:l + 4], "big")))
		elif 0xF100 <= o < 0xF160:
			continue                                   # flag writes are reported from the calls
		elif 0xFE00 <= o < 0x10000 or 0xC000 <= o < 0xC300:
			continue                                   # the interpreter's stack; the party
		elif o in (a.ram["Camera_X_Pos_BG"], a.ram["Camera_X_Pos_BG"] + 1, a.ram["Camera_Y_Pos_BG"], a.ram["Camera_Y_Pos_BG"] + 1):
			w = o & ~1
			seen |= {w, w + 1}
			out.append(("bg_position", names.get(w), after[w] << 8 | after[w + 1]))
		elif o == a.ram["BG_Alternate_Color_Flag"]:
			out.append(("bg_alternate_colors", after[o]))
		elif o < 0x0400:
			out.append(("line_scroll_table", "RAM_Start ($FF0000): the per-line scroll table DMA'd to the VDP"))
		else:
			out.append(("ram", RAM_NOTES.get(o) or nearest(a, o), f"${after[o]:02X}"))
	for c in calls:
		if c[0].startswith("flag_"):
			out.append((c[0], c[2]))
		elif c[0] == "KosDecomp":
			dest = c[2] & 0xFFFF
			kind = "layout_load" if 0xA000 <= dest < 0xC000 else "kos_load"
			out.append((kind, "fg" if dest < 0xB000 else "bg", a_label(a, c[1])))
		elif c[0] in ("NemDecomp", "NemDecomp_ToRAM"):
			out.append(("art_load", a_label(a, c[1])))
		elif c[0] in ("QueueDMACommands",):
			out.append(("dma", f"${c[3]:X}"))
		elif c[0] == "io_write":
			out.append(("vdp_write", "VDP or Z80 bus"))
	merged, ranges = [], {}
	for e in set(out):
		if e[0] == "ram" and "+$" in e[1] and not e[1].startswith("sprite_order"):
			base, off = e[1].rsplit("+$", 1)
			ranges.setdefault(base, []).append((int(off, 16), e[2]))
		else:
			merged.append(e)
	for base, items in ranges.items():
		items.sort()
		merged.append(("ram_range", base, f"+${items[0][0]:X}..+${items[-1][0]:X}", len(items), tuple(sorted({v for _, v in items}))))
	return sorted(set(merged), key=str)


def nearest(a: Asm, o: int) -> str:
	"""A RAM byte by the nearest named address at or below it (`Name+$N`)."""
	best = max(((v, k) for k, v in a.ram.items() if v <= o and v >= 0x1000), default=None)
	if best is None:
		return f"$FF{o:04X}"
	return best[1] if best[0] == o else f"{best[1]}+${o - best[0]:X}"


def a_label(a: Asm, addr: int) -> str:
	addr &= 0xFFFFFF
	return f"loc_{addr:X}" if addr < 0x400000 else f"$FF{addr & 0xFFFF:04X}"


def flag_settings(names: list[str], order: dict) -> list[set]:
	if len(names) <= 6:
		return [{f for i, f in enumerate(names) if k >> i & 1} for k in range(1 << len(names))]
	story = sorted(names, key=lambda f: order.get(f, 999))
	out = [set()] + [{f} for f in names] + [set(story[:i]) for i in range(2, len(story) + 1)]
	return out


def fit(effect_sets: list[tuple[set, set]], effect: tuple, names: list[str]) -> dict:
	"""The plainest condition under which an effect happens: always, one flag required and/or one blocked,
	or the list of settings it happens under."""
	hits = [held for held, effs in effect_sets if effect in effs]
	if len(hits) == len(effect_sets):
		return {}
	for need in [None] + names:
		for block in [None] + names:
			if need == block and need is not None:
				continue
			if all((effect in effs) == ((need is None or need in held) and (block is None or block not in held))
					for held, effs in effect_sets):
				out = {}
				if need:
					out["require_flag"] = need
				if block:
					out["block_flag"] = block
				return out
	return {"when_flags": [sorted(h) for h in hits]}


def decode_routine(a: Asm, index: int, label: str, mp: dict, order: dict) -> dict:
	ram = context(a, mp)
	_, _, tested, _, _ = play(a, label, set(), ram)
	names = []
	for _, f in tested:
		if f not in names:
			names.append(f)
	runs = []
	for _ in range(3):                                # flags met only on some paths
		runs = []
		for held in flag_settings(names, order):
			_, calls, more, before, after = play(a, label, held, ram)
			runs.append((held, set(effects(a, mp, before, after, calls))))
			for _, f in more:
				if f not in names:
					names.append(f)
		if len(flag_settings(names, order)) == len(runs):
			break
	all_effects = sorted(set().union(*(e for _, e in runs)), key=str)
	out = {"flags_tested": names, "settings_played": len(runs),
		"effects": [effect_dict(e) | fit(runs, e, names) for e in all_effects]}
	if any(e[0] == "bg_position" for e in all_effects):
		out["camera_lines"] = [l.strip() for l in m68k.Body(a, label).code if "Camera_" in l]
	return out


def effect_dict(e: tuple) -> dict:
	k = e[0]
	if k == "palette_set":
		return {"kind": k, "slot": [e[1], e[2]], "color": e[3]}
	if k == "chunk_set":
		return {"kind": k, "layer": e[1], "chunk_cell": [e[2], e[3]], "cells": [e[2] * 2, e[3] * 2], "chunk": e[4]}
	if k == "object_hide":
		return {"kind": k, "object": e[1]}
	if k == "object_spawn":
		return {"kind": k, "slot": e[1], "type": e[2]}
	if k == "object_set":
		return {"kind": k, "object": e[1], "field": e[2], "value": e[3]}
	if k == "bg_position":
		return {"kind": k, "camera": e[1], "value_from_358": e[2],
			"note": "the BG camera at load, set from where it stands: played with it at $358 (the routine's lines say how)"}
	if k == "bg_alternate_colors":
		return {"kind": k, "value": e[1], "note": "Plane B tiles use palette line 0 and low priority (chunks reloaded)"}
	if k == "camera_step":
		return {"kind": k, "counter": e[1], "value": e[2], "pixels_per_pixel": round(e[2] / 65536, 4)}
	if k in ("layout_load", "kos_load"):
		return {"kind": k, "layer": e[1], "source": e[2]}
	if k == "line_scroll_table":
		return {"kind": k, "note": e[1]}
	if k == "ram_range":
		return {"kind": k, "name": e[1], "offsets": e[2], "bytes": e[3], "values": list(e[4])}
	if k in ("art_load", "dma", "vdp_write"):
		return {"kind": k, "source": e[1]}
	if k.startswith("flag_"):
		return {"kind": k, "flag": e[1]}
	return {"kind": k, "name": e[1], "value": e[2]}


def decode(a: Asm, maps: list[dict]) -> list[dict]:
	names = a.jump_table(TABLE)
	m68k.setup(a, set(names) | set(a.jump_table("MapUpdateJmpTbl")))
	order = {n: v for n, v in a.constants.items() if n.startswith(("EventFlag_", "TempEveFlag_", "ChestFlag_"))}
	users: dict[int, list[dict]] = {}
	for mp in maps:
		for i in mp.get("data_managers", []):
			users.setdefault(i, []).append(mp)
	out = []
	for i, label in enumerate(names):
		entry = {"index": i, "hex": f"${i:02X}", "label": label, "line": a.label_line(label) if label in a.labels else None,
			"maps": [mp["area"] for mp in users.get(i, [])], "shared_with": [j for j, l in enumerate(names) if l == label and j != i]}
		if label == "GetMapLayoutOffset":
			entry["kind"] = "unused_slot"
			out.append(entry)
			continue
		per_map = {}
		for mp in users.get(i, []) or [{"map_id": "$000", "area": None, "objects": []}]:
			try:
				per_map[mp["area"]] = decode_routine(a, i, label, mp, order)
			except (m68k.Unsupported, KeyError, IndexError, ZeroDivisionError) as e:
				per_map[mp["area"]] = {"error": str(e)}
		# one entry when every map gives the same result
		distinct = {repr(v) for v in per_map.values()}
		if len(distinct) == 1:
			entry.update(next(iter(per_map.values())))
		else:
			entry["per_map"] = per_map
		entry["kind"] = summarize(entry)
		out.append(entry)
	return out


def summarize(entry: dict) -> str:
	effs = entry.get("effects") or [e for v in entry.get("per_map", {}).values() for e in v.get("effects", [])]
	if entry.get("error") or (not effs and any("error" in v for v in entry.get("per_map", {}).values())):
		return "unsupported"
	kinds = sorted({e["kind"] for e in effs})
	return "+".join(kinds) if kinds else "none"


if __name__ == "__main__":
	import json
	import maps as mapmod
	A = Asm()
	for e in decode(A, mapmod.load(A)):
		print(json.dumps(e)[:400])
