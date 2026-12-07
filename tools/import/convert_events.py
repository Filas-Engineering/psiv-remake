#!/usr/bin/env python3
"""Convert the Phantasy Star IV (USA) event logic into the remake's event scripts.

Usage:
	python3 -I tools/import/convert_events.py --dump PSIV-DUMP --disasm PS4DISASM
		[--text DIR] [--areas DIR] [--core DIR] [--rom ROM] [--out DIR] [--force]

Reads the dialogue logic that convert_text.py left in its key map (flag
branches, yes/no questions, flag sets, event calls), the event, cutscene and
run-event handlers of the community disassembly, the map objects and
interaction areas of convert_maps.py, and the battle import's ids. Writes, to
--out (default source-material/import/events, which git ignores):

	events/*.ev       the scripts
	game_events.json  the events, flags, actors and audio ids for game.json
	hooks.json        run_hooks (the run-event triggers and the new game's
	                  opening, per area), a proposed talk point placement,
	                  and the markers the warps need
	entries.txt       the events the game starts itself, for event_cli lint
	report.txt        counts, and every construct left as a NOTE comment

tools/import/EVENTS.md documents the mapping. The output holds game text
references and logic taken from the ROM, so the script refuses an output
folder that git tracks.
"""
import argparse
import ast
import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

CHARACTERS = ["chaz", "alys", "hahn", "rune", "gryz", "rika", "demi", "wren", "raja", "kyra", "seth"]
TALK_TREES = (31, 32)
ANSWER_FLAG = "ui.answered_yes"
# A `face` toward a character turns the actor toward the party's leader (game/README.md, "Actors").
FACED_LEADER = "chaz"
# Never set: a branch on a condition scripts cannot test stays in the script, behind this flag, so it reads
# as "not taken" while its target code stays for a person to finish.
UNKNOWN_FLAG = "import.unknown_condition"
# The converter's variable: the party's size counted for a slot test.
PARTY_SIZE_VAR = "import.party_size"
# Collision codes Saved_Tile_Collision_Standing holds, as the `tile` condition's terrain (R147).
TILE_TERRAIN = {0: "floor", 1: "floor", 9: "water", 0xA: "soft", 0xB: "barrier", 0xC: "counter"}

# The vehicles the events give as items (ItemID_ name -> the battle import's vehicle id), and the world each one
# runs on (TileCollLandRoverPtrs and the rest: the Land Rover and the Hydrofoil on Motavia, the Ice Digger on
# Dezolis), with the spaceport whose world-map door it waits at when the event leaves the party elsewhere.
VEHICLES = {"LandRover": "land_rover", "IceDigger": "ice_digger", "HydroFoil": "hydrofoil"}
VEHICLE_WORLDS = {"land_rover": "motavia", "ice_digger": "dezolis", "hydrofoil": "motavia"}
VEHICLE_HOMES = {"motavia": "mota_spaceport", "dezolis": "dezo_spaceport"}
# Field rules per vehicle (TileCollLandRoverPtrs, TileCollIceDiggerPtrs, TileCollHydrofoilPtrs): every vehicle
# crosses collision 0 and sand ($A, soft ground), the Hydrofoil water (9), and the Ice Digger breaks ice blocks
# ($B, a barrier) through TileColl_IceBlock, which changes only the loaded layout, so they are back on the next
# entry. Each is called by its item, used from the menu outdoors. FieldObj_VehicleMove moves 4 pixels a frame, the
# Hydrofoil 8 (loc_47C28), against the walk's 2 (loc_47AA8).
VEHICLE_FIELD = {
	"land_rover": {"crosses": ["floor", "soft"], "speed_percent": 200},
	"ice_digger": {"crosses": ["floor", "soft"], "breaks": ["barrier"], "breaks_for_good": False, "speed_percent": 200},
	"hydrofoil": {"crosses": ["floor", "soft", "water"], "speed_percent": 400},
}
# Zio's first battle (event battle 4) ends on Zio's third turn (EnemyAttack_Zio3: Mag.Barrir, a scripted move,
# then the end of the battle), not by either side falling: rounds before the scripted end. It opens Enemy first, so
# Zio's third turn falls in round 3; the remake ends at that round's end.
STORY_LOSSES = {4: 3}
# EnemyInit_Zio, EnemyInit_DarkForce1, EnemyInit_CarnivorousTree, EnemyInit_ProfoundDarkness1 and
# EnemyInit_DarkForce2 set $EE87, and loc_B62A then sets Battle_Priority to Enemy first even for an event battle.
ENEMY_FIRST_BATTLES = {4, 9, 10, 17, 26}
# The event that ends the story and the credits id it rolls (convert_text.py's CREDITS_ID).
ENDINGS = {"Cutscene_Ending": "staff_roll"}
END_GAME = "end game"
BATTLE_OPENING_ENEMY_FIRST = "opening enemy_first"
# Events that walk each party member to a seat from a table of characters and end at once when a member has no
# seat (Event_GettingLandRover, loc_6E0D2: Chaz, Gryz, Rika and Demi): the scan's branches, up to the label the
# scan leaves by, become a `party` test.
PARTY_SCANS = {"Event_GettingLandRover": (["chaz", "gryz", "rika", "demi"], "l_loc_6defc")}

# Interaction_DisplayDialogue (loc_58934): shared trees for interaction areas, by World_Index.
WORLD_TREES = {"motavia": 28, "dezolis": 30}
WORLD_TREE_OTHER = 30
MOTAVIA_HIGH_TREE = 29  # World 0, message index $7F and up
# The world maps' areas (Map_Motavia, Map_Dezolis, Map_Rykros).
WORLD_MAP_AREAS = {"motavia", "dezolis", "rykros"}

# Routines that only draw, wait for the next frame or move data around: no script command.
ENGINE = {
	"AnimateTiles", "DMAPlane_A_VInt", "DMAPlane_B_VInt", "DMAPlanes_VInt", "EniDecomp", "Event_GetCharacter",
	"Field_BuildSprites", "Field_LoadObject", "Field_LoadSprites", "Field_UpdateObjects", "GetChunkAndCollision",
	"GetMapLayoutOffset", "InitVRAMAndCRAM", "KosDecomp", "LoadVRAMAddressFromTileNumber", "LoadWindowTiles",
	"Map_LoadChunks", "NemDecomp", "NemDecomp_ToRAM", "PlaneMapToRAM", "RefreshPlaneBG", "RefreshPlaneFG",
	"RefreshTilesAsYouMoveBG", "RefreshTilesAsYouMoveFG", "ReorderInventory", "RunMapUpdates", "RunSingleObject",
	"UpdateCameraXPosBG", "UpdateCameraXPosFG", "UpdateCameraYPosBG", "UpdateCameraYPosFG", "UpdateCharElems",
	"UpdateCharModStats", "VInt_Prepare", "Window_Create", "Window_Destroy", "Pal_IncreaseTone",
	"Win_UpdateCursorUpDown", "CalcPartyNumber", "ClearPlanes_A_B_Buf", "GetPlaneAOffset", "GetMapLayoutChunkBG",
	"QueueDMACommands", "VDP_EnableDisplay", "InitWindowCursor", "loc_5B0D2", "loc_63B3A",
}
# Pal_FadeIn and PalFadeOut_ClrSpriteTbl move every colour channel one level a frame until it is there: 14 levels
# and the frame that finds nothing left, 15 frames at 59.92 Hz.
FADE_SECONDS = 0.25
# Pal_IncreaseTone and loc_58666 move each channel by 2 of its $E every 4th frame (Main_Frame_Count & 3).
WHITE_STEP_FRAMES = 4
WHITE_STEPS = 7
# Event_Recovery's palette pulse: loc_6D3BA raises the red and green of Palette_Table_Buffer's first $1F + 1 colours
# (palette lines 0 and 1, the map's planes) by 2 of $E every 4th frame for 16 frames (4 steps, 8 of 14 levels: 146 of
# 255, blue left as it is) and loc_6D40A takes them back toward Palette_Table_Buffer_2 the same way; a tint fade out and
# in. The sprites' lines 2 and 3 keep their colours, so the tint is a `map` one: the people on the map are left out.
PALETTE_TINTS = {
	"loc_6D3BA": "fade out 0.27 tint 146 146 0 map",
	"loc_6D40A": "fade in 0.27 tint 146 146 0 map",
}
# A table-driven camera shake's repeated sound: the driver restarts it every 4th frame, which a player of whole
# effects would stack; one play a half second stands in for it.
SHAKE_SOUND_SECONDS = 0.5
# Routines that wait d0 + 1 frames.
WAITS = {"DoMainUpdatesLoop", "DoMapUpdateLoop", "DoMapUpdate_DMAPlane_A_Loop", "DoMapUpdate_DMAPlanes_Loop",
	"DoDMAPlanesLoop", "VInt_PrepareLoop", "DoMapUpdate_JoypadLoop"}
# Presentation the scripts cannot name yet: no actor, camera or panel ids exist for the original's objects.
PRESENTATION = {
	"Event_UpdateObjFacing": "face", "Event_MoveCharacter": "move", "Event_MoveObject": "move",
	"Event_MoveObjectStatic": "move", "Event_MoveCamera": "camera", "Event_OverlapCharacters": "move",
	"Panel_Create": "panel", "Panel_Destroy": "panel", "Panel_DestroyAll": "panel",
	# Unnamed helpers of the disassembly.
	"loc_5A97C": "move", "loc_5A99E": "move", "loc_5B0C0": "hide",
	"loc_58666": "palette", "loc_5B168": "palette", "loc_5B1B8": "palette", "loc_5B222": "palette",
	"loc_5B26E": "palette", "loc_5B2BE": "palette", "loc_5B30E": "palette",
}
# Script commands the engine has announced but not shipped. Each is None until it lands; then the value is the
# command's template and the converter emits it in place of the NOTE it writes today.
# The engine's next rules pass froze these names; NEXT_PUSH turns them on once game_cli --check accepts them.
NEXT_PUSH = True
PRESENTATION_PICTURES = "pictures"
PROLOGUE_PICTURE = "prologue_bg"
NEXT_PUSH_COMMANDS = {
	"picture_show": "picture show {name}",  # Panel_Create
	"picture_hide": "picture hide",  # Panel_Destroy: the top picture
	"picture_clear": "picture clear",  # Panel_DestroyAll
	"camera_to": "camera to {x} {y}",  # Event_MoveCamera
}
ENGINE_NEXT = {
	"face_direction": "face {actor} {direction}",  # Event_UpdateObjFacing
	"place": "place {actor} {x} 0 {y}",  # writes of curr_x_pos/curr_y_pos (an object put on a cell at once)
	**{k: (v if NEXT_PUSH else None) for k, v in NEXT_PUSH_COMMANDS.items()},
}
# Party commands of the engine (events/FORMAT.md, "Game state"); each is the template the converter writes.
PARTY_SAVE = "party save"
PARTY_RESTORE = "party restore"
PARTY_ORDER = "party order {members}"
PARTY_REMOVE_SILENT = "party remove {member} silent"
# Whether the front end draws the dialogue box above a script fade (the sample does from b1a43fb): a scene the
# original shows over cleared planes is then `fade out 0` held over its lines. False is for a front end that
# draws the box under the fade: such a scene is a warp to BLANK_AREA when the handler warps before it returns,
# and otherwise shows over the scene the party is in.
DIALOGUE_OVER_FADE = True
BLANK_AREA = {"id": "blank", "marker": "center", "map": ["###", "#.#", "###"]}
# Object slots: the five characters from Character_1, the map's objects from Field_Obj_Secondary, in the map's
# object order (as convert_maps.py reads them).
CHARACTER_SLOTS = 0xFFFFC000
FIELD_OBJECTS = 0xFFFFC300
OBJECT_SIZE = 0x40
INVISIBLE_OBJECTS = {"$74"}
# The lineup when Event_GameStart runs (loc_44414: Chaz, then Alys).
NEW_GAME_LINEUP = ["chaz", "alys"]
FACINGS = {0: "south", 4: "north", 8: "east", 0xC: "west"}
# The flags that show an object an event makes in a slot its map leaves empty, reset on every area entry as the
# original's object is gone once the map loads again.
CREATED_FLAG = "made"
# A handler started in up to this many areas, whose object depends on the map it runs on, is written once per area.
PER_AREA_LIMIT = 4
RUN_TIME_AREA = "an object of an area known only at run time"
# The time of a walked cell, build_all.py's step_ms (game.json): a move's speed scales it.
STEP_MS = 133.5
# Walks whose goal the original works out at run time, in the engine's syntax for them (events/FORMAT.md): a goal from
# an object's cell on one axis and a constant on the other (`move ... to <actor> with x|z <n>`: the penguin to the
# leader's column in Event_PenguinFeedStolen, a member a row above the leader on a fixed column in
# Event_PsycoWandChest), and loc_5A99E's step along the mover's own facing from loc_71572 (`move ... ahead <n>`:
# Alys and the leader in Event_AngerTowerAlys). False leaves them NOTEs, as before.
RUN_TIME_GOALS = True
FACING_STEPS = "loc_71572"
# An object's fields the events write by offset as often as by name (ps4.constants.asm, "Common field object properties").
OBJECT_FIELDS = {"$6": "facing_dir", "$30": "curr_x_pos", "$34": "curr_y_pos", "$38": "dest_x_pos", "$3A": "dest_y_pos"}
# A routine that brings in text drawn on a plane (the opening's prologue, revealed by turning one colour white).
# The original holds the text with a wait after it; a line here waits for the player, so that wait is dropped.
TEXT_REVEAL = {"GameStart_FadeToWhite"}
# The prologue's holds and text fade, kept as waits after its lines (parity: the original's two screens take 17.5 and
# 18.3 s at any press rate); off, the lines wait for the player alone.
PROLOGUE_HOLDS = False
PROLOGUE_TEXT_FADE_FRAMES = 20
SHOW_FIRST = {"Event_GetAndRunDialogue", "Event_GetAndRunDialogue2", "Event_GetAndRunDialogue3",
	"Event_GetAndRunDialogue4", "Event_GetAndRunDialogue5"}
SHOW_NEXT = {"Event_RunDialogue", "Event_RunDialogue2", "Event_RunDialogue3", "Event_RunDialogue4",
	"Event_RunDialogue5", "RunText", "RunText2", "RunText3"}
# Cutscene_Ending's lines (Event_RunDialogue4 -> RunText3, 142196): no Selection sound, a character a frame whatever
# Message_Speed says, no arrow and no button; each page holds 12n - 3n frames for its n characters (loc_6AD60,
# loc_6AF5E), then the next comes. Their messages' lines are `auto` (the dialogue layout's `auto_cps` and
# `auto_hold_ms_per_char`).
AUTO_DIALOGUE = {"Event_GetAndRunDialogue4", "Event_RunDialogue4", "RunText3"}
BRANCHES = {"bra", "bsr", "bne", "beq", "bcs", "bcc", "bhi", "bls", "bmi", "bpl", "bge", "bgt", "ble", "blt", "bvs", "bvc"}


# Branches after money is compared with an amount (cmpi.l #N, (Current_Money), or money less N in a register).
MONEY_TESTS = {"bcc": ">=", "bhs": ">=", "bge": ">=", "bpl": ">=", "bcs": "<", "blo": "<", "blt": "<", "bmi": "<",
	"bhi": ">", "bgt": ">", "bls": "<=", "ble": "<=", "beq": "==", "bne": "!="}


def fail(message):
	sys.exit(f"convert_events: {message}")


def load_json(path):
	try:
		return json.loads(Path(path).read_text(encoding="utf-8"))
	except (OSError, ValueError) as err:
		fail(f"cannot read {path}: {err}")


def snake(name):
	name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", name)
	return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def number(text):
	text = text.strip()
	if text.startswith("$"):
		return int(text[1:], 16)
	if text.startswith("-$"):
		return -int(text[2:], 16)
	return int(text)


def signed16(value):
	value &= 0xFFFF
	return value - 0x10000 if value & 0x8000 else value


def signed32(value):
	value &= 0xFFFFFFFF
	return value - 0x100000000 if value & 0x80000000 else value


def norm(name):
	return re.sub(r"[^a-z0-9]", "", name.lower())


def check_out_dir(out, force):
	try:
		inside = out.resolve().relative_to(REPO)
	except ValueError:
		inside = None
	if inside is not None:
		probe = out.resolve() / "probe.ev"
		res = subprocess.run(["git", "-C", str(REPO), "check-ignore", "-q", str(probe)], capture_output=True)
		if res.returncode != 0:
			fail(f"{out} is inside the checkout and not ignored by git; converted data must never be committed")
	if out.exists() and any(out.iterdir()) and not force:
		fail(f"{out} is not empty; pass --force to overwrite")
	(out / "events").mkdir(parents=True, exist_ok=True)
	for old in (out / "events").glob("*.ev"):
		old.unlink()


# ---------------------------------------------------------------------------
# The disassembly


class Constants:
	"""ps4.constants.asm: NAME = value, or NAME = id(...) ; $value."""

	def __init__(self, path):
		self.value = {}
		for line in path.read_text(encoding="latin-1").splitlines():
			m = re.match(r"^(\w+)\s*=\s*([^;]*?)\s*(?:;\s*(.*))?$", line)
			if not m:
				continue
			name, expr, comment = m.group(1), m.group(2), m.group(3) or ""
			try:
				self.value[name] = number(expr)
				continue
			except ValueError:
				pass
			ram = re.fullmatch(r"ramaddr\((\$[0-9A-Fa-f]+)\)", expr)
			if ram:
				self.value[name] = number(ram.group(1))
				continue
			c = re.match(r"^(\$[0-9A-Fa-f]+|\d+)\b", comment.strip())
			if c:
				self.value[name] = number(c.group(1))
		self.by_prefix = defaultdict(dict)
		for name, value in self.value.items():
			prefix = name.split("_", 1)[0] + "_"
			self.by_prefix[prefix].setdefault(value, name)

	def resolve(self, text):
		"""An immediate operand: an int, a constant name, or None."""
		text = text.strip().lstrip("#")
		try:
			return number(text)
		except ValueError:
			pass
		if re.fullmatch(r"\w+", text):
			return text
		return None

	def name(self, prefix, value):
		if isinstance(value, str):
			return value if value.startswith(prefix) else None
		return self.by_prefix[prefix].get(value)

	def num(self, value):
		if isinstance(value, int):
			return value
		return self.value.get(value)

	def expr(self, text):
		"""An immediate built from constants, $hex, <<, | and +, such as #(CharID_Alys<<8)|CharID_Chaz."""
		text = text.strip().lstrip("#")
		out = []
		for tok in re.findall(r"\$[0-9A-Fa-f]+|\d+|\w+|<<|>>|[|&+()]|\S", text):
			if tok.startswith("$"):
				out.append(str(int(tok[1:], 16)))
			elif tok.isdigit() or tok in ("<<", ">>", "|", "&", "+", "(", ")"):
				out.append(tok)
			elif re.fullmatch(r"\w+", tok) and tok in self.value:
				out.append(str(self.value[tok]))
			else:
				return None
		ops = {ast.BitOr: lambda a, b: a | b, ast.BitAnd: lambda a, b: a & b, ast.LShift: lambda a, b: a << b,
			ast.RShift: lambda a, b: a >> b, ast.Add: lambda a, b: a + b}

		def value(node):
			if isinstance(node, ast.Constant) and isinstance(node.value, int):
				return node.value
			if isinstance(node, ast.BinOp) and type(node.op) in ops:
				return ops[type(node.op)](value(node.left), value(node.right))
			raise ValueError(node)

		try:
			return value(ast.parse("".join(out), mode="eval").body)
		except (SyntaxError, ValueError):
			return None


class Line:
	__slots__ = ("no", "label", "op", "size", "args", "text")

	def __init__(self, no, label, op, size, args, text):
		self.no, self.label, self.op, self.size, self.args, self.text = no, label, op, size, args, text


def split_args(text):
	args, depth, cur = [], 0, ""
	for ch in text:
		if ch == "(":
			depth += 1
		elif ch == ")":
			depth -= 1
		if ch == "," and depth == 0:
			args.append(cur.strip())
			cur = ""
		else:
			cur += ch
	if cur.strip():
		args.append(cur.strip())
	return args


def asm_options(path):
	"""The build options of ps4.options.asm (revision 1 is the English cartridge)."""
	options = {}
	for line in path.read_text(encoding="latin-1").splitlines():
		m = re.match(r"^(\w+)\s*=\s*(\d+)", line)
		if m:
			options[m.group(1)] = int(m.group(2))
	return options


def asm_condition(text, options):
	"""An if/elseif condition on the build options; anything else (the size checks on *) holds."""
	expr = text.replace("<>", "!=").replace("||", " or ").replace("&&", " and ")
	expr = re.sub(r"(?<![<>!=])=(?!=)", "==", expr)
	names = set(re.findall(r"[A-Za-z_]\w*", expr)) - {"or", "and"}
	if not names or not names <= options.keys() or re.search(r"[*$]", expr):
		return True
	return bool(eval(expr, {"__builtins__": {}}, dict(options)))


class Asm:
	def __init__(self, path):
		self.lines = []
		self.labels = {}
		options = asm_options(path.parent / "ps4.options.asm")
		# Conditional assembly: (this branch assembles, an earlier branch did) per open if.
		stack = []
		for no, raw in enumerate(path.read_text(encoding="latin-1").splitlines()):
			text = raw.split(";", 1)[0].rstrip()
			word = text.split(None, 1)
			directive = word[0].lower() if word and text[0].isspace() else None
			if directive in ("if", "elseif", "else", "endif"):
				outer = all(on for on, _ in stack[:-1]) if directive != "if" else all(on for on, _ in stack)
				cond = word[1] if len(word) > 1 else ""
				if directive == "if":
					on = outer and asm_condition(cond, options)
					stack.append((on, on))
				elif directive == "elseif":
					_, taken = stack[-1]
					on = outer and not taken and asm_condition(cond, options)
					stack[-1] = (on, taken or on)
				elif directive == "else":
					_, taken = stack[-1]
					stack[-1] = (outer and not taken, True)
				else:
					stack.pop()
				continue
			if not all(on for on, _ in stack):
				continue
			m = re.match(r"^([A-Za-z_.][\w.]*|[+\-/]+):?\s*(.*)$", text) if text and not text[0].isspace() else None
			label, rest = (m.group(1), m.group(2)) if m else (None, text.strip())
			if label is not None and not label.startswith(("+", "-", "/")) and not text.split()[0].endswith(":") and rest:
				# A macro or directive in column one, not a label.
				label, rest = None, text.strip()
			op = size = None
			args = []
			if rest:
				parts = rest.split(None, 1)
				op = parts[0].lower()
				if "." in op:
					op, size = op.split(".", 1)
				args = split_args(parts[1]) if len(parts) > 1 else []
			if label is not None and label[0] not in "+-/":
				self.labels[label] = len(self.lines)
			self.lines.append(Line(no + 1, label, op, size, args, raw.strip()))

	def table(self, label, kind):
		"""Entries of a pointer table: dc.l X, dc.w X or bra.w X lines after the label."""
		i = self.labels[label] + 1
		out = []
		while i < len(self.lines):
			ln = self.lines[i]
			if ln.label and ln.label[0] not in "+-/":
				break
			if ln.op == kind and ln.args:
				out.append(ln.args[0])
			elif ln.op not in (None, "even"):
				break
			i += 1
		return out


# ---------------------------------------------------------------------------
# Script output


class Script:
	"""One event: a flat list of items, rendered after the whole program is known."""

	def __init__(self, name, skippable, comment):
		self.name, self.skippable, self.comment = name, skippable, comment
		self.items = []

	def add(self, kind, *data):
		self.items.append((kind, *data))

	def calls(self):
		out = set()
		for it in self.items:
			if it[0] == "call":
				out.add(it[1])
			elif it[0] == "if_call":
				out.add(it[2])
			elif it[0] == "ask":
				out |= {t for t in it[2:] if t}
		return out

	def effective(self, empty):
		for it in self.items:
			if it[0] in ("cmd", "block", "ask"):
				return True
			if it[0] == "call" and it[1] not in empty:
				return True
			if it[0] == "if_call" and it[2] not in empty:
				return True
		return False


def clean(items):
	"""Drop unreachable items, gotos to the next line, unused labels and trailing returns."""
	for _ in range(4):
		used = {it[2] for it in items if it[0] == "if_goto"} | {it[1] for it in items if it[0] == "goto"}
		out, dead = [], False
		for it in items:
			if it[0] == "label":
				if it[1] not in used:
					continue
				dead = False
			elif dead and it[0] != "note":
				continue
			out.append(it)
			if it[0] in ("return", "goto"):
				dead = True
		items = out
		out = []
		for i, it in enumerate(items):
			if it[0] in ("goto", "if_goto"):
				target = it[1] if it[0] == "goto" else it[2]
				following = set()
				for x in items[i + 1:]:
					if x[0] == "label":
						following.add(x[1])
					elif x[0] != "note":
						break
				if target in following:
					continue
			out.append(it)
		items = out
	while items and items[-1][0] in ("return",):
		items.pop()
	return items


def later_index_wins(sc):
	"""A run-event trigger sets Event_Index and may set it again under more tests before it returns
	(RunEvent_CarnivorousTrees: the forest's battle, or Kyra's rescue once Raja is sick): only the last value
	starts. Turns `call A; if_goto c L...; call B; label L` into `if_goto c L2...; call B; goto L; label L2;
	call A; label L`."""
	items = sc.items
	for i, it in enumerate(items):
		if it[0] != "call":
			continue
		j = i + 1
		while j < len(items) and items[j][0] == "note":
			j += 1
		tests = []
		while j < len(items) and items[j][0] in ("if_goto", "note"):
			tests.append(items[j])
			j += 1
		gotos = [t for t in tests if t[0] == "if_goto"]
		if not gotos or j + 1 >= len(items) or items[j][0] != "call" or items[j + 1][0] != "label":
			continue
		end = items[j + 1][1]
		if any(t[2] != end for t in gotos):
			continue
		other = end + "_first"
		rebuilt = [(t[0], t[1], other) if t[0] == "if_goto" else t for t in tests]
		sc.items = items[:i] + items[i + 1:i + 1 + (j - i - 1) - len(tests)] + rebuilt + [items[j], ("goto", end), ("label", other), it, items[j + 1]] + items[j + 2:]
		return


def render(script):
	head = f"event {script.name} {'skippable' if script.skippable else 'unskippable'}"
	lines = [f"# {c}" for c in script.comment] + [head]
	for it in clean(script.items):
		kind = it[0]
		if kind == "cmd":
			lines.append("\t" + it[1])
		elif kind == "block":
			lines += ["\t" + x for x in it[1]]
		elif kind == "call":
			lines.append(f"\tcall {it[1]}")
		elif kind == "note":
			lines.append(f"\t# NOTE({it[1]}): {it[2]}")
		elif kind == "label":
			lines.append(f"\tlabel {it[1]}")
		elif kind == "goto":
			lines.append(f"\tgoto {it[1]}")
		elif kind == "return":
			lines.append("\treturn")
		elif kind == "if_goto":
			lines += [f"\tif {it[1]}", f"\t\tgoto {it[2]}", "\tend"]
		elif kind == "if_call":
			lines += [f"\tif {it[1]}", f"\t\tcall {it[2]}", "\t\treturn", "\tend"]
		elif kind == "if_return":
			lines += [f"\tif {it[1]}", "\t\treturn", "\tend"]
		elif kind == "ask":
			lines.append(f"\task @{it[1]} into {ANSWER_FLAG}")
			for answer, target in (("yes", it[2]), ("no", it[3])):
				if target:
					lines += [f"\t{answer}", f"\t\tcall {target}", "\t\treturn"]
			lines.append("\tend")
	lines.append("end")
	return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Names


class Names:
	def __init__(self, const, core, areas, encounters):
		self.const = const
		self.core_items = core
		self.areas = areas
		self.encounters = encounters
		self.flags = set()
		self.audio = set()
		self.actors = set()
		self.actor_flags = {}  # actor id to the require_flag and block_flag that hide it (game.json actors, R194)
		self.vehicles = set()
		self.vars = set()
		self.abilities = {}

	def flag(self, prefix, value):
		"""A flag of the event (EventFlag_), chest (ChestFlag_) or temporary (TempEveFlag_) set."""
		n = self.const.num(value)
		if prefix == "ChestFlag_":
			if n is None:
				return None
			name = f"chest.{n:02x}"
		else:
			sym = self.const.name(prefix, value)
			group = "story" if prefix == "EventFlag_" else "temp"
			if sym:
				name = f"{group}.{snake(sym.split('_', 1)[1])}"
			elif n is not None:
				name = f"{group}.flag_{n:02x}"
			else:
				return None
		self.flags.add(name)
		return name

	def item(self, value):
		sym = self.const.name("ItemID_", value)
		if not sym:
			return None, str(value)
		return self.core_items.get(norm(sym.split("_", 1)[1])), sym

	def ability(self, value):
		"""The core ability of a TechID_ or SkillID_ constant."""
		for prefix, kind in (("TechID_", "technique"), ("SkillID_", "skill")):
			sym = self.const.name(prefix, value)
			if sym:
				return self.abilities.get((kind, norm(sym.split("_", 1)[1]))), sym
		return None, str(value)

	def character(self, value):
		n = self.const.num(value)
		if n is None or not 0 <= n < len(CHARACTERS):
			return None
		return CHARACTERS[n]

	def music(self, value):
		sym = (self.const.name("MusicID_", value) or self.const.name("SFXID_", value) or self.const.name("SpcSFXID_", value)
			or self.const.name("Sound_", value))
		if sym is None:
			return None, None
		kind, rest = sym.split("_", 1)
		# ps4.constants.asm: only Sound_StopMusic and Sound_StopAll touch the music, StopMusic as the driver's FadeOut
		# (sound_driver.asm DoFadeOut) and StopAll at once; Sound_StopSpcSFX ends the looping
		# special effect (radar, land rover, hydrofoil) and Sound_StopSFX the one-shot effects, which end on their own here.
		if kind == "Sound":
			return {"StopMusic": "stop", "StopAll": "stop_cut", "StopSpcSFX": "ambient_stop"}.get(rest, "none"), sym
		if kind == "SpcSFXID":
			audio = f"sfx_{snake(rest)}"
			self.audio.add(audio)
			return "ambient", audio
		# Effects take no dot: the sample's GameData reads a script's audio id only up to one.
		audio = f"music.{snake(rest)}" if kind == "MusicID" else f"sfx_{snake(rest)}"
		self.audio.add(audio)
		return ("music" if kind == "MusicID" else "sound"), audio


# ---------------------------------------------------------------------------
# Messages


