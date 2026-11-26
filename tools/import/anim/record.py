"""Record the original's battle animations: one frame sequence per ability, attack, enemy action and battle event.

    ~/tools/venv/bin/python -I tools/import/anim/record.py [--only PREFIX[,PREFIX]] [--list] [--force] [--tag T]

Sequences go to source-material/import/anim/frames/CATEGORY/NAME/ (a PNG per frame, strip.png, trace.json.gz,
meta.json); pictures of every battle object seen go to source-material/import/anim/sheets/frames/. A sequence
that already has a complete meta.json is skipped unless --force.

Categories:

    tech, skill, item   every technique, skill and item id as a battle command, cast by a member who learns it
    attack              each member with each weapon kind it can hold (one hand, both hands)
    combo               each combination, by the members who know its parts
    enemy               each enemy: its attack, every skill in its ability slots or its AI's overrides, and the enemy felled
    reaction            each member hit, felled and defending
    system              encounter (normal, surprise, ambush, event battle), flee, victory, level up, defeat
    vehicle             each vehicle's attack and skills
"""
import argparse
import json
import sys
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import psiv  # noqa: E402
from battle import Battle  # noqa: E402
from rec import OUT, ROOT  # noqa: E402

CORE = ROOT / "source-material/import/core"
C = {name: i for i, name in enumerate(psiv.CHARS)}
# Three parties cover every member; a sequence takes the first one holding its actor.
PARTIES = [[C["chaz"], C["alys"], C["hahn"], C["rune"], C["gryz"]],
	[C["rika"], C["demi"], C["wren"], C["raja"], C["kyra"]],
	[C["seth"], C["chaz"], C["rune"], C["rika"], C["wren"]]]
# Three Monster Flies on Motavia grass (formation bank 0, index 1): the dummy for the party's actions.
DUMMY = bytes.fromhex("1000088003070001090114011fff1000")
ONE_FLY = bytes.fromhex("10000880010100011" + "4ff000000000000")
CMD_ATTACK, CMD_TECH, CMD_SKILL, CMD_ITEM, CMD_DEFEND, CMD_VEHICLE_ATTACK, CMD_VEHICLE_SKILL = 1, 2, 3, 4, 5, 6, 7
# Revivals need a fallen target: its status byte (4 dead, $40 a broken android) and 0 HP, set at the command menu.
REVIVALS = {"Rever": (4, None), "Regen": (0x40, "demi"), "MoonDew": (4, None), "SolDew": (4, None)}
FIELD_ONLY = {"Ryuka", "Hinas"}   # the battle menu never offers them; as a forced command the member waits forever
# Enemies no formation holds (later forms): the formation of a relative, with the id replaced.
STAND_INS = {0x24: 0x25, 0x32: 0x2C, 0x86: 0x85, 0x87: 0x85, 0x8C: 0x8B}
# Black Hole (Gra with Negatis) freezes the game in its set-up when its two commands are written in; not recorded.
SKIP_COMBOS = {"combo_black_hole"}


def core(name):
	return json.loads((CORE / f"{name}.json").read_text())


