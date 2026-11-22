"""Conveyor belts and moving platforms (Vahal Fort, the Weapon Plant) as data.

Belts: the map update routines `MapUpdate_*ConveyorBelts` write a chunk id from a sequence table into fixed
FG layout addresses every frame (index Main_Frame_Count & 7), which animates the belts; a sequence and its
reverse are swapped by a terminal's temporary flag. Those addresses are the belt chunks. The run-event
`RunEvent_*ConveyorBelt` picks the carrying event from the leader's position (a list of boxes, first hit wins) and the same flags
reverse it; `Event_ConveyorBelt{Down,Up,Right,Left}` (event $1D-$20) then walks the party one cell at a time
in that direction while the chunk under the leader is a belt chunk ($A8-$AB). The run-event's tests are
`XYRangeJmpTbl` entry 2 (`XYRange_XYPlus20`, d4 = 8 is a byte offset): a 32 px box at (X, Y) of the leader's
position (x / 16 = cell x, y / 16 + 1 = cell y), one per belt end.

Platforms: `Event_*MovingPlatform*` (events $15-$1A) read two tables: the platform's start (x, y, the chunk
pair under it) per flag state, and the ride (velocity 8.8 px per frame, x, target y, the chunk pair written
while it moves). The ride moves the platform object, the party and the camera along y until the target, then
toggles the platform's temporary flag; `MapDataMan_*MovPlatforms` puts the platform chunks back by that flag
at load and `MapDataMan_MovingPlatforms` clears the flags.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import m68k  # noqa: E402
from asm import Asm, num  # noqa: E402

BELT_EVENTS = {0x1D: "south", 0x1E: "north", 0x1F: "east", 0x20: "west"}
REVERSE = {"south": "north", "north": "south", "east": "west", "west": "east"}


def words(a: Asm, label: str) -> list[int]:
	b = a.blob(label)
	return [int.from_bytes(b[i:i + 2], "big") for i in range(0, len(b), 2)]


def belt_groups(a: Asm, label: str) -> list[dict]:
	"""The belt chunk groups of a MapUpdate_*ConveyorBelts routine: layout addresses, the chunk sequence, and
	the flag that swaps in the reversed sequence."""
	code = [l.strip() for l in m68k.Body(a, label).code]
	groups, flag, cur = [], None, None
	for i, line in enumerate(code):
		if m := re.match(r"lea\s+\((loc_\w+)\)\.l,\s*a2", line):
			cur = {"addresses_table": m.group(1), "flag": None}
			groups.append(cur)
		elif (m := re.match(r"lea\s+\((loc_\w+)\)\.l,\s*a3", line)) and cur is not None:
			if "sequence" not in cur:
				cur["sequence"] = m.group(1)
			else:
				cur["flag_sequence"] = m.group(1)
				cur["flag"] = flag
		elif m := re.match(r"move\.b\s+#(TempEveFlag_\w+),\s*d0", line):
			flag = m.group(1)
		elif line.startswith("moveq") and line.endswith("d1") and "#0" in line:
			flag = flag if any("TempEveFlags_Test" in l for l in code[i:i + 5]) else None
	for g in groups:
		g["addresses"] = [w & 0xFFFF for w in words(a, g["addresses_table"])]
		g["chunks"] = [f"${b:02X}" for b in a.blob(g["sequence"])]
		if "flag_sequence" in g:
			g["flag_chunks"] = [f"${b:02X}" for b in a.blob(g["flag_sequence"])]
	return groups


def belt_regions(a: Asm, label: str) -> list[dict]:
	"""The run-event's position cascade: (x max, y max) -> the event and the flag that reverses it."""
	body = m68k.Body(a, label)
	code = [l.strip() for l in body.code]
	regions, x = [], None
	for line in code:
		if m := re.match(r"move\.w\s+#(\$[0-9A-F]+),\s*d0", line):
			x = num(m.group(1))
		elif (m := re.match(r"move\.w\s+#(\$[0-9A-F]+),\s*d1", line)) and x is not None:
			regions.append({"x_max": x, "y_max": num(m.group(1))})
		elif (m := re.match(r"bne\.w\s+(loc_\w+)", line)) and regions and "target" not in regions[-1]:
			regions[-1]["target"] = m.group(1)
	for r in regions:
		t = body.targets.get(r.pop("target"))
		tail = [l.strip() for l in body.code[t + 1:t + 8]]
		ev = [num(m.group(1)) for l in tail if (m := re.match(r"move\.w\s+#(\$[0-9A-F]+),\s*\(Event_Index\)", l))]
		fl = [m.group(1) for l in tail if (m := re.match(r"move\.b\s+#(TempEveFlag_\w+),\s*d0", l))]
		r["direction"] = BELT_EVENTS.get(ev[0]) if ev else None
		if fl and len(ev) > 1:
			r["flag"] = fl[0]
			r["direction_when_flag"] = BELT_EVENTS.get(ev[1])
		r["box_px"] = [r.pop("x_max"), r.pop("y_max"), 32, 32]
		x, y = r["box_px"][:2]
		r["cells"] = [[x // 16 + i, y // 16 + 1 + j] for j in (0, 1) for i in (0, 1)]
	return regions


def belts(a: Asm, maps: list[dict]) -> list[dict]:
	out = []
	for index, update, event in ((0x11, "MapUpdate_VahFortConveyorBelts", "RunEvent_VahFortConveyorBelt"),
			(0x12, "MapUpdate_WpnPlntConveyorBelts", "RunEvent_WpnPlntConveyorBelt")):
		groups, regions = belt_groups(a, update), belt_regions(a, event)
		for mp in maps:
			if index not in mp.get("map_updates", []):
				continue
			stride = mp["layout_sizes"][0] + 1
			chunks = {}
			for g in groups:
				for addr in g["addresses"]:
					off = addr - 0xA000
					chunks[(off % stride, off // stride)] = g
			# each trigger box carries the party across the belt chunks in a line from it
			step = {"north": (0, -1), "south": (0, 1), "east": (1, 0), "west": (-1, 0)}
			owner = {}
			for r in regions:
				cx, cy = r["box_px"][0] // 32, (r["box_px"][1] + 16) // 32
				dx, dy = step[r["direction"]]
				c = (cx, cy)
				if c not in chunks:
					c = (cx + dx, cy + dy)
				while c in chunks and c not in owner:
					owner[c] = r
					c = (c[0] + dx, c[1] + dy)
			cells = []
			for (cx, cy), g in sorted(chunks.items()):
				r = owner.get((cx, cy))
				cells.append({"chunk_cell": [cx, cy], "cells": [[cx * 2 + i, cy * 2 + j] for j in (0, 1) for i in (0, 1)],
					"animation": g["chunks"], "animation_when_flag": g.get("flag_chunks"), "animation_flag": g["flag"],
					"direction": r and r["direction"], "reverse_flag": r and r.get("flag"),
					"direction_when_flag": r and r.get("direction_when_flag")})
			out.append({"area": mp["area"], "map_update": f"${index:02X}", "update_label": update, "event_label": event,
				"frame_rule": "chunk = sequence[Main_Frame_Count & 7], planes redrawn every other frame",
				"carry": "Event_ConveyorBelt*: one cell at a time at the party's walking pace while the chunk under the leader is $A8-$AB",
				"regions": regions, "belts": cells})
	return out


def platforms(a: Asm) -> list[dict]:
	out = []
	for label in sorted(l for l in a.labels if re.fullmatch(r"Event_(VahFort|WpnPlnt)MovingPlatform\d", l)):
		code = [l.strip() for l in m68k.Body(a, label).code]
		tables = [m.group(1) for l in code if (m := re.match(r"lea\s+(loc_\w+)\(pc\),\s*a3", l))]
		flag = next((m.group(1) for l in code if (m := re.match(r"moveq\s+#(TempEveFlag_\w+),\s*d0", l))), None)
		axis = "y" if any(re.search(r"add\.l\s+d0,\s*\$34\(a4\)", l) for l in code) else "x"
		if len(tables) < 2:
			continue
		t1, t2 = a.blob(tables[0]), a.blob(tables[1])
		starts = [{"x": int.from_bytes(t1[i:i + 2], "big"), "y": int.from_bytes(t1[i + 2:i + 4], "big"),
			"chunks": [f"${t1[i + 4]:02X}", f"${t1[i + 5]:02X}"]} for i in range(0, 12, 6)]
		rides = []
		for i in range(0, 16, 8):
			v = int.from_bytes(t2[i:i + 2], "big")
			v = v - 0x10000 if v & 0x8000 else v
			rides.append({"px_per_frame": v / 256, "x": int.from_bytes(t2[i + 2:i + 4], "big"),
				"target_y": int.from_bytes(t2[i + 4:i + 6], "big"), "chunks_while_moving": [f"${t2[i + 6]:02X}", f"${t2[i + 7]:02X}"]})
		out.append({"label": label, "flag": flag, "axis": axis, "tables": tables,
			"flag_clear": {"start": starts[0], "ride": rides[0]}, "flag_set": {"start": starts[1], "ride": rides[1]},
			"wait_frames_before": 60, "object": "$124 (loc_4D2D0, the platform sprite)"})
	return out


if __name__ == "__main__":
	import json
	import maps as mapmod
	A = Asm()
	m68k.setup(A, set(A.jump_table("MapUpdateJmpTbl")) | {l for l in A.labels if l.startswith(("RunEvent_", "Event_"))})
	print(json.dumps(belts(A, mapmod.load(A)), indent=None)[:1500])
	print(json.dumps(platforms(A))[:1500])
