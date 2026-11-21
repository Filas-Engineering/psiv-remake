"""Play many battles of Phantasy Star IV (USA) on Genesis Plus GX and log every action with the RAM it read.

    ~/tools/venv/bin/python -I tools/import/verify/battlelog.py [SCENARIO ...] [--battles N] [--seed S]
        [--out source-material/import/verify/logs] [--list]

Each scenario starts from a checkpoint state of the capture recipe (tools/import/capture, run it first), applies its
setup, then walks until a random battle starts, fights it with commands drawn from its policy through the battle
menus (COMD, then ATTACK TECH SKILL ITEM DEFEND per member, or RUN), and starts again. The log is JSON lines in
OUT/SCENARIO.jsonl:

    battle_start  formation bytes ($41F0, 16), Battle_Priority, Event_Battle_Index, map, party slots, inventory,
                  money, every party member's and enemy's $80-byte stat block
    command       a command entered through the menus (slot, command, list index, target cursor)
    turn          at each turn's start: actor, target, Current_Command, the turn number, the fighter objects
                  ($4400, $40 each: ability word at +$24) and every stat block
    change        each frame where an HP, TP, status, battle stat, the damage list ($415A) or the hit flags ($4150)
                  changed: the values after the change
    battle_end    how it ended, money, inventory, experience and every party member's stat block

Setup RAM writes are the only writes, and each is named in the scenario and logged as a `setup` line. They choose
who is in the party, their experience (so the game's own level-up runs), refill hit and technique points between
battles (an inn), or which formation group the next random battle draws from (Field_Map_Index for the frames the
battle loads, then put back). None writes a stat, a damage value, a roll or the RNG.

The game mixes the VDP beam counter into its rolls (UpdateRNGSeed2), so a battle is not reproducible on a console,
but it is on this core: the same scenario, seed and battle count give the same log.
"""
import argparse
import ctypes as C
import json
import random
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
# no __pycache__ beside the capture scripts or these
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE.parent / "capture"))
from gpgx import Emu, RETRO_MEMORY_SYSTEM_RAM  # noqa: E402
import nav  # noqa: E402

ROOT = HERE.parents[2]
STATES = ROOT / "source-material/import/capture/states"

GAME_MODE, FIELD_MAP, PARTY_SLOTS, INVENTORY, MONEY = 0xEF00, 0xEC28, 0xF40A, 0xF410, 0xF438
CHAR_STATS, ENEMY_STATS, FIGHTERS = 0xF500, 0x4200, 0x4400
BATTLE_ROUTINE, BATTLE_ROUTINE_2, TOTAL_COMD = 0x4100, 0x4108, 0x4106
COMMAND_DATA, TURN, ACTOR, TARGET, CURRENT_COMMAND = 0x410A, 0x4140, 0x4142, 0x4144, 0x4146
HIT_FLAGS, HEAL_DAMAGE = 0x4150, 0x415A
MAIN_INDEX, BAR_INDEX, ENEMY_INDEX, TECH_INDEX, CHAR_INDEX, SKILL_INDEX, ITEM_INDEX = (
	0x41A0, 0x41A2, 0x41AC, 0x41AE, 0x41B8, 0x41BA, 0x41C4)