class Catalog:
	def __init__(self, rom):
		self.rom = rom
		self.techs, self.skills, self.items = psiv.ids("TechID"), psiv.ids("SkillID"), psiv.ids("ItemID")
		self.enemy_skills, self.enemies = psiv.ids("EnemySkillID"), psiv.ids("EnemyID")
		self.party = core("party")
		self.learners = {}
		for c in self.party["characters"]:
			known = list(c.get("abilities", [])) + [x["ability"] if isinstance(x, dict) else x for x in c.get("learns", [])]
			known += list(c.get("teachable", []))
			for a in known:
				self.learners.setdefault(psiv.norm(a), []).append(C[c["id"]])
		self.by_norm = {}
		for i, n in self.techs.items():
			self.by_norm[psiv.norm(n)] = (CMD_TECH, i, psiv.TECH_DATA)
		for i, n in self.skills.items():
			self.by_norm.setdefault(psiv.norm(n), (CMD_SKILL, i, psiv.SKILL_DATA))

	def caster(self, name, default):
		who = self.learners.get(psiv.norm(name))
		return who[0] if who else default

	def party_for(self, char):
		return next(p for p in PARTIES if char in p)

	def target(self, table, row, index, party, actor_slot):
		kind = psiv.target_kind(self.rom, table, row, index)
		if kind == "enemy":
			return 7
		if kind == "ally":
			return 1 + (actor_slot + 1) % len(party)
		return 0

	def item_type(self, item):
		"""Battle_GetItemType: 1 one hand, 2 one hand on every enemy, 3 two hands, 4 two hands on every enemy,
		above 4 not a weapon."""
		return self.rom[psiv.ITEM_DATA + 22 * (item - 1) + 0xA]

	def formation_for(self, enemy):
		"""(formation bytes or None, event index or None, the enemy's slot)."""
		real = STAND_INS.get(enemy, enemy)
		# a formation serves when the enemy stands in it from the start (bit of its slot in byte 5)
		forms = []
		for f in psiv.formations(self.rom):
			here = [e if f[2][5] >> k & 1 else None for k, e in enumerate(f[3])]
			if real in here:
				forms.append((f[0], f[1], f[2], here))
		events = [f for f in forms if f[0] == 4 and f[1] != 10]
		if events and enemy == real:
			f = min(events, key=lambda f: len(f[3]))
			return None, f[1], f[3].index(real)
		randoms = [f for f in forms if f[0] < 4]
		if events:
			f = min(events, key=lambda f: len(f[3]))
		elif randoms:
			f = min(randoms, key=lambda f: (len(f[3]), f[3].index(real)))
		else:
			# only in an event battle that is not played as one (the Carnivorous Trees): its formation, as bytes
			f = forms[0]
		body = bytearray(f[2])
		slot = f[3].index(real)
		if enemy != real:
			body[7 + 2 * slot] = enemy
		return bytes(body), None, slot

	# --- the party's commands ------------------------------------------
	def abilities(self):
		out = []
		for i, name in sorted(self.techs.items()):
			if name in FIELD_ONLY:
				continue
			char = self.caster(name, C["rune"])
			party = self.party_for(char)
			slot = party.index(char)
			out.append({"name": f"tech/{i:02X}_{name.lower()}", "kind": "tech", "rom_id": i, "ability": name,
				"party": party, "actions": [{"actor": slot + 1, "cmd": CMD_TECH, "id": i,
					"target": self.target(psiv.TECH_DATA, 8, i, party, slot)}]})
		for i, name in sorted(self.skills.items()):
			char = self.caster(name, C["chaz"])
			party = self.party_for(char)
			slot = party.index(char)
			out.append({"name": f"skill/{i:02X}_{name.lower()}", "kind": "skill", "rom_id": i, "ability": name,
				"party": party, "skills": {char: [i]}, "actions": [{"actor": slot + 1, "cmd": CMD_SKILL, "id": i,
					"target": self.target(psiv.SKILL_DATA, 8, i, party, slot)}]})
		for seq in out:
			self.revival(seq)
		for i, name in sorted(self.items.items()):
			if name.startswith("Nothing"):
				continue
			party = PARTIES[0]
			out.append({"name": f"item/{i:02X}_{name.lower()}", "kind": "item", "rom_id": i, "ability": name,
				"party": party, "inventory": [i], "limit": 700, "actions": [{"actor": 1, "cmd": CMD_ITEM, "id": i,
					"target": self.target(psiv.ITEM_DATA, 22, i, party, 0)}]})
		for seq in out:
			if seq["kind"] == "item":
				self.revival(seq)
		return out

	@staticmethod
	def revival(seq):
		if seq.get("ability") in REVIVALS and "member_status" not in seq:
			status, who = REVIVALS[seq["ability"]]
			a = seq["actions"][0]
			if who and C[who] in seq["party"]:
				a["target"] = seq["party"].index(C[who]) + 1
			char = seq["party"][a["target"] - 1]
			seq["member_status"], seq["member_hp"] = {char: status}, {char: 0}

	def attacks(self):
		out = []
		wid = {psiv.norm(k): v for k, v in psiv.weapon_ids().items()}
		item_by_norm = {psiv.norm(n): i for i, n in self.items.items()}
		categories = {}
		for e in core("equipment")["equipment"]:
			if e.get("slot") == "weapon" and psiv.norm(e["id"]) in item_by_norm and psiv.norm(e["id"]) in wid:
				categories.setdefault(e["category"], []).append(item_by_norm[psiv.norm(e["id"])])
		for char_name, char in C.items():
			seen = set()
			for cat, items in categories.items():
				if char_name not in cat.split("_"):
					continue
				for item in items:
					w = wid[psiv.norm(self.items[item])]
					kind = self.item_type(item)
					if (w, kind) in seen:
						continue
					seen.add((w, kind))
					party = self.party_for(char)
					slot = party.index(char)
					hands = [("both", (item, item))] if kind in (3, 4) else [("one", (item, 0)), ("two", (item, item))]
					for label, equip in hands:
						out.append({"name": f"attack/{char_name}_w{w:02X}_{self.items[item].lower()}_{label}",
							"kind": "attack", "rom_id": item, "ability": self.items[item], "weapon_index": w,
							"item_type": kind, "party": party, "equip": {char: equip},
							"actions": [{"actor": slot + 1, "cmd": CMD_ATTACK, "id": 0,
								"target": 0xFFFF if kind in (2, 4) else 7}]})
		return out

	def combos(self):
		out, seen = [], set()
		for combo in core("combos")["combos"]:
			if combo["result"] in seen or combo["result"] in SKIP_COMBOS:
				continue
			parts = [self.by_norm.get(psiv.norm(a)) for a in combo["abilities"]]
			if None in parts:
				continue
			party, skills = [], {}
			for (cmd, i, table), a in zip(parts, combo["abilities"]):
				who = [c for c in self.learners.get(psiv.norm(a), []) + list(range(11)) if c not in party]
				party.append(who[0])
				if cmd == CMD_SKILL:
					skills[who[0]] = [i]
			seen.add(combo["result"])
			actions = [{"actor": n + 1, "cmd": cmd, "id": i, "target": self.target(table, 8, i, party, n)}
				for n, (cmd, i, table) in enumerate(parts)]
			party += [c for c in range(11) if c not in party][:5 - len(party)]
			out.append({"name": f"combo/{combo['result'].replace('combo_', '')}", "kind": "combo",
				"ability": combo["result"], "parts": combo["abilities"], "party": party, "skills": skills,
				"actions": actions, "limit": 2400})
		return out

	def reactions(self):
		out = []
		for char_name, char in C.items():
			party = self.party_for(char)
			slot = party.index(char)
			hit = [{"actor": 7, "ability": 0, "target": slot + 1}]
			out.append({"name": f"reaction/{char_name}_hit", "kind": "reaction", "party": party, "actions": hit})
			out.append({"name": f"reaction/{char_name}_felled", "kind": "reaction", "party": party, "actions": hit,
				"member_hp": {char: 1}})
			out.append({"name": f"reaction/{char_name}_defend", "kind": "reaction", "party": party,
				"actions": [{"actor": slot + 1, "cmd": CMD_DEFEND, "id": 0, "target": 0}] + hit})
		return out

	def vehicles(self):
		out = []
		for v, name in ((1, "land_rover"), (2, "ice_digger"), (3, "hydrofoil")):
			out.append({"name": f"vehicle/{name}_attack", "kind": "vehicle", "vehicle": v, "party": PARTIES[0],
				# loc_684A writes Vehicle_Index's low byte as the attack's id: loc_B15C loads each vehicle's own object.
				"actions": [{"actor": 1, "cmd": CMD_VEHICLE_ATTACK, "id": v, "target": 7}]})
			for i, sk in sorted(psiv.ids("VehicleSkillID").items()):
				if sk.startswith("Nothing"):
					continue
				out.append({"name": f"vehicle/{name}_skill_{i:02X}_{sk.lower()}", "kind": "vehicle", "vehicle": v,
					"rom_id": i, "ability": sk, "party": PARTIES[0],
					"actions": [{"actor": 1, "cmd": CMD_VEHICLE_SKILL, "id": i, "target": 7}]})
		return out

	def sequences(self):
		return self.abilities() + self.attacks() + self.combos() + self.reactions() + self.vehicles()


