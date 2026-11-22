"""The field object routines (`FieldObjectsJmpTbl`, run every field frame per object slot) as data.

Every routine's source is read for what its first frame sets (sprite mappings, animation speed, the move box
`$3C`-`$3F`, the timer) and which drivers it calls every frame. The drivers are the shared movement routines:
how they choose a step (random with a pause, random without one, a fixed course, toward or away from the
leader, a scripted velocity table), the speed table `FieldObj_NPCMove` uses (`d7`), and whether the object
turns to face the leader when talked to (the party member and NPC routines that branch to
`FieldObj_FacePlayer`; a message with `$F3` keeps the facing). Fixed courses and velocity tables are read
from the disassembly.

Units: a step is one 16 px cell; `NPCMove` speed table 0 moves 0.5 px a frame (32 frames a step), table 1
1 px (16 frames, the party's walking pace), table 2 2 px (8 frames). The move box keeps the object within
`start` steps of where it was placed toward one side and `max - start` toward the other, per axis.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import m68k  # noqa: E402
from asm import Asm  # noqa: E402

TABLE = "FieldObjectsJmpTbl"
DIRS = {0: None, 1: "north", 2: "south", 3: "west", 4: "east"}       # loc_4A150 index -> pad bit -> direction
SPEED_TABLES = {0: {"px_per_frame": 0.5, "frames_per_step": 32}, 1: {"px_per_frame": 1, "frames_per_step": 16},
	2: {"px_per_frame": 2, "frames_per_step": 8}}

# What each shared driver does, in words that stay true; the numbers come from the source below.
DRIVERS = {
	"FieldObj_GetRandomMove": "random",
	"FieldObj_GetRandomMove2": "random",
	"FieldObj_GetRandomMove3": "random_no_pause",
	"FieldObj_NPCMoveDown": "face_south",
	"loc_49DCA": "scurry",
	"loc_49E20": "random_horizontal",
	"loc_49BDA": "course",
	"loc_49E5C": "course",
	"loc_49C18": "watch_leader",
	"loc_49C86": "watch_leader",
}


def driver_code(a: Asm, label: str) -> list[str]:
	"""A driver's lines up to its `bra.w loc_4A144` (the source runs on into the next driver)."""
	out = []
	for line in m68k.Body(a, label).code:
		out.append(line)
		if re.search(r"bra\.w\s+loc_4A144", line):
			break
	return out


def is_driver(a: Asm, label: str) -> bool:
	"""A routine that ends by turning a direction index into a pad bit (loc_4A144): it picks the next step."""
	if label in DRIVERS:
		return True
	try:
		code = m68k.Body(a, label).code
		end = next((i for i, l in enumerate(code) if "loc_4A144" in l), None)
		return end is not None and not any(re.match(r"\s*rts", l) for l in code[:end])
	except m68k.Unsupported:
		return False


def guess_behavior(text: str) -> str:
	if "Character_1" in text:
		return "watch_leader"
	if "UpdateRNGSeed" in text:
		return "random" if "$1C(a4)" in text or "timer(a4)" in text else "random_no_pause"
	if re.search(r"lea\s+\(loc_\w+\)\.l,\s*a0", text) and "$1C(a4)" in text:
		return "course"
	if re.search(r"moveq\s+#[1-4],\s*d0", text):
		return "fixed_input"
	return "other"