FORMATION, PRIORITY, EVENT_BATTLE, BATTLE_TYPE, DROPPED_ITEM = 0x41F0, 0xEE45, 0xECFC, 0xECEE, 0x41F3
MODE_FIELD, MODE_LOAD_BATTLE, MODE_BATTLE = 0x0C, 0x10, 0x14
BAR = {"attack": 0, "tech": 1, "skill": 2, "item": 3, "defend": 4}
# Battle_Routine_2 while the menus wait: 2 COMD MACR RUN, 5 a member's command bar, 8 the tech list, $11 the skill
# list, $17 the item list, $C an enemy target, $D an ally target.
WAIT_MAIN, WAIT_BAR, WAIT_ENEMY, WAIT_ALLY = 2, 5, 0xC, 0xD
WAIT_LISTS = {8: ("tech", TECH_INDEX), 0x11: ("skill", SKILL_INDEX), 0x17: ("item", ITEM_INDEX)}
# Aboard a vehicle: $34 ATTAC OPTIN RUN (Main_Index), $37 the vehicle's skills (the list cursor is Bar_Index). ATTAC
# enters command 6 (the vehicle's attack), a skill command 7 with the VehicleSkillData id.
WAIT_VEHICLE_MAIN, WAIT_VEHICLE_SKILLS = 0x34, 0x37
MENU_STATES = {WAIT_MAIN, WAIT_BAR, WAIT_ENEMY, WAIT_ALLY, WAIT_VEHICLE_MAIN, WAIT_VEHICLE_SKILLS, *WAIT_LISTS}
# Vehicle_Index ($F43C, 1 Land Rover, 2 Ice Digger, 3 Hydrofoil), its battle stat block (FillBattleStats) and the
# battle background Motavia's vehicle formation group depends on (Battle_SetupEnemyData)
VEHICLE_INDEX, VEHICLE_STATS, MOTA_BATTLE_BG = 0xF43C, 0x4700, 0xECEF
# Per stat block, the watched bytes of a change line: $0E-$4B (HP, TP, status, every stat and the properties).
WATCH = (0x0E, 0x4C)
# Field maps with a random formation group (Battle_EnemyFormationIndexes), one per group, roughly in story order.
GROUP_MAPS = [0x15, 0x16, 0x2B, 0x2C, 0x47, 0x49, 0x9B, 0xA2, 0xA6, 0xA7, 0xA9, 0xAE, 0xB1, 0xB3, 0x81, 0x82, 0x84,
	0x85, 0x8A, 0xBA, 0xBB, 0xBD, 0x8C, 0x8E, 0x90, 0xCC, 0xCE, 0xD2, 0xEC, 0x15F, 0x190, 0x158, 0xC0, 0xC2, 0x14D, 0xC4,
	0xC6, 0x172, 0x185, 0x199, 0x19B, 0x19D, 0x92, 0xC8, 0xCA, 0x2, 0xF2, 0xF4, 0x15D, 0x100, 0x102, 0x105, 0xED]


class Ram:
	"""68K work RAM as a zero-copy numpy view (the core keeps it word-swapped)."""

	def __init__(self, emu):
		p = emu.lib.retro_get_memory_data(RETRO_MEMORY_SYSTEM_RAM)
		self.a = np.frombuffer((C.c_uint8 * 0x10000).from_address(p), dtype=np.uint8)

	def block(self, addr, n):
		"""n bytes from an even address, in 68K order."""
		return self.a[addr:addr + n].reshape(-1, 2)[:, ::-1].ravel().tobytes()

	def r8(self, addr):
		return int(self.a[addr ^ 1])

	def r16(self, addr):
		return int(self.a[addr ^ 1]) << 8 | int(self.a[(addr + 1) ^ 1])

	def s16(self, addr):
		v = self.r16(addr)
		return v - 0x10000 if v & 0x8000 else v

	def r32(self, addr):
		return self.r16(addr) << 16 | self.r16(addr + 2)


class Logger:
	def __init__(self, path):
		path.parent.mkdir(parents=True, exist_ok=True)
		self.f = path.open("w")

	def write(self, kind, emu, **fields):
		self.f.write(json.dumps({"kind": kind, "frame": emu.frames, **fields}, separators=(",", ":")) + "\n")


