"""Fight the late-game event battles of Phantasy Star IV (USA) on Genesis Plus GX with a late-game party, logged like
battlelog.py, so analyze.py and finalfight.py can compare them with the converted data.

    ~/tools/venv/bin/python -I tools/import/verify/finalboss.py [SETUP ...] [--battles N] [--seed S]
        [--out source-material/import/verify/final/logs] [--list]

Each setup starts from the capture recipe's Motavia checkpoint and writes, as logged `setup` lines:

* the party slots;
* each member's level the way BattleResults_LevelUpStats leaves it: level, total experience, maximum HP and TP,
  the four base stats and the skill uses of the ROM's level row, every technique and skill the rows from the
  member's current level up to it teach (appended as the level-up appends them), Megid in Chaz's slot $F when the
  setup says so (Event_ReFaze), and the HP, TP and remaining skill uses the setup names (the remake's at the same
  point);
* the equipment bytes ($4C-$4F), then the field menu's EQUIP window opened and cancelled so the game's own
  UpdateCharModStats and UpdatePartyElemProps compute the equipped stats and properties;
* the item stock;
* Event_Battle_Index before a random encounter loads (the boss formation), as battlelog.py's `bosses` does.

None writes an enemy's stat, a damage value, a roll or the RNG. The commands follow the setup's plan, entered through
the battle menus: round 1's command per member, then the later rounds' list (the first one the member can pay for),
a revive for a fallen member when the actor has Rever, and the attack when nothing else can be entered.
"""
import argparse
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))
import battlelog  # noqa: E402
from battlelog import CHAR_STATS, ENEMY_STATS, EVENT_BATTLE, INVENTORY, PARTY_SLOTS, STATES, Driver, Emu, Logger  # noqa: E402
import romdata  # noqa: E402

ROOT = HERE.parents[2]
CHARS = {name: i for i, name in enumerate(romdata.CHARACTERS)}
REVER = 36
TARGET_ORDER = [4, 2, 1, 3, 5]
loc_D94 = [2, 1, 1, 0, 0, 0]

# The party of the remake's playthrough at The Profound Darkness (seed 22's save before the battle: levels, worn
# pieces, HP, TP and remaining skill uses after the Trimates), and the macros of tools/import/edge_ending.txt.
REMAKE_PD_PARTY = [
	{"char": "chaz", "level": 52, "wear": ["elsydeon", None, "algo_ring", "rflc_mail"], "hp": 333, "tp": 179, "megid": True,
		"uses": {"airslash": 1, "crosscut": 1, "earth": 3, "explode": 1, "rayblade": 1}},
	{"char": "rika", "level": 55, "wear": ["saber_claw", "saber_claw", "mota_ring", "rflc_mail"], "hp": 325, "tp": 194,
		"uses": {"dblslash": 1, "disrupt": 1, "eliminat_2": 1, "illusion": 3}},
	{"char": "rune", "level": 47, "wear": [None, "silvshield", "dezo_ring", "silv_mantl"], "hp": 214, "tp": 357,
		"uses": {"diem": 1, "efess": 1, "flaeli": 12, "hewn": 5, "legeon": 1, "negatis": 1, "tandle": 1}},
	{"char": "wren", "level": 47, "wear": ["plsm_rifle", None, "palma_ring", "spacedarmr"], "hp": 421, "tp": 0,
		"uses": {"barrier_2": 4, "flare": 12, "recover_2": 11, "spark_2": 8}},
	{"char": "hahn", "level": 50, "wear": ["mahlaydggr", "mahlayshld", "mahlayring", "mahlaymail"], "hp": 269, "tp": 276,
		"uses": {"astral": 1, "eliminat": 1, "vision": 5}},
]
PD_PLAN = {
	"first": {"wren": ("skill", "barrier_2"), "rika": ("tech", "deban"), "chaz": ("tech", "megid"), "rune": ("skill", "efess"),
		"hahn": ("tech", "nawat")},
	"later": {"wren": [("skill", "flare")], "rika": [("tech", "gisar")], "chaz": [("tech", "megid")],
		"rune": [("skill", "efess"), ("tech", "nawat")], "hahn": [("tech", "gires")]},
}
# A full-strength party (level 99, the same pieces) with every member's strongest single-target attack, to see what
# the original does when a form falls before its turn.
STRONG_PARTY = [dict(m, level=99, hp=None, tp=None, uses=None) for m in REMAKE_PD_PARTY]
STRONG_PLAN = {
	"first": {"wren": ("attack", None), "rika": ("attack", None), "chaz": ("tech", "megid"), "rune": ("tech", "nawat"),
		"hahn": ("tech", "nawat")},
	"later": {"wren": [("attack", None)], "rika": [("attack", None)], "chaz": [("tech", "megid")],
		"rune": [("tech", "nawat")], "hahn": [("tech", "nawat")]},
}
PD_ITEMS = ["trimate"] * 8 + ["star_dew"] * 6 + ["moon_dew"] * 8 + ["monomate"] * 18



