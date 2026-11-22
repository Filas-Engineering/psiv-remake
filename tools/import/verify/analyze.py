"""Compare the battle logs of the original (battlelog.py) with what the remake computes from the converted data.

    ~/tools/venv/bin/python -I tools/import/verify/analyze.py [--logs DIR] [--data DIR] [--out DIR]

Reference side: the RAM the original read when it acted (stat blocks at each turn's start, the damage list, the
hit flags) and its formulas as the disassembly writes them, with the 68000's 16-bit arithmetic (rom_damage,
rom_heal, rom_chance). Remake side: the converted data (source-material/import/core) through the rules core's own
code where it has a public entry (tools/import/verify/remake_probe.cpp: memberCombatant, the damage and heal
formulas) and the formulas of core/README.md otherwise.

Each logged action becomes one event line in OUT/events.jsonl with both sides' inputs and a verdict. Deterministic
parts compare exactly: stats, formula inputs, costs, rewards, level-up stats. Random parts compare in two ways:
for each hit, the spreads that give the observed damage under the original's formula, and the remake's damage at
those same spreads; and over many events, observed rates against the probabilities both sides compute (hit,
critical, escape, opening, status, drop). OUT/summary.json holds the counts and OUT/mismatches.md the table.
"""
import argparse
import json
import math
import shutil
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
# no __pycache__ beside the capture scripts or these
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))
import romdata  # noqa: E402
from romdata import PROPERTIES, block, stat_of  # noqa: E402

ROOT = HERE.parents[2]
NAMES = romdata.CHARACTERS
CMD_ATTACK, CMD_TECH, CMD_SKILL, CMD_ITEM, CMD_DEFEND = 1, 2, 3, 4, 5
DAMAGE_EFFECTS = {0x01, 0x20, 0x23, 0x24}
STATUS_EFFECTS = {0x07: ("sleep", 0x08), 0x08: ("seal", 0x10), 0x1B: ("poison", 0x01), 0x1C: ("paralysis", 0x02)}
# EnemyTargetRates: the RNG byte against each threshold in turn, by the number of living members (Enemy_TargetCharacter)
TARGET_RATES = {2: [0x54], 3: [0x80, 0x2C], 4: [0x99, 0x4D, 0x1A], 5: [0xAC, 0x66, 0x33, 0x12]}


def target_probs(n):
	if n < 2:
		return [1.0]
	out, upper = [], 256
	for rate in TARGET_RATES[n]:
		out.append((upper - rate) / 256)
		upper = rate
	out.append(upper / 256)
	return out


STATUS_BITS = {"poison": 0x01, "paralysis": 0x02, "sleep": 0x08 | 0x20, "seal": 0x10}
# AbilityEffectsOffs: the battle stat each raise or lowering writes (unmodified copy +- the user's power stat)
STAT_EFFECTS = {0x03: ("attack", -1), 0x04: ("defense", -1), 0x06: ("agility", -1), 0x21: ("dexterity", -1),
	0x09: ("attack", 1), 0x0A: ("defense", 1), 0x0B: ("magic_defense", 1), 0x0C: ("agility", 1), 0x26: ("dexterity", 1)}
BATTLE_OFFSET = {"attack": 0x26, "defense": 0x2A, "magic_defense": 0x2E, "agility": 0x20, "dexterity": 0x23, "mental": 0x1D,
	"strength_byte": 0x1A}


def sx16(v):
	v &= 0xFFFF
	return v - 0x10000 if v & 0x8000 else v


def rom_damage(atk, dfs, factor, bonus, spread):
	"""Battle_CalculateDamage and loc_266C with the 68000's word operations: muls.w, lsr.w on the low word, then
	at least 1 and at most 999."""
	d6 = (spread * sx16(atk)) & 0xFFFFFFFF
	low = (d6 & 0xFFFF) >> 6
	low = (low + atk) & 0xFFFF
	low = (low + 2 * bonus) & 0xFFFF
	prod = (sx16(low) * sx16(factor)) & 0xFFFFFFFF
	low = (prod & 0xFFFF) >> 2
	low = (low - dfs) & 0xFFFF
	d0 = sx16(low)
	return 1 if d0 <= 0 else min(d0, 999)


def rom_heal(stat, power, spread):
	"""Battle_CalcHealing."""
	d6 = (spread * sx16(stat)) & 0xFFFFFFFF
	low = (d6 & 0xFFFF) >> 6
	low = (low + stat) & 0xFFFF
	low = (low + 2 * power) & 0xFFFF
	return low >> 1


