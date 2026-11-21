"""Measure the original's random encounter rate per step, on foot and aboard each vehicle, and the steps after a battle.

    ~/tools/venv/bin/python -I tools/import/verify/encounters.py [--steps N] [--battles N] [--out DIR]

RunRandomBattles (ps4.asm) runs once per finished step: it decrements the counter at $ECE4 (10 after a map load or a
battle), and once the counter reaches 0 it holds it at 1 and rolls UpdateRNGSeed: on foot a battle when the seed's high
word & $1F is 0. Aboard it means to test & $7F, but it checks `tst.b (Vehicle_Index).w`, the high byte of a word that
holds 0 to 3, so the vehicle branch never runs. This script measures what happens.

Each mode starts from the capture recipe's Motavia checkpoint and walks back and forth on the world map. A step is the
leader's x or y step duration going back to 0. A battle is Game_Mode_Routine turning $14 (FieldRoutine_Battle).

* `rate`: every battle is cancelled the frame it is flagged (Game_Mode_Routine put back, a logged setup write), so the
  walk goes on: battles per step past the grace. Aboard, Vehicle_Index is set on the field (a logged setup write) so
  RunRandomBattles runs from FieldRoutine_VehicleControls with the vehicle's index in RAM.
* `grace`: real battles, escaped with RUN through the battle driver of battlelog.py, then the counter at $ECE4 once
  the field is back and the steps to the next battle.

Writes OUT/encounters.json.
"""
import argparse
import json
import math
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE.parent / "capture"))
sys.path.insert(0, str(HERE))
from gpgx import Emu  # noqa: E402
import battlelog as BL  # noqa: E402

ROOT = HERE.parents[2]
GAME_MODE, ROUTINE, COUNTER, MOVING, RNG = 0xEF00, 0xEC20, 0xECE4, 0xECE5, 0xEF0C
LEADER = 0xC000
X_STEP, Y_STEP, X_POS, Y_POS = LEADER + 0x28, LEADER + 0x2A, LEADER + 0x30, LEADER + 0x34
MODE_FIELD, ROUTINE_BATTLE = 0x0C, 0x14
MODES = {"foot": 0, "land_rover": 1, "ice_digger": 2, "hydrofoil": 3}


