"""Battle and overworld steps for parity scenarios (loaded by scenario.extensions()).

    samebattle [MAP]        the battle that is up, or the next random battle walked into (MAP: Field_Map_Index, hex,
                            while it loads: the formation group, as tools/import/verify/battlelog.py does); the
                            original's formation is named after it loads and the remake starts the same encounter
                            with `dev battle` (needs `dev: on`), then both wait for COMD MACR RUN and 20 frames
                            more
    top comd|macr|run       the top battle menu's entry
    bar attack|tech|skill|item|defend
                            the acting member's command bar entry (moved to from the entry the member chose last in
                            this battle, where both games open the bar)
    pick N [M]              entry N of the original's open list (techniques, skills, items), M of the remake's
                            (default N)
    target [N]              confirm the target cursor, N steps to the right first
    round [end]             until the next COMD MACR RUN and 20 frames more (the round played out), or with `end`
                            until the battle is won
    board VEHICLE           board a vehicle where the party stands: the original runs the vehicle's boarding event
                            (Event_Index and Game_Mode_Routine, logged writes: what stepping onto it starts), the
                            remake boards the one beside the party (given in its setup with `dev vehicle`)
    rollwalk N              N times Left then Right, 24 frames each, every battle that starts fought with C and the
                            original's party refilled after it (`inn`); compare.py counts the steps and battles of the
                            stretch (the encounter rate)
    inn                     every member's HP and TP full, revived (logged writes, the way battlelog.py's inn is): an
                            `o:` step, for a remake whose `dev level` refills
    menustats               the field menu's EQUIP and STATE windows opened and closed (finalboss.py's
                            refresh_equipment): the original's level-up writes the base stats only, and these windows
                            run UpdatePartyElemProps and UpdateCharModStats, which the battle stats are taken from; an
                            `o:` step
    lateparty LEVEL NAME... the original's party slots, and each member's experience set to LEVEL's total, so the next
                            win levels them up the game's way (an `o:` step: the remake's `dev level` sets a level
                            outright)

The original is driven from Battle_Routine_2 ($4108), the state its menus wait in, so a press lands in the window it
is meant for; the remake's script cannot react, so it waits on the sample's `battlemenu` and `battlephase` probes.
"""
import json
import sys
from functools import cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

GAME_MODE, FIELD_MAP, ROUTINE = 0xEF00, 0xEC28, 0xEC20
PARTY_SLOTS, CHAR_STATS = 0xF40A, 0xF500
EVENT_INDEX, VEHICLE_INDEX = 0xECA8, 0xF43C
BOARDING = {"land_rover": (9, 1), "ice_digger": (0xA, 2), "hydrofoil": (0xB, 3)}     # EventPtrs entry, Vehicle_Index
BATTLE_ROUTINE, BATTLE_ROUTINE_2, TOTAL_COMD = 0x4100, 0x4108, 0x4106
MAIN_INDEX, BAR_INDEX = 0x41A0, 0x41A2
FIGHTER_ENEMY = 0x4540                                  # Fighter_Enemy_1, four objects $40 apart
FORMATION, ENEMY_STATS, EVENT_BATTLE = 0x41F0, 0x4200, 0xECFC
MODE_FIELD, MODE_LOAD_BATTLE, MODE_BATTLE = 0x0C, 0x10, 0x14
WAIT_MAIN, WAIT_BAR, WAIT_ENEMY, WAIT_ALLY = 2, 5, 0xC, 0xD
# a vehicle battle's round waits in Battle_VehMainOptions (ATTACK, OPTION, RUN) instead of the party's COMD, MACR, RUN
WAIT_VEH_MAIN = 0x34
LISTS = {8: 0x41AE, 0x11: 0x41BA, 0x17: 0x41C4}       # tech, skill and item lists: their cursor words, one per member
TOP = {"comd": 0, "macr": 1, "run": 2}
BAR = {"attack": 0, "tech": 1, "skill": 2, "item": 3, "defend": 4}
REMAKE_BAR = {"attack": "ATTACK", "tech": "TECH", "skill": "SKILL", "item": "ITEM", "defend": "DEFENSE"}


