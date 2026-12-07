"""Record the original's field motion on Genesis Plus GX: CRAM, scroll and field objects per frame.

    ~/tools/venv/bin/python -I tools/import/motion/record.py [--state NAME] [--frames N] [--only AREA,AREA]

From a field checkpoint of the capture harness (default `motavia_trees`), each target map is loaded the way a
door loads it (Field_Map_Index, Map_Start_X/Y_Pos from a door that leads there, Game_Mode_Index = 8), with the
event and temporary flags its routines need set first, then left idle for N frames (default 240). Per frame
the recording keeps Main_Frame_Count, the 64 CRAM colours (as $0BGR words), VSRAM, the VDP's horizontal
scroll table (the first 224 lines), the camera, and every field object slot (type, position, facing, art
tile). One JSON file per target goes to source-material/import/motion/recordings/.
"""
from __future__ import annotations

import argparse
import ctypes as C
import gzip
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "capture"))
from asm import ROOT, Asm  # noqa: E402
from gpgx import Emu  # noqa: E402
import maps as mapmod  # noqa: E402

OUT = ROOT / "source-material/import/motion/recordings"
STATES = ROOT / "source-material/import/capture/states"
ROM = ROOT / "source-material/import/rom/psiv-usa.bin"

GAME_MODE, FIELD_ROUTINE, FIELD_MAP = 0xEF00, 0xEC20, 0xEC28
MAP_START_FACING, MAP_START_ALIGN, MAP_START_X, MAP_START_Y = 0xEC44, 0xEC46, 0xEC48, 0xEC4A
MAP_LOAD_FLAGS = 0xEC4E
WIN_PLANE_END = 0xEC98           # past $6040 while a field text window is open
FRAME_COUNT = 0xEF1C
CAMERA_X_FG, CAMERA_Y_FG, CAMERA_Y_BG, CAMERA_X_BG = 0xEF94, 0xEF90, 0xEF98, 0xEF9C
OBJECTS = 0xC000                 # Field_Objects_Memory: $40 slots of $40 bytes
FLAG_BASE = {"event": 0xF100, "chest": 0xF120, "temp": 0xF140}


class Vdp:
	def __init__(self, emu: Emu):
		lib = emu.lib
		self.vram = (C.c_uint8 * 0x10000).in_dll(lib, "vram")
		self.cram = (C.c_uint16 * 0x40).in_dll(lib, "cram")
		self.vsram = (C.c_uint16 * 0x40).in_dll(lib, "vsram")
		self.reg = (C.c_uint8 * 0x20).in_dll(lib, "reg")

	def colors(self) -> list[int]:
		out = []
		for v in self.cram:
			v = int(v)
			r, g, b = v & 7, (v >> 3) & 7, (v >> 6) & 7
			out.append(b << 9 | g << 5 | r << 1)
		return out

	def hscroll(self, lines: int = 224) -> list[list[int]]:
		base = (int(self.reg[13]) & 0x3F) << 10
		v = self.vram
		rd = lambda a: int(v[(a ^ 1) & 0xFFFF])
		mode = int(self.reg[11]) & 3
		out = []
		for y in range(lines):
			row = {0: 0, 2: y & ~7, 3: y}.get(mode, y & 7)
			a = base + row * 4
			fg = (rd(a) << 8 | rd(a + 1)) & 0x3FF
			bg = (rd(a + 2) << 8 | rd(a + 3)) & 0x3FF
			out.append([fg, bg])
		return out


def set_flag(e: Emu, kind: str, flag: int, on: bool = True):
	addr = FLAG_BASE[kind] + (flag & 0xFF) // 8
	bit = 7 - (flag & 7)
	v = e.r8(addr)
	e.w8(addr, v | (1 << bit) if on else v & ~(1 << bit))


def door_into(a: Asm, mid: int) -> tuple[int, int, int] | None:
	"""(spawn x, spawn y, facing) of a door from another map that leads into map `mid`."""
	for f in sorted(mapmod.DUMP.glob("map_*.json")):
		d = json.loads(f.read_text())
		for door in d.get("doors", []):
			if door.get("dest_map_id") == mid:
				return door["spawn_x"], door["spawn_y"], door.get("spawn_facing", 0)
	return None


def objects(e: Emu) -> list[dict]:
	out = []
	for i in range(0x40):
		b = OBJECTS + 0x40 * i
		t = e.r16(b)
		if t:
			out.append({"slot": i, "type": t & 0x7FFC, "x": e.r16(b + 0x30), "y": e.r16(b + 0x34),
				"routine": e.r16(b + 0x6), "art": e.r16(b + 0x16), "facing": e.r8(b + 0xA)})
	return out