def driver_params(a: Asm, label: str) -> dict:
	"""Masks, waits and course tables of a driver, read from its source."""
	code = driver_code(a, label)
	text = "\n".join(code)
	out = {"driver": label, "behavior": DRIVERS.get(label) or guess_behavior(text)}
	masks = [int(m.group(1), 16) for m in re.finditer(r"andi\.w\s+#\$([0-9A-F]+),\s*d0", text)]
	if out["behavior"] in ("random", "random_horizontal") and masks:
		out["pause_frames"] = [0, masks[0]]
		out["direction"] = "the pause's low 3 bits: 1-4 north, south, west, east, else stand" if out["behavior"] == "random" \
			else "west or east only (redrawn until the low 3 bits are 3 or 4)"
		out["move_chance"] = 0.5 if out["behavior"] == "random" else 1.0
	elif out["behavior"] == "random_no_pause":
		out["pause_frames"] = [0, 0]
		out["move_chance"] = 0.5
		out["direction"] = "random low 3 bits at each step's end: 1-4 north, south, west, east, else stand a frame"
	elif out["behavior"] == "face_south":
		out["facing"] = "south"
	elif out["behavior"] == "scurry":
		waits = [int(m.group(1), 16) for m in re.finditer(r"move\.w\s+#\$([0-9A-F]+),\s*\$1C\(a4\)", text)]
		out["rule"] = ("on a frame with Main_Frame_Count % 4 == 0: a step south (north when the seed is 0), then a "
			f"pause of {waits[0] if waits else '?'} frames; on other frames: a step west or east by the seed's low bit")
	elif out["behavior"] == "course":
		table = next((m.group(1) for m in re.finditer(r"lea\s+\((loc_\w+)\)\.l,\s*a0", text)), None)
		if table:
			data = a.blob(table)
			steps = []
			for b in data:
				if b == 0xFF:
					break
				steps.append(DIRS.get(b, f"${b:02X}"))
			out["course"] = steps
			out["course_table"] = table
	elif out["behavior"] == "fixed_input":
		ids = [int(m.group(1)) for m in re.finditer(r"moveq\s+#([1-4]),\s*d0", text)]
		out["facing"] = DIRS.get(ids[0])
		out["rule"] = "pushes toward one direction every frame: a step when the box allows, else a turn"
	elif out["behavior"] == "watch_leader":
		out["rule"] = "steps relative to the leader's position (blocks or follows); see the routine"
	return out


def parse(a: Asm, label: str) -> dict:
	body = m68k.Body(a, label)
	code = [l.strip() for l in body.code]
	text = "\n".join(code)
	out = {"label": label, "line": a.label_line(label) if label in a.labels else None}
	def field(off: int, names: tuple = ()) -> int | None:
		pats = [rf"\${off:X}\(a4\)"] + [rf"{n}\(a4\)" for n in names]
		for line in code:
			if m := re.match(r"move\.[bwl]\s+#\$?([0-9A-Fa-f]+),\s*(.+)$", line):
				if any(re.fullmatch(p, m.group(2)) for p in pats):
					return int(m.group(1), 16) if "$" in line.split(",")[0] else int(m.group(1))
		return None
	for off, key, names in ((0x8, "mappings_addr", ("mappings_addr",)), (0xC, "mappings", ("mappings",))):
		for line in code:
			if m := re.match(r"move\.l\s+#(\w+),\s*(.+)$", line):
				if m.group(2) in (f"${off:X}(a4)", f"{names[0]}(a4)"):
					out[key] = m.group(1)
					break
	dur = field(0x11, ("mappings_duration",))
	if dur is not None:
		out["anim_frames"] = dur
	box_max, box_start = field(0x3C, ("x_max_move_boundary",)), field(0x3E, ("x_move_boundary",))
	if box_max is not None and box_start is not None:
		mx, my, sx, sy = box_max >> 8, box_max & 0xFF, box_start >> 8, box_start & 0xFF
		out["box_steps"] = {"x": [-sx, mx - sx], "y": [-sy, my - sy]}
	calls = []
	for line in code:
		if m := re.match(r"(?:bsr\.[ws]|jsr|jmp|bra\.w)\s+\(?(\w+)\)?", line):
			calls.append(m.group(1))
	out["calls"] = calls
	d7 = re.findall(r"moveq\s+#(\d+),\s*d7\s*\n(?:bsr\.w|jsr)\s+\(?FieldObj_NPCMove", text)
	if d7:
		out["speed"] = SPEED_TABLES.get(int(d7[0]), {"table": int(d7[0])})
	elif "loc_4A414" in calls:
		out["speed"] = {"move": "loc_4A414 (the ducks' horizontal step table)"}
	drivers = [c for c in calls if is_driver(a, c)]
	if drivers:
		out["movement"] = driver_params(a, drivers[0])
	elif "FieldObj_GetInput" in calls:
		out["movement"] = {"behavior": "scripted", "rule": "moved by events (FieldObj_GetAutoInput / the event's input)"}
	elif "FieldObj_UpdatePosition" in calls and re.search(r"lea\s+\((loc_\w+)\)\.l,\s*a0", text) and "$20(a4)" in text:
		table = re.search(r"lea\s+\((loc_\w+)\)\.l,\s*a0", text).group(1)
		vel = [b - 256 if b > 127 else b for b in a.blob(table)[0::2]]
		out["movement"] = {"behavior": "velocity_table", "table": table, "x_px_per_frame": vel,
			"loop_frames": len(vel)}
	elif "FieldObj_Animate" in calls or "FieldObj_Animate2" in calls:
		out["movement"] = {"behavior": "static_animated"}
	else:
		out["movement"] = {"behavior": "static"}
	beh = out["movement"]["behavior"]
	if "FieldObj_FacePlayer" in calls:
		out["after_talk"] = "faces the leader (FieldObj_FacePlayer)"
	elif beh in ("face_south", "fixed_input"):
		out["after_talk"] = "returns to its facing the next frame"
	elif beh in ("random", "random_no_pause", "random_horizontal", "course", "scurry", "watch_leader"):
		out["after_talk"] = "keeps the facing it was turned to until its next step"
	else:
		out["after_talk"] = "keeps the facing it was turned to"
	return out


