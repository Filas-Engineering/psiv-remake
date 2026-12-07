"""Late-game steps for parity scenarios: the original brought to a story point by logged RAM writes (loaded by
scenario.extensions()). All but `untilbattle` are `o:` steps; the remake reaches the same point in the scenario's setup,
by its own join events and developer commands (each scenario says how).

    latestory POINT         the event flags of a story point set (Event_Flags $F100, numbered from the high bit as
                            orig.py names them event:N). The flags are the `story.` flags of a save the remake wrote in
                            a real playthrough (source-material/import/qa/seed/c/auto_1.sav: Zelan, after Kuran's Dark
                            Force, with the Ice Digger), each the EventFlag_ constant of the same name; the remake's
                            setup sets the same names with `dev flag`
    lateworld N             World_Index ($F400, a byte): 0 Motavia, 1 Dezolis, 2 Rykros, 3 Zelan, 4 Kuran, 5 Air Castle
                            (what the trip there leaves)
    latechest N             chest flag N (hex, Chest_Flags $F120 from its high bit, as orig.py names them chest:N) set:
                            a chest opened before the story point; the remake's setup says `dev flag chest.N on`
    lateslots NAME...       the party slots ($F40A), in battle order, and the first macro ($F444) with each of them
    latemember NAME LEVEL RIGHT LEFT HEAD BODY
                            the member at LEVEL the way BattleResults_LevelUpStats leaves one (finalboss.py's
                            level_setup: level, total experience, maximum HP and TP, the four base stats and the skill
                            uses of the ROM's level row, every technique and skill the rows up to it teach), HP and TP
                            full, then the four equipment bytes ($4C-$4F; a piece by its converted id, `-` for none).
                            `menustats` after the last member computes the equipped stats as the menu would
    latebag ITEM[*N]...     the bag ($F410, 40 slots, one item each) in this order, the rest emptied
    latemoney N             Current_Money ($F438)
    unobserved on|off       the steps between played without recording what they show and play (text, windows,
                            sounds, input: orig.py's UNOBSERVED); the party, stats, items, money, flags and positions
                            are still recorded. The remake's setup is not traced, so the original's setup (the field
                            menu `menustats` opens) is not compared against nothing
    untilbattle [read] [MAX]
                            the battle an event or a map load starts (within MAX frames, default 6000; Zio's scene at
                            the fort's top plays longer), until its first COMD MACR RUN and 20 frames more,
                            with no press on either side (ext_battle.py's `samebattle` starts a battle on the remake);
                            with `read`, the scene's lines before it are read through on the way (C every 20 frames
                            while a line is up, as `clear` does), and the remake's presses stop once its battle shows
                            (a `clear` that runs into a battle presses on into its menus)
    noencounters            Random_Battles_Flag ($ECE7) cleared for the map the party is on (each map load sets it
                            again from the map's data): the original's side of the remake's `dev encounters off`
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from ext_battle import MODE_BATTLE, SETTLE, SETTLE_REMAKE, main_menu, opening, rom, until_menu  # noqa: E402

EVENT_FLAGS, CHEST_FLAGS, WORLD, PARTY_SLOTS, INVENTORY, MONEY = 0xF100, 0xF120, 0xF400, 0xF40A, 0xF410, 0xF438
CHAR_STATS, RANDOM_BATTLES, MACRO_DATA, WIN_PLANE_END = 0xF500, 0xECE7, 0xF444, 0xEC98
LOOP_WAIT = (9, 9)          # remake.py's: a press's two waits, 20 of the original's frames

# (flag number, the remake's name): the `story.` flags of the remake's save at Zelan after Dark Force 1
STORY = {"dezolis_df1": [
	(0x07, "story.piata_first_time"), (0x08, "story.alys_found"), (0x09, "story.principal_meeting"), (0x0A, "story.hahn_joined"),
	(0x0B, "story.igglanova"), (0x0C, "story.principal_confession"), (0x0D, "story.basement_containers"),
	(0x0E, "story.principal_suspicious"), (0x0F, "story.after_igglanova"), (0x10, "story.holt_petrified"), (0x11, "story.rune_joined"),
	(0x12, "story.saya"), (0x13, "story.tonoe_path_open"), (0x15, "story.piata_chaz_control"), (0x30, "story.gryz_joined"),
	(0x31, "story.tonoe_door_open"), (0x32, "story.alshline_found"), (0x33, "story.igglanova_zema"), (0x34, "story.bio_plant_escape"),
	(0x35, "story.rika_joined"), (0x36, "story.dorin"), (0x37, "story.after_igglanova_zema"), (0x41, "story.juza"), (0x42, "story.zio"),
	(0x43, "story.machine_center"), (0x44, "story.land_rover"), (0x47, "story.demi_joined"), (0x48, "story.juza_defeated"),
	(0x61, "story.plate_engine"), (0x62, "story.rune_joined_again"), (0x63, "story.after_alys_death"), (0x64, "story.zio_fort_barrier"),
	(0x65, "story.zio_nurvus"), (0x66, "story.mota_spaceport"), (0x67, "story.after_alys_death2"), (0x68, "story.gryz_gone"),
	(0x69, "story.gy_laguiah"), (0x70, "story.wren_joined"), (0x71, "story.chaos_sorcr"), (0x72, "story.canceller"),
	(0x80, "story.snowstorm"), (0x81, "story.landale_whereabouts"), (0x82, "story.dezo_spaceport"), (0x83, "story.dark_force1"),
	(0x84, "story.tyler_grave"), (0x85, "story.raja_temple"), (0x86, "story.kuran"), (0x87, "story.near_dark_force1"),
	(0x88, "story.raja_joined"), (0x89, "story.ice_digger"),
]}
# Later points: each the one before it and the flags the playthrough set since (the `story.` flags of the remake's saves
# in the chain runs of tools/import/*.txt, each the EventFlag_ constant of the same name).
# Air Castle, inner B1 (before Lashiec), with Kyra; Raja left sick
STORY["kyra_air_castle"] = STORY["dezolis_df1"] + [
	(0x8B, "story.reshel"), (0x92, "story.dezo_gy_laguiah"), (0x93, "story.d_elm_lars"), (0x94, "story.raja_sick"),
	(0x95, "story.carnivorous_trees"), (0x96, "story.inner_sanctuary"), (0x97, "story.lutz_revelation"),
	(0x98, "story.eclipse_torch_stolen"), (0x99, "story.air_castle_found"), (0x9A, "story.xe_a_thoul"), (0x9F, "story.air_castle"),
	(0xA0, "story.kyra_joined"), (0xA4, "story.climate_center"), (0xA5, "story.d_elm_lars_defeated")]
# The Inner Sanctuary with Kyra before Lutz's revelation (RunEvent_LutzRevelation): the Air Castle point without the
# revelation and what follows it (the Eclipse Torch stolen, the castle found, Xe-A-Thoul, the castle)
STORY["kyra_lutz"] = [f for f in STORY["kyra_air_castle"] if f[0] not in (0x97, 0x98, 0x99, 0x9A, 0x9F)]
# Garuberk Tower's top before the second Dark Force: Lashiec and the fake chest's Spector beaten, the Eclipse Torch back
# at Gumbious (the Hydrofoil) and used on the carnivorous trees (kyra_df2.txt's route)
STORY["kyra_df2"] = STORY["kyra_air_castle"] + [
	(0x9B, "story.lashiec"), (0x9C, "story.eclipse_torch"), (0x9D, "story.hydrofoil"), (0xA6, "story.spector"), (0xC0, "story.hydrofoil2")]
# The Soldiers' Temple with Seth, the Aero-Prism taken, before the third Dark Force
STORY["seth_df3"] = STORY["kyra_df2"] + [
	(0x9E, "story.dark_force2"), (0xA1, "story.snowstorm_gone"), (0xC1, "story.seth_joined"), (0xC2, "story.seth_conversation1"),
	(0xC3, "story.seth_conversation2"), (0xC4, "story.soldiers_temple"), (0xC8, "story.aero_prism1"), (0xC9, "story.aero_prism2")]
# Rykros, the Courage Tower's top floor before its scene (the save had walked into it: EventFlag_CourageTowerTop left out)
STORY["rykros_courage"] = STORY["seth_df3"] + [
	(0xC5, "story.dark_force3"), (0xC6, "story.dark_force3_defeated"), (0xD0, "story.rykros"), (0xD1, "story.le_roof")]
# The Edge's last room before The Profound Darkness, Hahn picked as the fifth
STORY["edge_pd"] = STORY["rykros_courage"] + [
	(0xE3, "story.courage_tower_top"), (0xD2, "story.sa_lews"), (0xD3, "story.courage_tower_chests"), (0xD4, "story.de_vars"),
	(0xD5, "story.strength_tower_chests"), (0xD6, "story.le_roof_story1"), (0xD7, "story.le_roof_story2"), (0xD8, "story.elsydeon_cave"),
	(0xD9, "story.elsydeon"), (0xDA, "story.reunion"), (0xDB, "story.hahn_picked"), (0xE0, "story.anger_tower"), (0xE1, "story.re_faze"),
	(0xE2, "story.strength_tower_top"), (0xE4, "story.alys_fight"), (0xE5, "story.de_vars_defeated"), (0xE6, "story.sa_lews_defeated"),
	(0xE7, "story.anger_tower_end")]
# The Profound Darkness fought: what the ending's map load looks for (RunEvent_Ending)
STORY["ending"] = STORY["edge_pd"] + [(0xE8, "story.profound_darkness")]
# Mid-game points, each the late save's flags up to the story point (the remake's chain runs set them in this order:
# tools/import/zio_fort.txt, ladea_nurvus.txt). Zio's Fort before Juza: Rika joined, the party alys chaz hahn gryz rika
STORY["zio_fort"] = [f for f in STORY["dezolis_df1"] if f[0] < 0x40]
# Zio's Fort's top floor after Juza, before Zio's first battle (RunEvent_SavingDemi)
STORY["zio_top"] = STORY["zio_fort"] + [(0x41, "story.juza"), (0x48, "story.juza_defeated")]
# Ladea Tower's top floor after Alys's wound, the Plate System and Rune's return, before Gy-Laguiah and the Psyco Wand
# (RunEvent_FindingPsycoWand): the party chaz gryz rika demi rune
STORY["ladea_wand"] = STORY["zio_top"] + [
	(0x42, "story.zio"), (0x43, "story.machine_center"), (0x44, "story.land_rover"), (0x47, "story.demi_joined"),
	(0x61, "story.plate_engine"), (0x62, "story.rune_joined_again")]
# Nurvus B4 before Zio's second battle (RunEvent_ZioNurvus): the Psyco Wand found, Alys's death, the fort's barrier broken
STORY["nurvus_zio"] = STORY["ladea_wand"] + [
	(0x63, "story.after_alys_death"), (0x67, "story.after_alys_death2"), (0x69, "story.gy_laguiah"), (0x64, "story.zio_fort_barrier")]
# The Fissure of Fear commission taken and Tallas's mother talked to, at the Zio's Fort point (the Monsen cave)
STORY["monsen_cave"] = STORY["zio_fort"] + [(0x2C, "story.fissure_of_fear"), (0x2D, "story.tallas_mother")]
# The Man with Twist commission taken and Sekreas talked to, at the late save's point (the Rappy cave)
STORY["rappy_cave"] = STORY["dezolis_df1"] + [(0xAD, "story.man_with_twist"), (0xAE, "story.sekreas")]


def o_story(run, a):
	e, flags = run.emu, STORY[a[0]]
	for addr in sorted({EVENT_FLAGS + n // 8 for n, _ in flags}):
		mine = [(n, name) for n, name in flags if EVENT_FLAGS + n // 8 == addr]
		value = e.r8(addr)
		for n, _ in mine:
			value |= 0x80 >> n % 8
		if value != e.r8(addr):
			run.setup(addr, [value], f"{a[0]}: " + ", ".join(f"{n:02X} {name}" for n, name in mine))


def o_world(run, a):
	run.setup(WORLD, [int(a[0])], "World_Index")


def o_chest(run, a):
	n = int(a[0], 16)
	addr = CHEST_FLAGS + n // 8
	run.setup(addr, [run.emu.r8(addr) | 0x80 >> n % 8], f"chest flag {n:02X} set (opened before the story point)")


def o_slots(run, a):
	rom()
	import romdata
	ids = [romdata.CHARACTERS.index(n) for n in a]
	run.setup(PARTY_SLOTS, ids + [0xFF] * (5 - len(ids)), "party slots: " + " ".join(a))
	# the first macro (Macro_Data, 8 slots of 5 entries: character, command, its id, 0) holds the party as the joins and
	# departures leave it (each adds the member's attack, each departure takes its entry out, loc_63B3A, which stops at
	# ErrorTrap on a member the macro lacks)
	macro = []
	for c in ids:
		macro += [c, 1, 0, 0]
	run.setup(MACRO_DATA, (macro + [0] * 20)[:20], "the first macro: the party, each attacking")


def piece(name: str) -> int:
	if name == "-":
		return 0
	return {v: k for k, v in rom().item_ids.items()}[name]


def o_member(run, a):
	rom()
	import romdata
	e, name, level = run.emu, a[0], int(a[1])
	c = romdata.CHARACTERS.index(name)
	base = CHAR_STATS + 0x80 * c
	techs = [b for b in (e.r8(base + 0x52 + i) for i in range(16)) if b]
	skills = [b for b in (e.r8(base + 0x62 + i) for i in range(8)) if b]
	for lv in range(e.r16(base + 0x08) + 1, level + 1):
		_, row = rom().level_row(c, lv)
		if row["tech"] and row["tech"] not in techs:
			techs.append(row["tech"])
		if row["skill"] and row["skill"] not in skills:
			skills.append(row["skill"])
	_, row = rom().level_row(c, level)
	run.setup(base + 0x08, list(level.to_bytes(2, "big")) + list(row["exp"].to_bytes(4, "big")), f"{name}: level {level}, its total experience")
	run.setup(base + 0x0E, list(row["hp"].to_bytes(2, "big")) * 2 + list(row["tp"].to_bytes(2, "big")) * 2,
		f"{name}: HP and TP full, the level {level} row's maximums")
	run.setup(base + 0x16, [0], f"{name}: no status")
	for off, key in ((0x18, "str"), (0x1B, "men"), (0x1E, "agi"), (0x21, "dex")):
		run.setup(base + off, [row[key]], f"{name}: {key} of the level {level} row")
	run.setup(base + 0x52, (techs[:16] + [0] * 16)[:16], f"{name}: techniques learned by level {level}")
	skills = (skills[:8] + [0] * 8)[:8]
	run.setup(base + 0x62, skills, f"{name}: skills learned by level {level}")
	uses = []
	for i in range(8):
		uses += [row["skill_uses"][i]] * 2
	run.setup(base + 0x6A, uses, f"{name}: skill uses full, the level {level} row's")
	run.setup(base + 0x4C, [piece(p) for p in a[2:6]], f"{name}: wears {' '.join(a[2:6])}")


def o_bag(run, a):
	inv = {v: k for k, v in rom().item_ids.items()}
	items = []
	for word in a:
		name, _, n = word.partition("*")
		items += [inv[name]] * int(n or 1)
	run.setup(INVENTORY, (items + [0] * 40)[:40], "bag: " + " ".join(a))


def o_money(run, a):
	run.setup(MONEY, list(int(a[0]).to_bytes(4, "big")), "Current_Money")


def o_noencounters(run, a):
	run.setup(RANDOM_BATTLES, [0], "Random_Battles_Flag cleared for this map (the remake's `dev encounters off`)")


def o_unobserved(run, a):
	run.emu.unobserved = a[0] == "on"
	run.emu.emit("note", f"unobserved {a[0]}")


def o_untilbattle(run, a):
	e = run.emu
	t, limit = 0, next((int(w) for w in a if w.isdigit()), 6000)
	while t < limit and e.r16(0xEF00) != MODE_BATTLE:
		if "read" in a and e.r16(0xEF00) == 0x0C and e.r16(WIN_PLANE_END) > 0x6040:      # psivram.text_open
			e.tap("C", 4, 16)
			t += 20
		else:
			e.run(1, "")
			t += 1
	if until_menu(e, main_menu(e), 3000):
		e.run(SETTLE, "")


def r_untilbattle(build, step):
	if "read" in step.words[1:]:
		# the run of presses build.loop writes (one every 20 of the original's frames, learned from a first pass), each
		# made only while the battle screen is not up, so none lands in the battle's menus
		key = str(step.index)
		pattern = build.learned.get(key, []) if build.learned is not None else [None] * (build.taps_in(step.index) * 2 + 20)
		build.loops[key] = len(pattern)
		for j, pressed in enumerate(pattern):
			build.marker(f"it:{key}:{j}")
			if pressed is None:
				build.lines.append("pressuntil Enter Battle 2")
			elif pressed:
				build.lines.append("press Enter")
			build.lines += [f"wait {LOOP_WAIT[0]}", "audio log", "audio mark"]
			build.actors(None)
			build.shot(f"pages/{key}_{j}")
			build.lines.append(f"wait {LOOP_WAIT[1]}")
		build.marker(f"loopend:{key}")
	build.lines += [f"waitstatehas 4000 battlemenu {opening(build)}", f"wait {SETTLE_REMAKE}"]
	build.bar_last = {}       # a new battle: every command row opens on ATTACK (ext_battle.py's r_bar)


ORIG = {"untilbattle": o_untilbattle, "unobserved": o_unobserved, "latestory": o_story, "lateworld": o_world, "latechest": o_chest, "lateslots": o_slots, "latemember": o_member, "latebag": o_bag,
	"latemoney": o_money, "noencounters": o_noencounters}
REMAKE = {"untilbattle": r_untilbattle}