def run(b: Battle, seq, force=False):
	d = OUT / "frames" / seq["name"]
	meta = d / "meta.json"
	if meta.exists() and not force and json.loads(meta.read_text()).get("complete"):
		return "kept"
	b.start(seq["party"], formation=seq.get("formation", None if "event" in seq else DUMMY), event=seq.get("event"),
		equip=seq.get("equip"), skills=seq.get("skills"), priority=seq.get("priority", 0),
		vehicle=seq.get("vehicle", 0))
	for k, item in enumerate(seq.get("inventory", [])):
		b.setup(f"inventory slot {k}", psiv.INVENTORY + k, item)
	hp = seq.get("enemy_hp", {i: 9999 for i in range(4) if b.rec.r16(psiv.FIGHTERS + 0x40 * (5 + i))})
	info = {k: seq[k] for k in ("kind", "rom_id", "ability", "note", "weapon_index", "item_type", "parts", "enemy",
		"enemy_name", "vehicle") if k in seq}
	for char, status in seq.get("member_status", {}).items():
		b.setup(f"{psiv.CHARS[char]} status", psiv.CHAR_STATS + 0x80 * char + 0x16, status)
	frames = b.act(seq["name"], seq["actions"], meta=info, enemy_hp=hp, member_hp=seq.get("member_hp"),
		limit=seq.get("limit", 1500), tail=seq.get("tail", 10))
	return f"{len(frames)} frames"


