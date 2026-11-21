#!/usr/bin/env python3
"""Convert the Phantasy Star IV (USA) field maps dumped by psiv-dump into area files.

Reads the dump's per-map JSON (out/handoff/maps), the dump's shop list, and the
community disassembly's constants for names. The dump's layout and chunk JSON
keeps only part of each stream, so the walk layer is decoded again from the ROM
with the dump's own decoders (map_parse, map_chunks, lzvar). See MAPS.md.

	python3 -I tools/import/convert_maps.py --dump ~/opencode/psiv-dump --disasm PATH/ps4disasm
"""
from __future__ import annotations

import argparse
import json
import os
import re
import struct
import sys
from collections import Counter, deque
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools" / "maps"))

from mapkit.areajson import dumps  # noqa: E402

# ROM addresses named by the disassembly's labels (loc_<address>).
MOTAVIA_BG_BANDS = 0x10BE02  # loc_10BE02: 16 pointers to uncompressed 128x8 chunk bands
DEZOLIS_BG_BANDS = 0x1175C4  # loc_1175C4
ENEMY_FORMATION_INDEXES = 0x8050  # Battle_EnemyFormationIndexes: one group per map
FORMATION_GROUPS = 0x2836EC  # Battle_FormationIndexes (retail build): 32 formation words per group
MOTAVIA_GROUP_GRID = 0x28501C  # Battle_MotaFormationGroupIndexes: 64 per row, one per 64x64 px
DEZOLIS_GROUP_GRID = 0x2853CC  # Battle_DezoFormationGroupIndexes
SHOP_LOCATIONS = 0x68394  # loc_68394: map, keeper x px, keeper y px, type<<8 | index
INN_PRICES = 0x68112  # loc_68112: per inn, message variant then price per party member
ITEM_NAMES = 0x2AAFB4  # item names, then technique and skill names
ITEM_COUNT = 160

# Window font codes the name tables use (general/tables/wincharset.asm in the disassembly).
WINDOW_CHARSET = {0x00: " ", 0x31: "-", 0x32: "!", 0x33: "?", 0x34: ":", 0x53: ".", 0x54: "'", 0x55: ","}
WINDOW_CHARSET.update({0x01 + i: chr(ord("A") + i) for i in range(26)})
WINDOW_CHARSET.update({0x39 + i: chr(ord("a") + i) for i in range(26)})
WINDOW_CHARSET.update({0x1B + i: str(i) for i in range(10)})

WORLD_MAPS = {0: "motavia", 1: "dezolis"}
# Spaceship travel between the planets is an event in the original. Each spaceport becomes a port on the
# ship's boarding cell, landing travellers two cells below it.
SPACEPORTS = {"MotaSpaceport": (30, 19), "DezoSpaceport": (30, 19)}
FIELD_MAPS = {0, 1, 2}  # Motavia, Dezolis, Rykros
FIRST_CONSUMABLE = 0x7D  # ItemID_Monomate; ids below are weapons and armor

# Collision code (GetChunkAndCollision): bit 14 of the four nametable words of a 16 px cell.
CODE_MAP_CHANGE = 1
CODE_WATER = 9
SOLID_CODES = {8, 9, 0xA, 0xB, 0xC}  # TileCollNormalPtrs entries that return "blocked" on foot

# Facing words (facing_dir): 0 down, 4 up, 8 right, $C left.
FACINGS = {0: "south", 4: "north", 8: "east", 0xC: "west"}

# XYRangeJmpTbl: width and height in 16 px cells from the trigger's corner.
RANGE_BOXES = {3: (1, 1), 1: (4, 4), 2: (2, 2), 9: (2, 1), 0xA: (1, 6), 0xB: (4, 2), 0xC: (1, 2), 0xD: (6, 1), 0xE: (4, 1)}


def feet(x16: int, y16: int) -> tuple[int, int]:
	"""The cell under the leader's feet for a position in 16 px units: collision reads curr_y + $10."""
	return x16, y16 + 1


def snake(name: str) -> str:
	s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name)
	s = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", "_", s)
	s = re.sub(r"_+", "_", s.replace("-", "_")).strip("_")
	return s.lower()


def words(name: str) -> str:
	return " ".join(part.capitalize() if not part[:1].isdigit() else part for part in snake(name).split("_"))


