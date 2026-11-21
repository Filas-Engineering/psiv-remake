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
	hooks.json        hooks that would start the scripts, per area, and the
	                  markers the warps need
	entries.txt       the events the game starts itself, for event_cli lint
	report.txt        counts, and every construct left as a NOTE comment

tools/import/EVENTS.md documents the mapping. The output holds game text
references and logic taken from the ROM, so the script refuses an output
folder that git tracks.
"""
import argparse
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
# Never set: a branch on a condition scripts cannot test stays in the script, behind this flag, so it reads
# as "not taken" while its target code stays for a person to finish.
UNKNOWN_FLAG = "import.unknown_condition"

# Interaction_DisplayDialogue (loc_58934): shared trees for interaction areas, by World_Index.
WORLD_TREES = {"motavia": 28, "dezolis": 30}
WORLD_TREE_OTHER = 30
MOTAVIA_HIGH_TREE = 29  # World 0, message index $7F and up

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
# Routines that wait d0 + 1 frames.
WAITS = {"DoMainUpdatesLoop", "DoMapUpdateLoop", "DoMapUpdate_DMAPlane_A_Loop", "DoMapUpdate_DMAPlanes_Loop",
	"DoDMAPlanesLoop", "VInt_PrepareLoop", "DoMapUpdate_JoypadLoop"}
# Presentation the scripts cannot name yet: no actor, camera or panel ids exist for the original's objects.
PRESENTATION = {
	"Event_UpdateObjFacing": "face", "Event_MoveCharacter": "move", "Event_MoveObject": "move",
	"Event_MoveObjectStatic": "move", "Event_MoveCamera": "camera", "Event_OverlapCharacters": "move",
	"Panel_Create": "panel", "Panel_Destroy": "panel", "Panel_DestroyAll": "panel", "RefreshMap": "map",
	# Unnamed helpers of the disassembly.
	"loc_5A97C": "move", "loc_5A99E": "move", "loc_5B0C0": "hide",
	"loc_58666": "palette", "loc_5B168": "palette", "loc_5B1B8": "palette", "loc_5B222": "palette",
	"loc_5B26E": "palette", "loc_5B2BE": "palette", "loc_5B30E": "palette",
}
SHOW_FIRST = {"Event_GetAndRunDialogue", "Event_GetAndRunDialogue2", "Event_GetAndRunDialogue3",
	"Event_GetAndRunDialogue4", "Event_GetAndRunDialogue5"}
SHOW_NEXT = {"Event_RunDialogue", "Event_RunDialogue2", "Event_RunDialogue3", "Event_RunDialogue4",
	"Event_RunDialogue5", "RunText", "RunText2", "RunText3"}
BRANCHES = {"bra", "bsr", "bne", "beq", "bcs", "bcc", "bhi", "bls", "bmi", "bpl", "bge", "bgt", "ble", "blt", "bvs", "bvc"}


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


def norm(name):
	return re.sub(r"[^a-z0-9]", "", name.lower())


def check_out_dir(out, force):
	try:
		inside = out.resolve().relative_to(REPO)
	except ValueError:
		inside = None
	if inside is not None:
		probe = out / "probe.ev"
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


class Asm:
	def __init__(self, path):
		self.lines = []
		self.labels = {}
		for no, raw in enumerate(path.read_text(encoding="latin-1").splitlines()):
			text = raw.split(";", 1)[0].rstrip()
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

	def character(self, value):
		n = self.const.num(value)
		if n is None or not 0 <= n < len(CHARACTERS):
			return None
		return CHARACTERS[n]

	def music(self, value):
		sym = self.const.name("MusicID_", value) or self.const.name("SFXID_", value) or self.const.name("Sound_", value)
		if sym is None:
			return None, None
		kind, rest = sym.split("_", 1)
		if kind == "Sound":
			return "stop", sym
		audio = f"{'music' if kind == 'MusicID' else 'sfx'}.{snake(rest)}"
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

	def translate(self, label, name, tree, skippable, comment):
		sc = Script(name, skippable, comment)
		start, end = self.body(label)
		lines = self.asm.lines[start:end]
		local = {}
		for i, ln in enumerate(lines):
			if ln.label and ln.label[0] not in "+-/":
				local[ln.label] = i
		st = {"regs": {}, "cc": None, "cc_text": "", "tree": tree, "cursor": None, "battle": None, "a0": None,
			"warp": {}, "added": set()}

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
			if ln.op is None or ln.op in ("dc", "even", "align", "cnop", "if", "else", "endif"):
				continue
			self.step(sc, st, ln, i, lines, target_of, label_name)
		if st["battle"] is not None:
			self.note(sc, "battle", f"Event_Battle_Index {st['battle']} is set but the battle flag is not")
		self.scripts[name] = sc
		return sc

	def step(self, sc, st, ln, i, lines, target_of, label_name):
		op, args, regs = ln.op, ln.args, st["regs"]
		dest = args[-1] if args else ""
		self.stats["instructions"] += 1

		if op in ("moveq", "move", "movea") and args and args[0].startswith("#") and re.fullmatch(r"d[0-7]", dest):
			regs[dest] = self.names.const.resolve(args[0])
			st["cc"] = None
			return
		if op == "move" and len(args) == 2 and args[0].startswith("#"):
			self.store(sc, st, args[0], args[1], ln)
			st["cc"] = None
			return
		if op in ("addi", "subi", "add", "sub") and len(args) == 2 and "Current_Money" in args[1]:
			amount = args[0].lstrip("#")
			self.note(sc, "money", f"{'+' if op.startswith('add') else '-'}{amount} meseta (no script command for money)")
			st["cc"] = None
			return
		if op == "cmpi" and len(args) == 2 and "Current_Money" in args[1]:
			st["cc"], st["cc_text"] = None, f"meseta compared with {args[0]}"
			return
		if op == "tst" and args and "Yes_No_Option" in args[0]:
			st["cc"] = ("answer", ANSWER_FLAG)
			return
		if op == "bset" and len(args) == 2 and "Routine_Exit_Flags" in args[1] and args[0] == "#3":
			self.battle(sc, st)
			return
		if op == "clr" and args and args[0] == "(a0)" and st["a0"] and st["a0"][0] == "item":
			self.take_give(sc, "take", st["a0"][1])
			st["a0"] = None
			return
		if op in BRANCHES:
			self.branch(sc, st, ln, i, target_of, label_name)
			return
		if op == "dbf":
			return  # a counted loop back: drawing or waiting
		if op in ("jsr", "jmp"):
			self.call(sc, st, args[0], i, target_of, label_name, tail=op == "jmp")
			return
		if op == "rts":
			sc.add("return")
			return
		if op in ("pushdlg", "popdlg"):
			return
		if re.fullmatch(r"d[0-7]", dest):
			regs.pop(dest, None)
		if op == "lea" and dest == "a0":
			st["a0"] = None
		st["cc"] = None
		st["cc_text"] = ln.text

	def store(self, sc, st, src, dst, ln):
		value = self.names.const.resolve(src)
		if "Sound_Index" in dst:
			kind, audio = self.names.music(value)
			if kind == "music":
				sc.add("cmd", f"music play {audio}")
			elif kind == "sound":
				sc.add("cmd", f"sound {audio} nowait")
			elif kind == "stop":
				sc.add("cmd", "music stop")
			else:
				self.note(sc, "audio", f"sound {src}")
			if "Saved_Sound_Index" in dst:
				sc.items.pop()
				self.note(sc, "audio", f"the area's music becomes {src}")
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
		if "Field_Map_Index" in dst:
			st["warp"] = {"map": self.names.const.num(value), "sym": src.lstrip("#")}
			return
		if "Map_Start_X_Pos" in dst and st["warp"]:
			st["warp"]["x"] = self.names.const.num(value)
			return
		if "Map_Start_Y_Pos" in dst and st["warp"]:
			st["warp"]["y"] = self.names.const.num(value)
			self.warp(sc, st)
			return
		if "Current_Party_Slot" in dst:
			char = self.names.character(value)
			if char and ln.size == "b":
				self.party_add(sc, st, char)
			else:
				self.note(sc, "party", f"party slots set to {src}")
			return
		if "ItemID_" in src and ("(a0)" in dst) and st["a0"]:
			if st["a0"][0] == "item":
				self.take_give(sc, "take", st["a0"][1])
			self.take_give(sc, "give", value)
			st["a0"] = None
			return
		if "ItemID_" in src:
			self.note(sc, "equipment", f"{src.lstrip('#')} written to {dst} (equipment change)")
			return

	def party_add(self, sc, st, char):
		if char in st["added"]:
			return
		st["added"].add(char)
		sc.add("cmd", f"party add {char}")
		self.stats["party add"] += 1

	def take_give(self, sc, verb, value):
		item, sym = self.names.item(value)
		if item:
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
		sc.add("block", [f"battle {encounter}", "win", "end"])
		self.stats["battle"] += 1

	def warp(self, sc, st):
		w = st["warp"]
		st["warp"] = {}
		area = self.names.areas.by_map.get(w["map"])
		if area is None:
			self.note(sc, "warp", f"warp to {w['sym']}: no area for that map")
			return
		cell = (w["x"] // 2, w["y"] // 2 + 1)
		marker = self.names.areas.marker_near(area, cell)
		if marker:
			sc.add("cmd", f"warp {area} {marker}")
			self.stats["warp"] += 1
		else:
			wanted = f"spawn_{cell[0]}_{cell[1]}"
			self.names.areas.needed[area].add((wanted, cell))
			self.note(sc, "warp", f"warp {area} {wanted}: the area has no marker on that cell")

	def show(self, sc, st, first, value=None):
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
		if not self.messages.exists(ref) or part > self.messages.parts.get(ref, 0):
			self.note(sc, "dialogue", f"message {ref} part {part} does not exist")
		else:
			sc.add("call", message_event(ref, part))
			self.stats["dialogue shown"] += 1
		cur[1] += 1

	def call(self, sc, st, arg, i, target_of, label_name, tail):
		kind, ref = target_of(i, arg)
		regs = st["regs"]
		d0 = regs.get("d0")
		st["cc"] = None
		done = False
		if kind == "global":
			if ref in ("EventFlags_Set", "EventFlags_Clear", "ChestFlags_Set", "TempEveFlags_Set", "TempEveFlags_Clear"):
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
			elif ref in SHOW_FIRST:
				self.show(sc, st, True, d0)
				done = True
			elif ref in SHOW_NEXT:
				self.show(sc, st, False)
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
				done = True
			elif ref == "Event_AddMacro":
				char = self.names.character(d0)
				if char:
					self.party_add(sc, st, char)
				else:
					self.note(sc, "party", f"macro for character {d0}")
				done = True
			elif ref == "loc_5A6E8":
				old, new = self.names.character(d0), regs.get("d1")
				if old and new is not None and self.names.const.num(new) is not None and self.names.const.num(new) < 0:
					sc.add("cmd", f"party remove {old}")
					self.stats["party remove"] += 1
				elif old and self.names.character(new):
					sc.add("cmd", f"party remove {old}")
					self.party_add(sc, st, self.names.character(new))
					self.stats["party remove"] += 1
				else:
					self.note(sc, "party", f"party slot change for {d0} -> {new}")
				done = True
			elif ref == "RecoverStats":
				sc.add("cmd", "rest")
				self.stats["rest"] += 1
				done = True
			elif ref in ("Pal_FadeIn",):
				sc.add("cmd", "fade in")
				done = True
			elif ref in ("PalFadeOut_ClrSpriteTbl", "Pal_FadeOut"):
				sc.add("cmd", "fade out")
				done = True
			elif ref in WAITS:
				n = self.names.const.num(d0) if d0 is not None else None
				if n is not None and n >= 0:
					sc.add("cmd", f"wait {round((n + 1) / 60, 2)}")
				done = True
			elif ref in PRESENTATION:
				extra = f" panel {d0}" if ref == "Panel_Create" else ""
				self.note(sc, PRESENTATION[ref], f"{ref}{extra}")
				done = True
			elif ref in ENGINE or ref.startswith(("FieldObj_", "Field_")):
				self.stats["engine calls dropped"] += 1
				done = True
			elif ref in self.events_by_label:
				sc.add("call", self.events_by_label[ref])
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
		if tail:
			sc.add("return")

	def in_sections(self, label):
		n = self.asm.labels[label]
		return any(a <= n < b for a, b in self.sections)

	def branch(self, sc, st, ln, i, target_of, label_name):
		op, cc = ln.op, st["cc"]
		kind, ref = target_of(i, ln.args[0])
		if op == "bsr":
			if kind == "local":
				lab = self.current_lines[ref].label
				if lab and lab[0] not in "+-/":
					sc.add("call", self.fragment(lab, st["tree"]))
				else:
					self.note(sc, "call", f"bsr to an anonymous label at line {self.current_lines[ref].no}")
			else:
				self.call(sc, st, ln.args[0], i, target_of, label_name, tail=False)
			return
		cond = None
		if op != "bra":
			if cc and cc[0] in ("flag", "answer") and op in ("bne", "beq"):
				positive = (op == "bne") if cc[0] == "flag" else (op == "beq")
				cond = cc[1] if positive else f"not {cc[1]}"
			else:
				why = st["cc_text"] or "an earlier instruction"
				if cc and cc[0] == "item":
					why = f"whether the party has {cc[1]} (no item test in scripts)"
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
		self.chest_flags = set()
		self.needed = defaultdict(set)
		self.tree_of_map = {}
		if folder and (folder / "meta" / "extras.json").exists():
			self.extras = load_json(folder / "meta" / "extras.json")
			for area, extra in self.extras.items():
				self.by_map.setdefault(int(extra["map_id"].lstrip("$"), 16), area)
				data = load_json(folder / f"{area}.json")
				self.data[area] = data
				self.markers[area] = {tuple(c): m for m, c in data.get("markers", {}).items()}
				self.region[area] = data.get("region")
				self.chest_flags |= {c["flag"] for c in data.get("chests", []) if "flag" in c}
		trees = {e["rom"].lower(): int(e["label"].removeprefix("DialogueTree")) for e in load_json(handoff / "dialogue" / "catalogue.json")}
		for path in sorted((handoff / "maps").glob("map_*.json")):
			m = load_json(path)
			tree = trees.get(str(m.get("dialogue_tree", "")).lower())
			if tree:
				self.tree_of_map[m["id"]] = tree

	def marker_near(self, area, cell):
		marks = self.markers.get(area, {})
		if cell in marks:
			return marks[cell]
		for dx, dy in ((0, 1), (0, -1), (1, 0), (-1, 0)):
			if (cell[0] + dx, cell[1] + dy) in marks:
				return marks[(cell[0] + dx, cell[1] + dy)]
		return None

	def tree(self, area):
		extra = self.extras.get(area)
		return self.tree_of_map.get(int(extra["map_id"].lstrip("$"), 16)) if extra else None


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


def run_event_maps(dump_repo, rom, areas):
	"""Which maps poll which run-event: the map blob's list after the interaction areas (map_parse)."""
	if not rom:
		return {}
	sys.path.insert(0, str(dump_repo))
	try:
		from map_parse import parse_map  # noqa: PLC0415
		from ps4_paths import load_rom  # noqa: PLC0415
	except ImportError as err:
		fail(f"cannot import the dump's map_parse: {err}")
	data = load_rom(Path(rom))
	polls = defaultdict(list)
	for map_id, area in areas.by_map.items():
		try:
			pm = parse_map(data, map_id)
		except Exception:  # noqa: BLE001
			continue
		for rid in pm.run_event_poll_ids:
			polls[rid].append(area)
	return polls


