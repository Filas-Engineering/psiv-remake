"""Walk route segments of Phantasy Star IV (USA) on the emulator harness with its own random battles, for model.py to
check against.

    ~/tools/venv/bin/python -I tools/import/pacing/realgame.py [SEGMENT ...] [--runs 8] [--out source-material/import/pacing]

Each run loads a checkpoint state of the capture recipe (tools/import/capture), idles a random number of frames
(the beam counter moves the rolls), then walks the segment's cells with nav.py's planner on the converted collision.
Random battles come as the game rolls them and are fought by battlelog.py's driver through the battle menus with
attacks only. No RAM is written: the party, its levels and the encounter counter are the state's own.

Per run the log holds the steps walked per map, every battle (formation bytes, the experience total, Vehicle_Index)
and each member's level and experience at the start and the end. Writes OUT/realgame.json.
"""
import argparse
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE.parent / "capture"))
sys.path.insert(0, str(HERE.parent / "verify"))
import battlelog as BL  # noqa: E402
import nav  # noqa: E402
import psivram  # noqa: E402
from gpgx import Emu  # noqa: E402

ROOT = HERE.parents[2]
COUNTER = 0xECE4

SEGMENTS = {
	# Academy basement from its entry to the Igglanova's door (tools/import/opening.txt's cells): the first room, B1, B2.
	"basement": {"state": "basement", "cells": [(40, 10), (32, 9), (24, 14), (14, 19), (15, 11)]},
	# Motavia outside Piata: opening.txt's rounds of battles between (60,128) and (46,145), six round trips.
	"motavia_rounds": {"state": "motavia_trees", "cells": [(60, 128), (46, 145)] * 6},
}


class Keep:
	"""battlelog's logger, keeping only each battle's formation bytes and enemy stat blocks."""

	def __init__(self):
		self.start = None

	def write(self, kind, emu, **fields):
		if kind == "battle_start":
			self.start = fields


class Counter:
	"""Counts the leader's cell changes on the field per map, frame by frame."""

	def __init__(self, emu):
		self.emu, self.steps = emu, {}
		self.last = None
		orig = emu.run

		def run(n=1, keys=None):
			for _ in range(n):
				orig(1, keys)
				self.tick()
		emu.run = run

	def tick(self):
		e = self.emu
		if e.r16(psivram.GAME_MODE) != 0x0C:
			self.last = None
			return
		m = e.r16(psivram.FIELD_MAP)
		c, aligned = nav.leader_cell(e)
		if not aligned:
			return
		if self.last and self.last[0] == m and self.last[1] != c:
			self.steps[m] = self.steps.get(m, 0) + 1
		self.last = (m, c)


EXIT_CELLS, GRIDS = {}, {}
_plan = nav.plan


def plan_off_exits(grid, start, goal, blocked):
	"""nav.plan with the area's exit cells blocked unless they are the goal: a walk leaves only where it means to."""
	return _plan(grid, start, goal, blocked | (EXIT_CELLS.get(id(grid), set()) - {goal}))


nav.plan = plan_off_exits


def load_exits(maps):
	if not GRIDS:
		for aid in set(maps.ids):
			p = maps.areas / f"{aid}.json"
			if p.exists():
				a = json.loads(p.read_text())
				GRIDS[aid] = a["map"]
				EXIT_CELLS[id(a["map"])] = {tuple(x["at"]) for x in a.get("exits", [])}
	maps.cache.update(GRIDS)


def members(e):
	out = {}
	for c in [e.r8(BL.PARTY_SLOTS + i) for i in range(5)]:
		if c < 11:
			b = BL.CHAR_STATS + 0x80 * c
			out[c] = {"level": e.r16(b + 0x08), "exp": e.r32(b + 0x0A), "hp": e.r16(b + 0x0E), "status": e.r8(b + 0x16)}
	return out


def run_segment(emu, steps, name, seg, rng):
	emu.load_state(BL.STATES / f"{seg['state']}.state")
	emu.run(rng.randint(1, 400), "")
	steps.steps, steps.last = {}, None
	log = Keep()
	drv = BL.Driver(emu, log, {"policy": {"attack": 1}}, rng)
	rec = {"segment": name, "start": members(emu), "counter_start": emu.r8(COUNTER), "battles": [], "outcome": "done"}
	maps = drv.maps
	load_exits(maps)
	for goal in seg["cells"]:
		tries = 0
		while tries < 60:
			tries += 1
			mode = emu.r16(psivram.GAME_MODE)
			if mode in (BL.MODE_LOAD_BATTLE, BL.MODE_BATTLE) or mode == 0x0C and emu.r16(0xEC20) == 0x14:
				before = members(emu)
				vehicle = emu.r16(BL.VEHICLE_INDEX)
				fmap = emu.r16(psivram.FIELD_MAP)
				alive = drv.battle()
				drv.decide_reset()
				after = members(emu)
				enemies = [int(b[0x60 * 2:0x62 * 2], 16) for b in log.start["enemies"] if int(b[0x10 * 2:0x12 * 2], 16)]
				rec["battles"].append({"map": fmap, "formation": log.start["formation"], "enemy_exp": enemies,
					"event_battle": log.start["event_battle"], "vehicle": vehicle, "gained": {c: after[c]["exp"] - before[c]["exp"] for c in after if c in before},
					"standing": sum(1 for c in before.values() if not c["status"] & 0x44)})
				if not alive:
					rec["outcome"] = "defeat"
					break
				continue
			cell, aligned = nav.leader_cell(emu)
			if cell == goal and aligned:
				break
			m0 = emu.r16(psivram.FIELD_MAP)
			nav.goto(emu, maps, goal, log=lambda *a: None, max_frames=3000)
			if emu.r16(psivram.FIELD_MAP) != m0:
				emu.run(60, "")
				break
		if rec["outcome"] != "done":
			break
	rec["end"] = members(emu)
	rec["steps"] = {f"{m:#x}": n for m, n in steps.steps.items()}
	return rec


def main():
	ap = argparse.ArgumentParser()
	ap.add_argument("segments", nargs="*")
	ap.add_argument("--runs", type=int, default=8)
	ap.add_argument("--seed", default="1")
	ap.add_argument("--rom", default=str(ROOT / "source-material/import/rom/psiv-usa.bin"))
	ap.add_argument("--out", default=str(ROOT / "source-material/import/pacing"))
	args = ap.parse_args()
	out = Path(args.out)
	out.mkdir(parents=True, exist_ok=True)
	emu = Emu(Path(args.rom), workdir=out / ".work")
	steps = Counter(emu)
	path = out / "realgame.json"
	results = json.loads(path.read_text()) if path.exists() else {}
	for name in args.segments or list(SEGMENTS):
		runs = []
		for k in range(args.runs):
			rng = random.Random(f"{args.seed}:{name}:{k}")
			r = run_segment(emu, steps, name, SEGMENTS[name], rng)
			runs.append(r)
			print(f"{name} run {k}: {sum(r['steps'].values())} steps, {len(r['battles'])} battles, {r['outcome']}, "
				f"levels {[(c, v['level']) for c, v in r['end'].items()]}", flush=True)
		results[name] = runs
		path.write_text(json.dumps(results, indent=1))


if __name__ == "__main__":
	main()
