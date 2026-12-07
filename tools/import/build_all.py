#!/usr/bin/env python3
"""Build the whole imported game: text, battle, maps and events, merged into one data directory, then checked.

Usage:
	python3 -I tools/import/build_all.py --disasm PS4DISASM [--dump PSIV-DUMP] [--rom ROM]
		[--retranslation dialogue_full.json] [--names names-usa.tsv] [--merge-only] [--no-check]

Runs convert_text.py, convert_battle.py, convert_maps.py, motion/build.py and convert_events.py into their default folders
under source-material/import/, then writes source-material/import/game_full/: the converted areas, scripts,
text, flags, actors, vehicles, hooks and journal (party talk and the guild's jobs), with none of the placeholder
adventure left, and core_data
pointing at source-material/import/core. Last it builds game_cli if needed and runs
`game_cli --check` on the result; the exit code is the check's. tools/import/INTEGRATION.md documents it.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TOOLS = REPO / "tools" / "import"
OUT = REPO / "source-material" / "import"
BUILD = OUT / "build"
FULL = OUT / "game_full"
AUDIO = OUT / "audio"
# The art import's asset directory, and the merged one the sample takes with --assets.
ART = OUT / "assets"
ASSETS_FULL = OUT / "assets_full"
GAME_CLI = REPO / "game" / "build" / "game_cli"

TITLE = "Phantasy Star IV"
# New game (loc_44414): Chaz and Alys in the slots and 500 meseta; Event_GameStart then plays the opening with
# both and leaves Chaz alone at the academy. Each starts at the level of the original's initial stats table, the
# battle import's join levels (`start.lineup` entries with a level, 0.23).
START = {"lineup": ["chaz", "alys"], "level": 1, "money": 500, "items": {}}
# Battle_VictoryMessage: members outside the party share experience until EventFlag_Reunion.
OUTSIDE_EXPERIENCE_UNTIL = "story.reunion"
# Cutscene_Ending runs once EventFlag_ProfoundDarkness is set.
CLEAR_FLAG = "story.profound_darkness"
# MapUpdate_LadeaTwAirCstlMusic: the Ladea Tower's and the Air Castle's entrance maps play Dungeon Arrange 2
# (AdjustMusicIDs) and then set Saved_Sound_Index to MusicID_DungeonArrange2Cont, which every other map of both has
# as its song, so going on into them finds it "playing" and Dungeon Arrange 2 goes on. Those maps keep their own song,
# a music id of its own (the sound driver's track table: DungeonArrange2Cont is the song past its opening), which a
# map load from elsewhere plays (warp_to in the parity runs), and Dungeon Arrange 2 playing counts as it (convert_ui.py's
# field `music_kept`).
# A battle's end plays Saved_Sound_Index (loc_44CA), which those maps keep at the Cont track, and a load the map's own
# song, the Cont track on every map past the entrance: the song comes back without its opening. The Cont track is a
# music id of its own (convert_ui.py's field `music_loops`; a load on the entrance map plays it too).
SONG_LOOPS = {"DungeonArrange2": "DungeonArrange2Cont"}
# FieldObj_Move walks 2 pixels a frame (loc_47AA8 at speed 1, $FFFFECE0), a 16-pixel cell in 8 frames: 133.5 ms at
# 59.92 Hz, in towns, dungeons and the world maps alike; the vehicles take half and a quarter of it. Exact step timing
# keeps the fraction over any distance.
STEP_MS = 133.5
TICK_MS = 11
# game.json fields of the engine (game/README.md, "game.json"), as the original behaves; each a one-line switch.
GAME_RULES = {
	# Interaction_ChkObjects takes the object ahead of the leader; counters are marked in the areas (convert_maps.py).
	"interact": "faced",
	"interact_across": False,
	# FieldRoutine_PlaceName names a map on arrival from the maps its table pairs it with, however the party came
	# (a script's warp too): each area's `arrive_notice` list decides (convert_maps.py, R162).
	"arrive_notice": "always",
	# FieldRoutine_PlaceName holds the field for $78 frames (Window_Update, AnimateTiles and RunMapUpdates alone) before
	# Game_Mode_Routine 0 runs FieldRoutine_Controls, where RunEvents, the steps and the random battles are: counted
	# from the exit, the map's first visible frame (68 frames, PRESENTATION_RULES) and the window's 120.
	"arrive_hold_ms": round((68 + 0x78) * 1000 / 59.92),
	# Win_PlaceName takes its window down early on any held button once $FFFFE200 has counted down to $72 (6 frames after
	# FieldRoutine_PlaceName sets it to $78 on the map's first visible frame); before that a press does nothing.
	"arrive_hold_skip_ms": round((68 + 0x78 - 0x72) * 1000 / 59.92),
	"step_timing": "exact",
	# The scripts' waits count the original's frames, rounded to a hundredth of a second (convert_events.py): a run of
	# them (Cutscene_Ending's picture holds) takes their total, not each one rounded up to the remake's next frame.
	"wait_carry": True,
	# The Talk messages play only from the TALK command (TalkOption_DialogueIDs).
	"party_talk_ambient": False,
	# Every battle outside events is RunRandomBattles' roll; a member who leaves keeps what it wears.
	"random_encounters_everywhere": True,
	"leave_equipment": "keep",
	# RunRandomBattles' only grace is its 10-step countdown after a map load or a battle (the zones' grace_steps 9 and
	# grace_after_battle); the template's 3,000 ms on top blocked about 22 more steps on foot.
	"grace_ms": 0,
	# The original's bag (Inventory, $F410 to $F437) is 40 slots of one item each, no stacks, pieces included
	# (Win_EquipItemList lists the pieces from it): taking one off needs a free slot (loc_5FC48), a two-handed weapon
	# that sends two back needs room for the second (loc_5FB4E). The original saves to 3 files.
	"item_cap": 40,
	# Battle_VictoryMessage caps meseta at 9,999,999.
	"money_cap": 9999999,
	"manual_slots": 3,
	"bag_slots": 40,
	"bag_stacking": "single",
	"bag_counts_equipment": True,
	# FieldRoutine_ItemFound with 40 slots taken (loc_66CA4) opens the chest anyway and offers a swap, a use or giving the
	# find up (Win_ChestItemList and the windows after it), and Battle_CheckItemDrop the same for a drop.
	"bag_full_choice": True,
	# RecoverStats (the inns and the story's rests) heals the Current_Party_Slots members only.
	"rest_heals": "lineup",
	# Event_AddMacro puts a joining member's ATTACK at the end of every macro that has a step only where a handler calls it
	# (convert_events.py's `party add ... macro`); loc_63B3A takes a leaving member's step out.
	"leave_macro_steps": True,
	# Win_ItemUsedMsg and the technique's own: after "<name> is used!" one line for the whole use (HealingTextPtrs,
	# loc_5BDA2), not one per member.
	"field_use_summary": True,
	# Loading a save loads its map, which sets the step countdown ($ECE4) to 10 and the poison and paralysis counts to 0,
	# and stands the members on the leader (loc_53546: Map_Start_Char_Align 0 under Map_Load_Flags bit 1).
	"restart_on_load": True,
	# A map change runs LoadMapObjects, which makes every object anew from the map's object data (position, facing,
	# routine) unless Map_Load_Flags bit 0 (back from a battle), 2 (a cutscene ending on its map) or 3 (an event battle)
	# keeps them: where an event moved an object lasts only until the party leaves the map.
	"actors_return_home": True,
	# ProcessDungeonTeleportData refuses Hinas and the Escapipe where Dungeon_Teleport_Index is 0: no dungeon_exit, no
	# way out.
	"dungeon_exit_fallback": False,
	"autosave": False,
	# MapTransTile_MapChange: a door takes the leader only on a step from a cell that is no door (R161); the maps
	# import marks the edge exits `always`.
	"exit_fires": "from_floor",
	# GameMode_LoadFieldMap after a battle restarts the poison and paralysis step counts and stands the members on the
	# leader; FieldRoutine_VehicleControls never runs the status update (no poison, paralysis wear-off or machine heal
	# aboard); a conveyor belt ride is an event and rolls no battle.
	"restart_after_battle": True,
	# An event's battle sets Map_Load_Flags bit 3 (Event_ClmCenterForcedBattle and the rest), and loc_53546 returns on
	# it before placing the members: they stand where they were (bit 0, a random battle's, stacks them on the leader).
	"event_battle_keeps_trail": True,
	# Character_1 is the leader: an event's Event_MoveCharacter of it walks the party's leader, and the leader stays there
	# (Cutscene_AlysWounded ends with the leader at 33,35, a row below where it walked from).
	"scene_leader_moves": True,
	"field_steps_aboard": False,
	"belt_steps": False,
	# FieldControls_GetInput holds a talk press until the leader's step ends; the townspeople check all five party slots
	# before a step and start it as they decide (FieldObj_NPCMove, 32 frames a cell).
	"interact_after_step": True,
	"actors_avoid_party": True,
	# actor_steps_first (the move starts as the NPC decides) is left off: it cost two screen-pace checks (the first step
	# after a direction press, the followers of a random walk) and no check measures what it fixes.
	"actor_steps_first": False,
	# FieldObj_OnScreenTest: a townsperson's routine moves it (and runs its pause timer) only while its sprite, the
	# position less the camera, is within 32 px of the screen ($60 to $1E0 across, $60 to $180 down, less the
	# sprite table's $80).
	"actors_move_in_view": 32,
	# FieldObj_VehicleMove steps 32 px (two cells); FieldRoutine_VehicleControls has no menu (cancel, speak and camp
	# all get off); Event_GettingOffVehicle steps off only from plain floor.
	"vehicle_step_cells": 2,
	"vehicle_menu": False,
	"vehicle_exit_floor": True,
	# UpdateVehicleCollision checks the 2x2 cells a vehicle moves into, 32 px ahead, and takes the highest collision
	# code among them (UpdateVehicleStandCollision likewise under it): floor 0 < solid 8 < water 9 < sand $A < ice
	# block $B, the only codes on the three world maps.
	"vehicle_body": 2,
	"vehicle_body_order": ["floor", "wall", "water", "soft", "barrier"],
	# The menu (FieldRoutine_Menu, loc_45806) takes the highest collision code of the leader's 2x2 chunk and looks it up
	# in VehicleBoardingFlags: only floor (0), sand ($A) and ice blocks ($B) let ItemAction_LandRover/IceDigger call a
	# vehicle (water 9 the Hydrofoil alone); a map change (1, a town's or spaceport's door) refuses with loc_2AA2C8.
	"vehicle_call_off_exits": True,
	# loc_5A99E walks an object by x_step_constant and y_step_constant (16.16 pixels a frame) for d2 + 1 frames: scenes
	# nudge figures by a few pixels, which convert_events.py writes as fractions of a cell.
	"sub_cell_moves": True,
	# The battle setup clears Battle_Priority and skips loc_B62A (the preemptive and ambush roll) while
	# Vehicle_Index is set: a battle aboard always opens normally.
	"vehicle_opening": "normal",
	# Map_Start_Char_Align (byte 9 of each transition record) puts the members on the leader's cell after most exits
	# and behind it after north-facing doors; one rule for all is `stacked`, the rule of most (INTEGRATION.md, 71).
	"followers_arrive": "stacked",
	# After a battle, a load, a return to a town or the new game the members stand on the leader's cell (R185).
	"followers_arrive_other": "stacked",
	# Arriving through a building's door, the member behind the leader stands on the door's own cell (R189).
	"followers_on_exits": True,
	# Event_MoveCamera scrolls from where the camera stands, a camera a scene left off the leader included
	# (Event_AlysFound's move back to Character_1), so a `camera reset` takes the cells from the view.
	"scene_camera_from_view": True,
	# loc_5797E: Demi and Wren regain 1 HP a step; a fallen one keeps its death bit.
	"machine_step_heal": 1,
	"machine_step_heal_fallen": "off",
}
STAFF_ROLL_MUSIC = "music.staff_roll"
VICTORY_MUSIC = "music.winners"
VICTORY_FANFARE_IN_DATA = True
# A game.json flag entry's reset kind (R146): cleared whenever the party enters an area.
FLAG_RESET = ("reset", "area")
# The engine's next rules pass froze these names; NEXT_PUSH turns them on once game_cli --check accepts them:
# an exit's cue on leaving (the events import's stairs exits) and hard music cuts (the original cuts).
NEXT_PUSH = True
EXIT_SOUND = "sound"
MUSIC_FADE_MS = ("fade_ms", 0)
# presentation: a new profile starts at the original's flashing. On an exit the original's first visible frame of the new
# map comes 68 frames after the map changes (Genesis Plus GX from the principal state through six Academy and Piata
# exits: PalFadeOut_ClrSpriteTbl black on the 13th frame, then RefreshMap black 32 to 67 frames, 55 most often, then
# Pal_FadeIn). The hold is what is left after the 14-frame fade-out (convert_ui.py's `map_fade_out_ms`), on a save's
# load too. Each area gives its own by what its load decompresses (convert_maps.py's AREA_LOAD_HOLD); this is the rest's.
PRESENTATION_RULES = {"flash_default": "original", "map_load_hold_ms": round((68 - 14) * 1000 / 59.92), "map_load_hold_on_load": True}
# The original's MESSAGE and BTL SPD settings: five cursor positions each, the third at a new game (loc_44414). A
# character waits Message_Speed frames plus one (RunText), and a battle message (speed + 1) * 12 frames ($FFFFEE66),
# as a percentage of the default's 36. The labels are text keys (`ui.text_speed.<id>`, `ui.battle_speed.<id>`).
OPTION_LEVELS = {
	"text_speed": {"levels": [{"id": str(n + 1), "value": round(60 / (n + 1))} for n in range(5)], "default": "3"},
	"battle_speed": {"levels": [{"id": str(n + 1), "value": round(100 * 36 / (12 * (n + 1)))} for n in range(5)], "default": "3"},
}
# The chest window's line as a notice before the find (`game.chest_opened.<kind>`); on once the text import writes
# a text for every chest kind the maps import uses.
CHEST_OPENED_NOTICE = True
# Sounds outside events: the chest's (loc_66B34), the travel items' on their message (Win_ItemTeleportMsg) and the
# techniques' (Win_TechTeleportMsg), and the engine sound each step aboard (loc_579FA: the Hydrofoil's own, the Land
# Rover's for the other vehicles); boarding and leaving play none. The engine sound is a special effect, which the
# driver starts over on each write (PlaySpecialSFX clears its track) and whose track loops one note: one sound restarted
# every step, stopped (Sound_StopSpcSFX) at the first step boundary the vehicle stands at (`move_restart`).
FIELD_SOUNDS = {
	"chest": "sfx_chest_opened",
	"travel": {"town": "sfx_telepipe", "dungeon_exit": "sfx_telepipe"},
	"travel_things": {"ryuka": "sfx_teleport", "hinas": "sfx_teleport"},
	"vehicles": {"land_rover": {"move": "sfx_land_rover", "move_restart": True}, "ice_digger": {"move": "sfx_land_rover", "move_restart": True},
		"hydrofoil": {"move": "sfx_hydrofoil", "move_restart": True}},
}


def fail(message):
	sys.exit(f"build_all: {message}")


def load(path):
	return json.loads(Path(path).read_text(encoding="utf-8"))


def dump(path, value):
	Path(path).write_text(json.dumps(value, indent="\t", ensure_ascii=False) + "\n", encoding="utf-8")


def run(cmd, log):
	print("$ " + " ".join(str(c) for c in cmd), flush=True)
	with open(log, "w", encoding="utf-8") as fh:
		res = subprocess.run([str(c) for c in cmd], cwd=REPO, stdout=fh, stderr=subprocess.STDOUT)
	if res.returncode != 0:
		fail(f"{cmd[2] if len(cmd) > 2 else cmd[0]} failed ({res.returncode}); see {log}")


def base_game(battle_game, dest):
	"""The battle import's game directory without the placeholder adventure: no areas, scripts, actors, flags,
	journal entries, cameras, portraits, animations or music, and only the game's own text keys."""
	if dest.exists():
		shutil.rmtree(dest)
	for sub in ("text", "areas", "events"):
		(dest / sub).mkdir(parents=True)
	config = load(battle_game / "game.json")
	config.update({
		"title": TITLE, "areas": [], "events": [], "actors": [], "nameless_actors": [], "flags": [], "journal": "journal.json",
		"glossary": "text/glossary.txt", "bosses": [], "vehicles": [],
		"languages": [{"code": "en", "strings": "text/en.strings", "text": "text/en.json"}],
	})
	config.pop("clear_flag", None)
	config.pop("outside_experience_until", None)
	presentation = config.get("presentation", {})
	config["presentation"] = {
		"audio": [],
		"layouts": presentation.get("layouts", []),
		"durations": [d for d in presentation.get("durations", []) if "subject" not in d],
	}
	config["start"] = dict(config["start"], **START)
	joins = config.get("join_levels", {})
	config["start"]["lineup"] = [{"id": m, "level": joins[m]} if m in joins else m for m in START["lineup"]]
	dump(dest / "game.json", config)
	dump(dest / "journal.json", {"objectives": [], "jobs": [], "encyclopedia": [], "party_talk": []})
	(dest / "text" / "glossary.txt").write_text(
		"# Name glossary of the imported game. Empty: the shipped names are the text as it is (tools/import/INTEGRATION.md).\n"
		"# id | shipped name | restored name | reason\n", encoding="utf-8")
	# The game's own keys come from the placeholder's table as well, so a battle import older than the game code
	# still gives every key the game and the sample ask for.
	text = load(REPO / "game" / "data" / "text" / "en.json")["text"]
	text.update(load(battle_game / "text" / "en.json")["text"])
	# The menu words the original's windows name and the keepers' lines (convert_text.py's ui.json), and the
	# notices in the cartridge's words (its en.json), replace the placeholder's.
	if (OUT / "text" / "ui.json").exists():
		text.update(load(OUT / "text" / "ui.json")["text"])
	if (OUT / "text" / "en.json").exists():
		text.update({k: v for k, v in load(OUT / "text" / "en.json")["text"].items() if k.startswith("game.")})
	keep = {k: v for k, v in text.items() if k.startswith(("game.", "ui.")) and not k.startswith("ui.track.")}
	# The element names and the item and equipment descriptions are the battle import's.
	keep.update({k: v for k, v in load(battle_game / "text" / "en.json")["text"].items() if k.startswith(("name.element.", "desc."))})
	dump(dest / "text" / "en.json", {"text": keep})
	(dest / "text" / "en.strings").write_text("language en\n", encoding="utf-8")
	if (battle_game / "text" / "glyphs_en.txt").exists():
		shutil.copyfile(battle_game / "text" / "glyphs_en.txt", dest / "text" / "glyphs_en.txt")


