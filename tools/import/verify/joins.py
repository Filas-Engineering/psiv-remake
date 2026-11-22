"""Compare every character's state when it joins in Phantasy Star IV (USA) with the converted party data.

    ~/tools/venv/bin/python -I tools/import/verify/joins.py [--state newgame] [--data source-material/import/core]

InitializeCharStats fills all eleven stat blocks from InitialCharStats when a new game starts, and nothing writes a
character's level, experience, stats, techniques or skills before it joins (members out of the party gain
experience only after gain_exp_flag, set by a won battle in the party). So the blocks of a state taken after the new
game are each character's state at its join point. Per character: the level against the join level, the total
experience against the converted experience_table total of that level (core keeps the experience carried in the
level, 0 at the join), the maximum HP and TP and the four stats against the join level's level_stats row, the
equipment bytes against the starting equipment, and the techniques and skills against the starting abilities.
"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))
from battlelog import CHAR_STATS, STATES, Emu, Ram  # noqa: E402
import romdata  # noqa: E402
from romdata import block  # noqa: E402

ROOT = HERE.parents[2]


def main():
	ap = argparse.ArgumentParser()
	ap.add_argument("--state", default="newgame")
	ap.add_argument("--rom", default=str(ROOT / "source-material/import/rom/psiv-usa.bin"))
	ap.add_argument("--data", default=str(ROOT / "source-material/import/core"))
	ap.add_argument("--game", default=str(ROOT / "source-material/import/game_full/game.json"))
	args = ap.parse_args()
	rom = romdata.Rom(args.rom)
	party = json.loads((Path(args.data) / "party.json").read_text())
	characters = {c["id"]: c for c in party["characters"]}
	join_levels = json.loads(Path(args.game).read_text()).get("join_levels", {})
	emu = Emu(Path(args.rom), workdir=ROOT / "source-material/import/verify/.work_joins")
	emu.load_state(STATES / f"{args.state}.state")
	emu.run(2, "")
	ram = Ram(emu)
	problems = 0
	for cid, name in enumerate(romdata.CHARACTERS):
		b = block(ram.block(CHAR_STATS + 0x80 * cid, 0x80).hex())
		ch = characters[name]
		level = b["level"]
		row = ch["level_stats"][level - 1]
		total = ch["experience_table"][level - 2] if level >= 2 else 0
		want = {"join level": join_levels.get(name, 1), "experience": total, "max_hp": row["hp"], "max_tp": row["tp"],
			"str": row["strength"], "men": row["mental"], "agi": row["agility"], "dex": row["dexterity"],
			"equipment": sorted(ch.get("equipment", [])),
			"abilities": sorted(ch["abilities"])}
		got = {"join level": level, "experience": b["exp"], "max_hp": b["max_hp"], "max_tp": b["max_tp"], "str": b["str"],
			"men": b["men"], "agi": b["agi"], "dex": b["dex"],
			"equipment": sorted(rom.item_ids[i] for i in b["equipment"] if i),
			"abilities": sorted({rom.tech_ids[t] for t in b["techs"]} | {rom.skill_ids[s] for s in b["skills"]})}
		diff = {k: (got[k], want[k]) for k in want if got[k] != want[k]}
		problems += bool(diff)
		print(f"{name}: level {level}, experience {b['exp']}, skill uses {[u for u in b['skill_uses'] if u[1]]}"
			+ (f"; differs (original, remake): {diff}" if diff else "; matches"))
	sys.exit(1 if problems else 0)


if __name__ == "__main__":
	main()