@cache
def rom():
	sys.path.insert(0, str(HERE.parent / "verify"))
	import romdata
	return romdata.Rom(ROOT / "source-material/import/rom/psiv-usa.bin")


@cache
def encounters():
	return json.loads((ROOT / "source-material/import/core/enemies.json").read_text())["encounters"]


def name_formation(e) -> dict:
	"""The encounter the formation record at $41F0 is: it does not name itself in RAM, so the converted encounters with
	the same enemies, awareness and escape rating (tools/import/verify/analyze.py's match); the same records under
	several ids are the same battle."""
	f = bytes(e.r8(FORMATION + i) for i in range(16))
	event = e.r8(EVENT_BATTLE)
	if event < 0x80:
		return {"record": f.hex(), "encounter": f"boss_{event:02d}", "matches": [f"boss_{event:02d}"]}
	enemies, i = [], 7
	while i < 16 and f[i] != 0xFF:
		enemies.append(rom().enemy_ids.get(f[i]))
		i += 2
	match = [x["id"] for x in encounters() if x["enemies"] == enemies and x.get("awareness") == f[0] and x.get("escape_rating") == f[1]]
	return {"record": f.hex(), "enemies": enemies, "encounter": match[0] if match else None, "matches": match}


def menus(e):
	return e.r16(BATTLE_ROUTINE), e.r16(BATTLE_ROUTINE_2)


def main_menu(e) -> set:
	"""The state a round's first menu waits in: Battle_MainOptions, or aboard a vehicle Battle_VehMainOptions."""
	return {WAIT_VEH_MAIN} if e.r16(VEHICLE_INDEX) else {WAIT_MAIN}


def until_menu(e, states, limit) -> bool:
	for _ in range(limit):
		if e.r16(GAME_MODE) != MODE_BATTLE:
			return False
		br, br2 = menus(e)
		if br == 0 and br2 in states:
			return True
		e.run(1, "")
	return False


def press(e, key, gap=12):
	e.tap(key, 4, gap)


# A round's commands are taken this many frames after the menu starts waiting for input, on both sides: the original's
# window is still growing on that frame, the remake's probe names the menu on the frame it opens.
SETTLE = 20
SETTLE_REMAKE = round(SETTLE * (1000 / 59.9228) / 16)
# o_target waits this many frames for the target cursor to come up
TARGET_LOOK = 60