KIND_BY_LABEL = [
	(r"Mouse|Butterfly|Duck|Penguin|MuskCat(?!Chief)|Rocky|StrayRocky|KingRappy|Tinkerbell", "animal"),
	(r"Fire|Torch|Dust|Snow|SayaStars|AngerLines|LightCircle|Flaeli$|Beam|Ray$|Splinter", "effect"),
	(r"NPCType|^loc_4|Prisoner|Pana|Esper|Patient|Stripper|Customer|Priest|Juza|Tallas", "npc"),
	(r"Chest|Elevator|Statue|CaveWallPiece|Barrier|Door|Pennant|Carving|Gravestone|Rocks|Mirror|InvisibleBlock", "prop"),
]


def kind_of(label: str, info: dict) -> str:
	if label in ("FieldObj_None",):
		return "none"
	if re.match(r"FieldObj_(Chaz|Alys|Hahn|Rune|Gryz|Rika|Demi|Wren|Raja|Kyra|Seth)$", label):
		return "party"
	if re.search(r"LandRover|IceDigger|Hydrofoil|Landale|Spaceship|PropulsiveJet|World", label):
		return "vehicle"
	for pat, kind in KIND_BY_LABEL:
		if re.search(pat, label):
			return kind
	if label.startswith("FieldObj_NPC"):
		return "npc"
	return "story"


def decode(a: Asm) -> list[dict]:
	names = a.jump_table(TABLE)
	m68k.setup(a, set(names) | {n for n in a.labels if n.startswith("FieldObj_")})
	comments = {}
	start = a.labels[TABLE]
	for line in a.lines[start + 1:start + 1 + len(names) + 4]:
		if m := re.match(r"\s*bra\.w\s+(\w+)\s*;\s*(\$?[0-9A-Fa-f]+)\s*(?:;\s*(.+))?$", line):
			if m.group(3):
				comments[m.group(1)] = m.group(3).strip()
	out = []
	for i, label in enumerate(names):
		entry = {"type": f"${4 * i:X}", "label": label}
		try:
			entry.update(parse(a, label))
		except (m68k.Unsupported, KeyError) as e:
			entry["error"] = str(e)
		if label in comments:
			entry["disasm_note"] = comments[label]
		elif label in a.labels:
			prev = a.lines[a.labels[label] - 1].strip()
			if prev.startswith(";") and not set(prev) <= set("; -="):
				entry["disasm_note"] = prev.lstrip("; ")
		entry["kind"] = kind_of(label, entry)
		out.append(entry)
	return out


if __name__ == "__main__":
	import json
	for e in decode(Asm()):
		print(json.dumps({k: e.get(k) for k in ("type", "label", "kind", "movement", "speed", "box_steps", "turns_to_face")})[:300])
