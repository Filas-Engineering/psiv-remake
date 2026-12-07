"""Compare the logged event battles of finalboss.py with what the remake computes from the converted data.

    ~/tools/venv/bin/python -I tools/import/verify/finalfight.py [--logs DIR] [--data DIR] [--out FILE]

Per battle: the outcome, the rounds, each form's rounds and the hit points it had on the turn it took the next form,
the damage the party dealt to each form. Over all battles: the actions each form took against its converted slots
and overrides, every enemy hit on a member with the original's inputs (RAM at the turn's start) against the remake's
(converted stats, the remake's member stats from remake_probe, and the remake's own Barrier and Deban amounts where
the original's were in effect), and what Canceling did to the party's raised stats.

Writes OUT (default source-material/import/verify/final/finalfight.json) and prints the tables.
"""
import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))
import romdata  # noqa: E402
from analyze import SPREAD_P, Data, Probe, rom_damage  # noqa: E402
from romdata import PROPERTIES, block, stat_of  # noqa: E402

ROOT = HERE.parents[2]
NAMES = romdata.CHARACTERS
# battle copies of the stats Barrier and Deban raise, and their unmodified copies
MDEF, MDEF_BASE, DEF, DEF_BASE = 0x2E, 0x2C, 0x2A, 0x28
RESIST_STAT = {6: "defense", 7: "magic_defense"}


def w16(b, o):
	v = b[o] << 8 | b[o + 1]
	return v - 0x10000 if v & 0x8000 else v


def unmodified(blk, code):
	"""The unmodified copy of the battle stat a row's stat code reads: the byte before a byte stat, the word before a word."""
	off = romdata.STAT_OFFSETS[code]
	b = blk["raw"]
	return b[off - 1] if off < 0x26 else (b[off - 2] << 8 | b[off - 1])