def message_event(ref, part=1):
	tree, index = ref[1:].split(":")
	prefix = "talk" if int(tree) in TALK_TREES else "msg"
	return f"{prefix}.t{tree}.{index}" + (f".p{part}" if part > 1 else "")


class Messages:
	def __init__(self, keymap, strings, names, stats, notes):
		self.msgs = keymap["messages"]
		self.strings = strings
		self.names = names
		self.stats = stats
		self.notes = notes
		self.parts = {}  # ref -> number of parts
		self.branches = defaultdict(list)  # ref -> messages its flag tests and answers lead to
		self.scripts = []
		self.auto = set()  # message events an AUTO_DIALOGUE routine shows

	def exists(self, ref):
		m = self.msgs.get(ref)
		return bool(m and not m.get("empty") and m.get("ops"))

	def ref(self, tree, index):
		return f"t{tree:02d}:{index:03d}"

	def reached(self, ref, part):
		"""The one message a dialogue that starts at ref can end in with at least part parts, or None."""
		seen, todo, found = {ref}, list(self.branches.get(ref, [])), []
		while todo:
			r = todo.pop(0)
			if r in seen:
				continue
			seen.add(r)
			if self.parts.get(r, 0) >= part:
				found.append(r)
			todo += self.branches.get(r, [])
		return found[0] if len(found) == 1 else None

	def target(self, sc, ref, where):
		if ref == "self":
			self.note(sc, "dialogue", f"{where}: flag branch to the message itself; the original would restart it")
			return None
		if not self.exists(ref):
			self.note(sc, "dialogue", f"{where}: branch to {ref}, which is empty or past the end of its tree")
			return None
		return message_event(ref)

	def note(self, sc, kind, text):
		sc.add("note", kind, text)
		self.notes[kind] += 1

	def build(self, handler_event):
		for ref, m in self.msgs.items():
			if m.get("empty") or not m.get("ops"):
				continue
			ops = m["ops"]
			part = 1
			self.branches[ref] = [op["goto"] for op in ops if op["op"] == "if_flag_goto" and op["goto"] != "self"] + \
				[op[a] for op in ops if op["op"] == "ask" for a in ("yes", "no") if op[a] != "continue"]
			sc = self.new_part(ref, part, m)
			for op in ops:
				kind = op["op"]
				if kind == "close_window":
					part += 1
					sc = self.new_part(ref, part, m)
					self.stats["close_window"] += 1
				elif kind == "say":
					self.say(sc, op)
				elif kind == "if_flag_goto":
					flag = self.names.flag("EventFlag_", op["flag_name"] or op["flag"])
					target = self.target(sc, op["goto"], f"if {flag}")
					self.stats["if_flag_goto"] += 1
					if target:
						sc.add("if_call", flag, target)
				elif kind == "ask":
					self.ask(sc, op, ref)
				elif kind == "set_flag":
					sc.add("cmd", f"set {self.names.flag('EventFlag_', op['flag_name'] or op['flag'])}")
					self.stats["set_flag"] += 1
				elif kind == "event":
					target = handler_event(op["event"])
					self.stats["event"] += 1
					if target:
						sc.add("call", target)
					else:
						self.note(sc, "event", f"event {op['event']} has no handler")
				elif kind == "keep_facing":
					self.note(sc, "presentation", "the speaker keeps its facing ($F3)")
				elif kind == "tags":
					self.note(sc, "presentation", f"staging codes after the last text: {op['tags']}")
				else:
					self.note(sc, "dialogue", f"unknown key map op {kind}")
			self.parts[ref] = part

	def new_part(self, ref, part, m):
		name = message_event(ref, part)
		comment = [f"{ref} part {part}" if part > 1 else f"{ref}"]
		if m.get("talk_id") is not None:
			comment.append(f"Talk message {m['talk_id']}")
		sc = Script(name, True, comment)
		self.scripts.append(sc)
		self.stats["message parts"] += 1
		return sc

	def say(self, sc, op):
		key = op["key"]
		if key not in self.strings:
			self.note(sc, "dialogue", f"string {key} is not in en.strings")
			return
		speaker = op.get("speaker")
		if speaker:
			if speaker not in CHARACTERS:
				self.names.actors.add(speaker)
			sc.add("cmd", f"say {speaker} @{key}")
		else:
			sc.add("cmd", f"narrate @{key}")
		self.stats["say"] += 1

	def ask(self, sc, op, ref):
		self.stats["ask"] += 1
		last = sc.items.pop() if sc.items and sc.items[-1][0] == "cmd" else None
		key = re.search(r"@(\S+)", last[1]).group(1) if last else None
		if not key:
			if last:
				sc.items.append(last)
			self.note(sc, "dialogue", "yes/no question with no text before it")
			return
		targets = [None if op[a] == "continue" else self.target(sc, op[a], a) for a in ("yes", "no")]
		sc.add("ask", key, *targets)
		self.names.flags.add(ANSWER_FLAG)


# ---------------------------------------------------------------------------
# Handlers