def levels_up(party, delta):
	return [dict(m, level=min(99, m["level"] + delta), hp=None, tp=None) for m in party]


SETUPS = {
	# The Profound Darkness (event battle 26) against the remake's party and macros.
	"pd_remake_party": {"party": REMAKE_PD_PARTY, "plan": PD_PLAN, "items": PD_ITEMS, "event": 26, "battles": 12},
	# The same pieces and macros with every member 10, 15 and 20 levels higher (full HP and TP).
	"pd_party_plus10": {"party": levels_up(REMAKE_PD_PARTY, 10), "plan": PD_PLAN, "items": PD_ITEMS, "event": 26, "battles": 10},
	"pd_party_plus15": {"party": levels_up(REMAKE_PD_PARTY, 15), "plan": PD_PLAN, "items": PD_ITEMS, "event": 26, "battles": 10},
	"pd_party_plus20": {"party": levels_up(REMAKE_PD_PARTY, 20), "plan": PD_PLAN, "items": PD_ITEMS, "event": 26, "battles": 10},
	# The same parties with a player's choices (player_steps) instead of the macros.
	"pd_player": {"party": REMAKE_PD_PARTY, "plan": "player", "items": PD_ITEMS, "event": 26, "battles": 10},
	"pd_player_plus5": {"party": levels_up(REMAKE_PD_PARTY, 5), "plan": "player", "items": PD_ITEMS, "event": 26, "battles": 10},
	"pd_player_plus10": {"party": levels_up(REMAKE_PD_PARTY, 10), "plan": "player", "items": PD_ITEMS, "event": 26, "battles": 10},
	"pd_strong": {"party": STRONG_PARTY, "plan": STRONG_PLAN, "items": PD_ITEMS, "event": 26, "battles": 8},
	# The other late event battles against the same party with a player's choices: D-Elm-Lars, the Zombies,
	# Xe-A-Thoul, Spector, Lashiec (Air Castle), Dark Force 1 to 3, the Servants, the Dominators, De-Vars, Sa-Lews and
	# Ryre.
	**{f"late_{n:02d}": {"party": REMAKE_PD_PARTY, "plan": "player", "items": PD_ITEMS, "event": n, "battles": 3}
		for n in (9, 12, 13, 14, 15, 16, 17, 18, 20, 21, 22, 23, 24)},
	# Medic PW with a fallen and a poisoned human, a paralyzed one and a fallen android (`statuses`, logged setups
	# after the equipment refresh): who it stands up, cures and heals.
	"medic_pw_check": {"party": [{"char": "demi", "level": 50, "wear": [None, None, None, None]}] + [
		m for m in REMAKE_PD_PARTY if m["char"] != "rune"], "items": PD_ITEMS, "event": 12, "battles": 2,
		"plan": {"first": {"demi": ("skill", "medic_pw"), "chaz": ("defend", None), "rika": ("defend", None),
			"wren": ("defend", None), "hahn": ("defend", None)}, "later": {n: [("attack", None)] for n in CHARS}},
		"statuses": {"chaz": (0x04, 0), "rika": (0x01, 100), "hahn": (0x02, None), "wren": (0x40, 0)}},
	# A form killed before its turn: the first form's HP set to 1 at round 2's command phase (round 1 is the enemies'
	# opening), then the second form's after the first took it on its turn at half HP while the party defended in round 1.
	"pd_kill_first_form": {"party": STRONG_PARTY, "plan": STRONG_PLAN, "items": PD_ITEMS, "event": 26, "battles": 3,
		"enemy_hp": [(133, 1)]},
	"pd_kill_second_form": {"party": STRONG_PARTY, "plan": dict(STRONG_PLAN, defend_rounds=(1,)), "items": PD_ITEMS,
		"event": 26, "battles": 3, "enemy_hp": [(133, "half"), (134, 1)]},
}