def override_skills(cat: Catalog, enemy):
	"""The enemy skill ids of the converted enemy's `overrides` (its AI's conditional abilities), from core/enemies.json."""
	enemies = core("enemies")["enemies"]
	if enemy >= len(enemies):
		return []
	names = sorted(((psiv.norm(n), i) for i, n in cat.enemy_skills.items()), key=lambda x: -len(x[0]))
	out = []
	for o in enemies[enemy].get("overrides", []):
		body = psiv.norm(o.get("ability", "").removeprefix("enemy_"))
		hit = next((i for nn, i in names if body and body.startswith(nn)), None)
		if hit is not None and hit not in out:
			out.append(hit)
	return out


def enemy_sequences(b: Battle, cat: Catalog, only):
	"""Each enemy's attack, each skill in its ability slots, and the enemy felled by a member's attack."""
	party = PARTIES[2]
	for e, name in sorted(cat.enemies.items()):
		base = f"enemy/{e:02X}_{name.lower()}"
		if only and not any(base.startswith(p) or p.startswith(base) for p in only):
			continue
		try:
			formation, event, slot = cat.formation_for(e)
			b.start(party, formation=formation, event=event)
			st = psiv.ENEMY_STATS + 0x80 * slot
			if b.rec.r16(st + 0x68) != e:
				print(f"{base}: slot {slot} holds enemy {b.rec.r16(st + 0x68):02X}", flush=True)
				continue
			# 0 in a slot is the enemy's own attack; an enemy without one (a caster) is not made to attack
			slots = sorted({b.rec.r8(st + 0x58 + k) for k in range(8)})
		except Exception as ex:
			print(f"{base}: FAILED {ex!r}", flush=True)
			continue
		common = {"party": party, "enemy": e, "enemy_name": name, "kind": "enemy"}
		if formation is None:
			common["event"] = event
		else:
			common["formation"] = formation
		# An ability only the enemy's AI turns to (a counter: Sa-Lews's LEGEON when hit) is recorded as one in a slot.
		for a in override_skills(cat, e):
			if a not in slots:
				slots.append(a)
		seqs = []
		for a in slots:
			label = "attack" if a == 0 else f"skill_{a:02X}_{cat.enemy_skills.get(a, 'unknown').lower()}"
			seqs.append(dict(common, name=f"{base}/{label}", rom_id=a, ability=cat.enemy_skills.get(a, "Attack"),
				enemy_hp={}, actions=[{"actor": 6 + slot, "ability": a, "target": 2}]))
		seqs.append(dict(common, name=f"{base}/felled", enemy_hp={slot: 1}, tail=90,
			actions=[{"actor": 2, "cmd": CMD_ATTACK, "id": 0, "target": 6 + slot}]))
		for s in seqs:
			if only and not any(s["name"].startswith(p) for p in only):
				continue
			yield s