# --- the original ---------------------------------------------------------------------------------------------------
def o_samebattle(run, a):
	e = run.emu
	group = int(a[0], 16) if a else None
	if e.r16(GAME_MODE) == MODE_FIELD:
		# The walk into the original's random battle is the measurement's, not the scenario's: the remake starts its battle
		# where it stands, so the effects this walk plays (a vehicle's engine sound, which the driver starts over on each
		# step's write) are not counted.
		e.unheard = True
		walk = e.frames - e.frame0
		for t in range(8000):
			mode = e.r16(GAME_MODE)
			# RunRandomBattles sets Game_Mode_Routine to FieldRoutine_Battle frames before the battle loads
			if mode in (MODE_LOAD_BATTLE, MODE_BATTLE) or mode == MODE_FIELD and e.r16(ROUTINE) == 0x14:
				break
			if mode == MODE_FIELD and e.r16(0xEC98) > 0x6040:
				press(e, "C", 16)
				continue
			e.run(1, "LR"[(t // 24) % 2])
		e.set_pad("")
		e.unheard = False
		# nor is its time: the timing check leaves these frames out of the stretch they fall in
		e.emit("unmeasured", [walk, e.frames - e.frame0])
	saved, loading = None, e.r16(GAME_MODE) != MODE_BATTLE
	if group is not None and loading:
		saved = e.r16(FIELD_MAP)
		run.setup(FIELD_MAP, [group >> 8, group & 0xFF], "formation group: Field_Map_Index while the battle loads")
	for _ in range(600):
		if e.r16(GAME_MODE) == MODE_BATTLE:
			break
		e.run(1, "")
	# the battle clears $41F0-$43FF on its first frame and fills the formation and enemy records a few frames later
	for _ in range(40 if loading else 0):
		if not e.r8(FORMATION + 4):
			break
		e.run(1, "")
	for _ in range(160):
		if e.r8(FORMATION + 4) and e.r16(ENEMY_STATS + 0x10):
			break
		e.run(1, "")
	if saved is not None:
		run.setup(FIELD_MAP, [saved >> 8, saved & 0xFF], "formation group: Field_Map_Index put back")
	named = name_formation(e)
	named["step"] = next((ev["v"] for ev in reversed(e.events) if ev["k"] == "step"), None)
	named["vehicle"] = e.r16(VEHICLE_INDEX)
	e.emit("formation", named)
	print(f"  formation {named['encounter']} {named.get('enemies')} (matches {named['matches'][:4]})")
	if until_menu(e, main_menu(e), 3000):
		e.run(SETTLE, "")


def o_top(run, a):
	e = run.emu
	if not until_menu(e, {WAIT_MAIN}, 3000):
		return
	want = TOP[a[0]]
	for _ in range(6):
		cur = e.r16(MAIN_INDEX)
		if cur == want:
			break
		press(e, "D" if want > cur else "U")
	press(e, "C", 20)


def o_bar(run, a):
	e = run.emu
	if not until_menu(e, {WAIT_BAR}, 600):
		return
	slot, want = e.r16(TOTAL_COMD), BAR[a[0]]
	for _ in range(6):
		cur = e.r16(BAR_INDEX + 2 * slot)
		if cur == want:
			break
		press(e, "R" if (want - cur) % 5 <= 2 else "L")
	press(e, "C", 20)


def o_pick(run, a):
	e = run.emu
	if not until_menu(e, set(LISTS), 300):
		return
	addr = LISTS[menus(e)[1]]
	slot, want = e.r16(TOTAL_COMD), int(a[0])
	for _ in range(20):
		cur = e.r16(addr + 2 * slot)
		if cur == want:
			break
		# the lists show columns of four: Left and Right move a column, Up and Down within it
		press(e, ("R" if want > cur else "L") if want // 4 != cur // 4 else ("D" if want > cur else "U"))
	press(e, "C", 20)


def o_target(run, a):
	e = run.emu
	step = next((ev["v"] for ev in reversed(e.events) if ev["k"] == "step"), None)
	asked = until_menu(e, {WAIT_ENEMY, WAIT_ALLY}, TARGET_LOOK)
	# no cursor with one enemy fighter standing: the command took it (loc_1684 and kin count Fighter_Enemy_1-4), and
	# r_target presses nothing (the remake's `lone_target`); a weapon that reaches every enemy asks for no cursor either
	lone = not asked and sum(1 for i in range(4) if e.r16(FIGHTER_ENEMY + 0x40 * i)) == 1
	e.emit("target", {"step": step, "asked": bool(asked), "lone": lone})
	if not asked:
		return
	for _ in range(int(a[0]) if a else 0):
		press(e, "R")
	press(e, "C", 20)


def o_round(run, a):
	e = run.emu
	e.run(30, "")
	if not a:
		if until_menu(e, main_menu(e), 4000):
			e.run(SETTLE, "")
		return
	for _ in range(4000):
		# the result window opens with Victory!, read off the screen the way every other text is
		if e.r16(GAME_MODE) != MODE_BATTLE or any(line.startswith("Victory") for line in e.last.get("text") or []):
			break
		e.run(1, "")
	e.run(20, "")


def o_lateparty(run, a):
	rom()
	import romdata
	e, level, names = run.emu, int(a[0]), a[1:]
	ids = [romdata.CHARACTERS.index(n) for n in names]
	run.setup(PARTY_SLOTS, ids + [0xFF] * (5 - len(ids)), "party slots")
	for name, c in zip(names, ids):
		base = CHAR_STATS + 0x80 * c
		if e.r16(base + 0x08) < level:
			total = rom().level_row(c, level)[1]["exp"]
			run.setup(base + 0x0A, list(total.to_bytes(4, "big")), f"{name}: experience of level {level}, so the next win levels up")


def o_board(run, a):
	e = run.emu
	event, vehicle = BOARDING[a[0]]
	for _ in range(300):
		if e.r16(GAME_MODE) == MODE_FIELD and e.r16(ROUTINE) == 0 and not e.r16(0xC028) and not e.r16(0xC02A):
			break
		e.run(1, "")
	run.setup(EVENT_INDEX, [0, event], f"Event_Index: {a[0]}'s boarding event (EventPtrs entry {event})")
	run.setup(ROUTINE, [0, 0x0C], "Game_Mode_Routine: FieldRoutine_Event runs it")
	for _ in range(600):
		if e.r16(VEHICLE_INDEX) == vehicle and e.r16(ROUTINE) == 0:
			break
		e.run(1, "")
	e.run(30, "")


def o_inn(run, a):
	e = run.emu
	for c in (e.r8(PARTY_SLOTS + i) for i in range(5)):
		if c < 11:
			base = CHAR_STATS + 0x80 * c
			if e.r8(base + 0x16) & 0x44:
				run.setup(base + 0x16, [e.r8(base + 0x16) & ~0x44 & 0xFF], f"{c} revived (inn)")
			run.setup(base + 0x0E, [e.r8(base + 0x10), e.r8(base + 0x11)], f"{c} HP full (inn)")
			run.setup(base + 0x12, [e.r8(base + 0x14), e.r8(base + 0x15)], f"{c} TP full (inn)")


def o_rollwalk(run, a):
	e = run.emu

	def battle_due():
		return e.r16(GAME_MODE) in (MODE_LOAD_BATTLE, MODE_BATTLE) or e.r16(ROUTINE) == 0x14

	for _ in range(int(a[0])):
		for key in "LR":
			for _ in range(24):
				if battle_due():
					break
				if e.r16(GAME_MODE) == MODE_FIELD and e.r16(0xEC98) > 0x6040:
					press(e, "C", 16)
					continue
				e.run(1, key)
			e.set_pad("")
			if battle_due():
				for _ in range(600):
					if e.r16(GAME_MODE) == MODE_BATTLE:
						break
					e.run(1, "")
				run.do(["fight"])
				run.do(["settle"])
				o_inn(run, [])
	# a battle flagged on the last step loads a moment later
	e.run(90, "")
	if battle_due():
		run.do(["fight"])
		run.do(["settle"])
		o_inn(run, [])


def o_menustats(run, a):
	rom()
	import finalboss
	finalboss.refresh_equipment(run)


ORIG = {"board": o_board, "menustats": o_menustats, "rollwalk": o_rollwalk, "inn": o_inn, "lateparty": o_lateparty, "samebattle": o_samebattle, "top": o_top, "bar": o_bar, "pick": o_pick, "target": o_target, "round": o_round}


# --- the remake -----------------------------------------------------------------------------------------------------
def layout(build) -> tuple[bool, str]:
	"""Whether the remake's battle opens a round on COMD MACR RUN, and the key that moves along its command row: the
	battle screen's layout params (`command_top`, `command_axis`) in the snapshot's assets, as the sample reads them."""
	path = build.areas.parents[2] / "assets/ui/battle_front.json"
	params = json.loads(path.read_text()).get("params", {}) if path.exists() else {}
	return params.get("command_top", 0) != 0, "Right" if params.get("command_axis", "column") == "row" else "Down"


def opening(build) -> str:
	"""What the battle menu probe shows when a round's commands open: a vehicle battle's layout opens on the vehicle's
	ATTACK, OPTION, RUN (the original's Battle_VehMainOptions) whatever the party's battle layout does."""
	return "[COMD]" if layout(build)[0] and not getattr(build, "vehicle_battle", False) else "[ATTACK]"


def r_samebattle(build, step):
	named = next((ev["v"] for ev in (build.orig or {}).get("events", []) if ev["k"] == "formation" and ev["v"].get("step") == step.index), None)
	encounter = (named or {}).get("encounter") or "formation_000"
	# a `watch` before it already started the battle where the original's random battle came (remake.py's battle_in_watch)
	start = [] if getattr(build, "started_battle", None) == step.index else [f"dev battle {encounter}"]
	build.vehicle_battle = bool((named or {}).get("vehicle"))
	build.lines += start + [f"waitstatehas 4000 battlemenu {opening(build)}", f"wait {SETTLE_REMAKE}"]
	build.bar_last = {}


def r_top(build, step):
	top, move = layout(build)
	build.bar_slot = 0
	if top:
		build.lines.append("waitstatehas 3000 battlemenu [COMD]")
		for _ in range(TOP[step.words[1]]):
			build.lines += ["press Down", "wait 12"]
		build.lines += ["press Enter", "wait 15"]
	elif step.words[1] != "comd":
		# without the top menu, MACR and RUN are entries of the first member's command row
		build.lines.append("waitstatehas 3000 battlemenu [ATTACK]")
		for _ in range({"run": 5, "macr": 6}[step.words[1]]):
			build.lines += [f"press {move}", "wait 12"]
		build.lines += ["press Enter", "wait 15"]


def r_bar(build, step):
	kind, (_, move) = step.words[1], layout(build)
	back = {"Right": "Left", "Down": "Up"}[move]
	# a member's command row opens on the entry it chose last in this battle (ATTACK the first time), as the original's
	# does (o_bar reads Bar_Index): the script's earlier `bar` steps of the battle say which
	last, slot = getattr(build, "bar_last", {}), getattr(build, "bar_slot", 0)
	was = last.get(slot, "attack")
	build.lines.append(f"waitstatehas 600 battlemenu [{REMAKE_BAR[was]}]")
	# the shorter way round the row of five, which wraps on both sides, as o_bar presses
	ahead = (BAR[kind] - BAR[was]) % len(BAR)
	for _ in range(ahead if ahead <= 2 else len(BAR) - ahead):
		build.lines += [f"press {move if ahead <= 2 else back}", "wait 12"]
	build.lines += [f"waitstatehas 60 battlemenu [{REMAKE_BAR[kind]}]", "press Enter", "wait 15"]
	last[slot] = kind
	build.bar_last, build.bar_slot = last, slot + 1


def r_pick(build, step):
	build.lines.append("waitstatehas 300 battlephase Option")
	# from the first row, the original's keys (o_pick): Right to the row's column of four, then Down within it
	want = int(step.words[-1])
	for _ in range(want // 4):
		build.lines += ["press Right", "wait 12"]
	for _ in range(want % 4):
		build.lines += ["press Down", "wait 12"]
	build.lines += ["press Enter", "wait 15"]


def r_target(build, step):
	# the original asked for no target (o_target's event): its lone enemy taken without a cursor, as the remake's
	# `lone_target`, or a technique or skill picked from a list that reaches every enemy, which asks for none on either
	# side: no press (after a command row's ATTACK the original's cursor may come later than o_target looks for it)
	picked = step.index > 0 and build.sc.steps[step.index - 1].words[0] == "pick"
	if any(ev["k"] == "target" and ev["v"].get("step") == step.index and (ev["v"].get("lone") or picked and not ev["v"].get("asked"))
			for ev in (build.orig or {}).get("events", [])):
		# o_target looked for the cursor for its TARGET_LOOK frames before it went on, the next member's commands up all
		# along: the remake waits as long, so the stretches the timing check measures hold the same idle time
		build.lines.append(f"wait {round(TARGET_LOOK * (1000 / 59.9228) / 16)}")
		return
	build.lines.append("waitstatehas 120 battlephase Target")
	for _ in range(int(step.words[1]) if len(step.words) > 1 else 0):
		build.lines += ["press Right", "wait 12"]
	build.lines += ["press Enter", "wait 15"]


def r_round(build, step):
	if len(step.words) > 1:
		build.lines += ["wait 30", "waitstatehas 4000 battlephase Ended", "wait 20"]
	else:
		build.lines += ["wait 30", f"waitstatehas 4000 battlemenu {opening(build)}", f"wait {SETTLE_REMAKE}"]


def r_board(build, step):
	build.lines += ["cmd board", "wait 30"]


def r_rollwalk(build, step):
	hold = max(1, round(24 * (1000 / 59.9228) / 16))
	for _ in range(int(step.words[1])):
		for key in ("Left", "Right"):
			# a battle that started is fought through with Enter; nothing is pressed while the field has control
			build.lines += ["pressuntil Enter Field 6000", f"hold {key} {hold}"]
	build.lines += ["pressuntil Enter Field 6000", "wait 90", "pressuntil Enter Field 6000"]


REMAKE = {"board": r_board, "rollwalk": r_rollwalk, "samebattle": r_samebattle, "top": r_top, "bar": r_bar, "pick": r_pick, "target": r_target, "round": r_round}
