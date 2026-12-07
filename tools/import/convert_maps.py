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
# Battle_SetupEnemyData: aboard a vehicle on a world map the formation group is $D on Dezolis and, on Motavia,
# 9 or $A by the battle background under the vehicle (MotaBattleBGIndexes: grass, water) or 8 (sand). The remake
# has one table per vehicle, so each takes the group of the ground it was made for.
VEHICLE_GROUPS = {"land_rover": 0x8, "hydrofoil": 0xA, "ice_digger": 0xD}
SHOP_LOCATIONS = 0x68394  # loc_68394: map, keeper x px, keeper y px, type<<8 | index
INN_PRICES = 0x68112  # loc_68112: per inn, message variant then price per party member
SHOP_VOICES = 0x68136  # loc_68136: per shop, message variant then the kind its welcome names
SHOP_KINDS = ("weapon", "armor", "tool")
ITEM_NAMES = 0x2AAFB4  # item names, then technique and skill names
ITEM_COUNT = 160

# Window font codes the name tables use (general/tables/wincharset.asm in the disassembly).
WINDOW_CHARSET = {0x00: " ", 0x31: "-", 0x32: "!", 0x33: "?", 0x34: ":", 0x53: ".", 0x54: "'", 0x55: ","}
WINDOW_CHARSET.update({0x01 + i: chr(ord("A") + i) for i in range(26)})
WINDOW_CHARSET.update({0x39 + i: chr(ord("a") + i) for i in range(26)})
WINDOW_CHARSET.update({0x1B + i: str(i) for i in range(10)})

WORLD_MAPS = {0: "motavia", 1: "dezolis"}
# The dialogue tree an interaction area's message comes from (Interaction_DisplayDialogue): 28 on Motavia
# (29 from message $7F), 30 elsewhere.
WORLD_TREES = {"motavia": 28, "dezolis": 30}
FIELD_MAPS = {0, 1, 2}  # Motavia, Dezolis, Rykros

# The spaceship (Cutscene_InsideSpaceship, loc_63BC4) flies between six places, each a port here. Boarding
# is a run-event that fires when the leader steps on the ship's row (RunEvent_EnterSpaceship x $1E0-$1F0,
# y $120; RunEvent_KuranEnterSpaceship y $2F0; RunEvent_AirCstlEnterSpaceship y $370;
# RunEvent_SilenceTmEnterSpaceship y $120): the port stands on that row in the landing cell's column. The menu
# lists a place while its bit is set in the mask of the first flag of loc_63EF2 that is set; the port opens
# with the earliest flag whose mask has the bit (the air castle's closes again on Lashiec, which a port
# cannot say). The landing cells are loc_64B5A's, read from the disassembly.
SHIP_PORTS = {
	"MotaSpaceport": ((30, 19), "EventFlag_MotaSpaceport"),  # the spaceport rises on Motavia with this flag
	"DezoSpaceport": ((30, 19), "EventFlag_DezoSpaceport"),
	"LeRoofRoom": ((31, 19), "EventFlag_DarkForce3Defeated"),
	"Zelan": ((31, 48), "EventFlag_AlysFound"),
	"Kuran": ((31, 48), "EventFlag_DezoSpaceport"),
	"AirCastle": ((63, 56), "EventFlag_AirCastleFound"),
}
SHIP_LANDINGS = "loc_64B5A"
SHIP_PORT_CLOSES = {"AirCastle": "EventFlag_Lashiec"}
# WinSystem_Main refuses SAVE while Dungeon_Teleport_Index is set and on these maps (ps4.asm, before loc_592C8).
NO_SAVE_MAPS = {"AcademyBasement", "AcademyBasement_B1", "AcademyBasement_B2", "AngerTower_F2", "InnerSanctuary_B1"}
AREA_SAVING = "saving"
# The black hold after entering a map, by map (area `load_hold_ms`; game.json's map_load_hold_ms stays the fallback).
# GameMode_LoadFieldMap decompresses the map's art (loc_519D2 Kosinski, loc_51A1A Nemesis, loc_51A5C Kosinski to RAM)
# and its chunks (Map_LoadChunks, Kosinski) with the screen dark, then fades in (Pal_FadeIn) before Game_Mode_Index
# turns to the field. Over the 54 maps the parity captures enter (Genesis Plus GX, Game_Mode_Index $08 to $0C, 113
# loads), that time is 29 frames plus 0.00062 a decompressed Kosinski byte plus 0.066 a Nemesis tile, within 5 frames
# of every load (1.7 frames RMS); the hold is it less the fade-in's 14 frames (build_all.py's PRESENTATION_RULES).
AREA_LOAD_HOLD = "load_hold_ms"
LOAD_FRAMES = (29.0, 0.00062, 0.066)
LOAD_FADE_IN_FRAMES = 14

# Map variants the loader swaps in (AdjustReshelMap, AdjustMileMap): the base map, the variant and the flag,
# in the order the loader tests them. Each is a load hook in the base map that warps to the variant.
VARIANTS = [("Reshel1", "Reshel3", "EventFlag_DarkForce3Defeated", "AdjustReshelMap"), ("Reshel1", "Reshel2", "EventFlag_DarkForce2", "AdjustReshelMap"),
	("Mile", "MileDead", "EventFlag_Reunion", "AdjustMileMap")]

# Maps nothing in the original leads into, and the spaceship's flight backdrops, which only the flight
# cutscene (loc_64568) shows: written to `unlisted/`, left out of the game's area list and of extras.json.
UNLISTED = {
	"ValleyMazeUnused": "unused: no transition, warp or table names it",
	"ZelanSpace": "the spaceship's flight backdrop (loc_64B34), shown by the flight cutscene only",
	"KuranSpace": "the spaceship's flight backdrop (loc_64B34), shown by the flight cutscene only",
	"AirCastleSpace": "the spaceship's flight backdrop (loc_64B34), shown by the flight cutscene only",
}
# Map data managers whose chunk writes become changes by flag (manager_chunk_writes): MapDataMan_MonsenSign takes the
# danger sign out of Monsen's fence once Tallas' mother has asked for help, until the Fract Ooze is beaten, and the yard's
# edge triggers lead into Monsen's cave, so the cave is listed. MapDataMan_KrupInn_F1 puts the flowers by Alys' bed
# after her death, MapDataMan_AlysGravestone her gravestone at Krup, MapDataMan_RajaTemple the temple's opened wall once
# Raja's temple is done; MapDataMan_JuzaRoom keeps the stairs to Zio hidden (their exit shut) until Juza is beaten and
# MapDataMan_ValleyMazeOutside the Valley Maze's door walled until the path to Tonoe opens; MapDataMan_ZemaWaterfallBase
# and MapDataMan_MileDead write at every load (the ruined Mile's weapon shop, inn and house are locked: their doors
# go). The other routines that write chunks are doors and platforms handled on their own (STORY_DOORS, the moving
# platforms). Only MapDataMan_MonsenSign leaves the layouts as the maps have them and the cave unlisted, as before.
LAYOUT_WRITES = {"MapDataMan_MonsenSign", "MapDataMan_KrupInn_F1", "MapDataMan_JuzaRoom", "MapDataMan_AlysGravestone",
	"MapDataMan_RajaTemple", "MapDataMan_ValleyMazeOutside", "MapDataMan_ZemaWaterfallBase", "MapDataMan_MileDead"}
# extras.json's key, per area, for the chunks those routines write: [{"key": the change's picture key (its flag, or "!"
# and its block flag) or null for a write at every load, "writes": [[plane, chunk x, chunk y, chunk], ...]}]. The asset
# import draws them.
LAYOUT_ART = "layout_writes"
# A change's and a talk point's end flag (game/README.md, "Areas"): `block_flag` on a change, `block_until` on a hook.
CHANGE_UNTIL = "block_flag"
HOOK_UNTIL = "block_until"
if "MapDataMan_MonsenSign" not in LAYOUT_WRITES:
	UNLISTED["MonsenCave"] = "unused: its only way in is behind Monsen's fence ('Danger: Cracks in the Ground No Trespassing'), which nothing opens"
# extras.json's key, on an object a map data manager clears by a flag, for that flag as require_flag or block_flag.
NPC_FLAGS = "flags"
EVENTS_FILE = "events/import_maps/maps.ev"

# Chest table entries that are no chest the party can open.
NOT_CHESTS = {
	("Hangar", 0x5B): "the slot of ChestFlag_HangarOpen, holding item 1 as filler, in a pocket of the mountains walled in on every side; nothing opens it or tests the flag",
}
FIRST_CONSUMABLE = 0x7D  # ItemID_Monomate; ids below are weapons and armor

# Collision code (GetChunkAndCollision): bit 14 of the four nametable words of a 16 px cell.
CODE_MAP_CHANGE = 1
CODE_WATER = 9
SOLID_CODES = {8, 9, 0xA, 0xB, 0xC}  # TileCollNormalPtrs entries that return "blocked" on foot
# TileColl_Shop: a counter. Interaction_ChkObjsSpecial talks across it to the object on the cell behind, which the
# engine's counter tile does (game/README.md, "Interaction").
CODE_COUNTER = 0xC
COUNTER_TILE = "="
# Engine names for the interaction and keeper fields (game/README.md, "Areas"); each a one-line switch.
HOOK_CELLS = "cells"
HOOK_ACTOR_AT = "actor_at"
POINT_KEEPER = "keeper"
POINT_VOICE = "voice"
SHOP_KIND = "kind"
POINT_NAME = "name"
REST_PER_MEMBER = "per_member"
# A keeper behind its counter could be its talk point's actor on its own cell (actor_at), but any solid actor in the
# data makes every walk's path search ask for the actors at each cell (Session::canEnter), which slows game_cli's
# walks to minutes; so keepers are actors with a home that stand behind the counter, not solid (nothing walks there).
KEEPERS_BY_ACTOR_AT = False
DUNGEON_EXIT = "dungeon_exit"
TOWN_TRAVEL = "town_travel"
EXIT_CLOSED_TILE = "closed_tile"
EXIT_FIRES = "fires"
EXIT_FOLLOWERS = "followers"
# Map_Start_Char_Align (byte 9 of a transition record): 0 on the leader, 4 below, 8 above, $C left, $10 right. Other
# values are the dump's reads of the pointer table's empty slots and stay the default (stacked).
FOLLOWERS_BY_ALIGN = {0: None, 4: "down", 8: "up", 0xC: "left", 0x10: "right"}
FIELD_POISON, FIELD_PARALYSIS = "field_poison", "field_paralysis"
ARRIVAL_FROM = "arrival_from"
# Arrivals land on the door cell they came through, as in the original (the engine's arrival does not fire the exit it
# lands on, and the data check walks out from such a way in, R150). PSIV_IMPORT_SPAWN_OFF_DOOR=1 moves them to the
# floor beside, as before.
SPAWN_ON_DOOR = os.environ.get("PSIV_IMPORT_SPAWN_OFF_DOOR") != "1"
AREA_ARRIVE_NOTICE = "arrive_notice"
# The Telepipe and Ryuka (ProcessTownTeleportData) land on the world map beside the chosen town, with the town as the
# map the party came from: each world's table (a name byte, $00, the town's map, x and y in 8 px units) by the world
# map it lands on: the town's `return` (R192), members on the leader (Map_Start_Char_Align 0, the default
# followers_arrive_other); False keeps the landing at the town's arrival marker.
TOWN_RETURNS = True
TELEPORT_TABLES = {"MotaTeleportPlaces": "Motavia", "DezoTeleportPlaces": "Dezolis", "RykrosTeleportPlaces": "Rykros"}
# On the field maps, the codes only a vehicle crosses (TileCollLandRoverPtrs, TileCollHydrofoilPtrs,
# TileCollIceDiggerPtrs): sand ($A, all three) is soft ground; an ice block ($B) only the Ice Digger enters
# (TileColl_IceBlock), and standing on a whole one turns its chunk to floor (MapTransTile_IceBlock): a barrier.
# Elsewhere $B is a counter.
FIELD_TERRAIN = {0xA: ":", 0xB: "%"}

# After copying a band of a world map's walk layer, loc_53CAE jumps through these tables (one routine per
# band) to the chunk patches that follow the story: `GetMapLayoutChunkBG` at a chunk, then bytes written
# around it; offsets of -$1000 and beyond reach the decoration plane, which has no collision.
WORLD_PATCH_TABLES = {0: "loc_53CD4", 1: "loc_53CF4"}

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


# The original shows no area names. Where the remake does (banner, save list), a map shows the place it belongs
# to: its label without the floor, part, wing and numbered-room words, in the spelling of the original's place
# names (PlaceNames, the travel list) where those differ from the label.
PLACE_DETAIL = re.compile(r"(f|b|part)\d+|tunnel|east|west|north|south|inner|outside|entrance|courtyard")
PLACE_CUT = re.compile(r" (Near .*|Xe A Thoul Room|Juza Room|(North |South |East |West )+Room)$")
PLACE_NAMES = {"Zio Fort": "Zio's Fort", "Hunters Guild": "Hunters' Guild", "Hunters Guild Storage": "Hunters' Guild",
	"Silence Tm": "Silence Temple", "Mile Dead": "Mile", "Dezo Spaceport": "Spaceport", "Mota Spaceport": "Spaceport",
	"Bio Plant": "Bio-Plant"}


def place_name(name: str) -> str:
	parts = snake(name).split("_")
	while len(parts) > 1 and PLACE_DETAIL.fullmatch(parts[-1].rstrip("0123456789") if parts[-1].startswith("outside") else parts[-1]):
		parts.pop()
	text = PLACE_CUT.sub("", " ".join(re.sub(r"(?<=[a-z])\d+$", "", p).capitalize() for p in parts))
	return PLACE_NAMES.get(text, text)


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


def flag_names(path: Path) -> dict:
	"""Script names of the event and temporary flags, as convert_events.py writes them: story.<snake> and
	temp.<snake> of the first constant with that value. Keyed by (prefix, value) and by constant name."""
	out: dict = {}
	values = {}
	for line in path.read_text(errors="replace").splitlines():
		m = re.match(r"^(EventFlag|TempEveFlag)_(\w+)\s*=\s*(\$[0-9A-Fa-f]+|\d+)\b", line)
		if m:
			value = asm_number(m.group(3))
			group = "story" if m.group(1) == "EventFlag" else "temp"
			out.setdefault((m.group(1), value), f"{group}.{events_snake(m.group(2))}")
			values[f"{m.group(1)}_{m.group(2)}"] = (m.group(1), value)
	out.update({name: out[key] for name, key in values.items()})
	return out


def events_snake(name: str) -> str:
	"""convert_events.py's snake case, so flag names match the scripts'."""
	name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", name)
	return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def asm_number(text: str) -> int:
	text = text.strip().lstrip("#")
	return int(text[1:], 16) if text.startswith("$") else int(text)