class Driver:
	def __init__(self, emu, log, scenario, rng):
		self.emu, self.ram, self.log, self.sc, self.rng = emu, Ram(emu), log, scenario, rng
		self.maps = nav.Maps(ROOT / "source-material/import/game_full/areas",
			Path.home() / "ps4-sega/psivrecomp/disasm/ps4disasm/ps4.constants.asm")
		self.keys = []          # queued per-frame pad states
		self.battle_no = 0
		self.pending_slot, self.plan = None, None
		self.bar_presses = self.list_moves = self.list_tries = self.target_moves = 0

	# --- RAM views ---------------------------------------------------------
	def party(self):
		return [self.ram.r8(PARTY_SLOTS + i) for i in range(5)]

	def stat_blocks(self):
		chars = {str(c): self.ram.block(CHAR_STATS + 0x80 * c, 0x80).hex() for c in self.party() if c < 11}
		if self.ram.r16(VEHICLE_INDEX):
			chars["vehicle"] = self.ram.block(VEHICLE_STATS, 0x80).hex()
		enemies = [self.ram.block(ENEMY_STATS + 0x80 * i, 0x80).hex() for i in range(4)]
		return chars, enemies

	def watched(self):
		lo, hi = WATCH
		if self.ram.r16(VEHICLE_INDEX):
			# aboard, fighter 1 is the vehicle: its block takes party slot 0
			out = [self.ram.block(VEHICLE_STATS + lo, hi - lo), b"", b"", b"", b""]
			out += [self.ram.block(ENEMY_STATS + 0x80 * i + lo, hi - lo) for i in range(4)]
			return out
		out = [self.ram.block(CHAR_STATS + 0x80 * c + lo, hi - lo) if c < 11 else b"" for c in self.party()]
		out += [self.ram.block(ENEMY_STATS + 0x80 * i + lo, hi - lo) for i in range(4)]
		return out

	def step(self, keys=""):
		self.emu.run(1, keys)

	def setup(self, what, addr, value, size=1):
		"""A setup RAM write, logged."""
		if size == 1:
			self.emu.w8(addr, value)
		elif size == 2:
			self.emu.w16(addr, value)
		else:
			self.emu.w16(addr, value >> 16)
			self.emu.w16(addr + 2, value & 0xFFFF)
		self.log.write("setup", self.emu, what=what, addr=f"{addr:04X}", value=value, size=size)

	# --- field -------------------------------------------------------------
	def walk_to_battle(self, limit=8000):
		"""Walk to the scenario's cell, then back and forth (reading through any text) until a battle loads; True
		when one did."""
		if "cell" in self.sc and self.ram.r16(GAME_MODE) == MODE_FIELD:
			nav.goto(self.emu, self.maps, self.sc["cell"], log=lambda *a: None)
		keys = self.sc.get("walk", "LR")
		span = self.rng.randint(16, 40)
		for t in range(limit):
			mode = self.ram.r16(GAME_MODE)
			# RunRandomBattles sets Game_Mode_Routine to FieldRoutine_Battle ($14) frames before the battle loads
			if mode in (MODE_LOAD_BATTLE, MODE_BATTLE) or mode == MODE_FIELD and self.ram.r16(0xEC20) == 0x14:
				return True
			if mode == MODE_FIELD and self.ram.r16(0xEC98) > 0x6040:
				self.emu.tap("C", 4, 16)
				continue
			self.step(keys[(t // span) % len(keys)])
		return False

	def settle(self, limit=3000):
		"""After a battle: tap through the messages until the field has run 40 frames."""
		steady = 0
		for t in range(limit):
			mode = self.ram.r16(GAME_MODE)
			if mode in (0, 4):
				return False         # defeat resets to the SEGA logo and title
			if mode == MODE_FIELD and self.ram.r16(0xEC98) > 0x6040:
				self.emu.tap("C", 4, 16)
				steady = 0
				continue
			steady = steady + 1 if mode == MODE_FIELD else 0
			if steady >= 40:
				return True
			self.step("C" if mode != MODE_FIELD and t % 20 < 4 else "")
		return False

	# --- one battle --------------------------------------------------------
	def battle(self):
		"""Fight the battle that is loading; returns how it ended."""
		e, r = self.emu, self.ram
		self.battle_no += 1
		force = self.sc.get("force_groups")
		saved_map = None
		if force:
			saved_map = r.r16(FIELD_MAP)
			target = force[(self.battle_no - 1) % len(force)]
			self.setup("formation group: Field_Map_Index while the battle loads", FIELD_MAP, target, 2)
		vehicle = self.sc.get("vehicle")
		if vehicle:
			self.setup("vehicle: Vehicle_Index while the battle loads and runs (the party aboard)", VEHICLE_INDEX, vehicle, 2)
			if saved_map is None:
				saved_map = r.r16(FIELD_MAP)
				target = self.sc["vehicle_map"]
				self.setup("vehicle formation group: Field_Map_Index while the battle loads (0 Motavia, 1 Dezolis)", FIELD_MAP, target, 2)
			if "vehicle_bg" in self.sc:
				self.setup("vehicle formation group: Mota_Battle_BG_Index", MOTA_BATTLE_BG, self.sc["vehicle_bg"])
		bosses = self.sc.get("force_bosses")
		if bosses:
			n = bosses[(self.battle_no - 1) % len(bosses)]
			self.setup("event battle: Event_Battle_Index before the battle loads (boss formation)", EVENT_BATTLE, n)
		for _ in range(600):
			if r.r16(GAME_MODE) == MODE_BATTLE:
				break
			self.step()
		# the battle clears $41F0-$43FF on its first frame and fills the formation and enemy records a few frames later
		for _ in range(40):
			if not r.r8(FORMATION + 4):
				break
			self.step()
		for _ in range(120):
			if r.r8(FORMATION + 4) and r.r16(ENEMY_STATS + 0x10):
				break
			self.step()
		if saved_map is not None:
			# Battle_SetupEnemyData has read it (in the battle's first frames)
			self.setup("formation group: Field_Map_Index put back", FIELD_MAP, saved_map, 2)
		chars, enemies = self.stat_blocks()
		self.log.write("battle_start", e, battle=self.battle_no, formation=r.block(FORMATION, 16).hex(),
			priority=r.r8(PRIORITY), event_battle=r.r8(EVENT_BATTLE), battle_type=r.r8(BATTLE_TYPE), map=r.r16(FIELD_MAP),
			party=self.party(), inventory=r.block(INVENTORY, 40).hex(), money=r.r32(MONEY), chars=chars, enemies=enemies,
			forced_map=None if saved_map is None else target, vehicle=r.r16(VEHICLE_INDEX))
		prev_watch, prev_turn, prev_misc = self.watched(), None, None
		t, prev_tot, idle, prev_state, priority = 0, 0, 0, None, 0
		outcome = "timeout"
		while t < 40000:
			t += 1
			mode = r.r16(GAME_MODE)
			if mode != MODE_BATTLE:
				outcome = "left"
				break
			br, br2 = r.r16(BATTLE_ROUTINE), r.r16(BATTLE_ROUTINE_2)
			idle = idle + 1 if (br, br2) == prev_state else 0
			prev_state = (br, br2)
			if not self.keys:
				self.decide(br, br2)
			if not self.keys and idle > 60 and not (br == 0 and br2 in MENU_STATES):
				# a message waits for a press (the victory, experience and level-up windows)
				self.press("C", 20)
				idle = 0
			keys = self.keys.pop(0) if self.keys else ""
			self.step(keys)
			# loc_B62A rolls the opening some 80 frames in; round 1's command phase clears it again
			if prev_turn is None and not priority and r.r8(PRIORITY):
				priority = r.r8(PRIORITY)
			tot = r.r16(TOTAL_COMD)
			if tot != prev_tot:
				if tot > prev_tot and br2 != 0:
					for slot in range(prev_tot, min(tot, 5)):
						self.log.write("command", e, menu="entered", slot=slot, plan=self.plan if slot == self.pending_slot else None,
							data=r.block(COMMAND_DATA + 4 * slot, 4).hex())
				prev_tot = tot
			# turn start
			turn = (r.r16(TURN), r.r16(ACTOR))
			if r.r16(BATTLE_ROUTINE) == 0 and r.r16(BATTLE_ROUTINE_2) == 0 and turn != prev_turn and 1 <= turn[1] <= 10:
				prev_turn = turn
				chars, enemies = self.stat_blocks()
				self.log.write("turn", e, turn=turn[0], actor=turn[1], target=r.s16(TARGET),
					command=r.r16(CURRENT_COMMAND), commands=r.block(COMMAND_DATA, 36).hex(),
					fighters=r.block(FIGHTERS, 0x40 * 10).hex(), vars=r.block(0x4100, 0x100).hex(), chars=chars, enemies=enemies)
			watch = self.watched()
			misc = (r.block(HEAL_DAMAGE, 20), r.block(HIT_FLAGS, 10))
			# the menus reuse $4142-$4159 for their lists: changes count only while turns run
			if (watch != prev_watch or misc != prev_misc) and r.r16(BATTLE_ROUTINE_2) == 0:
				changed = [i for i, (a, b) in enumerate(zip(prev_watch, watch)) if a != b]
				self.log.write("change", e, actor=r.r16(ACTOR), target=r.s16(TARGET), command=r.r16(CURRENT_COMMAND),
					turn=r.r16(TURN), br=br, slots=changed, values=[w.hex() for w in watch],
					damage=[r.s16(HEAL_DAMAGE + 2 * i) for i in range(10)], hits=misc[1].hex(),
					effects=r.block(0x4170, 20).hex())
				prev_watch, prev_misc = watch, misc
		chars_end, enemies_end = self.stat_blocks()
		alive = self.settle()
		chars_after = {str(c): r.block(CHAR_STATS + 0x80 * c, 0x80).hex() for c in self.party() if c < 11}
		self.log.write("battle_end", e, battle=self.battle_no, outcome=outcome, field=alive, money=r.r32(MONEY), priority=priority,
			inventory=r.block(INVENTORY, 40).hex(), dropped=r.r8(DROPPED_ITEM), chars_last_frame=chars_end, enemies_last_frame=enemies_end,
			chars=chars_after)
		return alive

	# --- menus -------------------------------------------------------------
	def press(self, key, gap=12):
		self.keys += [key] * 4 + [""] * gap

	def decide(self, br, br2):
		"""Queue the next presses for the menu on screen."""
		r = self.ram
		if br != 0:
			return
		if br2 == WAIT_MAIN:
			run = self.rng.random() < self.sc.get("run", 0.0)
			want = 2 if run else 0
			cur = r.r16(MAIN_INDEX)
			if cur != want:
				self.press("D" if want > cur else "U")
			else:
				self.press("C", 20)
				self.log.write("command", self.emu, menu="main", choice="run" if run else "comd")
			return
		if br2 == WAIT_BAR:
			slot = r.r16(TOTAL_COMD)
			if self.pending_slot != slot or self.plan is None:
				self.pending_slot = slot
				self.plan = self.choose(slot)
			# the bar, list and item cursors are a word per member
			cur, want = r.r16(BAR_INDEX + 2 * slot), BAR[self.plan["command"]]
			if cur != want:
				self.press("R" if (want - cur) % 5 <= 2 else "L")
			else:
				self.press("C", 20)
				self.bar_presses += 1
				if self.bar_presses > 4:   # refused (nothing to use): attack instead
					self.plan = {"command": "attack"}
			return
		if br2 in WAIT_LISTS:
			kind, addr = WAIT_LISTS[br2]
			if not self.plan or self.plan["command"] != kind:
				self.press("B", 20)
				return
			cur, want = r.r16(addr + 2 * (self.pending_slot or 0)), self.plan["index"]
			if cur != want and self.list_moves < 20:
				# the lists show columns of four: Left / Right move a column, Up / Down within it (wrapping)
				self.list_moves += 1
				if want // 4 != cur // 4:
					self.press("R" if want > cur else "L")
				else:
					self.press("D" if want > cur else "U")
			elif self.list_tries < 3:
				self.list_tries += 1
				self.press("C", 30)
			else:
				# the list refuses the pick (not enough TP, no uses, not for battle): back to the bar, attack
				self.log.write("command", self.emu, menu="refused", plan=self.plan)
				self.plan = {"command": "attack"}
				self.bar_presses = 0
				self.press("B", 30)
			return
		if br2 == WAIT_VEHICLE_MAIN:
			if self.plan is None or self.pending_slot != 0:
				self.pending_slot = 0
				self.plan = self.choose_vehicle()
			want = {"attack": 0, "skill": 1, "run": 2}[self.plan["command"]]
			cur = r.r16(MAIN_INDEX)
			if cur != want:
				self.press("D" if want > cur else "U")
			else:
				self.press("C", 20)
				self.log.write("command", self.emu, menu="vehicle", plan=self.plan)
				if self.plan["command"] == "run":
					self.plan = None
			return
		if br2 == WAIT_VEHICLE_SKILLS:
			if not self.plan or self.plan["command"] != "skill":
				self.press("B", 20)
				return
			cur, want = r.r16(BAR_INDEX), self.plan["index"]
			if cur != want and self.list_moves < 10:
				self.list_moves += 1
				self.press("D" if want > cur else "U")
			elif self.list_tries < 3:
				self.list_tries += 1
				self.press("C", 30)
			else:
				self.log.write("command", self.emu, menu="refused", plan=self.plan)
				self.plan = {"command": "attack"}
				self.press("B", 30)
			return
		if br2 in (WAIT_ENEMY, WAIT_ALLY):
			# the cursor's fighter is the target word of the member's command (1-5 party slots, 6-10 enemies)
			want = (self.plan or {}).get("ally" if br2 == WAIT_ALLY else "enemy")
			if want is not None:
				want += 1 if br2 == WAIT_ALLY else 6
			cur = r.r16(COMMAND_DATA + 4 * (self.pending_slot or 0) + 2)
			if want is not None and cur != want and self.target_moves < 5:
				self.target_moves += 1
				self.press("R")
				return
			self.press("C", 20)
			return

	def choose(self, slot):
		"""A member's command from the scenario's policy weights, among what the member has."""
		r = self.ram
		self.bar_presses = self.list_moves = self.list_tries = self.target_moves = 0
		cid = self.party()[slot] if slot < 5 else 0
		base = CHAR_STATS + 0x80 * cid
		techs = [b for b in r.block(base + 0x52, 16) if b]
		skills = [b for b in r.block(base + 0x62, 8) if b]
		uses = r.block(base + 0x6A, 16)
		tp = r.r16(base + 0x12)
		# the battle item list (Battle_Item_List) is the member's equipment, then the inventory
		equipped = [b for b in r.block(base + 0x4C, 4) if b]
		inv = [b for b in r.block(INVENTORY, 40) if b]
		usable = [len(equipped) + i for i, b in enumerate(inv) if b in BATTLE_ITEMS]
		weights = dict(self.sc.get("policy", {"attack": 1}))
		if not techs or tp == 0:
			weights.pop("tech", None)
		if not any(uses[2 * i] for i in range(len(skills))):
			weights.pop("skill", None)
		if not usable:
			weights.pop("item", None)
		cmds, w = zip(*weights.items())
		command = self.rng.choices(cmds, w)[0]
		plan = {"command": command, "char": cid}
		if command == "tech":
			plan["index"] = self.rng.randrange(len(techs))
			plan["id"] = techs[plan["index"]]
		elif command == "skill":
			usable = [i for i in range(len(skills)) if uses[2 * i]]
			plan["index"] = self.rng.choice(usable)
			plan["id"] = skills[plan["index"]]
		elif command == "item":
			plan["index"] = self.rng.choice(usable)
			plan["id"] = inv[plan["index"] - len(equipped)]
		living = [i for i in range(4) if r.r16(ENEMY_STATS + 0x80 * i + 0x10) and r.s16(ENEMY_STATS + 0x80 * i + 0x0E) > 0]
		plan["enemy"] = self.rng.choice(living) if living else None
		members = [i for i, c in enumerate(self.party()) if c < 11]
		hurt = sorted(members, key=lambda i: r.r16(CHAR_STATS + 0x80 * self.party()[i] + 0x0E) /
			max(1, r.r16(CHAR_STATS + 0x80 * self.party()[i] + 0x10)))
		plan["ally"] = hurt[0] if hurt else None
		return plan

	def choose_vehicle(self):
		"""The vehicle's command: attack, a skill with uses left (list index), or RUN."""
		r = self.ram
		self.bar_presses = self.list_moves = self.list_tries = self.target_moves = 0
		uses = r.block(VEHICLE_STATS + 0x6A, 16)
		mask = r.r8(VEHICLE_STATS + 0x62)
		count = bin(mask).count("1")
		weights = dict(self.sc.get("policy", {"attack": 1}))
		usable = [i for i in range(count) if uses[2 * i]]
		if not usable:
			weights.pop("skill", None)
		if self.rng.random() < self.sc.get("run", 0.0):
			return {"command": "run"}
		cmds, w = zip(*weights.items())
		plan = {"command": self.rng.choices(cmds, w)[0]}
		if plan["command"] == "skill":
			wanted = self.sc.get("skill_weights")
			plan["index"] = self.rng.choices(usable, [wanted[i] for i in usable])[0] if wanted else self.rng.choice(usable)
		living = [i for i in range(4) if r.r16(ENEMY_STATS + 0x80 * i + 0x10) and r.s16(ENEMY_STATS + 0x80 * i + 0x0E) > 0]
		plan["enemy"] = self.rng.choice(living) if living else None
		return plan

	def decide_reset(self):
		self.keys, self.plan, self.pending_slot = [], None, None


# Items with a battle effect the item policy picks: Monomate, Dimate, Trimate, Star-Dew, Dynamite, Shortcake,
# Perolymate.
BATTLE_ITEMS = {125, 126, 127, 131, 139, 145, 147}
# Battle items for the item scenario: Monomate, Dimate, Trimate, Star-Dew and Dynamite (ROM item ids).
ITEM_KIT = [125, 125, 125, 126, 126, 126, 127, 131, 131, 139, 139, 139, 139, 139, 139, 139, 139, 125, 126, 131]

SCENARIOS = {
	# The recipe's own party in the Academy basement: Alys L7, Chaz and Hahn L1, every command.
	"basement": {"state": "basement", "cell": (40, 19), "walk": "LR", "battles": 40,
		"policy": {"attack": 4, "tech": 3, "skill": 1, "item": 1, "defend": 1}},
	# Motavia south of Piata, the recipe's party at level 3, attacks only (the cleanest hit, miss and critical sample).
	"motavia_attack": {"state": "motavia_trees", "walk": "LR", "battles": 150, "heal": True,
		"policy": {"attack": 1}},
	# The other members as they start the game (InitialCharStats, already in RAM), on Motavia: techniques and skills.
	"members_a": {"state": "motavia_trees", "walk": "LR", "battles": 60, "heal": True,
		"party": [0, 3, 4, 5, 6], "policy": {"attack": 2, "tech": 4, "skill": 3, "defend": 1}},
	"members_b": {"state": "motavia_trees", "walk": "LR", "battles": 60, "heal": True,
		"party": [7, 8, 9, 10, 1], "policy": {"attack": 2, "tech": 4, "skill": 3, "defend": 1}},
	# Defend while the enemies attack.
	"defend": {"state": "motavia_trees", "walk": "LR", "battles": 40, "heal": True,
		"policy": {"defend": 4, "attack": 1}},
	# Items: the party carries a kit of healing and attack items (a shop visit), refilled before each battle.
	"items": {"state": "motavia_trees", "walk": "LR", "battles": 40, "heal": True, "kit": ITEM_KIT,
		"policy": {"item": 5, "attack": 1}},
	# Escape: RUN at every command phase.
	"escape": {"state": "motavia_trees", "walk": "LR", "battles": 120, "heal": True, "run": 1.0,
		"policy": {"attack": 1}},
	# Formation groups across the game (Field_Map_Index while a battle loads), with the strongest starting members.
	"groups": {"state": "motavia_trees", "walk": "LR", "battles": len(GROUP_MAPS) * 2, "heal": True,
		"party": [10, 7, 9, 8, 3], "force_groups": GROUP_MAPS,
		"policy": {"attack": 3, "tech": 3, "skill": 2, "defend": 1}},
	# Level-ups: every member one experience point short of the next level, so each win levels the game's way.
	"levelup": {"state": "motavia_trees", "walk": "LR", "battles": 40, "heal": True, "exp_short": True,
		"party": [0, 1, 2, 3, 4], "policy": {"attack": 1}},
	"levelup_b": {"state": "motavia_trees", "walk": "LR", "battles": 30, "heal": True, "exp_short": True,
		"party": [5, 6, 7, 8, 9], "policy": {"attack": 1}},
	# Event battles (Battle_BossFormationData) loaded in place of a random battle on Motavia: Event_Battle_Index is
	# set the frame the encounter starts, so the boss's own scripts (keyed on it) run. Not the Carnivorous Tree
	# (stands up forever) or Re-Faze (a scripted end).
	"bosses": {"state": "motavia_trees", "walk": "LR", "battles": 46, "heal": True, "party": [10, 7, 9, 8, 3],
		"force_bosses": [n for n in range(25) if n != 10],
		"policy": {"attack": 3, "tech": 3, "skill": 2, "defend": 1}},
	# Vehicle battles: Vehicle_Index set while a random battle on Motavia loads, so FillBattleStats builds the vehicle
	# from VehicleData and Saved_Vehicle_Stats (its skill uses, as a new game sets them) and Battle_SetupEnemyData draws
	# the vehicle formation group of the world map named (Dezolis: group $D; Motavia: 8, 9 or 10 by the background).
	# One battle per state load: the field is not set up for the vehicle.
	"vehicle_ice_digger": {"state": "motavia_trees", "walk": "LR", "battles": 60, "vehicle": 2, "vehicle_map": 1,
		"policy": {"attack": 3, "skill": 2}},
	"vehicle_ice_digger_nspher": {"state": "motavia_trees", "walk": "LR", "battles": 30, "vehicle": 2, "vehicle_map": 1,
		"policy": {"skill": 1, "attack": 0.01}, "skill_weights": [0, 1]},
	"vehicle_land_rover": {"state": "motavia_trees", "walk": "LR", "battles": 40, "vehicle": 1, "vehicle_map": 0,
		"policy": {"attack": 3, "skill": 2}},
	"vehicle_hydrofoil": {"state": "motavia_trees", "walk": "LR", "battles": 40, "vehicle": 3, "vehicle_map": 0,
		"vehicle_bg": 3, "policy": {"attack": 3, "skill": 2}},
	"vehicle_escape": {"state": "motavia_trees", "walk": "LR", "battles": 40, "vehicle": 2, "vehicle_map": 1, "run": 1.0,
		"policy": {"attack": 1}},
	# Level-ups above level 60: the level word set before each battle, experience one short of the next.
	"levelup_high": {"state": "motavia_trees", "walk": "LR", "battles": 40, "heal": True, "exp_short": True,
		"level_range": (60, 98), "party": [0, 1, 3, 9, 10], "policy": {"attack": 1}},
	"levelup_high_b": {"state": "motavia_trees", "walk": "LR", "battles": 40, "heal": True, "exp_short": True,
		"level_range": (60, 98), "party": [2, 4, 5, 6, 7], "policy": {"attack": 1}},
	# The Carnivorous Tree (event battle 10: its trees stand up again) and Re-Faze (25, a scripted end): a capped number
	# of rounds each, RUN now and then.
	"boss_tree": {"state": "motavia_trees", "walk": "LR", "battles": 6, "heal": True, "party": [10, 7, 9, 8, 3],
		"force_bosses": [10], "run": 0.08, "policy": {"attack": 3, "tech": 2, "skill": 1}},
	"boss_refaze": {"state": "motavia_trees", "walk": "LR", "battles": 4, "heal": True, "party": [10, 7, 9, 8, 3],
		"force_bosses": [25], "policy": {"attack": 3, "tech": 2, "skill": 1, "defend": 1}},
	# The Igglanova (event battle) from the recipe's checkpoint.
	"boss_igglanova": {"state": "boss_battle", "battles": 8, "already_in_battle": True,
		"policy": {"attack": 3, "tech": 2, "defend": 1}},
}


def exp_total(rom, char, level):
	"""The ROM's total experience for `level` (CharLevelTablePtrs rows, 22 bytes from the join level + 1)."""
	join = rom[0x4074 + 6 * char] << 8 | rom[0x4074 + 6 * char + 1]
	table = int.from_bytes(rom[0x4074 + 6 * char + 2:0x4074 + 6 * char + 6], "big")
	if level <= join:
		return None
	row = table + 22 * (level - join - 1)
	return int.from_bytes(rom[row:row + 4], "big")


def run_scenario(emu, name, sc, args, rom_bytes):
	out = Path(args.out) / f"{name}.jsonl"
	log = Logger(out)
	rng = random.Random(f"{args.seed}:{name}")
	drv = Driver(emu, log, sc, rng)
	total = args.battles or sc["battles"]
	restarts = 0
	while drv.battle_no < total and restarts < (total + 20 if sc.get("vehicle") else 20):
		emu.load_state(STATES / f"{sc['state']}.state")
		drv.decide_reset()
		log.write("load", emu, state=sc["state"], restart=restarts)
		# a different number of idle frames per restart moves the beam-counter rolls
		emu.run(rng.randint(1, 400) if not sc.get("already_in_battle") else 0, "")
		if "party" in sc:
			for i, c in enumerate(sc["party"]):
				drv.setup(f"party slot {i}", PARTY_SLOTS + i, c)
		alive = True
		while alive and drv.battle_no < total:
			if sc.get("heal"):
				for c in drv.party():
					if c < 11:
						b = CHAR_STATS + 0x80 * c
						if emu.r8(b + 0x16) & 0x44:
							drv.setup(f"{c} revived (inn)", b + 0x16, emu.r8(b + 0x16) & ~0x44 & 0xFF)
						drv.setup(f"{c} HP full (inn)", b + 0x0E, emu.r16(b + 0x10), 2)
						drv.setup(f"{c} TP full (inn)", b + 0x12, emu.r16(b + 0x14), 2)
						for k in range(8):
							mx = emu.r8(b + 0x6B + 2 * k)
							if mx and emu.r8(b + 0x6A + 2 * k) != mx:
								drv.setup(f"{c} skill {k} uses full (inn)", b + 0x6A + 2 * k, mx)
			if sc.get("kit"):
				for i, item in enumerate(sc["kit"]):
					drv.setup(f"inventory slot {i} (shop)", INVENTORY + i, item)
			if sc.get("level_range"):
				# a level from the range (the level word only: the level-up the next win runs writes every stat from the
				# table), so the next level-up is checked above level 60
				for c in drv.party():
					if c < 11:
						level = rng.randint(*sc["level_range"])
						drv.setup(f"{c} level {level} (high level-up)", CHAR_STATS + 0x80 * c + 0x08, level, 2)
			if sc.get("exp_short"):
				for c in drv.party():
					if c < 11:
						b = CHAR_STATS + 0x80 * c
						nxt = exp_total(rom_bytes, c, emu.r16(b + 0x08) + 1)
						if nxt:
							drv.setup(f"{c} experience one short of level {emu.r16(b + 0x08) + 1}", b + 0x0A, nxt - 1, 4)
			if not sc.get("already_in_battle") and not drv.walk_to_battle():
				log.write("stuck", emu)
				break
			alive = drv.battle()
			drv.decide_reset()
			if sc.get("already_in_battle") or sc.get("vehicle"):
				# aboard the field would need the vehicle's own map objects: start again from the state
				break
		restarts += 1
	log.f.close()
	print(f"{name}: {drv.battle_no} battles -> {out}")


def main():
	ap = argparse.ArgumentParser()
	ap.add_argument("scenarios", nargs="*")
	ap.add_argument("--rom", default=str(ROOT / "source-material/import/rom/psiv-usa.bin"))
	ap.add_argument("--out", default=str(ROOT / "source-material/import/verify/logs"))
	ap.add_argument("--battles", type=int, default=0)
	ap.add_argument("--seed", default="1")
	ap.add_argument("--list", action="store_true")
	args = ap.parse_args()
	if args.list:
		for k, v in SCENARIOS.items():
			print(k, v)
		return
	rom = Path(args.rom).read_bytes()
	# the core is a process-wide singleton: one Emu for every scenario
	emu = Emu(Path(args.rom), workdir=Path(args.out) / ".work")
	for name in args.scenarios or list(SCENARIOS):
		run_scenario(emu, name, SCENARIOS[name], args, rom)


if __name__ == "__main__":
	main()
