#!/usr/bin/env python3
"""The Xanafalgue of the academy basement on the original (Genesis Plus GX), from the capture recipe's `basement`
checkpoint: walk into the right-hand corridor and log, every frame, the leader's and the Xanafalgue's position
(Field_Obj_Secondary slot 0) and TempEveFlag_Xanafalgue, with a frame every few frames.

~/tools/venv/bin/python -I tools/import/investigate/capture_xanafalgue.py [--state FILE] [--out DIR]
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools/import/capture"))
from capture import Runner  # noqa: E402
from gpgx import Emu  # noqa: E402
import nav  # noqa: E402

CHAR1 = 0xC000
OBJ0 = 0xC300
TEMP_FLAGS = 0xF140
XANAFALGUE_FLAG = 0x13


def snapshot(e: Emu) -> str:
	lx, ly = e.r16(CHAR1 + 0x30), e.r16(CHAR1 + 0x34)
	ot = e.r16(OBJ0)
	ox, oy = e.r16(OBJ0 + 0x30), e.r16(OBJ0 + 0x34)
	vx = e.r32(OBJ0 + 0x20)
	flag = (e.r8(TEMP_FLAGS + XANAFALGUE_FLAG // 8) >> (7 - XANAFALGUE_FLAG % 8)) & 1
	return (f"map={e.r16(0xEC28):04X} leader=({lx},{ly}) cell=({lx // 16},{ly // 16 + 1}) obj0 type={ot:04X} "
		f"pos=({ox},{oy}) cell=({ox // 16},{oy // 16 + 1}) xstep={vx:08X} flag={flag}")


def main() -> int:
	ap = argparse.ArgumentParser()
	ap.add_argument("--state", type=Path, default=ROOT / "source-material/import/capture/states/basement.state")
	ap.add_argument("--out", type=Path, default=ROOT / "source-material/import/investigate/capture")
	ap.add_argument("--rom", type=Path, default=ROOT / "source-material/import/rom/psiv-usa.bin")
	ap.add_argument("--disasm", type=Path, default=Path.home() / "ps4-sega/psivrecomp/disasm/ps4disasm")
	args = ap.parse_args()
	(args.out / "states").mkdir(parents=True, exist_ok=True)
	shutil.copy(args.state, args.out / "states" / args.state.name)
	emu = Emu(args.rom, workdir=args.out / ".work")
	maps = nav.Maps(ROOT / "source-material/import/game_full/areas", args.disasm / "ps4.constants.asm")
	run = Runner(emu, args.out, 3, maps)
	run.do(["autofight", "off"])
	emu.load_state(args.out / "states" / args.state.name)
	print("start", snapshot(emu))
	run.do(["shot", "xana_00_start"])
	# Walk down the entrance room's column toward the corridor, a step at a time, logging each frame.
	n = 0
	last = None
	for step in range(14):
		for f in range(16):
			emu.run(1, "D")
			s = snapshot(emu)
			if s != last:
				print(f"@{emu.frames} D {s}")
				last = s
			n += 1
			if n % 8 == 0:
				run.do(["shot", f"xana_{n:03d}"])
	for f in range(160):
		emu.run(1, "")
		s = snapshot(emu)
		if s != last:
			print(f"@{emu.frames} - {s}")
			last = s
		n += 1
		if n % 8 == 0:
			run.do(["shot", f"xana_{n:03d}"])
	print("end", snapshot(emu))
	return 0


if __name__ == "__main__":
	sys.exit(main())