def remake_damage(attack, defense, bonus, affinity, spread, divisor, wrap=False, floor=False):
	"""formulas::damage with rules.json's damage_wraparound and immune_min_damage."""
	if affinity <= 0:
		return 1 if floor else 0
	scaled = attack * spread % 65536 // 64 if wrap else attack * spread // 64
	return max(1, min(999, (scaled + attack + bonus * 2) * affinity // divisor - defense))


def remake_heal(power, mental, spread):
	return (mental * spread // 64 + mental + power * 2) // 2


def scaled_stat(value, eff):
	"""The attacking stat a damage effect uses: stat * stat_permille / 1000 (stat_percent is ten times coarser)."""
	if "stat_permille" in eff:
		return value * eff["stat_permille"] // 1000
	return value * eff.get("stat_percent", 100) * 10 // 1000


# The spread is 8 plus sixteen rolls of 0 to 7.
SPREAD_P = {}


def spread_distribution():
	dist = {0: 1.0}
	for _ in range(16):
		new = defaultdict(float)
		for s, p in dist.items():
			for r in range(8):
				new[s + r] += p / 8
		dist = new
	return {s + 8: p for s, p in dist.items()}


SPREAD_P = spread_distribution()


def chance_outcomes(actor, target, factor, low, high):
	"""Battle_CalculateChances over its 64 rolls: (P failure, P normal, P special)."""
	fail = norm = spec = 0
	for roll in range(64):
		v = sx16((roll + actor - target) * factor)
		if v <= low:
			fail += 1
		elif v <= high:
			norm += 1
		else:
			spec += 1
	return fail / 64, norm / 64, spec / 64


def classify(term):
	"""Who has to act on a mismatch: the converter, the engine, nobody (the original's own quirk, or a stat the
	battle changed so it is not compared), or the harness."""
	t = term or ""
	if "harness" in t or "unexplained" in t:
		return "harness / unexplained"
	if "original bug" in t and "data" not in t:
		return "original bug"
	if ": data" in t or "not converted" in t or "stat_percent rounds" in t or "per-enemy copy misses" in t:
		return "converter"
	if any(k in t for k in ("immune", "critical bonus", "only weapons carry", "Defend", "item heal", "item damage", "status roll", "target stat",
			"user stat", "property read", "wraps", "formula", "the original makes no roll", "loader requires", "before the defender's turn")):
		return "engine"
	if "pre-level-up" in t or "keeps the stats" in t or "changed in battle" in t or "result window keeps" in t:
		return "original quirk / not compared"
	return "other"


class Probe:
	"""The remake's numbers from the rules core (remake_probe.cpp)."""

	def __init__(self, exe, data):
		self.p = subprocess.Popen([str(exe), str(data)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
		self.cache = {}

	def ask(self, query):
		if query not in self.cache:
			self.p.stdin.write(query + "\n")
			self.p.stdin.flush()
			self.cache[query] = json.loads(self.p.stdout.readline())
		return self.cache[query]


class Data:
	"""The converted data, read as the remake reads it."""

	def __init__(self, path):
		def load(name):
			return json.loads((path / name).read_text())
		self.rules = load("rules.json")
		self.abilities = {a["id"]: a for a in load("abilities.json")["abilities"]}
		self.items = {i["id"]: i for i in load("items.json")["items"]}
		self.equipment = {e["id"]: e for e in load("equipment.json")["equipment"]}
		party = load("party.json")
		self.characters = {c["id"]: c for c in party["characters"]}
		enemies = load("enemies.json")
		self.enemies = {e["id"]: e for e in enemies["enemies"]}
		self.encounters = enemies["encounters"]
		self.statuses = {s["id"]: s for s in load("statuses.json")["statuses"]}
		self.divisor = self.rules.get("affinity_divisor", 100)
		self.neutral = self.rules.get("neutral_affinity", self.divisor)
		self.defended = self.rules.get("defend_affinity", 25 * self.divisor // 100)
		self.defend_elements = self.rules.get("defend_elements")
		self.defend_elemental = self.rules.get("defend_elemental", False)
		# rules.json options that follow the ROM's arithmetic (core/README.md, rules.json)
		self.defend_from_turn = self.rules.get("defend_timing", "round") == "turn"
		self.immune_floor = self.rules.get("immune_min_damage", False)
		self.critical_low_byte = self.rules.get("critical_bonus", "quarter") == "low_byte"
		self.wrap = self.rules.get("damage_wraparound", False)
		self.escape_first_round = self.rules.get("escape_party_first_round", False)
		self.target_weights = {int(k): v for k, v in self.rules.get("target_weights", {}).items()}
		self.stat_wraparound = set(self.rules.get("stat_wraparound", []))
		self.vehicles = {v["id"]: v for v in party.get("vehicles", [])}

	def defends(self, element):
		"""BattleRules::defends: the hits Defend reaches."""
		if self.defend_elements is not None:
			return (element or "none") in self.defend_elements
		return element is None or self.defend_elemental

	def critical_bonus(self, attack):
		return attack % 256 // 4 if self.critical_low_byte else attack // 4

	def damage(self, attack, defense, bonus, affinity, spread):
		return remake_damage(attack, defense, bonus, affinity, spread, self.divisor, self.wrap, self.immune_floor)

	def foe_weights(self, n):
		"""The remake's foe draw over n living members, in party order."""
		if n in self.target_weights:
			return [w / 256 for w in self.target_weights[n]]
		return [(n - j) / (n * (n + 1) / 2) for j in range(n)]


class Analysis:
	def __init__(self, args):
		self.rom = romdata.Rom(args.rom)
		self.data = Data(Path(args.data))
		self.probe = Probe(args.probe, args.data)
		self.events = []
		self.spreads = []
		self.last_tp = {}
		self.stats = Counter()
		self.rates = defaultdict(lambda: {"n": 0, "observed": 0, "rom": 0.0, "remake": 0.0})
		self.out = Path(args.out)

	# --- the remake's side ---------------------------------------------------
	def member(self, cid, blk):
		eq = [self.rom.item_ids.get(i, "-") if i else "-" for i in blk["equipment"]]
		return self.probe.ask(f"member {NAMES[cid]} {blk['level']} {' '.join(eq)}"), eq

	def enemy(self, index):
		eid = self.rom.enemy_ids.get(index)
		return eid, (self.probe.ask(f"enemy {eid}") if eid else {"error": "no id"})

	def fighter(self, battle, turn, idx):
		"""Fighter 1-10 at the turn's start: its stat block (by the fighter object's stats pointer), the remake's
		combatant, and for party members the stats ModStatsUpdate would give now (`fresh`)."""
		fighters = bytes.fromhex(turn["fighters"])
		addr = int.from_bytes(fighters[0x40 * (idx - 1) + 4:0x40 * (idx - 1) + 8], "big") & 0xFFFF
		if not addr:
			return None
		if addr == 0x4700 and "vehicle" in turn["chars"]:
			# aboard: fighter 1 is the vehicle (Vehicle_Stats, FillBattleStats)
			vid = romdata.VEHICLE_IDS.get(self.vehicle_index)
			return {"side": "party", "vehicle": True, "blk": block(turn["chars"]["vehicle"]), "name": vid, "fresh": None,
				"remake": self.probe.ask(f"vehicle {vid}") if vid else {"error": "no vehicle"}}
		if addr >= 0xF500:
			cid = (addr - 0xF500) // 0x80
			if str(cid) not in turn["chars"]:
				return None
			blk = block(turn["chars"][str(cid)])
			remake, eq = self.member(cid, blk)
			return {"side": "party", "cid": cid, "blk": blk, "remake": remake, "name": NAMES[cid], "fresh": self.fresh(blk),
				"equipment": eq}
		if not 0x4200 <= addr < 0x4400:
			return None
		blk = block(turn["enemies"][(addr - 0x4200) // 0x80])
		eid, remake = self.enemy(blk["enemy_index"])
		return {"side": "enemy", "index": blk["enemy_index"], "blk": blk, "remake": remake, "name": eid, "fresh": None}

	def fresh(self, blk):
		"""UpdateCharModStats on the block's base stats and equipment (AddItemBonusToCharStats, ...Stats2)."""
		eq = [self.rom.items[i] for i in blk["equipment"] if i]

		def sb(v):
			return v - 256 if v > 127 else v
		return {"strength_byte": (blk["str"] + sum(i["str"] for i in eq)) & 0xFF,
			"mental": (blk["men"] + sum(i["men"] for i in eq)) & 0xFF,
			"agility": (blk["agi"] + sum(i["agi"] for i in eq)) & 0xFF,
			"dexterity": (blk["dex"] + sum(i["dex"] for i in eq)) & 0xFF,
			"attack": (blk["str"] + sum(sb(i["str"]) + sb(i["attack"]) for i in eq)) & 0xFFFF,
			"defense": (blk["agi"] + sum(sb(i["agi"]) + sb(i["defense"]) for i in eq)) & 0xFFFF,
			"magic_defense": (blk["men"] + sum(sb(i["men"]) + sb(i["magic_defense"]) for i in eq)) & 0xFFFF}

	# the stat block's unmodified copy of each battle stat (the _mod bytes, atk_pow, dfs_pow, magic_dfs)
	UNMOD = {"strength_byte": "str_mod", "mental": "men_mod", "agility": "agi_mod", "dexterity": "dex_mod", "attack": "atk",
		"defense": "dfs", "magic_defense": "mdfs"}
	REMAKE_STAT = {"strength_byte": "strength", "mental": "mental", "agility": "agility", "dexterity": "dexterity",
		"attack": "attack", "defense": "defense", "magic_defense": "magic_defense"}

	@staticmethod
	def rstat(F, name):
		"""A remake stat of a fighter: core's attack stat is strength plus the weapons' attack bonuses (the probe
		reports it for members; an enemy's or a vehicle's is its strength)."""
		if name == "attack":
			return F["remake"].get("attack", F["remake"].get("strength", 0))
		return F["remake"].get(name, 0)

	def remake_roll(self, A, T, conv, eff):
		"""Core's effect roll (core/README.md, abilities.json "Effect rolls"): U is user_power, else the user's user_stat,
		else the attacking stat (attack_stat, plain strength for attack; mental otherwise); T the target's target_stat,
		else mental; the factor affinity * (100 - resistance) * 4 / (divisor * 100) for the effect's element, else the
		divisor's. Returns (U, its name, T, its name, factor, always)."""
		eff = eff or {}
		if eff.get("always_lands"):
			return None, "always", None, "always", None, True
		if "user_power" in eff:
			u_name, u = "user_power", eff["user_power"]
		elif "user_stat" in eff:
			u_name = eff["user_stat"]
			u = self.rstat(A, u_name)
		else:
			u_name = "mental" if (conv or {}).get("kind") == "technique" else (conv or {}).get("attack_stat", "mental")
			u_name = "strength" if u_name == "attack" else u_name
			u = self.rstat(A, u_name)
		t_name = eff.get("target_stat", "mental")
		aff = T["remake"].get("affinities", {}).get(eff["element"], self.data.divisor) if eff.get("element") else self.data.divisor
		res = self.status_resist(T, eff.get("status")) if eff.get("type") == "apply_status" else 0
		factor = aff * (100 - res) * 4 // (self.data.divisor * 100)
		return u, u_name, self.rstat(T, t_name), t_name, factor, False

	def stat_term(self, F, ram_stat, remake_value, label):
		"""Why the remake's value of a stat differs from the one the original used, or None when they agree."""
		blk = F["blk"]
		used = blk[ram_stat]
		if remake_value == used:
			return None
		unmod = blk[self.UNMOD[ram_stat]]
		if used != unmod:
			return f"{label}: changed in battle (not compared)"
		if F["fresh"] is not None and F["fresh"][ram_stat] != unmod:
			return f"{label}: original uses pre-level-up stats" if remake_value == F["fresh"][ram_stat] else f"{label}: data"
		return f"{label}: data"

	def affinity(self, target, element, defending):
		"""Battle::elementAffinity, or the elementless hit's: Defend holds the hits rules.json's defend_elements name."""
		d = self.data
		if element is None:
			return d.defended if defending and d.defends(None) else d.neutral
		aff = target["remake"].get("affinities", {}).get(element, d.divisor)
		return min(aff, d.defended) if defending and d.defends(element) else aff

	def remake_defending(self, defending):
		"""Whether the remake's defender holds Defend at this hit: from its own turn with defend_timing turn, else for
		the whole round."""
		if not defending.get("command"):
			return False
		return defending.get("acted", False) if self.data.defend_from_turn else True

	# --- events --------------------------------------------------------------
	def add(self, kind, ok, **fields):
		self.stats[(kind, "ok" if ok else "mismatch")] += 1
		self.events.append({"check": kind, "ok": ok, **fields})

	def rate(self, key, observed, p_rom, p_remake):
		r = self.rates[key]
		r["n"] += 1
		r["observed"] += observed
		r["rom"] += p_rom
		r["remake"] += p_remake
		r.setdefault("var", 0.0)
		r["var"] += p_rom * (1 - p_rom)

	# --- static data ---------------------------------------------------------
	def static_checks(self):
		d, rom = self.data, self.rom
		for index, eid in rom.enemy_ids.items():
			e = rom.enemy(index)
			c = d.enemies.get(eid)
			if not c:
				self.add("enemy_record", False, enemy=eid, term="missing in enemies.json")
				continue
			s = c["stats"]
			want = {"hp": max(1, e["hp"]), "strength": e["strength_byte"], "attack": min(999, e["attack"]), "mental": e["mental"],
				"agility": e["agility"], "dexterity": e["dexterity"], "defense": e["defense"],
				"magic_defense": e["magic_defense"]}
			got = {k: s.get(k, 0) for k in want}
			diff = {k: (want[k], got[k]) for k in want if want[k] != got[k]}
			aff = {p: e["props"][i] * 50 for i, p in enumerate(PROPERTIES)}
			gaff = {p: c.get("affinities", {}).get(p, d.divisor) for p in PROPERTIES}
			diff.update({f"affinity.{p}": (aff[p], gaff[p]) for p in PROPERTIES if aff[p] != gaff[p]})
			ae = PROPERTIES[e["attack_element"] - 1] if 1 <= e["attack_element"] <= 14 else None
			if ae != c.get("attack_element"):
				diff["attack_element"] = (ae, c.get("attack_element"))
			# the last Profound Darkness form's death object goes to the ending, which pays nothing (loc_2D954 $8B8)
			paid = (0, 0) if index == 135 else (e["exp"], e["meseta"])
			if paid != (c.get("experience"), c.get("currency")):
				diff["rewards"] = (paid, (c.get("experience"), c.get("currency")))
			self.add("enemy_record", not diff, enemy=eid, diff=diff, term=", ".join(diff) if diff else "")
		for tid, row in rom.techs.items():
			aid = rom.tech_ids[tid]
			a = d.abilities.get(aid)
			if not a:
				self.add("technique_row", False, ability=aid, term="not converted")
				continue
			diff = {}
			if a.get("cost") != row["cost"]:
				diff["cost"] = (row["cost"], a.get("cost"))
			self.check_row(a, row, "technique", diff)
			self.add("technique_row", not diff, ability=aid, diff=diff, term=", ".join(f"{k}: data" for k in diff))
		for sid, row in rom.skills.items():
			aid = rom.skill_ids[sid]
			a = d.abilities.get(aid)
			if not a:
				self.add("skill_row", False, ability=aid, term="not converted")
				continue
			diff = {}
			self.check_row(a, row, "skill", diff)
			self.add("skill_row", not diff, ability=aid, diff=diff, term=", ".join(f"{k}: data" for k in diff))
		self.static_status_rows()
		self.static_formula_ranges()
		for c, name in enumerate(NAMES):
			ch = d.characters.get(name)
			for level in range(2, 100):
				join, r = rom.level_row(c, level)
				if r is None:
					continue
				ls = ch["level_stats"][level - 1]
				want = {"hp": max(1, r["hp"]), "tp": r["tp"], "strength": r["str"], "mental": r["men"],
					"agility": r["agi"], "dexterity": r["dex"]}
				diff = {k: (want[k], ls.get(k)) for k in want if want[k] != ls.get(k)}
				table = ch.get("experience_table", [])
				if level - 2 < len(table) and table[level - 2] != r["exp"]:
					diff["experience_total"] = (r["exp"], table[level - 2])
				self.add("level_row", not diff, character=name, level=level, diff=diff, term=", ".join(diff))

	def static_status_rows(self):
		"""Every status row: the stats and the property its roll reads (Effect_SetupSkillParams, loc_659E) against the
		remake's roll (user's mental or attack_stat against the target's mental, factor from status_resist)."""
		rom, d = self.rom, self.data
		rows = [("technique", i, rom.tech_ids[i], r) for i, r in rom.techs.items()]
		rows += [("skill", i, rom.skill_ids[i], r) for i, r in rom.skills.items()]
		rows += [("enemy", i, rom.enemy_skill_ids[i], r) for i, r in rom.enemy_skills.items()]
		for source, i, aid, row in rows:
			if row["effect"] not in STATUS_EFFECTS:
				continue
			status = STATUS_EFFECTS[row["effect"]][0]
			conv = d.abilities.get(aid)
			eff = next((e for e in (conv or {}).get("effects", []) if e["type"] == "apply_status"), None)
			user = "mental" if source == "technique" else romdata.STAT_NAMES.get(row["stat"])
			target = romdata.STAT_NAMES.get(row["resist"]) if row["resist"] else None
			element = PROPERTIES[row["element"] - 1] if 1 <= row["element"] <= 14 else None
			terms = []
			if conv is None:
				used = source != "enemy" or any(i in self.rom.enemy(x)["slots"] or i in self.rom.d[romdata.ENEMY_DATA + 48 * x + 32:
					romdata.ENEMY_DATA + 48 * x + 36] for x in self.rom.enemy_ids)
				terms.append("not converted: data" if used else "not converted (no enemy uses it)")
			elif eff is None:
				terms.append("no apply_status in the conversion: data")
			else:
				if eff.get("threshold") != row["power"]:
					terms.append(f"threshold: data ({row['power']} vs {eff.get('threshold')})")
				always = bool(eff.get("always_lands"))
				if (target is None) != always:
					terms.append(f"always lands: original {target is None}, remake {always}")
				if target is not None and not always:
					r_target = eff.get("target_stat", "mental")
					if self.REMAKE_STAT.get(target, target) != r_target:
						terms.append(f"target stat: original {target}, remake {r_target}")
					r_user = eff.get("user_stat") or ("user_power" if "user_power" in eff else
						"mental" if conv.get("kind") == "technique" else conv.get("attack_stat", "mental"))
					if self.REMAKE_STAT.get(user, user) != r_user and not (source == "enemy" and user == "strength_byte" and r_user == "user_power"):
						terms.append(f"user stat: original {user}, remake {r_user}")
					if eff.get("element") != element:
						terms.append(f"property read: original {element}, remake {eff.get('element')}")
			self.add("status row", not [t for t in terms if "property read" not in t and "no enemy uses it" not in t], source=source, ability=aid, status=status,
				original={"user": user, "target": target, "element": element, "threshold": row["power"]},
				term=", ".join(terms))

	def static_formula_ranges(self):
		"""Enemies whose basic attack leaves the 16-bit range of Battle_CalculateDamage or whose critical bonus reads
		only the attack's low byte, so the remake's arithmetic differs from the original's."""
		div = self.data.divisor
		for index, eid in self.rom.enemy_ids.items():
			e = self.rom.enemy(index)
			atk = e["attack"]
			if atk < 256:
				continue
			diffs = []
			for crit in (False, True):
				b_rom = (atk & 0xFF) >> 2 if crit else 0
				b_rem = self.data.critical_bonus(min(999, atk)) if crit else 0
				m_rom = sum(p * rom_damage(atk, 0, 2, b_rom, s) for s, p in SPREAD_P.items())
				m_rem = sum(p * self.data.damage(min(999, atk), 0, b_rem, div // 2, s) for s, p in SPREAD_P.items())
				diffs.append((round(m_rom, 1), round(m_rem, 1)))
			terms = []
			if atk * 120 > 0xFFFF and not self.data.wrap:
				terms.append("spread x attack overflows the 68000 word: the original wraps")
			if diffs[1][0] != diffs[1][1] and not self.data.critical_low_byte:
				terms.append("critical bonus: the original takes the attack's low byte / 4")
			if diffs[0][0] != diffs[0][1] or diffs[1][0] != diffs[1][1]:
				terms.append(f"formula: means at defense 0 differ (normal {diffs[0]}, critical {diffs[1]})")
			if atk > 999:
				terms.append("attack above 999: the conversion clamps")
			self.add("enemy attack range", diffs[0][0] == diffs[0][1] and diffs[1][0] == diffs[1][1], enemy=eid, attack=atk,
				mean_vs_defense_0={"normal": diffs[0], "critical": diffs[1]}, term=", ".join(terms))

	def check_row(self, a, row, source, diff):
		dmg = [e for e in a["effects"] if e["type"] in ("physical_damage", "elemental_damage")]
		heal = [e for e in a["effects"] if e["type"] == "heal"]
		if row["effect"] == 0x01:
			if not dmg:
				diff["effect"] = ("damage", [e["type"] for e in a["effects"]])
				return
			e = dmg[0]
			if e.get("power") != row["power"]:
				diff["power"] = (row["power"], e.get("power"))
			el = row["element"]
			want = "weapon" if el >= 0x10 else (PROPERTIES[el - 1] if 1 <= el <= 14 else None)
			if e.get("element", None if e["type"] == "physical_damage" else "?") != want:
				diff["element"] = (want, e.get("element"))
			# the defending stat the row names (byte 5) against the one the remake subtracts
			uses = "defense" if e["type"] == "physical_damage" else "magic_defense"
			names = {6: "defense", 7: "magic_defense", 2: "mental"}
			if names.get(row["resist"], str(row["resist"])) != uses:
				diff["defense_stat"] = (names.get(row["resist"], row["resist"]), uses)
			if source == "skill":
				stat = {1: "strength", 2: "mental", 3: "agility", 4: "dexterity", 5: "attack"}.get(row["stat"])
				got = a.get("attack_stat", "strength")
				if stat != got:
					diff["attack_stat"] = (stat, got)
		elif row["effect"] == 0x12 and heal:
			if heal[0]["power"] != row["power"]:
				diff["heal_power"] = (row["power"], heal[0]["power"])

	# --- logs ----------------------------------------------------------------
	def battles(self, path):
		cur = None
		pending = []
		for line in path.open():
			d = json.loads(line)
			k = d["kind"]
			if k == "setup":
				pending.append(d)
			if k == "battle_start":
				cur = {"start": d, "party": d["party"], "turns": [], "commands": [], "setup": pending, "scenario": path.stem}
				pending = []
			elif cur is None:
				continue
			elif k == "turn":
				cur["turns"].append({"rec": d, "changes": []})
			elif k == "change" and cur["turns"]:
				t = cur["turns"][-1]
				if d["turn"] == t["rec"]["turn"] and d["actor"] == t["rec"]["actor"]:
					t["changes"].append(d)
			elif k == "command":
				cur["commands"].append(d)
			elif k == "battle_end":
				cur["end"] = d
				yield cur
				cur = None

	def analyze_battle(self, b):
		start = b["start"]
		self.vehicle_index = start.get("vehicle", 0)
		self.stats["battles"] += 1
		self.formation_check(b)
		if any("high level-up" in x["what"] for x in b["setup"]):
			# the level word was written without its stats: only the level-up the game then runs is compared
			self.stats["battles with a level written (level-up only)"] += 1
			self.end_checks(b)
			return
		self.party_stats_check(b)
		self.opening_check(b)
		runs = [c for c in b["commands"] if c.get("menu") == "main" and c.get("choice") == "run"
			or c.get("menu") == "vehicle" and (c.get("plan") or {}).get("command") == "run"]
		key = (b["scenario"], start["battle"])
		for i, c in enumerate(start["party"]):
			if c < 11:
				self.last_tp[key + (i,)] = block(start["chars"][str(c)])["tp"]
		acted, last_turn = set(), 0
		# a Defend in the round a battle ends is never undone (Battle_RestoreStatsAtTurnEnd does not run, FillBattleStats
		# does not reset the physical property), so it holds through the next battle's first round
		b["carried_defend"] = self.carried_defend.get(b["scenario"], set())
		if b["turns"]:
			last = bytes.fromhex(b["turns"][-1]["rec"]["commands"])
			self.carried_defend[b["scenario"]] = {start["party"][i] for i in range(5) if last[4 * i] == CMD_DEFEND}
		for t in b["turns"]:
			# Turn ($4140) counts from 1 each round
			if t["rec"]["turn"] <= last_turn:
				acted = set()
			last_turn = t["rec"]["turn"]
			self.turn(b, t, acted)
			acted.add(t["rec"]["actor"])
			if t["changes"]:
				for slot, v in enumerate(t["changes"][-1]["values"][:5]):
					if v:
						raw = bytes.fromhex(v)
						self.last_tp[key + (slot,)] = raw[4] << 8 | raw[5]
		self.escape_check(b, runs)
		self.end_checks(b)

	def formation_check(self, b):
		f = bytes.fromhex(b["start"]["formation"])
		enemies = []
		i = 7
		while i < 16 and f[i] != 0xFF:
			enemies.append(self.rom.enemy_ids.get(f[i]))
			i += 2
		# the formation does not name itself in RAM: find the encounters with the same record
		# null places in an encounter are flanks the summoner fills (EnemyInit_Igglanova): compare the others
		def same(e):
			listed = e["enemies"]
			return len(listed) == len(enemies) and all(x is None or x == y for x, y in zip(listed, enemies))
		match = [e for e in self.data.encounters if same(e) and e.get("awareness") == f[0] and e.get("escape_rating") == f[1]]
		if not match:
			self.add("formation", False, scenario=b["scenario"], battle=b["start"]["battle"], formation=f.hex(),
				enemies=enemies, term="no encounter with this record (enemies, awareness, escape)")
			return None
		drops = {json.dumps(e.get("drop"), sort_keys=True) for e in match}
		want = None
		if 0 < f[2] < 128:
			iid = self.rom.item_ids.get(f[3])
			want = {"item" if iid in self.data.items else "equipment": iid, "rate": f[2]}
		ok = json.dumps(want, sort_keys=True) in drops
		self.add("formation", ok, scenario=b["scenario"], battle=b["start"]["battle"], formation=f.hex(), encounters=[e["id"] for e in match],
			drop_rom=want, drop_remake=[json.loads(x) for x in drops], term="" if ok else "drop")
		b["encounter"] = match[0]
		return match[0]

	def party_stats_check(self, b):
		start = b["start"]
		for cid in start["party"]:
			if cid >= 11:
				continue
			blk = block(start["chars"][str(cid)])
			remake, eq = self.member(cid, blk)
			fresh = self.fresh(blk)
			# the stats UpdateCharModStats gives the member now (the game's own rule) against the remake's
			ram = {"hp": blk["max_hp"], "tp": blk["max_tp"], "strength": fresh["strength_byte"], "attack": fresh["attack"],
				"mental": fresh["mental"],
				"agility": fresh["agility"], "dexterity": fresh["dexterity"], "defense": fresh["defense"],
				"magic_defense": fresh["magic_defense"]}
			diff = {k: (v, remake.get(k)) for k, v in ram.items() if v != remake.get(k)}
			# UpdateCharElems: the innate byte, or 1 for the element of a worn shield, headgear or body armor (the
			# hands' types 1 to 4 go to the weapon element bytes instead). A physical armor element is not compared:
			# Battle_RestoreStatsAtTurnEnd puts the innate one back at the first round's end.
			armor = {self.rom.items[i]["attack_element"] for n, i in enumerate(blk["equipment"])
				if i and (n >= 2 or self.rom.items[i]["type"] == 5)}
			props = {p: 50 if i + 1 in armor and i else blk["props_low"][i] * 50 for i, p in enumerate(PROPERTIES)}
			diff.update({f"affinity.{p}": (v, remake["affinities"].get(p)) for p, v in props.items() if v != remake["affinities"].get(p)})
			if remake.get("missing"):
				diff["equipment"] = remake["missing"]
			key = (cid, blk["level"], tuple(eq))
			if key in self.seen_members:
				continue
			self.seen_members.add(key)
			terms = [f"{k}: data" for k in diff]
			worn = [self.rom.items[i] for i in blk["equipment"] if i and self.rom.items[i]["type"] >= 5]
			ring = sum(v - 256 if v > 127 else v for v in (i["attack"] for i in worn))
			if ring and diff.get("strength") == (ram["strength"], ram["strength"] + ring):
				# the converter folds a ring's attack bonus into its strength bonus (the attack word is right)
				terms[list(diff).index("strength")] = "strength: engine, only weapons carry an attack bonus (the ring's joins strength)"
			self.add("member stats (level table + equipment)", not diff, character=NAMES[cid], level=blk["level"], equipment=eq,
				diff=diff, term=", ".join(terms), scenario=b["scenario"])
			stale = {k: (blk[self.UNMOD[k]], fresh[k]) for k in fresh if blk[self.UNMOD[k]] != fresh[k]}
			self.add("battle stats current at battle start", not stale, character=NAMES[cid], level=blk["level"],
				stale=stale, scenario=b["scenario"], term="the original keeps the stats from before the level-up until "
				"UpdateCharModStats runs (STATE window, equipping)" if stale else "")

	seen_members = set()
	seen_enemy_skills = set()
	carried_defend = {}

	def opening_check(self, b):
		start = b["start"]
		if start.get("event_battle", 255) != 255:
			return
		f = bytes.fromhex(start["formation"])
		agis = [block(start["chars"][str(c)]) for c in start["party"] if c < 11]
		agi = max((x["agility"] if x["agility"] < 128 else 0) for x in agis if not x["status"] & 0x44)
		pr = b["end"].get("priority", start["priority"])
		# the remake's highest living party agility from its own stats
		ragi = max(self.member(c, block(start["chars"][str(c)]))[0]["agility"] for c in start["party"] if c < 11)
		suffix = ""
		if "vehicle" in start["chars"]:
			# aboard, the members' agility against the vehicle's: both reported, the members' kept as the reference
			suffix = " (vehicle battle)"
			vagi = block(start["chars"]["vehicle"])["agility"]
			pvf, _, pvs = chance_outcomes(vagi, f[0], 2, 12, 116)
			self.rate("opening: enemy first, by the vehicle's agility (vehicle battle)", pr == 0xFF, pvf, pvf)
			self.rate("opening: party first, by the vehicle's agility (vehicle battle)", pr == 1, pvs, pvs)
		pf, pn, ps = chance_outcomes(agi, f[0], 2, 12, 116)
		rf, rn, rs = chance_outcomes(ragi, b.get("encounter", {}).get("awareness", f[0]), 2, 12, 116)
		self.rate("opening: enemy first (ambush)" + suffix, pr == 0xFF, pf, rf)
		self.rate("opening: party first" + suffix, pr == 1, ps, rs)

	def escape_check(self, b, runs):
		if not runs:
			return
		start, end = b["start"], b["end"]
		f = bytes.fromhex(start["formation"])
		alive = [x for x in end.get("enemies_last_frame", []) if block(x)["max_hp"] and block(x)["hp"] > 0]
		escaped = bool(alive) and not all(block(c)["status"] & 0x44 for c in end["chars_last_frame"].values())
		# one RUN per round until it works: the first is the one with the start's numbers
		agi = max(block(start["chars"][str(c)])["agility"] for c in start["party"] if c < 11)
		ragi = max(self.member(c, block(start["chars"][str(c)]))[0]["agility"] for c in start["party"] if c < 11)
		if "vehicle" in start["chars"]:
			# the remake's escape reads the vehicle's agility (members aboard do not count)
			ragi = self.probe.ask(f"vehicle {romdata.VEHICLE_IDS[start['vehicle']]}")["agility"]
		rating = f[1]
		priority = end.get("priority", start["priority"])
		p_rom = 1.0 if priority == 1 else (0.0 if rating >= 0xF0 else 1 - sum(
			1 for roll in range(64) if (roll + agi - rating) * 2 <= 40) / 64)
		enc = b.get("encounter") or {}
		rr = enc.get("escape_rating", rating)
		p_remake = 0.0 if rr >= 240 else 1 - sum(1 for roll in range(64) if (roll + ragi - rr) * 2 <= 40) / 64
		if priority == 1 and self.data.escape_first_round:
			p_remake = 1.0
		success_first = escaped and len(runs) == 1
		suffix = " (party first)" if priority == 1 else ""
		if "vehicle" in start["chars"]:
			vagi = block(start["chars"]["vehicle"])["agility"]
			p_rom = 1.0 if priority == 1 else (0.0 if rating >= 0xF0 else 1 - sum(
				1 for roll in range(64) if (roll + vagi - rating) * 2 <= 40) / 64)
			suffix += " (vehicle battle, by the vehicle's agility)"
		self.rate("escape: first RUN succeeds" + suffix, success_first, p_rom, p_remake)

	def end_checks(self, b):
		start, end = b["start"], b["end"]
		enemies_end = [block(x) for x in end.get("enemies_last_frame", [])]
		won = enemies_end and all(e["hp"] <= 0 or not e["max_hp"] for e in enemies_end)
		party = [c for c in start["party"] if c < 11]
		before = {c: block(start["chars"][str(c)]) for c in party}
		after = {c: block(end["chars"][str(c)]) for c in party if str(c) in end["chars"]}
		b["after_levels"] = {c: v["level"] for c, v in after.items()}
		if not won or not end.get("field"):
			return
		self.stats["victories"] += 1
		enc = b.get("encounter")
		f = bytes.fromhex(start["formation"])
		ids = []
		i = 7
		while i < 16 and f[i] != 0xFF:
			ids.append(f[i])
			i += 2
		# Enemy_Dead pays each enemy as it falls (loc_2D960): every fall in the change records, summoned and split
		# enemies included, with the record's enemy id at that frame
		falls = []
		prev = [block(x) for x in start["enemies"]]
		prev_hp = [e["hp"] if e["max_hp"] else 0 for e in prev]
		for t in b["turns"]:
			blocks = [block(x) for x in t["rec"]["enemies"]]
			for ch in t["changes"]:
				for k in range(4):
					v = ch["values"][5 + k] if len(ch["values"]) > 5 + k else ""
					if not v:
						continue
					raw = bytes.fromhex(v)
					hp, mhp = sx16(raw[0] << 8 | raw[1]), raw[2] << 8 | raw[3]
					if mhp and prev_hp[k] > 0 and hp <= 0:
						falls.append(blocks[k]["enemy_index"])
					prev_hp[k] = hp if mhp else 0
		ids = falls or [e["enemy_index"] for e in enemies_end if e["max_hp"]] or ids
		rom_exp = sum(self.rom.enemy(x)["exp"] for x in ids)
		rom_mes = sum(self.rom.enemy(x)["meseta"] for x in ids)
		rem = [self.data.enemies.get(self.rom.enemy_ids.get(x), {}) for x in ids]
		r_exp, r_mes = sum(e.get("experience", 0) for e in rem), sum(e.get("currency", 0) for e in rem)
		gained = end["money"] - start["money"]
		self.add("reward_meseta", gained == r_mes, scenario=b["scenario"], battle=start["battle"], observed=gained,
			rom_table=rom_mes, remake=r_mes, term="" if gained == r_mes else "currency")
		# who stood when the last blow fell: the last turn's values (a fallen android stands up with 1 HP after the
		# win, Battle_AndroidRecover, before the end snapshot)
		last = next((ch for t in reversed(b["turns"]) for ch in reversed(t["changes"])), None)
		living = []
		for i, c in enumerate(start["party"]):
			if c >= 11:
				continue
			v = last["values"][i] if last else ""
			if v:
				raw = bytes.fromhex(v)
				if sx16(raw[0] << 8 | raw[1]) <= 0 or raw[8] & 0x44:
					continue
			elif block(end["chars_last_frame"][str(c)])["status"] & 0x44:
				continue
			living.append(c)
		if "vehicle" in start["chars"]:
			# aboard: the members not defeated share half the experience (the remake's rewards() halves it too)
			living = [c for c in party if not block(end["chars_last_frame"][str(c)])["status"] & 0x44]
			r_exp //= 2
		for c in party:
			got = after[c]["exp"] - before[c]["exp"]
			want = r_exp // max(1, len(living)) if c in living else 0
			self.add("reward_experience", got == want, scenario=b["scenario"], battle=start["battle"], character=NAMES[c],
				observed=got, remake=want, members=len(living), total=r_exp, rom_total=rom_exp,
				term="" if got == want else "experience split")
			self.level_check(b, c, before[c], after[c])
		# drops: the inventory after against before
		inv0 = Counter(x for x in bytes.fromhex(start["inventory"]) if x)
		inv1 = Counter(x for x in bytes.fromhex(end["inventory"]) if x)
		gained_items = inv1 - inv0
		if b["scenario"] != "items":
			rate = f[2] if 0 < f[2] < 128 else 0
			drop = enc.get("drop", {}).get("rate", 0) if enc else 0
			self.rate("drop after a victory", f[3] in gained_items, rate / 128, drop / 128)

	def level_check(self, b, c, before, after):
		if after["level"] == before["level"]:
			return
		self.stats["level_ups"] += after["level"] - before["level"]
		ch = self.data.characters[NAMES[c]]
		ls = ch["level_stats"][after["level"] - 1]
		ram = {"hp": after["max_hp"], "tp": after["max_tp"], "strength": after["str"], "mental": after["men"],
			"agility": after["agi"], "dexterity": after["dex"]}
		diff = {k: (v, ls.get(k)) for k, v in ram.items() if v != ls.get(k)}
		learned = set(after["techs"]) - set(before["techs"])
		learned_s = set(after["skills"]) - set(before["skills"])
		got = {self.rom.tech_ids.get(t, f"tech id {t}") for t in learned} | {self.rom.skill_ids.get(s, f"skill id {s}") for s in learned_s}
		want = {l["ability"] for l in ch.get("learns", []) if before["level"] < l["level"] <= after["level"]}
		if got != want:
			diff["learned"] = (sorted(got), sorted(want))
		terms = {k: f"{k}: data" for k in diff}
		_, row = self.rom.level_row(c, after["level"])
		if "tp" in diff and after["level"] == before["level"] + 1 and row and after["max_tp"] == before["max_tp"] \
				and not row["tech"] and not row["skill"] and not row["tp"] and row["hp"] != before["max_hp"]:
			# loc_420C ends the result window after the HP line when the row teaches nothing and its TP is 0, so the
			# maximum TP stays; from the join level on every row keeps it at the row's (convert_battle.py checks)
			terms["tp"] = "tp: the result window keeps the old maximum TP (row TP 0, nothing taught, new HP)"
		if "learned" in diff and not want and all(x.startswith("tech id ") and int(x[8:]) > 40 for x in got):
			# SethLevelTable's level 99 row sits one byte late in the USA ROM (the retranslation removes the $00), so its
			# technique byte is 99, no technique
			terms["learned"] = "learned: original bug: the misaligned level 99 row teaches technique id 99"
		party = [x for x in b["start"]["party"] if x < 11]
		ninety_nine = [x for x in party if x < c and b["after_levels"].get(x) == 99]
		if diff and ninety_nine:
			# BattleResults_OutsidePartyExp (USA ROM) returns early for a level 99 character without stepping its table
			# pointer, so every later character is checked and levelled with the previous character's table
			terms = {k: f"{k}: original bug: {NAMES[ninety_nine[0]]} at level 99 shifts the later characters' level tables"
				for k in diff}
		self.add("level_up", not diff, scenario=b["scenario"], character=NAMES[c], level=(before["level"], after["level"]),
			diff=diff, term=", ".join(terms.values()))

	# --- one turn ------------------------------------------------------------
	def turn(self, b, t, acted=()):
		rec = t["rec"]
		if not t["changes"]:
			return
		last = t["changes"][-1]
		actor = rec["actor"]
		cmd = rec["command"] >> 8
		cid = rec["command"] & 0xFF
		fighters = bytes.fromhex(rec["fighters"])
		ability = fighters[0x40 * (actor - 1) + 0x24] << 8 | fighters[0x40 * (actor - 1) + 0x25]
		hits = bytes.fromhex(last["hits"])
		dmg = last["damage"]
		A = self.fighter(b, rec, actor)
		if A is None:
			return
		commands = bytes.fromhex(rec["commands"])
		defend_cmd = {i + 1 for i in range(5) if commands[4 * i] == CMD_DEFEND}
		# the post-turn values of every watched slot (party slots 0-4, enemy blocks 5-8)
		post = {}
		for slot, v in enumerate(last["values"]):
			if v:
				raw = bytes.fromhex(v)
				post[slot] = {"hp": sx16(raw[0] << 8 | raw[1]), "tp": raw[4] << 8 | raw[5], "status": raw[8], "raw": raw}
		side_party = actor <= 5
		if side_party and A.get("vehicle"):
			kind = {6: "vehicle attack", 7: "vehicle skill"}.get(cmd, f"vehicle command {cmd}")
		elif side_party:
			kind = {CMD_ATTACK: "attack", CMD_TECH: "technique", CMD_SKILL: "skill", CMD_ITEM: "item", CMD_DEFEND: "defend"}.get(cmd, f"command {cmd}")
		else:
			kind = "enemy attack" if ability == 0 else "enemy skill"
		self.stats[f"turns: {kind}"] += 1
		if side_party and cmd == CMD_TECH:
			self.tp_check(b, rec, A, cid, post, t)
		row = None
		if kind == "technique":
			row = self.rom.techs.get(cid)
		elif kind == "skill":
			row = self.rom.skills.get(cid)
		elif kind == "enemy skill":
			row = self.rom.enemy_skills.get(ability)
		elif kind == "item":
			row = self.rom.items.get(cid)
		elif kind == "vehicle skill":
			row = self.rom.vehicle_skills.get(cid)
		# targets: damage reads the hit flags this turn set; a heal or a status only names its target
		if kind in ("attack", "enemy attack", "vehicle attack"):
			if rec["target"] > 0:
				attacked = [rec["target"]]
			else:
				attacked = [i for i in (range(6, 10) if side_party else range(1, 6)) if self.alive(b, rec, i)]
		elif row and row["effect"] in DAMAGE_EFFECTS:
			attacked = [i for i in range(1, 10) if hits[i - 1] != 0xFF]
		elif row and row.get("target", 0) & 0x0F == 3:
			attacked = [actor]
		elif rec["target"] > 0:
			attacked = [rec["target"]]
		else:
			# target codes name sides: 1 and 2 the enemies, 3 the user, 4 to 9 the party
			code = (row or {}).get("target", 0) & 0x0F
			side = [actor] if code == 3 else (range(6, 10) if code in (1, 2) else range(1, 6))
			attacked = [i for i in side if self.alive(b, rec, i)]
		for idx in attacked:
			T = self.fighter(b, rec, idx)
			if T is None:
				continue
			flag = hits[idx - 1]
			value = dmg[idx - 1]
			slot = idx - 1 if idx <= 5 else 5 + (int.from_bytes(fighters[0x40 * (idx - 1) + 4:0x40 * (idx - 1) + 8], "big") - 0xFFFF4200) // 0x80
			ctx = {"scenario": b["scenario"], "battle": b["start"]["battle"], "turn": rec["turn"], "actor": A["name"],
				"target": T["name"], "frame": rec["frame"]}
			# Defend works from the defender's own turn: its physical property is 1 in RAM from then on
			defending = {"command": idx in defend_cmd, "acted": idx in acted,
				"effective": T["side"] == "party" and T["blk"]["props"][0] < T["blk"]["props_low"][0],
				"carried": T["side"] == "party" and T.get("cid") in b.get("carried_defend", ())}
			if kind == "enemy attack" and rec["target"] > 0:
				living = [i for i in range(1, 6) if self.alive(b, rec, i)]
				if idx in living and len(living) >= 2:
					n, k = len(living), living.index(idx)
					rem = self.data.foe_weights(n)
					for j in range(n):
						self.rate(f"enemy foe: member {j + 1} of {n} living", k == j, target_probs(n)[j], rem[j])
			if kind in ("attack", "enemy attack", "vehicle attack"):
				self.physical(ctx, A, T, flag, value, multi=rec["target"] < 0, defending=defending)
			elif kind in ("technique", "skill", "enemy skill", "vehicle skill"):
				self.ability_event(ctx, A, T, {"technique": "technique", "skill": "skill", "enemy skill": "enemy",
					"vehicle skill": "vehicle"}[kind], cid if side_party else ability, flag, value, defending, post.get(slot))
			elif kind == "item":
				self.item_event(ctx, A, T, cid, flag, value, post.get(slot))
			pre_status = T["blk"]["status"]
			if slot in post and post[slot]["status"] != pre_status:
				self.events.append({"check": "status_change", "ok": True, **ctx, "before": pre_status,
					"after": post[slot]["status"], "command": kind, "id": cid if side_party else ability})

	def alive(self, b, rec, idx):
		F = self.fighter(b, rec, idx)
		return F is not None and F["blk"]["hp"] > 0 and F["blk"]["max_hp"] > 0 and not F["blk"]["status"] & 0x44

	def physical(self, ctx, A, T, flag, value, multi, defending):
		a, t = A["blk"], T["blk"]
		ra, rt = A["remake"], T["remake"]
		side = A["side"]
		# hit and critical: dexterity against agility, factor 2, miss at 8 or below, critical above 116
		pf, pn, ps = chance_outcomes(a["dexterity"], t["agility"], 2, 8, 116)
		rf, rn, rs = chance_outcomes(ra.get("dexterity", 0) + ra.get("critical", 0), rt.get("agility", 0) + rt.get("evasion", 0), 2, 8, 116)
		terms = [x for x in (self.stat_term(A, "dexterity", ra.get("dexterity"), "dexterity"),
			self.stat_term(T, "agility", rt.get("agility"), "agility")) if x]
		# rates only where both sides roll with the same stats (a stale or changed stat is not the formula's doing)
		# a weapon that reaches a group leaves the other enemies at $FF too, so misses count on single targets only
		if not terms and not multi:
			self.rate(f"{side} basic attack: miss (single target)", flag == 0xFF, pf, rf)
			self.rate(f"{side} basic attack: critical (single target)", flag == 1, ps, rs)
		self.add(f"hit roll inputs ({side})", not [x for x in terms if "data" in x], **ctx, flag=flag, multi=multi,
			p_miss=round(pf, 4),
			ram={"dexterity": a["dexterity"], "agility": t["agility"]}, remake={"dexterity": ra.get("dexterity"),
			"agility": rt.get("agility")}, term=", ".join(terms))
		if flag == 0xFF:
			return
		# the reference inputs, as Character_DamageEnemy / Enemy_DamageCharacter read them
		if A.get("vehicle"):
			# command 6 (loc_280A): the target's energy property is the factor
			factor = t["props"][1]
			eff = next((e for e in self.data.abilities.get(ra.get("basic_attack"), {}).get("effects", [])
				if e["type"] == "physical_damage"), {})
			element = eff.get("element")
		elif side == "party":
			facs = [t["props"][self.rom.items[i]["attack_element"] - 1] for i in a["equipment"][:2]
				if i and 1 <= self.rom.items[i]["attack_element"] <= 14]
			factor = max(facs) if facs else 0
			element = ra.get("attack_element") or None
		else:
			e = a["raw"][0x12]
			factor = t["raw"][0x2E + 2 * e] if e else 0
			element = ra.get("attack_element") or None
		bonus = (a["attack"] & 0xFF) >> 2 if flag == 1 else 0
		ram_in = {"attack": a["attack"], "defense": t["defense"], "factor": factor, "bonus": bonus}
		r_atk = self.rstat(A, "attack")
		rem_in = {"attack": r_atk, "defense": rt.get("defense", 0), "affinity": self.affinity(T, element, self.remake_defending(defending)),
			"bonus": self.data.critical_bonus(r_atk) if flag == 1 else 0}
		self.damage_event(f"physical damage ({side})", ctx, A, T, ram_in, rem_in, value, defending,
			stats=("attack", "defense"))

	def damage_event(self, kind, ctx, A, T, ram_in, rem_in, value, defending, stats=None):
		div = self.data.divisor
		f = ram_in["factor"]
		spreads = [s for s in range(8, 121) if rom_damage(ram_in["attack"], ram_in["defense"], f, ram_in["bonus"], s) == value]
		if not spreads:
			self.add(kind, False, **ctx, observed=value, ram=ram_in, remake=rem_in, term="harness: no spread gives the observed damage",
				harness=True)
			return
		self.spreads.append((spreads[0], spreads[-1]))
		# the remake's formula fed the original's inputs (affinity on the remake's scale)
		D = self.data
		same = sorted({D.damage(ram_in["attack"], ram_in["defense"], ram_in["bonus"], f * div // 4, s) for s in spreads})
		rem = sorted({D.damage(rem_in["attack"], rem_in["defense"], rem_in["bonus"], rem_in["affinity"], s) for s in spreads})
		terms = []
		if same != [value]:
			if f == 0 and value == 1 and not D.immune_floor:
				terms.append("immune: the original's minimum of 1 also applies at property 0, the remake deals 0")
			else:
				terms.append("formula (remake's formula on the original's inputs gives %s)" % same)
		if stats:
			for label, ram_stat, side_f, remake_key in (("attack", stats[0], A, "attack"), ("defense", stats[1], T, "defense")):
				if ram_stat is None:
					continue
				term = self.stat_term(side_f, ram_stat, rem_in[remake_key], label)
				if term:
					terms.append(term)
		elif rem_in["attack"] != ram_in["attack"]:
			terms.append("attack: data")
		if not stats and rem_in["defense"] != ram_in["defense"]:
			terms.append("defense: data")
		if rem_in["bonus"] != ram_in["bonus"]:
			if ram_in["bonus"] == (ram_in["attack"] & 0xFF) >> 2 and rem_in["bonus"] == self.data.critical_bonus(rem_in["attack"]):
				if not self.data.critical_low_byte and rem_in["attack"] % 256 // 4 != rem_in["attack"] // 4:
					terms.append("critical bonus: the original takes the attack's low byte / 4")
				# otherwise the attack differs and is reported on its own
			else:
				terms.append("bonus (power): data")
		if rem_in["affinity"] * 4 != f * div:
			if defending.get("command") and not defending.get("effective") and rem_in["affinity"] == self.data.defended:
				terms.append("affinity: Defend not yet in effect (the defender acts later in the round)")
			elif defending.get("effective") and not defending.get("command") and f == 1 and defending.get("carried"):
				terms.append("affinity: original bug: a Defend from the round the previous battle ended in still holds")
			elif defending.get("effective") and not defending.get("command") and f == 1:
				terms.append("affinity: physical property 1 with no Defend command this round (unexplained)")
			elif defending.get("effective") and defending.get("command") and not self.remake_defending(defending):
				terms.append("affinity: the original's Defend is in effect before the defender's turn in the round order")
			else:
				terms.append(f"affinity: data ({f * div // 4} vs {rem_in['affinity']})")
		data_ok = not [x for x in terms if "data" in x or "formula" in x or "immune" in x]
		mean_rom = sum(p * rom_damage(ram_in["attack"], ram_in["defense"], f, ram_in["bonus"], s) for s, p in SPREAD_P.items())
		mean_rem = sum(p * D.damage(rem_in["attack"], rem_in["defense"], rem_in["bonus"], rem_in["affinity"], s)
			for s, p in SPREAD_P.items())
		self.add(kind, rem == [value] and data_ok, **ctx, observed=value, spreads=(spreads[0], spreads[-1]),
			remake_at_spreads=rem, ram=ram_in, remake=rem_in, mean_rom=round(mean_rom, 2), mean_remake=round(mean_rem, 2),
			defending=defending, term=", ".join(terms) if terms else ("" if rem == [value] else "?"))

	def ability_event(self, ctx, A, T, source, aid, flag, value, defending, post):
		rom = self.rom
		row = {"technique": rom.techs, "skill": rom.skills, "enemy": rom.enemy_skills, "vehicle": rom.vehicle_skills}[source].get(aid)
		name = {"technique": rom.tech_ids, "skill": rom.skill_ids, "enemy": rom.enemy_skill_ids, "vehicle": rom.vehicle_skill_ids}[source].get(aid)
		if not row:
			return
		ctx = dict(ctx, ability=name)
		a, t = A["blk"], T["blk"]
		conv = self.data.abilities.get(name)
		if source == "enemy" and A["name"]:
			conv = self.data.abilities.get(f"{name}_{A['name']}", conv)
		atk_stat = "mental" if source == "technique" else romdata.STAT_NAMES.get(row["stat"])
		if source == "enemy" and T is not None and ctx.get("_first", True):
			known = self.data.enemies.get(A["name"], {})
			listed = set(known.get("abilities", [])) | {known.get("basic_attack")}
			ok = name in listed or f"{name}_{A['name']}" in listed
			key = (A["name"], name)
			if key not in self.seen_enemy_skills:
				self.seen_enemy_skills.add(key)
				self.add("enemy skill in the enemy's data", ok, enemy=A["name"], ability=name,
					term="" if ok else "the original's enemy used a skill its converted entry lacks: data")
		if row["effect"] in DAMAGE_EFFECTS:
			if flag == 0xFF:
				return
			el = row["element"]
			if el >= 0x10:
				facs = [t["props"][rom.items[i]["attack_element"] - 1] for i in a["equipment"][:2]
					if i and 1 <= rom.items[i]["attack_element"] <= 14] if A["side"] == "party" else []
				factor = max(facs) if facs else 0
			else:
				factor = t["raw"][0x2E + 2 * el] if el else t["raw"][0]
			def_stat = romdata.STAT_NAMES.get(row["resist"])
			ram_in = {"attack": a["mental"] if source == "technique" else stat_of(a, row["stat"]), "defense": stat_of(t, row["resist"]),
				"factor": factor, "bonus": row["power"]}
			if conv is None:
				self.add(f"{source} damage", False, **ctx, observed=value, ram=ram_in, term="ability not converted: data")
				return
			eff = next((e for e in conv["effects"] if e["type"] in ("physical_damage", "elemental_damage")), None)
			if eff is None:
				self.add(f"{source} damage", False, **ctx, observed=value, ram=ram_in, term="no damage effect in the conversion: data")
				return
			stat = "mental" if conv["kind"] == "technique" else conv.get("attack_stat", "strength")
			element = eff.get("element")
			if element == "weapon":
				element = A["remake"].get("attack_element") or None
			r_def_name = "defense" if eff["type"] == "physical_damage" else "magic_defense"
			# stat_permille: the core attacks with stat * permille / 1000 (the converter's strength-byte copies)
			scaled = "stat_permille" in eff or "stat_percent" in eff
			rem_in = {"attack": scaled_stat(self.rstat(A, stat), eff), "defense": T["remake"].get(r_def_name, 0),
				"affinity": self.affinity(T, element, self.remake_defending(defending)), "bonus": eff.get("power", 0)}
			# the stat the original reads must be the stat the remake reads
			stat_ok = self.REMAKE_STAT.get(atk_stat) == stat or scaled
			terms_extra = []
			if not stat_ok:
				terms_extra.append(f"attack stat: data (original {atk_stat}, remake {stat})")
			if def_stat != r_def_name:
				terms_extra.append(f"defense stat: the original subtracts {def_stat}, the remake {r_def_name}")
			ram_attack_stat = atk_stat if atk_stat in self.UNMOD else None
			if scaled:
				ram_attack_stat = None
				if rem_in["attack"] != ram_in["attack"]:
					terms_extra.append(f"attack: stat_permille gives {rem_in['attack']}, the original {ram_in['attack']}: data")
			self.damage_event(f"{source} damage", ctx, A, T, ram_in, rem_in, value, defending,
				stats=(ram_attack_stat if stat_ok else None, def_stat if def_stat == r_def_name and def_stat in self.UNMOD else None))
			if source == "enemy" and atk_stat == "strength_byte" and conv["id"].endswith("_" + A["name"]) and not scaled:
				# the converter's per-enemy copy: the closest core stat below the strength byte, the rest in the power,
				# so the mean matches and the spread does not
				ev = self.events[-1]
				if ev["check"] == f"{source} damage" and "mean_rom" in ev:
					close = abs(ev["mean_rom"] - ev["mean_remake"]) <= max(1.0, 0.02 * ev["mean_rom"])
					ev["term"] = (f"enemy skill on the strength byte: per-enemy copy matches the mean ({ev['mean_rom']} vs "
						f"{ev['mean_remake']}), not each roll" if close else
						f"enemy skill on the strength byte: per-enemy copy misses the mean ({ev['mean_rom']} vs {ev['mean_remake']}): data")
					if ev["ok"] != close:
						self.stats[(ev["check"], "ok" if ev["ok"] else "mismatch")] -= 1
						ev["ok"] = close
						self.stats[(ev["check"], "ok" if close else "mismatch")] += 1
				terms_extra = []
			if terms_extra:
				ev = self.events[-1]
				if ev["check"] == f"{source} damage":
					ev["term"] = ", ".join(x for x in [ev["term"]] + terms_extra if x)
					if ev["ok"]:
						ev["ok"] = False
						self.stats[(ev["check"], "ok")] -= 1
						self.stats[(ev["check"], "mismatch")] += 1
		elif row["effect"] == 0x12:
			if not post or value <= 0:
				return
			stat = a["mental"] if source == "technique" else stat_of(a, row["stat"])
			capped = post["hp"] == (post["raw"][2] << 8 | post["raw"][3])
			spreads = [s for s in range(8, 121) if rom_heal(stat, row["power"], s) == value or capped and rom_heal(stat, row["power"], s) > value]
			eff = next((e for e in (conv or {}).get("effects", []) if e["type"] == "heal"), None)
			r_stat_name = "mental" if (conv or {}).get("kind") == "technique" else (conv or {}).get("attack_stat", "mental")
			r_stat = self.rstat(A, r_stat_name)
			rem = sorted({min(value, remake_heal(eff["power"], r_stat, s)) if capped else remake_heal(eff["power"], r_stat, s)
				for s in spreads}) if eff else []
			same = sorted({min(value, remake_heal(row["power"], stat, s)) if capped else remake_heal(row["power"], stat, s) for s in spreads})
			terms = []
			if not spreads:
				terms.append("harness: no spread gives the observed heal")
			elif same != [value]:
				terms.append("formula")
			if eff and eff["power"] != row["power"]:
				terms.append(f"power: data ({row['power']} vs {eff['power']})")
			if self.REMAKE_STAT.get(atk_stat) != r_stat_name:
				terms.append(f"heal stat: data (original {atk_stat}, remake {r_stat_name})")
			elif r_stat != stat:
				term = self.stat_term(A, atk_stat, r_stat, "heal stat") if atk_stat in self.UNMOD else "heal stat"
				terms.append(term)
			ok = bool(spreads) and rem == [value]
			self.add(f"{source} heal", ok or not [x for x in terms if "data" in x or "formula" in x or "harness" in x or "loader" in x], **ctx,
				observed=value, ram={"stat": stat, "power": row["power"]}, remake={"stat": r_stat, "power": eff and eff["power"]},
				remake_at_spreads=rem, term=", ".join(x for x in terms if x))
		elif row["effect"] in STAT_EFFECTS:
			stat, sign = STAT_EFFECTS[row["effect"]]
			if not post:
				return
			off = BATTLE_OFFSET[stat] - 0x0E
			raw = post["raw"]
			new = raw[off] << 8 | raw[off + 1] if stat in ("attack", "defense", "magic_defense") else raw[off]
			unmod = t[self.UNMOD[stat]]
			if new == t[stat] and sign < 0:
				return          # resisted or missed: the roll is counted elsewhere
			power = a["mental"] if source == "technique" else stat_of(a, row["stat"])
			delta = new - unmod
			eff = next((e for e in (conv or {}).get("effects", []) if e["type"] == "modify_stat"), None)
			r_amount = None
			if eff:
				r_amount = eff.get("power") if "power" in eff else self.rstat(A, "mental" if conv["kind"] == "technique" else conv.get("attack_stat", "strength"))
			r_stat = self.REMAKE_STAT[stat]
			terms = []
			if eff is None:
				terms.append("no stat change in the conversion: data")
			elif r_stat == "attack" and eff["stat"] == "strength":
				# core changes no attack stat of its own: a strength change moves the attack stat by the same amount
				pass
			elif eff["stat"] != r_stat:
				terms.append(f"stat: data ({r_stat} vs {eff['stat']})")
			if delta != sign * power and not (sign < 0 and new in (0, 1)):
				terms.append(f"harness: delta {delta} is not the user's power stat {power}")
			if r_amount is not None and r_amount != power:
				src = "mental" if source == "technique" else romdata.STAT_NAMES.get(row["stat"])
				terms.append(self.stat_term(A, src, r_amount, "amount") if src in self.UNMOD else f"amount: data ({power} vs {r_amount})")
			if stat in ("agility", "dexterity") and sign > 0 and unmod + power > 255 and stat not in self.data.stat_wraparound:
				terms.append(f"{stat} raise wraps past 255 in the original (add.b), the remake does not")
			self.add(f"stat change ({source})", not [x for x in terms if x and ("data" in x or "harness" in x)], **ctx,
				stat=stat, ram={"unmodified": unmod, "after": new, "power": power}, remake={"amount": r_amount},
				term=", ".join(x for x in terms if x))
		elif row["effect"] == 0x02:
			self.death_event(ctx, A, T, source, row, conv, post)
		elif row["effect"] in STATUS_EFFECTS and row["resist"]:
			status, bit = STATUS_EFFECTS[row["effect"]]
			got = bool(post and post["status"] & ~t["status"] & STATUS_BITS[status])
			had = bool(t["status"] & STATUS_BITS[status])
			if had or post is None:
				return
			d1 = a["mental"] if source == "technique" else stat_of(a, row["stat"])
			d2 = stat_of(t, row["resist"])
			factor = t["raw"][0x2E + 2 * row["element"]] if row["element"] else 0
			pf, pn, ps = chance_outcomes(d1, d2, factor, row["power"], 0x7FFF)
			# the remake: core's effect roll with the effect's keys
			eff = next((e for e in (conv or {}).get("effects", []) if e["type"] == "apply_status"), None)
			r_user, u_name, r_target, t_name, r_factor, always = self.remake_roll(A, T, conv, eff)
			if always:
				rp = 1.0
			else:
				rp = 0.0 if r_factor <= 0 else sum(1 for roll in range(64) if (roll + r_user - r_target) * r_factor > (eff or {}).get("threshold", 0)) / 64
			self.rate(f"status {status} lands ({source})", got, 1 - pf, rp)
			terms = []
			o_target = romdata.STAT_NAMES.get(row["resist"])
			if self.REMAKE_STAT.get(o_target, o_target) != t_name:
				terms.append(f"status roll defense stat: original {o_target}, remake {t_name}")
			elif r_target != d2 and o_target == "strength_byte" and T["fresh"] is None:
				# an enemy's strength byte is no core stat: target_stat strength reads its attack word
				terms.append(f"status roll target stat: original strength_byte {d2}, remake strength {r_target}")
			elif r_target != d2:
				terms.append(self.stat_term(T, o_target, r_target, "status roll defense stat") if o_target in self.UNMOD else "status roll defense stat: data")
			if r_user != d1:
				o_user = "mental" if source == "technique" else romdata.STAT_NAMES.get(row["stat"])
				terms.append(self.stat_term(A, o_user, r_user, f"status roll user stat ({u_name})") if o_user in self.UNMOD and u_name != "user_power"
					else f"status roll user stat: original {o_user} {d1}, remake {u_name} {r_user}")
			if factor != r_factor:
				terms.append(f"status roll factor: original {factor} (element {PROPERTIES[row['element'] - 1] if row['element'] else None}), remake {r_factor}")
			if eff and eff.get("threshold") != row["power"]:
				terms.append(f"threshold: data ({row['power']} vs {eff.get('threshold')})")
			terms = [x for x in terms if x]
			self.add(f"status roll inputs ({source})", not [x for x in terms if "not compared" not in x and "pre-level-up" not in x], **ctx, status=status, landed=got,
				ram={"user": d1, "target": d2, "factor": factor, "threshold": row["power"]},
				remake={"user": r_user, "target": r_target, "factor": r_factor, "threshold": (eff or {}).get("threshold")},
				p_original=round(1 - pf, 3), p_remake=round(rp, 3), term=", ".join(terms))

	def death_event(self, ctx, A, T, source, row, conv, post):
		"""AbilityEffect_Death through Battle_ProcessEffect: (rand 0-63 + user stat - target stat) * the target's property
		for the row's element must be above the power byte. The remake: instant_defeat, the user's mental (or attack_stat)
		against the target's mental, factor affinity * 4 / divisor, on vulnerable targets only."""
		a, t = A["blk"], T["blk"]
		if t["hp"] <= 0 or t["status"] & 0x44 or post is None:
			return
		d1 = a["mental"] if source == "technique" else stat_of(a, row["stat"])
		d2 = stat_of(t, row["resist"])
		factor = t["raw"][0x2E + 2 * row["element"]] if row["element"] else 0
		pf, _, _ = chance_outcomes(d1, d2, factor, row["power"], 0x7FFF)
		got = post["hp"] <= 0 or bool(post["status"] & 0x44)
		eff = next((e for e in (conv or {}).get("effects", []) if e["type"] == "instant_defeat"), None)
		r_user, stat, r_target, t_name, r_factor, always = self.remake_roll(A, T, conv, eff)
		if T["side"] == "enemy":
			vulnerable = self.data.enemies.get(T["name"], {}).get("vulnerable", False)
		elif T.get("vehicle"):
			vulnerable = False
		else:
			ch = self.data.characters.get(T["name"], {})
			vulnerable = ch.get("vulnerable", False) or ch.get("kind", "living") in self.data.rules.get("instant_defeat_kinds", [])
		aff = T["remake"].get("affinities", {}).get(eff.get("element")) if eff and eff.get("element") else None
		if always:
			rp = 1.0 if eff and vulnerable else 0.0
		else:
			rp = 0.0 if not eff or not vulnerable or (aff is not None and aff <= 0) else sum(
				1 for roll in range(64) if (roll + r_user - r_target) * r_factor > eff.get("threshold", 0)) / 64
		self.rate(f"instant defeat lands ({ctx.get('ability')})", got, 1 - pf, rp)
		terms = []
		user_name = "mental" if source == "technique" else romdata.STAT_NAMES.get(row["stat"])
		if eff is None:
			terms.append("no instant_defeat in the conversion: data")
		elif factor == 0 and (rp == 0.0):
			pass        # neither side can land it
		else:
			if always != (not row["resist"]):
				terms.append(f"always lands: original {not row['resist']}, remake {always}")
			if not always and r_user != d1:
				stale = self.stat_term(A, user_name, r_user, "roll stat") if A["fresh"] is not None and user_name in self.UNMOD else None
				terms.append(stale if stale and "pre-level-up" in stale else f"user stat: original {user_name} {d1}, remake {stat} {r_user}")
			if not always and r_target != d2:
				terms.append(f"target stat: original {romdata.STAT_NAMES.get(row['resist'])} {d2}, remake {t_name} {r_target}")
			if not always and r_factor != factor:
				terms.append(f"factor: original {factor}, remake {r_factor}")
			if not always and eff.get("threshold") != row["power"]:
				terms.append(f"threshold: data ({row['power']} vs {eff.get('threshold')})")
			if not vulnerable and factor:
				terms.append("vulnerable: data (the original can fell it, property %d)" % factor)
		self.add(f"instant defeat ({source})", not terms, **ctx, landed=got, ram={"user": d1, "target": d2, "factor": factor,
			"threshold": row["power"]}, remake={"user": r_user, "target": r_target, "factor": r_factor, "vulnerable": vulnerable},
			p_original=round(1 - pf, 3), p_remake=round(rp, 3), term=", ".join(terms))

	def status_resist(self, F, status):
		if F["side"] == "enemy":
			e = self.data.enemies.get(F["name"], {})
		else:
			e = self.data.characters.get(F["name"], {})
		return e.get("status_resist", {}).get(status, 0)

	def item_event(self, ctx, A, T, item_index, flag, value, post):
		item = self.rom.items.get(item_index)
		iid = self.rom.item_ids.get(item_index)
		if not item:
			return
		ctx = dict(ctx, ability=iid)
		conv = self.data.items.get(iid)
		effs = (conv or {}).get("effects", [])
		if item["effect"] == 0x12 and value > 0 and post:
			capped = post["hp"] == (post["raw"][2] << 8 | post["raw"][3])
			spreads = [s for s in range(8, 121) if rom_heal(item["power"], item["hit_chance"], s) == value
				or capped and rom_heal(item["power"], item["hit_chance"], s) > value]
			eff = next((e for e in effs if e["type"] == "heal"), None)
			mean_rom = sum(p * rom_heal(item["power"], item["hit_chance"], s) for s, p in SPREAD_P.items())
			lo = rom_heal(item["power"], item["hit_chance"], 8)
			hi = rom_heal(item["power"], item["hit_chance"], 120)
			# with stat_value the core heals healAmount(stat_value, power, spread): power is the stat, stat_value the bonus
			if eff is not None and "stat_value" in eff:
				rem = sorted({min(value, remake_heal(eff["stat_value"], eff["power"], s)) if capped else
					remake_heal(eff["stat_value"], eff["power"], s) for s in spreads})
				remake = {"stat": eff["power"], "value": eff["stat_value"]}
			else:
				rem = [eff["power"]] if eff else []
				remake = {"flat": eff and eff["power"]}
			ok = bool(spreads) and rem == [value]
			term = ""
			if not spreads:
				term = "harness: no spread gives the observed heal"
			elif not ok and "flat" in remake:
				term = f"item heal: the original rolls {lo}-{hi} (mean {mean_rom:.1f}), the remake heals a flat {eff and eff['power']}"
			elif not ok:
				term = f"item heal: data (power/stat_value {remake['stat']}/{remake['value']}, the ROM's {item['power']}/{item['hit_chance']})"
			self.add("item heal", ok, **ctx, observed=value, ram={"power": item["power"], "value": item["hit_chance"]},
				remake=remake, remake_at_spreads=rem, mean_rom=round(mean_rom, 2), range_rom=(lo, hi), term=term)
		elif item["effect"] == 0x01 and flag != 0xFF:
			t = T["blk"]
			factor = t["raw"][0x2E + 2 * item["element"]] if item["element"] else 0
			ram_in = {"attack": item["power"], "defense": stat_of(t, item["resist"]), "factor": factor, "bonus": item["hit_chance"]}
			eff = next((e for e in effs if e["type"] in ("physical_damage", "elemental_damage")), None)
			if eff is None:
				self.add("item damage", False, **ctx, observed=value, ram=ram_in, term="no damage effect in the conversion: data")
				return
			r_def = T["remake"].get("defense" if eff["type"] == "physical_damage" else "magic_defense", 0)
			rem_in = {"attack": eff.get("power", 0), "defense": r_def, "affinity": self.affinity(T, eff.get("element"), False),
				"bonus": eff.get("stat_value", 0)}
			self.damage_event("item damage", ctx, A, T, ram_in, rem_in, value, {}, stats=(None, None))
			ev = self.events[-1]
			if "stat_value" not in eff and (ram_in["attack"] != rem_in["attack"] or ram_in["bonus"]):
				rest = [x for x in ev.get("term", "").split(", ") if x and not x.startswith("bonus") and not x.startswith("attack")]
				ev["term"] = ", ".join(rest + [f"item damage: the original attacks with the power byte {ram_in['attack']} plus twice "
					f"the value byte {ram_in['bonus']} (means {ev.get('mean_rom')} vs {ev.get('mean_remake')}); the remake's flat "
					"item power spreads the whole sum"])

	def tp_check(self, b, rec, A, tech, post, t):
		slot = rec["actor"] - 1
		if slot not in post:
			return
		before = self.last_tp.get((b["scenario"], b["start"]["battle"], slot))
		if before is None:
			return
		spent = before - post[slot]["tp"]
		aid = self.rom.tech_ids.get(tech)
		conv = self.data.abilities.get(aid, {})
		ok = spent == conv.get("cost")
		self.add("technique cost", ok, scenario=b["scenario"], battle=b["start"]["battle"], actor=A["name"], ability=aid,
			observed=spent, rom_row=self.rom.techs[tech]["cost"], remake=conv.get("cost"), term="" if ok else "cost: data")

	# --- output --------------------------------------------------------------
	def write(self):
		self.out.mkdir(parents=True, exist_ok=True)
		with (self.out / "events.jsonl").open("w") as f:
			for e in self.events:
				f.write(json.dumps(e, default=str) + "\n")
		rates = {}
		for k, r in sorted(self.rates.items()):
			sd = math.sqrt(r["var"]) if r["var"] else 0
			z = (r["observed"] - r["rom"]) / sd if sd else 0.0
			rates[k] = {"n": r["n"], "observed": r["observed"], "expected_original": round(r["rom"], 2),
				"expected_remake": round(r["remake"], 2), "z_original": round(z, 2)}
		summary = {"counts": {f"{k[0]}|{k[1]}" if isinstance(k, tuple) else k: v for k, v in sorted(self.stats.items(), key=str)},
			"rates": rates}
		(self.out / "summary.json").write_text(json.dumps(summary, indent="\t") + "\n")
		groups = defaultdict(list)
		for e in self.events:
			if not e["ok"]:
				e["category"] = classify(e.get("term", ""))
				groups[(e["category"], e["check"], e.get("term", ""))].append(e)
		by_cat = Counter(k[0] for k, v in groups.items() for _ in v)
		summary["mismatch_categories"] = dict(by_cat)
		(self.out / "summary.json").write_text(json.dumps(summary, indent="\t") + "\n")
		lines = ["| Category | Check | Count | Term at fault | Example |", "| --- | --- | --- | --- | --- |"]
		for (cat, check, term), evs in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1], -len(kv[1]))):
			ex = evs[0]
			keys = ("actor", "target", "ability", "character", "enemy", "level", "observed", "ram", "remake", "diff", "original")
			example = "; ".join(f"{k}={json.dumps(ex[k], default=str)}" for k in keys if k in ex)
			lines.append(f"| {cat} | {check} | {len(evs)} | {term or '?'} | {example.replace('|', '/')} |")
		(self.out / "mismatches.md").write_text("\n".join(lines) + "\n")
		return summary


def main():
	ap = argparse.ArgumentParser()
	ap.add_argument("--logs", default=str(ROOT / "source-material/import/verify/logs"))
	ap.add_argument("--data", default=str(ROOT / "source-material/import/core"))
	ap.add_argument("--rom", default=str(ROOT / "source-material/import/rom/psiv-usa.bin"))
	ap.add_argument("--probe", default=str(ROOT / "source-material/import/verify/remake_probe"))
	ap.add_argument("--out", default=str(ROOT / "source-material/import/verify"))
	args = ap.parse_args()
	# the converted data changes while converters are worked on: analyze a copy, kept beside the results
	snap = Path(args.out) / "core_snapshot"
	if Path(args.data).resolve() != snap.resolve():
		shutil.rmtree(snap, ignore_errors=True)
		shutil.copytree(args.data, snap)
		args.data = str(snap)
	an = Analysis(args)
	an.static_checks()
	for path in sorted(Path(args.logs).glob("*.jsonl")):
		for b in an.battles(path):
			an.analyze_battle(b)
	summary = an.write()
	for k, v in summary["counts"].items():
		print(f"{k}: {v}")
	for k, v in summary["rates"].items():
		print(f"{k}: {v}")


if __name__ == "__main__":
	main()