class BossDriver(Driver):
	def __init__(self, emu, log, sc, rng, rom):
		super().__init__(emu, log, sc, rng)
		self.rom = rom
		self.round = 0
		self.target_presses = 0
		self.prev_state = None
		self.hp_writes = 0

	def decide(self, br, br2):
		if br == 0 and br2 == battlelog.WAIT_MAIN and self.prev_state != (br, br2):
			self.round += 1
			self.enemy_hp_setup()
		self.prev_state = (br, br2)
		if br == 0 and br2 == battlelog.WAIT_ALLY and self.plan and self.plan.get("ally") is not None:
			# the ally cursor is Battle_Char_Index ($41B8); Battle_PickTargetChar reads the party slot from loc_D9A at
			# loc_D94's offset for the party size: the members stand in the order 4 2 1 3 5
			n = sum(1 for c in self.party() if c < 11)
			order = TARGET_ORDER[loc_D94[n - 1]:][:n]
			want = order.index(self.plan["ally"] + 1)
			if self.ram.r16(battlelog.CHAR_INDEX) != want and self.target_presses < 6:
				self.target_presses += 1
				self.press("R")
				return
			self.target_presses = 0
			self.press("C", 20)
			return
		self.target_presses = 0
		super().decide(br, br2)

	def enemy_hp_setup(self):
		"""At a command phase, the setup's next HP for the first enemy slot when it holds that form (a logged setup)."""
		pending = self.sc.get("enemy_hp") or []
		if self.hp_writes >= len(pending):
			return
		form, hp = pending[self.hp_writes]
		if self.ram.r16(ENEMY_STATS + 0x68) != form:
			return
		if hp == "half":
			hp = self.ram.r16(ENEMY_STATS + 0x10) // 2
		self.setup(f"enemy slot 0 (form {form}) HP {hp} at round {self.round}'s command phase", ENEMY_STATS + 0x0E, hp, 2)
		self.hp_writes += 1

	def choose(self, slot):
		r = self.ram
		self.bar_presses = self.list_moves = self.list_tries = self.target_moves = 0
		party = self.party()
		cid = party[slot]
		name = romdata.CHARACTERS[cid]
		base = CHAR_STATS + 0x80 * cid
		# Battle_FillTechList and Battle_FillSkillList: from the last slot back, only the rows with the in-battle bit
		techs = [b for b in reversed(r.block(base + 0x52, 16)) if b and self.rom.techs[b]["target"] & 0x10]
		skill_slots = list(r.block(base + 0x62, 8))
		skills = [b for b in reversed(skill_slots) if b and self.rom.skills[b]["target"] & 0x10]
		uses = r.block(base + 0x6A, 16)
		tp = r.r16(base + 0x12)
		members = [i for i, c in enumerate(party) if c < 11]
		dead = [i for i in members if r.r8(CHAR_STATS + 0x80 * party[i] + 0x16) & 0x44]
		living = [i for i in members if i not in dead]
		# techniques do not heal or revive androids (profession 5)
		healable = [i for i in living if r.r16(CHAR_STATS + 0x80 * party[i] + 0x06) != 5]
		hurt = sorted(healable, key=lambda i: r.r16(CHAR_STATS + 0x80 * party[i] + 0x0E) / max(1, r.r16(CHAR_STATS + 0x80 * party[i] + 0x10)))
		dead = [i for i in dead if r.r16(CHAR_STATS + 0x80 * party[i] + 0x06) != 5]
		plan = self.sc["plan"]
		if plan != "player" and self.round in plan.get("defend_rounds", ()):
			return {"command": "defend", "char": cid, "enemy": None, "ally": None, "round": self.round}
		if plan == "player":
			steps = self.player_steps(name, party, living, healable, dead)
		else:
			steps = [plan["first"][name]] if self.round <= 1 else list(plan["later"][name])
		if dead and REVER in techs:
			steps.insert(0, ("tech", "rever"))
		enemies = [i for i in range(4) if r.r16(ENEMY_STATS + 0x80 * i + 0x10) and r.s16(ENEMY_STATS + 0x80 * i + 0x0E) > 0]
		out = {"command": "attack", "char": cid, "enemy": enemies[0] if enemies else None, "ally": hurt[0] if hurt else None,
			"round": self.round}
		for kind, aid in steps:
			if kind == "tech":
				tid = next(k for k, v in self.rom.tech_ids.items() if v == aid)
				if tid in techs and tp >= self.rom.techs[tid]["cost"]:
					out.update(command="tech", index=techs.index(tid), id=tid, name=aid)
					if aid == "rever":
						out["ally"] = dead[0]
					break
			elif kind == "skill":
				sid = next(k for k, v in self.rom.skill_ids.items() if v == aid)
				if sid in skills and uses[2 * skill_slots.index(sid)]:
					out.update(command="skill", index=skills.index(sid), id=sid, name=aid)
					break
			elif kind == "defend":
				out["command"] = "defend"
				break
			else:
				break
		return out