def read_constants(path: Path, prefix: str) -> dict[int, str]:
	"""Ids of `<prefix>_X = id(...)` lines, counted from the block's idstart and checked against the comment."""
	out: dict[int, str] = {}
	idstart = 0
	current = None
	for line in path.read_text(errors="replace").splitlines():
		m = re.match(r"^idstart\s*:=\s*(\$?[0-9A-Fa-f]+)", line)
		if m:
			v = m.group(1)
			idstart = int(v[1:], 16) if v.startswith("$") else int(v)
			current = None
			continue
		m = re.match(rf"^({prefix}_\w+)\s*=\s*id\(\w+\)\s*;\s*(\$?[0-9A-Fa-f]+)?", line)
		if not m:
			continue
		current = idstart if current is None else current + 1
		if m.group(2):
			v = m.group(2)
			stated = int(v[1:], 16) if v.startswith("$") else int(v)
			if stated != current:
				raise SystemExit(f"{path}: {m.group(1)} is {stated:#x} but counts as {current:#x}")
		out[current] = m.group(1)[len(prefix) + 1 :]
	return out


class Ids:
	"""Names in the remake's battle data for the original's item and formation ids.

	Default scheme: an item or equipment id is the snake_case of its ItemID_* name in the
	disassembly (item_<hex> without one); ids from $7D up are items, below are equipment.
	With `--core`, an item whose in-game name (the ROM's item name table) matches the `name`
	of an entry in that directory's items.json or equipment.json, ignoring case and
	punctuation, takes that entry's id and kind. A formation is `formation_<nnn>` (three digits), n the global
	formation number (bank * 128 + slot, the order of psiv-dump's formations.json banks).
	"""

	def __init__(self, item_names: dict[int, str], rom_names: dict[int, str], core: Path | None):
		self.item_names = item_names
		self.by_name: dict[int, tuple[str, str]] = {}
		if core:
			known: dict[str, tuple[str, str]] = {}
			for kind in ("items", "equipment"):
				path = core / f"{kind}.json"
				if path.is_file():
					for entry in json.loads(path.read_text()).get(kind, []):
						known.setdefault(norm(entry.get("name", "")), (kind, entry["id"]))
			self.by_name = {i: known[norm(n)] for i, n in rom_names.items() if norm(n) in known}

	def item(self, item_id: int) -> tuple[str, str]:
		if item_id in self.by_name:
			return self.by_name[item_id]
		kind = "items" if item_id >= FIRST_CONSUMABLE else "equipment"
		name = self.item_names.get(item_id)
		return kind, snake(name) if name else f"item_{item_id:02x}"

	def encounter(self, formation: int) -> str:
		return f"formation_{formation:03d}"


def norm(name: str) -> str:
	return re.sub(r"[^a-z0-9]", "", name.lower())


class Rom:
	def __init__(self, dump: Path, rom_path: Path | None):
		sys.path.insert(0, str(dump))
		from lzvar import kosinski_psiv  # noqa: PLC0415
		from map_chunks import load_chunk_table  # noqa: PLC0415
		from map_parse import map_ptr, parse_map  # noqa: PLC0415
		from ps4_paths import load_rom  # noqa: PLC0415

		self.data = load_rom(rom_path)
		self.kosinski = lambda addr: kosinski_psiv(self.data, addr)[0]
		self.load_chunk_table = load_chunk_table
		self.parse_map = parse_map
		self.map_ptr = map_ptr

	def u16(self, off: int) -> int:
		return struct.unpack(">H", self.data[off : off + 2])[0]

	def u32(self, off: int) -> int:
		return struct.unpack(">I", self.data[off : off + 4])[0]

	def is_map(self, map_id: int) -> bool:
		try:
			self.map_ptr(self.data, map_id)
		except ValueError:
			return False
		return True

	def walk_codes(self, map_id: int) -> list[list[int]]:
		"""Collision code of every 16 px cell of the layer the party walks on, as GetChunkAndCollision reads it."""
		pm = self.parse_map(self.data, map_id)
		table = self.load_chunk_table(self.data, map_id)
		bg = bool(pm.camera_flags.get("bg_walk_layer", 0))
		if map_id in WORLD_MAPS:
			bands = MOTAVIA_BG_BANDS if map_id == 0 else DEZOLIS_BG_BANDS
			layout = b"".join(self.data[self.u32(bands + 4 * i) : self.u32(bands + 4 * i) + 1024] for i in range(16))
			stride, rows = 128, 128
		else:
			addr = pm.layout_bg_rom if bg else pm.layout_fg_rom
			layout = self.kosinski(addr)
			# The game takes the row stride from the other plane's size; they match on every retail map.
			stride = (pm.row_fg if bg else pm.row_bg) + 1
			rows = (pm.col_bg if bg else pm.col_fg) + 1
		grid = []
		for y in range(rows * 2):
			row = []
			for x in range(stride * 2):
				i = (y >> 1) * stride + (x >> 1)
				if i >= len(layout):
					row.append(8)
					continue
				base = layout[i] * 32 + (4 if x & 1 else 0) + (16 if y & 1 else 0)
				code = 0
				for bit, off in ((1, 0), (2, 2), (4, 8), (8, 10)):
					if base + off < len(table) and table[base + off] & 0x40:
						code |= bit
				row.append(code)
			grid.append(row)
		return grid

	def formation_groups(self) -> list[list[int]]:
		raw = self.kosinski(FORMATION_GROUPS)
		return [list(struct.unpack(">32H", raw[i : i + 64])) for i in range(0, len(raw) - 63, 64)]

	def map_groups(self) -> bytes:
		return self.data[ENEMY_FORMATION_INDEXES : ENEMY_FORMATION_INDEXES + 0x1A1]

	def group_grid(self, map_id: int) -> bytes:
		return self.kosinski(MOTAVIA_GROUP_GRID if map_id == 0 else DEZOLIS_GROUP_GRID)

	def shop_locations(self) -> list[tuple[int, int, int, int]]:
		out = []
		pos = SHOP_LOCATIONS
		while self.u16(pos) != 0xFFFF:
			out.append((self.u16(pos), self.u16(pos + 2), self.u16(pos + 4), self.u16(pos + 6)))
			pos += 8
		return out

	def inn_price(self, index: int) -> int:
		return self.data[INN_PRICES + index * 2 + 1]

	def item_names(self) -> dict[int, str]:
		"""The in-game item names, ended by $FE or $FF, in the window font; the first is item 1."""
		names = {}
		pos = ITEM_NAMES
		for item_id in range(1, ITEM_COUNT + 1):
			end = pos
			while self.data[end] not in (0xFE, 0xFF):
				end += 1
			names[item_id] = "".join(WINDOW_CHARSET.get(b, "?") for b in self.data[pos:end]).strip()
			pos = end + 1
		return names