def link_or_copy(src, dst):
	try:
		os.link(src, dst)
	except OSError:
		shutil.copy2(src, dst)


def merge_assets():
	"""One asset directory from the art import's and the audio import's: their manifests merged (lists joined, a
	later entry of the same kind and id replacing an earlier one; objects merged) and their files linked in."""
	if ASSETS_FULL.exists():
		shutil.rmtree(ASSETS_FULL)
	ASSETS_FULL.mkdir(parents=True)
	merged = {"version": 1}
	sources = []
	for folder, files in ((ART, None), (AUDIO, ["audio"])):
		if not (folder / "assets.json").exists():
			continue
		sources.append(folder.name)
		manifest = load(folder / "assets.json")
		for key, value in manifest.items():
			if key == "version":
				continue
			if isinstance(value, list):
				entries = merged.setdefault(key, [])
				ids = {(e.get("kind"), e.get("id")) for e in value if isinstance(e, dict) and "id" in e}
				entries[:] = [e for e in entries if not (isinstance(e, dict) and (e.get("kind"), e.get("id")) in ids)] + value
			elif isinstance(value, dict):
				merged.setdefault(key, {}).update(value)
			else:
				merged[key] = value
		# The audio import's folder also holds its build, catalog and report; only audio/ is assets.
		for item in (files or [p.name for p in folder.iterdir() if p.name != "assets.json"]):
			src = folder / item
			if src.is_dir():
				shutil.copytree(src, ASSETS_FULL / item, copy_function=link_or_copy, dirs_exist_ok=True)
			elif src.exists():
				link_or_copy(src, ASSETS_FULL / item)
	dump(ASSETS_FULL / "assets.json", merged)
	return sources