def share(r, cid):
	b = CHAR_STATS + 0x80 * cid
	return r.r16(b + 0x0E) / max(1, r.r16(b + 0x10))


def player_steps(self, name, party, living, healable, dead):
	"""A player's choices, checked each command phase: Barrier while a living member's magic defense is not raised
	(the battle copy equals the unmodified one, as after Canceling) and Deban likewise for defense; heals only for the
	hurt (Gisar when two or more are under 60%, Gires under 50%); Wren's Recover under 40%; otherwise the strongest
	repeatable attack (Megid, Nawat, Flare, the weapon)."""
	r = self.ram
	unraised_mdef = any(r.r16(CHAR_STATS + 0x80 * party[i] + 0x2E) <= r.r16(CHAR_STATS + 0x80 * party[i] + 0x2C) for i in living)
	unraised_def = any(r.r16(CHAR_STATS + 0x80 * party[i] + 0x2A) <= r.r16(CHAR_STATS + 0x80 * party[i] + 0x28) for i in living)
	low60 = [i for i in healable if share(r, party[i]) < 0.6]
	low50 = [i for i in healable if share(r, party[i]) < 0.5]
	me = party.index(romdata.CHARACTERS.index(name))
	if name == "wren":
		steps = [("skill", "barrier_2")] if unraised_mdef else []
		if share(r, party[me]) < 0.4:
			steps.append(("skill", "recover_2"))
		return steps + [("skill", "flare")]
	if name == "rika":
		steps = []
		if len(low60) >= 2:
			steps.append(("tech", "gisar"))
		if low50:
			steps.append(("tech", "gires"))
		if unraised_def:
			steps.append(("tech", "deban"))
		return steps + [("attack", None)]
	if name == "hahn":
		steps = [("tech", "gires")] if low50 else []
		return steps + [("tech", "nawat")]
	if name == "chaz":
		return [("tech", "megid")]
	if name == "rune":
		return [("skill", "efess"), ("tech", "nawat")]
	return [("attack", None)]


BossDriver.player_steps = player_steps


def level_setup(drv, rom, member):
	"""The member at the setup's level as BattleResults_LevelUpStats leaves one, then the setup's HP, TP and uses."""
	c = CHARS[member["char"]]
	base = CHAR_STATS + 0x80 * c
	e = drv.emu
	level = member["level"]
	current = e.r16(base + 0x08)
	techs = [b for b in drv.ram.block(base + 0x52, 16) if b]
	skills = [b for b in drv.ram.block(base + 0x62, 8) if b]
	for lv in range(current + 1, level + 1):
		_, row = rom.level_row(c, lv)
		if row["tech"] and row["tech"] not in techs:
			techs.append(row["tech"])
		if row["skill"] and row["skill"] not in skills:
			skills.append(row["skill"])
	_, row = rom.level_row(c, level)
	name = member["char"]
	drv.setup(f"{name} level {level}", base + 0x08, level, 2)
	drv.setup(f"{name} experience of level {level}", base + 0x0A, row["exp"], 4)
	drv.setup(f"{name} max HP (level {level} row)", base + 0x10, row["hp"], 2)
	drv.setup(f"{name} max TP (level {level} row)", base + 0x14, row["tp"], 2)
	for off, key in ((0x18, "str"), (0x1B, "men"), (0x1E, "agi"), (0x21, "dex")):
		drv.setup(f"{name} {key} (level {level} row)", base + off, row[key])
	techs_bytes = techs[:16] + [0] * (16 - len(techs[:16]))
	if member.get("megid"):
		techs_bytes[15] = 16
	for i, t in enumerate(techs_bytes):
		drv.setup(f"{name} technique slot {i} (learned by level {level})", base + 0x52 + i, t)
	skills_bytes = skills[:8] + [0] * (8 - len(skills[:8]))
	for i, s in enumerate(skills_bytes):
		drv.setup(f"{name} skill slot {i} (learned by level {level})", base + 0x62 + i, s)
	wanted = member.get("uses") or {}
	for i in range(8):
		mx = row["skill_uses"][i]
		sid = skills_bytes[i]
		left = wanted.get(rom.skill_ids.get(sid), mx) if wanted else mx
		drv.setup(f"{name} skill {i} max uses (level {level} row)", base + 0x6B + 2 * i, mx)
		drv.setup(f"{name} skill {i} uses left", base + 0x6A + 2 * i, min(left, mx) if sid else mx)
	drv.setup(f"{name} status clear", base + 0x16, 0)
	drv.setup(f"{name} HP", base + 0x0E, member["hp"] if member.get("hp") else row["hp"], 2)
	drv.setup(f"{name} TP", base + 0x12, member["tp"] if member.get("tp") is not None else row["tp"], 2)
	inv = {v: k for k, v in rom.item_ids.items()}
	for i, piece in enumerate(member["wear"]):
		drv.setup(f"{name} equipment slot {i}: {piece}", base + 0x4C + i, inv[piece] if piece else 0)


