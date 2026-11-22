"""Per field map: its map update list and map data manager list, read from the ROM, and its objects.

The map update list is the $FF-ended byte list right after the map's chunk pointers (`GameMode_LoadFieldMap`
stores its address in `Map_Update_Addr`; `RunMapUpdates` calls `MapUpdateJmpTbl` for each byte every field
frame). The header before it is walked the way the loader reads it. The map data manager list is the
$FFFF-ended word list after the palette pointer and the four footer flag bytes (`Map_Data_Manager_Addr`,
run once at load by `MapDataManager`), found the way `convert_maps.py` finds it: from psiv-dump's palette
pointer. Objects (type word, art tile, dialogue, facing, cell) are psiv-dump's.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import re
import struct
from pathlib import Path

from asm import ROOT, Asm

DUMP = Path.home() / "opencode/psiv-dump/out/handoff/maps"
EXTRAS = ROOT / "source-material/import/areas/meta/extras.json"
UNLISTED = ROOT / "source-material/import/areas/unlisted"
FIELD_MAP_PTRS = 0x100000
FACINGS = {0: "south", 4: "north", 8: "east", 12: "west"}


def snake(name: str) -> str:
	s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name)
	s = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", "_", s)
	s = re.sub(r"_+", "_", s.replace("-", "_")).strip("_")
	return s.lower()


def update_list(a: Asm, ptr: int) -> tuple[list[int], int, list[int]]:
	"""The map update bytes of the map at `ptr`, their ROM address and the layout sizes."""
	u16 = a.u16
	p = ptr + 2                        # Map_General_Var, music
	while not u16(p) & 0x8000:         # loc_519D2: Kosinski art entries (word, long)
		p += 6
	p += 2
	while True:                        # loc_51A1A: Nemesis art entries; $FFFE = to RAM
		if u16(p) == 0xFFFE:
			p += 8
			continue
		w = u16(p)
		p += 2
		if w & 0x8000:
			break
		p += 4
	while True:                        # loc_51A5C: Kosinski to RAM (word, long) until $FFFF
		w = u16(p)
		p += 2
		if w == 0xFFFF:
			break
		p += 4
	sizes = [a.u8(p + i) for i in range(4)]  # FG row, FG column, BG row, BG column sizes
	p += 4
	p += 2                             # loc_51AB2: walk flags
	for _ in range(2):                 # FG then BG camera step: word, 8 bytes when 0
		w = u16(p)
		p += 2
		if w == 0:
			p += 8
	while u16(p) != 0xFFFF:            # Map_LoadChunks: Kosinski chunk pointers
		p += 4
	p += 2
	start, out = p, []
	while a.u8(p) != 0xFF:
		out.append(a.u8(p))
		p += 1
	return out, start, sizes


def manager_list(a: Asm, rec: dict) -> list[int]:
	if rec.get("map_data_manager") is None or not rec.get("palette"):
		return []
	palette = struct.pack(">I", int(rec["palette"][1:], 16))
	pos = a.rom.find(palette, int(rec["rom_offset"][1:], 16))
	if pos < 0:
		return [rec["map_data_manager"]]
	pos += 8
	out = []
	while a.u16(pos) != 0xFFFF:
		out.append(a.u16(pos))
		pos += 2
	return out


def load(a: Asm) -> list[dict]:
	extras = json.loads(EXTRAS.read_text()) if EXTRAS.exists() else {}
	by_id = {int(v["map_id"][1:], 16): k for k, v in extras.items()}
	for f in sorted(UNLISTED.glob("*.json")) if UNLISTED.exists() else []:
		try:
			d = json.loads(f.read_text())
			if "map_id" in d:
				by_id.setdefault(int(str(d["map_id"]).lstrip("$"), 16), f.stem)
		except (ValueError, KeyError):
			pass
	out = []
	for mid, label in a.map_ids.items():
		ptr = a.u32(FIELD_MAP_PTRS + 4 * mid)
		rec_path = DUMP / f"map_{mid:03X}.json"
		rec = json.loads(rec_path.read_text()) if rec_path.exists() else {}
		entry = {"map_id": f"${mid:03X}", "map_label": label, "rom": f"${ptr:X}",
			"area": by_id.get(mid, snake(label[len("MapID_"):])), "listed": mid in by_id}
		if ptr < 0x100000:                 # FieldMapPtrs entries that point at the ROM header: no map
			entry["unused"] = True
			out.append(entry)
			continue
		ups, at, sizes = update_list(a, ptr)
		entry["general_var"] = a.u8(ptr)
		entry["layout_sizes"] = sizes
		entry["map_updates"] = ups
		entry["map_updates_rom"] = f"${at:X}"
		entry["data_managers"] = manager_list(a, rec)
		entry["palette"] = rec.get("palette")
		if rec.get("palette"):
			# Map_Palettes_Addr holds where in the map's data the palette pointer sits, not the pointer
			at = a.rom.find(struct.pack(">I", int(rec["palette"][1:], 16)), int(rec["rom_offset"][1:], 16))
			entry["palette_ptr_at"] = f"${at:X}" if at >= 0 else None
		entry["objects"] = [{"n": i, "type": f"${o['type_id']:X}", "art": f"${o['sub_id']:X}",
			"dialogue": o["tile_props"], "facing": FACINGS.get(o["facing"], o["facing"]),
			"cell": [o["x_tile"] // 2, o["y_tile"] // 2 + 1]} for i, o in enumerate(rec.get("objects", []))]
		out.append(entry)
	return out


if __name__ == "__main__":
	for m in load(Asm()):
		if not m.get("unused"):
			print(m["map_id"], m["area"], m["map_updates"], [f"${x:X}" for x in m["data_managers"]])