def load_map(e: Emu, a: Asm, mid: int, flags: list[tuple[str, int]], spawn) -> bool:
	for kind, flag in flags:
		set_flag(e, kind, flag)
	x, y, facing = spawn
	e.w16(FIELD_MAP, mid)
	e.w16(MAP_START_X, x)
	e.w16(MAP_START_Y, y)
	e.w16(MAP_START_FACING, facing)
	e.w16(MAP_START_ALIGN, 4)
	e.w8(MAP_LOAD_FLAGS, 0)
	e.w16(GAME_MODE, 8)
	for _ in range(600):
		e.run(1, "")
		if e.r16(GAME_MODE) == 0x0C and e.r16(FIELD_MAP) == mid:
			break
	else:
		return False
	# let the place name window, the fade in and any arrival event finish (its messages closed with C):
	# the field routine back at controls for 30 frames
	steady = 0
	for t in range(4000):
		if e.r16(GAME_MODE) == 0x0C and e.r16(WIN_PLANE_END) > 0x6040 and t % 20 == 0:
			e.tap("C", 4, 12)
			steady = 0
			continue
		e.run(1, "")
		steady = steady + 1 if e.r16(FIELD_ROUTINE) == 0 and e.r16(GAME_MODE) == 0x0C else 0
		if steady >= 30:
			break
	return e.r16(GAME_MODE) == 0x0C and e.r16(FIELD_MAP) == mid and e.r16(FIELD_ROUTINE) == 0


def record(e: Emu, vdp: Vdp, frames: int, pad: str = "") -> list[dict]:
	out = []
	for _ in range(frames):
		e.run(1, pad)
		out.append({"fc": e.r16(FRAME_COUNT), "mode": e.r16(GAME_MODE), "routine": e.r16(FIELD_ROUTINE), "map": e.r16(FIELD_MAP),
			"cram": vdp.colors(), "vsram": [int(v) & 0x3FF for v in vdp.vsram[:40]],
			"hscroll": vdp.hscroll(), "camera": [e.r16(CAMERA_X_FG), e.r16(CAMERA_Y_FG), e.r16(CAMERA_X_BG), e.r16(CAMERA_Y_BG)],
			"objects": objects(e)})
	return out


def main():
	ap = argparse.ArgumentParser()
	ap.add_argument("--state", default="motavia_trees")
	ap.add_argument("--frames", type=int, default=240)
	ap.add_argument("--only", default="")
	ap.add_argument("--targets", default=str(ROOT / "source-material/import/motion/targets.json"))
	args = ap.parse_args()
	a = Asm()
	targets = json.loads(Path(args.targets).read_text())
	only = set(filter(None, args.only.split(",")))
	OUT.mkdir(parents=True, exist_ok=True)
	e = Emu(ROM, workdir=OUT / ".work")
	vdp = Vdp(e)
	e.load_state(STATES / f"{args.state}.state")
	base = e.lib.retro_serialize_size()
	snap = C.create_string_buffer(base)
	e.lib.retro_serialize(snap, base)
	for t in targets:
		if only and t["name"] not in only:
			continue
		e.lib.retro_unserialize(snap, base)
		mid = int(t["map_id"][1:], 16)
		spawn = tuple(t["spawn"]) if t.get("spawn") else door_into(a, mid) or (32, 32, 0)
		ids = t.get("flag_ids")
		if ids is None:
			# a target written by hand names its flags; the constants give their numbers
			prefixes = (("EventFlag_", "event"), ("TempEveFlag_", "temp"), ("ChestFlag_", "chest"))
			ids = [[kind, a.constants[f]] for f in t.get("flags", []) for prefix, kind in prefixes if f.startswith(prefix)]
		flags = [(k, v) for k, v in ids]
		settled = load_map(e, a, mid, flags, spawn)
		# an arrival event that never ends still leaves the map on screen (some events run the map updates)
		ok = e.r16(GAME_MODE) == 0x0C and e.r16(FIELD_MAP) == mid
		rec = record(e, vdp, args.frames, t.get("pad", "")) if ok else []
		doc = {"target": t, "spawn": list(spawn), "loaded": ok, "event_running": ok and not settled,
			"start_frame": e.frames - len(rec), "frames": rec}
		with gzip.open(OUT / f"{t['name']}.json.gz", "wt") as f:
			json.dump(doc, f)
		print(f"{t['name']}: map {t['map_id']} loaded={ok} frames={len(rec)}"
			+ (f" mode={rec[-1]['mode']:02X} map=${rec[-1]['map']:03X}" if rec else ""), flush=True)


if __name__ == "__main__":
	main()