class Translator:
	"""Turns one handler of the disassembly into a script, instruction by instruction."""

	def __init__(self, asm, names, messages, events, notes, stats):
		self.asm = asm
		self.names = names
		self.messages = messages
		self.events = events  # label -> event name of every handler entry
		self.notes = notes
		self.stats = stats
		self.ends = set()
		self.fragments = {}  # label -> (event name, tree)
		self.queue = []
		self.scripts = {}
		self.music_rule_areas = set()  # areas whose track game.json's music rules choose by flag
		# (area, slot) -> an object an event puts in a slot its map leaves empty: its type word, palette byte, art tile,
		# facing and first cell, as the event writes them, and the events that make it.
		self.created = {}
		self.promoted = set()  # (area, object) a handler moves or turns that convert_maps.py made no actor
		self.stacking_battles = set()  # encounters of event battles that leave Map_Load_Flags bit 3 clear

	def body(self, label):
		start = self.asm.labels[label]
		i = start + 1
		while i < len(self.asm.lines):
			ln = self.asm.lines[i]
			if ln.label and ln.label[0] not in "+-/" and (ln.label in self.ends or not ln.label.startswith(("loc_", "locret_", "."))):
				break
			i += 1
		return start, i

	def fragment(self, label, tree):
		if label not in self.fragments:
			name = "frag." + label.lower()
			self.fragments[label] = (name, tree)
			self.queue.append(label)
		return self.fragments[label][0]

	def note(self, sc, kind, text):
		sc.add("note", kind, text)
		self.notes[kind] += 1

	def translate(self, label, name, tree, skippable, comment, area=None):
		sc = Script(name, skippable, comment)
		start, end = self.body(label)
		lines = self.asm.lines[start:end]
		local = {}
		for i, ln in enumerate(lines):
			if ln.label and ln.label[0] not in "+-/":
				local[ln.label] = i
		st = {"regs": {}, "cc": None, "cc_text": "", "tree": tree, "cursor": None, "battle": None, "a0": None,
			"warp": {}, "added": set(), "a4": None, "move_flags": 0, "pos": {}, "dest": {}, "facing_regs": {}, "pos_regs": {},
			"lineup": list(NEW_GAME_LINEUP) if label == "Event_GameStart" else None,
			"area": area or self.start_areas.get(name), "label": label, "per_area": area is not None, "skip_to": None}
		if label == "Event_GameStart":
			# Title_StartOption stops the title's music; the new game (loc_44414) has Chaz and Alys in the party before
			# the first line, which game.json's start lineup gives (build_all.py).
			sc.add("cmd", "music stop")

		def anon(i, ref):
			step = 1 if ref[0] == "+" else -1
			want = len(ref)
			j = i + step
			while 0 <= j < len(lines):
				lab = lines[j].label
				if lab and lab[0] in "+-/" and (lab[0] == "/" or lab[0] == ref[0]):
					want -= 1
					if want == 0:
						return j
				j += step
			return None

		def label_name(j):
			lab = lines[j].label
			return "l_" + (re.sub(r"\W", "_", lab.lower()) if lab[0] not in "+-/" else f"anon_{lines[j].no}")

		def target_of(i, ref):
			m = re.fullmatch(r"\(?([\w.+\-/]+?)\)?(?:\.[lw])?", ref.strip())
			if not m:
				return ("missing", ref)
			ref = m.group(1)
			if re.fullmatch(r"[+\-/]+", ref):
				j = anon(i, ref)
				return ("local", j) if j is not None else ("missing", ref)
			if ref in local:
				return ("local", local[ref])
			return ("global", ref)

		for i, ln in enumerate(lines):
			if ln.label and i > 0:
				sc.add("label", label_name(i))
			if st["skip_to"] is not None and i < st["skip_to"]:
				continue
			st["skip_to"] = None
			if ln.op is None or ln.op in ("dc", "even", "align", "cnop", "if", "else", "endif"):
				continue
			self.step(sc, st, ln, i, lines, target_of, label_name)
		blank = f"warp {BLANK_AREA['id']} {BLANK_AREA['marker']}"
		for k in reversed(range(len(sc.items))):
			# A black scene whose later warp was not written (no marker there) would leave the party in the blank area.
			if sc.items[k] == ("cmd", blank) and not any(it[0] == "cmd" and it[1].startswith("warp ") and it[1] != blank
					for it in sc.items[k + 1:]):
				del sc.items[k]
				self.stats["black scenes in the blank area"] -= 1
				self.stats["black scenes over the current area"] += 1
		if st["battle"] is not None:
			self.note(sc, "battle", f"Event_Battle_Index {st['battle']} is set but the battle flag is not")
		slots = st.get("slots", {})
		if None in slots.values() and not all(n in slots for n in range(1, 6)):
			self.note(sc, "party", f"party slots {sorted(n for n, c in slots.items() if c is None)} emptied: who leaves is known only when all five slots are written")
		if label in PARTY_SCANS:
			self.party_scan(sc, *PARTY_SCANS[label])
		if label == "Event_GameStart" and NEXT_PUSH:
			self.prologue_picture(sc)
		if label in LEADER_ON_OBJECT:
			spec = LEADER_ON_OBJECT[label]
			k = next((k for k, it in enumerate(sc.items) if it[0] == "cmd" and it[1].startswith("party order ")), None)
			if k is not None:
				sc.items.insert(k + 1, ("cmd", f"place leader at obj.{spec['area']}.{spec['object']} facing {spec['facing']} followers stay"))
				self.stats["leaders placed on an object"] += 1
				# The goal the handler then copies from the object's cell into Character_1 (dest_x_pos, dest_y_pos) is
				# where the leader now stands: no walk (under scene_leader_moves a stale cell would move the leader).
				goal = next((j for j in range(k + 2, len(sc.items)) if sc.items[j][0] == "cmd"
					and re.fullmatch(r"move party\.1 to \S+ \S+ \S+ nowait", sc.items[j][1])), None)
				if goal is not None:
					del sc.items[goal]
		if label in ENDINGS:
			# Cutscene_Ending runs into the staff roll (CreditsStage1 to 3), after which the original stays on its last
			# screen: the game rolls the credits, then ends.
			sc.add("cmd", f"credits {ENDINGS[label]}")
			sc.add("cmd", END_GAME)
		if any(it[0] == "cmd" and it[1].startswith("camera to ") for it in sc.items):
			# The original's field camera follows the leader again once the event hands control back.
			def reset_before(k):
				# The event's own last camera move before that point already took it back (Event_MoveCamera to the leader).
				last = next((it[1] for it in reversed(sc.items[:k]) if it[0] == "cmd" and it[1].startswith("camera ")), "")
				return last.startswith("camera reset")
			for k in reversed(range(len(sc.items))):
				if sc.items[k] == ("return",) and not reset_before(k):
					sc.items.insert(k, ("cmd", "camera reset"))
			if not reset_before(len(sc.items)):
				sc.add("cmd", "camera reset")
		self.scripts[name] = sc
		if name.startswith("run."):
			later_index_wins(sc)
		return sc

	def clear_object(self, sc, area, n):
		"""An object slot cleared: the object is gone until the map loads again. One whose talk point a flag hides for
		good after this (block_flag, the map data manager's clear) carries the talk point's flags as an actor too
		(R194), since a script's turn or move of it would otherwise show it again on the next entry; without
		ACTOR_FLAGS it is removed for good instead."""
		hook = next((h for h in self.names.areas.meta_hooks.get(area, []) if h.get("id") == f"npc_{n}" and h.get("block_flag")), None)
		if hook and ACTOR_FLAGS:
			self.names.actor_flags[f"obj.{area}.{n}"] = {k: hook[k] for k in ("require_flag", "block_flag") if hook.get(k)}
		cmd = f"remove obj.{area}.{n}" + ("" if hook and not ACTOR_FLAGS else " until reload")
		if ("cmd", cmd) not in sc.items:
			sc.add("cmd", cmd)
			self.stats["objects cleared"] += 1

	def prologue_picture(self, sc):
		"""The prologue's landscape (PlaneMapToRAM, then Pal_FadeIn and a 60-frame wait before its first screen) as a
		story picture: shown before the wait ahead of the first prologue screen, taken down before the warp that ends
		the prologue. The prologue's screens are the messages convert_text.py joined others into."""
		heads = {m["joined_into"] for m in self.messages.msgs.values() if m.get("joined_into")}
		calls = [k for k, it in enumerate(sc.items) if it[0] == "call" and any(it[1] == message_event(h) for h in heads)]
		if not calls:
			return
		first = calls[0]
		while first > 0 and sc.items[first - 1][0] == "cmd" and sc.items[first - 1][1].startswith("wait "):
			first -= 1
		# After the last screen: its text fades out (20 frames), a 120-frame wait, then PalFadeOut_ClrSpriteTbl takes the
		# landscape down before the music stops, a 40-frame wait and the warp, so the Academy fades in from black. The
		# black scene the opening is in at that point leaves the fade out otherwise; the picture stack is cleared, since
		# the screens' own {picture:...} tags may have put the landscape up too.
		end = next((k for k in range(calls[-1] + 1, len(sc.items)) if sc.items[k][0] == "cmd"
			and sc.items[k][1].startswith("wait ") and sc.items[k][1] != f"wait {round(PROLOGUE_TEXT_FADE_FRAMES / 60, 2)}"), None)
		if end is not None:
			sc.items[end + 1:end + 1] = [("cmd", f"fade out {FADE_SECONDS}"), ("cmd", ENGINE_NEXT["picture_clear"])]
		sc.items[first:first] = [("cmd", ENGINE_NEXT["picture_show"].format(name=PROLOGUE_PICTURE)), ("cmd", f"fade in {FADE_SECONDS}")]
		self.stats["prologue picture"] += 1

	def party_scan(self, sc, seated, leave):
		start = next(i for i, it in enumerate(sc.items) if it[0] == "note" and it[1] == "branch")
		end = sc.items.index(("label", leave))
		others = [c for c in CHARACTERS if c not in seated]
		sc.items[start:end + 1] = [("block", [f"if {' or '.join(f'party {c}' for c in others)}", "\treturn", "end"])]
		self.stats["party tests"] += 1

	def object_slot(self, st, arg):
		"""The object slot `lea X, a4` points at: ("char", n) for Character_n, ("obj", n) for the map's object n."""
		held = re.fullmatch(r"\((a[0134])\)", arg)
		if held:
			return st.get(held.group(1) if held.group(1) in ("a3", "a4") else f"{held.group(1)}_slot")
		m = re.fullmatch(r"\(?([\w$]+)\)?(?:\.[wl])?", arg)
		if m:
			sym = m.group(1)
			addr = number(sym) if sym.startswith("$") else self.names.const.num(sym)
			if addr is not None:
				addr |= 0xFFFF0000
				if CHARACTER_SLOTS <= addr < CHARACTER_SLOTS + 5 * OBJECT_SIZE:
					return ("char", (addr - CHARACTER_SLOTS) // OBJECT_SIZE + 1)
				if addr >= FIELD_OBJECTS and (addr - FIELD_OBJECTS) % OBJECT_SIZE == 0:
					return ("obj", (addr - FIELD_OBJECTS) // OBJECT_SIZE)
		step = re.fullmatch(r"(\$40|next_obj)\(a4\)", arg)
		if step and st["a4"] and st["a4"][0] != "member":
			return (st["a4"][0], st["a4"][1] + 1)
		return None

	def subject(self, st):
		"""The actor a4 names: a character of a lineup the event knows, the game's `party.<n>` for Character_n of a lineup
		known only at run time, or a map object that is an actor."""
		return self.slot_actor(st, st["a4"])

	def slot_actor(self, st, slot):
		slot = st.get("alias", {}).get(slot, slot)
		if not slot:
			return None
		if slot[0] == "member":
			return slot[1]
		if slot[0] == "char":
			lineup = st["lineup"]
			if lineup is None:
				return f"party.{slot[1]}"
			return lineup[slot[1] - 1] if slot[1] <= len(lineup) else None
		if st["area"] and ((st["area"], slot[1]) in self.object_actors or (st["area"], slot[1]) in self.created_here(st)):
			return f"obj.{st['area']}.{slot[1]}"
		return None

	def event_chest(self, st):
		"""The chest an interaction area's event stands in for (extras.json `event_chests`) in the object slot a4 names: the
		map's chests take the slots after its objects, in order."""
		slot = st.get("alias", {}).get(st["a4"], st["a4"])
		if not slot or slot[0] != "obj" or not st["area"]:
			return None
		extra = self.names.areas.extras.get(st["area"], {})
		cid = f"{st['area']}_chest_{slot[1] - len(extra.get('npcs', [])) + 1}"
		return next((c for c in extra.get("event_chests", []) if c["id"] == cid), None)

	def promote(self, st):
		"""The actor of a map object the event moves or turns that convert_maps.py made no actor (PROMOTE_MOVED_OBJECTS):
		from now on it is one, a nameless actor at home on the object's cell."""
		slot = st.get("alias", {}).get(st["a4"], st["a4"])
		if not PROMOTE_MOVED_OBJECTS or not slot or slot[0] != "obj" or not st["area"]:
			return None
		npcs = self.names.areas.extras.get(st["area"], {}).get("npcs", [])
		key = (st["area"], slot[1])
		if slot[1] >= len(npcs) or npcs[slot[1]]["object"] in INVISIBLE_OBJECTS or key in st.get("making", {}):
			return None
		self.object_actors.add(key)
		self.promoted.add(key)
		self.stats["map objects made actors to move or turn"] += 1
		return f"obj.{key[0]}.{key[1]}"

	def created_here(self, st):
		"""The objects this event made so far, in its area, with a cell: script actors it shows by their flag."""
		return {k for k, c in self.created.items() if "at" in c and k[0] == st["area"] and k in st.setdefault("made", set())}

	def created_flag(self, area, n):
		return f"{CREATED_FLAG}.{area}_{n}"

	def create_field(self, sc, st, slot, field, value):
		"""A write to an object slot the map leaves empty: its type word (the object made), palette byte or art tile."""
		area = st["area"]
		if not area or not slot or slot[0] != "obj" or slot[1] < len(self.names.areas.extras.get(area, {}).get("npcs", [])):
			return False
		key = (area, slot[1])
		if slot in st.get("alias", {}):
			return True
		if field == "type":
			if value == 0:
				return self.destroy(sc, st, key)
			st.setdefault("made", set()).add(key)
			copied = st.get("making", {}).get(key, {}).get("copy")
			st.setdefault("making", {})[key] = {"type": value, **({"copy": copied} if copied is not None else {})}
			return True
		making = st.get("making", {}).get(key)
		if making is None:
			return False
		making[field] = value
		return True

	def destroy(self, sc, st, key):
		"""A made object's slot cleared: its flag hides it again."""
		if key not in self.created_here(st):
			return False
		sc.add("cmd", f"clear {self.created_flag(*key)}")
		st.get("made", set()).discard(key)
		self.stats["made objects cleared"] += 1
		return True

	def routine_bits(self, type_word):
		"""What the object routine of a type word does with render_flags: bit 3 (solid: FieldObj_DoObjCollision stops the
		leader at an object with it) and bit 1 (hidden) as its init block leaves them, None where it does not touch
		them, whether it clears or flips bit 1 later itself ("shows": FieldObj_Zio appears after a count) and whether it
		clears its own slot ("vanishes": an effect gone once its animation ends)."""
		table = self.asm.table("FieldObjectsJmpTbl", "bra")
		index = (type_word & 0x7FFF) // 4 if type_word is not None and type_word >= 0 else None
		bits = {"solid": None, "hidden": None, "shows": False, "vanishes": False}
		if index is None or index >= len(table) or table[index] not in self.asm.labels:
			return bits
		init_end = None
		entries = set(table)
		for ln in self.asm.lines[self.asm.labels[table[index]] + 1:]:
			if ln.label and (ln.label in entries or not ln.label.startswith(("loc_", "+", "-", "/"))):
				break
			if init_end is None and ln.op in ("bne", "beq") and ln.args:
				init_end = ln.args[0]
				continue
			if init_end is not None and ln.label == init_end:
				init_end = ""
			on = ln.op in ("bset", "bclr", "bchg") and ln.args[1:] in (["$2(a4)"], ["render_flags(a4)"])
			if on and init_end != "" and ln.args[0] in ("#1", "#3") and ln.op != "bchg":
				bits["hidden" if ln.args[0] == "#1" else "solid"] = ln.op == "bset"
			elif on and init_end == "" and ln.args[0] == "#1" and ln.op in ("bclr", "bchg"):
				bits["shows"] = True
			elif init_end == "" and ln.op == "clr" and ln.size == "w" and ln.args == ["(a4)"]:
				bits["vanishes"] = True
		return bits

	def shows_itself(self, type_word):
		"""Whether the routine clears or flips bit 1 itself: an event's hiding of the object is the routine's business."""
		return self.routine_bits(type_word)["shows"]

	def visibility(self, sc, st, op, offset, reg, after):
		"""render_flags bit 1 of an object or party member set (hidden), cleared (shown) or flipped: `hide` or `show`.
		`after` is the instructions that follow, where an object may take the hidden member's place."""
		off = 2 if offset == "render_flags" else number(offset)
		slot = st.get(reg) if reg in ("a3", "a4") else st.get(f"{reg}_slot")
		if off is None or (off - 2) % OBJECT_SIZE or not slot:
			self.note(sc, "visibility", f"{op} #1 of {offset}({reg}): an object the event cannot name")
			return
		if (off - 2) // OBJECT_SIZE:
			# $42(a0), $82(a0): the objects after the one a0 points at (Event_ZioFortBarrier's four).
			if slot[0] == "member":
				self.note(sc, "visibility", f"{op} #1 of {offset}({reg}): an object after a party member's")
				return
			slot = (slot[0], slot[1] + (off - 2) // OBJECT_SIZE)
		key = (st["area"], slot[1]) if slot[0] == "obj" and slot not in st.get("alias", {}) else None
		making = st.get("making", {}).get(key) if key else None
		made = key in self.created_here(st) if key else False
		if (making or made) and self.shows_itself((making or self.created[key])["type"]):
			self.stats["made objects shown by their own routine"] += 1
			return
		hidden = st.setdefault("hidden", {})
		if making is not None:
			# Hidden or shown before its first cell: place_made hides it there.
			making["hidden"] = op == "bset" if op != "bchg" else not making.get("hidden", False)
			return
		actor = self.slot_actor(st, slot)
		if not actor:
			if slot[0] == "char" and st["lineup"] is not None and slot[1] > len(st["lineup"]):
				return  # nobody in that place of the lineup
			self.note(sc, "visibility", f"{op} #1 of {offset}({reg}): an object the event cannot name")
			return
		if op == "bset" and slot[0] in ("member", "char") and (any(v == slot for v in st.get("alias", {}).values()) or
				any(ln.op == "move" and ln.args in (["$30(a4)", "$30(a3)"], ["curr_x_pos(a4)", "curr_x_pos(a3)"]) for ln in after)):
			# A copy of the member walks for it (Event_MeetingSaya's Hahn) or an object the event cannot place takes its
			# cell (Cutscene_RajaSick, Event_RuneFlaeli): the member stays drawn, standing in for it.
			self.stats["member hides kept for a stand-in"] += 1
			return
		if op == "bchg":
			if actor not in hidden:
				self.note(sc, "visibility", f"bchg #1 of {actor}: shown or hidden as it was at run time")
				return
			now = not hidden[actor]
		else:
			now = op == "bset"
		hidden[actor] = now
		sc.add("cmd", f"{'hide' if now else 'show'} {actor}")
		self.stats["hides and shows"] += 1

	def place_made(self, sc, st, key, cell):
		"""The first cell of an object the event makes: its home, where its flag shows it."""
		making = st.get("making", {}).pop(key, None)
		if making is None:
			return
		hidden = making.pop("hidden", False)
		if st.get("uploads"):
			making["uploads"] = [list(u) for u in st["uploads"]]
		c = self.created.setdefault(key, {**making, "at": list(cell), "events": []})
		if sc.name not in c["events"]:
			c["events"].append(sc.name)
		sc.add("cmd", f"set {self.created_flag(*key)}")
		self.names.flags.add(self.created_flag(*key))
		self.stats["objects made"] += 1
		# Made again with another type, art tile, palette or art (Event_CourageTowerTop's shots): a look of its own, its
		# figure drawn as that making draws it; the first making's is the default.
		figure = lambda m: (m["type"], m.get("art"), m.get("palette"), m.get("uploads"), m.get("copy"))
		looks = c.setdefault("looks", [])
		if figure(making) == figure(c):
			look = "default"
		else:
			if all(figure(making) != figure(v) for v in looks):
				looks.append({**{k: making[k] for k in ("type", "art", "palette", "uploads", "copy") if making.get(k) is not None},
					"id": f"obj.{key[0]}.{key[1]}.look{len(looks) + 1}"})
				if sc.name not in c.setdefault("others", []):
					c["others"].append(sc.name)
			look = next(v["id"] for v in looks if figure(making) == figure(v))
		if self.routine_bits(making["type"])["vanishes"]:
			st.setdefault("vanishing", set()).add(key)
		worn = st.setdefault("looks", {})
		if key not in worn:
			# What the object wears from an earlier making stays with the game: its first making in an event sets it,
			# once the whole program shows it has more than one look (main turns the item into a `look` or drops it).
			sc.add("look_first", key, look)
		elif worn[key] != look:
			sc.add("cmd", f"look obj.{key[0]}.{key[1]} {look}")
			self.stats["made objects with another look"] += 1
		worn[key] = look
		if hidden:
			sc.add("cmd", f"hide obj.{key[0]}.{key[1]}")
			st.setdefault("hidden", {})[f"obj.{key[0]}.{key[1]}"] = True
			self.stats["hides and shows"] += 1

	def position(self, st, actor):
		if actor in st["pos"]:
			return st["pos"][actor]
		m = re.fullmatch(r"obj\.(\w+)\.(\d+)", actor)
		if m:
			npcs = self.names.areas.extras[m.group(1)]["npcs"]
			return tuple(npcs[int(m.group(2))]["at"]) if int(m.group(2)) < len(npcs) else None
		return None

	def lineup_change(self, st, remove=(), add=()):
		if st["lineup"] is None:
			return
		st["lineup"] = [c for c in st["lineup"] if c not in remove]
		st["lineup"] += [c for c in add if c not in st["lineup"]]

	def object_field(self, st, operand):
		"""(slot, field name) for an operand naming a field of the object a0, a3 or a4 points at, by name or offset."""
		m = re.fullmatch(r"(\$[0-9A-Fa-f]+|\w+)\((a[034])\)", operand)
		if not m:
			return None
		key = "$" + m.group(1)[1:].upper() if m.group(1).startswith("$") else m.group(1)
		name = OBJECT_FIELDS.get(key, key)
		slot = st.get("a0_slot") if m.group(2) == "a0" else st.get(m.group(2))
		return (slot, name) if slot and name in OBJECT_FIELDS.values() else None

	def copy_goal(self, sc, st, mover_slot, source_slot):
		"""An object sent walking, while the event goes on, to the cell another stands on (Event_TonoeBasementDoor's leader
		to Gryz's)."""
		mover, source = self.slot_actor(st, mover_slot), self.slot_actor(st, source_slot)
		if not mover or not source:
			self.note(sc, "move", "a goal copied from another object's cell: an object the event cannot name")
			return
		cell = self.position(st, source)
		sc.add("cmd", f"move {mover} to {cell[0]} 0 {cell[1]} nowait" if cell else f"move {mover} to {source} nowait")
		if cell:
			st["pos"][mover] = cell
		else:
			st["pos"].pop(mover, None)
		st.setdefault("scripted", set()).add(mover)
		self.stats["moves"] += 1

	def goal(self, st, actor, regs):
		"""A walk's goal in d0 (x) and d1 (y) pixels: ("cell", (x, y)), ("by", (dx, dy)) from the mover's own cell, ("to",
		actor, (dx, dy)) from another's, or None. Each register is a number or an object's cell read with a shift."""
		num = self.names.const.num
		axes = []
		for r, axis in (("d0", "x"), ("d1", "y")):
			if r in st["pos_regs"]:
				slot, read, off = st["pos_regs"][r]
				other = self.slot_actor(st, slot)
				if read != axis or not other or off % 16:
					return None
				here = self.position(st, other)
				axes.append(("cell", here[0 if axis == "x" else 1] + off // 16) if here else ("rel", other, off // 16))
			elif regs.get(r) is not None and num(regs[r]) is not None:
				v = num(regs[r])
				axes.append(("cell", v // 16 if axis == "x" else v // 16 + 1))
			else:
				return None
		if all(a[0] == "cell" for a in axes):
			return ("cell", (axes[0][1], axes[1][1]))
		if all(a[0] == "rel" for a in axes) and axes[0][1] == axes[1][1]:
			other, shift = axes[0][1], (axes[0][2], axes[1][2])
			return ("by", shift) if other == actor else ("to", other, shift)
		if RUN_TIME_GOALS and {a[0] for a in axes} == {"cell", "rel"}:
			# One axis from an object's cell, the other a constant: ("with", object, (dx, dy), axis, cell).
			k = 0 if axes[0][0] == "rel" else 1
			fixed = axes[1 - k]
			shift = (axes[k][2], 0) if k == 0 else (0, axes[k][2])
			return ("with", axes[k][1], shift, "z" if k == 0 else "x", fixed[1])
		return None

	def present(self, sc, st, ref, regs):
		"""Moves and turns of an actor the event can name, with today's commands; the rest stays a NOTE."""
		kind = PRESENTATION[ref]
		num = self.names.const.num
		d0 = num(regs["d0"]) if regs.get("d0") is not None else None
		d1 = num(regs["d1"]) if regs.get("d1") is not None else None
		actor = self.subject(st)
		if not actor and ref == "Event_UpdateObjFacing" and self.event_chest(st):
			# A chest's lid (facing 4 open, 0 shut) where an interaction area's event stands in for the chest: the asset
			# import draws the chest open while its flag is set, which the event sets and clears around these turns.
			self.stats["chest lids turned, drawn by the chest's flag"] += 1
			return
		if not actor and ref in PROMOTING_CALLS:
			actor = self.promote(st)
		goal = self.goal(st, actor, regs) if actor and ref in ("Event_MoveCharacter", "Event_MoveObject", "Event_MoveObjectStatic") else None
		if goal and goal[0] == "with":
			# A goal from an object's cell on one axis and a constant on the other (RUN_TIME_GOALS).
			_, other, (dx, dy), axis, at = goal
			sc.add("cmd", f"move {actor} to {other}" + (f" by {dx} 0 {dy}" if (dx, dy) != (0, 0) else "") + f" with {axis} {at}")
			st["pos"].pop(actor, None)
			self.stats["moves to an object's column or row"] += 1
			return
		if goal and goal[0] != "cell":
			# A goal from an object's cell known only at run time: a walk by the shift, from the mover's or that object's.
			dx, dy = goal[-1]
			sc.add("cmd", f"move {actor} by {dx} 0 {dy}" if goal[0] == "by" else f"move {actor} to {goal[1]}" + (f" by {dx} 0 {dy}" if (dx, dy) != (0, 0) else ""))
			st["pos"].pop(actor, None)
			self.stats["moves by a shift"] += 1
			return
		if goal:
			d0, d1 = goal[1][0] * 16, (goal[1][1] - 1) * 16
		if ref in ("Event_MoveCharacter", "Event_MoveObject", "Event_MoveObjectStatic") and actor and d0 is not None and d1 is not None:
			to = (d0 // 16, d1 // 16 + 1)
			here = self.position(st, actor)
			legs = []
			# Char_Move_Flags bit 1: the walk goes along y first; a move here goes along x first.
			if st["move_flags"] & 2 and here and here[0] != to[0] and here[1] != to[1]:
				legs.append((here[0], to[1]))
			legs.append(to)
			for leg in legs:
				if not self.follow_leader(sc, st, actor, here, leg):
					sc.add("cmd", f"move {actor} to {leg[0]} 0 {leg[1]}")
				here = leg
			st["pos"][actor] = to
			self.stats["moves"] += 1
			return
		if ref == "Event_UpdateObjFacing" and actor and d0 is not None:
			direction = FACINGS[d0 & 0xC]
			if ENGINE_NEXT["face_direction"]:
				sc.add("cmd", ENGINE_NEXT["face_direction"].format(actor=actor, direction=direction))
				self.stats["turns"] += 1
				return
			target = self.face_target(st, actor, direction)
			if target:
				sc.add("cmd", f"face {actor} {target}")
				self.stats["turns"] += 1
				return
			self.note(sc, kind, f"{ref}: {actor} turns {direction}; nothing to face that way (needs a face by direction)")
			return
		cycle = self.facing_cycle(self.current_index) if ref == "Event_UpdateObjFacing" and actor and d0 is None and ENGINE_NEXT["face_direction"] else None
		if cycle:
			# The loop unrolled: a turn, then its frames, each pass.
			for k in range(cycle[0]):
				sc.add("cmd", ENGINE_NEXT["face_direction"].format(actor=actor, direction=FACINGS[(k % 4) * 4]))
				sc.add("cmd", f"wait {round(cycle[1] / 60, 3)}")
			self.stats["turning loops"] += 1
			return
		if ref == "Event_UpdateObjFacing" and actor and st["facing_regs"].get("d0") == (("char", 1), True):
			# d0 is the leader's facing turned around (`move.w facing_dir(Character_1), d0` / `bchg #2, d0`): the object
			# turns to face the leader who talks to it.
			leader = self.slot_name(st, 1)
			if leader and leader != actor:
				sc.add("cmd", f"face {actor} {leader}")
				self.stats["turns toward the leader"] += 1
				return
		if ref == "loc_5A97C" and d0 is not None and ENGINE_NEXT["face_direction"]:
			# Every character slot turns the same way (the slots left empty skip it).
			for n in range(1, len(st["lineup"]) + 1 if st["lineup"] is not None else 6):
				sc.add("cmd", ENGINE_NEXT["face_direction"].format(actor=self.slot_name(st, n), direction=FACINGS[d0 & 0xC]))
			self.stats["party turns"] += 1
			return
		if ref == "Event_OverlapCharacters":
			# Every member behind the leader walks onto the leader's cell, all at once.
			leader = self.slot_name(st, 1)
			members = [self.slot_name(st, n) for n in range(2, len(st["lineup"]) + 1 if st["lineup"] is not None else 6)]
			if members:
				sc.add("block", ["together"] + [f"\tmove {m} to {leader}" for m in members] + ["end"])
			here = st["pos"].get(leader)
			for m in members:
				if here:
					st["pos"][m] = here
				else:
					st["pos"].pop(m, None)
			st["trail"] = []
			self.stats["members gathered on the leader"] += 1
			return
		steps = st.get("step_regs", {})
		if ref == "loc_5A99E" and actor and RUN_TIME_GOALS and regs.get("d2") is not None and steps.get("d0") and steps.get("d1") \
				and steps["d0"][0] == steps["d1"][0] and steps["d0"][2] == steps["d1"][2] and self.slot_actor(st, steps["d0"][0]) == actor:
			# loc_71572's step for the mover's own facing (a pixel a frame, negated: back) for d2 + 1 frames.
			frames = num(regs["d2"]) + 1
			cells = steps["d0"][2] * frames / 16
			sc.add("cmd", f"move {actor} ahead {cells:g} speed {round(abs(cells) * STEP_MS * 60 / (frames * 1000), 3):g}")
			st["pos"].pop(actor, None)
			self.stats["moves along the mover's facing"] += 1
			return
		if ref == "loc_5A99E" and actor and all(regs.get(r) is not None for r in ("d0", "d1", "d2")):
			# x_step_constant and y_step_constant (16.16 pixels a frame) for d2 + 1 frames: a walk by a distance.
			frames = num(regs["d2"]) + 1
			dx, dy = (signed32(num(regs[r])) * frames / 0x10000 for r in ("d0", "d1"))
			here = self.position(st, actor)
			if dx % 16 or dy % 16:
				# A nudge of part of a cell (game.json sub_cell_moves), as long as the original's frames take: a move's
				# speed scales the step time, which walks a cell.
				cells = (abs(dx) + abs(dy)) / 16
				speed = f" speed {round(cells * STEP_MS * 60 / (frames * 1000), 3):g}" if dx or dy else ""
				sc.add("cmd", f"move {actor} by {dx / 16:g} 0 {dy / 16:g}{speed}")
				if here:
					st["pos"].pop(actor, None)
				self.stats["moves by part of a cell"] += 1
				return
			if not here:
				sc.add("cmd", f"move {actor} by {int(dx // 16)} 0 {int(dy // 16)}")
				self.stats["moves by a shift"] += 1
				return
			to = (here[0] + int(dx // 16), here[1] + int(dy // 16))
			sc.add("cmd", f"move {actor} to {to[0]} 0 {to[1]}")
			st["pos"][actor] = to
			self.stats["moves"] += 1
			return
		if ref == "loc_5B0C0" and actor and st["a4"][0] == "obj" and self.destroy(sc, st, (st["area"], st["a4"][1])):
			return
		if ref == "loc_5B0C0" and actor:
			# The object's slot is cleared: a map object is gone until the map loads again, a character is hidden.
			sc.add("cmd", f"remove {actor} until reload" if actor.startswith("obj.") else f"hide {actor}")
			self.stats["objects cleared"] += 1
			return
		if ref == "Panel_Create":
			name = f"panel_{d0}" if d0 is not None else None
			if name:
				self.panels_used.add(d0)
			if name and ENGINE_NEXT["picture_show"]:
				sc.add("cmd", ENGINE_NEXT["picture_show"].format(name=name))
				if st.get("label") in TIMED_PANEL_LOADS and self.panel_frames.get(d0):
					# Panel_Create's NemDecomp holds the scene while it writes the art, and DMAPlanes_VInt a frame more.
					sc.add("cmd", f"wait {round((self.panel_frames[d0] + 1) / 60, 2)}")
					self.stats["picture loads timed"] += 1
				return
			self.note(sc, kind, f"{ref} panel {regs.get('d0')}" + (f": picture {name} (needs a picture command)" if name else ""))
			return
		if ref in ("Panel_Destroy", "Panel_DestroyAll") and ENGINE_NEXT["picture_hide"]:
			sc.add("cmd", ENGINE_NEXT["picture_hide" if ref == "Panel_Destroy" else "picture_clear"])
			return
		if ref == "Event_MoveCamera":
			# Event_MoveCamera scrolls the camera |d2| pixels a frame, along x and then y, until it is there.
			d2 = num(regs["d2"]) if regs.get("d2") is not None else None
			speed = f" speed {round(abs(signed32(d2)) * 60 / 16, 3):g}" if d2 else ""
			on = [st["pos_regs"].get(r) for r in ("d0", "d1")]
			if d0 is None and d1 is None and on[0] and on[1] and on[0][0] == on[1][0] == ("char", 1) and (on[0][1], on[1][1]) == ("x", "y") \
					and abs(on[0][2]) < 16 and abs(on[1][2]) < 16:
				# Back to the leader (Character_1's curr_x_pos and curr_y_pos, a few pixels off at most).
				sc.add("cmd", "camera reset" + speed)
				return
			actor = self.slot_actor(st, on[0][0]) if d0 is None and d1 is None and on[0] and on[1] and on[0][0] == on[1][0] \
				and (on[0][1], on[1][1]) == ("x", "y") else None
			here = self.position(st, actor) if actor else None
			if here and ENGINE_NEXT["camera_to"]:
				# To another object's cell (Cutscene_ZioDefeated's Demi, Event_GetCharacter's a4 curr_x_pos and
				# curr_y_pos, as the event placed it): the pixel the event put it on, else the cell it stands on, with the
				# offset read with it, both to the half cell and finer (Demi's x $1E8 is half a cell; game.json
				# sub_cell_moves keeps the fraction).
				px = st.get("px", {}).get(actor)
				if px and px[2] == here:
					x, y = (px[0] + on[0][2]) / 16, (px[1] + on[1][2]) / 16 + 1
				else:
					x, y = here[0] + on[0][2] / 16, here[1] + on[1][2] / 16
				sc.add("cmd", ENGINE_NEXT["camera_to"].format(x=f"{x:g}", y=f"{y:g}") + speed)
				self.stats["camera moves to an object's cell"] += 1
				if x % 1 or y % 1:
					self.stats["camera moves between cells"] += 1
				return
			if d0 is None and d1 is not None and on[0] and on[0][:2] == (("char", 1), "x") and abs(on[0][2]) < 16 and ENGINE_NEXT["camera_to"]:
				# Along the leader's column to a row (Event_PsycoWandChest: Character_1's curr_x_pos and $160): the leader's
				# x is the run event's, known only at run time.
				sc.add("cmd", f"camera to leader {d1 / 16 + 1:g}" + speed)
				self.stats["camera moves along the leader's column"] += 1
				return
		if ref == "Event_MoveCamera" and d0 is not None and d1 is not None:
			# Camera_X_Pos_FG is d0 - $98 and Camera_Y_Pos_FG d1 - $58: d0, d1 centered as a cell's corner is, to the
			# fraction of a cell.
			cell = (d0 / 16, d1 / 16 + 1)
			if ENGINE_NEXT["camera_to"]:
				sc.add("cmd", ENGINE_NEXT["camera_to"].format(x=f"{cell[0]:g}", y=f"{cell[1]:g}") + speed)
				if cell[0] % 1 or cell[1] % 1:
					self.stats["camera moves between cells"] += 1
				return
			self.note(sc, kind, f"{ref} to cell {cell[0]} {cell[1]} (needs a camera move to a cell)")
			return
		what = {"move": "move", "face": "turn"}.get(kind)
		why = ""
		if what and not actor:
			why = ": " + self.unnamed(st)
		elif what:
			why = ": a target computed at run time"
		self.note(sc, kind, f"{ref}{why}")

	def clear_pictures(self, sc, st, always=False):
		"""The picture stack emptied where the original's panels are gone: when the event showed one since its last clear,
		or `always` (the clear of everything in VRAM, which also takes what an earlier event left)."""
		shown = ever = False
		for it in sc.items:
			if it[0] == "cmd" and it[1].startswith("picture "):
				shown = it[1].startswith("picture show ")
				ever = ever or shown
			elif it[0] == "label":
				# A jump may arrive here past the clear the code before it made (Cutscene_AlysWounded's goto past the warp
				# to Krup, with panel $74 still up).
				shown = shown or ever
		if (always and ENGINE_NEXT["picture_clear"]) or shown:
			sc.add("cmd", ENGINE_NEXT["picture_clear"])
			self.stats["pictures cleared with the planes"] += 1

	def unnamed(self, st):
		"""Why the object a4 points at is no actor."""
		return ("no object in a4" if not st["a4"] else "a character of a lineup known only at run time" if st["a4"][0] == "char"
			else RUN_TIME_AREA if not st["area"]
			else f"object {st['a4'][1]} of {st['area']}, which the event creates (the map has no object there)"
			if st["a4"][1] >= len(self.names.areas.extras.get(st["area"], {}).get("npcs", [])) else f"object {st['a4'][1]} of {st['area']}, which is no actor"
			+ self.why_no_actor(st["area"], st["a4"][1]))

	def why_no_actor(self, area, n):
		npc = self.names.areas.extras[area]["npcs"][n]
		if npc["object"] in INVISIBLE_OBJECTS:
			return " (an invisible block)"
		if not any(h["id"] == f"npc_{n}" for h in self.names.areas.meta_hooks.get(area, [])):
			return " (no talk point)"
		return " (its talk point stands beside it)"

	def slot_name(self, st, n):
		"""Character_n's actor: the member in that place of a lineup the event knows, else the game's `party.<n>`."""
		if st["lineup"] is None:
			return f"party.{n}"
		return st["lineup"][n - 1] if n <= len(st["lineup"]) else None

	def follow_leader(self, sc, st, actor, here, to):
		"""A walk of the party's leader with the members behind it: the original's followers trail the leader's path a
		cell apart (they stand on the leader's cell after a warp and step out behind it). Each follower walks the trail
		from its place to the cell its turn behind the leader, at the same time as the leader's walk."""
		lineup = st["lineup"]
		# Char_Move_Flags bit 0 set: the members behind stay where they are (loc_47862 skips handing on the destination).
		if not lineup or len(lineup) < 2 or actor != lineup[0] or here is None or here == to or st["move_flags"] & 1:
			return False
		trail = st.setdefault("trail", [])
		if not trail or trail[-1] != here:
			# Members a scene put somewhere stand there; the rest on the leader's cell.
			trail[:] = [st["pos"].get(m, here) for m in reversed(lineup[1:])] + [here]
		start = len(trail)
		cell = here
		while cell != to:
			cell = (cell[0] + (to[0] > cell[0]) - (to[0] < cell[0]), cell[1]) if cell[0] != to[0] else \
				(cell[0], cell[1] + (to[1] > cell[1]) - (to[1] < cell[1]))
			trail.append(cell)
		lines = ["together", f"\tmove {actor} to {to[0]} 0 {to[1]}"]
		# A member the scene walks on its own at the same time (a destination set before this walk) does not trail.
		scripted, st["scripted"] = st.get("scripted", set()), set()
		for k, member in enumerate(lineup[1:], 1):
			if member in scripted:
				continue
			a, b = max(0, start - 1 - k), max(0, len(trail) - 1 - k)
			if b <= a:
				continue
			path = trail[a:b + 1]
			corners = [path[i] for i in range(1, len(path) - 1)
				if (path[i][0] - path[i - 1][0], path[i][1] - path[i - 1][1]) != (path[i + 1][0] - path[i][0], path[i + 1][1] - path[i][1])]
			moves = [f"move {member} to {c[0]} 0 {c[1]}" for c in corners + [path[-1]]]
			lines += [f"\t{moves[0]}"] if len(moves) == 1 else ["\tsequence"] + [f"\t\t{m}" for m in moves] + ["\tend"]
			st["pos"][member] = path[-1]
		if len(lines) == 2:
			return False
		sc.add("block", lines + ["end"])
		self.stats["follower walks"] += 1
		return True

	def face_target(self, st, actor, direction):
		"""A marker, an actor or (for a character) a party member the actor faces in that direction, by the game's
		rule: along the longer axis, a tie north or south."""
		here = self.position(st, actor)
		area = st["area"]
		if not here or not area:
			return None
		cands = [(c, m) for c, m in self.names.areas.markers.get(area, {}).items()]
		for other, cell in st["pos"].items():
			if other != actor and (other.startswith("obj.") or actor in CHARACTERS):
				cands.append((cell, other))
		best = None
		for (x, y), name in cands:
			dx, dy = x - here[0], y - here[1]
			ok = {"north": dy < 0 and -dy >= abs(dx), "south": dy > 0 and dy >= abs(dx),
				"east": dx > 0 and dx > abs(dy), "west": dx < 0 and -dx > abs(dy)}[direction]
			if ok and (best is None or abs(dx) + abs(dy) < best[0]):
				best = (abs(dx) + abs(dy), name)
		return best[1] if best else None

	def facing_step(self, st, op, args, dest, regs):
		"""loc_71572's x and y steps for an object's facing read into registers (`lea (loc_71572).l, a0`, the facing
		halved, `move.b (a0,d2.w), d0` / `move.b $1(a0,d2.w), d1`, ext, swap, neg): st["step_regs"][reg] = (slot, axis,
		sign). True when the instruction is taken care of."""
		steps = st.setdefault("step_regs", {})
		if op == "lea" and dest == "a0":
			st["a0_facing_steps"] = args[0].startswith(f"({FACING_STEPS})")
			return False
		if op == "lsr" and args[:1] == ["#1"] and dest in st["facing_regs"]:
			return True
		m = re.fullmatch(r"(\$1)?\(a0,(d[0-7])\.w\)", args[0]) if op == "move" and len(args) == 2 and re.fullmatch(r"d[0-7]", dest) else None
		if m and st.get("a0_facing_steps") and m.group(2) in st["facing_regs"]:
			slot, turned = st["facing_regs"][m.group(2)]
			regs.pop(dest, None)
			steps[dest] = (slot, "y" if m.group(1) else "x", -1 if turned else 1)
			return True
		if dest in steps:
			if op in ("ext", "swap"):
				return True
			if op == "neg":
				steps[dest] = (*steps[dest][:2], -steps[dest][2])
				return True
			steps.pop(dest)
		return False

	def step(self, sc, st, ln, i, lines, target_of, label_name):
		op, args, regs = ln.op, ln.args, st["regs"]
		dest = args[-1] if args else ""
		self.stats["instructions"] += 1
		self.current_index = i
		if op == "move" and len(args) == 2 and re.fullmatch(r"\(\$FFFFED52\)(?:\.w)?", args[1]):
			# The frames loc_5B168 and loc_5B1B8 wait after each step of their fades, less one.
			st["fade_wait"] = self.names.const.num(self.names.const.resolve(args[0])) if args[0].startswith("#") else None

		if RUN_TIME_GOALS and self.facing_step(st, op, args, dest, regs):
			return
		far = re.fullmatch(r"\$([0-9A-Fa-f]+)\(a4\)", args[1]) if op == "move" and len(args) == 2 and "(a4)" not in args[0] else None
		if far and int(far.group(1), 16) >= OBJECT_SIZE and st["a4"] and st["a4"][0] in ("obj", "char"):
			# A field of an object after the one a4 points at ($40(a4) is the next slot's type word: Event_StrippersAppearing).
			held = st["a4"]
			k, rest = divmod(int(far.group(1), 16), OBJECT_SIZE)
			st["a4"] = (held[0], held[1] + k)
			self.step(sc, st, Line(ln.no, ln.label, op, ln.size, [args[0], f"${rest:X}(a4)" if rest else "(a4)"], ln.text), i, lines, target_of, label_name)
			if st["a4"] == (held[0], held[1] + k):
				st["a4"] = held
			self.stats["instructions"] -= 1
			return
		if op == "move" and args[1:] == ["(a4)"] and re.fullmatch(r"\(\$[0-9A-Fa-f]+\)\.w", args[0]) and self.create_field(sc, st, st["a4"], "type", -1):
			# A type word read from memory (Event_FaintingPriest's `move.w ($74).w, (a4)`): an object made with a type
			# known only once a FieldObj_ routine runs on it.
			st["cc"] = None
			return

		field = self.object_field(st, args[0]) if op == "move" and len(args) == 2 else None
		if field and field[1] in ("curr_x_pos", "curr_y_pos"):
			# An object's cell read: into a register (a walk's goal from it), or copied into another's goal or cell.
			to = self.object_field(st, dest)
			if re.fullmatch(r"d[0-7]", dest):
				regs.pop(dest, None)
				st["facing_regs"].pop(dest, None)
				st["pos_regs"][dest] = (field[0], field[1][5], 0)
				st["cc"] = None
				return
			if to and to[1] in ("dest_x_pos", "dest_y_pos"):
				got = st.setdefault("dest_copy", {})
				got[to[1][5]] = (to[0], field[0], field[1][5])
				if "x" in got and "y" in got:
					(mover, src, ax), (mover2, src2, ay) = got.pop("x"), got.pop("y")
					if src == mover and src2 == mover2 == mover:
						# Its own cell for a goal: it stays (or the walk the event starts next decides).
						pass
					elif (mover, src, ax, ay) == (mover2, src2, "x", "y"):
						self.copy_goal(sc, st, mover, src)
					else:
						# Mixed axes (Event_KingRappyDefeated's new object, its x for both): Event_MoveObject sets the goal
						# the walk takes right after, so nothing is drawn from it.
						self.stats["goals copied axis by axis, replaced by the walk's own"] += 1
			elif to and to[1] in ("curr_x_pos", "curr_y_pos") and to[0] and to[0][0] == "char" and to[0][1] > 1:
				# A follower's slot put on an object's cell (Event_MeetingHahn, Cutscene_MeetingRune): the member who
				# joins stands where the object that stood for it was, not in the follower line.
				got = st.setdefault("cell_copy", {})
				got[to[1][5]] = (to[0], field[0], field[1][5])
				if "x" in got and "y" in got:
					(mover, src, ax), (mover2, src2, ay) = got.pop("x"), got.pop("y")
					member, source = self.slot_actor(st, mover), self.slot_actor(st, src)
					if (mover, src, ax, ay) == (mover2, src2, "x", "y") and member and source and source.startswith("obj."):
						sc.add("cmd", f"place {member} {source}")
						self.stats["members placed on an object's cell"] += 1
			return
		if re.fullmatch(r"d[0-7]", dest) and dest in st["pos_regs"]:
			if op in ("addi", "subi", "addq", "subq") and args[0].startswith("#") and self.names.const.num(self.names.const.resolve(args[0])) is not None:
				amount = self.names.const.num(self.names.const.resolve(args[0]))
				slot, axis, off = st["pos_regs"][dest]
				st["pos_regs"][dest] = (slot, axis, off + (amount if op.startswith("add") else -amount))
				st["cc"] = None
				return
			st["pos_regs"].pop(dest)
		if re.fullmatch(r"d[0-7]", dest):
			facing = re.fullmatch(r"(?:\$6|facing_dir)\((a[34])\)", args[0]) if op == "move" and len(args) == 2 else None
			if facing and st.get(facing.group(1)):
				# An object's facing read into a register (Event_TallasMom's leader's, for Event_UpdateObjFacing).
				regs.pop(dest, None)
				st["facing_regs"][dest] = (st.get(facing.group(1)), False)
				st["cc"] = None
				return
			if op == "bchg" and args[0] == "#2" and dest in st["facing_regs"]:
				# Bit 2 of a facing turns it around.
				slot, turned = st["facing_regs"][dest]
				st["facing_regs"][dest] = (slot, not turned)
				st["cc"] = None
				return
			st["facing_regs"].pop(dest, None)
		if op in ("moveq", "move", "movea") and args and args[0].startswith("#") and re.fullmatch(r"d[0-7]", dest):
			regs[dest] = self.names.const.resolve(args[0])
			st["cc"] = None
			return
		if dest == "a4" and op in ("lea", "move", "movea"):
			st["a4"] = self.object_slot(st, args[0]) if op == "lea" else None
			return
		if dest == "a1" and op == "lea":
			st["a1_slot"] = self.object_slot(st, args[0])
			return
		if op == "trap" and args and args[0] == "#1" and st.get("a0_slot") and st.get("a1_slot"):
			# trap #1 copies a0's object to a1's slot: a member copied into a slot its map leaves empty walks as that
			# object until copied back (Event_MeetingSaya's Hahn), so the slot names the member.
			src, dst = st["a0_slot"], st["a1_slot"]
			alias = st.setdefault("alias", {})
			if src[0] == "member" and dst[0] == "obj":
				alias[dst] = src
			elif src[0] == "obj" and dst[0] == "obj" and st["area"] and (st["area"], src[1]) in self.object_actors:
				# A map object copied into a slot its map leaves empty (Cutscene_RajaSick's doctor): an object the event
				# makes with that object's figure, its type word written next with the init bit set.
				if self.create_field(sc, st, dst, "type", -1):
					st["making"][(st["area"], dst[1])]["copy"] = src[1]
			elif dst[0] == "member":
				alias.pop(src, None)
				if st.get("hidden", {}).get(dst[1]):
					# The copy carries the object's render flags back: the member hidden while it stood in shows again.
					st["hidden"][dst[1]] = False
					sc.add("cmd", f"show {dst[1]}")
					self.stats["hides and shows"] += 1
			st["cc"] = None
			return
		if op == "trap" and args and args[0] == "#0" and st.get("a0_slot") and st["a0_slot"][0] == "obj":
			# trap #0 zero-fills from a0: an object's slot cleared (Event_MeetingHahn's Hahn once he joins).
			slot = st["a0_slot"]
			if st["area"] and (st["area"], slot[1]) in self.object_actors:
				self.clear_object(sc, st["area"], slot[1])
			elif st["area"]:
				self.destroy(sc, st, (st["area"], slot[1]))
			st["cc"] = None
			return
		if dest == "a3" and op in ("lea", "move", "movea"):
			st["a3"] = self.object_slot(st, args[0]) if op == "lea" else None
			return
		if op == "move" and len(args) == 2 and args[0] == "dialogue_id(a4)" and re.fullmatch(r"d[0-7]", dest):
			# The message byte of the object a4 names (Event_AlysFound: Alys's own lines).
			actor = self.subject(st)
			m = re.fullmatch(r"obj\.(\w+)\.(\d+)", actor or "")
			if m:
				regs[dest] = self.names.areas.extras[m.group(1)]["npcs"][int(m.group(2))]["dialogue"]
			else:
				regs.pop(dest, None)
			st["cc"] = None
			return
		if op == "clr" and args and re.fullmatch(r"\(Saved_Sound_Index\)(?:\.w)?", args[0]):
			# No track saved for the map: the map's own plays when the caller reloads it (Cutscene_PiataPrincipal). The
			# remake reloads no map after the event, so where the area is known its map's track is played here.
			sc.add("cmd", "music area default")
			where = {st["area"]} if st["area"] else self.start_area_sets.get(sc.name, set())
			tracks = {self.names.areas.extras.get(w, {}).get("music") for w in where}
			track = next(iter(tracks)) if len(tracks) == 1 else None
			kind, audio = self.names.music(self.names.const.num(f"MusicID_{track}")) if track else (None, None)
			if kind == "music" and where and not where & self.music_rule_areas:
				# Every area the event can run in has that track.
				sc.add("cmd", f"music play {audio}")
			self.stats["area music back to the area's own"] += 1
			st["cc"] = None
			return
		if op == "clr" and ln.size == "w" and args and args[0] in ("(a3)", "(a4)"):
			# An object slot cleared: the map object is gone until the map loads again (Event_AlysFound's Alys).
			slot = st.get("a3" if args[0] == "(a3)" else "a4")
			if slot and slot[0] == "obj" and st["area"] and (st["area"], slot[1]) in self.object_actors:
				self.clear_object(sc, st["area"], slot[1])
				st["cc"] = None
				return
			if slot and slot[0] == "obj" and st["area"] and self.destroy(sc, st, (st["area"], slot[1])):
				st["cc"] = None
				return
		if op in ("bset", "bclr") and len(args) == 2 and "Char_Move_Flags" in args[1] and args[0].startswith("#"):
			bit = 1 << self.names.const.num(self.names.const.resolve(args[0]))
			st["move_flags"] = st["move_flags"] | bit if op == "bset" else st["move_flags"] & ~bit
			return
		drawn = re.fullmatch(r"(\$[0-9A-Fa-f]+|render_flags)\((a[0134])\)", args[1]) if op in ("bset", "bclr", "bchg") and len(args) == 2 and args[0] == "#1" else None
		if drawn:
			self.visibility(sc, st, op, drawn.group(1), drawn.group(2), lines[i + 1:i + 9])
			st["cc"] = None
			return
		if op == "move" and len(args) == 2:
			# Cutscene_BeforeElsydeonCave and Event_AngerTowerTop copy the lineup to Saved_Char_ID_Mem (a long and the
			# fifth byte); Cutscene_Elsydeon and Event_AngerTowerExitTop copy it back.
			if "Saved_Char_ID_Mem_1" in args[1] and re.search(r"Current_Party_Slot(s\b|_1\b)", args[0]):
				sc.add("cmd", PARTY_SAVE)
				self.stats["party save"] += 1
				st["cc"] = None
				return
			if "Saved_Char_ID_Mem_5" in args[1]:
				st["cc"] = None
				return
			if "Saved_Char_ID_Mem_1" in args[0] and "Current_Party_Slot" in args[1]:
				sc.add("cmd", PARTY_RESTORE)
				st["lineup"] = None
				st["removed"] = set()
				self.stats["party restore"] += 1
				st["cc"] = None
				return
			if "Saved_Char_ID_Mem_5" in args[0]:
				st["cc"] = None
				return
		if op == "move" and args == ["max_hp(a0)", "curr_hp(a0)"] and st["a0"] and st["a0"][0] == "char":
			# HP and TP set to their maxima (Event_RuneLadaeTower's Rune): the max_tp line that follows needs nothing more.
			sc.add("cmd", f"heal {st['a0'][1]}")
			self.stats["heals"] += 1
			return
		if op == "move" and args == ["max_tp(a0)", "curr_tp(a0)"] and st["a0"] and st["a0"][0] == "char":
			return
		if op == "move" and len(args) == 2 and re.search(r"\(Camera_[XY]_Pos_FG\)", args[1]) and ENGINE_NEXT["camera_to"]:
			# The camera put on a pixel by a run of writes with nothing between but other camera words
			# (Cutscene_ProfoundDarkness's 0, 0 over its own planes, Cutscene_CrashLanding's $558, $78): once the run has
			# set both axes, the cell it centers, as Event_MoveCamera's d0 = Camera_X_Pos_FG + $98 and
			# d1 = Camera_Y_Pos_FG + $58 give it. A long write's pixel is its high word.
			value = self.names.const.num(self.names.const.resolve(args[0][1:])) if args[0].startswith("#") else (
				self.names.const.num(regs[args[0]]) if regs.get(args[0]) is not None else None)
			run = st.get("camera_run")
			if not run or run["items"] != len(sc.items) or i - run["line"] > 8:
				run = st["camera_run"] = {"px": {}, "items": len(sc.items), "line": i, "item": None}
			run["line"] = i
			if value is None:
				run["px"]["unknown"] = True
				return
			pixel = signed16(value >> 16 if ln.text.split()[0].endswith(".l") else value)
			run["px"]["x" if "Camera_X" in args[1] else "y"] = pixel
			if "x" in run["px"] and "y" in run["px"] and "unknown" not in run["px"]:
				x, y = (run["px"]["x"] + 0x98) / 16, (run["px"]["y"] + 0x58) / 16 + 1
				cmd = ENGINE_NEXT["camera_to"].format(x=f"{x:g}", y=f"{y:g}")
				if run["item"] is not None:
					sc.items[run["item"]] = ("cmd", cmd)
				else:
					sc.add("cmd", cmd)
					run["item"] = len(sc.items) - 1
					self.stats["camera put on a pixel"] += 1
				run["items"] = len(sc.items)
			return
		if op == "move" and len(args) == 2 and args[0] == "(a0)+" and "Camera_X_Step_Counter" in args[1]:
			# A camera step read from a table in a loop: the dbf that closes it writes the shake.
			st["shake_loop"] = st.get("shake_loop")
			return
		if op == "move" and len(args) == 2 and args[0].startswith("#"):
			self.store(sc, st, args[0], args[1], ln)
			st["cc"] = None
			return
		made_field = {"(a4)": "type", "$13(a4)": "palette", "$16(a4)": "art"}.get(args[1]) if op == "move" and len(args) == 2 and args[0] in regs else None
		if made_field and self.names.const.num(regs[args[0]]) is not None and self.create_field(sc, st, st["a4"], made_field, self.names.const.num(regs[args[0]])):
			# A field of an object the event makes, from a register (Event_EclipseTorchStolen's art tile in d0).
			st["cc"] = None
			return
		# A track chosen into a register first (Event_StrippersAppearing: Pao Pao).
		if op == "move" and len(args) == 2 and args[0] in regs and "Sound_Index" in args[1]:
			self.store(sc, st, regs[args[0]], args[1], ln)
			st["cc"] = None
			return
		if op in ("addi", "subi", "add", "sub") and len(args) == 2 and "Current_Money" in args[1]:
			amount = self.names.const.num(self.names.const.resolve(args[0])) if args[0].startswith("#") else None
			if amount:
				sc.add("cmd", f"money {'give' if op.startswith('add') else 'take'} {amount} silent")
				self.stats["money changes"] += 1
			else:
				self.note(sc, "money", f"{'+' if op.startswith('add') else '-'}{args[0]} meseta, an amount known at run time")
			st["cc"] = None
			return
		if op == "cmpi" and len(args) == 2 and "Current_Money" in args[1]:
			amount = self.names.const.num(self.names.const.resolve(args[0]))
			st["cc"], st["cc_text"] = (("money", amount) if amount is not None else None), f"meseta compared with {args[0]}"
			return
		if op == "move" and len(args) == 2 and "Current_Money" in args[0] and re.fullmatch(r"d[0-7]", dest):
			st["money_in"] = dest
			st["cc"] = None
			return
		if op in ("subi", "sub") and len(args) == 2 and args[0].startswith("#") and dest == st.get("money_in"):
			# Money minus an amount, tested for a borrow (Event_PayingGirlsBail): a money comparison.
			amount = self.names.const.num(self.names.const.resolve(args[0]))
			st["money_in"] = None
			st["cc"], st["cc_text"] = (("money", amount) if amount is not None else None), f"meseta less {args[0]}"
			return
		if op == "tst" and args and "Yes_No_Option" in args[0]:
			st["cc"] = ("answer", ANSWER_FLAG)
			return
		slot = re.fullmatch(r"\(Current_Party_Slot_([2-5])\)(?:\.w)?", args[0]) if op == "tst" and args else None
		if slot:
			# An empty party slot holds $FF: the test is whether the party has fewer members than that slot's number.
			st["cc"], st["cc_text"] = ("slot", int(slot.group(1))), ln.text
			return
		vehicle_cleared = op == "clr" and args and re.fullmatch(r"\(Vehicle_Index\)(?:\.w)?", args[0])
		if op == "move" and len(args) == 2 and re.fullmatch(r"\(Vehicle_Index\)(?:\.w)?", args[1]) and args[0] in regs:
			vehicle_cleared = self.names.const.num(regs[args[0]]) == 0
		if vehicle_cleared:
			# Event_EclipseTorchUsed, Event_CarnivorousTrees and Event_SavingKyra set the members down on the vehicle's
			# place and clear Vehicle_Index: the party gets off.
			sc.add("cmd", "vehicle off")
			self.stats["vehicle off"] += 1
			st["cc"] = None
			return
		if op == "tst" and args and re.fullmatch(r"\(Vehicle_Index\)(?:\.w)?", args[0]):
			st["cc"], st["cc_text"] = ("vehicle", None), ln.text
			return
		if op == "move" and len(args) == 2 and re.fullmatch(r"\(Field_Map_Index\)(?:\.w)?", args[0]) and re.fullmatch(r"d[0-7]", dest):
			st["map_in"] = dest
			regs.pop(dest, None)
			st["cc"] = None
			return
		if op == "move" and len(args) == 2 and re.fullmatch(r"\(Current_Party_Slot(?:s|_1)\)(?:\.w)?", args[0]) and re.fullmatch(r"d[0-7]", dest):
			st["leader_in"] = dest
			regs.pop(dest, None)
			st["cc"] = None
			return
		if op == "cmpi" and len(args) == 2 and args[0].startswith("#CharID_") and (
				re.fullmatch(r"\(Current_Party_Slot(?:s|_1)\)(?:\.w)?", args[1]) or args[1] == st.get("leader_in")):
			st["cc"], st["cc_text"] = ("leader", self.names.character(self.names.const.resolve(args[0]))), ln.text
			return
		if op == "cmpi" and len(args) == 2 and args[0].startswith("#MusicID_") and re.fullmatch(r"\(Saved_Sound_Index\)(?:\.w)?", args[1]):
			kind, audio = self.names.music(self.names.const.resolve(args[0]))
			st["cc"], st["cc_text"] = (("music", audio) if kind == "music" else None), ln.text
			return
		if op == "cmpi" and len(args) == 2 and re.fullmatch(r"\(Saved_Tile_Collision_Standing\)(?:\.w)?", args[1]):
			code = self.names.const.num(self.names.const.resolve(args[0]))
			st["cc"], st["cc_text"] = (("tile", TILE_TERRAIN[code]) if code in TILE_TERRAIN else None), ln.text
			return
		if op == "cmpi" and len(args) == 2 and args[1] == st.get("map_in") and args[0].startswith("#MapID_"):
			st["cc"], st["cc_text"] = ("map", self.names.const.num(args[0].lstrip("#"))), ln.text
			return
		if op == "bset" and len(args) == 2 and "Routine_Exit_Flags" in args[1] and args[0] == "#3":
			self.battle(sc, st)
			return
		if op == "clr" and args and args[0] == "(Panel_Num).w" and ENGINE_NEXT["picture_clear"]:
			# No panel counted any more (Cutscene_Ending between its picture runs, the dialogue's own included): the next
			# Panel_Create draws over none.
			self.clear_pictures(sc, st, always=True)
			return
		if op == "clr" and args and args[0] == "(a0)" and st["a0"] and st["a0"][0] == "item":
			self.take_give(sc, "take", st["a0"][1])
			st["a0"] = None
			return
		if op in BRANCHES:
			self.branch(sc, st, ln, i, target_of, label_name)
			return
		if op == "dbf":
			shake = st.pop("shake_loop", None)
			frames = self.loop_frames(i)
			if shake is not None and frames:
				# The camera stepped back and forth from a table each frame (Event_MonsenEarthquake): a shake as long as
				# the loop, its sound again every SHAKE_SOUND_SECONDS (the driver restarts it every 4th frame).
				seconds = round(frames / 60, 2)
				sc.add("cmd", f"shake {seconds} nowait")
				t = 0.0
				while shake and t + SHAKE_SOUND_SECONDS < seconds:
					sc.add("cmd", f"wait {SHAKE_SOUND_SECONDS}")
					sc.add("cmd", f"sound {shake} nowait")
					t += SHAKE_SOUND_SECONDS
				sc.add("cmd", f"wait {round(seconds - t, 2)}")
				self.stats["shakes"] += 1
			return  # a counted loop back: drawing or waiting
		if op in ("jsr", "jmp"):
			self.call(sc, st, args[0], i, target_of, label_name, tail=op == "jmp")
			return
		if op == "rts":
			# A cutscene over cleared planes returns to a caller that reloads the map and fades it in, the panels gone
			# (Cutscene_MeetingWren's).
			if st.get("blank_dark"):
				self.clear_pictures(sc, st)
				sc.add("cmd", f"fade in {FADE_SECONDS}")
			sc.add("return")
			return
		if op in ("pushdlg", "popdlg"):
			return
		if op == "movem":
			# Registers saved or restored around a call leave the condition codes as they were (RunEvent_PenguFeedStolen's
			# `movem.l (sp)+` between GetItem and its bne), and a pop gives back the values pushed.
			return
		if re.fullmatch(r"d[0-7]", dest):
			regs.pop(dest, None)
		if op == "lea" and dest == "a0":
			st["a0"] = None
			st["a0_slot"] = self.object_slot(st, args[0])
			art = re.fullmatch(r"\((\w+)\)\.l", args[0])
			st["a0_label"] = art.group(1) if art else None
			stats_of = re.fullmatch(r"\((\w+)_Stats\)(?:\.w)?", args[0])
			if args[0].startswith("(Inventory)"):
				# The inline free-slot scan: tst.b (a0)+ / bne back / move.b #ItemID_X, -$1(a0).
				st["a0"] = ("free", None)
			elif stats_of and stats_of.group(1).lower() in CHARACTERS:
				st["a0"] = ("char", stats_of.group(1).lower())
			elif stats_of and stats_of.group(1) == "Character":
				# Character_Stats is the first record, Chaz's.
				st["a0"] = ("char", CHARACTERS[0])
		st["cc"] = None
		st["cc_text"] = ln.text

	def store(self, sc, st, src, dst, ln):
		value = self.names.const.resolve(src)
		made = {"(a4)": "type", "$13(a4)": "palette", "$16(a4)": "art"}.get(dst)
		if made and self.names.const.num(value) is not None and self.create_field(sc, st, st["a4"], made, self.names.const.num(value)):
			return
		field = self.object_field(st, dst) if dst.endswith("(a4)") else None
		pos = re.fullmatch(r"(curr|dest)_([xy])_pos", field[1]) if field else None
		if field and field[1] == "facing_dir" and self.names.const.num(value) is not None and ENGINE_NEXT["face_direction"]:
			# An object turned at once.
			making = st.get("making", {}).get((st["area"], st["a4"][1])) if st["a4"] and st["a4"][0] == "obj" else None
			if making is not None:
				making["facing"] = FACINGS[self.names.const.num(value) & 0xC]
				return
			actor = self.subject(st)
			if actor:
				sc.add("cmd", ENGINE_NEXT["face_direction"].format(actor=actor, direction=FACINGS[self.names.const.num(value) & 0xC]))
				self.stats["turns"] += 1
			return
		if pos:
			# An object put on a cell (curr_) or sent walking there on its own while the event goes on (dest_).
			key = pos.group(1)
			got = st["dest"].setdefault(key, {})
			got[pos.group(2)] = self.names.const.num(value)
			if "x" in got and "y" in got:
				st["dest"].pop(key)
				slot = st["a4"]
				if key == "curr" and slot and slot[0] == "obj" and st["area"] and None not in got.values():
					self.place_made(sc, st, (st["area"], slot[1]), (got["x"] // 16, got["y"] // 16 + 1))
				actor = self.subject(st)
				if actor and None not in got.values():
					cell = (got["x"] // 16, got["y"] // 16 + 1)
					if key == "dest" and st["pos"].get(actor) == cell:
						return  # a destination set to where it stands, so it stays
					if key == "dest":
						sc.add("cmd", f"move {actor} to {cell[0]} 0 {cell[1]} nowait")
						st["pos"][actor] = cell
						st.setdefault("scripted", set()).add(actor)
					elif ENGINE_NEXT["place"]:
						sc.add("cmd", ENGINE_NEXT["place"].format(actor=actor, x=cell[0], y=cell[1]))
						st["pos"][actor] = cell
						# The pixel it was put on, for a camera aimed at it (good while it stays on that cell).
						st.setdefault("px", {})[actor] = (got["x"], got["y"], cell)
					else:
						# Put there at once: a fast walk stands in for a placement.
						sc.add("cmd", f"move {actor} to {cell[0]} 0 {cell[1]} speed 16")
					st["pos"][actor] = cell
					self.stats["moves"] += 1
				else:
					self.note(sc, "move", f"{field[1]} written: {self.unnamed(st) if not actor else 'a cell known only at run time'}")
			return
		if "Sound_Index" in dst:
			kind, audio = self.names.music(value)
			if kind == "sound" and "shake_loop" in st:
				st["shake_loop"] = audio
			before = len(sc.items)
			if kind == "music":
				sc.add("cmd", f"music play {audio}")
			elif kind == "sound":
				sc.add("cmd", f"sound {audio} nowait")
			elif kind == "stop":
				sc.add("cmd", "music stop")
			elif kind == "stop_cut":
				sc.add("cmd", "music stop cut")
			elif kind == "ambient":
				sc.add("cmd", f"ambient play {audio}")
			elif kind == "ambient_stop":
				sc.add("cmd", "ambient stop")
			elif kind == "none":
				pass
			else:
				self.note(sc, "audio", f"sound {src}")
			if re.search(r"\(Saved_Sound_Index\)", dst):
				# The track the map plays from now on, after battles and menus, until the next map loads.
				del sc.items[before:]
				if kind == "music":
					sc.add("cmd", f"music area {audio}")
					self.stats["area music changes"] += 1
				elif kind in ("stop", "stop_cut"):
					# Event_ZioNurvus, Event_DarkForce2, The Profound Darkness's: the battle's end (loc_44CA) plays the stop,
					# so no track comes back after it.
					sc.add("cmd", "music area none")
					self.stats["area music changes"] += 1
				else:
					self.note(sc, "audio", f"the area's music becomes {src}")
			elif "Saved_Sound_Index" in dst:
				# The battle sound effects' slots (Saved_Sound_Index_2 to _4).
				del sc.items[before:]
			return
		if "Event_Battle_Index" in dst:
			st["battle"] = self.names.const.num(value)
			return
		if "Event_Index" in dst:
			target = self.events.get(self.names.const.num(value))
			if target:
				sc.add("call", target)
			else:
				self.note(sc, "event", f"Event_Index {src} has no handler")
			return
		if "Field_Map_Index_2" in dst:
			return
		if "Map_Start_Char_Align" in dst:
			# Where the members stand after the handler's warp (loc_535D4's table): 0 on the leader, the default.
			placement = WARP_FOLLOWERS.get(self.names.const.num(value))
			k = st.get("warp_item")
			if placement and k is not None and k < len(sc.items) and sc.items[k][0] == "cmd" and sc.items[k][1].startswith("warp "):
				cmd, quiet = sc.items[k][1].removesuffix(" quiet"), sc.items[k][1].endswith(" quiet")
				sc.items[k] = ("cmd", f"{cmd} followers {placement}" + (" quiet" if quiet else ""))
				self.stats["warps with their followers placed"] += 1
			st["warp_item"] = None
			return
		if "Field_Map_Index" in dst:
			st["warp"] = {"map": self.names.const.num(value), "sym": src.lstrip("#")}
			return
		if "Map_Start_X_Pos" in dst and st["warp"]:
			st["warp"]["x"] = self.names.const.num(value)
			return
		if "Map_Start_Y_Pos" in dst and st["warp"]:
			st["warp"]["y"] = self.names.const.num(value)
			self.warp(sc, st, ln)
			return
		if "Current_Party_Slot" in dst:
			self.party_slots(sc, st, src, dst, ln)
			return
		slot = re.fullmatch(r"\$([0-9A-Fa-f]+)\(a0\)", dst)
		in_slots = slot and self.names.const.num("techs") is not None and \
			self.names.const.num("techs") <= int(slot.group(1), 16) < self.names.const.num("skills") + 16
		if re.match(r"#(TechID|SkillID)_", src) and (re.match(r"(techs|skills)\+\d+\(a0\)", dst) or in_slots) and st["a0"] \
			and st["a0"][0] == "char":
			# An ability the event writes into a character's technique or skill slots (Megid, Phonon, Wren's skills).
			ability, sym = self.names.ability(value)
			if ability:
				sc.add("cmd", f"learn {st['a0'][1]} {ability}")
				self.stats["abilities taught"] += 1
			else:
				self.note(sc, "ability", f"{sym} written to {st['a0'][1]}'s {dst}: no such ability in the battle import")
			return
		if "ItemID_" in src and ("(a0)" in dst) and st["a0"] and st["a0"][0] == "char":
			# Equipment the event writes into a character's slot: put on from nowhere, what was there gone, no message.
			item, sym = self.names.item(value)
			if item:
				sc.add("cmd", f"equip {st['a0'][1]} {item} replace silent")
				self.stats["equipment put on"] += 1
			else:
				self.note(sc, "equipment", f"{src.lstrip('#')} written to {st['a0'][1]}'s {dst}: no such equipment in the battle import")
			return
		if "ItemID_" in src and ("(a0)" in dst) and st["a0"]:
			if st["a0"][0] == "item":
				self.take_give(sc, "take", st["a0"][1])
			self.take_give(sc, "give", value, st)
			st["a0"] = None
			return
		if "ItemID_" in src:
			self.note(sc, "equipment", f"{src.lstrip('#')} written to {dst} (equipment change)")
			return

	def party_add(self, sc, st, char, macro=False):
		# Event_AddMacro gives the member its ATTACK in the macros (`macro`); a slot write alone gives none.
		if char in st["added"]:
			if macro and ("cmd", f"party add {char} silent") in sc.items:
				sc.items[sc.items.index(("cmd", f"party add {char} silent"))] = ("cmd", f"party add {char} silent macro")
			elif macro:
				sc.add("cmd", f"party add {char} silent macro")
			return
		st["added"].add(char)
		self.lineup_change(st, add=[char])
		# Event_AddMacro and the slot writes show nothing; the story text tells the join.
		sc.add("cmd", f"party add {char} silent" + (" macro" if macro else ""))
		self.stats["party add"] += 1

	def party_slots(self, sc, st, src, dst, ln):
		"""A write of one, two or four party slots (Current_Party_Slots is slot 1)."""
		m = re.search(r"Current_Party_Slot(?:s\b|_(\d))", dst)
		width = {"b": 1, "w": 2, "l": 4}.get(ln.size)
		value = self.names.const.expr(src)
		if not m or width is None or value is None:
			self.note(sc, "party", f"party slots set to {src}")
			return
		first = int(m.group(1)) if m.group(1) else 1
		slots = st.setdefault("slots", {})
		for k in range(width):
			byte = (value >> (8 * (width - 1 - k))) & 0xFF
			slots[first + k] = CHARACTERS[byte] if byte < len(CHARACTERS) else None
		for k in range(width):
			if slots[first + k]:
				self.party_add(sc, st, slots[first + k])
		# A write that names the leader and the slots after it orders them (Event_AlysFound puts Alys before Chaz),
		# without a notice.
		if first == 1 and width > 1 and slots[1]:
			order = [slots[1 + k] for k in range(width) if slots[1 + k]]
			if len(order) > 1:
				sc.add("cmd", PARTY_ORDER.format(members=" ".join(order)))
				self.stats["party reorder"] += 1
		if first == 1 and st["lineup"] is not None:
			# Slots are filled from the first: a written lineup ends at its first empty slot, else keeps the rest.
			written = []
			for k in range(width):
				if slots[1 + k] is None:
					break
				written.append(slots[1 + k])
			rest = [] if len(written) < width else [c for c in st["lineup"] if c not in written]
			st["lineup"] = written + rest
		if all(n in slots for n in range(1, 6)):
			# The whole lineup is known: everyone else leaves.
			here = set(slots.values())
			for char in CHARACTERS:
				if char not in here and char not in st.setdefault("removed", set()):
					st["removed"].add(char)
					sc.add("cmd", PARTY_REMOVE_SILENT.format(member=char))
					self.stats["party remove"] += 1

	def take_give(self, sc, verb, value, st=None):
		item, sym = self.names.item(value)
		vehicle = VEHICLES.get(sym.split("_", 1)[1]) if sym.startswith("ItemID_") else None
		if vehicle and verb == "give":
			place = self.names.areas.vehicle_marker(vehicle, (st or {}).get("last_warp"))
			if place:
				sc.add("cmd", f"vehicle give {vehicle} {place[0]} {place[1]}")
				self.stats["vehicle give"] += 1
				self.names.vehicles.add(vehicle)
				if item:
					# The vehicle's item, which calls it (game.json call_item).
					sc.add("cmd", f"give {item}")
			else:
				self.note(sc, "item", f"give {sym}: no marker on {VEHICLE_WORLDS[vehicle]} for the vehicle")
		elif item:
			sc.add("cmd", f"{verb} {item}")
			self.stats[verb] += 1
		else:
			self.note(sc, "item", f"{verb} {sym}: no such item or equipment in the battle import (key item)")

	def battle(self, sc, st):
		n = st["battle"]
		st["battle"] = None
		if n is None:
			self.note(sc, "battle", "battle flag set without a known Event_Battle_Index")
			return
		encounter = f"boss_{n:02d}"
		if encounter not in self.names.encounters:
			self.note(sc, "battle", f"event battle {n}: no encounter {encounter} in the battle import")
			return
		battle = f"battle {encounter} {BATTLE_OPENING_ENEMY_FIRST}" if n in ENEMY_FIRST_BATTLES else f"battle {encounter}"
		# loc_53546 after the battle: with Map_Load_Flags bit 3 (Event_KingRappy sets it) the members stand where they
		# were, without it (Event_Juza) bit 0, which every battle sets (loc_585C8), stacks them on the leader.
		if not any(ln.op == "bset" and ln.args[:1] == ["#3"] and "Map_Load_Flags" in "".join(ln.args[1:]) for ln in self.current_lines):
			self.stacking_battles.add(encounter)
		if n in STORY_LOSSES:
			# Zio's first battle ends on his third turn whatever happens (EnemyAttack_Zio3); the story goes on.
			sc.add("block", [f"{battle} until survive {STORY_LOSSES[n]}", "win", "lose", "end"])
		elif self.names.encounters[encounter]:
			# The carnivorous trees grow back for good (replace_fallen): the party runs, and the event goes on.
			sc.add("block", [battle, "win", "flee", "end"])
		else:
			sc.add("block", [battle, "win", "end"])
		self.stats["battle"] += 1
		# The map loads again after the battle, without the objects its data manager clears by a flag the handler set
		# before it (Event_Juza sets EventFlag_Juza, so Juza is gone): one the handler turned or moved is cleared here,
		# since the script's touch would keep it drawn.
		area = self.start_areas.get(sc.name)
		set_flags = {it[1].split()[1] for it in sc.items if it[0] == "cmd" and it[1].startswith("set ")}
		said = " ".join(str(x) for it in sc.items for x in it[1:])
		for h in self.names.areas.meta_hooks.get(area, []) if area else []:
			n = h["id"].removeprefix("npc_")
			if n.isdigit() and h.get("block_flag") in set_flags and not h.get("block_until") and re.search(rf"\bobj\.{area}\.{n}\b", said):
				self.clear_object(sc, area, int(n))

	def map_loaded(self, sc, st, i):
		# A map drawn under a palette faded in over cleared planes shows at once (Cutscene_Alshline's Zema), unless
		# a Pal_FadeIn comes before anything else happens (Cutscene_ProfHolt).
		st["blank"] = False
		if not (st.get("blank_dark") and st.get("palette")):
			return
		for ln in self.current_lines[i + 1:]:
			if ln.op == "rts" or (ln.op in ("jsr", "jmp", "bsr.w", "bsr.s", "bsr") and ln.args
					and re.sub(r"[()]|\.[lw]$", "", ln.args[0]) in SHOW_FIRST | SHOW_NEXT | {"PalFadeOut_ClrSpriteTbl", "Pal_FadeOut", "Pal_FadeIn"}):
				if ln.args and re.sub(r"[()]|\.[lw]$", "", ln.args[0]) == "Pal_FadeIn":
					return
				break
		sc.add("cmd", f"fade in {FADE_SECONDS}")
		st["dark"] = st["blank_dark"] = False

	def loop_frames(self, end):
		"""N + 1 for the `dbf dn` at line end of the handler whose loop starts after `moveq #N,dn`, else None."""
		lines = self.current_lines
		if end >= len(lines) or lines[end].op != "dbf" or len(lines[end].args) != 2 or not re.fullmatch(r"d[0-7]", lines[end].args[0]):
			return None
		top = next((k for k in range(end, -1, -1) if lines[k].label == lines[end].args[1]), None)
		if not top:
			return None
		count = next((ln for ln in reversed(lines[max(0, top - 3):top]) if ln.op), None)
		if count is None or count.op not in ("moveq", "move") or len(count.args) != 2 or count.args[1] != lines[end].args[0]:
			return None
		n = self.names.const.num(self.names.const.resolve(count.args[0]))
		return None if n is None else n + 1

	def facing_cycle(self, i):
		"""(turns, frames each) for Event_UpdateObjFacing at line i inside a counted loop that turns the object through
		facing_dir 0, 4, 8, $C in turn (Event_MonsenEarthquake's Gryz spinning): `moveq #0, d1` and `moveq #N, dn`
		before the label, `move.w d1, d0` and two `add.w d0, d0` before the call, VInt_Prepare calls, `addq.w #1, d1`,
		`cmpi.w #4, d1` and `dbf dn` back. None for any other code."""
		lines = self.current_lines
		end = next((k for k in range(i + 1, min(i + 16, len(lines))) if lines[k].op == "dbf"), None)
		top = next((k for k in range(i, max(-1, i - 8), -1) if end is not None and lines[k].label == lines[end].args[1]), None)
		if top is None or top < 2:
			return None
		count = self.names.const.num(self.names.const.resolve(lines[top - 1].args[0])) if lines[top - 1].op == "moveq" else None
		body = [(ln.op, tuple(ln.args)) for ln in lines[top:end] if ln.op]
		if (count is None or lines[top - 1].args[1] != lines[end].args[0] or (lines[top - 2].op, tuple(lines[top - 2].args)) != ("moveq", ("#0", "d1"))
				or body[:3] != [("move", ("d1", "d0")), ("add", ("d0", "d0")), ("add", ("d0", "d0"))]
				or ("addq", ("#1", "d1")) not in body or ("cmpi", ("#4", "d1")) not in body):
			return None
		frames = sum(1 for o, a in body if o == "jsr" and a and "VInt_Prepare" in a[0])
		return count + 1, frames

	def frame_loop(self, i):
		"""(frames, only_wait) for the counted loop around line i of the handler: `moveq #N,dn` before its label and
		`dbf dn` back to it after, N + 1 frames when each pass calls VInt_Prepare once; only_wait when VInt_Prepare is
		the only call in it. None outside such a loop."""
		lines = self.current_lines
		end = next((k for k in range(i + 1, min(i + 16, len(lines))) if lines[k].op == "dbf"), None)
		if end is None or len(lines[end].args) != 2 or not re.fullmatch(r"d[0-7]", lines[end].args[0]):
			return None
		reg = lines[end].args[0]
		top = next((k for k in range(i, max(-1, i - 16), -1) if lines[k].label == lines[end].args[1]), None)
		if top is None or top == 0:
			return None
		count = lines[top - 1]
		if count.op not in ("moveq", "move") or len(count.args) != 2 or count.args[1] != reg:
			return None
		n = self.names.const.num(self.names.const.resolve(count.args[0]))
		calls = [re.sub(r"[()]|\.[lw]$", "", ln.args[0]) for ln in lines[top:end] if ln.op in ("jsr", "bsr", "bsr.w", "bsr.s") and ln.args]
		if n is None or calls.count("VInt_Prepare") != 1:
			return None
		return n + 1, calls == ["VInt_Prepare"]

	def warps_before_return(self, i):
		"""Whether the next map the handler loads is a warp this converter writes; not a reload of the map the party
		is on (RefreshMap with no new map), and not a return to the caller, which reloads it."""
		for ln in self.current_lines[i + 1:]:
			if ln.op == "rts" or (ln.op in ("jsr", "jmp") and ln.args and "RefreshMap" in ln.args[0]):
				return False
			if ln.op == "move" and len(ln.args) == 2 and re.search(r"\(Field_Map_Index\)", ln.args[1]):
				# Only a warp this converter writes (a map with an area; not a flight backdrop such as ZelanSpace).
				return self.names.const.num(self.names.const.resolve(ln.args[0])) in self.names.areas.by_map
		return False

	def refreshes_map(self, ln) -> bool:
		"""Whether the handler draws the map its warp at line `ln` set with RefreshMap, before it returns or sets another."""
		lines = self.current_lines
		at = next((k for k, other in enumerate(lines) if other is ln), None)
		for other in lines[at + 1:] if at is not None else []:
			if other.op in ("jsr", "jmp") and other.args and "RefreshMap" in other.args[0]:
				return True
			if other.op in ("rts", "jmp") or (other.op == "move" and len(other.args) == 2 and re.search(r"\(Field_Map_Index\)", other.args[1])):
				return False
		return False

	def warp(self, sc, st, ln=None):
		w = st["warp"]
		st["warp"] = {}
		st["blank"] = False
		area = self.names.areas.by_map.get(w["map"])
		if area is None:
			self.note(sc, "warp", f"warp to {w['sym']}: no area for that map")
			return
		cell = (w["x"] // 2, w["y"] // 2 + 1)
		marker = self.names.areas.marker_near(area, cell)
		st["area"] = area
		st["pos"] = {c: self.names.areas.markers_by_name[area][marker] for c in st["lineup"] or []} if marker else {}
		st["trail"] = []
		# RefreshMap draws the new map inside the event, so FieldRoutine_PlaceName (run only at GameMode_LoadFieldMap's
		# end) names nothing: Event_PiataGuardsReprimand's landing in Piata from Motavia.
		quiet = " quiet" if self.refreshes_map(ln) else ""
		if marker:
			sc.add("cmd", f"warp {area} {marker}{quiet}")
			st["warp_item"] = len(sc.items) - 1
			st["last_warp"] = (area, marker)
			self.stats["warp"] += 1
		elif self.names.areas.floor_near(area, cell):
			# No marker there yet: one is added on the floor cell nearest the original's (hooks.json markers_needed, which
			# build_all.py and the scratch copy write into the area), so the warp lands where the original puts the party
			# (Cutscene_CrashLanding, whose cell is inside the walls).
			cell = self.names.areas.floor_near(area, cell)
			wanted = f"spawn_{cell[0]}_{cell[1]}"
			self.names.areas.needed[area].add((wanted, cell))
			self.names.areas.markers.setdefault(area, {})[cell] = wanted
			self.names.areas.markers_by_name.setdefault(area, {})[wanted] = cell
			st["pos"] = {c: cell for c in st["lineup"] or []}
			sc.add("cmd", f"warp {area} {wanted}{quiet}")
			st["warp_item"] = len(sc.items) - 1
			st["last_warp"] = (area, wanted)
			self.stats["warp"] += 1
			self.stats["warp markers added"] += 1
		else:
			self.note(sc, "warp", f"warp {area} to {cell[0]} {cell[1]}: the cell is outside the area's map, which has no floor")

	def show(self, sc, st, first, value=None, auto=False):
		tree = st["tree"]
		if first:
			n = self.names.const.num(value) if value is not None else None
			if n is None or tree is None:
				self.note(sc, "dialogue", f"dialogue {value if value is not None else 'from an object'} in tree {tree}: message not known")
				st["cursor"] = None
				return
			st["cursor"] = [self.messages.ref(tree, n), 1]
		cur = st["cursor"]
		if not cur:
			self.note(sc, "dialogue", "continues a dialogue whose message is not known")
			return
		ref, part = cur
		if self.messages.exists(ref) and part > self.messages.parts.get(ref, 0):
			other = self.messages.reached(ref, part)
			if other:
				self.note(sc, "dialogue", f"{ref} has no part {part}; the one message its branches reach with that part is {other}")
				cur[0] = ref = other
		joined = (self.messages.msgs.get(ref) or {}).get("joined_into")
		if joined and not self.messages.exists(ref):
			# convert_text.py joined this message into an earlier one (the prologue's screens), which already shows it.
			self.stats["messages shown with the one they are joined into"] += 1
		elif not self.messages.exists(ref) or part > self.messages.parts.get(ref, 0):
			self.note(sc, "dialogue", f"message {ref} part {part} does not exist")
		else:
			sc.add("call", message_event(ref, part))
			if auto:
				self.messages.auto.add(message_event(ref, part))
			self.stats["dialogue shown"] += 1
		cur[1] += 1

	def call(self, sc, st, arg, i, target_of, label_name, tail):
		kind, ref = target_of(i, arg)
		regs = st["regs"]
		d0 = regs.get("d0")
		st["cc"] = None
		done = False
		if kind == "global":
			if ref == "LoadVRAMAddressFromTileNumber":
				st["vram_tile"] = self.names.const.num(d0) if d0 is not None else None
			elif ref == "NemDecomp" and st.get("a0_label") and st.get("vram_tile") is not None:
				# Art the event decompresses into VRAM (Event_ZioNurvus's Zio and its beam): what the objects it makes are
				# drawn from, over the map's own sprite uploads.
				st["uploads"] = [u for u in st.get("uploads", []) if u[0] != st["vram_tile"]] + [(st["vram_tile"], st["a0_label"])]
			if ref in ("EventFlags_Set", "EventFlags_Clear", "ChestFlags_Set", "ChestFlags_Clear", "TempEveFlags_Set", "TempEveFlags_Clear"):
				prefix = {"Ev": "EventFlag_", "Ch": "ChestFlag_", "Te": "TempEveFlag_"}[ref[:2]]
				flag = self.names.flag(prefix, d0) if d0 is not None else None
				if flag:
					sc.add("cmd", f"{'clear' if ref.endswith('Clear') else 'set'} {flag}")
				else:
					self.note(sc, "flag", f"{ref} with a flag computed at run time")
				done = True
			elif ref in ("EventFlags_Test", "ChestFlags_Test", "TempEveFlags_Test"):
				prefix = {"Ev": "EventFlag_", "Ch": "ChestFlag_", "Te": "TempEveFlag_"}[ref[:2]]
				flag = self.names.flag(prefix, d0) if d0 is not None else None
				st["cc"], st["cc_text"] = (("flag", flag) if flag else None), f"{ref} {d0}"
				done = True
			elif ref == "TempEveFlags_Toggle":
				flag = self.names.flag("TempEveFlag_", d0) if d0 is not None else None
				if flag:
					sc.add("block", [f"if {flag}", f"\tclear {flag}", "else", f"\tset {flag}", "end"])
				else:
					self.note(sc, "flag", "TempEveFlags_Toggle with a flag computed at run time")
				done = True
			elif ref == "GetItem":
				st["a0"] = ("item", d0)
				st["cc"], st["cc_text"] = ("item", d0), f"GetItem {d0}"
				done = True
			elif ref == "GetFreeInventorySlot":
				st["a0"] = ("free", None)
				done = True
			elif ref in SHOW_FIRST or ref in SHOW_NEXT:
				self.show(sc, st, ref in SHOW_FIRST, d0 if ref in SHOW_FIRST else None, auto=ref in AUTO_DIALOGUE)
				if ref in TIMED_DIALOGUE_CLOSE and st.get("label") in TIMED_PANEL_LOADS:
					sc.add("cmd", f"wait {round(TIMED_DIALOGUE_CLOSE[ref] / 60, 2)}")
					self.stats["dialogue closes timed"] += 1
				done = True
			elif ref == "GetDialogueByID":
				n = self.names.const.num(d0) if d0 is not None else None
				st["cursor"] = [self.messages.ref(st["tree"], n), 1] if n is not None and st["tree"] else None
				done = True
			elif ref == "DialogueTreesToRAM":
				m = re.fullmatch(r"DialogueTree(\d+)", str(d0))
				st["tree"] = int(m.group(1)) if m else None
				if not m:
					self.note(sc, "dialogue", f"dialogue tree {d0} not known")
				elif st.get("label") in TIMED_PANEL_LOADS and self.tree_frames.get(st["tree"]):
					# the tree's KosDecomp holds the handler before its first action (TREE_LOAD_FRAMES)
					sc.add("cmd", f"wait {round(self.tree_frames[st['tree']] / 60, 2)}")
					self.stats["dialogue tree loads timed"] += 1
				done = True
			elif ref == "Event_AddMacro":
				char = self.names.character(d0)
				if char:
					self.party_add(sc, st, char, macro=True)
				else:
					self.note(sc, "party", f"macro for character {d0}")
				done = True
			elif ref == "loc_5A6E8":
				old, new = self.names.character(d0), regs.get("d1")
				if old and new is not None and self.names.const.num(new) is not None and self.names.const.num(new) < 0:
					sc.add("cmd", PARTY_REMOVE_SILENT.format(member=old))
					self.lineup_change(st, remove=[old])
					self.stats["party remove"] += 1
				elif old and self.names.character(new):
					sc.add("cmd", PARTY_REMOVE_SILENT.format(member=old))
					self.lineup_change(st, remove=[old])
					self.party_add(sc, st, self.names.character(new))
					self.stats["party remove"] += 1
				else:
					self.note(sc, "party", f"party slot change for {d0} -> {new}")
				done = True
			elif ref == "RecoverStats":
				sc.add("cmd", "rest")
				self.stats["rest"] += 1
				done = True
			elif ref in ("InitVRAMAndCRAM", "ClearPlanes_A_B_Buf"):
				st["blank"] = True
				if ref == "InitVRAMAndCRAM" and not st.get("dark"):
					# It opens with PalFadeOut_ClrSpriteTbl: the screen shown fades out first (Cutscene_Ending over the map
					# just loaded).
					sc.add("cmd", f"fade out {FADE_SECONDS}")
					st["dark"] = True
					self.stats["fade outs before a VRAM clear"] += 1
				if ref == "InitVRAMAndCRAM":
					# VRAM cleared: no panel's art is left, whichever event drew it (Cutscene_MeetingWren's after
					# Cutscene_ZioDefeated's).
					self.clear_pictures(sc, st, always=True)
				done = True
			elif ref == "Map_LoadChunks" and st.get("label") in TIMED_PANEL_LOADS:
				# Its decompression holds the scene as a panel's load does.
				sc.add("cmd", f"wait {round(MAP_CHUNKS_FRAMES / 60, 2)}")
				self.stats["map chunk loads timed"] += 1
				done = True
			elif ref in ("Pal_IncreaseTone", "loc_58666", "VInt_Prepare") and self.frame_loop(i) is not None:
				# A counted loop of frames (`moveq #N,dn` / label / ... / `dbf dn`): Pal_IncreaseTone steps the palette
				# toward white every 4th frame and loc_58666 back toward Palette_Table_Buffer_2, 7 steps each; a loop of
				# VInt_Prepare alone waits its frames.
				frames, only_wait = self.frame_loop(i)
				if ref == "VInt_Prepare" and only_wait:
					sc.add("cmd", f"wait {round(frames / 60, 2)}")
					self.stats["frame loop waits"] += 1
				elif ref != "VInt_Prepare":
					fading = min(frames, WHITE_STEP_FRAMES * WHITE_STEPS)
					# Over cleared planes the colours go white and back to the black around the panels
					# (Cutscene_AeroPrism): a white tint, which leaves the black fade standing; else a white fade.
					look = "tint 255 255 255" if st.get("blank_dark") else "white"
					sc.add("cmd", f"fade {'out' if ref == 'Pal_IncreaseTone' else 'in'} {round(fading / 60, 2)} {look}")
					if frames > fading:
						sc.add("cmd", f"wait {round((frames - fading) / 60, 2)}")
					self.stats["white fades"] += 1
				done = True
			elif ref in ("Pal_FadeIn",):
				# Planes cleared and no map loaded since: the original fades in a black scene (Event_GameStart's
				# first line, the narration after Aiedo), so the scene stays faded out under the text.
				st["palette"] = True
				if st.get("blank") and not DIALOGUE_OVER_FADE:
					# The box would be under the fade: a black area when the handler warps on, else the scene as it is.
					if st["area"] == BLANK_AREA["id"]:
						if st.get("dark"):
							sc.add("cmd", f"fade in {FADE_SECONDS}")
					elif self.warps_before_return(i):
						sc.add("cmd", f"warp {BLANK_AREA['id']} {BLANK_AREA['marker']}")
						if st.get("dark"):
							sc.add("cmd", f"fade in {FADE_SECONDS}")
						st["area"], st["pos"] = BLANK_AREA["id"], {}
						self.stats["black scenes in the blank area"] += 1
					else:
						if st.get("dark"):
							sc.add("cmd", f"fade in {FADE_SECONDS}")
						self.stats["black scenes over the current area"] += 1
					st["dark"] = st["blank_dark"] = st["blank"] = False
				elif st.get("blank"):
					if not st.get("dark"):
						sc.add("cmd", "fade out 0")
					if st.get("label") in TIMED_PANEL_LOADS:
						# The fade's frames pass over the black screen all the same.
						sc.add("cmd", f"wait {FADE_SECONDS}")
					st["dark"] = st["blank_dark"] = True
					self.stats["fade in over cleared planes"] += 1
				else:
					sc.add("cmd", f"fade in {FADE_SECONDS}")
					st["dark"] = st["blank_dark"] = False
				done = True
			elif ref in ("PalFadeOut_ClrSpriteTbl", "Pal_FadeOut"):
				if not st.get("blank_dark"):
					sc.add("cmd", f"fade out {FADE_SECONDS}")
				st["dark"] = True
				st["palette"] = False
				done = True
			elif ref == "RefreshMap":
				# The map's planes drawn again over the panels the event showed (Cutscene_ZioDefeated's last three).
				self.clear_pictures(sc, st)
				self.note(sc, "map", ref)
				self.map_loaded(sc, st, i)
				done = True
			elif ref in WAITS:
				n = self.names.const.num(d0) if d0 is not None else None
				if st.get("text_hold") and not PROLOGUE_HOLDS:
					# The hold of text drawn on a plane: the lines here wait for the player instead.
					st["text_hold"] = False
					self.stats["text holds dropped"] += 1
				elif n is not None and n >= 0:
					if st.get("text_hold"):
						# The prologue's screen held for 15 s whatever is pressed (VInt_PrepareLoop reads no button): the
						# remake waits as long once its line is read.
						st["text_hold"] = False
						self.stats["text holds kept"] += 1
					sc.add("cmd", f"wait {round((n + 1) / 60, 2)}")
					for key in sorted(st.pop("vanishing", ())):
						# An effect whose routine clears its slot once its animation ends (Event_EclipseTorchUsed's
						# flashes): gone after the event's next wait.
						if self.destroy(sc, st, key):
							self.stats["made effects gone after a wait"] += 1
				done = True
			elif ref in TEXT_REVEAL:
				st["text_hold"] = True
				done = True
			elif ref == "GameStart_PlaneAFadeOut":
				# The prologue's text fades out over 20 frames (the dbf loop around it), after the narration window's hold.
				sc.add("cmd", f"wait {round(PROLOGUE_TEXT_FADE_FRAMES / 60, 2)}")
				done = True
			elif ref in PALETTE_FADES and st.get("fade_wait") is not None:
				# loc_5B168 takes every colour channel one level toward black a step, loc_5B1B8 one toward
				# Palette_Table_Buffer_2 (the screen's own colours, faded in from black), ($FFFFED52) + 1 frames a step.
				way, steps = PALETTE_FADES[ref]
				sc.add("cmd", f"fade {way} {round(steps * (st['fade_wait'] + 1) / 60, 2)}")
				st["dark"] = way == "out"
				self.stats["palette fades by step time"] += 1
				done = True
			elif ref in PRESENTATION:
				self.present(sc, st, ref, regs)
				done = True
			elif ref == "FindCharacterSlot":
				# d1 = the party slot of character d0, negative when the character is not in the party.
				char = self.names.character(d0) if d0 is not None else None
				st["cc"], st["cc_text"] = (("member", char) if char else None), f"FindCharacterSlot {d0}"
				done = True
			elif ref == "Event_GetCharacter":
				# a4 = the party slot of character d0 (FindCharacterSlot); a character not in the party leaves a4 as it was,
				# and its N flag set for a `bmi` (the slot's `lsl.w #6, d1` clears it for a member).
				char = self.names.character(d0) if d0 is not None else None
				if char and (st["lineup"] is None or char in st["lineup"]):
					st["a4"] = ("member", char)
				st["cc"], st["cc_text"] = (("member", char) if char else None), f"Event_GetCharacter {d0}"
				done = True
			elif ref in ENGINE or ref.startswith(("FieldObj_", "Field_")):
				table = self.asm.table("FieldObjectsJmpTbl", "bra")
				key = (st["area"], st["a4"][1]) if st["area"] and st["a4"] and st["a4"][0] == "obj" else None
				made = st.get("making", {}).get(key) or (self.created.get(key) if key in self.created_here(st) else None) if key else None
				if made is not None and made["type"] == -1 and ref in table:
					# A routine run on an object made with a type known only at run time: it is that routine's object
					# (Event_FaintingPriest's invisible block).
					made["type"] = table.index(ref) * 4
				self.stats["engine calls dropped"] += 1
				done = True
			elif ref in self.events_by_label:
				sc.add("call", self.events_by_label[ref])
				done = True
			elif ref == PD_LIGHTNING:
				self.lightning(sc)
				done = True
			elif ref in PALETTE_TINTS:
				sc.add("cmd", PALETTE_TINTS[ref])
				self.stats["palette tints"] += 1
				done = True
			elif ref.startswith("loc_") and ref in self.asm.labels and self.in_sections(ref):
				sc.add("call", self.fragment(ref, st["tree"]))
				done = True
			if not done:
				self.note(sc, "call", f"{'jmp' if tail else 'jsr'} {ref}")
		elif kind == "local":
			if tail and ref <= i:
				self.note(sc, "loop", f"jmp back to line {self.current_lines[ref].no} dropped (loops only to wait or animate)")
				return
			if tail:
				sc.add("goto", label_name(ref))
				return
			lab = self.current_lines[ref].label
			if lab and lab[0] not in "+-/":
				sc.add("call", self.fragment(lab, st["tree"]))
			else:
				self.note(sc, "call", f"jsr to an anonymous label at line {self.current_lines[ref].no}")
		else:
			self.note(sc, "call", f"indirect call {arg}")
			st["cc_text"] = f"the result of the indirect call {arg}"
		for r in ("d0", "d1", "d2", "d3", "d4", "d5", "d6", "d7"):
			regs.pop(r, None)
		st["facing_regs"] = {}
		st["step_regs"] = {}
		if tail:
			if st.get("blank_dark"):
				self.clear_pictures(sc, st)
				sc.add("cmd", f"fade in {FADE_SECONDS}")
			sc.add("return")

	def lightning(self, sc):
		"""loc_78ECE, before The Profound Darkness speaks: PD_LIGHTNING_FRAMES frames in which a counter from 16 counts
		down a frame at a time; below 8 each frame brightens the palette toward white (a flash of 8 frames, which the
		map update's palette copy ends), Tandle sounds at 7, and at 0 the counter starts again at 9 plus a random 0 to
		127 (UpdateRNGSeed2 & $7F), here its mean."""
		frames, d6, at, flashes = PD_LIGHTNING_FRAMES, 16, 0, []
		for f in range(frames):
			d6 -= 1
			if d6 == 7:
				flashes.append(f)
			if d6 == 0:
				d6 = 9 + PD_LIGHTNING_RANDOM
		for f in flashes:
			if f > at:
				sc.add("cmd", f"wait {round((f - at) / 60, 2)}")
			sc.add("cmd", "sound sfx_tandle nowait")
			sc.add("cmd", f"fade out {round(min(8, frames - f) / 60, 2)} white")
			sc.add("cmd", "fade in 0 white")
			at = min(frames, f + 8)
		if frames > at:
			sc.add("cmd", f"wait {round((frames - at) / 60, 2)}")
		self.stats["lightning loops"] += 1

	def in_sections(self, label):
		n = self.asm.labels[label]
		return any(a <= n < b for a, b in self.sections)

	def branch(self, sc, st, ln, i, target_of, label_name):
		op, cc = ln.op, st["cc"]
		kind, ref = target_of(i, ln.args[0])
		if op == "bsr":
			if kind == "local":
				lab = self.current_lines[ref].label
				if lab == PD_LIGHTNING:
					self.lightning(sc)
				elif lab in PALETTE_TINTS:
					sc.add("cmd", PALETTE_TINTS[lab])
					self.stats["palette tints"] += 1
				elif lab and lab[0] not in "+-/":
					sc.add("call", self.fragment(lab, st["tree"]))
				else:
					self.note(sc, "call", f"bsr to an anonymous label at line {self.current_lines[ref].no}")
			else:
				self.call(sc, st, ln.args[0], i, target_of, label_name, tail=False)
			return
		if kind == "local" and ref <= i and st["a0"] == ("free", None) and re.match(r"tst\.b\s+\(a0\)\+", st["cc_text"]):
			self.stats["inventory scans"] += 1
			return  # the scan for a free inventory slot before a give
		cond = None
		if op != "bra":
			item = self.names.item(cc[1])[0] if cc and cc[0] == "item" else None
			if cc and cc[0] in ("flag", "answer") and op in ("bne", "beq"):
				positive = (op == "bne") if cc[0] == "flag" else (op == "beq")
				cond = cc[1] if positive else f"not {cc[1]}"
			elif cc and cc[0] == "money" and op in MONEY_TESTS:
				# The comparison is money against the amount: carry clear (or a positive difference) is enough.
				cond = f"money {MONEY_TESTS[op]} {cc[1]}"
				self.stats["money tests"] += 1
			elif item and op in ("bne", "beq"):
				# GetItem clears d0 (Z set) when the inventory holds the item.
				cond = f"item {item}" if op == "beq" else f"not item {item}"
				self.stats["item tests"] += 1
			elif cc and cc[0] in ("leader", "music", "tile") and cc[1] and op in ("beq", "bne"):
				# The leader (Current_Party_Slot_1), the map's saved track, the collision code under the leader (R147).
				cond = f"{cc[0]} {cc[1]}" if op == "beq" else f"not {cc[0]} {cc[1]}"
				self.stats[f"{cc[0]} tests"] += 1
			elif cc and cc[0] == "member" and op in ("bmi", "bpl"):
				cond = f"not party {cc[1]}" if op == "bmi" else f"party {cc[1]}"
				self.stats["party tests"] += 1
			elif cc and cc[0] == "slot" and op in ("bmi", "bpl"):
				# The party's size, counted into a variable: the slot is empty (bmi) when fewer members are in it.
				sc.add("block", [f"var {PARTY_SIZE_VAR} = 0"] + [line for c in CHARACTERS for line in (f"if party {c}", f"\tvar {PARTY_SIZE_VAR} += 1", "end")])
				self.names.vars.add(PARTY_SIZE_VAR)
				cond = f"{PARTY_SIZE_VAR} {'<' if op == 'bmi' else '>='} {cc[1]}"
				self.stats["party size tests"] += 1
			elif cc and cc[0] == "vehicle" and op in ("beq", "bne"):
				# Vehicle_Index is 0 on foot and the vehicle's id aboard.
				aboard = [f"aboard {v}" for v in VEHICLES.values()]
				cond = " or ".join(aboard) if op == "bne" else " and ".join(f"not {t}" for t in aboard)
				self.stats["vehicle tests"] += 1
			elif cc and cc[0] == "map" and cc[1] is not None and op in ("beq", "bne"):
				area = self.names.areas.by_map.get(cc[1])
				if st["area"] and st["area"] != BLANK_AREA["id"]:
					# The event runs in one known area: the test is decided here.
					holds = (st["area"] == area) == (op == "beq")
					self.stats["map tests decided by the event's area"] += 1
					if not holds:
						return
					cond = None
					op = "bra"
				elif area:
					# The area the party is on (R147).
					cond = f"area {area}" if op == "beq" else f"not area {area}"
					self.stats["map tests"] += 1
				else:
					self.note(sc, "branch", f"{ln.text.split(None, 1)[0]} {ln.args[0]} not taken: depends on a map that is no area")
					cond = UNKNOWN_FLAG
					self.names.flags.add(UNKNOWN_FLAG)
			else:
				why = st["cc_text"] or "an earlier instruction"
				if cc and cc[0] == "item":
					why = f"whether the party has {cc[1]} (not in the battle import)"
				self.note(sc, "branch", f"{ln.text.split(None, 1)[0]} {ln.args[0]} not taken: depends on {why}")
				cond = UNKNOWN_FLAG
				self.names.flags.add(UNKNOWN_FLAG)
		if kind == "local":
			if ref <= i:
				self.note(sc, "loop", f"{op} back to line {self.current_lines[ref].no} dropped (loops only to wait or animate)")
				return
			if cond:
				sc.add("if_goto", cond, label_name(ref))
			else:
				sc.add("goto", label_name(ref))
				if st["per_area"] and ref > i:
					# Written for one area: what the jump passes over does not run there, so its register writes (the
					# object each map picks) do not count.
					st["skip_to"] = ref
			return
		if kind == "global":
			target = self.events_by_label.get(ref)
			if target is None and ref.startswith(("loc_", "RunEvent_")) and ref in self.asm.labels and self.in_sections(ref):
				target = self.fragment(ref, st["tree"])
			if target is None:
				self.note(sc, "call", f"{op} {ref}")
				return
			if cond:
				sc.add("if_call", cond, target)
			else:
				sc.add("call", target)
				sc.add("return")
			return
		self.note(sc, "call", f"{op} {ln.args[0]}: anonymous label not found")


# ---------------------------------------------------------------------------
# Areas


class Areas:
	def __init__(self, folder, handoff):
		self.by_map, self.markers, self.region, self.extras, self.data = {}, {}, {}, {}, {}
		self.markers_by_name = {}
		self.chest_flags = set()
		self.needed = defaultdict(set)
		self.tree_of_map = {}
		self.meta_hooks = {}
		if folder and (folder / "meta" / "hooks.json").exists():
			self.meta_hooks = load_json(folder / "meta" / "hooks.json")
		if folder and (folder / "meta" / "extras.json").exists():
			self.extras = load_json(folder / "meta" / "extras.json")
			for area, extra in self.extras.items():
				self.by_map.setdefault(int(extra["map_id"].lstrip("$"), 16), area)
				data = load_json(folder / f"{area}.json")
				self.data[area] = data
				self.markers[area] = {tuple(c): m for m, c in data.get("markers", {}).items()}
				self.markers_by_name[area] = {m: tuple(c) for m, c in data.get("markers", {}).items()}
				self.region[area] = data.get("region")
				self.chest_flags |= {c["flag"] for c in data.get("chests", []) if "flag" in c}
		trees = {e["rom"].lower(): int(e["label"].removeprefix("DialogueTree")) for e in load_json(handoff / "dialogue" / "catalogue.json")}
		for path in sorted((handoff / "maps").glob("map_*.json")):
			m = load_json(path)
			tree = trees.get(str(m.get("dialogue_tree", "")).lower())
			if tree:
				self.tree_of_map[m["id"]] = tree

	def floor_near(self, area, cell):
		"""The floor cell nearest `cell` in the area's map (the cell itself when it is floor), None for a cell outside it."""
		rows = self.data.get(area, {}).get("map")
		rows = rows if isinstance(rows, list) else []
		if not (0 <= cell[1] < len(rows) and 0 <= cell[0] < len(rows[cell[1]])):
			return None
		floors = [(x, y) for y, row in enumerate(rows) for x, ch in enumerate(row) if ch == "."]
		return min(floors, key=lambda c: (abs(c[0] - cell[0]) + abs(c[1] - cell[1]), c[1], c[0]), default=None)

	def marker_near(self, area, cell):
		marks = self.markers.get(area, {})
		if cell in marks:
			return marks[cell]
		for dx, dy in ((0, 1), (0, -1), (1, 0), (-1, 0)):
			if (cell[0] + dx, cell[1] + dy) in marks:
				return marks[(cell[0] + dx, cell[1] + dy)]
		return None

	def vehicle_marker(self, vehicle, last_warp):
		"""Where a vehicle the event gives waits: the marker the event warped the party to on the vehicle's world,
		else the one its spaceport's door leads to; a vehicle that crosses water, the marker beside water
		nearest to that one."""
		world = VEHICLE_WORLDS[vehicle]
		if world not in self.data:
			return None
		named = {m: c for c, m in self.markers[world].items()}
		if last_warp and last_warp[0] == world:
			home = last_warp[1]
		else:
			port = self.data.get(VEHICLE_HOMES[world], {})
			home = next((e["marker"] for e in port.get("exits", []) if e["to"] == world and e["marker"] in named), None)
		if home is None:
			return None
		if "water" not in VEHICLE_FIELD[vehicle]["crosses"]:
			return world, home
		grid = self.data[world]["map"]

		def wet(c):
			return any(0 <= y < len(grid) and 0 <= x < len(grid[y]) and grid[y][x] == "~"
				for x, y in ((c[0] + 1, c[1]), (c[0] - 1, c[1]), (c[0], c[1] + 1), (c[0], c[1] - 1)))

		hx, hy = named[home]
		shore = sorted((abs(c[0] - hx) + abs(c[1] - hy), m) for m, c in named.items() if wet(c))
		return (world, shore[0][1]) if shore else None

	def tree(self, area):
		extra = self.extras.get(area)
		return self.tree_of_map.get(int(extra["map_id"].lstrip("$"), 16)) if extra else None


# The area the Landale's port lands in on Rykros (the first flight there plays Cutscene_Rykros).
RYKROS_LANDING = "le_roof_room"

# FieldObj_Xanafalgue: object 0 of the academy basement wanders until the leader's y passes $100 (feet on row 18 or
# below), then runs left at 4 px a frame to x $1A0 (cell 25), sets TempEveFlag_Xanafalgue and deletes itself;
# MapDataMan_PiataBasement leaves it out while the flag holds, and MapDataMan_NearPiataBasement clears the flag
# until EventFlag_Igglanova. `speed` 2 matches the run against the walk.
# Handlers whose pictures cost their load time: Panel_Create's NemDecomp writes about PANEL_TILES_PER_FRAME tiles of
# art a frame (Cutscene_Ending's holds against the cartridge: 1778 tiles in 117 frames between the music and the second
# line), and Pal_FadeIn over cleared planes still takes its frames.
TIMED_PANEL_LOADS = {"Cutscene_Ending"}
PANEL_TILES_PER_FRAME = 15.2
# And their DialogueTreesToRAM: KosDecomp of the tree into Dialogue_Trees, at convert_maps.LOAD_FRAMES's rate per
# decompressed byte (Cutscene_Ending's 6630-byte tree 42: its music 6 frames after the field returns, the field's
# place name and event check taking 2).
TREE_LOAD_FRAMES = 0.00062
# Event_RunDialogue4 after its lines: DMAPlane_A_VInt, the portrait's and the text's Window_Destroy and
# Map_LoadChunks, 36 frames against the cartridge (the ending's second and third messages, from the last page's end to
# the art and the holds after it).
TIMED_DIALOGUE_CLOSE = {"Event_GetAndRunDialogue4": 36, "Event_RunDialogue4": 36}
# Map_LoadChunks in those handlers (Cutscene_Ending's, after its lines and the fade to white): the cartridge goes from
# the end of the white loop to the music $77 + 1 frames later and 28 more, the chunks' decompression.
MAP_CHUNKS_FRAMES = 28
# loc_5B168 and loc_5B1B8: a fade out over the 14 levels of a channel ($E) to black, and a fade in over them and the
# step that finds nothing left to change.
PALETTE_FADES = {"loc_5B168": ("out", 14), "loc_5B1B8": ("in", 15)}
# loc_78ECE (Cutscene_ProfoundDarkness): $258 + 1 frames of lightning; the random part of its gap, 0 to 127, as its mean.
PD_LIGHTNING = "loc_78ECE"
PD_LIGHTNING_FRAMES = 0x258 + 1
PD_LIGHTNING_RANDOM = 64
# Event_PickingFifthCharacter's table of companions and the dialogue tree its messages are in.
PICK_TABLE = "loc_72182"
PICK_TREE = 39

# Handlers that make a joining member the leader on the map object's cell (Event_AlysFound: Character_1 takes Alys's
# position, facing left, Chaz behind on his own), after the object stepped to the leader's row when it stood on
# another: `place leader at` (0.23) after the lineup's order, and per trigger row a step of the object first.
LEADER_ON_OBJECT = {"Event_AlysFound": {"area": "piata_academy_f1", "object": 7, "facing": "west", "run": "run.finding_alys"}}
FIELD_OBJECT_FLIGHTS = [
	{"routine": "FieldObj_Xanafalgue", "area": "academy_basement", "object": 0, "trigger_row": 18, "to": (25, 19), "speed": 2,
		"flag": "temp.xanafalgue", "event": "xanafalgue_flees", "manager": "MapDataMan_NearPiataBasement",
		"clear_area": "piata_academy_near_basement", "clear_unless": "story.igglanova"},
]


# XYRangeJmpTbl (as convert_maps.py): the cells, from the trigger's corner, the leader may face to use it.
RANGE_BOXES = {3: (1, 1), 1: (4, 4), 2: (2, 2), 9: (2, 1), 0xA: (1, 6), 0xB: (4, 2), 0xC: (1, 2), 0xD: (6, 1), 0xE: (4, 1)}


def place_hooks(data, wanted, dropped):
	"""Put each hook on a cell the data check accepts: free, with reachable floor beside it, walls first.

	wanted: (hook, candidate cells). An NPC has its own cell; an interaction area has its range box. An
	interact hook makes its cell solid, so a floor cell is taken only if every exit and every object that
	could be reached before can still be reached.
	"""
	grid = data["map"]
	h, w = len(grid), len(grid[0]) if grid else 0
	markers = {tuple(c) for c in data.get("markers", {}).values()}
	exits = {tuple(e["at"]) for e in data.get("exits", [])}
	objects = set()
	for kind in ("chests", "shops", "rests", "ports", "hooks"):
		objects |= {tuple(e["at"]) for e in data.get(kind, [])}
	taken = exits | markers | objects

	def near(c):
		return ((c[0] + 1, c[1]), (c[0] - 1, c[1]), (c[0], c[1] + 1), (c[0], c[1] - 1))

	def reach(solid):
		def floor(c):
			return 0 <= c[0] < w and 0 <= c[1] < h and grid[c[1]][c[0]] == "." and c not in solid
		seen, todo = set(), [c for c in markers if floor(c)]
		while todo:
			c = todo.pop()
			if c not in seen:
				seen.add(c)
				if c not in exits or c in markers:  # stepping on an exit leaves the area
					todo += [n for n in near(c) if floor(n) and n not in seen]
		return seen

	def served(seen, solid):
		return {c for c in exits if c in seen} | {c for c in solid if any(n in seen for n in near(c))}

	solid = set(objects)
	seen = reach(solid)
	before = served(seen, solid)
	placed = []
	for hook, cells in wanted:
		choice = None
		for wall_first in (True, False):
			for c in cells:
				if not (0 <= c[0] < w and 0 <= c[1] < h) or c in taken or (grid[c[1]][c[0]] == ".") == wall_first:
					continue
				if not any(n in seen and n not in solid for n in near(c)):
					continue
				if grid[c[1]][c[0]] == ".":
					trial = reach(solid | {c})
					if not before <= served(trial, solid | {c}) | {c}:
						continue
				choice = c
				break
			if choice:
				break
		if choice is None:
			dropped.append(f"{data['id']}: {hook['id']} ({hook['event']}): no free cell next to reachable floor that blocks nothing")
			continue
		hook["at"] = list(choice)
		taken.add(choice)
		solid.add(choice)
		if grid[choice[1]][choice[0]] == ".":
			seen = reach(solid)
		before = served(seen, solid)
		placed.append(hook)
	return placed


NO_EVENT = "RunEvent_NoEvent"
# Branch to RunEvent_NoEvent after cmpi #v, pos: the event needs the opposite relation of pos to v.
NEEDS = {"bne": "==", "beq": "!=", "bcs": ">=", "blo": ">=", "bcc": "<", "bhs": "<", "bhi": "<=", "bls": ">"}
FLAG_TESTS = {"EventFlags_Test": "EventFlag_", "TempEveFlags_Test": "TempEveFlag_", "ChestFlags_Test": "ChestFlag_"}


def run_event_conditions(asm, const, names, label):
	"""A run-event trigger read as a conjunction: [(flag, must_be_set)], [(axis, relation, pixels)] and the
	Event_Index it starts. A position test may branch to code of its own instead of RunEvent_NoEvent (another
	trigger elsewhere on the map, not hooked); tests after the Event_Index are the script's, and so is an item test,
	which the started script makes again. None when the code is anything else (tile tests, range tables)."""
	flags, pos, target, d0, pending, axis_reg = [], [], None, None, None, {}
	i = asm.labels[label] + 1
	while i < len(asm.lines):
		ln = asm.lines[i]
		i += 1
		if ln.label and ln.label[0] not in "+-/" and target is None:
			return None
		op, args = ln.op, ln.args
		if op is None:
			continue
		if target is not None and op not in ("moveq", "rts"):
			# Tests after the first Event_Index pick another event in the same place (later_index_wins); the
			# script makes that choice, the hook only needs the place.
			continue
		if op in ("moveq", "move") and len(args) == 2 and args[0].startswith("#") and args[1] == "d0":
			d0 = const.resolve(args[0])
		elif op in ("jsr", "bsr") and re.sub(r"[()]|\.[lw]$", "", args[0]) in FLAG_TESTS:
			prefix = FLAG_TESTS[re.sub(r"[()]|\.[lw]$", "", args[0])]
			flag = names.flag(prefix, d0) if d0 is not None else None
			if not flag:
				return None
			pending = ("flag", flag)
		elif op == "lea" and args[0].startswith("(Character_1)"):
			continue
		elif op == "jsr" and args[0].startswith("(GetItem)"):
			# An item test (RunEvent_PenguFeedStolen): the started script tests the item again, so the hook needs only
			# the place.
			pending = ("item", None)
		elif op == "movem":
			continue
		elif op == "jsr" and args[0].startswith("(UpdateRNGSeed)"):
			# A roll each frame (RunEvent_MileSandWorm: 1 in 32), so it fires within a second of entering.
			pending = ("rng", None)
		elif op == "move" and args[0].startswith("(RNG_Seed)") and args[1] == "d0" and pending and pending[0] == "rng":
			continue
		elif op == "andi" and args[1] == "d0" and pending and pending[0] == "rng":
			continue
		elif op == "move" and len(args) == 2 and re.fullmatch(r"curr_([xy])_pos\(a4\)", args[0]) and re.fullmatch(r"d[0-7]", args[1]):
			axis_reg[args[1]] = args[0][5]
		elif op == "cmpi" and len(args) == 2:
			v = const.num(const.resolve(args[0]))
			m = re.fullmatch(r"curr_([xy])_pos\(a4\)", args[1])
			axis = m.group(1) if m else axis_reg.get(args[1])
			if v is None or axis is None:
				return None
			pending = ("pos", axis, v)
		elif op in NEEDS:
			if pending is None or not args[0].startswith(NO_EVENT) and not (pending[0] == "pos" and target is None):
				return None
			if pending[0] == "flag":
				if op not in ("bne", "beq"):
					return None
				flags.append((pending[1], op == "beq"))  # bne NoEvent: set means no event
			elif pending[0] in ("rng", "item"):
				if op != "bne":
					return None
			else:
				pos.append((pending[1], NEEDS[op], pending[2]))
			pending = None
		elif op == "move" and len(args) == 2 and "Event_Index" in args[1] and target is None:
			target = const.num(const.resolve(args[0]))
		elif op == "moveq" and args == ["#1", "d7"]:
			continue
		elif op == "rts":
			return (flags, pos, target) if target is not None else None
		else:
			return None
	return None


def holds(axis_rel, x, y):
	"""Whether the leader standing on cell (x, y) meets every position test. A cell spans 16 px and the
	original's positions move in 8 px, so either half of the cell counts."""
	for px, py in ((16 * x, 16 * (y - 1)), (16 * x + 8, 16 * (y - 1) + 8)):
		if all(_rel({"x": px, "y": py}[a], r, v) for a, r, v in axis_rel):
			return True
	return False


def _rel(a, r, v):
	return {"==": a == v, "!=": a != v, ">=": a >= v, "<": a < v, "<=": a <= v, ">": a > v}[r]


def script_sets(name, by_name, seen=None):
	"""Every flag a script sets, with the scripts it calls."""
	seen = set() if seen is None else seen
	if name in seen or name not in by_name:
		return set()
	seen.add(name)
	out = set()
	for it in by_name[name].items:
		texts = [it[1]] if it[0] == "cmd" else (it[1] if it[0] == "block" else [])
		for t in texts:
			m = re.match(r"\s*set (\S+)", t)
			if m:
				out.add(m.group(1))
	for callee in by_name[name].calls():
		out |= script_sets(callee, by_name, seen)
	return out


def first_set(name, by_name, seen=None):
	"""The first flag a script sets, in order, following the scripts it calls."""
	seen = set() if seen is None else seen
	if name in seen or name not in by_name:
		return None
	seen.add(name)
	for it in by_name[name].items:
		texts = [it[1]] if it[0] == "cmd" else (it[1] if it[0] == "block" else [])
		for t in texts:
			m = re.match(r"\s*set (\S+)", t)
			if m:
				return m.group(1)
		callee = it[1] if it[0] == "call" else (it[2] if it[0] == "if_call" else None)
		found = first_set(callee, by_name, seen) if callee else None
		if found:
			return found
	return None


def reachable_floor(data, solid, landed=frozenset()):
	"""Floor cells the party walks to from the area's markers, never through an exit (as place_hooks). A marker in
	`landed` is a way in though something stands there at times (a lift's shut door, which Event_RidingElevator lands
	the party on and walks it off)."""
	grid = data["map"]
	h, w = len(grid), len(grid[0]) if grid else 0
	exits = {tuple(e["at"]) for e in data.get("exits", [])}
	markers = {tuple(c) for c in data.get("markers", {}).values()}

	def floor(c):
		return 0 <= c[0] < w and 0 <= c[1] < h and grid[c[1]][c[0]] == "." and c not in solid

	seen, todo = set(), [c for c in markers if floor(c) or (c in landed and grid[c[1]][c[0]] == ".")]
	while todo:
		c = todo.pop()
		if c in seen:
			continue
		seen.add(c)
		if c not in exits or c in markers:
			todo += [n for n in ((c[0] + 1, c[1]), (c[0] - 1, c[1]), (c[0], c[1] + 1), (c[0], c[1] - 1)) if floor(n)]
	return seen - exits


def run_event_hooks(asm, const, names, areas, run_ptrs, events_by_index, polls, by_name, stats, report):
	"""Hooks that start the run-event triggers in the areas that poll them.

	A trigger whose conditions are flags only becomes a flag hook (whenever the flags hold) when one flag
	blocks it, at most one more is required, and the event it starts sets the blocking flag, so it fires
	once; otherwise a load hook, since the script tests its own flags again. A trigger with position tests
	becomes a step hook on every reachable floor cell that passes them. The spaceship's triggers are the
	maps import's ports. Anything else stays unhooked and is listed in the report."""
	out = defaultdict(list)
	for rid, lab in enumerate(run_ptrs):
		name = "run." + snake(lab.removeprefix("RunEvent_"))
		if name not in by_name or not polls.get(rid):
			continue
		if name in TILE_TRIGGERS:
			code, index = TILE_TRIGGERS[name]
			for area in sorted(set(polls[rid])):
				data = areas.data.get(area)
				if data is None:
					continue
				solid = {tuple(e["at"]) for kind in ("chests", "shops", "rests", "ports") for e in data.get(kind, []) if "at" in e}
				solid |= {tuple(h["at"]) for h in areas.meta_hooks.get(area, []) if "at" in h}
				landed = {tuple(h["at"]) for h in areas.meta_hooks.get(area, []) if "at" in h and h.get("solid") == "while_active"
					and ("require_flag" in h or "block_flag" in h)}
				floor = reachable_floor(data, solid, landed)
				cells = {tuple(c) for c in areas.extras.get(area, {}).get("collision_cells", {}).get(f"{code:X}", [])} & floor
				# The trigger fires when the leader steps onto the code from another: FieldRoutine_Controls calls
				# UpdateCharacterStandCollision every frame the leader is not between cells, copying
				# Tile_Collision_Standing to Saved_Tile_Collision_Standing first, so a step from one cell of the code to
				# the next does not fire it again (enter_only). The event leaves FieldControls_GetInput reading the
				# held pad as before, so a walk goes on past it (walk_on).
				edge = sorted(c for c in cells if any(n not in cells for n in ((c[0] + 1, c[1]), (c[0] - 1, c[1]), (c[0], c[1] + 1), (c[0], c[1] - 1))))
				for x, y in edge:
					out[area].append({"id": f"run_{name.removeprefix('run.')}_{x}_{y}", "at": [x, y], "trigger": "step", "event": events_by_index[index],
						"enter_only": True, "walk_on": True})
				stats["run-event tile step hooks"] += len(edge)
			continue
		cond = run_event_conditions(asm, const, names, lab)
		started = events_by_index.get(cond[2]) if cond else None
		if started == "cut.inside_spaceship":
			stats["run-event triggers left to ports"] += 1
			continue
		if name in MAP_CONVEYORS:
			# convert_maps.py writes these belts and platforms as the areas' conveyors and platforms.
			stats["run-event triggers left to the maps import's conveyors and platforms"] += 1
			continue
		if not cond or not started:
			report.append(f"  {name}: not hooked (polled by {', '.join(sorted(set(polls[rid])))}): its test is not flags and leader position only")
			stats["run-event triggers not hooked"] += 1
			continue
		flags, pos, _ = cond
		if name in RUN_EVENT_ELSE:
			event, need_flag, block_flag = RUN_EVENT_ELSE[name]
			for area in sorted(set(polls[rid])):
				out[area].append({"id": f"run_{event.split('.', 1)[1]}", "trigger": "flag", "event": event,
					"require_flag": need_flag, "block_flag": block_flag})
			stats["run-event second triggers as flag hooks"] += 1
		need = [f for f, s in flags if s]
		block = [f for f, s in flags if not s]
		base = {"event": name}
		if need:
			base["require_flag"] = need[0]
		if block:
			base["block_flag"] = block[0]
		short = name.removeprefix("run.")
		for area in sorted(set(polls[rid])):
			data = areas.data.get(area)
			if data is None:
				continue
			if not pos:
				if block and len(need) <= 1 and len(block) == 1 and block[0] in script_sets(name, by_name):
					out[area].append({"id": f"run_{short}", "trigger": "flag", **base})
					stats["run-event flag hooks"] += 1
				elif not block and len(need) == 1 and first_set(name, by_name) not in (None, need[0]):
					# No flag blocks it: the original leaves the polling map (a warp, the end of a battle's map),
					# so it fires once. The first flag its event sets stops it here.
					out[area].append({"id": f"run_{short}", "trigger": "flag", **base, "block_flag": first_set(name, by_name)})
					stats["run-event flag hooks blocked by their event's first flag"] += 1
				elif len(need) == 1 and not any(f.startswith("temp.") for f in need + block):
					# An aftermath (Lashiec's, D-Elm-Lars's, the Climate Center's, the ending): it fires once,
					# right after its flag is set, as the original's poll does before the party moves on.
					out[area].append({"id": f"run_{short}", "trigger": "flag", **base, "once": True})
					stats["run-event flag hooks that fire once"] += 1
				else:
					out[area].append({"id": f"run_{short}", "trigger": "load", **base})
					stats["run-event load hooks"] += 1
				continue
			solid = set()
			for kind in ("chests", "shops", "rests", "ports"):
				solid |= {tuple(e["at"]) for e in data.get(kind, []) if "at" in e}
			solid |= {tuple(h["at"]) for h in areas.meta_hooks.get(area, []) if "at" in h}
			landed = {tuple(h["at"]) for h in areas.meta_hooks.get(area, []) if "at" in h and h.get("solid") == "while_active"
				and ("require_flag" in h or "block_flag" in h)}
			floor = reachable_floor(data, solid, landed)
			region = {c for c in floor if holds(pos, *c)}
			gated = {tuple(h["at"]) for h in areas.meta_hooks.get(area, []) if "at" in h and h.get("solid") == "while_active"
				and ("require_flag" in h or "block_flag" in h)}
			if not region and gated and RUN_REGIONS_PAST_GATES:
				# The cells that pass lie behind talk points that stand aside with a flag (Mile's ranch behind its
				# guards, RunEvent_MileSandWorm): the party enters them once those have gone.
				floor = reachable_floor(data, solid - gated, landed)
				region = {c for c in floor if holds(pos, *c)} - gated
				if region:
					stats["run-event triggers on cells behind talk points a flag moves"] += 1
			if not region:
				# The cells that pass are an exit (the Landale's launch row at the bottom of the hangar): the
				# original's trigger wins over the map transition there. Here it fires one step before, on the
				# reached floor beside those exit cells.
				doors = {tuple(e["at"]) for e in data.get("exits", []) if holds(pos, *e["at"])}
				region = {c for c in floor if any(n in doors for n in ((c[0] + 1, c[1]), (c[0] - 1, c[1]), (c[0], c[1] + 1), (c[0], c[1] - 1)))}
				if region:
					stats["run-event triggers on exit cells, hooked beside them"] += 1
					for x, y in sorted(region):
						out[area].append({"id": f"run_{short}_{x}_{y}", "at": [x, y], "trigger": "step", **base})
					stats["run-event step hooks"] += len(region)
					continue
				report.append(f"  {name}: no reachable floor cell of {area} passes {pos}")
				stats["run-event triggers with no cell"] += 1
				continue
			if region == floor:
				# Every cell the party reaches passes: the test is the flags alone here.
				trigger = "flag" if block and len(need) <= 1 and len(block) == 1 and block[0] in script_sets(name, by_name) else "load"
				out[area].append({"id": f"run_{short}", "trigger": trigger, **base})
				stats[f"run-event {trigger} hooks"] += 1
				continue
			# The party enters the region across its edge, or arrives on a marker inside it.
			markers = {tuple(c) for c in data.get("markers", {}).values()}
			cells = sorted(c for c in region if c in markers or any(
				n in floor and n not in region for n in ((c[0] + 1, c[1]), (c[0] - 1, c[1]), (c[0], c[1] + 1), (c[0], c[1] - 1))))
			for x, y in cells:
				out[area].append({"id": f"run_{short}_{x}_{y}", "at": [x, y], "trigger": "step", **base})
			stats["run-event step hooks"] += len(cells)
			stats["run-event triggers on cells"] += 1
	return out


# A run-event trigger whose cells the party reaches only past talk points that stand aside with a flag (solid while
# active): step hooks where it enters them then. False reports it unhooked (no reachable cell), as before.
RUN_REGIONS_PAST_GATES = True
# Run-event triggers whose position tests branch to a second trigger of flags alone (the rest of the map):
# RunEvent_CarnivorousTrees outside the forest strip starts Kyra's meeting ($8013) once the trees are beaten and
# until she joins. A flag hook in the polling areas, after the event that sets its flag.
RUN_EVENT_ELSE = {"run.carnivorous_trees": ("cut.meeting_kyra", "story.carnivorous_trees", "story.kyra_joined")}
# Run-event triggers that test the collision code under the leader: the code and the Event_Index they start.
MAP_CONVEYORS = {"run.vah_fort_conveyor_belt", "run.wpn_plnt_conveyor_belt", "run.vah_fort_moving_platform",
	"run.wpn_plnt_moving_platform"}
TILE_TRIGGERS = {"run.recovery": (2, 0x21)}


def flight_maps(asm, const):
	"""The spaceship's flight backdrops (loc_64B02): the map a flight leaves from, and the backdrop map the
	flight cutscene and Cutscene_SpaceshipSabotage put the party on (Zelan to ZelanSpace, Kuran to KuranSpace,
	the Air Castle to AirCastleSpace; the spaceports to their world)."""
	pairs, ids = [], []
	start = asm.labels.get("loc_64B02")
	if start is None:
		return pairs
	for ln in asm.lines[start + 1:start + 40]:
		if ln.op is None:
			continue
		if ln.op != "dc":
			break
		for arg in ln.args:
			ids.append(const.num(const.resolve(arg)))
		if ids and ids[-1] == 0xFFFF:
			break
	for i in range(0, len(ids) - 3, 4):
		if None not in ids[i:i + 2]:
			pairs.append((ids[i], ids[i + 1]))
	return pairs


def run_event_maps(dump_repo, rom, areas, flights=()):
	"""Which maps poll which run-event: the map blob's list after the interaction areas (map_parse); and each
	area's map update script, the MapUpdateJmpTbl indexes RunMapUpdates calls every frame. A flight backdrop
	is no area here (the ports replace the flight), so what it polls is polled by the map the flight leaves
	from: ZelanSpace's RunEvent_CrashLanding, after the Chaos Sorcerer, runs in Zelan."""
	if not rom:
		return {}, {}
	sys.path.insert(0, str(dump_repo))
	try:
		from map_parse import parse_map  # noqa: PLC0415
		from ps4_paths import load_rom  # noqa: PLC0415
	except ImportError as err:
		fail(f"cannot import the dump's map_parse: {err}")
	data = load_rom(Path(rom))
	polls = defaultdict(list)
	updates = {}
	for map_id, area in areas.by_map.items():
		try:
			pm = parse_map(data, map_id)
		except Exception:  # noqa: BLE001
			continue
		for rid in pm.run_event_poll_ids:
			polls[rid].append(area)
		updates[area] = pm.map_update_script
	for src, backdrop in flights:
		if src in areas.by_map and backdrop not in areas.by_map:
			try:
				pm = parse_map(data, backdrop)
			except Exception:  # noqa: BLE001
				continue
			for rid in pm.run_event_poll_ids:
				if areas.by_map[src] not in polls[rid]:
					polls[rid].append(areas.by_map[src])
	return polls, updates


def tree_load_frames(handoff):
	"""Frames DialogueTreesToRAM spends decompressing each tree (TREE_LOAD_FRAMES a byte), by tree number."""
	out = {}
	for path in (handoff / "dialogue" / "decompressed").glob("DialogueTree*.bin"):
		out[int(path.stem.removeprefix("DialogueTree"))] = path.stat().st_size * TREE_LOAD_FRAMES
	return out


def panel_load_frames(rom):
	"""Frames Panel_Create spends on each panel's Nemesis art (its header word: the tile count), by panel number."""
	if not rom:
		return {}
	sys.path.insert(0, str(Path(__file__).resolve().parent))
	from convert_assets import panel_table  # noqa: PLC0415
	data = Path(rom).read_bytes()
	entry, out = panel_table(data), {}
	for word in range(0x1C0):
		try:
			p = entry(word)
		except Exception:  # noqa: BLE001
			continue
		if p["dest"] != 0xFFFF and 0 <= p["art"] < len(data) - 1:
			out[word] = round((int.from_bytes(data[p["art"]:p["art"] + 2], "big") & 0x7FFF) / PANEL_TILES_PER_FRAME)
	return out


def map_update_flags(asm, const, names):
	"""Map update routines that set a story flag once chest flags are set (MapUpdate_ZelanCanceller,
	MapUpdate_StrengthTwChests, MapUpdate_CourageTwChests): MapUpdateJmpTbl index to (routine, chest flags,
	story flag). Each is a chain of ChestFlags_Test and beq past the end, then EventFlags_Set."""
	out = {}
	table = asm.labels.get("MapUpdateJmpTbl")
	if table is None:
		return out
	routines = []
	for ln in asm.lines[table + 1:table + 80]:
		if ln.op != "bra" or not ln.args:
			break
		routines.append(ln.args[0])
	for index, lab in enumerate(routines):
		if lab not in asm.labels:
			continue
		chests, flag, value = [], None, None
		for ln in asm.lines[asm.labels[lab] + 1:asm.labels[lab] + 40]:
			if ln.op == "rts":
				break
			if ln.op == "move" and len(ln.args) == 2 and ln.args[1] == "d0":
				value = ln.args[0].lstrip("#")
			elif ln.op == "jsr" and ln.args and "ChestFlags_Test" in ln.args[0]:
				chests.append(names.flag("ChestFlag_", value))
			elif ln.op == "jsr" and ln.args and "EventFlags_Set" in ln.args[0]:
				flag = names.flag("EventFlag_", value)
			elif ln.op in ("jsr", "jmp", "bsr") and ln.args:
				chests = None
				break
		if chests and flag and None not in chests:
			out[index] = (lab, chests, flag)
	return out


# ---------------------------------------------------------------------------


# AdjustMusicIDs (ps4.asm, run when a map loads with another track than the one playing): the track a map plays
# by the story. Each is (map ids, flag required, flag that ends it, track). Here each is a load hook with
# `music area` in the maps' areas; the Ladea Tower and the Air Castle play Dungeon Arrange 2 whatever the flags.
MUSIC_BY_FLAG = [
	(["MapID_Dezolis"], "EventFlag_DarkForce2", None, "MusicID_DezorisField2"),
	(["MapID_Zema", "MapID_ZemaHouse2", "MapID_ZemaHouse1", "MapID_ZemaHouse2_B1"], "EventFlag_IgglanovaZema", None, "MusicID_MotabiaTown"),
	(["MapID_KrupInn_F1"], "EventFlag_Zio", "EventFlag_AfterAlysDeath2", "MusicID_Pain"),
	(["MapID_LadeaTower"], None, None, "MusicID_DungeonArrange2"),
	(["MapID_AirCastle"], None, None, "MusicID_DungeonArrange2"),
]
# presentation.music keys of the engine (game/README.md, "game.json"); each a one-line switch.
MUSIC_VEHICLES = "vehicles"
MUSIC_AREAS = "areas"
# Music rules that wait for the engine.
MUSIC_WAITING = []
# FieldRoutine_Battle: a battle that starts aboard a vehicle plays Cybernetic Carnival, on foot Meet Them Head-On.
VEHICLE_BATTLE_MUSIC = "MusicID_CyberneticCarnival"
# AdjustMusicIDs: the Land Master plays on the field while any vehicle is out (Vehicle_Index set), after the Dezolis
# rule and before the map's own track (R193).
VEHICLE_FIELD_MUSIC = "MusicID_LandMaster"
# Map_Start_Char_Align after a handler's warp (loc_535D4): 4 a column below the leader, 8 above, $C to its left, $10
# to its right; 0, all on the leader, is game.json's followers_arrive_other (R195).
WARP_FOLLOWERS = {4: "down", 8: "up", 0xC: "left", 0x10: "right"}
# An actor a script cleared and whose talk point a flag hides for good: the flags on the game.json actor (R194).
ACTOR_FLAGS = True
# Map objects a handler moves or turns (Event_MoveObject, Event_MoveObjectStatic, Event_UpdateObjFacing, loc_5A99E) that
# the maps import made no actor (the talk point stands beside the object, or it has none): a nameless actor at home on
# the object's cell, hidden by the flags the map data manager clears it by (extras.json `flags`), so the move or turn
# is written. False leaves them a NOTE, as before.
PROMOTE_MOVED_OBJECTS = True
PROMOTING_CALLS = {"Event_MoveObject", "Event_MoveObjectStatic", "Event_UpdateObjFacing", "loc_5A99E"}
# Such objects whose map data manager shows them by a flag rather than clearing them, which extras.json's `flags` cannot
# say: MapDataMan_RappyCave shows King Rappy's second figure (hidden by its routine) once he is beaten and clears it
# from Sekreas's reason on.
# Handlers that redraw a block of the map from a table before they set the flag the map's change waits for
# (convert_maps.py, the change's block_flag): each entry is the frames to hold less one, then four layout bytes, until
# $FF. Event_JuzaDefeated flashes the hidden stairs at block (12,9): entries showing the first entry's blocks are the
# change's picture (flag clear), the others the map as written (flag set).
FRAME_WAITS = {"DMAPlane_A_VInt", "DMAPlane_B_VInt", "VInt_Prepare"}


def timed_sound_loops(sc, asm, body, const):
	"""A frame loop that counts dK down from N and plays a sound on the frames whose count has its low bits clear
	(Event_MotaSpaceportAppearing: `move.w #$170, d7`, then `andi.w #7, d0` of the count and SFXID_GraveOpening every
	8 frames while the spaceport rises, 47 times in 369 frames). The translation walks the body once, so it plays the
	sound once behind a test it cannot decide: that becomes the sound on each such frame with the frames between as
	waits."""
	lines = asm.lines[body[0]:body[1]]
	for i, ln in enumerate(lines):
		if ln.op != "dbf" or len(ln.args) != 2:
			continue
		reg, top = ln.args
		start = next((k for k in range(i, -1, -1) if lines[k].label == top), None)
		count = next((x for x in reversed(lines[max(0, (start or 0) - 2):start or 0]) if x.op), None) if start else None
		if count is None or count.op not in ("move", "moveq") or count.args[1:] != [reg]:
			continue
		n = const.expr(count.args[0])
		loop = lines[start:i]
		# `move.w dK, dX`, `andi.w #M, dX`, `bne.s`, then the sound: the count's own low bits pick the frames.
		test = next((j for j in range(1, len(loop) - 2) if loop[j].op == "andi" and len(loop[j].args) == 2 and loop[j - 1].op == "move"
			and loop[j - 1].args == [reg, loop[j].args[1]] and loop[j + 1].op == "bne" and loop[j + 2].op == "move"
			and len(loop[j + 2].args) == 2 and "Sound_Index" in loop[j + 2].args[1]), None)
		mask = const.expr(loop[test].args[0]) if test is not None else None
		sound = loop[test + 2].args[0].lstrip("#") if test is not None else None
		waits = any(x.op in ("jsr", "bsr") and re.sub(r"^\(|\)(\.[wl])?$", "", x.args[0]) in FRAME_WAITS for x in loop if x.args)
		if n is None or mask is None or not sound or not sound.startswith("SFXID_") or not waits:
			continue
		cue = "sfx_" + re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", sound.removeprefix("SFXID_")).lower()
		k = next((k for k, it in enumerate(sc.items) if it[:2] == ("cmd", f"sound {cue} nowait")), None)
		if k is None or k == 0 or sc.items[k - 1][0] != "if_goto" or k + 1 >= len(sc.items) or sc.items[k + 1] != ("label", sc.items[k - 1][2]):
			continue
		timed, gap = [], 0
		for v in range(n, -1, -1):
			if v & mask == 0:
				if gap:
					timed.append(("cmd", f"wait {round(gap / 60, 3)}"))
				timed.append(("cmd", f"sound {cue} nowait"))
				gap = 0
			gap += 1
		timed.append(("cmd", f"wait {round(gap / 60, 3)}"))
		sc.items[k - 1:k + 2] = timed


# Handlers that wait in a loop for an object's routine to finish (dropped as a loop that only waits): per handler, the
# holds before the commands named, each before the first such command at its turn. Event_PsycoWandChest: once Rune has
# walked up, loc_6EA4E runs the objects for $3B+1 frames before SFXID_BarrierBroken; then loc_6EA88 waits for
# FieldObj_ChestBarrier to clear itself (routine 4: its $1C count of $B frames) and loc_6EAA0 for the splinters
# loc_6EB8A spawns (FieldObj_ChestBarrierSplinter: $27 frames each, all from the same frame), 50 frames in all as
# measured, before DoMapUpdateLoop's $3B frames (the script's `wait 1.0`); later it waits for FieldObj_GyLaguiah to
# reach facing $C: its blinking in (a 20-frame count, then loc_4DBE6's 97 frames and 12 single frames), the 7-frame
# appearance at 4 frames each, then SFXID_FireBreath and the 6-frame roar at 6 frames each, before MusicID_TheBlackBlood.
OBJECT_HOLDS = {"Event_PsycoWandChest": [
	# (the splinters' hold first: the hold before the sound is a `wait 1.0` too)
	("wait 1.0", [f"wait {round((0xB + 0x27) / 60, 2)}"]),
	("sound sfx_barrier_broken nowait", [f"wait {round((0x3B + 1) / 60, 2)}"]),
	("music play music.the_black_blood",
		[f"wait {round((20 + 97 + 12 + 7 * 4) / 60, 2)}", "sound sfx_fire_breath nowait", f"wait {round(6 * 6 / 60, 2)}"])]}
LAYOUT_BLINKS = {"Event_JuzaDefeated": ("loc_6FBC4", "EventFlag_JuzaDefeated")}


def layout_blink(sc, asm, names, table, flag_sym):
	"""The redraw loop as the change's flag set and cleared with each entry's hold, before the handler sets it for good."""
	data = []
	for ln in asm.lines[asm.labels[table] + 1:]:
		if ln.label and ln.label[0] not in "+-/" or ln.op != "dc":
			break
		data += [int(a.lstrip("$"), 16) if a.startswith("$") else int(a) for a in ln.args]
	data = data[:data.index(0xFF)] if 0xFF in data else data
	flag = names.flag("EventFlag_", flag_sym)
	at = next(k for k, it in enumerate(sc.items) if it[:2] == ("cmd", f"set {flag}"))
	lines, shown = [], False
	for k in range(0, len(data) - 4, 5):
		want = data[k + 1:k + 5] != data[1:5]
		if want != shown:
			lines.append(("cmd", f"{'set' if want else 'clear'} {flag}"))
			shown = want
		lines.append(("cmd", f"wait {round((data[k] + 1) / 60, 3)}"))
	sc.items[at:at] = lines
	sc.items = [it for it in sc.items if not (it[0] == "note" and it[1] in ("loop", "branch"))]


PROMOTED_FLAGS = {("rappy_cave", 2): {"require_flag": "EventFlag_KingRappy", "block_flag": "EventFlag_SekreasReason"}}
# The map data manager reads those flags only as the map loads, so a flag the event sets leaves the object standing until
# the party enters the map again: the actors take game.json `flags_on_entry`. False hides them as the flag sets, as before.
PROMOTED_ON_ENTRY = True
ACTOR_FLAGS_ON_ENTRY = "flags_on_entry"


GUILD = "Event_HuntersGuild"
GUILD_TREES = (26, 27)  # a message index under $1F is in tree 26, else tree 27
GUILD_NEVER = "EventFlag_GuildPlaceholder"
# The board rows' state words for the layout (loc_71A96's palettes): a paid job's row ($A000), a job not listed yet
# ($E000, which the original also gives a withdrawn job, beside its paid one; one state a row here).
GUILD_STATES = {"paid": "done", "not_listed": "pending"}
GUILD_PENDING = "job.listing_pending"  # the text import's GuildText_ListingPending, when it writes one  # the "withdrawn" flag of jobs that are never withdrawn


def guild_script(asm, const, names, messages, sc):
	"""Event_HuntersGuild, from its table (HuntersGuildData: per job the accepted, done and paid flags, the offer,
	reminder and report messages, the flag that lists it and the flag that withdraws it) and its fees in thousands
	of meseta. Talking reports the first job in progress (a reminder, or the report and fee); with all eight paid,
	there are no more jobs; otherwise the list, as a choice ending in No (the original's Cancel)."""
	start, end = asm.labels[GUILD], min(i for i in asm.labels.values() if i > asm.labels[GUILD] and asm.lines[i].label
		and not asm.lines[i].label.startswith(("loc_", "locret_")))
	leas = [(i, m.group(1)) for i, ln in enumerate(asm.lines[start:end], start)
		if ln.op == "lea" and len(ln.args) == 2 and ln.args[1] == "a0" and (m := re.fullmatch(r"\((\w+)\)\.l", ln.args[0]))]
	table = leas[0][1]
	fees_label = next(lab for i, lab in leas if any(x.op == "mulu" for x in asm.lines[i + 1:i + 6]))

	def data(label, count):
		out = []
		for ln in asm.lines[asm.labels[label] + 1:]:
			if ln.op == "dc":
				out += ln.args
			elif ln.op not in (None, "even"):
				break
			if len(out) >= count:
				break
		return out[:count]

	rows = data(table, 64)
	fees = [number(x) for x in data(fees_label, 8)]

	def flag(sym):
		return names.flag("EventFlag_", sym)

	def msg(n):
		ref = messages.ref(GUILD_TREES[0] if n < 0x1F else GUILD_TREES[1], n)
		return message_event(ref) if messages.exists(ref) else None

	jobs = []
	for k in range(8):
		r = rows[8 * k:8 * k + 8]
		jobs.append({"accepted": flag(r[0]), "done": flag(r[1]), "paid": flag(r[2]), "offer": msg(number(r[3])),
			"remind": msg(number(r[4])), "report": msg(number(r[5])), "listed": flag(r[6]),
			"withdrawn": flag(r[7]) if r[7] != GUILD_NEVER else None, "fee": fees[k] * 1000})
	titles = [f"job.{j}" for j in ("ranch_owner", "tinkerbell_dog", "missing_student", "fissure_fear", "stain_life",
		"dying_boy", "man_twist", "silver_soldier")]
	lines = []
	for k, j in enumerate(jobs):
		lines += [f"if {j['accepted']} and not {j['done']}"]
		if k == 0:
			# loc_7197E: the ranch job taken but not done once the Elsydeon is found: withdrawn, its flags cleared.
			# Its message (tree 27's $19) is empty in the English cartridge.
			gone = messages.ref(GUILD_TREES[1], 0x19)
			lines += ["\tif story.elsydeon"] + ([f"\t\tcall {message_event(gone)}"] if messages.exists(gone) else []) + [
				f"\t\tclear {j['accepted']}", f"\t\tclear {j['done']}", "\t\treturn", "\tend"]
		lines += [f"\tcall {j['remind']}", "\treturn", "end",
			f"if {j['accepted']} and {j['done']} and not {j['paid']}", f"\tcall {j['report']}", f"\tset {j['paid']}"]
		lines += [f"\tmoney give {j['fee']} silent"] if j["fee"] else []
		lines += ["\treturn", "end"]
	lines += [f"if {' and '.join(j['paid'] for j in jobs)}", f"\tcall {msg(0x12)}", "\treturn", "end",
		"sound sfx_selection nowait", f"call {msg(0xF)}", "label guild_list"]
	# The board's intro stays in the message box while the board's eight rows are up in their own window: the choice's
	# prompt, when it is one line of text; otherwise it is said before the board comes up.
	intro = messages.ref(GUILD_TREES[0], 0x10)
	says = [op["key"] for op in messages.msgs.get(intro, {}).get("ops", []) if op["op"] == "say"] if messages.exists(intro) else []
	prompt = f" @{says[0]}" if len(says) == 1 else ""
	if not prompt:
		lines.append(f"call {msg(0x10)}")

	def options(open_jobs):
		out = []
		for k, j in enumerate(jobs):
			# The board draws every row: a job not listed yet reads "Listing Pending" (GuildText_ListingPending).
			listed = k in open_jobs or GUILD_PENDING not in messages.strings
			title = titles[k] if listed else GUILD_PENDING
			# loc_71A96 draws a paid job's row in one palette and a job not listed yet in another (GUILD_STATES).
			state = f" state {GUILD_STATES['paid']} if {j['paid']}" if listed else f" state {GUILD_STATES['not_listed']}"
			# The original's selection sound on choosing a job is the choice's own confirm cue here.
			out += [f"option @{title}{state}",
				f"\tif {j['paid']}", f"\t\tcall {msg(0x11)}", "\t\tgoto guild_list", "\tend",
				f"\tif not {j['listed']}", f"\t\tcall {msg(0x12)}", "\t\tgoto guild_list", "\tend"]
			if j["withdrawn"]:
				out += [f"\tif {j['withdrawn']}", f"\t\tcall {msg(0x19) if k == 0 else message_event(messages.ref(GUILD_TREES[1], 0x3A))}",
					"\t\tgoto guild_list", "\tend"]
			out += [f"\tcall {j['offer']}", f"\tif not {ANSWER_FLAG}", "\t\tgoto guild_list", "\tend", f"\tset {j['accepted']}", "\tchoice clear"]
		# The board stays up under a job's description and its YES / NO (a kept choice) until the party leaves it.
		# Cancel leaves the board with the keeper's farewell (loc_71B92): the back option, which draws no row.
		return [f"choice{prompt} keep"] + out + ["option back", "\tchoice clear", f"\tcall {msg(0x13)}", "end"]

	# The flags that list jobs come in story order, so the board's rows follow the last one set.
	stages = list(dict.fromkeys(j["listed"] for j in jobs))
	if GUILD_PENDING in messages.strings and len(stages) > 1:
		for n in reversed(range(len(stages))):
			head = f"if {stages[n]}" if n == len(stages) - 1 else ("else" if n == 0 else f"else if {stages[n]}")
			lines += [head] + [f"\t{x}" for x in options({k for k, j in enumerate(jobs) if j["listed"] in stages[:n + 1]})]
		lines += ["end"]
	else:
		lines += options(set(range(len(jobs))))
	sc.items = [("block", lines)]


def music_rules(areas, names, const):
	"""presentation.music.areas for MUSIC_BY_FLAG, by the areas whose map is one of the rule's: a plain track for a
	rule without a flag, else entries in order, first match wins (a rule that ends at a flag gives the area's own track
	back once that flag is set)."""
	out = {}
	for maps, need, until, track in MUSIC_BY_FLAG:
		audio = f"music.{snake(track.removeprefix('MusicID_'))}"
		need_flag = names.flag("EventFlag_", const.num(need)) if need else None
		until_flag = names.flag("EventFlag_", const.num(until)) if until else None
		for area, e in sorted(areas.extras.items()):
			if e.get("map_label") not in maps:
				continue
			own = f"music.{snake(e.get('music') or '')}" if e.get("music") else None
			if not need and own == audio:
				continue
			names.audio.add(audio)
			if not need:
				out[area] = audio
				continue
			entries = out.setdefault(area, [])
			if until_flag and own:
				names.audio.add(own)
				entries.append({"flag": until_flag, "track": own})
			entries.append({"flag": need_flag, "track": audio})
	return out


# MapTrans_CheckHoles: Map_General_Var to the chunks under the leader that play SFXID_FallingIntoHole.
HOLE_CHUNKS = {0x15: set(range(0x9F, 0xA3)), 0x14: {0x10, 0x57, 0x5C}, 0x0C: {0xA1}}


def stairs_exits(dump, rom_path, areas, asm, const):
	"""MapTrans_CheckStairs: leaving by an exit whose chunk under the leader is in MapTransStairsTileTable's list
	for the map's Map_General_Var plays SFXID_Stairs; MapTrans_CheckHoles, called after it, plays
	SFXID_FallingIntoHole for the chunks of HOLE_CHUNKS instead. Other exits make no sound (doors sound only in
	events)."""
	sys.path.insert(0, str(Path(__file__).resolve().parent))
	from convert_maps import WORLD_MAPS, Rom  # noqa: PLC0415

	# The table the routine reads (MapTransStairsTileTable in one disassembly, loc_46260 in the retranslation's).
	start = asm.labels["MapTrans_CheckStairs"]
	name = next(re.sub(r"[()]|\.[lw]$", "", ln.args[0]) for ln in asm.lines[start + 1:start + 20]
		if ln.op == "lea" and len(ln.args) == 2 and ln.args[1] == "a0")
	table = asm.labels[name]
	offsets = []
	for ln in asm.lines[table + 1:]:
		if ln.op != "dc":
			break
		offsets.append(ln.args[0].split("-")[0])
	lists = {}
	for lab in set(offsets):
		chunks = []
		for ln in asm.lines[asm.labels[lab] + 1:]:
			if ln.op != "dc":
				break
			chunks += [number(a) for a in ln.args]
		lists[lab] = set(chunks[:chunks.index(0)] if 0 in chunks else chunks)
	rom = Rom(dump, rom_path)
	out = {}
	for area, extra in sorted(areas.extras.items()):
		data = areas.data.get(area, {})
		var = extra.get("general_var")
		if not data.get("exits") or var is None or var >= len(offsets):
			continue
		map_id = int(extra["map_id"].lstrip("$"), 16)
		stairs = lists[offsets[var]]
		holes = HOLE_CHUNKS.get(var, set())
		if map_id in WORLD_MAPS:
			layout, stride = rom.world_layout(map_id), 128
		else:
			pm = rom.parse_map(rom.data, map_id)
			bg = bool(pm.camera_flags.get("bg_walk_layer", 0))
			layout = rom.kosinski(pm.layout_bg_rom if bg else pm.layout_fg_rom)
			stride = (pm.row_fg if bg else pm.row_bg) + 1
		found = []
		for e in data["exits"]:
			x, y = e["at"]
			i = (y >> 1) * stride + (x >> 1)
			if i < len(layout) and layout[i] in holes:
				found.append({"at": e["at"], "to": e["to"], "sound": "sfx_falling_into_hole"})
			elif i < len(layout) and layout[i] in stairs:
				found.append({"at": e["at"], "to": e["to"], "sound": "sfx_stairs"})
		if found:
			out[area] = found
	return out


def main():
	ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
	ap.add_argument("--dump", required=True, type=Path, help="psiv-dump checkout (out/handoff, and map_parse with --rom)")
	ap.add_argument("--disasm", required=True, type=Path, help="community disassembly (ps4disasm)")
	ap.add_argument("--text", type=Path, default=REPO / "source-material" / "import" / "text", help="convert_text.py output")
	ap.add_argument("--areas", type=Path, default=REPO / "source-material" / "import" / "areas", help="convert_maps.py output")
	ap.add_argument("--core", type=Path, default=REPO / "source-material" / "import" / "core", help="convert_battle.py core data")
	ap.add_argument("--rom", type=Path, help="USA ROM, for the run-events each map polls")
	ap.add_argument("--out", type=Path, default=REPO / "source-material" / "import" / "events")
	ap.add_argument("--force", action="store_true")
	ap.add_argument("--scratch", type=Path, help="also build DIR: --game-data with the converted areas, text and these scripts, for game_cli --check")
	ap.add_argument("--game-data", type=Path, default=REPO / "source-material" / "import" / "game", help="data directory --scratch starts from")
	ap.add_argument("--scratch-hooks", action="store_true", help="also add hooks.json's hooks to the scratch copies of the areas")
	args = ap.parse_args()

	handoff = args.dump / "out" / "handoff"
	check_out_dir(args.out, args.force)
	notes, stats = Counter(), Counter()

	const = Constants(args.disasm / "ps4.constants.asm")
	asm = Asm(args.disasm / "ps4.asm")
	keymap = load_json(args.text / "keymap.json")
	strings = set()
	for line in (args.text / "en.strings").read_text(encoding="utf-8").splitlines():
		if "=" in line and not line.startswith("#"):
			strings.add(line.split("=", 1)[0].strip())

	core_items = {}
	for f, key in (("items.json", "items"), ("equipment.json", "equipment")):
		for e in load_json(args.core / f)[key]:
			core_items[norm(e.get("name", e["id"]))] = e["id"]
			core_items.setdefault(norm(e["id"]), e["id"])
	# Encounter id to whether the party may run from it (an escape rating under 240, which core reads as allowed).
	encounters = {e["id"]: e.get("escape", True) and e.get("escape_rating", 0) < 240 for e in load_json(args.core / "enemies.json")["encounters"]}
	areas = Areas(args.areas, handoff)
	names = Names(const, core_items, areas, encounters)
	# Techniques and skills by name and kind, for the abilities events write into a character's slots.
	for a in load_json(args.core / "abilities.json")["abilities"]:
		if a["kind"] in ("technique", "skill"):
			names.abilities.setdefault((a["kind"], norm(a["name"])), a["id"])

	# Handler tables.
	event_ptrs = asm.table("EventPtrs", "dc")
	cutscene_ptrs = asm.table("CutscenePtrs", "dc")
	run_ptrs = asm.table("RunEventsJmpTbl", "bra")
	interaction_events = [const.resolve(x) for x in asm.table("Interaction_EventIndexes", "dc")]

	events_by_label = {}
	events_by_index = {}
	for n, lab in enumerate(event_ptrs):
		events_by_label.setdefault(lab, "evt." + snake(lab.removeprefix("Event_")))
		events_by_index[n] = events_by_label[lab]
	for n, lab in enumerate(cutscene_ptrs):
		if lab != "Event_NoEvent":
			events_by_label.setdefault(lab, "cut." + snake(lab.removeprefix("Cutscene_")))
		events_by_index[0x8000 | n] = events_by_label[lab]
	run_by_index = {}
	for n, lab in enumerate(run_ptrs):
		events_by_label.setdefault(lab, "run." + snake(lab.removeprefix("RunEvent_")))
		run_by_index[n] = events_by_label[lab]

	def handler_event(n):
		return events_by_index.get(n)

	messages = Messages(keymap, strings, names, stats, notes)
	messages.build(handler_event)

	# Which tree each handler starts with: the trees of the messages and maps that start it.
	start_trees = defaultdict(Counter)
	for ref, m in keymap["messages"].items():
		for op in m.get("ops", []):
			if op["op"] == "event" and handler_event(op["event"]):
				start_trees[handler_event(op["event"])][m["tree"]] += 1
	start_areas = defaultdict(set)
	for area, extra in areas.extras.items():
		# Handlers a talked-to object's message starts ($F6), through the messages its branches and answers reach.
		tree = areas.tree(area)
		todo = [messages.ref(tree, npc["dialogue"]) for npc in extra.get("npcs", [])] if tree else []
		seen = set()
		while todo:
			ref = todo.pop()
			if ref in seen or ref not in keymap["messages"]:
				continue
			seen.add(ref)
			for op in keymap["messages"][ref].get("ops", []):
				if op["op"] == "event" and handler_event(op["event"]):
					start_areas[handler_event(op["event"])].add(area)
				todo += [op[k] for k in ("goto", "yes", "no") if isinstance(op.get(k), str) and op[k].startswith("t")]
		for it in extra.get("interactions", []):
			if it["type"] == "event" and it["index"] < len(interaction_events):
				ev = handler_event(const.num(interaction_events[it["index"]]))
				if ev:
					start_areas[ev].add(area)
				if ev and areas.tree(area):
					start_trees[ev][areas.tree(area)] += 1
	polls, map_updates = run_event_maps(args.dump, args.rom, areas, flight_maps(asm, const))
	run_targets = defaultdict(set)
	for rid, lab in enumerate(run_ptrs):
		start = asm.labels[lab]
		for ln in asm.lines[start + 1:start + 80]:
			if ln.label and ln.label.startswith("RunEvent_"):
				break
			if ln.op == "move" and len(ln.args) == 2 and "Event_Index" in ln.args[1]:
				ev = handler_event(const.num(const.resolve(ln.args[0])))
				if ev:
					run_targets[events_by_label[lab]].add(ev)
					start_areas[ev] |= set(polls.get(rid, []))
					start_areas[events_by_label[lab]] |= set(polls.get(rid, []))
					# A run event a world map polls beside a smaller map fires on the smaller one, whose condition
					# turns true there first (RunEvent_AeroPrism: the chest is in the Soldiers' Temple, and leaving it
					# lands outside, Map_SoldiersTempleOutside with DialogueTree42): its messages read from that tree.
					polled = polls.get(rid, [])
					inner = [a for a in polled if a not in WORLD_MAP_AREAS]
					for area in inner or polled:
						if areas.tree(area):
							start_trees[ev][areas.tree(area)] += 1
							start_trees[events_by_label[lab]][areas.tree(area)] += 1

	tr = Translator(asm, names, messages, events_by_index, notes, stats)
	tr.panel_frames = panel_load_frames(args.rom)
	tr.tree_frames = tree_load_frames(handoff)
	tr.events_by_label = events_by_label
	# The area a handler runs in, when only one area starts it; the map objects there that are actors (an
	# object with a message and its talk point on its own cell, as convert_maps.py makes them).
	tr.start_areas = {ev: next(iter(s)) for ev, s in start_areas.items() if len(s) == 1}
	tr.start_areas["evt.game_start"] = None
	tr.start_area_sets = dict(start_areas)
	tr.music_rule_areas = {area for area, e in areas.extras.items() if any(e.get("map_label") in maps for maps, *_ in MUSIC_BY_FLAG)}
	tr.object_actors = set()
	for area, extra in areas.extras.items():
		tree = areas.tree(area)
		placed = {(h["id"], tuple(h.get("at", ()))) for h in areas.meta_hooks.get(area, [])}
		for n, npc in enumerate(extra.get("npcs", [])):
			ref = messages.ref(tree, npc["dialogue"]) if tree else None
			if ref and messages.exists(ref) and npc["object"] not in INVISIBLE_OBJECTS and (f"npc_{n}", tuple(npc["at"])) in placed:
				tr.object_actors.add((area, n))
	tr.panels_used = set()
	tr.ends = set(events_by_label)
	lo = min(asm.labels[x] for x in run_ptrs)
	hi = asm.labels["EventFlags_Test"]
	ev_lo = min(asm.labels[x] for x in event_ptrs if x in asm.labels)
	ev_hi = asm.labels.get("CreditsStage1", len(asm.lines))
	tr.sections = [(lo, hi), (ev_lo, ev_hi)]

	handler_scripts = []
	ambiguous = []
	for lab, name in sorted(events_by_label.items(), key=lambda kv: asm.labels.get(kv[0], 0)):
		if lab not in asm.labels:
			continue
		trees = start_trees.get(name)
		tree = trees.most_common(1)[0][0] if trees else None
		if trees and len(trees) > 1:
			# Started from several trees as often (Event_KingRappy, from tree 24's and tree 25's message $3D): the
			# tree that holds the messages the handler shows (its `moveq #n, d0` before a GetDialogueByID routine).
			start, stop = tr.body(lab)
			shown = [const.expr(ln.args[0]) for ln, nxt in zip(asm.lines[start:stop], asm.lines[start + 1:stop])
				if ln.op == "moveq" and len(ln.args) == 2 and ln.args[1] == "d0" and nxt.op in ("jsr", "jmp") and nxt.args
				and re.sub(r"^\(|\)(\.[wl])?$", "", nxt.args[0]) in SHOW_FIRST]
			top = max(trees.values())
			tree = max((t for t, c in trees.items() if c == top),
				key=lambda t: (sum(n is not None and messages.exists(messages.ref(t, n)) for n in shown), -list(trees).index(t)))
		if trees and len(trees) > 1:
			ambiguous.append(f"{name}: started from trees {dict(trees)}, messages read from tree {tree}")
		tr.current_lines = asm.lines[slice(*tr.body(lab))]
		comment = [f"{lab} (ps4.asm line {asm.lines[asm.labels[lab]].no})"]
		if tree:
			comment.append(f"dialogue tree {tree}")
		counts = (Counter(notes), Counter(stats))
		sc = tr.translate(lab, name, tree, name.startswith("cut."), comment)
		if lab in LAYOUT_BLINKS:
			layout_blink(sc, asm, names, *LAYOUT_BLINKS[lab])
		timed_sound_loops(sc, asm, tr.body(lab), const)
		for before, held in OBJECT_HOLDS.get(lab, []):
			at = next(k for k, it in enumerate(sc.items) if it[:2] == ("cmd", before))
			sc.items[at:at] = [("cmd", c) for c in held]
		areas_of = sorted(tr.start_area_sets.get(name, ()))
		if 1 < len(areas_of) <= PER_AREA_LIMIT and any(it[0] == "note" and it[2].endswith(RUN_TIME_AREA) for it in sc.items):
			# A handler several areas start that works on an object picked by the map it runs on
			# (Event_CatchingRocky's Rocky, a different slot on each map): written once per area, where the map tests
			# are decided and the object is named, and started by the area the party is on.
			notes.clear()
			notes.update(counts[0])
			stats.clear()
			stats.update(counts[1])
			for area in areas_of:
				handler_scripts.append(tr.translate(lab, f"{name}.{area}", tree, name.startswith("cut."), comment + [f"as it runs in {area}"], area))
			whole = sc
			sc = Script(name, name.startswith("cut."), comment)
			sc.add("block", [line for area in areas_of for line in (f"if area {area}", f"\tcall {name}.{area}", "\treturn", "end")])
			# Elsewhere it runs as written for no one area; its notes are counted in the copies.
			sc.items += [it for it in whole.items if it[0] != "note"]
			tr.scripts[name] = sc
			stats["handlers written once per area"] += 1
		handler_scripts.append(sc)
		stats["handlers"] += 1
	while tr.queue:
		lab = tr.queue.pop(0)
		name, tree = tr.fragments[lab]
		tr.current_lines = asm.lines[slice(*tr.body(lab))]
		handler_scripts.append(tr.translate(lab, name, tree, False, [f"{lab}: code that handlers call or jump to (ps4.asm line {asm.lines[asm.labels[lab]].no})"]))
		stats["fragments"] += 1

	guild = tr.scripts.get(events_by_label.get(GUILD))
	if guild:
		for it in guild.items:
			if it[0] == "note":
				notes[it[1]] -= 1
		guild_script(asm, const, names, messages, guild)
		stats["guild jobs"] += 8

	# loc_72182: the companions Event_PickingFifthCharacter offers, each a cell (its pixel position, feet one row
	# lower), a character, the first of its messages and the flag that says it was picked.
	picks = {}
	start = asm.labels[PICK_TABLE]
	rows = [ln for ln in asm.lines[start + 1:min(i for i in asm.labels.values() if i > start)] if ln.op == "dc"]
	for k in range(0, len(rows) - 2, 3):
		x, y = (const.num(const.resolve("#" + rows[k + i].args[0])) for i in (0, 1))
		char, dialogue, flag = (rows[k + 2].args[i] for i in range(3))
		picks[(x // 16, y // 16 + 1)] = {"member": CHARACTERS[const.num(const.resolve("#" + char))],
			"dialogue": const.num(const.resolve("#" + dialogue)), "flag": names.flag("EventFlag_", const.num(const.resolve("#" + flag)))}

	def turn_lines(ref, actor, seen):
		"""Interaction_ProcessDialogueTree turns the object toward the leader only when the message that ends up showing
		starts with dialogue, so the turn goes where the flag tests lead there (a hook's `turns` turns it first)."""
		lines = []
		for op in messages.msgs[ref]["ops"]:
			if op["op"] != "if_flag_goto" or "else" in op:
				break
			target = op["goto"]
			if target == "self" or target in seen or not messages.exists(target):
				continue
			flag = names.flag("EventFlag_", op["flag_name"] or op["flag"])
			turn = [f"face {actor} {FACED_LEADER}"] if messages.msgs[target]["turns"] == "always" else \
				turn_lines(target, actor, seen | {ref}) if messages.msgs[target]["turns"] == "by_flag" else []
			lines += [f"if {flag}"] + [f"\t{x}" for x in turn] + [f"\tcall {message_event(target)}", "\treturn", "end"]
		if messages.msgs[ref]["own_turn"]:
			lines.append(f"face {actor} {FACED_LEADER}")
		return lines

	# NPCs and interaction areas.
	area_scripts, wanted = [], defaultdict(list)
	for area, extra in sorted(areas.extras.items()):
		tree = areas.tree(area)
		for n, npc in enumerate(extra.get("npcs", [])):
			ref = messages.ref(tree, npc["dialogue"]) if tree else None
			if not ref or not messages.exists(ref):
				stats["npcs without a message"] += 1
				continue
			sc = Script(f"npc.{area}.{n}", False, [f"{area}: object {npc['object']} at {npc['at']}, message {ref}"])
			pick = picks.get(tuple(npc["at"])) if tree == PICK_TREE else None
			if pick:
				# Event_PickingFifthCharacter, for the companion on this cell (loc_72182): its greeting and question;
				# on yes, the fifth member who leaves says goodbye (its entry's message + 3) and this one joins.
				sc.add("call", message_event(messages.ref(tree, pick["dialogue"])))
				sc.add("call", message_event(messages.ref(tree, pick["dialogue"] + 2)))
				sc.add("block", [f"if not {ANSWER_FLAG}", "\treturn", "end"])
				for other in picks.values():
					if other is not pick:
						sc.add("block", [f"if party {other['member']}", f"\tcall {message_event(messages.ref(tree, other['dialogue'] + 3))}",
							"\t" + PARTY_REMOVE_SILENT.format(member=other["member"]), "end"])
				# the slot write and Event_AddMacro (loc_72048, loc_720B8): the member's ATTACK in the macros
				sc.add("cmd", f"party add {pick['member']} silent macro")
				for other in picks.values():
					sc.add("cmd", f"clear {other['flag']}")
				sc.add("cmd", f"set {pick['flag']}")
				stats["fifth member picks"] += 1
			elif messages.msgs[ref]["turns"] == "by_flag" and (area, n) in tr.object_actors:
				sc.add("block", turn_lines(ref, f"obj.{area}.{n}", set()) + [f"call {message_event(ref)}"])
				stats["talk events that turn the object by flag"] += 1
			else:
				sc.add("call", message_event(ref))
			area_scripts.append(sc)
			wanted[area].append(({"id": f"npc_{n}", "at": npc["at"], "trigger": "interact", "event": sc.name}, [tuple(npc["at"])]))
			stats["npc talk events"] += 1
		for n, it in enumerate(extra.get("interactions", [])):
			sc = Script(f"spot.{area}.{n}", False, [f"{area}: interaction area at {it['at']}, range {it['range']}, {it['type']} {it['index']}"])
			hook = {"id": f"spot_{n}", "at": it["at"], "trigger": "interact", "event": sc.name}
			if it["flag"] or it["flag_type"] != "story":
				prefix = {"story": "EventFlag_", "chest": "ChestFlag_", "temp": "TempEveFlag_"}.get(it["flag_type"])
				flag = names.flag(prefix, it["flag"]) if prefix else None
				if flag:
					hook["block_flag"] = flag
					sc.add("cmd", f"set {flag}")
			if it["type"] == "dialogue":
				region = areas.region.get(area)
				t = WORLD_TREES.get(region, WORLD_TREE_OTHER)
				if region == "motavia" and it["index"] >= 0x7F:
					t = MOTAVIA_HIGH_TREE
				ref = messages.ref(t, it["index"])
				if messages.exists(ref):
					sc.add("call", message_event(ref))
				else:
					sc.add("note", "dialogue", f"message {ref} is empty")
					notes["dialogue"] += 1
			elif it["type"] == "event":
				ev = handler_event(const.num(interaction_events[it["index"]])) if it["index"] < len(interaction_events) else None
				if ev:
					sc.add("call", ev)
				else:
					sc.add("note", "event", f"interaction event {it['index']} has no handler")
					notes["event"] += 1
			elif it["type"] == "battle":
				enc = f"boss_{it['index']:02d}"
				if enc in encounters:
					sc.add("block", [f"battle {enc}", "win", "end"])
				else:
					sc.add("note", "battle", f"battle {it['index']}: no encounter {enc}")
					notes["battle"] += 1
			else:
				sc.add("note", "item", f"{it['type']} {it['index']} found here (the maps import places found items)")
				notes["item"] += 1
			area_scripts.append(sc)
			bw, bh = RANGE_BOXES.get(it["range"], (1, 1))
			wanted[area].append((hook, [(it["at"][0] + dx, it["at"][1] + dy) for dy in range(bh) for dx in range(bw)]))
			stats["interaction events"] += 1

	# Interaction_ChkTiles: the message of an examined block (convert_maps.py puts the hooks on the blocks).
	for address, m in (keymap.get("tile_messages") or {}).get("messages", {}).items():
		sc = Script(f"tile.{address}", False, [f"Interaction_ChkTiles: the message at ${address.upper()}"])
		for op in m["ops"]:
			messages.say(sc, op)
		area_scripts.append(sc)
		stats["examined block events"] += 1

	# Party talk: the first set flag of TalkOption_DialogueIDs picks the message.
	talk = Script("party_talk", True, ["The Talk command: the first listed flag that is set picks the message (TalkOption_DialogueIDs)"])
	chain = []
	for gate in keymap.get("talk_gates", []):
		if messages.exists(gate["message"]):
			flag = names.flag("EventFlag_", gate["flag_name"] or gate["flag"])
			chain += [f"{'if' if not chain else 'else if'} {flag}", f"\tcall {message_event(gate['message'])}"]
	if chain:
		talk.add("block", chain + ["end"])

	scripts = messages.scripts + handler_scripts + area_scripts + [talk]
	by_name = {s.name: s for s in scripts}

	# The lines of the messages AUTO_DIALOGUE shows, and of the messages they lead to, go on by themselves; RunText3
	# reads no button, so no press skips them either.
	auto, todo = set(), list(messages.auto)
	message_names = {s.name for s in messages.scripts}
	while todo:
		name = todo.pop()
		if name in auto or name not in message_names:
			continue
		auto.add(name)
		todo += by_name[name].calls()
	for name in auto:
		sc = by_name[name]
		sc.skippable = False
		sc.items = [(it[0], it[1] + " auto") if it[0] == "cmd" and it[1].startswith(("say ", "narrate ")) else it for it in sc.items]
		stats["auto lines"] += sum(1 for it in sc.items if it[0] == "cmd" and it[1].endswith(" auto"))

	# Drop calls to events that do nothing, until nothing changes.
	empty = set()
	while True:
		now = {s.name for s in scripts if not s.effective(empty)}
		if now == empty:
			break
		empty = now
	for s in scripts:
		new = []
		for it in s.items:
			if it[0] == "call" and it[1] in empty:
				new.append(("note", "empty", f"{it[1]} has no script command"))
			elif it[0] == "if_call" and it[2] in empty:
				new.append(("if_return", it[1]))
			else:
				new.append(it)
		s.items = new
	stats["empty handlers and fragments dropped"] = len([n for n in empty if not n.startswith(("msg.", "talk."))])

	# Break call cycles: the interpreter stops at 32 nested calls.
	graph = {s.name: sorted(c for c in s.calls() if c in by_name and c not in empty) for s in scripts}
	state, back = {}, set()
	for root in graph:
		if root in state:
			continue
		stack = [(root, iter(graph[root]))]
		state[root] = 1
		while stack:
			node, it = stack[-1]
			nxt = next(it, None)
			if nxt is None:
				state[node] = 2
				stack.pop()
				continue
			if state.get(nxt) == 1:
				back.add((node, nxt))
			elif nxt not in state:
				state[nxt] = 1
				stack.append((nxt, iter(graph[nxt])))
	for node, nxt in back:
		s = by_name[node]
		new = []
		for it in s.items:
			hit = (it[0] == "call" and it[1] == nxt) or (it[0] == "if_call" and it[2] == nxt)
			if it[0] == "ask" and nxt in it[2:]:
				it = ("ask", it[1], *[None if t == nxt else t for t in it[2:]])
				new.append(("note", "cycle", f"answer calling {nxt} dropped: it would call back into this event"))
				notes["cycle"] += 1
			if hit:
				new.append(("note", "cycle", f"call {nxt} dropped: it would call back into this event"))
				notes["cycle"] += 1
				if it[0] == "if_call":
					new.append(("if_return", it[1]))
				continue
			new.append(it)
		s.items = new

	for s in scripts:
		s.items = [("cmd", f"look obj.{it[1][0]}.{it[1][1]} {it[2]}") if it[0] == "look_first" else it for it in s.items
			if it[0] != "look_first" or tr.created[it[1]].get("looks")]
	kept = [s for s in scripts if s.name not in empty or s.name.startswith(("msg.", "talk."))]
	# Map updates that set a story flag from chest flags run every frame in the original; each chest is a flag
	# hook here. With several chests each hook marks its own chest done, and the last one sets the story flag.
	update_hooks = defaultdict(list)
	for index, (lab, chests, flag) in sorted(map_update_flags(asm, const, names).items()):
		short = snake(lab.removeprefix("MapUpdate_"))
		users = sorted(a for a, script in map_updates.items() if index in script)
		if not users:
			continue
		marks = [f"import.{short}_{i + 1}" for i in range(len(chests))] if len(chests) > 1 else [flag]
		names.flags.update(marks)
		for i, chest in enumerate(chests):
			sc = Script(f"upd.{short}" + (f".{i + 1}" if len(chests) > 1 else ""), False,
				[f"{lab} (map update ${index:02X}): {', '.join(chests)} set, so {flag} is set"])
			sc.add("cmd", f"set {marks[i]}")
			if len(chests) > 1:
				sc.add("block", [f"if {' and '.join(marks)}", f"\tset {flag}", "end"])
			kept.append(sc)
			for area in users:
				update_hooks[area].append({"id": sc.name.replace(".", "_"), "trigger": "flag", "event": sc.name,
					"require_flag": chest, "block_flag": marks[i]})
		stats["map update flag routines"] += 1
	kept_names = {s.name for s in kept}
	hooks, unplaced = {}, []
	for area, items in sorted(wanted.items()):
		items = [(hk, cells) for hk, cells in items if hk["event"] in kept_names]
		hooks[area] = place_hooks(areas.data[area], items, unplaced)
	stats["hooks placed"] = sum(len(v) for v in hooks.values())
	notes["hooks not placed"] = len(unplaced)

	# Write.
	files = defaultdict(list)
	for s in kept:
		if s.name.startswith(("msg.", "talk.")):
			files[f"{s.name.split('.')[0]}_{s.name.split('.')[1]}"].append(s)
		elif s.name.startswith("evt."):
			files["handlers"].append(s)
		elif s.name.startswith("cut."):
			files["cutscenes"].append(s)
		elif s.name.startswith("run."):
			files["run_events"].append(s)
		elif s.name.startswith("frag."):
			files["fragments"].append(s)
		elif s.name.startswith("npc."):
			files["npcs"].append(s)
		elif s.name.startswith("spot."):
			files["spots"].append(s)
		elif s.name.startswith("tile."):
			files["tiles"].append(s)
		elif s.name.startswith("upd."):
			files["map_updates"].append(s)
		else:
			files["party_talk"].append(s)
	paths, called = [], set()
	for fname, group in sorted(files.items()):
		path = args.out / "events" / f"{fname}.ev"
		header = "# Converted from Phantasy Star IV (USA) by tools/import/convert_events.py. Do not edit; rerun the converter.\n\n"
		text = "\n".join(render(s) for s in group)
		called |= set(re.findall(r"^\s*call (\S+)", text, re.M))
		path.write_text(header + text, encoding="utf-8")
		paths.append(f"events/import/{fname}.ev")
	entries = sorted(n for n in kept_names if n not in called)
	(args.out / "entries.txt").write_text("\n".join(entries) + "\n", encoding="utf-8")

	# Run-event triggers, and the event a new game starts (Title_StartOption sets Event_Index).
	run_report = []
	run_hooks = run_event_hooks(asm, const, names, areas, run_ptrs, events_by_index, polls,
		{s.name: s for s in kept}, stats, run_report)
	for area, hs in update_hooks.items():
		run_hooks[area] += hs
	start_lab = "Title_StartOption"
	game_start = None
	for ln in asm.lines[asm.labels[start_lab] + 1:asm.labels[start_lab] + 20]:
		if ln.op == "move" and len(ln.args) == 2 and "Event_Index" in ln.args[1]:
			game_start = events_by_index.get(const.num(const.resolve(ln.args[0])))
			break
	start_area = (load_json(args.areas / "meta" / "game_areas.json")["start"].get("area")
		if (args.areas / "meta" / "game_areas.json").exists() else None)
	if game_start in kept_names and start_area:
		sets = [it[1].split()[1] for it in by_name[game_start].items if it[0] == "cmd" and it[1].startswith("set ")]
		hook = {"id": "game_start", "trigger": "load", "event": game_start}
		if sets:
			hook["block_flag"] = sets[-1]
		run_hooks[start_area].insert(0, hook)
		stats["game start hook"] += 1

	# loc_64C1E: the Landale flying to Rykros (World_Index 2) once EventFlag_DarkForce3Defeated is set, and before
	# EventFlag_Rykros, plays Cutscene_Rykros. The flight is a port in the remake; its landing area runs it.
	if "cut.rykros" in kept_names:
		run_hooks[RYKROS_LANDING].insert(0, {"id": "ship_rykros", "trigger": "load", "event": "cut.rykros",
			"require_flag": "story.dark_force3_defeated", "block_flag": "story.rykros"})
		stats["ship arrival hooks"] += 1

	# Field objects whose routine moves them and sets a flag (FieldObj_*): their step hooks and events.
	path = args.out / "events" / "field_objects.ev"
	text = []
	for label, spec in LEADER_ON_OBJECT.items():
		actor = f"obj.{spec['area']}.{spec['object']}"
		x, row = areas.extras[spec["area"]]["npcs"][spec["object"]]["at"]
		written = set()
		for h in run_hooks.get(spec["area"], []):
			if h.get("event") == spec["run"] and h.get("at") and h["at"][1] != row:
				event = f"{spec['run']}.row_{h['at'][1]}"
				h["event"] = event
				if event not in written:
					written.add(event)
					text.append(f"# {label}: the object steps to the row of the leader who walked in on row {h['at'][1]}\n"
						f"event {event} unskippable\n\tif not {h['block_flag']}\n\t\tmove {actor} to {x} 0 {h['at'][1]}\n\tend\n\tcall {spec['run']}\nend\n")
	for f in FIELD_OBJECT_FLIGHTS:
		data = areas.data.get(f["area"])
		if not data:
			continue
		actor = f"obj.{f['area']}.{f['object']}"
		row = f["trigger_row"]
		cells = sorted(x for x, y in reachable_floor(data, set()) if y == row)
		run_hooks[f["area"]] += [{"id": f"run_{f['event']}_{x}_{row}", "trigger": "step", "at": [x, row], "event": f"obj.{f['event']}",
			"block_flag": f["flag"]} for x in cells]
		text.append(f"# {f['routine']}: once the leader's feet pass row {row}, the object runs off and its flag is set\n"
			f"event obj.{f['event']} unskippable\n\tmove {actor} to {f['to'][0]} 0 {f['to'][1]} speed {f['speed']}\n"
			f"\thide {actor}\n\tset {f['flag']}\nend\n")
		run_hooks[f["clear_area"]].append({"id": f"clear_{f['event']}", "trigger": "load", "event": f"obj.{f['event']}_back",
			"block_flag": f["clear_unless"]})
		text.append(f"# {f['manager']}: entering clears the flag until {f['clear_unless']} is set\n"
			f"event obj.{f['event']}_back unskippable\n\tclear {f['flag']}\nend\n")
		names.flags.add(f["flag"])
		stats["field object flights"] += 1
	if text:
		header = "# Converted from Phantasy Star IV (USA) by tools/import/convert_events.py. Do not edit; rerun the converter.\n\n"
		path.write_text(header + "\n".join(text), encoding="utf-8")
		paths.append("events/import/field_objects.ev")

	area_music = music_rules(areas, names, const)
	stats["areas with music by flag"] = len(area_music)
	exit_sounds = stairs_exits(args.dump, args.rom, areas, asm, const) if args.rom and areas.extras else {}
	stats["exits with the stairs sound"] = sum(e["sound"] == "sfx_stairs" for v in exit_sounds.values() for e in v)
	stats["exits with the hole sound"] = sum(e["sound"] == "sfx_falling_into_hole" for v in exit_sounds.values() for e in v)
	for sound in sorted({e["sound"] for v in exit_sounds.values() for e in v}):
		names.audio.add(sound)
	# The blank area the black scenes warp to (DIALOGUE_OVER_FADE).
	uses_blank = any(re.search(rf"^\twarp {BLANK_AREA['id']} ", (args.out / "events" / f).read_text(encoding="utf-8"), re.M)
		for f in ("handlers.ev", "cutscenes.ev") if (args.out / "events" / f).exists())

	flags = sorted(f for f in names.flags if f not in areas.chest_flags)
	# A look of a made object is a nameless actor the asset import draws: listed when a script wears it, dropped when
	# none does (a making in code no script reaches, Event_MachineCenterAppearing's).
	worn = {m.group(1) for f in (args.out / "events").glob("*.ev") for m in re.finditer(r"^\s*look \S+ (\S+)$", f.read_text(encoding="utf-8"), re.M)}
	for c in tr.created.values():
		if c.get("looks"):
			c["looks"] = [v for v in c["looks"] if v["id"] in worn]
	looks = sorted(v["id"] for c in tr.created.values() for v in c.get("looks", []))
	actors = sorted(names.actors | set(looks))
	# The objects events make in slots their maps leave empty: actors at home where first put, shown by their flag, and
	# what the art import draws them from (the type word's routine, art tile and palette byte the event writes).
	# Solid as the routine's init leaves render_flags bit 3 (FieldObj_DoObjCollision), but not at home on an exit, the
	# stairs one comes up (Cutscene_RajaSick's doctor): the game allows no solid actor there.
	exit_cells = lambda a: {tuple(e["at"]) for e in areas.data.get(a, {}).get("exits", [])}
	made = [{"id": f"obj.{a}.{n}", "area": a, "at": c["at"], "facing": c.get("facing", "south"), "require_flag": tr.created_flag(a, n),
		"solid": bool(tr.routine_bits(c["type"])["solid"]) and tuple(c["at"]) not in exit_cells(a)} for (a, n), c in sorted(tr.created.items())]
	# The map objects a handler moves or turns, made actors here (PROMOTE_MOVED_OBJECTS): at home on the object's cell,
	# facing as the map places it, hidden by the flags that clear it at load. Not solid: its talk point, if any, still
	# blocks the cell beside it.
	moved = []
	for a, n in sorted(tr.promoted):
		npc = areas.extras[a]["npcs"][n]
		shown = {k: names.flag("EventFlag_", v) for k, v in PROMOTED_FLAGS[(a, n)].items()} if (a, n) in PROMOTED_FLAGS else npc.get("flags", {})
		moved.append({"id": f"obj.{a}.{n}", "area": a, "at": list(npc["at"]), "facing": npc["facing"] if npc["facing"] in FACINGS.values() else "south",
			**shown, **({ACTOR_FLAGS_ON_ENTRY: True} if shown and PROMOTED_ON_ENTRY else {}), "solid": False})
	made_art = {f"obj.{a}.{n}": {"map_id": areas.extras[a]["map_id"], "type": c["type"], "art": c.get("art"), "palette": c.get("palette"),
		"facing": c.get("facing", "south"), "events": c["events"], **({"uploads": c["uploads"]} if c.get("uploads") else {}),
		**({"hidden": True} if tr.routine_bits(c["type"])["hidden"] and not tr.routine_bits(c["type"])["shows"] else {}),
		**({"copy": c["copy"]} if c.get("copy") is not None else {}), **({"looks": c["looks"]} if c.get("looks") else {})}
		for (a, n), c in sorted(tr.created.items())}
	for (a, n), c in sorted(tr.created.items()):
		if c.get("others"):
			print(f"obj.{a}.{n}: made with another type, art or palette by {', '.join(c['others'])}; drawn as {c['events'][0]} makes it")
	(args.out / "made_objects.json").write_text(json.dumps(made_art, indent="\t") + "\n", encoding="utf-8")
	# Win_ShopMain's keeper portraits (ShopPortrGroup_Innkeepers, ShopPortrGroup_Shopkeepers), by the asset import's
	# portrait ids: the shop window names them, no line does.
	keepers = set()
	for label in ("ShopPortrGroup_Innkeepers", "ShopPortrGroup_Shopkeepers"):
		for ln in asm.lines[asm.labels[label] + 1:]:
			m = re.fullmatch(r"ArtNem_(Shopkeeper|Baker)DialPortrait(\d*)", ln.args[0] if ln.op == "dc" and ln.args else "")
			if not m:
				break
			keepers.add(m.group(1).lower() + (f"_{m.group(2)}" if m.group(2) else ""))
	# EventBattleMusicData: the track of each event battle, by Event_Battle_Index.
	battle_music = {}
	for i, ln in enumerate(ln for ln in asm.lines[asm.labels["EventBattleMusicData"] + 1:] if ln.op != "even"):
		if ln.op != "dc" or not ln.args or not ln.args[0].startswith("MusicID_"):
			break
		if f"boss_{i:02d}" in encounters:
			battle_music[f"boss_{i:02d}"] = f"music.{snake(ln.args[0].removeprefix('MusicID_'))}"
	vehicle_battles = load_json(args.areas / "meta" / "game_areas.json").get("vehicle_encounters", {}) \
		if (args.areas / "meta" / "game_areas.json").exists() else {}
	vehicle_music = {v: {**({"battle": f"music.{snake(VEHICLE_BATTLE_MUSIC.removeprefix('MusicID_'))}"} if v in vehicle_battles else {}),
		"field": f"music.{snake(VEHICLE_FIELD_MUSIC.removeprefix('MusicID_'))}"} for v in sorted(names.vehicles)}
	names.audio |= set(battle_music.values()) | {t for m in vehicle_music.values() for t in m.values()}
	text_panels = set()
	for line in (args.text / "en.strings").read_text(encoding="utf-8").splitlines():
		text_panels |= {int(n) for n in re.findall(r"\{panel:(\d+)\}", line)}
	# The story panels the scripts and the text show and the opening's prologue background, as the asset import names them.
	pictures = sorted({f"panel_{n}" for n in tr.panels_used | text_panels} | {PROLOGUE_PICTURE},
		key=lambda p: (p == PROLOGUE_PICTURE, int(p.removeprefix("panel_")) if p != PROLOGUE_PICTURE else 0)) if NEXT_PUSH else []
	fragment = {"events": paths, "flags": flags, "actors": actors, "look_actors": looks, "actor_flags": names.actor_flags, "stacking_battles": sorted(tr.stacking_battles), "made_actors": made, "moved_actors": moved, "audio": sorted(names.audio), "portraits": sorted(keepers),
		"pictures": pictures, "vars": {v: 0 for v in sorted(names.vars)},
		"music": {"encounters": battle_music, MUSIC_VEHICLES: vehicle_music, MUSIC_AREAS: area_music}, "blank_area": BLANK_AREA if uses_blank else None,
		"vehicles": [{"id": v, **VEHICLE_FIELD[v], "encounters": [],
			**({"call_item": v} if v in names.core_items.values() else {})} for v in sorted(names.vehicles)]}
	(args.out / "game_events.json").write_text(json.dumps(fragment, indent="\t") + "\n", encoding="utf-8")
	pictures_needed = [f"panel_{n}" for n in sorted(tr.panels_used - text_panels)]
	hook_out = {"hooks": {a: hs for a, hs in hooks.items() if hs}, "run_hooks": dict(sorted(run_hooks.items())), "not_placed": unplaced,
		"exit_sounds": exit_sounds, "pictures_needed": pictures_needed, "music_waiting": MUSIC_WAITING,
		"markers_needed": {a: sorted(f"{m} {c[0]} {c[1]}" for m, c in ms) for a, ms in sorted(areas.needed.items())},
		"run_events": {name: {"starts": sorted(run_targets.get(name, [])), "polled_by": sorted({a for rid, lab in enumerate(run_ptrs)
			if events_by_label[lab] == name for a in polls.get(rid, [])})} for name in sorted(set(run_by_index.values())) if name in kept_names}}
	(args.out / "hooks.json").write_text(json.dumps(hook_out, indent="\t") + "\n", encoding="utf-8")

	msgs = keymap["messages"]
	report = [
		"convert_events report",
		"",
		f"message slots: {len(msgs)}, with text or logic: {sum(1 for m in msgs.values() if not m.get('empty') and m.get('ops'))}, empty: {sum(1 for m in msgs.values() if m.get('empty'))}",
		f"events written: {len(kept)} in {len(paths)} files",
		f"  message events (msg.*, talk.*): {sum(1 for s in kept if s.name.startswith(('msg.', 'talk.')))}",
		f"  event handlers (evt.*): {sum(1 for s in kept if s.name.startswith('evt.') and s.name.count('.') == 1)} of {len(set(event_ptrs))} in EventPtrs",
		f"  handler copies written for one area each (evt.<handler>.<area>): {sum(1 for s in kept if s.name.startswith('evt.') and s.name.count('.') == 2)}",
		f"  cutscenes (cut.*): {sum(1 for s in kept if s.name.startswith('cut.'))} of {len(set(cutscene_ptrs)) - 1} in CutscenePtrs",
		f"  run-event triggers (run.*): {sum(1 for s in kept if s.name.startswith('run.'))} of {len(set(run_ptrs))} in RunEventsJmpTbl",
		f"  fragments (frag.*): {sum(1 for s in kept if s.name.startswith('frag.'))}",
		f"  npc talk (npc.*): {sum(1 for s in kept if s.name.startswith('npc.'))}, interaction areas (spot.*): {sum(1 for s in kept if s.name.startswith('spot.'))}",
		f"flags: {len(flags)} (plus {len(names.flags) - len(flags)} chest flags the areas declare), actors: {len(actors)}, audio ids: {len(names.audio)}",
		f"entry events (nothing calls them): {len(entries)}",
		"",
		"converted constructs:",
	] + [f"  {k}: {v}" for k, v in sorted(stats.items())] + [
		"",
		"NOTE comments by kind (constructs with no script equivalent, left as comments):",
	] + [f"  {k}: {v}" for k, v in sorted(notes.items())] + [
		"",
		"handlers started from more than one dialogue tree:",
	] + [f"  {a}" for a in ambiguous] + [
		"",
		f"markers the warps need: {sum(len(v) for v in areas.needed.values())} in {len(areas.needed)} areas (hooks.json markers_needed)",
		f"run-event polls known: {'yes' if polls else 'no (pass --rom)'}",
		"",
		"run-event triggers left without a hook:",
	] + run_report + [
		"",
		f"panels drawn from code with no picture yet (the text's {{panel:N}} tags name the others): {', '.join(pictures_needed) or 'none'}",
		f"exits with the stairs sound (hooks.json exit_sounds, for an exit sound field): {stats['exits with the stairs sound']}",
		f"exits with the hole sound (hooks.json exit_sounds): {stats['exits with the hole sound']}",
		f"music rules waiting for the engine: {len(MUSIC_WAITING) or 'none'}",
	] + [f"  {m}" for m in MUSIC_WAITING]
	(args.out / "report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
	print("\n".join(report[:14]))
	if args.scratch:
		build_scratch(args, fragment, hook_out["hooks"], hook_out["run_hooks"], hook_out["markers_needed"])


def add_markers(area, specs):
	"""hooks.json markers_needed entries ("name x y") into an area's markers, where the area has none of that name."""
	for spec in specs:
		name, x, y = spec.split()
		area.setdefault("markers", {}).setdefault(name, [int(x), int(y)])


def build_scratch(args, fragment, hooks, run_hooks, markers_needed):
	"""A copy of the game data with the converted areas, text and scripts listed, for game_cli --check."""
	import shutil  # noqa: PLC0415

	if args.scratch.exists():
		shutil.rmtree(args.scratch)
	shutil.copytree(args.game_data, args.scratch)
	config = json.loads((args.scratch / "game.json").read_text(encoding="utf-8"))
	meta = args.areas / "meta"
	game_areas = load_json(meta / "game_areas.json") if (meta / "game_areas.json").exists() else {"areas": [], "start": {}}
	known = {e["id"] for f, k in (("items.json", "items"), ("equipment.json", "equipment")) for e in load_json(args.core / f)[k]}
	for rel in game_areas["areas"]:
		area = load_json(args.areas / Path(rel).name)
		# Key items are not in the battle import yet; drop them here so the scratch loads and the registry prints.
		for chest in area.get("chests", []):
			for kind in ("items", "equipment"):
				if kind in chest:
					chest[kind] = {k: v for k, v in chest[kind].items() if k in known}
		for shop in area.get("shops", []):
			shop["stock"] = [k for k in shop["stock"] if k in known]
		add_markers(area, markers_needed.get(area["id"], []))
		if args.scratch_hooks and (hooks.get(area["id"]) or run_hooks.get(area["id"])):
			area["hooks"] = area.get("hooks", []) + hooks.get(area["id"], []) + run_hooks.get(area["id"], [])
		dest = args.scratch / rel
		if dest.exists():
			fail(f"{dest} exists in {args.game_data}; an area id collides")
		dest.write_text(json.dumps(area, indent="\t") + "\n", encoding="utf-8")
	config["areas"] += game_areas["areas"]
	blank = fragment.get("blank_area")
	if blank:
		rel = f"areas/{blank['id']}.json"
		if (args.scratch / rel).exists():
			fail(f"{args.scratch / rel} exists; the blank area's id collides")
		(args.scratch / rel).write_text(json.dumps({"id": blank["id"], "kind": "town", "map": blank["map"],
			"markers": {blank["marker"]: [1, 1]}}, indent="\t") + "\n", encoding="utf-8")
		config["areas"].append(rel)
	config["start"].update(game_areas["start"])
	config["core_data"] = __import__("os").path.relpath(args.core.resolve(), args.scratch.resolve())
	config["languages"] = [lang for lang in config["languages"] if lang["code"] == "en"]
	lang = config["languages"][0]
	table = json.loads((args.scratch / lang["text"]).read_text(encoding="utf-8"))
	for key, value in load_json(args.text / "en.json")["text"].items():
		table["text"].setdefault(key, value)
	for key, value in (load_json(meta / "area_names.json") if (meta / "area_names.json").exists() else {}).items():
		table["text"].setdefault(key, value)
	if blank:
		table["text"].setdefault(f"area.{blank['id']}", " ")
	(args.scratch / lang["text"]).write_text(json.dumps(table, indent="\t", ensure_ascii=False) + "\n", encoding="utf-8")
	# The battle import's characters are actors already, so their speaker.<id> strings are never shown.
	imported = "\n".join(ln for ln in (args.text / "en.strings").read_text(encoding="utf-8").splitlines()
		if ln.split("=", 1)[0].strip() not in {f"speaker.{c}" for c in CHARACTERS})
	have = {ln.split("=", 1)[0].strip() for ln in imported.splitlines() if "=" in ln and not ln.startswith("#")}
	extra = [ln for ln in (args.scratch / lang["strings"]).read_text(encoding="utf-8").splitlines()
		if "=" in ln and not ln.startswith("#") and ln.split("=", 1)[0].strip() not in have]
	(args.scratch / lang["strings"]).write_text(imported.rstrip("\n") + "\n\n# Placeholder lines\n" + "\n".join(extra) + "\n", encoding="utf-8")
	(args.scratch / "events" / "import").mkdir(parents=True, exist_ok=True)
	for ev in (args.out / "events").glob("*.ev"):
		shutil.copyfile(ev, args.scratch / "events" / "import" / ev.name)
	config["events"] += fragment["events"]
	config["flags"] = sorted(set(config["flags"]) | set(fragment["flags"]))
	config["vars"] = dict(config.get("vars", {}), **fragment["vars"])
	config["actors"] = sorted(set(config["actors"]) | set(fragment["actors"]))
	config["nameless_actors"] = sorted(set(config.get("nameless_actors", [])) | set(fragment["look_actors"]))
	config["presentation"]["audio"] = sorted(set(config["presentation"]["audio"]) | set(fragment["audio"]))
	config["presentation"]["portraits"] = sorted(set(config["presentation"].get("portraits", [])) | set(fragment["portraits"]))
	config["presentation"]["music"] = fragment["music"]
	if fragment["pictures"]:
		config["presentation"][PRESENTATION_PICTURES] = fragment["pictures"]
	listed = {v["id"] for v in config.get("vehicles", [])}
	config["vehicles"] = config.get("vehicles", []) + [v for v in fragment["vehicles"] if v["id"] not in listed]
	(args.scratch / "game.json").write_text(json.dumps(config, indent="\t", ensure_ascii=False) + "\n", encoding="utf-8")
	print(f"wrote {args.scratch}: game/build/game_cli --check {args.scratch}")


if __name__ == "__main__":
	main()