def walk_keys(t, span):
	return "LR"[(t // span) % 2]


def measure_rate(emu, vehicle, steps, rng, setups):
	emu.load_state(BL.STATES / "motavia_trees.state")
	emu.run(rng.randint(1, 300), "")
	if vehicle:
		emu.w16(BL.VEHICLE_INDEX, vehicle)
		setups.append({"what": "Vehicle_Index on the field (aboard)", "addr": "F43C", "value": vehicle})
	n_steps = rolls = battles = 0
	after_grace = 0
	moving = False
	t = 0
	span = rng.randint(12, 30)
	pos = (emu.r32(X_POS), emu.r32(Y_POS))
	gaps, since = [], 0
	stuck = 0
	deltas = []
	while n_steps < steps and t < steps * 200:
		t += 1
		if emu.r16(GAME_MODE) != MODE_FIELD:
			return {"error": f"left the field at frame {emu.frames}, mode {emu.r16(GAME_MODE):#x}"}
		if emu.r16(0xEC98) > 0x6040:
			emu.tap("C", 4, 16)
			continue
		before = emu.r8(COUNTER)
		routine = emu.r16(ROUTINE)
		emu.run(1, walk_keys(t, span))
		step_now = emu.r16(X_STEP) or emu.r16(Y_STEP)
		if moving and not step_now:
			new = (emu.r32(X_POS), emu.r32(Y_POS))
			if new != pos:
				deltas.append(abs((new[0] >> 16) - (pos[0] >> 16)) + abs((new[1] >> 16) - (pos[1] >> 16)))
				n_steps += 1
				since += 1
				pos = new
				stuck = 0
			else:
				stuck += 1
			if before == 1:
				# the counter was at 1 when the step ended: this step rolled (unless next to an exit tile)
				rolls += 1
		moving = bool(step_now)
		if emu.r16(ROUTINE) == ROUTINE_BATTLE:
			battles += 1
			gaps.append(since)
			since = 0
			emu.w16(ROUTINE, routine)
			if len(setups) < 50:
				setups.append({"what": "Game_Mode_Routine put back (battle cancelled, walk on)", "addr": "EC20", "value": routine})
	p = battles / rolls if rolls else 0.0
	sd = math.sqrt(p * (1 - p) / rolls) if rolls else 0.0
	return {"steps": n_steps, "rolls": rolls, "battles": battles, "per_roll": round(p, 5), "sd": round(sd, 5),
		"one_in": round(1 / p, 1) if p else None, "pixels_per_step": sorted(set(deltas)),
		"steps_between_battles": gaps[:200]}


def measure_grace(emu, battles, rng, out):
	"""Real battles escaped by RUN: $ECE4 after each and the steps to the next battle."""
	log = BL.Logger(out / ".encounters_grace.jsonl")
	sc = {"state": "motavia_trees", "walk": "LR", "run": 1.0, "policy": {"attack": 1}}
	drv = BL.Driver(emu, log, sc, rng)
	emu.load_state(BL.STATES / "motavia_trees.state")
	emu.run(rng.randint(1, 300), "")
	rows = []
	# the first battle, then count from each battle's end
	if not drv.walk_to_battle():
		return {"error": "no battle"}
	for _ in range(battles):
		alive = drv.battle()
		drv.decide_reset()
		if not alive:
			break
		counter = emu.r8(COUNTER)
		n_steps, moving, t, pos = 0, False, 0, (emu.r32(X_POS), emu.r32(Y_POS))
		span = rng.randint(12, 30)
		counters = []
		while t < 20000:
			t += 1
			mode, routine = emu.r16(GAME_MODE), emu.r16(ROUTINE)
			if mode != MODE_FIELD or routine == ROUTINE_BATTLE:
				break
			if emu.r16(0xEC98) > 0x6040:
				emu.tap("C", 4, 16)
				continue
			emu.run(1, walk_keys(t, span))
			step_now = emu.r16(X_STEP) or emu.r16(Y_STEP)
			if moving and not step_now and (emu.r32(X_POS), emu.r32(Y_POS)) != pos:
				pos = (emu.r32(X_POS), emu.r32(Y_POS))
				n_steps += 1
				if len(counters) < 12:
					counters.append(emu.r8(COUNTER))
			moving = bool(step_now)
		rows.append({"counter_after_battle": counter, "steps_to_next_battle": n_steps, "counter_by_step": counters})
	log.f.close()
	return {"battles": len(rows), "rows": rows, "min_steps_to_next": min((r["steps_to_next_battle"] for r in rows), default=None)}


def main():
	ap = argparse.ArgumentParser()
	ap.add_argument("--rom", default=str(ROOT / "source-material/import/rom/psiv-usa.bin"))
	ap.add_argument("--out", default=str(ROOT / "source-material/import/verify"))
	ap.add_argument("--steps", type=int, default=6000)
	ap.add_argument("--battles", type=int, default=25)
	ap.add_argument("--seed", default="1")
	ap.add_argument("--modes", default="foot,land_rover,ice_digger,hydrofoil")
	args = ap.parse_args()
	out = Path(args.out)
	emu = Emu(Path(args.rom), workdir=out / ".work")
	result = {"rate": {}, "setup": {}}
	for mode in args.modes.split(","):
		rng = random.Random(f"{args.seed}:{mode}")
		setups = []
		result["rate"][mode] = measure_rate(emu, MODES[mode], args.steps, rng, setups)
		result["setup"][mode] = setups[:5]
		print(mode, {k: v for k, v in result["rate"][mode].items() if k != "steps_between_battles"})
	if args.battles:
		result["grace"] = measure_grace(emu, args.battles, random.Random(f"{args.seed}:grace"), out)
		print("grace", {k: v for k, v in result["grace"].items() if k != "rows"})
	(out / "encounters.json").write_text(json.dumps(result, indent="\t") + "\n")


if __name__ == "__main__":
	main()
