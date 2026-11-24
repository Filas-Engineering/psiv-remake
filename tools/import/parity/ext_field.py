"""Field and town steps: a warp to any area and cell, story flags, items in the bag.

    warp_to AREA X Y [FACE]    the original: the map load a door makes (DoMapTransitionData), by logged writes;
                               the remake: `dev warp AREA X Y`. FACE is U D L R (default D).
    flag_on N NAME             the original's event flag N (hex, Event_Flags $F100 from its high bit, as orig.py
                               names them event:N); the remake's `dev flag NAME on`
    give_item ID NAME [COUNT]  the original's item ID (hex) into the first empty Inventory slots; `dev give NAME COUNT`
    reset_title                the original: the console's reset button, then the SEGA logo and the intro to the
                               title's menu; the remake: `cmd title` and PRESS START
    upto MAX WORDS [| STATE]   confirm pressed until the screen has the words (any window), MAX times at most: the
                               original reads its screen before each press; the remake's count is found by playing
                               it (one more first pass a step) and looking for the words in its traced state and
                               drawn text, or for STATE where its state says it another way (a window of the
                               layout, as the `windows` probe names it; parts joined by `&` all have to be there);
                               the presses are 50 frames apart on both
    confirm N M                C pressed N times on the original, 50 frames apart; Enter M times on the remake, 41
                               frames apart: a conversation with a choice in it, where a run of presses until the
                               field returns would answer the choice
"""

import re
import sys

FIELD_MAP, FIELD_MAP_2 = 0xEC28, 0xEC2A
MAP_START = 0xEC44         # Map_Start_Facing_Dir, then _Char_Align, _X_Pos, _Y_Pos: a word each
LOAD_FLAGS, GAME_MODE, FIELD_ROUTINE = 0xEC4E, 0xEF00, 0xEC20
EVENT_FLAGS, INVENTORY = 0xF100, 0xF410
FACING = {"D": 0, "U": 4, "R": 8, "L": 0xC}


def word(v: int) -> list[int]:
	return [v >> 8 & 0xFF, v & 0xFF]


def warp_orig(run, a):
	e = run.emu
	e.run(1, "")        # a frame first, so the area left is observed (a scenario can open with the warp)
	# only from the field's own control routine: an event's loop never returns to the main loop to see the new mode
	for _ in range(1200):
		if e.r16(GAME_MODE) == 0x0C and e.r16(FIELD_ROUTINE) == 0:
			break
		e.run(1, "")
	else:
		raise SystemExit(f"warp_to {' '.join(a)}: the field never had control (mode {e.r16(GAME_MODE):02X}, routine {e.r16(FIELD_ROUTINE):02X})")
	index = run.maps.ids.index(a[0])
	x, y = int(a[1]), int(a[2])
	# Map_Start_X/Y are in 8 px units and place the leader's feet: cell (x, y) is (2x, 2(y - 1))
	run.setup(FIELD_MAP_2, word(e.r16(FIELD_MAP)), "warp: the map left, as a door keeps it")
	run.setup(FIELD_MAP, word(index), f"warp: Field_Map_Index {a[0]}")
	run.setup(MAP_START, word(FACING[a[3] if len(a) > 3 else "D"]) + word(0) + word(2 * x) + word(2 * (y - 1)),
		f"warp: arrival facing, the party on the leader, cell {x} {y}")
	run.setup(LOAD_FLAGS, [0], "warp: a full map load (objects reloaded)")
	# from the field ($C) a door steps the mode back to GameMode_LoadFieldMap
	run.setup(GAME_MODE, word(8), "warp: load the map")
	e.run(4, "")


def warp_remake(build, step):
	a = step.words[1:]
	build.lines += [f"dev warp {a[0]} {a[1]} {a[2]}", "wait 4"]
	if len(a) > 3:
		build.lines += [f"cmd face {dict(U='north', D='south', L='west', R='east')[a[3]]}", "wait 2"]


def flag_orig(run, a):
	n = int(a[0], 16)
	addr = EVENT_FLAGS + n // 8
	run.setup(addr, [run.emu.r8(addr) | 0x80 >> n % 8], f"event flag {n:02X} set ({a[1]})")


def flag_remake(build, step):
	build.lines.append(f"dev flag {step.words[2]} on")


def give_orig(run, a):
	e, item, count = run.emu, int(a[0], 16), int(a[2]) if len(a) > 2 else 1
	for slot in range(40):
		if count and not e.r8(INVENTORY + slot):
			run.setup(INVENTORY + slot, [item], f"item {item:02X} into the bag ({a[1]})")
			count -= 1


def give_remake(build, step):
	a = step.words[1:]
	build.lines.append(f"dev give {a[1]} {a[2] if len(a) > 2 else 1}")


def reset_orig(run, a):
	e = run.emu
	e.lib.retro_reset()
	e.emit("note", "console reset")
	# the SEGA logo, the intro crawl skipped, PRESS START, the title's menu (as recipe.txt's opening)
	e.run(300, "")
	e.tap("S", 4, 12)
	e.run(150, "")
	e.tap("S", 4, 12)
	e.run(60, "")


def reset_remake(build, step):
	# the sample has no reset: its quit to the title replays the logo and intro as the original's reset does,
	# so its presses keep reset_orig's spacing (300, Start, 150, Start, 60) in sample frames
	build.lines += ["cmd title", "wait 312", "press Enter", "wait 156", "press Enter", "wait 62"]


def confirm_orig(run, a):
	for _ in range(int(a[0])):
		run.emu.tap("C", 4, 12)
		run.emu.run(50, "")


def confirm_remake(build, step):
	# the sample pages the same lines in its own number of presses (the reveal takes one of them), found by playing it;
	# at 41 frames apart a page takes two
	for _ in range(int(step.words[2])):
		build.lines += ["press Enter", "wait 41"]


def upto_orig(run, a):
	"""C until the screen has the words (in any window), at most MAX times: a conversation up to its next question."""
	most, shown = int(a[0]), " ".join(a[1:]).split("|")[0]
	what = re.sub(r"[^a-z0-9]+", " ", shown.lower()).strip()
	for _ in range(most):
		if what in re.sub(r"[^a-z0-9]+", " ", " ".join(run.emu.read_screen()[0]).lower()):
			return
		run.emu.tap("C", 4, 12)
		run.emu.run(34, "")
	print(f"  upto: the original never showed `{shown.strip()}` in {most} presses", file=sys.stderr)


def upto_remake(build, step):
	# as many presses as the first pass needed before its state had the words (remake.play cuts the run to them), as far
	# apart as the original's (its tap, 16 frames, and 34 more)
	gap = round(50 * (1000 / 59.9228) / 16) - 2
	key, most, what = str(step.index), int(step.words[1]), " ".join(step.words[2:]).split("|")[-1].strip()
	count = build.enc.get(key, most)
	build.until[key] = (count, what)
	for j in range(count):
		build.marker(f"it:{key}:{j}")
		# what is drawn (a choice's question is in no traced probe) and the cues since the last press, then the press
		build.lines += ["dump", "audio log", "audio mark", "press Enter", f"wait {gap}"]
	build.marker(f"loopend:{key}")


ORIG = {"warp_to": warp_orig, "flag_on": flag_orig, "give_item": give_orig, "reset_title": reset_orig, "confirm": confirm_orig, "upto": upto_orig}
REMAKE = {"warp_to": warp_remake, "flag_on": flag_remake, "give_item": give_remake, "reset_title": reset_remake, "confirm": confirm_remake, "upto": upto_remake}