class Fight:
	def __init__(self, args):
		self.rom = romdata.Rom(args.rom)
		self.data = Data(Path(args.data))
		self.probe = Probe(args.probe, args.data)
		self.battles = []
		self.hits = []
		self.actions = defaultdict(Counter)
		self.first_actions = defaultdict(Counter)
		self.transforms = []
		self.cancels = []

	def member(self, blk, cid):
		eq = [self.rom.item_ids.get(i, "-") if i else "-" for i in blk["equipment"]]
		return self.probe.ask(f"member {NAMES[cid]} {blk['level']} {' '.join(eq)}")

	def read(self, path):
		cur = None
		for line in path.open():
			d = json.loads(line)
			k = d["kind"]
			if k == "battle_start":
				cur = {"start": d, "turns": [], "scenario": path.stem}
			elif cur is None:
				continue
			elif k == "turn":
				cur["turns"].append({"rec": d, "changes": []})
			elif k == "change" and cur["turns"]:
				cur["turns"][-1]["changes"].append(d)
			elif k == "battle_end":
				cur["end"] = d
				yield cur
				cur = None

	def remake_buffs(self, party, chars):
		"""The remake's raise for each stat a party skill or technique raises: Barrier (a skill: the caster's strength)
		and Deban (a technique: the caster's mental), keyed by the original's amount (the caster's strength byte or
		mental), so an original raise maps to the remake's raise by the same caster."""
		out = {"magic_defense": {}, "defense": {}}
		for c in party:
			if c >= 11:
				continue
			blk = block(chars[str(c)])
			rm = self.member(blk, c)
			if 53 in blk["skills"] or 38 in blk["skills"]:
				out["magic_defense"][blk["strength_byte"]] = (NAMES[c], rm["strength"])
			if 32 in blk["techs"]:
				out["defense"][blk["mental"]] = (NAMES[c], rm["mental"])
		return out

	def battle(self, b):
		start = b["start"]
		party = start["party"]
		buffs = self.remake_buffs(party, start["chars"])
		forms, rounds, last_turn = [], 0, 99
		dealt = Counter()
		prev_enemy_turn_round = None
		for t in b["turns"]:
			rec = t["rec"]
			if rec["turn"] <= last_turn:
				rounds += 1
			last_turn = rec["turn"]
			e = block(rec["enemies"][0])
			form = self.rom.enemy_ids.get(e["enemy_index"])
			if not forms or forms[-1]["form"] != form:
				forms.append({"form": form, "first_round": rounds, "turns": 0})
			actor = rec["actor"]
			post = [None] * 9
			for ch in t["changes"]:
				for i, v in enumerate(ch["values"][:9]):
					if v:
						post[i] = bytes.fromhex(v)
			if actor <= 5:
				if post[5] is not None and e["max_hp"]:
					after = w16(post[5], 0)
					after_id = None
					if after < e["hp"]:
						dealt[form] += e["hp"] - max(after, 0) if after > -10000 else 0
				continue
			# an enemy turn: fighters 6 to 9 are the enemy slots, so a hit reads the actor's own block (the Servants)
			me = block(rec["enemies"][actor - 6]) if 6 <= actor <= 9 else e
			actor_form = self.rom.enemy_ids.get(me["enemy_index"])
			fighters = bytes.fromhex(rec["fighters"])
			ability = fighters[0x40 * (actor - 1) + 0x24] << 8 | fighters[0x40 * (actor - 1) + 0x25]
			nxt = None
			idx = b["turns"].index(t)
			for t2 in b["turns"][idx + 1:]:
				nxt = block(t2["rec"]["enemies"][0])
				break
			took_form = nxt is not None and nxt["enemy_index"] != e["enemy_index"]
			forms[-1]["turns"] += 1
			if took_form:
				name = "next form"
			elif ability == 0 and forms[-1]["turns"] == 1 and len(forms) == 1 and b["end"].get("priority", 0) & 0x80:
				# EnemyInit sets $EE87: Battle_Priority $FF, the enemies' round first, the boss's opening does nothing
				name = "opening (no action)"
			elif ability == 0:
				name = "attack"
			else:
				name = self.rom.enemy_skill_ids.get(ability, str(ability))
			self.actions[actor_form][name] += 1
			if forms[-1]["turns"] == 1 and name != "opening (no action)" and actor_form == form:
				self.first_actions[form][name] += 1
			half = e["max_hp"] // 2
			if took_form or (e["hp"] <= half and self.data.enemies.get(form, {}).get("next_form")):
				self.transforms.append({"scenario": b["scenario"], "battle": start["battle"], "form": form, "round": rounds,
					"hp": e["hp"], "max_hp": e["max_hp"], "half": half, "took_next_form": took_form})
			self.enemy_hits(b, t, rec, me, actor_form, ability, name, party, post, buffs)
		outcome = "victory" if b["end"]["field"] else b["end"]["outcome"]
		lost = all(block(h)["hp"] <= 0 or block(h)["status"] & 0x44 for h in b["end"]["chars_last_frame"].values())
		self.battles.append({"scenario": b["scenario"], "battle": start["battle"], "outcome": "defeat" if lost else outcome,
			"rounds": rounds, "forms": forms, "damage_dealt": dict(dealt),
			"last_form_hp": block(b["end"]["enemies_last_frame"][0])["hp"]})

	def enemy_hits(self, b, t, rec, e, form, ability, name, party, post, buffs):
		before = {}
		for i, c in enumerate(party):
			if c < 11:
				before[i] = block(rec["chars"][str(c)])
		if name == "enemy_canceling":
			for i, blk in before.items():
				if post[i] is None:
					continue
				raw = post[i]
				# the change line's bytes start at $0E
				self.cancels.append({"member": NAMES[party[i]], "mdef": (blk["magic_defense"], w16(raw, MDEF - 0x0E)),
					"mdef_base": blk["mdfs"], "def": (blk["defense"], w16(raw, DEF - 0x0E)), "def_base": blk["dfs"]})
			return
		if ability == 0 or name in ("next form", "opening (no action)"):
			row = None
		else:
			row = self.rom.enemy_skills.get(ability)
			if not row or row["effect"] != 1:
				return
		conv_enemy = self.data.enemies.get(form, {})
		for i, blk in before.items():
			if post[i] is None:
				continue
			after = w16(post[i], 0)
			if after >= blk["hp"] or blk["hp"] <= 0:
				continue
			value = blk["hp"] - after if after > 0 else None
			if value is None:
				continue
			cid = party[i]
			rm = self.member(blk, cid)
			if row is None:
				if name != "attack":
					continue
				# the basic attack: the attack word against defense, the target's physical property; no critical here
				ram = {"attack": e["attack"], "defense": blk["defense"], "factor": blk["props"][0], "bonus": 0}
				stats = conv_enemy["stats"]
				conv_attack = stats.get("attack", stats["strength"]) + e["attack"] - e["atk"]
				stat_name, element = "defense", conv_enemy.get("attack_element")
				elem_index = PROPERTIES.index(element) if element in PROPERTIES else 0
				ram["factor"] = blk["props"][elem_index]
				bonus = 0
			else:
				attack = stat_of(e, row["stat"]) if row["stat"] else 0
				defense = stat_of(blk, row["resist"]) if row["resist"] else 0
				element = PROPERTIES[row["element"] - 1] if 1 <= row["element"] <= 14 else None
				factor = blk["props"][row["element"] - 1] if element else 2
				ram = {"attack": attack, "defense": defense, "factor": factor, "bonus": row["power"]}
				base = self.rom.enemy_skill_ids[ability]
				conv = next((self.data.abilities[a] for a in conv_enemy.get("abilities", []) if a == base or a.startswith(base + "_")), None)
				if conv is None:
					continue
				eff = next(x for x in conv["effects"] if x["type"] in ("elemental_damage", "physical_damage"))
				stat = conv.get("attack_stat", "strength")
				stats = conv_enemy["stats"]
				# an enemy's attack stat is its record's attack word, else its strength
				base = stats.get("attack", stats["strength"]) if stat == "attack" else stats.get(stat, 0)
				conv_attack = base * eff.get("stat_permille", 1000) // 1000
				# the enemy's own raise (Lashiec's Reinforce, +20 on both sides): the battle copy over the unmodified one
				conv_attack += attack - unmodified(e, row["stat"]) if row["stat"] else 0
				stat_name = RESIST_STAT.get(row["resist"], "defense")
				if eff["type"] == "elemental_damage" and self.data.rules.get("magic_defense"):
					stat_name = "magic_defense"
				bonus = eff.get("power", 0)
			# the remake's defense: its member stat plus its own raise where the original's raise is in effect
			stat_off = {"magic_defense": (MDEF, MDEF_BASE), "defense": (DEF, DEF_BASE)}[stat_name]
			raised = blk["magic_defense" if stat_name == "magic_defense" else "defense"] - blk["mdfs" if stat_name == "magic_defense" else "dfs"]
			remake_raise, raise_note = 0, None
			if raised > 0:
				caster = buffs[stat_name].get(raised)
				if caster:
					remake_raise, raise_note = caster[1], f"{caster[0]} +{raised} (remake +{caster[1]})"
				else:
					remake_raise, raise_note = raised, f"+{raised} (caster unknown, same in the remake)"
			rem_defense = rm[stat_name] + remake_raise
			affinity = rm["affinities"].get(element, self.data.neutral) if element else self.data.neutral
			spreads = [s for s in range(8, 121) if rom_damage(ram["attack"], ram["defense"], ram["factor"], ram["bonus"], s) == value]
			D = self.data
			mean_rom = sum(p * rom_damage(ram["attack"], ram["defense"], ram["factor"], ram["bonus"], s) for s, p in SPREAD_P.items())
			mean_rem = sum(p * D.damage(conv_attack, rem_defense, bonus, affinity, s) for s, p in SPREAD_P.items())
			mean_rem_orig_raise = sum(p * D.damage(conv_attack, rm[stat_name] + max(raised, 0), bonus, affinity, s) for s, p in SPREAD_P.items())
			self.hits.append({"scenario": b["scenario"], "battle": b["start"]["battle"], "form": form, "action": name,
				"target": NAMES[cid], "observed": value, "spreads": (spreads[0], spreads[-1]) if spreads else None,
				"ram": ram, "remake": {"attack": conv_attack, "defense": rem_defense, "bonus": bonus, "affinity": affinity,
				"stat": stat_name}, "raise": raise_note,
				"remake_at_spreads": sorted({D.damage(conv_attack, rem_defense, bonus, affinity, s) for s in spreads}),
				"mean_original": round(mean_rom, 1), "mean_remake": round(mean_rem, 1),
				"mean_remake_with_original_raise": round(mean_rem_orig_raise, 1)})

	def report(self):
		lines = []
		lines.append("Battles:")
		for b in self.battles:
			fs = ", ".join(f"{f['form']} from round {f['first_round']} ({f['turns']} turns)" for f in b["forms"])
			dealt = sum(b["damage_dealt"].values())
			lines.append(f"  {b['scenario']} #{b['battle']}: {b['outcome']} after {b['rounds']} rounds; {fs}; party dealt {dealt}")
		outcomes = Counter((b["scenario"], b["outcome"]) for b in self.battles)
		lines.append("Outcomes: " + ", ".join(f"{k[0]} {k[1]} {v}" for k, v in sorted(outcomes.items())))
		lines.append("Form changes (the enemy turn where HP <= half or the form changed):")
		bad = [t for t in self.transforms if t["took_next_form"] != (t["hp"] <= t["half"])]
		for t in self.transforms:
			lines.append(f"  {t['form']} round {t['round']}: HP {t['hp']}/{t['max_hp']} (half {t['half']}) next form: {t['took_next_form']}")
		lines.append(f"  turns that disagree with 'next form at the form's turn once HP <= max/2': {len(bad)}")
		lines.append("Actions per form (all battles):")
		for form, c in self.actions.items():
			conv = self.data.enemies.get(form, {})
			lines.append(f"  {form}: {dict(c)}; converted slots {Counter(conv.get('slots', []))}, overrides {conv.get('overrides')}")
		lines.append("First action of each form: " + json.dumps({k: dict(v) for k, v in self.first_actions.items()}))
		lines.append("Enemy hits on members (mean damage per hit at the logged stats: original | remake with its own raises | "
			"remake with the original's raises):")
		groups = defaultdict(list)
		for h in self.hits:
			groups[(h["form"], h["action"], h["raise"] is not None)].append(h)
		for (form, action, raised), hs in sorted(groups.items()):
			n = len(hs)
			obs = sum(h["observed"] for h in hs) / n
			mo = sum(h["mean_original"] for h in hs) / n
			mr = sum(h["mean_remake"] for h in hs) / n
			mro = sum(h["mean_remake_with_original_raise"] for h in hs) / n
			ex = hs[0]
			lines.append(f"  {form} {action} ({'raised' if raised else 'no raise'}) n={n}: observed {obs:.0f}, formula mean "
				f"{mo:.0f} | {mr:.0f} | {mro:.0f}; e.g. ram {ex['ram']} remake {ex['remake']} raise {ex['raise']}")
		lines.append("Canceling: " + json.dumps(self.cancels[:10]))
		return "\n".join(lines)


def main():
	ap = argparse.ArgumentParser()
	ap.add_argument("--logs", default=str(ROOT / "source-material/import/verify/final/logs"))
	ap.add_argument("--data", default=str(ROOT / "source-material/import/core"))
	ap.add_argument("--rom", default=str(ROOT / "source-material/import/rom/psiv-usa.bin"))
	ap.add_argument("--probe", default=str(ROOT / "source-material/import/verify/remake_probe"))
	ap.add_argument("--out", default=str(ROOT / "source-material/import/verify/final/finalfight.json"))
	args = ap.parse_args()
	f = Fight(args)
	for path in sorted(Path(args.logs).glob("*.jsonl")):
		for b in f.read(path):
			f.battle(b)
	text = f.report()
	print(text)
	Path(args.out).write_text(json.dumps({"battles": f.battles, "transforms": f.transforms, "hits": f.hits,
		"actions": {k: dict(v) for k, v in f.actions.items()}, "first_actions": {k: dict(v) for k, v in f.first_actions.items()},
		"cancels": f.cancels}, indent=1))


if __name__ == "__main__":
	main()