def system_sequences(b: Battle, cat: Catalog, only, force):
	"""Encounters, flight, victory, level up and defeat: each drives the game with its own inputs."""
	r = b.rec
	party = PARTIES[0]
	tap = lambda t: "C" if t % 20 < 4 else ""

	def want(name):
		if only and not any(name.startswith(p) for p in only):
			return False
		meta = OUT / "frames" / name / "meta.json"
		return force or not (meta.exists() and json.loads(meta.read_text()).get("complete"))

	for name, kw in (("system/encounter_normal", {"priority": 0}), ("system/encounter_surprise", {"priority": 1}),
			("system/encounter_ambush", {"priority": 0xFF}), ("system/encounter_event_igglanova", {"event": 0}),
			("system/encounter_event_zio", {"event": 6}), ("system/encounter_event_dark_force", {"event": 9})):
		if want(name):
			try:
				b.start(party, formation=None if "event" in kw else DUMMY, record=name, **kw)
				yield name, "recorded"
			except Exception as ex:
				yield name, f"FAILED {ex!r}"
	left_battle = lambda: r.r16(psiv.GAME_MODE) == 0x0C and r.r16(psiv.FIELD_ROUTINE) != 0x14
	if want("system/flee"):
		b.start(party, formation=DUMMY)
		# RUN is the third entry of the main menu
		keys = lambda t: ("D" if t in (0, 1, 2, 3, 20, 21, 22, 23) else "C" if 40 <= t < 44 else tap(t) if t > 80 else "")
		b.record("system/flee", left_battle, limit=1500, tail=40, keys=keys, meta={"kind": "flee"})
		yield "system/flee", "recorded"
	if want("system/flee_refused"):
		b.start(party, event=0)
		keys = lambda t: ("D" if t in (0, 1, 2, 3, 20, 21, 22, 23) else "C" if 40 <= t < 44 else "")
		t0 = r.frames
		b.record("system/flee_refused", lambda: r.frames - t0 >= 240, limit=260, keys=keys, meta={"kind": "flee_refused"})
		yield "system/flee_refused", "recorded"
	for name, exp in (("system/victory", False), ("system/victory_level_up", True)):
		if not want(name):
			continue
		b.start(party, formation=ONE_FLY)
		if exp:
			for c in party:
				st = psiv.CHAR_STATS + 0x80 * c
				level = r.r16(st + 0x08)
				join = r.rom[0x4074 + 6 * c] << 8 | r.rom[0x4074 + 6 * c + 1]
				table = int.from_bytes(r.rom[0x4074 + 6 * c + 2:0x4074 + 6 * c + 6], "big")
				if level + 1 > join:
					row = table + 22 * (level + 1 - join - 1)
					b.setup(f"{psiv.CHARS[c]} experience one short of level {level + 1}", st + 0x0A,
						int.from_bytes(r.rom[row:row + 4], "big") - 1, 4)
		b.act(name, [{"actor": 1, "cmd": CMD_ATTACK, "id": 0, "target": 6}], enemy_hp={0: 1}, until=left_battle,
			keys=lambda t: tap(t) if t > 150 else "", limit=4000, tail=60, meta={"kind": "victory"})
		yield name, "recorded"
	if want("system/defeat"):
		b.start([C["chaz"]], formation=ONE_FLY)
		b.act("system/defeat", [{"actor": 6, "ability": 0, "target": 1}], member_hp={C["chaz"]: 1},
			until=lambda: r.r16(psiv.GAME_MODE) not in (0x14,), keys=lambda t: tap(t) if t > 240 else "",
			limit=1500, tail=120, meta={"kind": "defeat"})
		yield "system/defeat", "recorded"


def main():
	ap = argparse.ArgumentParser()
	ap.add_argument("--only", default="")
	ap.add_argument("--list", action="store_true")
	ap.add_argument("--force", action="store_true")
	ap.add_argument("--tag", default="main", help="names this process's sheet index; give each parallel run its own")
	args = ap.parse_args()
	b = Battle(tag=args.tag)
	cat = Catalog(b.rec.rom)
	only = [p for p in args.only.split(",") if p]
	pick = lambda name: not only or any(name.startswith(p) for p in only)
	seqs = [s for s in cat.sequences() if pick(s["name"])]
	if args.list:
		for s in seqs:
			print(s["name"], s["party"], s["actions"])
		return

	def go(s):
		try:
			res = run(b, s, args.force)
		except Exception as e:  # one broken sequence must not stop the batch; it is reported
			res = f"FAILED {e!r}"
			traceback.print_exc()
		print(f"{s['name']}: {res}", flush=True)

	for s in seqs:
		go(s)
	if not only or any(p.startswith("enemy") for p in only):
		for s in enemy_sequences(b, cat, only):
			go(s)
	if not only or any(p.startswith("system") for p in only):
		for name, res in system_sequences(b, cat, only, args.force):
			print(f"{name}: {res}", flush=True)
	b.sheets.save()


if __name__ == "__main__":
	main()