# ---------------------------------------------------------------------------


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
	encounters = {e["id"] for e in load_json(args.core / "enemies.json")["encounters"]}
	areas = Areas(args.areas, handoff)
	names = Names(const, core_items, areas, encounters)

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
	for area, extra in areas.extras.items():
		for it in extra.get("interactions", []):
			if it["type"] == "event" and it["index"] < len(interaction_events):
				ev = handler_event(const.num(interaction_events[it["index"]]))
				if ev and areas.tree(area):
					start_trees[ev][areas.tree(area)] += 1
	polls = run_event_maps(args.dump, args.rom, areas)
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
					for area in polls.get(rid, []):
						if areas.tree(area):
							start_trees[ev][areas.tree(area)] += 1
							start_trees[events_by_label[lab]][areas.tree(area)] += 1

	tr = Translator(asm, names, messages, events_by_index, notes, stats)
	tr.events_by_label = events_by_label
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
			ambiguous.append(f"{name}: started from trees {dict(trees)}, messages read from tree {tree}")
		tr.current_lines = asm.lines[slice(*tr.body(lab))]
		comment = [f"{lab} (ps4.asm line {asm.lines[asm.labels[lab]].no})"]
		if tree:
			comment.append(f"dialogue tree {tree}")
		handler_scripts.append(tr.translate(lab, name, tree, name.startswith("cut."), comment))
		stats["handlers"] += 1
	while tr.queue:
		lab = tr.queue.pop(0)
		name, tree = tr.fragments[lab]
		tr.current_lines = asm.lines[slice(*tr.body(lab))]
		handler_scripts.append(tr.translate(lab, name, tree, False, [f"{lab}: code that handlers call or jump to (ps4.asm line {asm.lines[asm.labels[lab]].no})"]))
		stats["fragments"] += 1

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

	kept = [s for s in scripts if s.name not in empty or s.name.startswith(("msg.", "talk."))]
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

	flags = sorted(f for f in names.flags if f not in areas.chest_flags)
	actors = sorted(names.actors)
	fragment = {"events": paths, "flags": flags, "actors": actors, "audio": sorted(names.audio)}
	(args.out / "game_events.json").write_text(json.dumps(fragment, indent="\t") + "\n", encoding="utf-8")
	hook_out = {"hooks": {a: hs for a, hs in hooks.items() if hs}, "not_placed": unplaced,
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
		f"  event handlers (evt.*): {sum(1 for s in kept if s.name.startswith('evt.'))} of {len(set(event_ptrs))} in EventPtrs",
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
	]
	(args.out / "report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
	print("\n".join(report[:14]))
	if args.scratch:
		build_scratch(args, fragment, hook_out["hooks"])


def build_scratch(args, fragment, hooks):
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
		if args.scratch_hooks and hooks.get(area["id"]):
			area["hooks"] = area.get("hooks", []) + hooks[area["id"]]
		dest = args.scratch / rel
		if dest.exists():
			fail(f"{dest} exists in {args.game_data}; an area id collides")
		dest.write_text(json.dumps(area, indent="\t") + "\n", encoding="utf-8")
	config["areas"] += game_areas["areas"]
	config["start"].update(game_areas["start"])
	config["core_data"] = __import__("os").path.relpath(args.core.resolve(), args.scratch.resolve())
	config["languages"] = [lang for lang in config["languages"] if lang["code"] == "en"]
	lang = config["languages"][0]
	table = json.loads((args.scratch / lang["text"]).read_text(encoding="utf-8"))
	for key, value in load_json(args.text / "en.json")["text"].items():
		table["text"].setdefault(key, value)
	for key, value in (load_json(meta / "area_names.json") if (meta / "area_names.json").exists() else {}).items():
		table["text"].setdefault(key, value)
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
	config["actors"] = sorted(set(config["actors"]) | set(fragment["actors"]))
	config["presentation"]["audio"] = sorted(set(config["presentation"]["audio"]) | set(fragment["audio"]))
	(args.scratch / "game.json").write_text(json.dumps(config, indent="\t", ensure_ascii=False) + "\n", encoding="utf-8")
	print(f"wrote {args.scratch}: game/build/game_cli --check {args.scratch}")


if __name__ == "__main__":
	main()