def refresh_equipment(drv):
	"""Field menu: EQUIP, the first member, then Start: Win_UpdateStatsElems runs UpdatePartyElemProps on the party;
	STATE (Win_StateOptions) then runs UpdateCharModStats on every member."""
	e = drv.emu
	for keys in (["A"], ["D"] * 3, ["C"], ["C"]):
		for k in keys:
			e.tap(k, 4, 30)
	e.run(30, "")
	for keys in (["S"], ["B"] * 4):
		for k in keys:
			e.tap(k, 4, 30)
	e.run(60, "")
	for keys in (["A"], ["D"] * 4, ["C"], ["B"], ["B"], ["B"]):
		for k in keys:
			e.tap(k, 4, 30)
	e.run(60, "")


def run_setup(emu, name, sc, args, rom):
	out = Path(args.out) / f"{name}.jsonl"
	log = Logger(out)
	rng = random.Random(f"{args.seed}:{name}")
	drv = BossDriver(emu, log, sc, rng, rom)
	total = args.battles or sc["battles"]
	inv = {v: k for k, v in rom.item_ids.items()}
	for n in range(total):
		emu.load_state(STATES / "motavia_trees.state")
		drv.decide_reset()
		drv.round, drv.prev_state, drv.hp_writes = 0, None, 0
		log.write("load", emu, state="motavia_trees", restart=n)
		emu.run(rng.randint(1, 400), "")
		for i, m in enumerate(sc["party"]):
			drv.setup(f"party slot {i}", PARTY_SLOTS + i, CHARS[m["char"]])
		for m in sc["party"]:
			level_setup(drv, rom, m)
		refresh_equipment(drv)
		for name_, (status, hp) in sc.get("statuses", {}).items():
			base = CHAR_STATS + 0x80 * CHARS[name_]
			drv.setup(f"{name_} status {status:02X}", base + 0x16, status)
			if hp is not None:
				drv.setup(f"{name_} HP {hp}", base + 0x0E, hp, 2)
		before = {m["char"]: drv.ram.block(CHAR_STATS + 0x80 * CHARS[m["char"]], 0x80).hex() for m in sc["party"]}
		log.write("party_ready", emu, chars=before)
		items = [inv[i] for i in sc["items"]][:40]
		for i in range(40):
			drv.setup(f"inventory slot {i} (shop)", INVENTORY + i, items[i] if i < len(items) else 0)
		drv.sc = dict(sc, force_bosses=[sc["event"]])
		drv.battle_no = 0
		if not drv.walk_to_battle():
			log.write("stuck", emu)
			continue
		drv.battle()
		drv.decide_reset()
		print(f"{name}: battle {n + 1}/{total}", flush=True)
	log.f.close()
	print(f"{name}: {total} battles -> {out}")


def main():
	ap = argparse.ArgumentParser()
	ap.add_argument("setups", nargs="*")
	ap.add_argument("--rom", default=str(ROOT / "source-material/import/rom/psiv-usa.bin"))
	ap.add_argument("--out", default=str(ROOT / "source-material/import/verify/final/logs"))
	ap.add_argument("--battles", type=int, default=0)
	ap.add_argument("--seed", default="1")
	ap.add_argument("--list", action="store_true")
	args = ap.parse_args()
	if args.list:
		for k, v in SETUPS.items():
			print(k, v)
		return
	rom = romdata.Rom(args.rom)
	emu = Emu(Path(args.rom), workdir=Path(args.out) / ".work")
	for name in args.setups or list(SETUPS):
		run_setup(emu, name, SETUPS[name], args, rom)


if __name__ == "__main__":
	main()