def finish(full, events_out):
	"""Run-event and new-game hooks and the step time into the areas; the game.json fields only the whole game knows."""
	config = load(full / "game.json")
	hooks = load(events_out / "hooks.json").get("run_hooks", {})
	added = 0
	for area, extra in hooks.items():
		path = full / "areas" / f"{area}.json"
		if not path.exists():
			continue
		data = load(path)
		have = {h["id"] for h in data.get("hooks", [])}
		for h in extra:
			if h["id"] in have:
				fail(f"hook id {h['id']} used twice in {area}")
			have.add(h["id"])
		data["hooks"] = data.get("hooks", []) + extra
		added += len(extra)
		dump(path, data)
	sounds = load(events_out / "hooks.json").get("exit_sounds", {}) if NEXT_PUSH else {}
	# Markers the events' warps land on where the maps import put none (convert_events.py, hooks.json markers_needed).
	markers = load(events_out / "hooks.json").get("markers_needed", {})
	# The map's MusicID as one track id per song: GameMode_LoadFieldMap and MapTrans_StopMusic leave the music alone when
	# the next map's song is the one playing, so the same id keeps it going across areas.
	extras = load(OUT / "areas" / "meta" / "extras.json")
	area_tracks = set()
	for path in (full / "areas").glob("*.json"):
		data = load(path)
		data["step_ms"] = STEP_MS
		for spec in markers.get(path.stem, []):
			name, x, y = spec.split()
			data.setdefault("markers", {}).setdefault(name, [int(x), int(y)])
		song = extras.get(path.stem, {}).get("music", "")
		if re.fullmatch(r"[A-Za-z0-9]+", song):
			data["music"] = "music." + re.sub(r"[^a-z0-9]+", "_", re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", song).lower()).strip("_")
			area_tracks.add(data["music"])
		for found in sounds.get(path.stem, []):
			for e in data.get("exits", []):
				if e["at"] == found["at"] and e["to"] == found["to"]:
					e[EXIT_SOUND] = found["sound"]
		dump(path, data)
	# Event battles without Map_Load_Flags bit 3 (convert_events.py): the members stand on the leader after them.
	stacking = load(events_out / "game_events.json").get("stacking_battles", [])
	if stacking:
		config["event_battles_stack_trail"] = stacking
	# Actors a flag hides wherever a script left them (R194): their game.json entries carry the talk point's flags.
	actor_flags = load(events_out / "game_events.json").get("actor_flags", {})
	for k, a in enumerate(config["actors"]):
		entry = {"id": a} if isinstance(a, str) else a
		if entry["id"] in actor_flags:
			config["actors"][k] = {**entry, **actor_flags[entry["id"]]}
	# Objects the events make in slots their maps leave empty (convert_events.py, made_objects.json): nameless actors at
	# home, shown by their flag.
	listed = {a if isinstance(a, str) else a["id"] for a in config["actors"]}
	made = [a for a in load(events_out / "game_events.json").get("made_actors", []) if a["id"] not in listed]
	config["actors"] += made
	config["nameless_actors"] = sorted(set(config.get("nameless_actors", [])) | {a["id"] for a in made})
	# Map objects a handler moves or turns that the maps import made no actor (convert_events.py PROMOTE_MOVED_OBJECTS):
	# nameless actors at home on the object's cell, hidden by the object's own flags.
	listed = {a if isinstance(a, str) else a["id"] for a in config["actors"]}
	moved = [a for a in load(events_out / "game_events.json").get("moved_actors", []) if a["id"] not in listed]
	config["actors"] += moved
	config["nameless_actors"] = sorted(set(config.get("nameless_actors", [])) | {a["id"] for a in moved})
	config["tick_ms"] = TICK_MS
	config.update(GAME_RULES)
	config["presentation"].update(PRESENTATION_RULES)
	config["presentation"]["sounds"] = FIELD_SOUNDS
	config["presentation"]["options"] = OPTION_LEVELS
	table = load(full / "text" / "en.json")
	texts = table["text"]
	# The settings windows show the levels as the cursor's five positions: their numbers, unless the text import words them.
	for setting, o in OPTION_LEVELS.items():
		for level in o["levels"]:
			texts.setdefault(f"ui.{setting}.{level['id']}", level["id"])
	dump(full / "text" / "en.json", table)
	kinds = {c.get("kind") for path in (full / "areas").glob("*.json") for c in load(path).get("chests", [])} - {None}
	opened = [f"game.chest_opened.{k}" for k in sorted(kinds)]
	config["presentation"]["chest_opened_notice"] = CHEST_OPENED_NOTICE and all(k in texts for k in opened)
	if CHEST_OPENED_NOTICE and not config["presentation"]["chest_opened_notice"]:
		print(f"chest opened notice off until the text table has {', '.join(k for k in opened if k not in texts)}")
	def music_id(song):
		return "music." + re.sub(r"[^a-z0-9]+", "_", re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", song).lower()).strip("_")
	loops = {music_id(loop) for song, loop in SONG_LOOPS.items() if music_id(song) in area_tracks}
	played = {FIELD_SOUNDS["chest"], *FIELD_SOUNDS["travel"].values(), *FIELD_SOUNDS["travel_things"].values()} | {
		v["move"] for v in FIELD_SOUNDS["vehicles"].values()} | area_tracks | loops
	config["presentation"]["audio"] = sorted(set(config["presentation"]["audio"]) | played)
	if NEXT_PUSH:
		config["presentation"].setdefault("music", {})[MUSIC_FADE_MS[0]] = MUSIC_FADE_MS[1]
	# A won battle's fanfare (the results routine plays MusicID_Winners) is music, as the original's Sound_Index write is;
	# the sample's `victory` cue stays silent in the audio manifest, so it plays once.
	if VICTORY_FANFARE_IN_DATA:
		config["presentation"].setdefault("music", {})["victory"] = VICTORY_MUSIC
		if VICTORY_MUSIC not in config["presentation"]["audio"]:
			config["presentation"]["audio"] = sorted(config["presentation"]["audio"] + [VICTORY_MUSIC])
	# The staff roll the ending plays (convert_text.py's credits), to its music (Cutscene_Ending).
	credits = load(OUT / "text" / "keymap.json").get("credits")
	if credits:
		config["credits"] = {credits["id"]: {"music": STAFF_ROLL_MUSIC, "entries": credits["entries"]}}
	flags = set(config["flags"])
	for flag in (OUTSIDE_EXPERIENCE_UNTIL, CLEAR_FLAG):
		if flag not in flags:
			fail(f"{flag} is not among the converted flags")
	config["outside_experience_until"] = OUTSIDE_EXPERIENCE_UNTIL
	# The new game's Town_Flags: those towns are on the return list before the party enters them (R190).
	config["start_towns"] = [town for town, _ in load(OUT / "areas" / "meta" / "game_areas.json").get("start_towns", [])]
	config["clear_flag"] = CLEAR_FLAG
	config["core_data"] = os.path.relpath(OUT / "core", full)
	# Track titles for the sample's sound test, from the MusicID name.
	table = load(full / "text" / "en.json")
	for audio in config["presentation"]["audio"]:
		words = re.sub(r"^(music\.|sfx_)", "", audio).replace("_", " ")
		table["text"].setdefault(f"ui.track.{audio}", re.sub(r"\b[a-z]", lambda m: m.group(0).upper(), words))
	dump(full / "text" / "en.json", table)
	dump(full / "game.json", config)
	return added


def story_flag(symbol):
	"""convert_events.py's name of an EventFlag_ constant."""
	name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", symbol.split("_", 1)[1])
	return "story." + re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def write_journal(full):
	"""journal.json from convert_text.py's key map: the Talk command's messages as party talk sets and the Hunters'
	Guild requests as jobs. The original has no quest log, objectives or encyclopedia, so those stay empty."""
	keymap = load(OUT / "text" / "keymap.json")
	config = load(full / "game.json")
	strings = {ln.split("=", 1)[0].strip() for ln in (full / "text" / "en.strings").read_text(encoding="utf-8").splitlines()
		if "=" in ln and not ln.startswith("#")}
	flags = set(config["flags"])
	added = []

	def flag(symbol):
		name = story_flag(symbol)
		if name not in flags:
			flags.add(name)
			added.append(name)
		return name

	def lines(ref):
		says = [op for op in keymap["messages"][ref]["ops"] if op["op"] == "say"]
		missing = [op["key"] for op in says if op["key"] not in strings]
		if missing:
			fail(f"party talk {ref}: {', '.join(missing)} not in {full / 'text' / 'en.strings'}")
		return [{"speaker": op["speaker"], "text": op["key"]} for op in says]

	# Win_TalkDialogue plays the message of the first flag of TalkOption_DialogueIDs that is set, message 0 when
	# none is. Every set holds from its flag on with one bound, so among those that hold the first listed wins, as
	# the table's order does; the one with no flag has no bound and loses to all of them. On its one map, until
	# its flag, Win_TalkDialogue plays its own message: an area set, which beats the others.
	talk = []
	area = keymap.get("talk_area")
	if area:
		area_id = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", area["map"]).lower()
		if f"areas/{area_id}.json" not in config["areas"]:
			fail(f"the Talk command's map {area['map']} is no area ({area_id})")
		talk.append({"id": f"talk_{area['talk_id']:02x}", "area": area_id, "until": flag(area["until"]), "lines": lines(area["message"])})
	for gate in keymap["talk_gates"]:
		talk.append({"id": f"talk_{gate['talk_id']:02x}", "after": flag(gate["flag_name"]), "lines": lines(gate["message"])})
	talk.append({"id": "talk_00", "lines": lines(keymap["talk_default"])})

	jobs = []
	for job in keymap.get("guild_jobs", []):
		if job["title"] not in strings:
			fail(f"job title {job['title']} not in {full / 'text' / 'en.strings'}")
		entry = {"id": job["id"], "title": job["title"], "available": flag(job["available"]), "accepted": flag(job["accepted"]),
			"completed": flag(job["completed"])}
		if "missed" in job:
			entry["missed"] = flag(job["missed"])
		jobs.append(entry)

	dump(full / "journal.json", {"objectives": [], "jobs": jobs, "encyclopedia": [], "party_talk": talk})
	if added:
		config["flags"] = sorted(flags)
		dump(full / "game.json", config)
	return len(talk), len(jobs), added


def reset_flags(full, areas):
	"""The flags the maps import clears whenever the party enters an area (its sliding doors, MAPS.md): game.json
	`flags` entries {"id", "reset": "area"}. Written last, since the steps before read the flags as names."""
	resets = set(load(areas / "meta" / "game_areas.json").get("reset_flags", []))
	# The flags of the objects events make, gone once the map loads again (convert_events.py).
	resets |= {a["require_flag"] for a in load(OUT / "events" / "game_events.json").get("made_actors", [])}
	if not resets:
		return 0
	config = load(full / "game.json")
	config["flags"] = [{"id": f, FLAG_RESET[0]: FLAG_RESET[1]} if f in resets else f for f in config["flags"]]
	dump(full / "game.json", config)
	return len(resets)


def placeholder_left(full, battle_game):
	"""Names of the placeholder adventure still in the merged directory."""
	old = load(battle_game / "game.json")
	names = set(old["actors"]) | set(old["flags"]) | {Path(a).stem for a in old["areas"]}
	names |= {Path(e).stem for e in old["events"]}
	text = (full / "game.json").read_text(encoding="utf-8")
	left = sorted(n for n in names if re.search(rf'"{re.escape(n)}"(?!\s*:)', text))
	left += [str(p.relative_to(full)) for p in (full / "areas").glob("*.json") if p.stem in names]
	left += [str(p.relative_to(full)) for p in (full / "events").glob("*.ev")]
	return left


def main():
	ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
	ap.add_argument("--dump", type=Path, default=Path.home() / "opencode" / "psiv-dump", help="psiv-dump checkout")
	ap.add_argument("--disasm", type=Path, required=True, help="community disassembly (ps4disasm)")
	ap.add_argument("--rom", type=Path, default=Path(os.environ["PSIV_ROM"]) if os.environ.get("PSIV_ROM") else REPO / "source-material" / "usa" / "psiv-usa.md")
	ap.add_argument("--retranslation", type=Path, help="dialogue_full.json of the retranslation project, for convert_text.py")
	ap.add_argument("--names", type=Path, help="names-usa.tsv, for convert_text.py's glossary")
	ap.add_argument("--merge-only", action="store_true", help="skip the text and battle converters and the first maps run")
	ap.add_argument("--no-audio", action="store_true", help="skip convert_audio.py; merge the audio already rendered")
	ap.add_argument("--no-art", action="store_true", help="skip convert_assets.py and convert_ui.py; merge the art already drawn")
	ap.add_argument("--no-motion", action="store_true", help="skip motion/build.py; the maps and art read the motion.json already decoded, if any")
	ap.add_argument("--builtin", type=Path, help="the sample's --export-placeholders directory, for convert_ui.py")
	ap.add_argument("--no-check", action="store_true")
	args = ap.parse_args()

	if not args.rom.exists():
		fail(f"no ROM at {args.rom}; pass --rom or set PSIV_ROM")
	BUILD.mkdir(parents=True, exist_ok=True)
	logs = BUILD / "logs"
	logs.mkdir(exist_ok=True)
	py = [sys.executable, "-I"]
	handoff = args.dump / "out" / "handoff"
	core, text, areas, events = OUT / "core", OUT / "text", OUT / "areas", OUT / "events"

	if not args.merge_only:
		cmd = py + [TOOLS / "convert_text.py", "--dump", handoff, "--disasm", args.disasm, "--rom", args.rom, "--force"]
		if args.retranslation:
			cmd += ["--retranslation", args.retranslation]
		if args.names:
			cmd += ["--names", args.names]
		run(cmd, logs / "text.log")
		run(py + [TOOLS / "convert_battle.py", "--dump", handoff, "--rom", args.rom], logs / "battle.log")
		run(py + [TOOLS / "convert_maps.py", "--dump", args.dump, "--disasm", args.disasm, "--rom", args.rom,
			"--core", core, "--text", text], logs / "maps.log")

	# The field motion (motion/build.py) needs the maps' extras; the maps scratch run (walkers, platforms) and the art
	# (palette tracks, layers, belts, streamed tiles) read its motion.json.
	if not args.no_motion:
		if (areas / "meta" / "extras.json").exists():
			run(py + [TOOLS / "motion" / "build.py"], logs / "motion.log")
		else:
			print("motion/build.py skipped: no maps extras yet (run without --merge-only once)")

	battle_game = OUT / "game"
	base_game(battle_game, BUILD / "base")
	# The events scratch adds the areas, text, scripts, flags, actors, audio and vehicles; the maps scratch over
	# it adds the map events and the maps' own hooks, whose ids match the scripts' names.
	run(py + [TOOLS / "convert_events.py", "--dump", args.dump, "--disasm", args.disasm, "--rom", args.rom,
		"--core", core, "--text", text, "--areas", areas, "--out", events, "--force",
		"--scratch", BUILD / "game_ev", "--game-data", BUILD / "base"], logs / "events.log")
	run(py + [TOOLS / "convert_maps.py", "--dump", args.dump, "--disasm", args.disasm, "--rom", args.rom,
		"--core", core, "--text", text, "-o", areas, "--game-data", BUILD / "game_ev", "--scratch", FULL], logs / "maps_scratch.log")
	added = finish(FULL, events)
	talk, jobs, journal_flags = write_journal(FULL)
	resets = reset_flags(FULL, areas)
	left = placeholder_left(FULL, battle_game)
	if left:
		fail(f"placeholder content left in {FULL}: {', '.join(left)}")
	# Every game.* and ui.* key of the engine's own table, so a key a newer engine asks for never stops the start.
	engine = {k: v for k, v in load(REPO / "game" / "data" / "text" / "en.json")["text"].items()
		if k.startswith(("game.", "ui.")) and not k.startswith("ui.track.")}
	table = load(FULL / "text" / "en.json")["text"]
	missing = sorted(set(engine) - set(table))
	if missing:
		fail(f"engine text keys missing from {FULL / 'text' / 'en.json'}: {', '.join(missing)}")
	print(f"engine text keys: {len(engine)}, {sum(table[k] == v for k, v in engine.items())} in the engine's wording")
	config = load(FULL / "game.json")
	print(f"wrote {FULL}: {len(config['areas'])} areas, {len(config['events'])} script files, {len(config['flags'])} flags, "
		f"{len(config['actors'])} actors, {len(config['vehicles'])} vehicles, {added} run-event and new-game hooks, "
		f"{talk} party talk sets, {jobs} jobs" + (f" (flags only the journal names: {', '.join(journal_flags)})" if journal_flags else ""))

	# The audio manifest covers the ids game_full uses, so it is made after it.
	if not args.no_audio:
		run(py + [TOOLS / "convert_audio.py", "--disasm", args.disasm, "--rom", args.rom, "--game", FULL, "--out", AUDIO],
			logs / "audio.log")
	# The art import draws the areas game_full has; the UI import then writes its layout files into the same folder.
	if not args.no_art:
		run(py + [TOOLS / "convert_assets.py", "--dump", args.dump, "--disasm", args.disasm, "--rom", args.rom,
			"--data", FULL, "-o", ART], logs / "assets.log")
		if args.builtin:
			run(py + [TOOLS / "convert_ui.py", "--builtin", args.builtin, "-o", ART, "--disasm", args.disasm, "--core", core], logs / "ui.log")
		else:
			print("convert_ui.py skipped: pass --builtin (the sample's --export-placeholders directory)")
	sources = merge_assets()
	print(f"wrote {ASSETS_FULL}: {', '.join(sources) or 'no asset directory found'}")

	if args.no_check:
		return 0
	if not GAME_CLI.exists():
		subprocess.run(["make", "-C", str(REPO / "game")], check=True)
	print(f"$ {GAME_CLI.relative_to(REPO)} --check {FULL.relative_to(REPO)}", flush=True)
	return subprocess.run([str(GAME_CLI), "--check", str(FULL)], cwd=REPO).returncode


if __name__ == "__main__":
	sys.exit(main())