def cells_in_range(kind: int, x: int, y: int, width: int, height: int) -> list[tuple[int, int]]:
	"""Leader feet cells inside a trigger of XYRangeJmpTbl shape `kind` set at (x, y) in 16 px units."""
	fx, fy = feet(x, y)
	if kind in RANGE_BOXES:
		w, h = RANGE_BOXES[kind]
		box = [(cx, cy) for cy in range(fy, fy + h) for cx in range(fx, fx + w)]
	elif kind == 4:  # player x <= X
		box = [(cx, cy) for cy in range(height) for cx in range(0, fx + 1)]
	elif kind == 5:  # player x >= X
		box = [(cx, cy) for cy in range(height) for cx in range(fx, width)]
	elif kind == 6:  # player y <= Y
		box = [(cx, cy) for cy in range(0, fy + 1) for cx in range(width)]
	elif kind == 7:  # player y >= Y
		box = [(cx, cy) for cy in range(fy, height) for cx in range(width)]
	elif kind == 8:  # player x <= X and $2A0 < player y <= Y
		box = [(cx, cy) for cy in range(0x2A0 // 16 + 2, fy + 1) for cx in range(0, fx + 1)]
	else:
		box = []
	return [(cx, cy) for cx, cy in box if 0 <= cx < width and 0 <= cy < height]


class Area:
	def __init__(self, map_id: int, area_id: str, name: str, codes: list[list[int]], record: dict):
		self.map_id = map_id
		self.id = area_id
		self.name = name
		self.codes = codes
		self.record = record
		self.height = len(codes)
		self.width = len(codes[0]) if codes else 0
		self.rows = [
			["~" if c == CODE_WATER else "#" if c in SOLID_CODES else "." for c in row] for row in codes
		]
		self.markers: dict[str, tuple[int, int]] = {}
		self.door_exits: list[dict] = []  # Map_Transition_Data_2: code-1 cells
		self.edge_exits: list[dict] = []  # Map_Transition_Data_1: candidate cells, kept where reached
		self.exits: list[dict] = []
		self.chests: list[dict] = []
		self.shops: list[dict] = []
		self.rests: list[dict] = []
		self.zones: list[dict] = []
		self.ports: list[dict] = []
		self.port_markers: dict[str, tuple[int, int]] = {}
		self.kind = "field" if map_id in FIELD_MAPS else "dungeon" if record["random_battles"] else "town"
		self.region: str | None = None
		self.arrival: str | None = None

	def floor(self, c: tuple[int, int]) -> bool:
		x, y = c
		return 0 <= x < self.width and 0 <= y < self.height and self.rows[y][x] == "."

	def solids(self) -> set[tuple[int, int]]:
		return {tuple(o["at"]) for o in self.chests + self.shops + self.rests + self.ports if "at" in o}


def marker_name(c: tuple[int, int]) -> str:
	return f"spawn_{c[0]}_{c[1]}"


def rectangles(cells: dict[tuple[int, int], int]) -> list[tuple[int, int, int, int, int]]:
	"""Merge a grid of values into rectangles (x0, y0, x1, y1, value): runs along x, then equal runs down."""
	if not cells:
		return []
	ys = sorted({y for _, y in cells})
	runs_by_row: dict[int, list[tuple[int, int, int]]] = {}
	for y in ys:
		xs = sorted(x for x, yy in cells if yy == y)
		runs = []
		start = prev = xs[0]
		value = cells[(xs[0], y)]
		for x in xs[1:]:
			if x == prev + 1 and cells[(x, y)] == value:
				prev = x
				continue
			runs.append((start, prev, value))
			start = prev = x
			value = cells[(x, y)]
		runs.append((start, prev, value))
		runs_by_row[y] = runs
	open_rects: dict[tuple[int, int, int], list[int]] = {}
	done = []
	for y in ys:
		next_open = {}
		for run in runs_by_row[y]:
			rect = open_rects.pop(run, None)
			if rect is not None and rect[1] == y - 1:
				rect[1] = y
				next_open[run] = rect
			else:
				if rect is not None:
					done.append((run, rect))
				next_open[run] = [y, y]
		for run, rect in open_rects.items():
			done.append((run, rect))
		open_rects = next_open
	for run, rect in open_rects.items():
		done.append((run, rect))
	return sorted((x0, r[0], x1, r[1], v) for (x0, x1, v), r in done)


def main() -> int:
	ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
	ap.add_argument("--dump", type=Path, required=True, help="psiv-dump checkout (its Python decoders and out/handoff)")
	ap.add_argument("--disasm", type=Path, required=True, help="community disassembly (ps4disasm) for names")
	ap.add_argument("--rom", type=Path, default=None, help="USA ROM; default: the dump's lookup (PSIV_ROM or PSIV Recomp)")
	ap.add_argument("-o", "--out", type=Path, default=REPO / "source-material" / "import" / "areas")
	ap.add_argument("--scratch", type=Path, default=None, help="also build DIR: a copy of --game-data with these areas added, for game_cli --check")
	ap.add_argument("--game-data", type=Path, default=REPO / "game" / "data", help="data directory --scratch starts from")
	ap.add_argument("--core", type=Path, default=None, help="converted battle data: item ids by name, and --scratch's core_data")
	args = ap.parse_args()

	handoff = args.dump / "out" / "handoff"
	constants = args.disasm / "ps4.constants.asm"
	map_names = read_constants(constants, "MapID")
	item_names = read_constants(constants, "ItemID")
	music_names = read_constants(constants, "MusicID")
	rom = Rom(args.dump, args.rom)
	ids = Ids(item_names, rom.item_names(), args.core)
	shops_json = json.loads((handoff / "shops.json").read_text())
	inventories = {s["shop_index"]: [i["id"] for i in s["items"]] for s in shops_json["shops"]}

	index = json.loads((handoff / "maps" / "index.json").read_text())
	areas: dict[int, Area] = {}
	skipped: list[str] = []
	taken: set[str] = set()
	for entry in index["maps"]:
		map_id = entry["id"]
		name = map_names.get(map_id)
		if name is None or not rom.is_map(map_id):
			skipped.append(f"{map_id:#05x} {name or '?'}: no map in the pointer table (ErrorTrap)")
			continue
		record = json.loads((handoff / "maps" / entry["file"]).read_text())
		if record["id"] != map_id:
			raise SystemExit(f"{entry['file']} holds map {record['id']}, expected {map_id}")
		area_id = snake(name)
		if area_id in taken:
			raise SystemExit(f"area id {area_id} derived twice")
		taken.add(area_id)
		areas[map_id] = Area(map_id, area_id, name, rom.walk_codes(map_id), record)

	report: dict = {"skipped_maps": skipped, "dropped": [], "approximated": [], "spawn_moved_off_exit": []}

	# Exits. Doors fire on code-1 cells inside their range, edge exits on the other floor cells. A door
	# the static layout has not drawn yet (a building that appears later, a sliding door a map update
	# opens) uses the floor cells of its box, else its solid cells opened to floor.
	for a in areas.values():
		for kind_key, data in (("doors", a.door_exits), ("overworld_exits", a.edge_exits)):
			for t in a.record[kind_key]:
				dest = areas.get(t["dest_map_id"])
				where = f"{a.id} {kind_key[:-1]} at ({t['x']}, {t['y']}) to map {t['dest_map_id']:#x}"
				if dest is None:
					report["dropped"].append(f"{where}: the destination is not a converted map")
					continue
				box = cells_in_range(t["align"], t["x"], t["y"], a.width, a.height)
				if kind_key == "doors":
					cells = [c for c in box if a.codes[c[1]][c[0]] == CODE_MAP_CHANGE]
				else:
					cells = [c for c in box if a.floor(c) and a.codes[c[1]][c[0]] != CODE_MAP_CHANGE]
				if not cells and t["align"] in RANGE_BOXES:
					cells = [c for c in box if a.floor(c)]
					if not cells:
						cells = [c for c in box if a.codes[c[1]][c[0]] in SOLID_CODES and a.codes[c[1]][c[0]] != CODE_WATER]
						for x, y in cells:
							a.rows[y][x] = "."
						if cells:
							report["approximated"].append(f"{where}: no walkable trigger cell in the static layout; opened {[list(c) for c in cells]} to floor")
					elif kind_key == "doors":
						report["approximated"].append(f"{where}: no map-change cell; the floor of its box {[list(c) for c in cells]} is the exit")
				if not cells:
					report["dropped"].append(f"{where}: no usable cell in range {t['align']}")
					continue
				data.append({"cells": cells, "to": dest, "spawn": feet(t["spawn_x"], t["spawn_y"]), "facing": t["spawn_facing"], "where": where})

	# Arrival cells. Spawning on a cell that is itself an exit would leave the party stuck on it, so a spawn
	# that is not free floor moves along the spawn facing, then to the nearest free floor.
	exit_cells = {m: {c for e in a.door_exits + a.edge_exits for c in e["cells"]} for m, a in areas.items()}
	steps = {0: (0, 1), 4: (0, -1), 8: (1, 0), 0xC: (-1, 0)}
	for a in areas.values():
		for e in a.door_exits + a.edge_exits:
			dest = e["to"]
			spawn = e["spawn"]
			taken_cells = exit_cells[dest.map_id]
			free = lambda c: dest.floor(c) and c not in taken_cells  # noqa: E731
			target = spawn if free(spawn) else None
			if target is None:
				dx, dy = steps.get(e["facing"], (0, 1))
				for n in (1, 2):
					c = (spawn[0] + dx * n, spawn[1] + dy * n)
					if free(c):
						target = c
						break
			if target is None:
				best = None
				for dy in range(-3, 4):
					for dx in range(-3, 4):
						c = (spawn[0] + dx, spawn[1] + dy)
						if free(c) and (best is None or abs(dx) + abs(dy) < best[0]):
							best = (abs(dx) + abs(dy), c)
				target = best[1] if best else None
			if target is None:
				report["dropped"].append(f"{e['where']}: no free floor near the spawn cell {list(spawn)} in {dest.id}")
				e["cells"] = []
				continue
			if target != spawn:
				# The original lands the party on the door it came through; here it lands one step inside.
				on_exit = spawn in taken_cells
				report["spawn_moved_off_exit" if on_exit else "approximated"].append(
					f"{e['where']}: spawn {list(spawn)} is {'an exit cell' if on_exit else 'not floor'} in {dest.id}, moved to {list(target)}"
				)
			e["target"] = target
	for a in areas.values():
		a.door_exits = [e for e in a.door_exits if e["cells"]]
		a.edge_exits = [e for e in a.edge_exits if e["cells"]]

	# Chests stand where the object stands: (x, y) in 16 px units, so the feet cell is one row down.
	flag_owner: dict[str, str] = {}
	for a in areas.values():
		for n, c in enumerate(a.record["chests"], 1):
			cid = f"{a.id}_chest_{n}"
			at = feet(c["x_tile"], c["y_tile"])
			if not a.floor(at) or at in a.solids():
				report["dropped"].append(f"{cid}: cell {list(at)} is not free floor")
				continue
			flag = f"chest.{c['chest_flag']:02x}"
			if flag in flag_owner:
				report["approximated"].append(f"{cid}: chest flag {c['chest_flag']:#04x} is shared with {flag_owner[flag]}; this one uses {flag}.{a.id}")
				flag = f"{flag}.{a.id}"
			flag_owner[flag] = cid
			chest = {"id": cid, "at": list(at), "flag": flag}
			if c["item_type"]:
				chest["money"] = c["item_id"] * 100
			else:
				group, name = ids.item(c["item_id"])
				chest[group] = {name: 1}
			a.chests.append(chest)

	# Shops and inns: the keeper stands behind a counter cell; the counter becomes the shop's cell.
	# Market stalls open from an interaction area instead; the faced cell becomes the shop's cell.
	# Table entries at (0, 0) are those stalls' inventories, reached only from a script otherwise.
	stocked: dict[int, set[int]] = {m: set() for m in areas}
	script_only = []
	for map_id, kx, ky, word in rom.shop_locations():
		a = areas.get(map_id)
		if a is None:
			continue
		kind, number = word >> 8, word & 0xFF
		if not (kx or ky):
			script_only.append((a, kind, number))
			continue
		sid = f"{a.id}_{'inn' if kind == 0 else 'shop'}_{number}"
		keeper = feet(kx // 16, ky // 16)
		at = None
		for dx, dy in ((0, 1), (0, -1), (1, 0), (-1, 0)):
			counter = (keeper[0] + dx, keeper[1] + dy)
			customer = (keeper[0] + 2 * dx, keeper[1] + 2 * dy)
			if 0 <= counter[0] < a.width and 0 <= counter[1] < a.height and a.codes[counter[1]][counter[0]] in SOLID_CODES and a.floor(customer):
				at = counter
				break
		if at is None:
			report["dropped"].append(f"{sid}: no counter with floor in front of the keeper at {list(keeper)}")
			continue
		a.rows[at[1]][at[0]] = "."
		if kind == 0:
			a.rests.append({"id": sid, "at": list(at), "cost": rom.inn_price(number)})
		else:
			stocked[map_id].add(number)
			a.shops.append({"id": sid, "at": list(at), "stock": [ids.item(i)[1] for i in inventories.get(number, [])]})
	for a in areas.values():
		for it in a.record["interactions"]:
			number = it["interaction_index"]
			if it["interaction_type"] != 5 or number in stocked[a.map_id]:
				continue
			sid = f"{a.id}_stall_{number}"
			box = cells_in_range(it["range_index"], it["x_tile"] // 2, it["y_tile"] // 2, a.width, a.height)
			at = None
			for c in box:
				beside = [(c[0] + dx, c[1] + dy) for dx, dy in ((0, 1), (0, -1), (1, 0), (-1, 0))]
				if c not in a.solids() and a.codes[c[1]][c[0]] in SOLID_CODES and any(a.floor(n) for n in beside):
					at = c
					break
			if at is None:
				report["dropped"].append(f"{sid}: no counter cell with floor beside it in {[list(c) for c in box]}")
				continue
			a.rows[at[1]][at[0]] = "."
			stocked[a.map_id].add(number)
			a.shops.append({"id": sid, "at": list(at), "stock": [ids.item(i)[1] for i in inventories.get(number, [])]})
	for a, kind, number in script_only:
		if kind == 0:
			a.rests.append({"id": f"{a.id}_inn_{number}", "cost": rom.inn_price(number)})
		elif number not in stocked[a.map_id]:
			a.shops.append({"id": f"{a.id}_shop_{number}", "stock": [ids.item(i)[1] for i in inventories.get(number, [])]})

	for a in areas.values():
		if a.name in SPACEPORTS:
			x, y = SPACEPORTS[a.name]
			a.ports.append({"id": f"{a.id}_ship", "at": [x, y], "marker": "ship"})
			a.port_markers["ship"] = (x, y + 2)
			report["approximated"].append(f"{a.id}: the spaceship is a port at {[x, y]}, always open")

	# Encounters: a map's group, or on the world maps a group per 64 px square (curr position, so a
	# square covers feet rows 4ry+1 to 4ry+4). A group is 32 equally likely formation slots.
	# RunRandomBattles waits 10 steps after a map load or a battle, then rolls 1 in 32 per step on foot;
	# the remake draws a uniform threshold, so 10 to 72 keeps the mean of 41 steps.
	groups = rom.formation_groups()
	map_groups = rom.map_groups()

	def table(group: int) -> list[dict]:
		counts = Counter(groups[group])
		return [{"encounter": ids.encounter(f), "weight": n} for f, n in sorted(counts.items())]

	for a in areas.values():
		if not a.record["random_battles"]:
			continue
		rules = {"min_steps": 10, "max_steps": 72}
		group = map_groups[a.map_id] if a.map_id < len(map_groups) else 0xFF
		if a.map_id in WORLD_MAPS:
			grid = rom.group_grid(a.map_id)
			cells = {}
			for ry in range(64):
				for rx in range(64):
					i = ry * 64 + rx
					if i < len(grid):
						cells[(rx, ry)] = grid[i] if grid[i] < 0x80 else 0
			for n, (x0, y0, x1, y1, g) in enumerate(rectangles(cells), 1):
				top = 0 if y0 == 0 else y0 * 4 + 1
				bottom = min(a.height - 1, y1 * 4 + 4)
				right = min(a.width - 1, x1 * 4 + 3)
				if top > bottom or x0 * 4 > right:
					continue
				a.zones.append({"id": f"group_{g}_{n}", "from": [x0 * 4, top], "to": [right, bottom], "table": table(g), "random": rules})
		elif group < len(groups):
			a.zones.append({"id": f"group_{group}", "from": [0, 0], "to": [a.width - 1, a.height - 1], "table": table(group), "random": rules})
		else:
			report["dropped"].append(f"{a.id}: random battles on but formation group {group:#x} does not exist")

	# Keep the exit cells the party can walk to (the inner cells of a 4x4 door can only be reached through
	# its outer ones), until the markers the kept exits lead to stop changing. A door none of whose cells
	# can be reached keeps them all, so the check reports it.
	start_area = next(a for a in areas.values() if a.name == "PiataAcademy")
	piata_door = next(d for d in areas[0x10].door_exits if d["to"] is start_area)
	start_marker = marker_name(piata_door["target"])
	for a in areas.values():
		for e in a.door_exits + a.edge_exits:
			e["all_cells"] = list(e["cells"])

	def entrances() -> dict[int, set[tuple[int, int]]]:
		ins: dict[int, set] = {m: set() for m in areas}
		ins[start_area.map_id].add(piata_door["target"])
		for a in areas.values():
			ins[a.map_id].update(a.port_markers.values())
			for e in a.door_exits + a.edge_exits:
				if e["cells"]:
					ins[e["to"].map_id].add(e["target"])
		return ins

	previous = None
	while True:
		ins = entrances()
		key = {m: frozenset(v) for m, v in ins.items()}
		if key == previous:
			break
		previous = key
		for a in areas.values():
			terminal = {c for e in a.door_exits + a.edge_exits for c in e["all_cells"]}
			blocked = a.solids()
			if not ins[a.map_id]:
				# Nothing leads in (a story variant of another map): start from the floor beside every exit.
				reached = {
					n for c in terminal for n in ((c[0], c[1] - 1), (c[0] + 1, c[1]), (c[0], c[1] + 1), (c[0] - 1, c[1]))
					if a.floor(n) and n not in terminal and n not in blocked
				}
			else:
				reached = set(ins[a.map_id])
			queue = deque(reached)
			while queue:
				c = queue.popleft()
				if c in terminal:
					continue
				for n in ((c[0], c[1] - 1), (c[0] + 1, c[1]), (c[0], c[1] + 1), (c[0] - 1, c[1])):
					if n not in reached and a.floor(n) and n not in blocked:
						reached.add(n)
						queue.append(n)
			for e in a.door_exits:
				e["cells"] = [c for c in e["all_cells"] if c in reached] or e["all_cells"]
			for e in a.edge_exits:
				e["cells"] = [c for c in e["all_cells"] if c in reached]

	ins = entrances()
	for a in areas.values():
		ports = set(a.port_markers.values())
		for c in sorted(ins[a.map_id] - ports, key=lambda c: (c[1], c[0])):
			a.markers[marker_name(c)] = c
		a.markers.update(a.port_markers)
		used: set[tuple[int, int]] = set()
		for e in a.door_exits + a.edge_exits:
			for c in e["cells"]:
				if c in used:
					continue
				used.add(c)
				a.exits.append({"at": list(c), "to": e["to"].id, "marker": marker_name(e["target"])})
		for e in a.edge_exits:
			if not e["cells"] and e["all_cells"]:
				report["dropped"].append(f"{a.id} edge exit to {e['to'].id}: none of its {len(e['all_cells'])} cells can be walked to")

	# Regions follow exits from the world maps; a town entered straight from one lands at that door's marker.
	region_of: dict[int, str] = {}
	queue = deque()
	for m, r in WORLD_MAPS.items():
		region_of[m] = r
		queue.append(m)
	links: dict[int, set[int]] = {m: set() for m in areas}
	for a in areas.values():
		for e in a.door_exits + a.edge_exits:
			if e["cells"]:
				links[a.map_id].add(e["to"].map_id)
				links[e["to"].map_id].add(a.map_id)
	while queue:
		m = queue.popleft()
		for n in sorted(links[m]):
			if n not in region_of:
				region_of[n] = region_of[m]
				queue.append(n)
	for a in areas.values():
		a.region = region_of.get(a.map_id)
	for w in WORLD_MAPS:
		for d in areas[w].door_exits:
			dest = d["to"]
			if dest.kind == "town" and dest.arrival is None and d["cells"]:
				dest.arrival = marker_name(d["target"])

	# Write.
	args.out.mkdir(parents=True, exist_ok=True)
	meta = args.out / "meta"
	meta.mkdir(exist_ok=True)
	for old in args.out.glob("*.json"):
		old.unlink()
	ordered = [start_area] + [a for m, a in sorted(areas.items()) if a is not start_area]
	names = {}
	extras = {}
	for a in ordered:
		area: dict = {"id": a.id, "kind": a.kind, "encounter_mode": "random"}
		if a.region:
			area["region"] = a.region
		if a.arrival:
			area["arrival"] = a.arrival
		area["map"] = ["".join(r) for r in a.rows]
		area["markers"] = {k: list(v) for k, v in a.markers.items()}
		for key, items in (("exits", a.exits), ("shops", a.shops), ("rests", a.rests), ("chests", a.chests), ("ports", a.ports), ("zones", a.zones)):
			if items:
				area[key] = items
		(args.out / f"{a.id}.json").write_text(dumps(area))
		names[f"area.{a.id}"] = words(a.name)
		r = a.record
		extras[a.id] = {
			"map_id": f"${a.map_id:03X}",
			"map_label": f"MapID_{a.name}",
			"rom": r["rom_offset"],
			"music": music_names.get(r["music_id"], f"${r['music_id']:02X}"),
			"general_var": r["general_var"],
			"field_poison": r["field_poison"],
			"town_teleport": r["town_teleport"],
			"dungeon_teleport": r["dungeon_teleport"],
			"map_data_manager": r["map_data_manager"],
			"npcs": [
				{"at": list(feet(o["x_tile"] // 2, o["y_tile"] // 2)), "object": f"${o['type_id']:X}", "routine": f"${o['sub_id']:X}", "dialogue": o["tile_props"], "facing": FACINGS.get(o["facing"], o["facing"])}
				for o in r["objects"]
			],
			"interactions": [
				{"at": list(feet(i["x_tile"] // 2, i["y_tile"] // 2)), "range": i["range_index"], "flag_type": ["story", "chest", "temp"][i["event_type"]] if i["event_type"] < 3 else i["event_type"], "flag": i["event_flag"], "type": ["dialogue", "item", "event", "dialogue2", "money", "shop", "battle"][i["interaction_type"]] if i["interaction_type"] < 7 else i["interaction_type"], "index": i["interaction_index"]}
				for i in r["interactions"]
				if i["interaction_type"] != 5
			],
		}
	(meta / "area_names.json").write_text(json.dumps(names, indent="\t") + "\n")
	(meta / "extras.json").write_text(json.dumps(extras, indent="\t") + "\n")
	facing = FACINGS.get(piata_door["facing"], "north")
	game = {"areas": [f"areas/{a.id}.json" for a in ordered], "start": {"area": start_area.id, "marker": start_marker, "facing": facing}}
	(meta / "game_areas.json").write_text(json.dumps(game, indent="\t") + "\n")
	counts = {
		"areas": len(ordered),
		"kinds": dict(Counter(a.kind for a in ordered)),
		"exits": sum(len(a.exits) for a in ordered),
		"markers": sum(len(a.markers) for a in ordered),
		"chests": sum(len(a.chests) for a in ordered),
		"shops": sum(len(a.shops) for a in ordered),
		"rests": sum(len(a.rests) for a in ordered),
		"ports": sum(len(a.ports) for a in ordered),
		"zones": sum(len(a.zones) for a in ordered),
		"skipped_maps": len(skipped),
		"dropped": len(report["dropped"]),
		"approximated": len(report["approximated"]),
		"spawn_moved_off_exit": len(report["spawn_moved_off_exit"]),
	}
	report = {"counts": counts, **report}
	(meta / "report.json").write_text(json.dumps(report, indent="\t") + "\n")
	print(json.dumps(counts))
	print(f"wrote {len(ordered)} areas to {args.out}")
	if args.scratch:
		build_scratch(args, ordered, names, game)
	return 0


def build_scratch(args, ordered: list[Area], names: dict[str, str], game: dict) -> None:
	"""A copy of the game data with the converted areas listed, their names in every text table, and the original's start."""
	import shutil  # noqa: PLC0415

	if args.scratch.exists():
		shutil.rmtree(args.scratch)
	shutil.copytree(args.game_data, args.scratch)
	config = json.loads((args.scratch / "game.json").read_text())
	for a in ordered:
		dest = args.scratch / "areas" / f"{a.id}.json"
		if dest.exists():
			raise SystemExit(f"{dest} exists in {args.game_data}; an area id collides")
		shutil.copyfile(args.out / f"{a.id}.json", dest)
	config["areas"] += game["areas"]
	config["start"].update(game["start"])
	# The loader appends core_data to the data directory, so it stays relative.
	core = (args.core or (args.game_data / config["core_data"])).resolve()
	config["core_data"] = os.path.relpath(core, args.scratch.resolve())
	for lang in config["languages"]:
		path = args.scratch / lang["text"]
		table = json.loads(path.read_text())
		for key, value in names.items():
			table["text"].setdefault(key, value)
		path.write_text(json.dumps(table, indent="\t", ensure_ascii=False) + "\n")
	(args.scratch / "game.json").write_text(json.dumps(config, indent="\t", ensure_ascii=False) + "\n")
	print(f"wrote {args.scratch}: game_cli --check {args.scratch}")


if __name__ == "__main__":
	sys.exit(main())