def script_warps(asm: list[str], map_ids: dict[str, int]) -> list[tuple[int, tuple[int, int], str]]:
	"""Every place code sends the party with a constant map and start position: `move.w #MapID_X,
	(Field_Map_Index)` with `#n, (Map_Start_X_Pos)` and `(Map_Start_Y_Pos)` near it, in events, cutscenes and
	the map loader. The cell is (x / 2, y / 2 + 1), as convert_events.py computes a warp's."""
	out = []
	for i, line in enumerate(asm):
		m = re.search(r"move\.w\s+#MapID_(\w+),\s*\(Field_Map_Index\)", line)
		if not m or m.group(1) not in map_ids:
			continue
		pos = {}
		for j in range(max(0, i - 6), min(len(asm), i + 12)):
			if j > i and re.search(r"RefreshMap\b|\brts\b|Field_Map_Index\)", asm[j]):
				break
			p = re.search(r"move\.w\s+#(\$?[0-9A-Fa-f]+),\s*\(Map_Start_([XY])_Pos\)", asm[j])
			if p:
				pos[p.group(2)] = asm_number(p.group(1))
		if len(pos) == 2:
			out.append((map_ids[m.group(1)], (pos["X"] // 2, pos["Y"] // 2 + 1), f"ps4.asm line {i + 1}"))
	return out


def asm_table(asm: list[str], label: str, map_ids: dict[str, int]) -> list[tuple[int, int, int]]:
	"""A table of `dc.w MapID_X` followed by `dc.w x, y` entries after `label:`, as (map, x, y)."""
	start = next(i for i, line in enumerate(asm) if line.startswith(f"{label}:"))
	out = []
	current = None
	for line in asm[start + 1 :]:
		if re.match(r"^\w+:", line):
			break
		m = re.match(r"\s*dc\.w\s+MapID_(\w+)\s*$", line)
		if m:
			current = map_ids[m.group(1)]
			continue
		m = re.match(r"\s*dc\.w\s+(\$?[0-9A-Fa-f]+),\s*(\$?[0-9A-Fa-f]+)", line)
		if m and current is not None:
			out.append((current, asm_number(m.group(1)), asm_number(m.group(2))))
			current = None
	return out


def dungeon_teleports(asm: list[str], map_ids: dict[str, int]) -> list[tuple[int, int, int, int] | None]:
	"""DungeonTeleportPlaces (ProcessDungeonTeleportData): per Dungeon_Teleport_Index, 8 bytes: the map, x and y in
	8 px units, the facing word's byte and the alignment; entry 0 is no place."""
	start = next(i for i, line in enumerate(asm) if line.startswith("DungeonTeleportPlaces:"))
	words = []
	for line in asm[start + 1 :]:
		if re.match(r"^\w+:", line):
			break
		m = re.match(r"\s*dc\.[wb]\s+(.*)$", line)
		if m:
			words += [a.strip() for a in m.group(1).split(";")[0].split(",")]
	out = []
	for k in range(0, len(words) - 4, 5):
		name, x, y, facing = words[k], words[k + 1], words[k + 2], words[k + 3]
		place = name.removeprefix("MapID_")
		out.append((map_ids[place], asm_number(x), asm_number(y), asm_number(facing)) if place in map_ids else None)
	return out


def place_name_maps(asm: list[str], map_ids: dict[str, int]) -> set[int]:
	"""The maps FieldRoutine_PlaceName names on arrival: its table (6 bytes: the map, the map the party came from,
	the name, the town or Escapipe byte), found from the routine's first lea, ends at $FFFF."""
	start = next(i for i, line in enumerate(asm) if line.startswith("FieldRoutine_PlaceName:"))
	label = next(m.group(1) for line in asm[start:start + 12] if (m := re.search(r"lea\s+\((\w+)\)\.l,\s*a0", line)))
	table = next(i for i, line in enumerate(asm) if line.startswith(f"{label}:"))
	out, words = set(), []
	for line in asm[table + 1:]:
		if re.match(r"^\w+:", line):
			break
		m = re.match(r"\s*dc\.w\s+(\S+)", line)
		if m:
			words.append(m.group(1))
	for k in range(0, len(words) - 1, 2):
		name = words[k].removeprefix("MapID_")
		if name in map_ids:
			out.add(map_ids[name])
	return out


def place_name_escapipes(asm: list[str], map_ids: dict[str, int]) -> dict[int, int]:
	"""The Escapipe index FieldRoutine_PlaceName sets on arrival (byte 5 of a table entry with bit 7 set, not $FE),
	by map: the first entry naming the map."""
	start = next(i for i, line in enumerate(asm) if line.startswith("FieldRoutine_PlaceName:"))
	label = next(m.group(1) for line in asm[start:start + 12] if (m := re.search(r"lea\s+\((\w+)\)\.l,\s*a0", line)))
	table = next(i for i, line in enumerate(asm) if line.startswith(f"{label}:"))
	values = []
	for line in asm[table + 1:]:
		if re.match(r"^\w+:", line):
			break
		m = re.match(r"\s*dc\.[wb]\s+(\S+)", line)
		if m:
			values.append(m.group(1))
	out: dict[int, int] = {}
	for k in range(0, len(values) - 3, 4):
		if values[k] == "$FFFF":
			break
		name, byte = values[k].removeprefix("MapID_"), asm_number(values[k + 3])
		if name in map_ids and byte >= 0x80 and byte != 0xFE:
			out.setdefault(map_ids[name], byte & 0x7F)
	return out


def new_game_towns(asm: list[str]) -> set[int]:
	"""The town indexes the new game's Town_Flags word registers (a bit per town, the first town's the highest)."""
	for line in asm:
		m = re.match(r"\s*move\.w\s+#(\$?\w+),\s*\(Town_Flags\)", line)
		if m:
			word = asm_number(m.group(1))
			return {i for i in range(16) if word & (0x8000 >> i)}
	return set()


def place_name_pairs(asm: list[str], map_ids: dict[str, int]) -> dict[int, list[tuple[int, int]]]:
	"""FieldRoutine_PlaceName's table by map: (the map the party comes from, byte 5: a town index under $80, else the
	Escapipe index with bit 7 or $FE)."""
	start = next(i for i, line in enumerate(asm) if line.startswith("FieldRoutine_PlaceName:"))
	label = next(m.group(1) for line in asm[start:start + 12] if (m := re.search(r"lea\s+\((\w+)\)\.l,\s*a0", line)))
	table = next(i for i, line in enumerate(asm) if line.startswith(f"{label}:"))
	values = []
	for line in asm[table + 1:]:
		if re.match(r"^\w+:", line):
			break
		m = re.match(r"\s*dc\.[wb]\s+(\S+)", line)
		if m:
			values.append(m.group(1))
	out: dict[int, list[tuple[int, int]]] = {}
	for k in range(0, len(values) - 3, 4):
		if values[k] == "$FFFF":
			break
		name, prev = values[k].removeprefix("MapID_"), values[k + 1].removeprefix("MapID_")
		if name in map_ids and prev in map_ids:
			out.setdefault(map_ids[name], []).append((map_ids[prev], asm_number(values[k + 3])))
	return out


def world_patches(asm: list[str], table: str) -> list[tuple[str, list[tuple[int, int, int]]]]:
	"""The chunk patches of a world map's band routines, in band order: (EventFlag_ name, [(chunk x, chunk y,
	chunk)]) for each `move.w #EventFlag_X, d0` / `GetMapLayoutChunkBG` block, writes to the walk layer only."""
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
				if flag:
					out.append((flag, writes))
				flag, x, y, d0, writes = f"EventFlag_{m.group(1)}", None, None, None, []
			elif m := re.match(r"move\.w\s+#(\$?[0-9A-Fa-f]+),\s*(d0|d1)$", op):
				x, y = (asm_number(m.group(1)), y) if m.group(2) == "d0" else (x, asm_number(m.group(1)))
			elif m := re.match(r"moveq\s+#(\$?[0-9A-Fa-f]+),\s*d0$", op):
				d0 = asm_number(m.group(1))
			elif m := re.match(r"move\.([bl])\s+(#\$?[0-9A-Fa-f]+|d0),\s*(-?\$?[0-9A-Fa-f]*)\(a1\)$", op):
				if flag is None or x is None or y is None:
					raise SystemExit(f"{label}: a write before its flag and chunk: {op}")
				if m.group(2) == "d0" and d0 is None:
					raise SystemExit(f"{label}: d0 holds no constant at {op}")
				value = d0 if m.group(2) == "d0" else asm_number(m.group(2))
				text = m.group(3)
				offset = 0 if not text else -asm_number(text[1:]) if text.startswith("-") else asm_number(text)
				size = 4 if m.group(1) == "l" else 1
				if offset <= -0x800:
					continue
				for k in range(size):
					byte = (value >> (8 * (size - 1 - k))) & 0xFF
					dy, dx = divmod(offset + k, 0x80)
					writes.append((x + dx, y + dy, byte))
			elif re.match(r"bsr\.w\s+GetMapLayoutChunkFG$", op):
				raise SystemExit(f"{label}: a decoration plane patch in the walk layer table")
		if flag:
			out.append((flag, writes))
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

	def walk_layer(self, map_id: int) -> str:
		return "bg" if self.parse_map(self.data, map_id).camera_flags.get("bg_walk_layer", 0) else "fg"

	def walk_codes(self, map_id: int, layout_rom: int | None = None) -> list[list[int]]:
		"""Collision code of every 16 px cell of the layer the party walks on, as GetChunkAndCollision reads it;
		layout_rom names another layout for that layer (a map data manager's swap)."""
		pm = self.parse_map(self.data, map_id)
		table = self.load_chunk_table(self.data, map_id)
		bg = bool(pm.camera_flags.get("bg_walk_layer", 0))
		if map_id in WORLD_MAPS:
			layout = self.world_layout(map_id)
			stride, rows = 128, 128
		else:
			addr = layout_rom if layout_rom is not None else pm.layout_bg_rom if bg else pm.layout_fg_rom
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
				row.append(chunk_code(table, layout[i], x & 1, y & 1))
			grid.append(row)
		return grid

	def walk_chunks(self, map_id: int) -> list[list[int]]:
		"""The chunk id under every 16 px cell of the layer the party walks on (towns and dungeons)."""
		pm = self.parse_map(self.data, map_id)
		bg = bool(pm.camera_flags.get("bg_walk_layer", 0))
		layout = self.kosinski(pm.layout_bg_rom if bg else pm.layout_fg_rom)
		stride = (pm.row_fg if bg else pm.row_bg) + 1
		rows = (pm.col_bg if bg else pm.col_fg) + 1
		return [[layout[(y >> 1) * stride + (x >> 1)] if (y >> 1) * stride + (x >> 1) < len(layout) else -1
			for x in range(stride * 2)] for y in range(rows * 2)]

	def load_hold_ms(self, map_id: int) -> int:
		"""The dark hold GameMode_LoadFieldMap keeps entering the map, from what it decompresses (AREA_LOAD_HOLD)."""
		pos = self.map_ptr(self.data, map_id) + 2
		kos = tiles = 0
		while self.u16(pos) < 0x8000:  # loc_519D2: tile count, Kosinski art
			kos += len(self.kosinski(self.u32(pos + 2)))
			pos += 6
		pos += 2
		while (w := self.u16(pos)) < 0x8000 or w == 0xFFFE:  # loc_51A1A: Nemesis art to VRAM, $FFFE to RAM
			src = self.u32(pos + 4) if w == 0xFFFE else self.u32(pos + 2)
			tiles += self.u16(src) & 0x7FFF
			pos += 8 if w == 0xFFFE else 6
		pos += 2
		while self.u16(pos) != 0xFFFF:  # loc_51A5C: Kosinski to RAM
			kos += len(self.kosinski(self.u32(pos + 2)))
			pos += 6
		pos += 2 + 4  # the planes' sizes
		pos += 2  # loc_51AB2: the walk layer and a pad byte
		for _ in range(2):  # each plane's camera steps, with two longs when 0
			pos += 2 + (8 if self.u16(pos) & 0xFF == 0 else 0)
		while self.u16(pos) != 0xFFFF:  # Map_LoadChunks
			kos += len(self.kosinski(self.u32(pos)))
			pos += 4
		base, per_byte, per_tile = LOAD_FRAMES
		frames = round(base + per_byte * kos + per_tile * tiles)
		return max(0, round((frames - LOAD_FADE_IN_FRAMES) * 1000 / 59.92))

	def world_layout(self, map_id: int) -> bytes:
		bands = MOTAVIA_BG_BANDS if map_id == 0 else DEZOLIS_BG_BANDS
		return b"".join(self.data[self.u32(bands + 4 * i) : self.u32(bands + 4 * i) + 1024] for i in range(16))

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

	def keeper(self, sid: str, kind: int, number: int) -> dict:
		"""The keeper lines Win_ShopMessage picks: the ui.* key prefix of convert_text.py's keeper lines, and the
		store kind word a shop's welcome names. Kind 2 is the two special shops, $1D the cake shop: each greets with
		its own line (loc_65F4A), so each has its own prefix (convert_text.py's ui.shop.cake and ui.shop.gift)."""
		if kind == 0:
			return {"id": sid, "lines": "ui.inn.alt" if self.data[INN_PRICES + number * 2] else "ui.inn"}
		if kind == 2:
			special = "cake" if number == 0x1D else "gift"
			return {"id": sid, "lines": f"ui.shop.{special}", "welcome": f"ui.shop.special.welcome_{special}"}
		voice, store = self.data[SHOP_VOICES + number * 2], self.data[SHOP_VOICES + number * 2 + 1]
		return {"id": sid, "lines": "ui.shop.alt" if voice else "ui.shop", "store": f"ui.shop.store.{SHOP_KINDS[store]}"}

	def shop_kind(self, kind: int, number: int) -> str:
		"""The engine's shop kind (R: shops' `kind`): the store word Win_ShopMessage names (weapon, armor, tool); the two
		special shops (the cake shop and the gift store) are `gift`."""
		return "gift" if kind == 2 else SHOP_KINDS[self.data[SHOP_VOICES + number * 2 + 1]]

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


def chunk_code(table: bytes, chunk: int, right: int, lower: int) -> int:
	"""Collision code of one 16 px quarter of a 32 px chunk."""
	base = chunk * 32 + (4 if right else 0) + (16 if lower else 0)
	code = 0
	for bit, off in ((1, 0), (2, 2), (4, 8), (8, 10)):
		if base + off < len(table) and table[base + off] & 0x40:
			code |= bit
	return code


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
		self.rows = [[self.tile(c) for c in row] for row in codes]
		self.changes: list[dict] = []
		self.event_chests: list[dict] = []  # chests an interaction area's event stands in for (drawn, never opened as chests)
		# cells a map data manager's chunk write turns to floor, and the flag it needs and the flag that stops it (or None)
		self.written_floor: dict[tuple[int, int], tuple[str, str | None]] = {}
		self.locked_doors: set[tuple[int, int]] = set()  # map-change cells a write at every load walls for good
		self.layout_art: list[dict] = []  # LAYOUT_ART
		self.markers: dict[str, tuple[int, int]] = {}
		self.door_exits: list[dict] = []  # Map_Transition_Data_2: code-1 cells
		self.edge_exits: list[dict] = []  # Map_Transition_Data_1: candidate cells, kept where reached
		self.exits: list[dict] = []
		self.chests: list[dict] = []
		self.shops: list[dict] = []
		self.rests: list[dict] = []
		self.keepers: list[dict] = []
		self.zones: list[dict] = []
		self.ports: list[dict] = []
		self.port_markers: dict[str, tuple[int, int]] = {}
		# A map whose header names an Escapipe exit (Dungeon_Teleport_Index, loc_518D2) is part of a dungeon even
		# with no random battles (Nurvus's hall, the Air Castle's hub, the boss rooms).
		dungeon = record["random_battles"] or record["dungeon_teleport"]
		self.kind = "field" if map_id in FIELD_MAPS else "dungeon" if dungeon else "town"
		self.region: str | None = None
		self.arrival: str | None = None
		self.dungeon_exit: dict | None = None
		self.town_travel = True
		self.saving = True
		self.load_hold_ms: int | None = None
		self.named = True
		self.ship_landing: tuple[int, int] | None = None
		self.warp_targets: set[tuple[int, int]] = set()
		self.entries: set[tuple[int, int]] = set()
		self.opened_doors: list[dict] = []
		# Exit cells a world patch makes or unmakes with a flag: cell to (require_flag or block_flag, flag).
		self.exit_gates: dict[tuple[int, int], tuple[str, str]] = {}
		self.kept_doors: list[tuple[tuple[int, int], str]] = []
		# Further fields of an exit by cell: flags of a door that opens later and how it is drawn while shut.
		self.exit_fields: dict[tuple[int, int], dict] = {}
		self.conveyors: list[dict] = []
		self.platforms: list[dict] = []
		self.reset_flags: list[str] = []
		self.turning: set[int] = set()  # objects whose dialogue always turns them toward the leader, whatever the flags
		self.name_from: set[int] = set()  # map ids FieldRoutine_PlaceName names this map on arrival from
		self.registers_from: set[int] = set()  # map ids an arrival from registers this town (TownFlags_Set)
		self.registered_at_start = False
		self.town_return: dict | None = None
		self.notice_from: list[str] | None = None  # area ids, filled once every area is known
		self.register_from: list[str] | None = None  # flags that clear whenever the party enters an area (game.json reset "area")
		# Objects that took an exit cell of a door: (their talk event, the door's destination and marker).
		self.exit_takers: list[tuple[str, tuple[str, str]]] = []
		self.hooks: list[dict] = []
		self.npc_px: list[tuple[int, int]] = []
		# Objects reached only across their own shop's counter, so they get no hook (place_hooks).
		self.counter_keepers: list[int] = []
		self._regions: dict = {}

	def tile(self, code: int) -> str:
		if code == CODE_WATER:
			return "~"
		if self.map_id in FIELD_MAPS and code in FIELD_TERRAIN:
			return FIELD_TERRAIN[code]
		if code == CODE_COUNTER:
			return COUNTER_TILE
		return "#" if code in SOLID_CODES else "."

	def inside(self, c: tuple[int, int]) -> bool:
		return 0 <= c[0] < self.width and 0 <= c[1] < self.height

	def floor(self, c: tuple[int, int]) -> bool:
		x, y = c
		return 0 <= x < self.width and 0 <= y < self.height and self.rows[y][x] == "."

	def solids(self) -> set[tuple[int, int]]:
		return {tuple(o["at"]) for o in self.chests + self.shops + self.rests + self.ports + self.hooks if "at" in o}

	def regions(self, blocked: set) -> dict[tuple[int, int], int]:
		"""For each free floor cell (not blocked), the size of the walkable region it belongs to."""
		key = (frozenset(blocked), "".join("".join(r) for r in self.rows))
		if key in self._regions:
			return self._regions[key]
		size: dict[tuple[int, int], int] = {}
		self._regions = {key: size}
		for y in range(self.height):
			for x in range(self.width):
				if (x, y) in size or not self.floor((x, y)) or (x, y) in blocked:
					continue
				region, queue = {(x, y)}, deque([(x, y)])
				while queue:
					c = queue.popleft()
					for n in neighbours(c):
						if n not in region and self.floor(n) and n not in blocked:
							region.add(n)
							queue.append(n)
				for c in region:
					size[c] = len(region)
		return size

	def landing_beside(self, spawn: tuple[int, int], exits: set, facing: tuple[int, int]) -> tuple[int, int] | None:
		"""The free floor a party standing on the exit cell `spawn` steps onto: reached across exit cells only,
		in the largest region, then along the facing, then nearest."""
		blocked = exits | self.solids()
		size = self.regions(blocked)
		seen, queue, found = {spawn}, deque([(spawn, 0)]), []
		while queue:
			c, d = queue.popleft()
			for n in neighbours(c):
				if n in seen or not self.floor(n) or d >= 3:
					continue
				seen.add(n)
				if n in size:
					along = n == (spawn[0] + facing[0], spawn[1] + facing[1])
					found.append((-size[n], not along, d, n[1], n[0], n))
				elif n in exits:
					queue.append((n, d + 1))
		return min(found)[-1] if found else None

	def free_near(self, cell: tuple[int, int], exits: set) -> tuple[tuple[int, int] | None, bool]:
		"""Where a script warp to `cell` lands: the cell if it is free floor, else the free neighbour in the
		largest region (convert_events.py names a warp by a marker on its cell or a neighbour), else the
		nearest free floor within three cells. Also whether the result is the cell or a neighbour."""
		blocked = exits | self.solids()
		size = self.regions(blocked)
		if cell in size:
			return cell, True
		# convert_events.py looks below, above, right, then left.
		near = [n for n in ((cell[0], cell[1] + 1), (cell[0], cell[1] - 1), (cell[0] + 1, cell[1]), (cell[0] - 1, cell[1])) if n in size]
		if near:
			return max(near, key=lambda n: size[n]), True
		best = None
		for dy in range(-3, 4):
			for dx in range(-3, 4):
				c = (cell[0] + dx, cell[1] + dy)
				if c in size:
					key = (abs(dx) + abs(dy), -size[c], c[1], c[0])
					if best is None or key < best[0]:
						best = (key, c)
		return (best[1] if best else None), False


def neighbours(c: tuple[int, int]) -> tuple[tuple[int, int], ...]:
	return ((c[0], c[1] - 1), (c[0] + 1, c[1]), (c[0], c[1] + 1), (c[0] - 1, c[1]))


def object_reach(a: Area, px: int, py: int) -> list[tuple[tuple[int, int], tuple[int, int], bool]]:
	"""Where the original talks to an object at (px, py), its position in pixels, from a leader standing on the
	16 px grid: as (the cell the leader faces, the leader's cell, across a counter). Interaction_ChkObjects takes
	an object within 8 px of the point 16 px ahead of the leader, so one between two cells is talked to at
	either; Interaction_ChkObjsSpecial looks 32 px ahead when the cell ahead is a counter (collision $C)."""
	xs = [px // 16] + ([px // 16 + 1] if px % 16 else [])
	ys = [py // 16 + 1] + ([py // 16 + 2] if py % 16 else [])
	out = []
	for t in [(x, y) for y in ys for x in xs]:
		for n in neighbours(t):
			out.append((t, n, False))
			far = (2 * n[0] - t[0], 2 * n[1] - t[1])
			if a.inside(n) and a.codes[n[1]][n[0]] == CODE_COUNTER:
				out.append((n, far, True))
	return out


GRACE_STEPS = 9
STEP_CHANCE_FOOT = 37
STEP_CHANCE_VEHICLE = 33
# FieldObj_InvisibleBlock: an object nothing draws.
INVISIBLE_OBJECTS = {"$74"}
# Field objects load into $40-byte slots from Field_Obj_Secondary, in the map's object order.
FIELD_OBJECTS = 0xFFFFC300
FIELD_OBJECT_SIZE = 0x40


def object_managers(asm: list[str], constants: Path, flags: dict) -> dict[int, list[tuple[int, str, str]]]:
	"""Per MapDataManagerJmpTbl index, the objects its routine clears at map load behind a flag test:
	(object index, "block_flag" when it clears them once the flag is set, "require_flag" while it is not, flag)."""
	addresses = {}
	for line in constants.read_text(errors="replace").splitlines():
		m = re.match(r"^(\w+)\s*=\s*ramaddr\(\$([0-9A-Fa-f]+)\)", line)
		if m:
			addresses[m.group(1)] = int(m.group(2), 16)
	labels = {m.group(1): i for i, line in enumerate(asm) if (m := re.match(r"^(\w+):", line))}
	routines = []
	for line in asm[labels["MapDataManagerJmpTbl"] + 1:]:
		m = re.match(r"\s+bra\.w\s+(\w+)", line)
		if not m:
			break
		routines.append(m.group(1))

	def slot(operand: str) -> int | None:
		m = re.fullmatch(r"\((\$[0-9A-Fa-f]+|\w+)\)(?:\.w)?", operand)
		if not m:
			return None
		address = int(m.group(1)[1:], 16) if m.group(1).startswith("$") else addresses.get(m.group(1))
		if address is None or not FIELD_OBJECTS <= address < FIELD_OBJECTS + 0x40 * FIELD_OBJECT_SIZE:
			return None
		return (address - FIELD_OBJECTS) // FIELD_OBJECT_SIZE

	def run(name: str, held: set) -> tuple[set, list] | None:
		"""The routine played with the flags in `held` set: the object slots it clears and the flags it tests,
		or None when a branch depends on anything but a flag test (positions, map ids)."""
		body = []
		for line in asm[labels[name] + 1:]:
			text = line.split(";", 1)[0].rstrip()
			if re.match(r"^MapDataMan_\w+:", text):
				break
			if text.strip():
				body.append(text)
		if not any(re.search(r"\ba0\b", t) for t in body):
			# Some routines clear through a4 (lea (Field_Obj_Secondary).w, a4 / clr.w (a4)) and never use a0.
			body = [re.sub(r"\ba4\b", "a0", t) for t in body]
		cleared, tested, z, a0, pc, steps = set(), [], None, None, 0, 0
		regs: dict[str, object] = {}  # data registers: a count (moveq) or ("flag", name)

		def target(label: str) -> int | None:
			if label.startswith("+"):
				hits = [i for i in range(pc + 1, len(body)) if body[i] == "+"]
				return hits[len(label) - 1] if len(hits) >= len(label) else None
			if label.startswith("-"):
				hits = [i for i in range(pc - 1, -1, -1) if body[i] == "-"]
				return hits[len(label) - 1] if len(hits) >= len(label) else None
			return next((i for i, t in enumerate(body) if t == label + ":" or t == label), None)

		while pc < len(body):
			steps += 1
			if steps > 10000:
				return None
			text = body[pc]
			nxt = pc + 1
			d0 = regs.get("d0")
			if m := re.match(r"\s+move\.w\s+#((?:EventFlag|TempEveFlag)_\w+),\s*d0$", text):
				regs["d0"] = ("flag", m.group(1))
			elif m := re.match(r"\s+moveq\s+#(\d+),\s*(d[0-7])$", text):
				regs[m.group(2)] = int(m.group(1))
			elif re.search(r"\b(?:EventFlags_Test|TempEveFlags_Test)\b", text):
				if not (isinstance(d0, tuple) and d0[1] in flags):
					return None
				tested.append(flags[d0[1]])
				z = flags[d0[1]] not in held
			elif m := re.match(r"\s+(beq|bne|bra)(?:\.[sw])?\s+(\S+)$", text):
				if m.group(1) != "bra" and z is None:
					return None
				if m.group(1) == "bra" or (z if m.group(1) == "beq" else not z):
					nxt = target(m.group(2))
					if nxt is None:
						return None
			elif m := re.match(r"\s+dbf\s+(d[0-7]),\s*(\S+)$", text):
				# The loop's counter may be any data register (MapDataMan_AirCastleXeAThoul counts six objects in d7).
				if not isinstance(regs.get(m.group(1)), int):
					return None
				regs[m.group(1)] -= 1
				if regs[m.group(1)] != -1:
					nxt = target(m.group(2))
			elif m := re.match(r"\s+lea\s+\$([0-9A-Fa-f]+)\(a0\),\s*a0$", text):
				if a0 is None:
					return None
				a0 += int(m.group(1), 16) // FIELD_OBJECT_SIZE
			elif m := re.match(r"\s+lea\s+(\S+),\s*a0$", text):
				a0 = slot(m.group(1))
			elif m := re.match(r"\s+(?:_?clr\.w|move\.w\s+d0,)\s+(?:\$([0-9A-Fa-f]+))?\(a0\)$", text):
				if text.split()[0].startswith("move") and d0 != 0:
					return None
				if a0 is None:
					return None
				cleared.add(a0 + int(m.group(1) or "0", 16) // FIELD_OBJECT_SIZE)
			elif m := re.match(r"\s+_?clr\.w\s+(\(\S+\)(?:\.w)?)$", text):
				if slot(m.group(1)) is not None:
					cleared.add(slot(m.group(1)))
			elif re.match(r"\s+rts$", text):
				break
			elif re.match(r"\s+(cmp|tst|btst|and|or|sub|add)", text):
				z = None
			pc = nxt
		return cleared, tested

	def gates_by_play(name: str) -> list[tuple[int, str, str]] | None:
		"""Each slot the routine clears, as a require_flag and a block_flag that show it exactly when the routine
		leaves it, found by playing the routine for every setting of the flags it tests; None when that fails."""
		first = run(name, set())
		if first is None:
			return None
		names = []
		for f in first[1]:
			if f not in names:
				names.append(f)
		for _ in range(4):  # flags tested only on some paths
			found = False
			for k in range(1 << len(names)):
				r = run(name, {f for i, f in enumerate(names) if k >> i & 1})
				if r is None:
					return None
				for f in r[1]:
					if f not in names:
						names.append(f)
						found = True
			if not found:
				break
		if len(names) > 8:
			return None
		plays = []
		for k in range(1 << len(names)):
			held = {f for i, f in enumerate(names) if k >> i & 1}
			plays.append((held, run(name, held)[0]))
		out = []
		for obj in sorted(set().union(*(c for _, c in plays))):
			if all(obj in c for _, c in plays):
				continue  # never shown, which no gate says; the object stays as listed
			fits = None
			for need in [None] + names:
				for block in [None] + names:
					if all((obj not in c) == ((need is None or need in h) and (block is None or block not in h)) for h, c in plays):
						fits = (need, block)
						break
				if fits:
					break
			if fits is None:
				return None
			out += [(obj, "require_flag", fits[0])] if fits[0] else []
			out += [(obj, "block_flag", fits[1])] if fits[1] else []
		return out

	out: dict[int, list[tuple[int, str, str]]] = {}
	for index, name in enumerate(routines):
		if name in out or name not in labels:
			continue
		played = gates_by_play(name)
		if played is not None:
			out[index] = played
			continue
		hides, tested, flag, block, base = [], None, None, None, None
		count, loop = 0, None
		for line in asm[labels[name] + 1:]:
			text = line.split(";", 1)[0].rstrip()
			if re.match(r"^MapDataMan_\w+:", text):
				break
			label = re.match(r"^([\w+]+):?$", text)
			if block and label and label.group(1) == block[2]:
				block = None
			if text == "-":
				loop = (len(hides), base)
			elif (m := re.match(r"\s+dbf\s+d0,\s*-$", text)) and loop and base is not None:
				# moveq #n, d0 / - / clr.w (a0) / lea $40(a0), a0 / dbf d0, -: n + 1 objects.
				first, stride = hides[loop[0]:], base - loop[1]
				hides += [(o + stride * k, gate, f) for k in range(1, count + 1) for o, gate, f in first]
				loop = None
			elif m := re.match(r"\s+moveq\s+#(\d+),\s*d0$", text):
				count = int(m.group(1))
			if m := re.match(r"\s+move\.w\s+#((?:EventFlag|TempEveFlag)_\w+),\s*d0", text):
				flag = flags.get(m.group(1))
			elif re.search(r"\b(?:EventFlags_Test|TempEveFlags_Test)\b", text):
				tested = flag
			elif (m := re.match(r"\s+(beq|bne)(?:\.[sw])?\s+(\S+)", text)) and tested:
				block = (tested, "block_flag" if m.group(1) == "beq" else "require_flag", m.group(2))
				tested = None
			elif m := re.match(r"\s+lea\s+(\S+),\s*a0$", text):
				shift = re.fullmatch(r"\$([0-9A-Fa-f]+)\(a0\)", m.group(1))
				base = (base + int(shift.group(1), 16) // FIELD_OBJECT_SIZE) if shift and base is not None else slot(m.group(1))
			elif m := re.match(r"\s+_?clr\.w\s+(?:\$([0-9A-Fa-f]+)|0)?\(a0\)$", text):
				if block and base is not None:
					hides.append((base + int(m.group(1) or "0", 16) // FIELD_OBJECT_SIZE, block[1], block[0]))
		out[index] = hides
	return out


# AdjustGumbiousMap: once EventFlag_DarkForce2 is set, entering the Gumbious entrance from Dezolis lands in Gumbious
# B2 at Map_Start ($3C, $44) (8 px units; the cell under the leader is two rows lower).
LOADER_REDIRECTS = {("gumbious_entrance", "EventFlag_DarkForce2"): ("gumbious_b2", (0x3C, 0x44))}


def layout_swaps(asm: list[str], flags: dict) -> dict[str, list[tuple[str, str, int]]]:
	"""Per MapDataMan_* routine, the layouts it decompresses over the map's while a flag holds (flag, "fg" or "bg",
	ROM address): `move.w #Flag, d0 / jsr (..._Test) / beq.s + / lea (loc_ADDR).l, a0 / lea (Map_Layout_FG).w, a1 /
	jsr (KosDecomp)`, as Garuberk Tower's eyeballs open its walls."""
	out: dict[str, list[tuple[str, str, int]]] = {}
	name = flag = tested = held = source = None
	for line in asm:
		text = line.split(";", 1)[0].rstrip()
		if m := re.match(r"^(MapDataMan_\w+):", text):
			name, flag, tested, held, source = m.group(1), None, None, None, None
			continue
		if name is None:
			continue
		if re.match(r"^\w+:", text) and not text.startswith("loc_") or re.match(r"^\s+rts$", text):
			name = None
			continue
		if m := re.match(r"\s+move\.w\s+#((?:EventFlag|TempEveFlag)_\w+),\s*d0", text):
			flag = flags.get(m.group(1))
		elif re.search(r"\b(?:EventFlags_Test|TempEveFlags_Test)\b", text):
			tested = flag
		elif (m := re.match(r"\s+beq(?:\.[sw])?\s+\S+", text)) and tested:
			held, tested = tested, None
		elif m := re.match(r"\s+lea\s+\(loc_([0-9A-Fa-f]+)\)\.l,\s*a0$", text):
			source = int(m.group(1), 16)
		elif (m := re.match(r"\s+lea\s+\(Map_Layout_(FG|BG)\)\.w,\s*a1$", text)) and source is not None and held:
			out.setdefault(name, []).append((held, m.group(1).lower(), source))
			source = None
	return out


def layout_writes(asm: list[str], flags: dict) -> dict[str, list[tuple[list[str], list[str], str, int, int, int]]]:
	"""Per MapDataMan_* routine, the chunks it writes into the loaded layout under its flag tests: (flags that must be
	set, flags that must be clear, "fg" or "bg", chunk x, chunk y, chunk). A test followed by `beq` past the write
	needs its flag, one followed by `bne` needs it clear; then `move.w #X, d1 / move.w #Y, d2 / moveq #L, d3 /
	jsr (GetMapLayoutOffset) / move.b #C, (a1)` (MapDataMan_MonsenSign takes the danger sign out of Monsen's fence)."""
	out: dict = {}
	name = None
	for line in asm:
		text = line.split(";", 1)[0].rstrip()
		if m := re.match(r"^(MapDataMan_\w+):", text):
			name, need, block, flag, tested, regs = m.group(1), [], [], None, None, {}
			continue
		if name is None:
			continue
		if re.match(r"^\w+:", text) and not text.startswith("loc_") or re.match(r"^\s+(rts|jmp)\b", text):
			name = None
			continue
		if m := re.match(r"\s+move\.w\s+#((?:EventFlag|TempEveFlag)_\w+),\s*d0", text):
			flag = flags.get(m.group(1))
		elif re.search(r"\b(?:EventFlags_Test|TempEveFlags_Test)\b", text):
			tested = flag
		elif (m := re.match(r"\s+(beq|bne)(?:\.[sw])?\s+\S+", text)) and tested:
			(need if m.group(1) == "beq" else block).append(tested)
			tested = None
		elif m := re.match(r"\s+(?:move\.w|moveq)\s+#\$?([0-9A-Fa-f]+),\s*(d[123])$", text):
			regs[m.group(2)] = int(m.group(1), 16)
		elif re.search(r"\bGetMapLayoutOffset\b", text):
			regs["a1"] = (regs.get("d1"), regs.get("d2"), "bg" if regs.get("d3") else "fg")
		elif (m := re.match(r"\s+move\.b\s+#\$?([0-9A-Fa-f]+),\s*\(a1\)$", text)) and regs.get("a1") and None not in regs["a1"]:
			x, y, plane = regs.pop("a1")
			out.setdefault(name, []).append((list(need), list(block), plane, x, y, int(m.group(1), 16)))
	return out


def manager_chunk_writes(motion: dict, asm: list[str], flags: dict) -> dict[str, list[tuple[list[str], list[str], str, int, int, int]]]:
	"""Per MapDataMan_* routine, its chunk writes as layout_writes gives them: (flags that must be set, flags that must
	be clear, plane, chunk x, chunk y, chunk), from the field motion's play of the routines (motion.json `chunk_set`
	effects, offsets, tables and branches read by the interpreter); layout_writes' reading of the code without it."""
	out: dict = {}
	for routine in (motion.get("routines") or {}).get("data_managers", []):
		for e in routine.get("effects", []):
			if e.get("kind") != "chunk_set":
				continue
			if "when_flags" in e:
				if len(e["when_flags"]) != 1:
					continue  # under several settings of its flags: no single condition
				need, block = list(e["when_flags"][0]), []
			else:
				need, block = [e[k] for k in ("require_flag",) if k in e], [e[k] for k in ("block_flag",) if k in e]
			x, y = e["chunk_cell"]
			out.setdefault(routine["label"], []).append(([flags[f] for f in need], [flags[f] for f in block], e["layer"], x, y,
				int(e["chunk"].lstrip("$"), 16)))
	return out or layout_writes(asm, flags)


def manager_list(rom: "Rom", record: dict) -> list[int]:
	"""The map's MapDataManagerJmpTbl indexes ($FFFF-ended words after the palette pointer and the four flag
	bytes; the dump keeps only the first)."""
	if record.get("map_data_manager") is None:
		return []
	palette = struct.pack(">I", int(record["palette"][1:], 16))
	pos = rom.data.find(palette, int(record["rom_offset"][1:], 16))
	if pos < 0:
		return [record["map_data_manager"]]
	pos += 8
	out = []
	while rom.u16(pos) != 0xFFFF:
		out.append(rom.u16(pos))
		pos += 2
	return out


def place_hooks(a: Area, wanted: list[tuple[dict, list[tuple[int, int]], list]], dropped: list[str], doorway: list[str], talk: dict,
		walking: frozenset = frozenset()) -> None:
	"""Put each interact hook on the first of its cells the data check accepts: inside the map, free, with
	floor beside it the party reaches from the area's ways in (the markers exits, ports and the start lead
	to, else every marker). A floor cell is taken only if everything reached before (exits, markers, and the
	floor beside every solid thing) is still reached with it solid, from each way in on its own: a talk point
	stays solid for good, so one that cuts a way in off from the rest of the area is left out. One that comes and
	goes with a flag stands aside for the data check, so it takes its first free cell.

	Each hook also comes with the original's ways to it (object_reach: faced cell, leader's cell, across a
	counter). The session talks only to the faced cell, so once every hook has its cell, a copy of the hook
	goes on each other faced cell the party can stand in front of: the counter in front of an object behind
	it, the other cell an object stands between, the other wall cells of an interaction area's box."""
	markers = set(a.markers.values())
	starts = a.entries or markers
	exits = {tuple(e["at"]) for e in a.exits}
	door_of = {tuple(e["at"]): (e["to"], e["marker"]) for e in a.exits}
	doors: dict = {}
	for cell, door in door_of.items():
		doors.setdefault(door, set()).add(cell)
	solid = a.solids()
	taken = exits | markers | solid

	always = {tuple(e["at"]) for e in a.exits if e.get(EXIT_FIRES) == "always"}
	# A way in under a talk point that comes and goes with a flag (a lift's shut door, which Event_RidingElevator lands
	# the party on and walks it off) is still a way in.
	landed = {tuple(h["at"]) for h in a.hooks if "at" in h and h.get("solid") == "while_active"
		and ("require_flag" in h or "block_flag" in h)} & set(starts)

	def reach(blocked: set, seeds=None) -> set:
		# A step onto an exit cell leaves the area unless it comes from another exit cell of a door (R161), so a party
		# that arrives on a door walks across it and off it.
		seen, done = set(), set()
		todo = [(c, True) for c in (starts if seeds is None else seeds) if a.floor(c) and (c not in blocked or c in landed)]
		while todo:
			c, stays = todo.pop()
			if (c, stays) in done:
				continue
			done.add((c, stays))
			seen.add(c)
			if not stays:
				continue
			todo += [(n, n not in exits or (c in exits and n not in always)) for n in neighbours(c)
				if a.floor(n) and n not in blocked]
		return seen

	def served(seen: set, blocked: set) -> set:
		return {c for c in exits | markers if c in seen} | {c for c in blocked if any(n in seen for n in neighbours(c))}

	def served_from(blocked: set) -> dict:
		return {st: served(reach(blocked, [st]), blocked) for st in starts if a.floor(st) and (st not in blocked or st in landed)}

	def stand(n) -> bool:
		# The party talks from reached floor; it never stands on an exit cell, which leaves the area.
		# An arrival marker on a door's cell is a way in, not a place the data check lets the party stand to talk.
		return n in seen and n not in solid and n not in exits

	seen = reach(solid)
	before = served(seen, solid)
	before_from = served_from(solid)
	counters = {tuple(s["at"]): s["id"] for s in a.shops + a.rests}
	placed = []
	for hook, cells, ways in wanted:
		choice = None
		# A talk point that comes and goes with a flag stands aside for the data check, so it may block a corridor
		# (Hahn and his blocks before the academy basement) and walls nothing off for good.
		comes_and_goes = hook.get("solid") == "while_active" and ("require_flag" in hook or "block_flag" in hook)
		# So does a townsperson who walks about (WANDERER_HOMES_FREE).
		comes_and_goes = comes_and_goes or hook["id"] in walking
		if hook["id"].startswith("npc_"):
			faced = {f for f, p, _ in ways if stand(p)}
			if faced and faced <= counters.keys():
				# A keeper reached only across its own counter: there the original opens the shop (loc_65D12 finds
				# the object's position in the shop table), so its own message is never shown.
				talk["keepers"].append(f"{a.id}: {hook['id']} ({hook['event']}) is reached only across {', '.join(sorted({counters[f] for f in faced}))}, which opens instead")
				a.counter_keepers.append(int(hook["id"].removeprefix("npc_")))
				continue
			# An object whose own cell has no reached floor beside it (a door in a doorway) is talked to at a wall
			# next to it, the cells beside it before the corner ones.
			x, y = cells[0]
			ring = [(x + dx, y + dy) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if (dx or dy) and a.inside((x + dx, y + dy))]
			cells = cells + sorted((c for c in ring if not a.floor(c)), key=lambda c: abs(c[0] - x) + abs(c[1] - y))
		took_exit = None
		for c in cells:
			if (c == cells[0] and c in exits and c not in markers and hook["id"].startswith("npc_")
					and any(stand(n) for n in neighbours(c)) and c not in solid):
				# An object standing on an exit cell (Tyler's grave over the stairs to the hangar) takes that cell
				# when the rest of its door stays reached and nothing else is cut off.
				rest = doors[door_of[c]] - {c}
				exits.discard(c)
				now = served(reach(solid | {c}), solid | {c})
				now_from = served_from(solid | {c})
				exits.add(c)
				if rest & now and not (before - {c} - now) and not any(
						was - {c} - now_from.get(st, set()) for st, was in before_from.items()):
					choice, took_exit, lost = c, c, set()
					break
				continue
			if not a.inside(c) or c in taken or not any(stand(n) for n in neighbours(c)):
				continue
			lost = set()
			if a.floor(c) and not comes_and_goes:
				now = served(reach(solid | {c}), solid | {c}) | {c}
				lost = before - now
				# An object standing in a doorway takes the exit cells beside it that only it reached; the rest
				# of the door stays.
				if any(x not in exits or x not in neighbours(c) or not any(y in now for y in doors[door_of[x]]) for x in lost):
					continue
				now_from = served_from(solid | {c})
				if any(was - lost - {c} - now_from.get(st, set()) for st, was in before_from.items()):
					continue
			choice = c
			break
		if choice is None:
			dropped.append(f"{a.id}: {hook['id']} ({hook['event']}) at {list(cells[0])}: no free cell beside floor the party reaches that blocks nothing")
			continue
		hook["at"] = list(choice)
		a.hooks.append(hook)
		placed.append((hook, ways, comes_and_goes))
		if took_exit:
			doorway.append(f"{a.id}: {hook['id']} ({hook['event']}) stands on the exit cell {list(took_exit)}, which it takes; the rest of the door stays")
			a.exit_takers.append((hook["event"], door_of[took_exit]))
			a.exits = [e for e in a.exits if tuple(e["at"]) != took_exit]
			exits.discard(took_exit)
			doors[door_of[took_exit]].discard(took_exit)
			seen = reach(solid | {took_exit})
			before_from = served_from(solid | {took_exit})
		if lost:
			doorway.append(f"{a.id}: {hook['id']} ({hook['event']}) at {list(choice)} stands in a doorway; the exit cells {sorted(list(x) for x in lost)} only it reached are left out")
			a.exits = [e for e in a.exits if tuple(e["at"]) not in lost]
			exits -= lost
			taken -= lost
		taken.add(choice)
		if comes_and_goes:
			continue
		solid.add(choice)
		if a.floor(choice):
			seen = reach(solid)
			before_from = served_from(solid)
		before = served(seen, solid)

	def holder(c) -> str:
		if c in counters:
			return counters[c]
		if c in exits:
			return "an exit"
		if c in markers:
			return "a marker"
		return next((o["id"] for o in a.chests + a.ports + a.hooks if tuple(o.get("at", ())) == c), "a solid thing")

	# The original's other ways to each hook: a copy on each other faced cell, in the order the hooks took cells.
	copies: dict[str, list[tuple[int, int]]] = {}
	missed: dict[str, list[str]] = {}
	counts_across = [0]
	for hook, ways, comes_and_goes in placed:
		npc = hook["id"].startswith("npc_")
		for f in dict.fromkeys(f for f, p, _ in ways if stand(p)):
			if f == tuple(hook["at"]):
				continue
			why = None
			if not a.inside(f):
				why = "off the map"
			elif f in taken:
				why = f"held by {holder(f)}"
			elif a.floor(f) and not npc:
				# An interaction area's floor stays walkable, as in the original.
				why = "floor of the box"
			elif a.floor(f) and not comes_and_goes:
				now = served(reach(solid | {f}), solid | {f}) | {f}
				now_from = served_from(solid | {f})
				if before - now or any(was - {f} - now_from.get(st, set()) for st, was in before_from.items()):
					why = "floor that would cut a way off"
			if why:
				missed.setdefault(hook["id"], []).append(f"{list(f)} {why}")
				continue
			across = [p for g, p, over in ways if g == f and over and stand(p)]
			if across and a.inside(f) and a.rows[f[1]][f[0]] == COUNTER_TILE and any(
					(2 * f[0] - p[0], 2 * f[1] - p[1]) == tuple(hook["at"]) for p in across):
				# The counter passes interaction to the hook straight behind it.
				counts_across[0] += 1
				continue
			hook.setdefault(HOOK_CELLS, []).append(list(f))
			copies.setdefault(hook["id"], []).append(f)
			taken.add(f)
			if comes_and_goes:
				continue
			solid.add(f)
			if a.floor(f):
				seen = reach(solid)
				before_from = served_from(solid)
			before = served(seen, solid)

	# What the original reaches against what the hooks reach, the leader standing on reached floor facing the hook.
	counts = talk["counts"]
	counts["ways_by_marked_counter"] += counts_across[0]
	for hook, ways, _ in placed:
		kind = "objects" if hook["id"].startswith("npc_") else "tiles" if hook["id"].startswith("tile_") else "spots"
		pairs = {(f, p, across) for f, p, across in ways if stand(p)}
		mine = {tuple(hook["at"])} | set(copies.get(hook["id"], []))
		counts[kind] += 1
		where = f"{a.id}: {hook['id']} ({hook['event']})"
		if not ways:
			counts[f"{kind}_half_plane"] += 1
			continue
		if not pairs:
			counts[f"{kind}_unreached_in_original"] += 1
			talk["unreached_in_original"].append(f"{where} at {hook['at']}: the original reaches it from no floor the party reaches here")
			continue
		counts[f"{kind}_ways"] += len(pairs)
		counts[f"{kind}_ways_across_counter"] += sum(1 for _, _, across in pairs if across)
		counts[f"{kind}_ways_by_first_cell"] += sum(1 for f, _, _ in pairs if f == tuple(hook["at"]))
		counts[f"{kind}_ways_by_copies"] += sum(1 for f, _, _ in pairs if f in mine and f != tuple(hook["at"]))
		left = sorted({f for f, _, _ in pairs if f not in mine})
		if tuple(hook["at"]) not in {f for f, _, _ in pairs}:
			counts[f"{kind}_first_cell_off_reach"] += 1
			talk["off_reach"].append(f"{where} at {hook['at']}: the original talks at {sorted(list(f) for f in {f for f, _, _ in pairs})}")
		if left:
			counts[f"{kind}_partly_reached"] += 1
			talk["missed"].append(f"{where}: {'; '.join(missed.get(hook['id'], [str(list(f)) for f in left]))}")
		else:
			counts[f"{kind}_fully_reached"] += 1
		for f in copies.get(hook["id"], []):
			across = any(across for g, _, across in pairs if g == f)
			kind_copy = "counter" if across else "other_cell" if hook["id"].startswith("npc_") else "box"
			counts[f"copies_{kind_copy}"] += 1
			talk["copies"].append(f"{where}: {kind_copy} {list(f)}")


def chests_opened_at_start(asm: list[str]) -> set[int]:
	"""Chest flags a new game sets (loc_44414 copies a table to Chest_Flags): bit 7 of byte 0 is flag 0, as
	ChestFlags_Test reads them."""
	for i, line in enumerate(asm):
		if re.match(r"\s*lea\s+\(Chest_Flags\)\.w,\s*a1", line):
			m = re.match(r"\s*lea\s+\((\w+)\)(?:\.l)?,\s*a0", asm[i - 1])
			if not m:
				continue
			start = next(j for j, ln in enumerate(asm) if ln.startswith(m.group(1) + ":"))
			data = []
			for ln in asm[start + 1:]:
				words = re.match(r"\s*dc\.w\s+([^;]*)", ln)
				if not words:
					break
				for w in words.group(1).split(","):
					v = int(w.strip().lstrip("$"), 16)
					data += [v >> 8, v & 0xFF]
			return {n for n in range(len(data) * 8) if data[n >> 3] & (0x80 >> (n & 7))}
	raise SystemExit("ps4.asm: no table copied to Chest_Flags")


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
	ap.add_argument("--text", type=Path, default=REPO / "source-material" / "import" / "text", help="convert_text.py output: which objects have something to say")
	ap.add_argument("--motion", type=Path, default=REPO / "source-material" / "import" / "motion" / "motion.json", help="the original's field motion (moving platforms, walkers)")
	args = ap.parse_args()

	handoff = args.dump / "out" / "handoff"
	constants = args.disasm / "ps4.constants.asm"
	map_names = read_constants(constants, "MapID")
	item_names = read_constants(constants, "ItemID")
	music_names = read_constants(constants, "MusicID")
	flags = flag_names(constants)
	map_ids = {name: map_id for map_id, name in map_names.items()}
	asm = (args.disasm / "ps4.asm").read_text(errors="replace").splitlines()
	rom = Rom(args.dump, args.rom)
	ids = Ids(item_names, rom.item_names(), args.core)
	shops_json = json.loads((handoff / "shops.json").read_text())
	inventories = {s["shop_index"]: [i["id"] for i in s["items"]] for s in shops_json["shops"]}

	walkers = object_walkers(asm)
	walkers.update(motion_walkers(json.loads(args.motion.read_text()) if args.motion.is_file() else {}))
	walking_types = set(walkers) if WANDERING_TOWNSPEOPLE and WANDERER_HOMES_FREE else set()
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
		areas[map_id].load_hold_ms = rom.load_hold_ms(map_id)

	report: dict = {"skipped_maps": skipped, "dropped": [], "approximated": [], "spawn_moved_off_exit": [], "spawn_on_door": [], "town_returns": []}

	# The world maps' chunk patches, as changes by flag. A door that appears or goes (a cell turning into or
	# out of a map-change cell on floor) cannot follow a flag: the static door stays.
	for map_id, label in WORLD_PATCH_TABLES.items():
		a = areas[map_id]
		table = rom.load_chunk_table(rom.data, map_id)
		for flag, writes in world_patches(asm, label):
			changed: dict[str, list[list[int]]] = {}
			doors = []
			for cx, cy, chunk in writes:
				for dy in (0, 1):
					for dx in (0, 1):
						x, y = cx * 2 + dx, cy * 2 + dy
						old, new = a.codes[y][x], chunk_code(table, chunk, dx, dy)
						if a.tile(new) != a.tile(old):
							changed.setdefault(a.tile(new), []).append([x, y])
						elif (old == CODE_MAP_CHANGE) != (new == CODE_MAP_CHANGE):
							doors.append([x, y])
			for tile, cells in changed.items():
				a.changes.append({"flag": flags[flag], "tile": tile, "cells": cells})
			# Door cells the patch keeps beside floor it opens (Gumbious's crater after Dark Force 2).
			opened = {tuple(c) for t, cells in changed.items() if t != "#" for c in cells}
			opened |= {tuple(c) for c in doors if a.codes[c[1]][c[0]] == CODE_MAP_CHANGE}
			for cx, cy, chunk in writes:
				for dy in (0, 1):
					for dx in (0, 1):
						x, y = cx * 2 + dx, cy * 2 + dy
						if a.codes[y][x] == CODE_MAP_CHANGE == chunk_code(table, chunk, dx, dy) and any(
								n in opened for n in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1))):
							a.kept_doors.append(((x, y), flag))
			if doors:
				appears = a.codes[doors[0][1]][doors[0][0]] != CODE_MAP_CHANGE
				for x, y in doors:
					a.exit_gates[(x, y)] = ("require_flag" if appears else "block_flag", flags[flag])
					# Before it appears or after it goes, the cell is the floor the patch leaves: drawn as the map has it.
					a.exit_fields[(x, y)] = {EXIT_CLOSED_TILE: "normal"}

	conveyor_belts(asm, rom, areas, flags, map_ids, report)
	motion = json.loads(args.motion.read_text()) if args.motion.is_file() else {}
	moving_platforms(motion, areas, report)

	# Layouts a map data manager swaps in while a flag holds (Garuberk Tower's eyeballs), as changes by flag on the
	# layer the party walks on.
	swaps = layout_swaps(asm, flags)
	writes = manager_chunk_writes(motion, asm, flags)
	# Flag ids are story order (motion/managers.py): of several flags a write needs, the highest is set last.
	flag_order = {name: k[1] for k, name in flags.items() if isinstance(k, tuple) and k[0] == "EventFlag"}
	routine_names = []
	for line in asm[next(i for i, l in enumerate(asm) if l.startswith("MapDataManagerJmpTbl:")) + 1:]:
		m = re.match(r"\s+bra\.w\s+(\w+)", line)
		if not m:
			break
		routine_names.append(m.group(1))
	report["layout_swaps"] = []
	for a in areas.values():
		layer = rom.walk_layer(a.map_id) if a.map_id not in WORLD_MAPS else None
		for index in manager_list(rom, a.record):
			name = routine_names[index] if index < len(routine_names) else None
			for flag, plane, addr in swaps.get(name, []):
				if plane != layer:
					continue
				alt = rom.walk_codes(a.map_id, addr)
				changed: dict[str, list[list[int]]] = {}
				for y, row in enumerate(a.codes):
					for x, old in enumerate(row):
						new = alt[y][x] if y < len(alt) and x < len(alt[y]) else old
						if a.tile(new) != a.tile(old):
							changed.setdefault(a.tile(new), []).append([x, y])
				for tile, cells in changed.items():
					a.changes.append({"flag": flag, "tile": tile, "cells": cells})
				report["layout_swaps"].append(f"{a.id}: {name} {flag} {sum(len(c) for c in changed.values())} cells")
			# Chunks it writes while its flags hold, as changes by flag: from the flag it needs (of several, the last set),
			# until the flag that stops it; a write under no flag is the map at every load. Cells of the walk layer
			# take the chunk's collision, the other plane's cells keep theirs (`tile` None, filled with the map's tile
			# as written out) so the change's picture shows the write.
			groups: dict[tuple, list] = {}
			for need, block, plane, cx, cy, chunk in writes.get(name, []) if name in LAYOUT_WRITES and layer else ():
				groups.setdefault((max(need, key=lambda f: flag_order.get(f, -1)) if need else None, tuple(block)), []).append((plane, cx, cy, chunk))
			table = rom.load_chunk_table(rom.data, a.map_id) if groups else None
			for (need, block), chunks in groups.items():
				if len(block) > 1:
					report["layout_swaps"].append(f"{a.id}: {name} until any of {', '.join(block)}: not converted")
					continue
				until = block[0] if block else None
				key = need or (f"!{until}" if until else None)
				a.layout_art.append({"key": key, "writes": [list(w) for w in chunks]})
				turned: dict[str | None, list[list[int]]] = {}
				for plane, cx, cy, chunk in chunks:
					for dy in (0, 1):
						for dx in (0, 1):
							x, y = cx * 2 + dx, cy * 2 + dy
							if not a.inside((x, y)):
								continue
							old = a.codes[y][x]
							new = chunk_code(table, chunk, dx, dy) if plane == layer else old
							if key is None:
								if new != old:
									a.codes[y][x] = new
									a.rows[y][x] = a.tile(new)
									if old == CODE_MAP_CHANGE:
										a.locked_doors.add((x, y))
								continue
							tile = a.tile(new) if a.tile(new) != a.tile(old) else None
							turned.setdefault(tile, []).append([x, y])
							if tile == "." and need:
								a.written_floor[(x, y)] = (need, until)
							if old == CODE_MAP_CHANGE != new:
								# The door is there only while the write is not: its exit opens with the flag that stops the
								# write, or shuts with the flag the write needs.
								if until and not need:
									a.exit_gates[(x, y)] = ("require_flag", until)
								elif need and not until:
									a.exit_gates[(x, y)] = ("block_flag", need)
								else:
									report["layout_swaps"].append(f"{a.id}: {name} door cell ({x}, {y}): the write needs a flag and stops at another")
									continue
								a.exit_fields[(x, y)] = {EXIT_CLOSED_TILE: "normal"}
				for tile, cells in turned.items():
					a.changes.append({**({"flag": need} if need else {}), **({CHANGE_UNTIL: until} if until else {}), "tile": tile, "cells": cells})
				report["layout_swaps"].append(f"{a.id}: {name} {len(chunks)} chunks from {need or 'the start'} until {until or 'never'}: "
					f"{sum(len(c) for t, c in turned.items() if t)} cells turned")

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
				if not cells and kind_key == "doors" and set(box) & a.locked_doors:
					report["dropped"].append(f"{where}: a map data manager walls its door at every load")
					continue
				if not cells and t["align"] in RANGE_BOXES:
					cells = [c for c in box if a.floor(c)]
					if not cells:
						cells = [c for c in box if a.codes[c[1]][c[0]] in SOLID_CODES and a.codes[c[1]][c[0]] != CODE_WATER]
						for x, y in cells:
							a.rows[y][x] = "."
						if cells:
							report["approximated"].append(f"{where}: no walkable trigger cell in the static layout; opened {[list(c) for c in cells]} to floor")
							a.opened_doors.append({"cells": [list(c) for c in cells], "to": dest.id})
					elif kind_key == "doors":
						report["approximated"].append(f"{where}: no map-change cell; the floor of its box {[list(c) for c in cells]} is the exit")
				if not cells:
					report["dropped"].append(f"{where}: no usable cell in range {t['align']}")
					continue
				data.append({"cells": cells, "to": dest, "spawn": feet(t["spawn_x"], t["spawn_y"]), "facing": t["spawn_facing"], "where": where,
					"align": t.get("spawn_align", 0)})

	# The spaceship's ports, on the boarding row, landing on loc_64B5A's cell.
	landings = {m: (x // 2, y // 2 + 1) for m, x, y in asm_table(asm, SHIP_LANDINGS, map_ids)}
	# FieldRoutine_PlaceName shows the name window on arrival at these maps (from the map its table pairs with each);
	# elsewhere the original names nothing.
	named = place_name_maps(asm, map_ids)
	pairs = place_name_pairs(asm, map_ids)
	for a in areas.values():
		a.named = a.map_id in named
		a.name_from = {prev for prev, _ in pairs.get(a.map_id, [])}
		a.registers_from = {prev for prev, byte in pairs.get(a.map_id, []) if byte < 0x80}
	# The new game sets Town_Flags (loc_44414: $8000, the first town, Piata): those towns are on the return list from the
	# start (game.json start_towns, R190).
	start_towns = new_game_towns(asm)
	for a in areas.values():
		if any(byte in start_towns for _, byte in pairs.get(a.map_id, [])):
			a.registered_at_start = True
	# The Escapipe's way out of each dungeon map (its header's Dungeon_Teleport_Index). A dungeon whose header names
	# none keeps the index FieldRoutine_PlaceName set at its way in (the Valley Maze, the Passageway): the entrance's
	# own entry, else the one of the headerless dungeon maps it is reached through.
	teleports = dungeon_teleports(asm, map_ids)
	entered = place_name_escapipes(asm, map_ids)
	inherited: dict[int, int] = {}
	for a in areas.values():
		if a.kind != "dungeon" or a.record["dungeon_teleport"] is not None:
			continue
		seen, todo = {a.map_id}, deque([a])
		while todo:
			b = todo.popleft()
			if b.map_id in entered:
				inherited[a.map_id] = entered[b.map_id]
				break
			for e in b.door_exits + b.edge_exits:
				c = e["to"]
				if c.map_id not in seen and c.kind == "dungeon" and c.record["dungeon_teleport"] is None:
					seen.add(c.map_id)
					todo.append(c)
	for a in areas.values():
		index = a.record["dungeon_teleport"] or inherited.get(a.map_id, 0)
		place = teleports[index] if a.kind == "dungeon" and 0 < index < len(teleports) else None
		dest = areas.get(place[0]) if place else None
		# ProcessTownTeleportData refuses Ryuka and the Telepipe while Dungeon_Teleport_Index or the header's
		# Town_Teleport_Flag is set.
		a.town_travel = not (index or a.record["town_teleport"])
		a.saving = not index and a.name not in NO_SAVE_MAPS
		if dest:
			# The place is the door the party leaves by; it lands on the floor beside it, as a warp there does.
			door_cells = {c for e in dest.door_exits + dest.edge_exits for c in e["cells"]}
			at, _ = dest.free_near((place[1] // 2, place[2] // 2 + 1), door_cells)
			if at:
				a.dungeon_exit = {"area": dest.id, "at": list(at), "facing": FACINGS.get(place[3], "south")}
		if a.kind == "dungeon" and index and not a.dungeon_exit:
			report["dropped"].append(f"{a.id}: Escapipe place {index} ({place}) is no place to land on")
	for a in areas.values():
		if a.name in SHIP_PORTS:
			at, flag = SHIP_PORTS[a.name]
			a.ports.append({"id": f"{a.id}_ship", "at": list(at), "marker": "ship", "flag": flags[flag]})
			if a.name in SHIP_PORT_CLOSES:
				# loc_63EF2: once Lashiec falls the menu's mask leaves the Air Castle out.
				a.ports[-1]["block_flag"] = flags[SHIP_PORT_CLOSES[a.name]]
			a.ship_landing = landings[a.map_id]

	# Arrival cells. Spawning on a cell that is itself an exit would leave the party stuck on it. A spawn on an
	# exit (the door the party came through) moves to the free floor next to it that opens on the largest
	# part of the map, which is the side the door leads into; any other spawn off floor moves along the spawn
	# facing, then to the nearest free floor.
	exit_cells = {m: {c for e in a.door_exits + a.edge_exits for c in e["cells"]} for m, a in areas.items()}
	steps = {0: (0, 1), 4: (0, -1), 8: (1, 0), 0xC: (-1, 0)}
	run_table = [m.group(1) for m in (re.match(r"\s*bra\.w\s+(\w+)", line) for line in asm[next(
		(i for i, line in enumerate(asm) if line.startswith("RunEventsJmpTbl:")), len(asm)) + 1:][:64]) if m]
	lift_maps = {m for m in areas if ELEVATOR_RUN_EVENT in run_table and run_table.index(ELEVATOR_RUN_EVENT) in
		rom.parse_map(rom.data, m).run_event_poll_ids} if RIDING_ELEVATOR else set()
	report["lift_arrivals"] = []
	lift_landings: set[tuple[str, tuple[int, int]]] = set()
	for a in areas.values():
		for e in a.door_exits + a.edge_exits:
			dest = e["to"]
			spawn = e["spawn"]
			taken_cells = exit_cells[dest.map_id]
			free = lambda c: dest.floor(c) and c not in taken_cells and c not in dest.solids()  # noqa: E731
			target = spawn if free(spawn) else None
			lift_doors = {tuple(c) for d in dest.opened_doors for c in d["cells"]}
			if (target is None and a.map_id in lift_maps and spawn in lift_doors and dest.floor(spawn) and spawn not in dest.solids()
					and set(e["cells"]) <= {tuple(c) for d in a.opened_doors for c in d["cells"]}):
				# A lift's door: the party lands on the door it rides to, and the arrival event walks it out.
				target = spawn
				e["lift"] = True
				lift_landings.add((dest.id, spawn))
				report["lift_arrivals"].append(f"{e['where']}: lands on the lift door {list(spawn)} in {dest.id}")
			if (target is None and SPAWN_ON_DOOR and spawn in taken_cells and dest.floor(spawn) and spawn not in dest.solids()
					and spawn not in {tuple(c) for d in dest.opened_doors for c in d["cells"]}):
				# The original lands the party on the door it came through, which fires only once the leader steps off
				# and back on (the engine's arrival does not fire the exit it lands on either). A door shut until a talk
				# or a flag gets a talk point on that cell, so its spawn moves off as before.
				target = spawn
				report["spawn_on_door"].append(f"{e['where']}: lands on its door cell {list(spawn)} in {dest.id}")
			if target is None and spawn in taken_cells:
				target = dest.landing_beside(spawn, taken_cells, steps.get(e["facing"], (0, 1)))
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
	opened = chests_opened_at_start(asm)
	flag_owner: dict[str, str] = {}
	for a in areas.values():
		for n, c in enumerate(a.record["chests"], 1):
			cid = f"{a.id}_chest_{n}"
			at = feet(c["x_tile"], c["y_tile"])
			if not a.floor(at) or at in a.solids():
				report["dropped"].append(f"{cid}: cell {list(at)} is not free floor")
				continue
			if (a.name, c["chest_flag"]) in NOT_CHESTS:
				report["dropped"].append(f"{cid}: {NOT_CHESTS[(a.name, c['chest_flag'])]}")
				continue
			if c["chest_flag"] in opened:
				report["dropped"].append(f"{cid}: chest flag {c['chest_flag']:#04x} is set by a new game, so the chest is open and empty from the start")
				continue
			flag = f"chest.{c['chest_flag']:02x}"
			if flag in flag_owner:
				report["approximated"].append(f"{cid}: chest flag {c['chest_flag']:#04x} is shared with {flag_owner[flag]}; this one uses {flag}.{a.id}")
				flag = f"{flag}.{a.id}"
			flag_owner[flag] = cid
			# The chest window names a white chest (one found in plants, the record's first byte) a box (loc_66B80).
			chest = {"id": cid, "at": list(at), "flag": flag, "kind": "box" if c.get("white") else "chest"}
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
		keeper = rom.keeper(sid, kind, number)
		a.keepers.append(keeper)
		if kind == 0:
			# Win_ShopMessage multiplies the inn's price by Win_Char_Num, the party's size.
			a.rests.append({"id": sid, "at": list(at), "cost": rom.inn_price(number), REST_PER_MEMBER: True, POINT_VOICE: keeper["lines"]})
		else:
			stocked[map_id].add(number)
			a.shops.append({"id": sid, "at": list(at), SHOP_KIND: rom.shop_kind(kind, number), "stock": [ids.item(i)[1] for i in inventories.get(number, [])], POINT_VOICE: keeper["lines"]})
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
			a.shops.append({"id": sid, "at": list(at), SHOP_KIND: rom.shop_kind(1, number), "stock": [ids.item(i)[1] for i in inventories.get(number, [])]})
	for a, kind, number in script_only:
		if kind == 0:
			keeper = rom.keeper(f"{a.id}_inn_{number}", kind, number)
			a.keepers.append(keeper)
			a.rests.append({"id": f"{a.id}_inn_{number}", "cost": rom.inn_price(number), REST_PER_MEMBER: True, POINT_VOICE: keeper["lines"]})
		elif number not in stocked[a.map_id]:
			a.shops.append({"id": f"{a.id}_shop_{number}", SHOP_KIND: rom.shop_kind(kind, number), "stock": [ids.item(i)[1] for i in inventories.get(number, [])]})

	# Script warps and the ship's landings need a marker on their cell or next to it.
	report["warp_markers"] = []
	for a in areas.values():
		if a.ship_landing:
			at, _ = a.free_near(a.ship_landing, exit_cells[a.map_id])
			a.port_markers["ship"] = at
	for map_id, cell, where in script_warps(asm, map_ids):
		a = areas.get(map_id)
		if a is None:
			continue
		at, near = a.free_near(cell, exit_cells[map_id])
		if at is None:
			report["dropped"].append(f"warp to {a.id} {list(cell)} ({where}): no free floor near it")
			continue
		if not near:
			report["warp_markers"].append(f"warp to {a.id} {list(cell)} ({where}): no free floor on or next to it; marker at {list(at)}, which convert_events.py does not match")
		a.warp_targets.add(at)

	# Map variants: the base map's way in from the world map, on the same cell of the variant.
	variant_hooks = []
	for base_name, variant_name, flag, routine in VARIANTS:
		base = next(a for a in areas.values() if a.name == base_name)
		variant = next(a for a in areas.values() if a.name == variant_name)
		door = next(d for w in WORLD_MAPS for d in areas[w].door_exits + areas[w].edge_exits if d["to"] is base and "target" in d)
		at, _ = variant.free_near(door["target"], exit_cells[variant.map_id])
		variant.warp_targets.add(at)
		variant_hooks.append((base, variant, flags[flag], at, routine))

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
		# RunRandomBattles: a battle on a roll each step, no step at which one must come, and no roll while any cell
		# around the leader is an exit. The timer at $FFFFECE4, set to 10 on entering a map, counts the steps down and
		# rolls once it reaches 0, so the first roll is on the 10th step: 9 steps of grace. loc_585C8 sets the timer to
		# 10 again as every battle starts. The rates are the ones measured on the cartridge (verify/encounters.py:
		# 1 in 37.3 per step on foot, 1 in 32.6 over the three vehicles).
		# A step in the ring returns before the countdown too: it counts no grace step.
		rules = {"grace_steps": GRACE_STEPS, "grace_after_battle": True, "step_chance": STEP_CHANCE_FOOT,
			"vehicle_step_chance": STEP_CHANCE_VEHICLE, "safe_near_exits": "doors_around", "grace_near_exits": False}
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
			top = BATTLES_BELOW[a.name] // 16 + 2 if a.name in BATTLES_BELOW else 0
			a.zones.append({"id": f"group_{group}", "from": [0, top], "to": [a.width - 1, a.height - 1], "table": table(group), "random": rules})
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
			ins[a.map_id].update(a.warp_targets)
			for e in a.door_exits + a.edge_exits:
				if e["cells"]:
					ins[e["to"].map_id].add(e["target"])
		return ins

	def prune_exits() -> None:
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
				seeds = set(reached)
				queue = deque(reached)
				while queue:
					c = queue.popleft()
					# A way in standing on a door's cell (the party lands on the door it came through) leads on.
					if c in terminal and c not in seeds:
						continue
					for n in ((c[0], c[1] - 1), (c[0] + 1, c[1]), (c[0], c[1] + 1), (c[0] - 1, c[1])):
						# Floor a map data manager's chunk write opens while its flag holds leads on (Monsen's fence).
						if n not in reached and (a.floor(n) or n in a.written_floor) and n not in blocked:
							reached.add(n)
							queue.append(n)
				for e in a.door_exits:
					e["cells"] = [c for c in e["all_cells"] if c in reached] or e["all_cells"]
				for e in a.edge_exits:
					e["cells"] = [c for c in e["all_cells"] if c in reached]

	prune_exits()
	ins = entrances()
	redirects: list = []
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
				if e in a.edge_exits:
					# Map_Transition_Data_1 (MapTransTile_Normal) fires on any step; a door (MapTransTile_MapChange) only
					# on a step from a cell that is no door, the game.json default (R161).
					a.exits[-1][EXIT_FIRES] = "always"
				if e.get("lift"):
					a.exits[-1][EXIT_ARRIVAL_STEP] = "south"
					a.exits[-1][EXIT_ARRIVAL_EVENT] = ELEVATOR_ARRIVAL
					a.exits[-1][EXIT_SOUND] = ELEVATOR_SOUND
				if FOLLOWERS_BY_ALIGN.get(e["align"]):
					# The record's Map_Start_Char_Align: where the members stand from the leader on arrival (R185).
					a.exits[-1][EXIT_FOLLOWERS] = FOLLOWERS_BY_ALIGN[e["align"]]
		for e in a.edge_exits:
			if not e["cells"] and e["all_cells"]:
				report["dropped"].append(f"{a.id} edge exit to {e['to'].id}: none of its {len(e['all_cells'])} cells can be walked to")
		# A door the patch shrinks (Gumbious's entrance after Dark Force 2) stays a way in, its gates dropped: the cells
		# it stops being a door on stay floor in the original, which a closed exit cannot be, and they ring the cells it
		# keeps, so closing them would wall the door off. Where the loader then sends the party elsewhere, the
		# destination gets a load hook that warps there.
		for c, flag in a.kept_doors:
			door = next((e for e in a.door_exits if c in e["all_cells"]), None)
			if door is None:
				continue
			for cell in door["all_cells"]:
				a.exit_gates.pop(cell, None)
				a.exit_fields.pop(cell, None)
			if (door["to"].id, flag) in LOADER_REDIRECTS and (door["to"], flag) not in {(r[0], r[3]) for r in redirects}:
				target, (x8, y8) = LOADER_REDIRECTS[(door["to"].id, flag)]
				redirects.append((door["to"], next(t for t in areas.values() if t.id == target), (x8 // 2, y8 // 2 + 2), flag))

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
	# Areas reached only by ship (Rykros, Zelan, Kuran, the Air Castle): each group of linked areas is a region of its
	# own, named by its field map or by its port's area, so a town's interior offers the towns of its group (R188).
	for m in sorted(areas):
		if m in region_of or areas[m].name in UNLISTED:
			continue
		group, todo = {m}, deque([m])
		while todo:
			x = todo.popleft()
			for n in links[x]:
				if n not in group and n not in region_of:
					group.add(n)
					todo.append(n)
		name = next((areas[g].id for g in sorted(group) if g in FIELD_MAPS), None) or next(
			(areas[g].id for g in sorted(group) if areas[g].name in SHIP_PORTS), areas[m].id)
		for g in group:
			region_of[g] = name
	for a in areas.values():
		a.region = region_of.get(a.map_id)
	for w in WORLD_MAPS:
		for d in areas[w].door_exits:
			dest = d["to"]
			if dest.kind == "town" and dest.arrival is None and d["cells"]:
				dest.arrival = marker_name(d["target"])
	if TOWN_RETURNS:
		for places, world in TELEPORT_TABLES.items():
			for town, x, y in asm_table(asm, places, map_ids):
				# The Telepipe's landing faces south (Map_Start_Facing_Dir 0) with the members on the leader.
				if areas[town].kind == "town" and areas[town].arrival:
					areas[town].town_return = {"area": areas[map_ids[world]].id, "at": list(feet(x // 2, y // 2)), "facing": FACINGS[0]}
					report["town_returns"].append(f"{areas[town].id}: {areas[map_ids[world]].id} {feet(x // 2, y // 2)}")

	# Objects and interaction areas, as extras.json lists them and convert_events.py numbers their events.
	for a in areas.values():
		r = a.record
		a.npcs = [
			{"at": list(feet(o["x_tile"] // 2, o["y_tile"] // 2)), "object": f"${o['type_id']:X}", "routine": f"${o['sub_id']:X}", "dialogue": o["tile_props"], "facing": FACINGS.get(o["facing"], o["facing"])}
			for o in r["objects"]
		]
		a.npc_px = [(o["x_tile"] * 8, o["y_tile"] * 8) for o in r["objects"]]
		a.interactions = [
			{"at": list(feet(i["x_tile"] // 2, i["y_tile"] // 2)), "range": i["range_index"], "flag_type": ["story", "chest", "temp"][i["event_type"]] if i["event_type"] < 3 else i["event_type"], "flag": i["event_flag"], "type": ["dialogue", "item", "event", "dialogue2", "money", "shop", "battle"][i["interaction_type"]] if i["interaction_type"] < 7 else i["interaction_type"], "index": i["interaction_index"]}
			for i in r["interactions"]
			if i["interaction_type"] != 5
		]

	door_spots, door_events = shut_doors(areas, flags, report, lift_landings)
	# A chest under an interaction area that runs an event with the chest's own flag (the four skills the party
	# finds: Event_Phonon, Event_Hijammer, Event_Burstroc, Event_PosiBolt) is never opened as a chest: the area
	# answers first, plays the chest's sound and sets its flag. Its talk point takes the cell.
	report["chests_under_events"] = []
	for a in areas.values():
		for it in a.interactions:
			if it["type"] != "event" or it["flag_type"] != "chest":
				continue
			w, h = RANGE_BOXES.get(it["range"], (1, 1))
			box = {(it["at"][0] + dx, it["at"][1] + dy) for dy in range(h) for dx in range(w)}
			under = [c for c in a.chests if c["flag"] == f"chest.{it['flag']:02x}" and tuple(c["at"]) in box]
			for c in under:
				a.chests.remove(c)
				# Still drawn: the event opens its lid (Event_UpdateObjFacing 4) as the chest's flag is set, and shuts it
				# again (facing 0) where it clears the flag (Event_Phonon without Demi). extras.json `event_chests`.
				a.event_chests.append({k: c[k] for k in ("id", "at", "flag")})
				report["chests_under_events"].append(f"{c['id']} at {c['at']}: the interaction area's event {it['index']:#x} runs there instead")

	# Hooks: a talk point per object (event npc.<area>.<n>) and per interaction area (spot.<area>.<n>), the
	# names convert_events.py gives their events; the map variants' load hooks (map.variant.<area>).
	report["hooks_not_placed"] = []
	report["talk_reach"] = {"counts": Counter(), "keepers": [], "copies": [], "missed": [], "off_reach": [], "unreached_in_original": []}
	report["hooks_without_talk"] = 0
	keymap = json.loads((args.text / "keymap.json").read_text()) if (args.text / "keymap.json").is_file() else {}
	messages = keymap.get("messages")
	tile_messages = keymap.get("tile_messages") or {"table": {}, "messages": {}}
	report["tile_hooks"] = {"hooks": 0, "walkable_cells_left_out": 0}
	trees = {e["rom"].lower(): int(e["label"].removeprefix("DialogueTree")) for e in json.loads((handoff / "dialogue" / "catalogue.json").read_text())}

	def says(tree: int | None, index: int) -> bool:
		# convert_events.py writes a talk event only for a message with text or logic.
		m = messages.get(f"t{tree:02d}:{index:03d}") if messages is not None and tree else None
		return messages is None or bool(m and not m.get("empty") and m.get("ops"))

	start_area.entries.add(piata_door["target"])
	for a in areas.values():
		a.entries |= set(a.port_markers.values())
		for e in a.door_exits + a.edge_exits:
			if e["cells"]:
				e["to"].entries.add(e["target"])
	managers = object_managers(asm, constants, flags)
	report["objects_shown_by_flag"] = 0
	for a in areas.values():
		if a.name in UNLISTED:
			continue
		wanted = []
		tree = trees.get(str(a.record.get("dialogue_tree", "")).lower())
		# MapDataManager clears these objects at map load by a flag (MapDataMan_*).
		gates: dict[int, dict[str, str]] = {}
		for routine in manager_list(rom, a.record):
			for obj, gate, flag in managers.get(routine, []):
				gates.setdefault(obj, {}).setdefault(gate, flag)
		world_tree = WORLD_TREES.get(a.region or "", 30)
		for n, npc in enumerate(a.npcs):
			if n in gates:
				# extras.json keeps them for any object, talked to or not (an actor convert_events.py makes of it).
				npc[NPC_FLAGS] = dict(gates[n])
			if not says(tree, npc["dialogue"]):
				report["hooks_without_talk"] += 1
				continue
			at = tuple(npc["at"])
			m = messages.get(f"t{tree:02d}:{npc['dialogue']:03d}") if messages is not None and tree else None
			if m and m.get("turns") == "always":
				a.turning.add(n)
			ways = object_reach(a, *a.npc_px[n])
			# The object's own cell, the other cell it stands between, then a counter in front of it.
			cells = [at] + list(dict.fromkeys(f for f, _, across in ways if f != at and not across))
			cells += list(dict.fromkeys(f for f, _, across in ways if across))
			hook = {"id": f"npc_{n}", "trigger": "interact", "event": f"npc.{a.id}.{n}"}
			if n in gates:
				hook.update(gates[n])
				hook["solid"] = "while_active"
				report["objects_shown_by_flag"] += 1
			wanted.append((hook, cells, ways))
		# Interaction_DoChecks tries the interaction areas before the objects, so an area takes a cell first,
		# an object's cell last.
		npc_cells = {cells[0] for _, cells, _ in wanted}
		spots = []
		for n, it in enumerate(a.interactions):
			hook = {"id": f"spot_{n}", "trigger": "interact", "event": f"spot.{a.id}.{n}"}
			door = door_spots.get((a.id, n))
			if door:
				# The shut door's talk point stands on the door's own cells, which its exits take once it opens (R145).
				hook.update(door["hook"])
				for k, c in enumerate(door["cells"]):
					a.hooks.append(dict(hook, id=hook["id"] if k == 0 else f"{hook['id']}_door_{k}", at=list(c)))
				continue
			if it["flag"] or it["flag_type"] != "story":
				flag = (f"chest.{it['flag']:02x}" if it["flag_type"] == "chest"
					else flags.get(("EventFlag" if it["flag_type"] == "story" else "TempEveFlag", it["flag"])) if it["flag_type"] in ("story", "temp") else None)
				if flag:
					hook["block_flag"] = flag
			talks = it["type"] in ("event", "battle") or (it["type"] == "dialogue" and says(29 if world_tree == 28 and it["index"] >= 0x7F else world_tree, it["index"]))
			if not talks and "block_flag" not in hook:
				report["hooks_without_talk"] += 1
				continue
			w, h = RANGE_BOXES.get(it["range"], (1, 1))
			box = [(it["at"][0] + dx, it["at"][1] + dy) for dy in range(h) for dx in range(w)]
			opened = {a.written_floor.get(c) for c in box}
			if len(opened) == 1 and None not in opened and "block_flag" not in hook:
				# Its box is what a chunk write opens to floor (Monsen's danger sign): it stands aside while the write
				# holds, from the flag the write needs until the flag that stops it.
				need, until = opened.pop()
				hook.update(block_flag=need, solid="while_active", **({HOOK_UNTIL: until} if until else {}))
			# Interaction_ChkMapAreas: the point 16 px ahead of the leader inside the box.
			ways = [(c, side, False) for c in box for side in neighbours(c)] if it["range"] in RANGE_BOXES else []
			spots.append((hook, sorted(box, key=lambda c: (c in npc_cells, a.floor(c))), ways))
		# Interaction_ChkTiles comes after the interaction areas and before the objects: the block ahead of the leader
		# shows its message. A walkable cell stays out, since a talk point is solid.
		tiles = []
		blocks = tile_messages["table"].get(str(a.record["general_var"]), [])
		chunks = rom.walk_chunks(a.map_id) if blocks else []
		for block, address in blocks:
			found = [(x, y) for y, row in enumerate(chunks) for x, chunk in enumerate(row) if chunk == block]
			cells = [c for c in found if not a.floor(c)]
			report["tile_hooks"]["walkable_cells_left_out"] += len(found) - len(cells)
			if cells:
				tiles.append(({"id": f"tile_{block:02x}", "trigger": "interact", "event": f"tile.{address}"}, cells,
					[(c, side, False) for c in cells for side in neighbours(c)]))
		place_hooks(a, spots + tiles + wanted, report["hooks_not_placed"], report["approximated"], report["talk_reach"],
			frozenset(f"npc_{n}" for n, o in enumerate(a.npcs) if o["object"] in walking_types))
		report["tile_hooks"]["hooks"] += sum(1 for h in a.hooks if h["id"].startswith("tile_"))
		if a.name in GATE_GUARDS:
			# FieldObj_NPCType6 (loc_49C18): until the flag, the gate's guards step in front of the leader, so the party
			# never passes and they answer where they stand: a talk point of the nearer guard on each gate cell
			# between them, which stands aside once the flag is set.
			kind, flag = GATE_GUARDS[a.name]
			guards = [n for n, o in enumerate(a.npcs) if o["object"] == kind]
			if len(guards) == 2 and a.npcs[guards[0]]["at"][1] == a.npcs[guards[1]]["at"][1]:
				(x0, y), (x1, _) = sorted(tuple(a.npcs[n]["at"]) for n in guards)
				# The arrival from the field lands on the gate's row, on a talk point solid only until the flag (0.23).
				for x in range(x0 + 1, x1):
					n = guards[0] if x - x0 <= x1 - x else guards[1]
					a.hooks.append({"id": f"guard_{x}_{y}", "trigger": "interact", "event": f"npc.{a.id}.{n}", "at": [x, y],
						"block_flag": flags[flag], "solid": "while_active"})
	events = list(door_events)
	if report["lift_arrivals"]:
		events.append("# Event_RidingElevator once the leader has walked off the lift's door and the members onto the leader (the exit's\n"
			"# arrival_step): the door slides shut (SFXID_ElevatorOpen).\n"
			f"event {ELEVATOR_ARRIVAL} unskippable\n\tsound sfx_elevator_open nowait\nend\n")
	for a in areas.values():
		if a.name not in STREAM_STOPS:
			continue
		# The map's loader clears the flag and sets it when the leader arrives inside its bounds; a script knows no
		# position, so the first step off an arrival there sets it (the arrival's own cell or the door it came through).
		symbol, inside = STREAM_STOPS[a.name]
		flag = flags[symbol]
		exit_cells = {tuple(e["at"]) for e in a.exits}
		arrivals = [m for m in a.markers.values() if inside(m[0] * 16, (m[1] - 1) * 16) or any(
			inside(c[0] * 16, (c[1] - 1) * 16) for c in neighbours(m) if c in exit_cells)]
		taken = a.solids() | exit_cells | set(a.markers.values())
		cells = sorted({c for m in arrivals for c in neighbours(m) if a.floor(c) and c not in taken})
		if not cells:
			continue
		event = f"map.stream_stop.{a.id}"
		a.hooks.append({"id": "stream_stop_clear", "trigger": "load", "event": f"{event}.clear"})
		a.hooks += [{"id": f"stream_stop_{x}_{y}", "trigger": "step", "at": [x, y], "event": event, "block_flag": flag} for x, y in cells]
		events.append(f"# {a.name}'s loader clears {symbol} and sets it on an arrival inside its bounds; it stops Garuberk Tower's\n"
			f"# streamed tiles (MapUpdate_GaruberkTowerPart4).\nevent {event}.clear unskippable\n\tclear {flag}\nend\n"
			f"event {event} unskippable\n\tset {flag}\nend\n")
		report["stream_stops"] = report.get("stream_stops", []) + [f"{a.id}: {flag} on the first step off {[list(m) for m in arrivals]}"]
	for base, target, cell, flag in redirects:
		event = f"map.redirect.{base.id}"
		base.hooks.append({"id": f"redirect_{target.id}", "trigger": "load", "event": event, "require_flag": flags[flag]})
		events.append(f"# Entering {base.name} lands in {target.name} once {flag} is set (AdjustGumbiousMap).\nevent {event} unskippable\n\twarp {target.id} {marker_name(cell)}\nend\n")
		target.warp_targets.add(cell)
	for base, variant, flag, at, routine in variant_hooks:
		event = f"map.variant.{variant.id}"
		base.hooks.append({"id": f"variant_{variant.id}", "trigger": "load", "event": event, "require_flag": flag})
		events.append(f"# {base.name} is loaded as {variant.name} once {flag} is set ({routine}).\nevent {event} unskippable\n\twarp {variant.id} {marker_name(at)}\nend\n")

	# Write.
	args.out.mkdir(parents=True, exist_ok=True)
	meta = args.out / "meta"
	meta.mkdir(exist_ok=True)
	unlisted_dir = args.out / "unlisted"
	unlisted_dir.mkdir(exist_ok=True)
	for old in list(args.out.glob("*.json")) + list(unlisted_dir.glob("*.json")):
		old.unlink()
	ordered = [start_area] + [a for m, a in sorted(areas.items()) if a is not start_area and a.name not in UNLISTED]
	report["unlisted"] = {}
	for a in areas.values():
		if a.name in UNLISTED:
			report["unlisted"][a.id] = UNLISTED[a.name]
			(unlisted_dir / f"{a.id}.json").write_text(dumps(area_json(a)))
	listed = {a.id for a in ordered}
	for a in ordered:
		kept = [e for e in a.exits if e["to"] in listed]
		for e in a.exits:
			if e["to"] not in listed:
				report["dropped"].append(f"{a.id} exit at {e['at']} to {e['to']}: that map is unlisted")
		a.exits = kept
	# The place name table's previous maps as areas: a spaceship flight backdrop (unlisted) is the flight from any port.
	port_areas = sorted(a.id for a in ordered if a.ports)
	for a in ordered:
		def as_areas(maps):
			out = set()
			for m in maps:
				prev = areas.get(m)
				if prev is None:
					continue
				out |= set(port_areas) if prev.name in UNLISTED else {prev.id}
			return sorted(out & listed)
		if a.named:
			a.notice_from = as_areas(a.name_from)
		if a.arrival:
			a.register_from = as_areas(a.registers_from)
	names = {}
	extras = {}
	hooks = {}
	for a in ordered:
		(args.out / f"{a.id}.json").write_text(dumps(area_json(a)))
		names[f"area.{a.id}"] = place_name(a.name)
		if a.hooks:
			hooks[a.id] = a.hooks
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
			"npcs": a.npcs,
			"interactions": a.interactions,
		}
		if a.event_chests:
			extras[a.id]["event_chests"] = a.event_chests
		# Floor cells whose collision code the run-event triggers test under the leader (RunEvent_Recovery: 2).
		coded = {}
		for y, row in enumerate(a.codes):
			for x, code in enumerate(row):
				if code in (2, 3, 4, 5, 6, 7, 0xD, 0xE, 0xF):
					coded.setdefault(f"{code:X}", []).append([x, y])
		if coded:
			extras[a.id]["collision_cells"] = coded
		# Counters (collision $C): the original talks across them to the object on the cell behind (MAPS.md,
		# "Talking"); the area format has no mark for them yet.
		counters = [[x, y] for y, row in enumerate(a.codes) for x, code in enumerate(row) if code == CODE_COUNTER]
		if counters:
			extras[a.id]["counter_cells"] = counters
		if a.keepers:
			extras[a.id]["keepers"] = a.keepers
		if a.opened_doors:
			# Doors the static layout keeps shut, opened here; the interaction areas on them (by index) are
			# what the original shows or runs there while they are shut.
			for door in a.opened_doors:
				cells = {tuple(c) for c in door["cells"]}
				door["spots"] = [n for n, it in enumerate(a.interactions) if cells & {(it["at"][0] + dx, it["at"][1] + dy)
					for dx in range(RANGE_BOXES.get(it["range"], (1, 1))[0]) for dy in range(RANGE_BOXES.get(it["range"], (1, 1))[1])}]
			extras[a.id]["opened_doors"] = a.opened_doors
		if a.layout_art:
			extras[a.id][LAYOUT_ART] = a.layout_art
	(meta / "area_names.json").write_text(json.dumps(names, indent="\t") + "\n")
	(meta / "extras.json").write_text(json.dumps(extras, indent="\t") + "\n")
	(meta / "hooks.json").write_text(json.dumps(hooks, indent="\t") + "\n")
	events_path = args.out / EVENTS_FILE.removeprefix("events/")
	events_path.parent.mkdir(parents=True, exist_ok=True)
	events_path.write_text("# Converted from Phantasy Star IV (USA) by tools/import/convert_maps.py. Do not edit; rerun the converter.\n\n" + "\n".join(events))
	used_flags = sorted({p[k] for a in ordered for p in a.ports + a.changes for k in ("flag", "block_flag") if k in p} |
		{g[1] for a in ordered for g in a.exit_gates.values()} |
		{f[k] for a in ordered for f in a.exit_fields.values() for k in ("require_flag", "block_flag") if k in f} |
		{c[k] for a in ordered for c in a.conveyors for k in ("require_flag", "block_flag") if k in c} | {h[k] for hs in hooks.values() for h in hs for k in ("require_flag", "block_flag", HOOK_UNTIL) if k in h and not h[k].startswith("chest.")})
	facing = FACINGS.get(piata_door["facing"], "north")
	game = {"areas": [f"areas/{a.id}.json" for a in ordered], "start": {"area": start_area.id, "marker": start_marker, "facing": facing},
		"events": [EVENTS_FILE], "flags": used_flags, "reset_flags": sorted({f for a in ordered for f in a.reset_flags}),
		"start_towns": [[a.id, a.arrival] for a in ordered if a.registered_at_start and a.arrival], "vehicle_encounters": {v: table(g) for v, g in VEHICLE_GROUPS.items()}}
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
		"hooks": sum(len(h) for h in hooks.values()),
		"hooks_not_placed": len(report["hooks_not_placed"]),
		"hook_cells": len(report["talk_reach"]["copies"]),
		"tile_hooks": report["tile_hooks"]["hooks"],
		"ways_by_marked_counter": report["talk_reach"]["counts"]["ways_by_marked_counter"],
		"keepers_behind_their_counter": len(report["talk_reach"]["keepers"]),
		"hooks_without_talk": report["hooks_without_talk"],
		"unlisted_maps": len(report["unlisted"]),
		"skipped_maps": len(skipped),
		"dropped": len(report["dropped"]),
		"approximated": len(report["approximated"]),
		"spawn_moved_off_exit": len(report["spawn_moved_off_exit"]),
		"spawn_on_door": len(report["spawn_on_door"]),
		"lift_arrivals": len(report["lift_arrivals"]),
	}
	report["talk_reach"]["counts"] = dict(sorted(report["talk_reach"]["counts"].items()))
	report = {"counts": counts, **report}
	(meta / "report.json").write_text(json.dumps(report, indent="\t") + "\n")
	print(json.dumps(counts))
	print(f"wrote {len(ordered)} areas to {args.out}")
	if args.scratch:
		build_scratch(args, ordered, names, game, hooks)
	return 0


# Doors the static layout keeps shut and something opens later (MAPS.md, "Doors that open"). A story door opens with
# its flags: (area, destination) to (require_flag, block_flag), from the map data managers that redraw it open.
STORY_DOORS = {
	# MapDataMan_ChkZemaNormal: the four locked doors (Zema_LockedDoorsOffs) open once Zema is cured.
	("zema", "zema_house1"): ("story.igglanova_zema", None),
	("zema", "zema_weapon_shop"): ("story.igglanova_zema", None),
	("zema", "zema_inn"): ("story.igglanova_zema", None),
	("zema", "zema_item_shop"): ("story.igglanova_zema", None),
	# MapDataMan_BioPlantDoor: drawn open while the flag Event_BioPlantDoorOpening sets holds.
	("birth_valley_b1", "bio_plant"): ("temp.bio_plant_door", None),
	# The notice on the shop's door (message $51 of tree 30) says it is open once the flag is set.
	("meese", "meese_item_shop2"): ("story.dark_force2", None),
	# MapDataMan_InnerSanctuaryB1Chars: the cave's door is drawn open from the Elsydeon cave's flag until the Elsydeon.
	("inner_sanctuary_b1", "elsydeon_cave"): ("story.elsydeon_cave", "story.elsydeon"),
}
# Guards (FieldObj_NPCType6, object $4C) that keep the party in until a flag: area name to (object, flag).
GATE_GUARDS = {"Piata": ("$4C", "EventFlag_PrincipalConfession")}
# Interaction_EventIndexes entries that slide a door open in the loaded layout only (Event_ElevatorDoorOpening $13,
# Event_GaruberkTwDoorOpening1 and 2): open until the map loads again.
SLIDING_DOOR_EVENTS = {0x13, 3, 4}
# PSIV_IMPORT_OPEN_DOORS=1 leaves these doors open from the start, as before (the chapter scripts walk through them).
OPEN_DOORS = os.environ.get("PSIV_IMPORT_OPEN_DOORS") == "1"
# The sliding doors' flags as game.json flag entries with `reset` `area` (R146). The sample's GameData reads every
# flag entry as a name, so it stops on them; off, each area's load hook `doors_shut` clears its doors' flags instead.
AREA_RESET_FLAGS = False
# The map data managers that clear a temporary flag at load and set it when the leader arrives inside these bounds
# (curr_x_pos, curr_y_pos in pixels): the flags MapUpdate_GaruberkTowerPart4 tests to stop Garuberk Tower's streamed tiles.
STREAM_STOPS = {
	"GaruberkTower_Part4": ("TempEveFlag_GrbkTwMoonSlshrRoom", lambda x, y: x >= 0x3C0 and y >= 0x3C0),  # MapDataMan_GaruberkTowerPart4
	"GaruberkTower_Part5": ("TempEveFlag_GrbkTwEyeball2Door", lambda x, y: x >= 0x3E0 and y <= 0x180),  # MapDataMan_GaruberkTowerPart5
}
DOOR_FLAG = "import.door.{area}.{k}"
# The lift doors (RunEvent_RidingElevator, polled from a map's run-event list): standing on an open door chunk ($53)
# starts Event_RidingElevator, which plays SFXID_RidingElevator, loads the map the door leads to with the party on the
# door there (drawn open), walks the leader a cell down (dest_y = curr_y_pos + $10), walks the members onto the leader
# (Event_OverlapCharacters) and slides the door shut (SFXID_ElevatorOpen). Such an exit lands on that door's cell, with
# the walks as its `arrival_step`, the door's sound as its `arrival_event` and the leaving sound as its `sound`; False
# lands beside the door, as before.
RIDING_ELEVATOR = True
ELEVATOR_RUN_EVENT = "RunEvent_RidingElevator"
ELEVATOR_ARRIVAL = "map.elevator_arrival"
ELEVATOR_SOUND = "sfx_riding_elevator"
EXIT_ARRIVAL_EVENT = "arrival_event"
EXIT_ARRIVAL_STEP = "arrival_step"
EXIT_SOUND = "sound"
# MapUpdate_RandomBattlesFlag clears Random_Battles_Flag each frame the leader's curr_y_pos is at most this: battles
# roll only on the rows below it (feet row = curr_y_pos / 16 + 1).
BATTLES_BELOW = {"GaruberkTower_Part7": 0x160}


def shut_doors(areas: dict, flags: dict, report: dict, lift_landings: set = frozenset()) -> tuple[dict, list[str]]:
	"""Each door the exits opened to floor (Area.opened_doors) closes until what opens it in the original: a story
	door until its flags hold, a sliding door until the party talks to it, and then until the party enters an area
	again (a flag with `reset` `area`). The talk point that opens it (or shows its "locked" notice) stands on the
	door's cells, which the exits take once it opens. Returns the hook fields and cells per (area, interaction area)
	and the events of the sliding doors; Area.reset_flags gets the sliding doors' flags."""
	spots_out: dict[tuple[str, int], dict] = {}
	events: list[str] = []
	report["doors"] = {"shut_by_story": 0, "shut_until_talked_to": 0, "talk_points_on_the_door": 0, "left_open": []}
	if OPEN_DOORS:
		report["doors"]["left_open"] = ["PSIV_IMPORT_OPEN_DOORS=1"]
		return spots_out, events
	for a in areas.values():
		cleared: list[str] = []
		for k, door in enumerate(a.opened_doors):
			cells = [tuple(c) for c in door["cells"]]
			spots = [n for n, it in enumerate(a.interactions) if set(cells) & {(it["at"][0] + dx, it["at"][1] + dy)
				for dx in range(RANGE_BOXES.get(it["range"], (1, 1))[0]) for dy in range(RANGE_BOXES.get(it["range"], (1, 1))[1])}]
			sliding = [n for n in spots if a.interactions[n]["type"] == "event" and a.interactions[n]["index"] in SLIDING_DOOR_EVENTS]
			story = STORY_DOORS.get((a.id, door["to"]))
			if story:
				require, block = story
				report["doors"]["shut_by_story"] += 1
			elif sliding:
				require, block = DOOR_FLAG.format(area=a.id, k=k), None
				a.reset_flags.append(require)
				cleared.append(require)
				report["doors"]["shut_until_talked_to"] += 1
			else:
				report["doors"]["left_open"].append(f"{a.id} door to {door['to']} at {door['cells']}: nothing opens it")
				continue
			gate = {"require_flag": require} | ({"block_flag": block} if block else {}) | {EXIT_CLOSED_TILE: "normal"}
			for e in a.exits:
				if tuple(e["at"]) in cells:
					a.exit_fields[tuple(e["at"])] = dict(gate)
			# The talk point on the door's cells (the interaction area's box over the door).
			door_cells = [c for c in cells if any(tuple(e["at"]) == c for e in a.exits)]
			for n in spots[:1]:
				hook = {}
				if require in cleared:
					event = f"map.door.{a.id}.{n}"
					hook["event"] = event
					if any((a.id, c) in lift_landings for c in door_cells):
						# A lift lands the party on this door: the talk point stands in the way only while the door is shut.
						hook |= {"block_flag": require, "solid": "while_active"}
					events.append(f"# Talking to the shut door slides it open until the party enters an area again (Interaction_EventIndexes ${a.interactions[n]['index']:X}).\n"
						f"event {event} unskippable\n\tcall spot.{a.id}.{n}\n\tset {require}\nend\n")
				spots_out[(a.id, n)] = {"hook": hook, "cells": door_cells}
				report["doors"]["talk_points_on_the_door"] += 1
			for n in spots[1:]:
				spots_out[(a.id, n)] = {"hook": {}, "cells": []}
		if cleared and not AREA_RESET_FLAGS:
			a.reset_flags = []
			event = f"map.doors.{a.id}"
			a.hooks.append({"id": "doors_shut", "trigger": "load", "event": event})
			events.append(f"# {a.name}'s sliding doors are shut whenever it loads.\nevent {event} unskippable\n" + "".join(f"\tclear {f}\n" for f in cleared) + "end\n")
	return spots_out, events


# Conveyor belts (RunEvent_VahFortConveyorBelt, RunEvent_WpnPlntConveyorBelt): the run-event tests the leader against
# a list of range boxes and starts the belt event for that box, the other direction while a terminal's flag holds;
# the belt event (Event_ConveyorBeltDown, Up, Right, Left) carries the party while the chunk under the leader is a
# belt chunk of its axis. Each box's belt is a conveyor over the connected belt cells it touches.
CONVEYOR_RUN_EVENTS = {"RunEvent_VahFortConveyorBelt": "VahalFort_F2", "RunEvent_WpnPlntConveyorBelt": "WeaponPlant_F3"}
BELT_EVENTS = {0x1D: ("south", range(0xA8, 0xAC)), 0x1E: ("north", range(0xA8, 0xAC)), 0x1F: ("east", range(0xAC, 0xB0)),
	0x20: ("west", range(0xAC, 0xB0))}
# The party walks the belt at its own pace (FieldObj_Move, 2 px a frame: 133.5 ms a cell); the sample reads a whole number.
CONVEYOR_STEP_MS = 133
# The belt the other way while a terminal's flag holds is a second conveyor on the same cells, which the sample's
# GameData cannot load yet (one entry per cell); off, a belt stops while its terminal's flag holds.
REVERSIBLE_BELTS = False
CONVEYORS = "conveyors"


# Moving platforms (Event_VahFortMovingPlatform1 and 2, Event_WpnPlntMovingPlatform1 to 4, from motion.json): the
# run-event starts the ride when the leader stands on the platform's chunk at rest; it rides 2 px a frame along its
# shaft to the other end after a 60-frame wait. A `triggered` platform (R129) on the shaft's column, its docks and run
# over the pit as `~` (no foot crosses it).
PLATFORMS = "platforms"
PLATFORM_STEP_MS = 133  # 16 px at 2 px a frame, 8 frames at 59.92 Hz
PLATFORM_PAUSE_MS = 1000  # wait_frames_before 60


def moving_platforms(motion: dict, areas: dict, report: dict) -> None:
	report["platforms"] = []
	by_id = {a.id: a for a in areas.values()}
	for area_id, m in sorted(motion.get("maps", {}).items()):
		a = by_id.get(area_id)
		for p in (m.get("platforms") or []) if a else []:
			start, ride = p["flag_clear"]["start"], p["flag_clear"]["ride"]
			if p.get("axis") != "y":
				continue
			x, y0, y1 = start["x"] // 16, start["y"] // 16, ride["target_y"] // 16
			for y in range(min(y0, y1), max(y0, y1) + 1):
				a.rows[y][x] = "~"
			pid = snake(p["label"].removeprefix("Event_"))
			a.platforms.append({"id": pid, "from": [x, y0], "to": [x, y1], "step_ms": PLATFORM_STEP_MS, "pause_ms": PLATFORM_PAUSE_MS, "mode": "triggered"})
			report["platforms"].append(f"{a.id}: {pid} [{x}, {y0}] to [{x}, {y1}]")


def conveyor_belts(asm: list[str], rom: "Rom", areas: dict, flags: dict, map_ids: dict, report: dict) -> None:
	report["conveyors"] = []
	for label, map_name in CONVEYOR_RUN_EVENTS.items():
		a = next((x for x in areas.values() if x.name == map_name), None)
		start = next((i for i, line in enumerate(asm) if line.startswith(f"{label}:")), None)
		if a is None or start is None:
			continue
		boxes, blocks, cur, pos, box = [], {}, None, {}, None
		for line in asm[start + 1:]:
			if re.match(r"^RunEvent_\w+:", line):
				break
			m = re.match(r"^(loc_\w+):", line)
			if m:
				cur = blocks.setdefault(m.group(1), {})
				continue
			if (m := re.match(r"\s*move\.w\s+#(\$?\w+),\s*(d[0134])", line)) and cur is None:
				pos[m.group(2)] = asm_number(m.group(1))
			elif (m := re.match(r"\s*bne\.w\s+(loc_\w+)", line)) and cur is None:
				boxes.append(((pos["d0"], pos["d1"]), pos.get("d4", 8), m.group(1)))
			elif cur is not None and (m := re.match(r"\s*move\.w\s+#(\$?\w+),\s*\(Event_Index\)", line)):
				cur.setdefault("events", []).append(asm_number(m.group(1)))
			elif cur is not None and (m := re.match(r"\s*move\.b\s+#(TempEveFlag_\w+),\s*d0", line)):
				cur["flag"] = flags.get(m.group(1))
		chunks = rom.walk_chunks(a.map_id)
		done: set = set()
		for (x8, y8), d4, target in boxes:
			block = blocks.get(target, {})
			events = block.get("events", [])
			if not events or events[0] not in BELT_EVENTS:
				continue
			w, h = RANGE_BOXES.get(d4 // 4, (1, 1))
			x0, y0 = feet(x8 // 16, y8 // 16)
			direction, belt = BELT_EVENTS[events[0]]
			seeds = [(x0 + dx, y0 + dy) for dy in range(h) for dx in range(w)]
			cells, todo = set(), [c for c in seeds if 0 <= c[1] < len(chunks) and 0 <= c[0] < len(chunks[0]) and chunks[c[1]][c[0]] in belt]
			while todo:
				c = todo.pop()
				if c in cells:
					continue
				cells.add(c)
				todo += [n for n in neighbours(c) if 0 <= n[1] < len(chunks) and 0 <= n[0] < len(chunks[0]) and chunks[n[1]][n[0]] in belt and a.floor(n)]
			key = (frozenset(cells), direction)
			if not cells or key in done:
				continue
			done.add(key)
			belt_cells = [list(c) for c in sorted(cells, key=lambda c: (c[1], c[0]))]
			flag = block.get("flag")
			if flag and len(events) > 1 and events[1] in BELT_EVENTS:
				# A terminal's flag turns the belt the other way.
				a.conveyors.append({"cells": belt_cells, "direction": direction, "step_ms": CONVEYOR_STEP_MS, "block_flag": flag})
				if REVERSIBLE_BELTS:
					a.conveyors.append({"cells": belt_cells, "direction": BELT_EVENTS[events[1]][0], "step_ms": CONVEYOR_STEP_MS, "require_flag": flag})
			else:
				a.conveyors.append({"cells": belt_cells, "direction": direction, "step_ms": CONVEYOR_STEP_MS})
			report["conveyors"].append(f"{a.id}: {len(cells)} cells {direction}" + (f", reversed by {flag}" if flag else ""))


def area_json(a: Area) -> dict:
	area: dict = {"id": a.id, "kind": a.kind, "encounter_mode": "random"}
	if a.region:
		area["region"] = a.region
	if a.arrival:
		area["arrival"] = a.arrival
	if a.town_return:
		area["return"] = a.town_return
	if a.dungeon_exit:
		area[DUNGEON_EXIT] = a.dungeon_exit
	if not a.town_travel and a.kind != "dungeon":
		area[TOWN_TRAVEL] = False
	if not a.saving:
		area[AREA_SAVING] = False
	if a.load_hold_ms is not None:
		area[AREA_LOAD_HOLD] = a.load_hold_ms
	if not a.named:
		area[AREA_ARRIVE_NOTICE] = False
	elif a.notice_from is not None:
		# FieldRoutine_PlaceName names the map only on arrival from the maps its table pairs it with (R162).
		area[AREA_ARRIVE_NOTICE] = [{"from": a.notice_from, "notice": True}, {"notice": False}] if a.notice_from else False
	if a.arrival and a.register_from is not None:
		# TownFlags_Set: the town joins the Telepipe and Ryuka list only on those arrivals (R162).
		if a.register_from:
			area[ARRIVAL_FROM] = a.register_from
	if a.record.get("field_poison"):
		# The header's Field_Poison_Flag: poison costs HP as the party walks (loc_578FE, R163).
		area[FIELD_POISON] = True
	# Paralysis wears off by steps on every map (loc_57944 tests no flag).
	area[FIELD_PARALYSIS] = True
	area["map"] = ["".join(r) for r in a.rows]
	area["markers"] = {k: list(v) for k, v in a.markers.items()}
	for e in a.exits:
		gate = a.exit_gates.get(tuple(e["at"]))
		if gate:
			e[gate[0]] = gate[1]
		e.update(a.exit_fields.get(tuple(e["at"]), {}))
	for point in a.shops:
		# A display name the host shows (R165): the shop kind's words; the inn's title.
		point.setdefault(POINT_NAME, f"ui.shop_kind.{point.get(SHOP_KIND, 'general')}")
	for point in a.rests:
		point.setdefault(POINT_NAME, "ui.inn.title")
	# A change's cells whose tile the write leaves (a chunk of the other plane) keep the map's tile as written.
	changes = []
	for c in a.changes:
		if c.get("tile", ".") is not None:
			changes.append(c)
			continue
		by_tile: dict[str, list] = {}
		for x, y in c["cells"]:
			by_tile.setdefault(a.rows[y][x], []).append([x, y])
		changes += [{**c, "tile": t, "cells": cells} for t, cells in by_tile.items()]
	a.changes = changes
	for key, items in (("exits", a.exits), ("shops", a.shops), ("rests", a.rests), ("chests", a.chests), ("ports", a.ports), ("zones", a.zones), ("changes", a.changes), (CONVEYORS, a.conveyors), (PLATFORMS, a.platforms)):
		if items:
			area[key] = items
	return area


# Townspeople's random walks (FieldObj_GetRandomMove, ...2, ...3): when the object stands still, a timer of
# (random & $3F) frames (& $7F for ...2, none for ...3) runs out, then a random 0-7 picks a direction from loc_4A150
# (four of the eight stay put); FieldObj_NPCMove takes a step of 32 frames (step constant $80, a quarter of the
# leader's 8) inside the box x_max_move_boundary/y_max_move_boundary around the start x_move_boundary/y_move_boundary.
# As the engine's wander: the pause's mean is two decisions' mean wait (each decision steps half the time).
WALK_PAUSE_MS = {"FieldObj_GetRandomMove": [0, 2170], "FieldObj_GetRandomMove2": [0, 4300], "FieldObj_GetRandomMove3": [0, 67]}
WALK_SPEED_PERCENT = 25
# Off, the walkers stand still on their talk points as before (game_cli's `walk X Y` spins when a wanderer stands in
# its way, so the chapter scripts are measured with this off).
WANDERING_TOWNSPEOPLE = os.environ.get("PSIV_IMPORT_STILL_TOWNSPEOPLE") != "1"
# A townsperson who walks about may take its own cell even where its talk point stood would cut off a wall spot (the
# academy's first floor: one in front of a bookshelf), since it walks off and the data check walks through the cell
# of a talk point that follows its actor (0.21).
WANDERER_HOMES_FREE = True
ACTOR_WANDER = "wander"
# A moving object's talk point answers on the actor where it stands (R186) and turns it to the leader.
HOOK_TALK_AT, HOOK_TURNS = "talk_at", "turns"
WANDER_STAND, WANDER_AXIS = "stand_percent", "axis"
ACTOR_PATROL = "patrol"
LEADER_STEP_FRAMES = 8  # FieldObj_Move: a cell in 8 frames
FRAME_HZ = 59.92


def object_walkers(asm: list[str]) -> dict[str, dict]:
	"""Per object type ($3C, ...), the random walk its FieldObjectsJmpTbl routine runs: the move routine, the box's
	maximum and the start inside it (cells)."""
	labels = {m.group(1): i for i, line in enumerate(asm) if (m := re.match(r"^(\w+):", line))}
	out = {}
	for line in asm[labels["FieldObjectsJmpTbl"] + 1:]:
		m = re.match(r"\s*bra\.w\s+(\w+)\s*;\s*(\$?[0-9A-Fa-f]+)", line)
		if not m:
			break
		kind, box = None, {}
		for ln in asm[labels[m.group(1)] + 1:labels[m.group(1)] + 80]:
			if re.match(r"^FieldObj_\w+:", ln):
				break
			k = re.search(r"bsr\.w\s+(FieldObj_GetRandomMove\d?)\b", ln)
			kind = kind or (k.group(1) if k else None)
			b = re.search(r"move\.w\s+#\$([0-9A-Fa-f]+),\s*(\$3[CE]|x_max_move_boundary|x_move_boundary)\(a4\)", ln)
			if b and b.group(2) not in box:
				box[b.group(2)] = int(b.group(1), 16)
		big, start = box.get("$3C", box.get("x_max_move_boundary")), box.get("$3E", box.get("x_move_boundary"))
		if kind and big is not None and start is not None:
			out[m.group(2) if m.group(2).startswith("$") else f"${int(m.group(2)):X}"] = {
				"move": kind, "max": (big >> 8, big & 0xFF), "start": (start >> 8, start & 0xFF)}
	return out


def motion_walkers(motion: dict) -> dict[str, dict]:
	"""Per object type, the random walk motion.json decodes (behavior random, random_no_pause, random_horizontal):
	the box in steps from the placed cell, the frames a step takes, the pause's frames and the chance a draw moves."""
	out = {}
	for o in motion.get("routines", {}).get("object_types", []):
		move, box, speed = o.get("movement") or {}, o.get("box_steps"), o.get("speed") or {}
		if move.get("behavior") == "course" and move.get("course") and "frames_per_step" in speed:
			# A fixed course the object loops forever (NPC types 5, 17, 35, 36, Rocky, the Aiedo shoppers): a patrol.
			steps = []
			for d in move["course"]:
				if steps and steps[-1]["walk"] == d:
					steps[-1]["count"] += 1
				else:
					steps.append({"walk": d, "count": 1})
			moves = {"north": (0, -1), "south": (0, 1), "east": (1, 0), "west": (-1, 0)}
			if (sum(moves[d][0] for d in move["course"]), sum(moves[d][1] for d in move["course"])) == (0, 0):
				# A course whose round does not come back to its start (as decoded) stays still rather than drift.
				out[o["type"]] = {"move": move.get("driver", o["label"]), "course": steps, "frames": speed["frames_per_step"]}
			continue
		if move.get("behavior") not in ("random", "random_no_pause", "random_horizontal") or not box or "frames_per_step" not in speed:
			continue
		out[o["type"]] = {"move": move.get("driver", o["label"]), "box": box, "frames": speed["frames_per_step"],
			"pause": move.get("pause_frames", [0, 0]), "move_chance": move.get("move_chance", 0.5),
			"axis": "x" if move["behavior"] == "random_horizontal" else None}
	return out


def wander(a: Area, at, walk: dict) -> dict:
	if "box" in walk:
		# motion.json: the step's frames against the leader's 8, the pause in frames, a draw that stands (R126).
		box = walk["box"]
		lo = [max(0, at[0] + box["x"][0]), max(0, at[1] + box["y"][0])]
		hi = [min(a.width - 1, at[0] + box["x"][1]), min(a.height - 1, at[1] + box["y"][1])]
		out = {"from": lo, "to": hi, "speed_percent": round(100 * LEADER_STEP_FRAMES / walk["frames"]),
			"pause_ms": [round(f * 1000 / FRAME_HZ) for f in walk["pause"]], WANDER_STAND: round(100 * (1 - walk["move_chance"]))}
		if walk["axis"]:
			out[WANDER_AXIS] = walk["axis"]
		return out
	(mx, my), (sx, sy) = walk["max"], walk["start"]
	lo = [max(0, at[0] - sx), max(0, at[1] - sy)]
	hi = [min(a.width - 1, at[0] + mx - sx), min(a.height - 1, at[1] + my - sy)]
	return {"from": lo, "to": hi, "speed_percent": WALK_SPEED_PERCENT, "pause_ms": WALK_PAUSE_MS[walk["move"]]}


def keeper_cell(a: Area, area: dict, hook: dict, at) -> bool:
	"""Whether an object whose talk point stands beside it is a keeper behind a counter: the talk point on a counter
	next to the object, and the object's cell holding nothing else."""
	x, y = hook["at"]
	if abs(x - at[0]) + abs(y - at[1]) != 1 or not a.inside(tuple(at)) or a.codes[y][x] != CODE_COUNTER:
		return False
	held = {tuple(o["at"]) for key in ("exits", "hooks", "shops", "rests", "chests", "ports") for o in area.get(key, []) if "at" in o}
	held |= {tuple(c) for h in area.get("hooks", []) for c in h.get(HOOK_CELLS, [])}
	held |= {tuple(v) for v in area.get("markers", {}).values()}
	return tuple(at) not in held and list(at) not in hook.get(HOOK_CELLS, [])


def build_scratch(args, ordered: list[Area], names: dict[str, str], game: dict, hooks: dict[str, list[dict]]) -> None:
	"""A copy of the game data with the converted areas listed (replacing copies the game data already lists),
	their names in every text table, the original's start, the map events and their flags, and the hooks
	whose events the scripts there define."""
	import shutil  # noqa: PLC0415

	keepers: list[dict] = []
	if args.scratch.exists():
		shutil.rmtree(args.scratch)
	shutil.copytree(args.game_data, args.scratch)
	config = json.loads((args.scratch / "game.json").read_text())
	shutil.copytree(args.out / "import_maps", args.scratch / "events" / "import_maps", dirs_exist_ok=True)
	for rel in game["events"]:
		if rel not in config["events"]:
			config["events"].append(rel)
	defined = set()
	bodies = {}
	for rel in config["events"]:
		text = (args.scratch / rel).read_text()
		defined |= set(re.findall(r"^event\s+(\S+)", text, re.M))
		bodies.update(dict(re.findall(r"^event\s+(\S+)[^\n]*\n(.*?)^end$", text, re.M | re.S)))

	def first_set(event, seen):
		if event in seen or event not in bodies:
			return None
		seen.add(event)
		for line in bodies[event].splitlines():
			m = re.match(r"\s*(set|call) (\S+)", line)
			if m and m.group(1) == "set" and m.group(2).startswith("story."):
				return m.group(2)
			if m and m.group(1) == "call":
				found = first_set(m.group(2), seen)
				if found:
					return found
		return None

	kept = dropped = 0
	actors: list[str] = []
	homed: list[dict] = []
	walkers = object_walkers((args.disasm / "ps4.asm").read_text(errors="replace").splitlines())
	walkers.update(motion_walkers(json.loads(args.motion.read_text()) if args.motion.is_file() else {}))
	walk_counts: Counter = Counter()
	for a in ordered:
		dest = args.scratch / "areas" / f"{a.id}.json"
		rel = f"areas/{a.id}.json"
		if dest.exists() and rel not in config["areas"]:
			raise SystemExit(f"{dest} exists in {args.game_data}; an area id collides")
		area = json.loads((args.out / f"{a.id}.json").read_text())
		# The rest of a door an object stood on (Tyler's grave, the rusted storage room door) opens once the
		# object's event has set its flag.
		for event, door in a.exit_takers:
			flag = first_set(event, set())
			if flag:
				for e in area.get("exits", []):
					if (e["to"], e["marker"]) == door and "require_flag" not in e:
						e["require_flag"] = flag
						config["flags"] = sorted(set(config["flags"]) | {flag})
		mine = [h for h in hooks.get(a.id, []) if h["event"] in defined]
		for h in mine:
			# A visible object whose talk point stands on its own cell is a nameless actor there (the hook takes the
			# actor's id), so a front end draws it and hides it with its flags. A talk point placed beside the object
			# (a keeper's counter, a wall next to a door) and invisible blocks stay plain talk points, so nothing is
			# drawn off the object's cell.
			# A copy on another faced cell (npc_<n>_<k>, place_hooks) stays a plain talk point.
			n = int(h["id"].removeprefix("npc_")) if re.fullmatch(r"npc_\d+", h["id"]) else None
			walk = walkers.get(a.npcs[n]["object"]) if n is not None and WANDERING_TOWNSPEOPLE else None
			if (walk and h.get("at") == a.npcs[n]["at"] and not h.get("require_flag") and not h.get("block_flag")
					and h.get("trigger", "interact") == "interact"):
				# A townsperson who walks about: a wandering actor with a home, talked to by its touch hook.
				actor_id = f"obj.{a.id}.{n}"
				motion = ({ACTOR_PATROL: {"steps": walk["course"], "speed_percent": round(100 * LEADER_STEP_FRAMES / walk["frames"])}}
					if "course" in walk else {ACTOR_WANDER: wander(a, h["at"], walk)})
				homed.append({"id": actor_id, "area": a.id, "at": list(h["at"]), "facing": a.npcs[n]["facing"]
					if a.npcs[n]["facing"] in FACINGS.values() else "south", **motion})
				for key in (HOOK_CELLS, "solid"):
					h.pop(key, None)
				h.update(id=actor_id, at=list(a.npcs[n]["at"]), **{HOOK_TALK_AT: "actor"})
				if n in a.turning:
					h[HOOK_TURNS] = True
				walk_counts[walk["move"]] += 1
			elif n is not None and a.npcs[n]["object"] not in INVISIBLE_OBJECTS and h.get("at") == a.npcs[n]["at"]:
				h["id"] = f"obj.{a.id}.{n}"
				if n in a.turning:
					h[HOOK_TURNS] = True
				actors.append(h["id"])
				if walk:
					walk_counts["kept still (flags or trigger)"] += 1
			elif n is not None and a.npcs[n]["object"] not in INVISIBLE_OBJECTS and h.get("at") and keeper_cell(a, area, h, a.npcs[n]["at"]):
				# The object stands elsewhere (a keeper behind the counter): its actor stands on its own cell while the
				# party talks to the hook's.
				npc = a.npcs[n]
				counters = {tuple(x["at"]) for x in area.get("shops", []) + area.get("rests", [])}
				if KEEPERS_BY_ACTOR_AT:
					h["id"] = f"obj.{a.id}.{n}"
					h[HOOK_ACTOR_AT] = list(npc["at"])
					actors.append(h["id"])
				else:
					homed.append({"id": f"obj.{a.id}.{n}", "area": a.id, "at": list(npc["at"]), "facing": npc["facing"]
						if npc["facing"] in FACINGS.values() else "south", "solid": False})
				keepers.append({"area": a.id, "object": n, "object_at": npc["at"], "hook": h["id"], "hook_at": h["at"],
					"type": npc["object"], "routine": npc["routine"], "facing": npc["facing"],
					"counter": next((list(c) for c in counters if abs(c[0] - npc["at"][0]) + abs(c[1] - npc["at"][1]) == 1), None)})
		for n in a.counter_keepers:
			# A keeper with no hook of its own: talking across its counter opens the shop.
			npc = a.npcs[n]
			if npc["object"] in INVISIBLE_OBJECTS:
				continue
			counters = {tuple(x["at"]) for x in area.get("shops", []) + area.get("rests", [])}
			counter = next((list(c) for c in counters if abs(c[0] - npc["at"][0]) + abs(c[1] - npc["at"][1]) == 1), None)
			keepers.append({"area": a.id, "object": n, "object_at": npc["at"], "hook": None, "hook_at": None,
				"type": npc["object"], "routine": npc["routine"], "facing": npc["facing"], "counter": counter})
			# The keeper is an actor standing on its own cell; the shop or inn on its counter names it.
			actor_id = f"obj.{a.id}.{n}"
			homed.append({"id": actor_id, "area": a.id, "at": list(npc["at"]), "facing": npc["facing"] if npc["facing"] in FACINGS.values() else "south",
				"solid": False})
			for point in area.get("shops", []) + area.get("rests", []):
				if counter and point.get("at") == counter:
					point[POINT_KEEPER] = actor_id
		kept += len(mine)
		dropped += len(hooks.get(a.id, [])) - len(mine)
		if mine:
			area["hooks"] = mine
		dest.write_text(dumps(area))
		if rel not in config["areas"]:
			config["areas"].append(rel)
	config["flags"] = sorted(set(config["flags"]) | set(game["flags"]))
	config["actors"] = sorted(set(config.get("actors", [])) | set(actors), key=str) + homed
	config["nameless_actors"] = sorted(set(config.get("nameless_actors", [])) | set(actors) | {h["id"] for h in homed})
	print(f"walking townspeople: {dict(walk_counts)}")
	# Objects whose talk point the placement put beside them (keepers behind counters): where to draw them.
	(args.out / "meta" / "keepers.json").write_text(json.dumps({"keepers": keepers}, indent="\t") + "\n")
	config["start"].update(game["start"])
	for vehicle in config.get("vehicles", []):
		if vehicle["id"] in game["vehicle_encounters"]:
			vehicle["encounters"] = game["vehicle_encounters"][vehicle["id"]]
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
	print(f"hooks: {kept} added, {dropped} left out (no such event in the scripts); {len(actors)} nameless actors")
	print(f"wrote {args.scratch}: game_cli --check {args.scratch}")


if __name__ == "__main__":
	sys.exit(main())
