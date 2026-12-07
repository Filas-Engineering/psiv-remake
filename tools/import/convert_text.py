#!/usr/bin/env python3
"""Convert the Phantasy Star IV (USA) dialogue into the remake's text tables.

Usage:
	python3 -I tools/import/convert_text.py --dump DUMP/out/handoff [--out DIR]
		[--disasm PS4DISASM] [--retranslation dialogue_full.json]
		[--names names-usa.tsv] [--base-text game/data/text/en.json] [--force]

Reads the decompressed US dialogue trees of the dump and writes, to --out
(default source-material/import/text, which git ignores):

	en.strings      dialogue, party talk, Hunters' Guild job titles, speaker names and the yes/no answers
	en.json         the source-language text table
	ui.json         the sample's ui.* menu words the cartridge's windows name, and the shop and inn keepers'
	                lines (with --disasm; the keepers and job titles also need --rom)
	keymap.json     original tree and message index -> string keys and logic; the Talk table and guild jobs
	delivery/       the same text as a tools/text delivery, one file per tree
	delivery_ja/    the Japanese reference for it (with --retranslation)
	codes.json      the control code registry for tools/text import --codes
	portraits.txt   the portrait IDs, for tools/text --portraits
	glossary_shipped.csv   shipped system names, all kept (with --names)
	report.txt      counts and everything that was dropped or approximated

tools/import/TEXT.md documents the mapping. The output is game text and must
never be committed; the script refuses an output folder that git tracks.
"""
import argparse
import csv
import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

TREE_COUNT = 43
# GetDialogueByID takes the message index as a byte.
MAX_MESSAGES = 256
# Win_TalkDialogue loads these for the Talk command. Their portrait code has a
# second byte: the portrait position, 0 left, 1 center, 2 right.
TALK_TREES = {31, 32}
POSITIONS = {0: "left", 1: "center", 2: "right"}

# Bytes of arguments after each control code ($F2 is handled on its own).
CONTROL_ARGS = {0xF3: 0, 0xF4: 1, 0xF5: 2, 0xF6: 2, 0xF7: 0, 0xF9: 1, 0xFA: 2, 0xFC: 0, 0xFD: 0, 0xFE: 0}

# $F2 actions: (name, argument bytes). The argument is big-endian.
ACTIONS = {
	0x00: ("panel", 2),
	0x01: ("panel_hide", 0),
	0x02: ("panel_clear", 0),
	0x03: ("sound", 1),
	0x04: ("sound_alt", 1),
	0x06: ("palette", 0),
	0x07: ("zio_eyes_red", 0),
	0x08: ("music_pause", 0),
	0x09: ("music_resume", 0),
	0x0A: ("sabotage_alarm", 0),
	0x0B: ("set_flag", 1),
	0x0C: ("elsydeon_breaks", 0),
}
# Actions that are staging stay in the text as control tags at their place.
# set_flag is logic and goes to the keymap.
TAG_ACTIONS = {
	"panel": "panel",
	"panel_hide": "panel_hide",
	"panel_clear": "panel_clear",
	"sound": "sound",
	"sound_alt": "sound_alt",
	"palette": "palette",
	"zio_eyes_red": "fx",
	"music_pause": "music_pause",
	"music_resume": "music_resume",
	"sabotage_alarm": "fx",
	"elsydeon_breaks": "fx",
}

# RunText3 (Event_RunDialogue4, every message of Cutscene_Ending's tree) runs its $F2 actions inline and on no
# timer of its own: TextAction_LoadPanel's Panel_Create NemDecomp and DMAPlanes_VInt hold the next character for the
# panel's load (its tile count over convert_events.PANEL_TILES_PER_FRAME, and a frame), and TextAction_ElsydeonBroken
# runs two loops of $13 + 1 frames (Pal_IncreaseTone to white, loc_58666 back). The page's hold (loc_6AF5E) counts
# characters only, so these frames come on top. In those trees each such action is followed by a `{wait}` of its
# frames. Other trees' text (RunText, RunText2) keeps its pages on a press and is left as it is.
TIMED_ACTION_TREES = {42}
TIMED_ACTION_FRAMES = {"elsydeon_breaks": 2 * (0x13 + 1)}
# The same trees' page breaks and portraits, measured against the cartridge (the ending's eleven pages): loc_6AF5E's
# clear (FillTextBackground, TextBufferToPlane) leaves 3 frames between the cleared page and the next one's first
# character, which shows as the reveal starts (convert_ui.py's `reveal_start`); a portrait (loc_6ADE0: the old portrait
# window destroyed, a frame, the new art's NemDecomp and its window) 3 to 5 more.
TIMED_PAGE_FRAMES = 3
TIMED_PORTRAIT_FRAMES = 3
# And each run's start: Event_RunDialogue4's Window_Create grows the box over 8 frames before RunText3 clears it and
# draws, 11 frames before the first character beside the actions' own (the ending's three messages).
TIMED_OPEN_FRAMES = 11

CODES = {
	"br": {"arg": "none", "shows": "newline", "reflow": True},
	"fx": {"arg": "id", "shows": "", "reflow": False},
	"music_pause": {"arg": "none", "shows": "", "reflow": False},
	"music_resume": {"arg": "none", "shows": "", "reflow": False},
	"page": {"arg": "none", "shows": "page", "reflow": False},
	"palette": {"arg": "none", "shows": "", "reflow": False},
	"panel": {"arg": "int", "shows": "", "reflow": False},
	"panel_clear": {"arg": "none", "shows": "", "reflow": False},
	"panel_hide": {"arg": "int", "shows": "", "reflow": False},
	"picture": {"arg": "id", "shows": "", "reflow": False},
	"pictures_clear": {"arg": "none", "shows": "", "reflow": False},
	"portrait": {"arg": "id", "shows": "", "reflow": False},
	"portrait_off": {"arg": "none", "shows": "", "reflow": False},
	"sound": {"arg": "int", "shows": "", "reflow": False},
	"sound_alt": {"arg": "int", "shows": "", "reflow": False},
	"wait": {"arg": "int", "shows": "", "reflow": False},
}

# The original shows a portrait and no name. These display names are the
# remake's, spelled as the US script and name tables spell them.
SPEAKER_NAMES = {
	"alys": "Alys",
	"alys_wounded": "Alys",
	"baker": "Baker",
	"chaz": "Chaz",
	"d_elm_lars": "D-Elm-Lars",
	"demi": "Demi",
	"dorin": "Dorin",
	"dying_boy": "Boy",
	"esper": "Esper",
	"esper_chief": "Esper Chief",
	"fortune_teller": "Fortune Teller",
	"gryz": "Gryz",
	"gumbious_bishop": "Bishop",
	"gumbious_priest": "Priest",
	"gyuna": "Gyuna",
	"hahn": "Hahn",
	"holt": "Holt",
	"hunters_guild_receptionist": "Receptionist",
	"juza": "Juza",
	"kyra": "Kyra",
	"lashiec": "Lashiec",
	"missing_student": "Student",
	"pana": "Pana",
	"principal": "Principal",
	"raja": "Raja",
	"re_faze": "Re-Faze",
	"rika": "Rika",
	"rune": "Rune",
	"saya": "Saya",
	"sekreas": "Sekreas",
	"seth": "Seth",
	"tallas": "Tallas",
	"wren": "Wren",
	"xe_a_thoul": "Xe-A-Thoul",
	"zio": "Zio",
}
PORTRAIT_ID_FIXES = {"hnt_guild_receptionist": "hunters_guild_receptionist"}

# names-usa.tsv tables (tools/extract_names.py) and the glossary category of
# each run of names in them. Table 6 ends with place names, table 8 starts
# with them, and table 1 starts with the class names.
NAME_TABLES = {
	"1": [(8, None, "enemy")],
	"2": [(0, None, "enemy")],
	"3": [(0, None, "skill")],
	"6": [(0, 37, "skill"), (37, None, "location")],
	"7": [(0, None, "location")],
	"8": [(0, 6, "location"), (6, None, "item")],
}


def panel_load_frames(rom_path):
	"""convert_events.panel_load_frames: the frames Panel_Create spends on each panel's art, by panel number."""
	sys.path.insert(0, str(Path(__file__).resolve().parent))
	from convert_events import panel_load_frames as frames  # noqa: PLC0415
	return frames(rom_path)


def fail(message):
	sys.exit(f"convert_text: {message}")


def load_json(path):
	try:
		return json.loads(Path(path).read_text(encoding="utf-8"))
	except (OSError, ValueError) as err:
		fail(f"cannot read {path}: {err}")


def snake(name):
	name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", name)
	return name.lower()


def tree_label(n):
	return f"t{n:02d}"


def msg_ref(n, index):
	return f"{tree_label(n)}:{index:03d}"


def load_charset(dump):
	raw = load_json(dump / "charset.json")["by_code"]
	charset = {}
	for code, ch in raw.items():
		# charset.asm writes three glyphs in Latin-1 that the dump could not
		# read. None of them is used by the US dialogue; a use stops the run.
		if ch != "�":
			charset[int(code.lstrip("$"), 16)] = ch
	return charset


def load_portraits(dump):
	ids = {}
	for row in load_json(dump / "assets_manifest.json")["portraits"]:
		label = row["label"]
		m = re.fullmatch(r"ArtNem_(\w+?)DialPortrait(\d*)", label)
		if not m:
			continue
		pid = snake(m.group(1)) + (f"_{m.group(2)}" if m.group(2) else "")
		ids[row["index"]] = PORTRAIT_ID_FIXES.get(pid, pid)
	return ids


def portrait_expression(portraits, index):
	"""A numbered portrait of a speaker who has an unnumbered one (ArtNem_XeAThoulDialPortrait2) is that
	speaker's expression: (speaker id, expression or None)."""
	pid = portraits.get(index)
	m = re.fullmatch(r"(\w+)_(\d+)", pid or "")
	if m and m.group(1) in portraits.values():
		return m.group(1), m.group(2)
	return pid, None


def read_trees(dump):
	folder = dump / "dialogue" / "decompressed"
	trees = {}
	for n in range(1, TREE_COUNT + 1):
		path = folder / f"DialogueTree{n}.bin"
		try:
			data = path.read_bytes()
		except OSError as err:
			fail(f"cannot read {path}: {err}")
		# GetDialogueByID counts $FF bytes from the start of the tree, so the
		# message index is the number of $FF before it. After the last $FF
		# there is at most zero padding; anything else is kept as a message.
		messages = data.split(b"\xff")
		if not messages[-1].strip(b"\x00"):
			messages.pop()
		if len(messages) > MAX_MESSAGES:
			fail(f"tree {n} has {len(messages)} messages, more than a byte can index")
		trees[n] = messages
	return trees


def tokenize(raw, talk, charset, where, problems):
	"""Bytes of one message -> [(kind, value)]; kind 'text' or a control name."""
	out = []
	i = 0
	text = []

	def flush():
		if text:
			out.append(("text", "".join(text)))
			text.clear()

	while i < len(raw):
		b = raw[i]
		if b < 0xF2:
			ch = charset.get(b)
			if ch is None:
				problems.append(f"{where}: glyph ${b:02X} has no character")
				ch = "?"
			text.append(ch)
			i += 1
			continue
		flush()
		if b == 0xF2:
			if i + 1 >= len(raw):
				problems.append(f"{where}: $F2 without an action")
				break
			action = raw[i + 1]
			if action not in ACTIONS:
				problems.append(f"{where}: unknown $F2 action ${action:02X}")
				i += 2
				continue
			name, size = ACTIONS[action]
			arg = int.from_bytes(raw[i + 2:i + 2 + size], "big") if size else None
			out.append(("action", (name, arg)))
			i += 2 + size
			continue
		size = CONTROL_ARGS.get(b)
		if size is None:
			problems.append(f"{where}: unknown control ${b:02X}")
			i += 1
			continue
		if b == 0xF4 and talk:
			size = 2
		args = raw[i + 1:i + 1 + size]
		if len(args) < size:
			problems.append(f"{where}: control ${b:02X} is cut off by the end of the message")
		out.append((f"${b:02X}", tuple(args)))
		i += 1 + size
	flush()
	return out


def visible(text):
	return re.sub(r"\{[a-z_]+(?::[^{}]*)?\}", "", text).strip() != ""


class Segment:
	def __init__(self, speaker):
		self.parts = []
		self.speaker = speaker
		self.speaker_set = False
		self.position = None

	@property
	def text(self):
		return "".join(self.parts)

	def add(self, part):
		self.parts.append(part)


# The panels a cutscene has drawn (Panel_Create) when a part of its message starts, by (tree, message, part): the
# message's `{panel_hide}`s past its own panels take these away, the last first. Cutscene_PsycoWand (86, 87 before
# t06:046's second part), Cutscene_MeetingRika (51, 52 before t34:001's second part), Cutscene_DarkForce1Defeated
# (146, 147 before t35:008).
CODE_PANELS_UP = {(6, 46, 2): [86, 87], (34, 1, 2): [51, 52], (35, 8, 1): [146, 147]}


def build_segments(tokens, n, index, talk, portraits, flag_names, stats, panel_frames=None):
	"""Split one message into displayable segments and the logic around them.

	Returns (segments, ops). Each op is a dict; {"op": "say", "segment": k}
	marks where segment k is shown. panel_frames (panel number: frames its load holds the text) times the $F2
	actions of TIMED_ACTION_TREES.
	"""
	timed = n in TIMED_ACTION_TREES
	segments = []
	ops = []
	speaker = None
	pending = []
	cur = Segment(speaker)
	if timed:
		cur.add(f"{{wait:{TIMED_OPEN_FRAMES}}}")
	# The panels up: `{panel_hide}` takes the last one away (Panel_Destroy), so it names it.
	part = 1
	panels = list(CODE_PANELS_UP.get((n, index, part), []))

	def target(rel):
		if rel == 0:
			return "self"
		t = index + rel
		return msg_ref(n, t)

	def close(reason):
		nonlocal cur, pending
		text = cur.text
		if visible(text):
			segments.append(cur)
			ops.append({"op": "say", "segment": len(segments)})
		else:
			pending = cur.parts[:]
			if pending:
				stats["tag_only_runs"] += 1
		cur = Segment(speaker)
		if pending and reason != "end":
			cur.parts.extend(pending)
			pending = []

	for kind, value in tokens:
		if kind == "text":
			# A segment's speaker is the portrait shown when its text starts.
			if not visible(cur.text) and not cur.speaker_set:
				cur.speaker = speaker
			cur.add(value)
		elif kind == "action":
			name, arg = value
			if name == "set_flag":
				ops.append({"op": "set_flag", "flag": arg, "flag_name": flag_names.get(arg)})
			else:
				tag = TAG_ACTIONS[name]
				if tag == "panel":
					panels.append(arg)
				elif tag == "panel_clear":
					panels = []
				elif tag == "panel_hide" and panels:
					arg = panels.pop()
				elif tag == "panel_hide":
					stats["panel_hide with no panel of the message up"] += 1
				if tag == "fx":
					cur.add(f"{{fx:{name}}}")
				elif arg is None:
					cur.add(f"{{{tag}}}")
				else:
					cur.add(f"{{{tag}:{arg}}}")
				stats[f"tag {tag}"] += 1
				frames = 0
				if timed:
					frames = panel_frames[arg] + 1 if name == "panel" and (panel_frames or {}).get(arg) else TIMED_ACTION_FRAMES.get(name, 0)
				if frames:
					cur.add(f"{{wait:{frames}}}")
					stats["text actions timed"] += 1
		elif kind == "$FC":
			cur.add("{br}")
		elif kind == "$FD":
			cur.add("{page}")
			if timed:
				cur.add(f"{{wait:{TIMED_PAGE_FRAMES}}}")
		elif kind == "$F9":
			cur.add(f"{{wait:{value[0] if value else 0}}}")
		elif kind == "$F4":
			p = value[0] if value else 0
			if talk:
				# Each portrait starts a new speaker line of the Talk command.
				close("speaker")
				pending = []
				speaker = portrait_expression(portraits, p)[0] if p else None
				cur = Segment(speaker)
				cur.speaker_set = True
				cur.position = POSITIONS.get(value[1] if len(value) > 1 else None)
				continue
			if p == 0:
				cur.add("{portrait_off}")
				speaker = None
			else:
				pid, expression = portrait_expression(portraits, p)
				if pid is None:
					stats["unknown portrait"] += 1
					pid = f"portrait_{p}"
				cur.add(f"{{portrait:{pid}:{expression}}}" if expression else f"{{portrait:{pid}}}")
				if timed:
					cur.add(f"{{wait:{TIMED_PORTRAIT_FRAMES}}}")
				speaker = pid
		elif kind == "$F3":
			ops.append({"op": "keep_facing"})
		elif kind == "$F6":
			ev = int.from_bytes(bytes(value), "big") if value else None
			ops.append({"op": "event", "event": ev})
			if visible(cur.text):
				stats["event after text"] += 1
		elif kind == "$FA":
			flag, rel = (value + (0, 0))[:2]
			if not visible(cur.text) and not segments:
				ops.append({"op": "if_flag_goto", "flag": flag, "flag_name": flag_names.get(flag), "goto": target(rel)})
			else:
				close("branch")
				ops.append({"op": "if_flag_goto", "flag": flag, "flag_name": flag_names.get(flag), "goto": target(rel), "else": "continue"})
		elif kind == "$F5":
			yes, no = (value + (0, 0))[:2]
			close("ask")
			ops.append({"op": "ask", "yes": "continue" if yes == 0 else target(yes), "no": "continue" if no == 0 else target(no)})
		elif kind in ("$F7", "$FE"):
			close("close")
			ops.append({"op": "close_window"})
			speaker = None
			cur.speaker = None
			if timed:
				cur.add(f"{{wait:{TIMED_OPEN_FRAMES}}}")
			part += 1
			panels = list(CODE_PANELS_UP.get((n, index, part), panels))
	close("end")
	# a run's opening hold with no run after it
	pending = [x for x in pending if not (timed and x == f"{{wait:{TIMED_OPEN_FRAMES}}}")]
	if pending:
		ops.append({"op": "tags", "tags": "".join(pending)})
	return segments, ops


def tidy(text, stats, notes=None, key=None):
	"""Strip what a string table cannot hold at the ends of a segment."""
	before = text
	while True:
		stripped = re.sub(r"(\{page\}|\{br\}|\s)+\Z", "", text)
		stripped = re.sub(r"\A(\{page\}|\{br\}|\s)+", "", stripped)
		if stripped == text:
			break
		text = stripped
	if text != before:
		dropped = before.replace(text, "", 1)
		for code in ("page", "br"):
			stats[f"edge {code} dropped"] += dropped.count("{" + code + "}")
		if re.search(r"\s", re.sub(r"\{[a-z_]+\}", "", dropped)):
			stats["edge spaces dropped"] += 1
			if notes is not None:
				notes.append(f"{key}: dropped spaces at the start or end: {before!r}")
	return text


def codes_in(text):
	return [m.group(1) for m in re.finditer(r"\{([a-z_]+(?::[^{}]*)?)\}", text)]


def load_flag_names(disasm):
	names = {}
	if not disasm:
		return names
	path = disasm / "ps4.constants.asm"
	try:
		src = path.read_text(encoding="latin-1")
	except OSError as err:
		fail(f"cannot read {path}: {err}")
	for m in re.finditer(r"^(EventFlag_\w+)\s*=\s*(\$[0-9A-Fa-f]+|\d+)", src, re.M):
		value = m.group(2)
		names.setdefault(int(value[1:], 16) if value.startswith("$") else int(value), m.group(1))
	return names


def load_talk_gates(disasm, flag_names):
	"""TalkOption_DialogueIDs: the first set flag picks the Talk message."""
	if not disasm:
		return []
	src = (disasm / "ps4.asm").read_text(encoding="latin-1")
	m = re.search(r"^TalkOption_DialogueIDs:\n((?:\s*dc\.b.*\n)+)", src, re.M)
	if not m:
		return []
	by_name = {v: k for k, v in flag_names.items()}
	gates = []
	for flag, talk_id in re.findall(r"dc\.b\s+(EventFlag_\w+),\s*\$([0-9A-Fa-f]+)", m.group(1)):
		talk_id = int(talk_id, 16)
		gates.append({"flag": by_name.get(flag), "flag_name": flag, "talk_id": talk_id, "message": msg_ref(31 if talk_id < 0x1A else 32, talk_id)})
	return gates


def load_talk_area(disasm):
	"""Win_TalkDialogue's one map of its own: there, until a flag is set, a fixed message beats the table."""
	if not disasm:
		return None
	src = (disasm / "ps4.asm").read_text(encoding="latin-1")
	m = re.search(r"^Win_TalkDialogue:\n(.*?)^loc_\w+:\n\s*move\.l\s+d0, -\(sp\)", src, re.M | re.S)
	if not m:
		return None
	body = m.group(1)
	place = re.search(r"cmpi\.w\s+#MapID_(\w+), \(Field_Map_Index\)", body)
	flag = re.search(r"move\.b\s+#(EventFlag_\w+), d0", body)
	talk = re.search(r"move\.b\s+#\$([0-9A-Fa-f]+), d0", body)
	if not (place and flag and talk):
		return None
	talk_id = int(talk.group(1), 16)
	return {"map": place.group(1), "until": flag.group(1), "talk_id": talk_id,
		"message": msg_ref(31 if talk_id < 0x1A else 32, talk_id)}


def map_refs(dump, trees):
	"""Map objects and interaction areas that name a message of their tree."""
	by_rom = {}
	for row in load_json(dump / "dialogue" / "catalogue.json"):
		m = re.fullmatch(r"DialogueTree(\d+)", row["label"])
		if m:
			by_rom[int(row["rom"].lstrip("$"), 16)] = int(m.group(1))
	refs = defaultdict(list)
	maps_used = Counter()
	skipped = 0
	for path in sorted((dump / "maps").glob("map_*.json")):
		data = load_json(path)
		rom = data.get("dialogue_tree")
		n = by_rom.get(int(rom.lstrip("$"), 16)) if rom else None
		if n is None:
			skipped += 1
			continue
		map_id = path.stem
		maps_used[n] += 1
		count = len(trees[n])
		for obj in data.get("objects", []):
			if obj.get("sub_id", 0) == 0 and obj.get("type_id", 0) < 0x40:
				continue
			if obj["sub_id"] < count:
				refs[(n, obj["sub_id"])].append({"map": map_id, "kind": "object", "object_type": obj["type_id"], "at": [obj["x_tile"], obj["y_tile"]]})
		for area in data.get("interactions", []):
			if area["interaction_index"] < count:
				refs[(n, area["interaction_index"])].append({"map": map_id, "kind": "interaction", "interaction_type": area["interaction_type"], "at": [area["x_tile"], area["y_tile"]]})
	return refs, maps_used, skipped


# --- Japanese reference ---------------------------------------------------

def asm_messages(path):
	"""dc.b lines of a dialogue asm file -> list of messages, each [(kind, v)]."""
	src = path.read_text(encoding="latin-1")
	msgs = [[]]
	for line in src.splitlines():
		s = line.strip()
		if not s.startswith("dc.b"):
			continue
		for m in re.finditer(r'"((?:[^"]|"")*)"|\$([0-9A-Fa-f]+)|(\d+)', s[4:]):
			if m.group(1) is not None:
				msgs[-1].append(("s", m.group(1).replace('""', '"')))
				continue
			v = int(m.group(2), 16) if m.group(2) else int(m.group(3))
			if v == 0xFF:
				msgs.append([])
			else:
				msgs[-1].append(("b", v))
	# After the last $FF: nothing, or the padding byte, which is a space.
	if all(k == "s" and not v.strip() or k == "b" and v == 0 for k, v in msgs[-1]):
		msgs.pop()
	return msgs


def norm_words(s):
	return re.sub(r"\s+", " ", s).strip()


def jp_tokens(jp, talk):
	"""The retranslation's decoded Japanese -> the token form of tokenize()."""
	out = []
	pos = 0
	strip_next = False
	for m in re.finditer(r"\{BR\}|\{ctl\.([0-9A-F]{2})(?::([0-9A-F]*))?\}", jp):
		text = jp[pos:m.start()]
		if strip_next and text:
			# The Talk trees' portrait position byte, decoded as a glyph.
			text = text[1:]
			strip_next = False
		if text:
			out.append(("text", text))
		pos = m.end()
		if m.group(0) == "{BR}":
			out.append(("$FC", ()))
			continue
		code = int(m.group(1), 16)
		args = tuple(bytes.fromhex(m.group(2) or ""))
		if code == 0xF2:
			action = args[0] if args else None
			if action in ACTIONS:
				name, size = ACTIONS[action]
				arg = int.from_bytes(bytes(args[1:1 + size]), "big") if size else None
				out.append(("action", (name, arg)))
			continue
		if code == 0xF4 and talk:
			args = args + (0,)
			strip_next = True
		out.append((f"${code:02X}", args))
	text = jp[pos:]
	if strip_next and text:
		text = text[1:]
	if text:
		out.append(("text", text))
	return out


def align_japanese(trees, disasm, retranslation, problems):
	"""US tree and index -> retranslation entry.

	The retranslation project's dialogue asm keeps the US message layout with
	its own English, and its dialogue_full.json pairs that English with the
	Japanese. Matching the English text finds the Japanese message.
	"""
	entries = load_json(retranslation)["entries"]

	def stream_of(e):
		return e.get("stream", f"region{e.get('region')}")

	def index_of(e):
		m = re.search(r"#(\d+)\Z", e["id"])
		return int(m.group(1)) if m else None

	def norm_en(s):
		return norm_words(re.sub(r"\{[^}]*\}", " ", s))

	by_text = defaultdict(list)
	by_pos = {}
	for e in entries:
		if e.get("tail"):
			continue
		by_pos[(stream_of(e), index_of(e))] = e
		if e.get("en"):
			by_text[norm_en(e["en"])].append(e)
	result = {}
	counts = Counter()
	for n, messages in trees.items():
		path = disasm / "script" / f"dialogue {n}.asm"
		if not path.exists():
			continue
		asm = asm_messages(path)
		if len(asm) != len(messages):
			problems.append(f"Japanese: retranslation asm tree {n} has {len(asm)} messages, the US tree {len(messages)}; aligned by text only")
		keys = [norm_words(" ".join(v for k, v in m if k == "s")) for m in asm]
		votes = Counter()
		for i, key in enumerate(keys):
			for e in by_text.get(key, []) if key else []:
				if index_of(e) == i:
					votes[stream_of(e)] += 1
		stream = votes.most_common(1)[0][0] if votes else None
		for i in range(len(messages)):
			key = keys[i] if i < len(keys) else ""
			if not key:
				continue
			e = by_pos.get((stream, i)) if stream is not None else None
			if e is not None and norm_en(e.get("en", "")) == key:
				result[(n, i)] = e
				counts["by position"] += 1
				continue
			cands = by_text.get(key, [])
			if len({c["jp"] for c in cands}) == 1:
				result[(n, i)] = cands[0]
				counts["by text"] += 1
			else:
				counts["ambiguous" if cands else "unmatched"] += 1
	return result, counts


# --- outputs --------------------------------------------------------------

def strings_value(text):
	value = text.replace("\\", "\\\\").replace("{br}", "\\n")
	if "\n" in value or value != value.strip():
		raise ValueError(f"cannot write {text!r} as a string table value")
	return value


def check_out_dir(out, force):
	try:
		inside = out.resolve().relative_to(REPO)
	except ValueError:
		inside = None
	if inside is not None:
		probe = out.resolve() / "probe.json"
		res = subprocess.run(["git", "-C", str(REPO), "check-ignore", "-q", str(probe)], capture_output=True)
		if res.returncode != 0:
			fail(f"{out} is inside the checkout and not ignored by git; game text must never be committed")
	if out.exists() and any(out.iterdir()) and not force:
		fail(f"{out} is not empty; pass --force to overwrite")
	out.mkdir(parents=True, exist_ok=True)


def glossary_rows(names_path, problems):
	rows = []
	seen = {}
	with open(names_path, encoding="utf-8", newline="") as fh:
		reader = csv.DictReader(fh, delimiter="\t")
		tables = defaultdict(list)
		for row in reader:
			tables[row["table"]].append(row["name"].strip())
	for table, runs in NAME_TABLES.items():
		names = tables.get(table, [])
		for start, end, category in runs:
			for name in names[start:end]:
				if not name or name == "NOTHING":
					continue
				key = name.lower()
				if key in seen:
					continue
				slug = re.sub(r"[^a-z0-9]+", "_", key).strip("_")
				gid = f"{category}.{slug}"
				if gid in {r["id"] for r in rows}:
					gid = f"{gid}_{table}"
				seen[key] = gid
				rows.append({"id": gid, "category": category, "shipped": name, "restored": name, "reason": "", "pronunciation": "", "signoff": ""})
	return rows


# The window words of the English cartridge the sample's ui.* keys stand for: (label, string index, template).
# The strings are read from the cartridge at the label's address (LABEL_ROM), as the runs of window characters the
# disassembly's quoted strings are; a leading cursor cell ($67) and padding are dropped.
UI_WORDS = {
	"ui.menu.tab.items": ("WinTiles_ItemString", 0, "{}"),
	"ui.menu.tab.equip": ("loc_2AA0B2", 0, "{}"),
	"ui.menu.tab.status": ("loc_2AA3B4", 0, "{}"),
	"ui.menu.tab.order": ("WinTiles_OrderString", 0, "{}"),
	"ui.menu.tab.macros": ("WinTiles_MACROString", 0, "{}"),
	"ui.confirm.yes": ("loc_2AA126", 0, "{}"),
	"ui.confirm.no": ("loc_2AA126", 1, "{}"),
	"ui.inn.rest": ("loc_2AA126", 0, "{}"),
	"ui.inn.leave": ("loc_2AA126", 1, "{}"),
	"ui.title.continue": ("WinTiles_ContStartEraseString", 0, "{}"),
	"ui.title.new_game": ("WinTiles_ContStartEraseString", 1, "{}"),
	"ui.title.erase": ("WinTiles_ContStartEraseString", 2, "{}"),
	# CONTINUE's slot block (loc_43B18): an empty one, and the hero's level's label (Chaz's, whoever leads).
	"ui.saves.no_data": ("loc_2A9F0E", 0, "{}"),
	"ui.saves.hero_level": ("loc_2A9F04", 0, "{}"),
	# A chest's find (the item's name first; the original holds one a slot) and a chest opened again.
	"game.chest_empty": ("loc_2AA70A", 0, "{}"),
	"game.found": ("loc_2AA73A", 0, "{{1}} {}"),
	# The system menu's save: its question and its outcome (the slot's number first).
	"ui.system.save_question": ("loc_2AA4C8", 0, "{}"),
	"ui.system.saved": ("loc_2AA50C", 0, "{{0}}{}"),
	# The party window's status words (loc_583BE), by the status ids the battle import gives.
	"ui.party.status.dead": ("DyingString", 0, "{}"),
	"ui.party.status.paralysis": ("ParalyzedString", 0, "{}"),
	"ui.party.status.poison": ("PoisonedString", 0, "{}"),
	# MenuOptions_Item's message on an empty bag.
	"ui.items.none": ("loc_2AA0E6", 0, "{}"),
	# The field menu's item actions (Menu.$2F: USE, LOOK, DSCD).
	"ui.items.action.use": ("WinTiles_ItemAction", 0, "{}"),
	"ui.items.action.look": ("WinTiles_ItemAction", 1, "{}"),
	"ui.items.action.discard": ("WinTiles_ItemAction", 2, "{}"),
	"ui.menu.tab.techniques": ("WinTiles_MainOptions", 1, "{}"),
	"ui.menu.tab.skills": ("WinTiles_MainOptions", 2, "{}"),
	"ui.menu.tab.state": ("WinTiles_MainOptions", 4, "{}"),
	"ui.menu.tab.party_talk": ("WinTiles_MainOptions", 5, "{}"),
	# With one member TALK reads MUMBL, in the menu and over the talk (WinTiles_MainOptionsAlone, WinTiles_MumblString).
	"ui.menu.tab.party_talk.alone": ("WinTiles_MainOptionsAlone", 5, "{}"),
	# The captions lists print on their bottom frame row: a member list's WHO? and WHOSE?, a target's TO?.
	"ui.menu.caption.who": ("loc_2AA83A", 0, "{}"),
	"ui.menu.caption.whose": ("loc_2AA42E", 0, "{}"),
	"ui.menu.caption.to": ("loc_2AA846", 0, "{}"),
	# The system menu's MESSAGE and BTL SPD rows (its SAVE is ui.menu.tab.save) and the SYS caption under them.
	"ui.system.row.text_speed": ("SystemTileData", 1, "{}"),
	"ui.system.row.battle_speed": ("SystemTileData", 2, "{}"),
	"ui.menu.caption.system": ("SYSTileData", 0, "{}"),
	# The system menu's BUTTONS row, and the questions over its speed selectors (Win_MessageSpeed, Win_BattleSpeed).
	"ui.system.row.controls": ("SystemTileData", 3, "{}"),
	"ui.options.battle_speed_prompt": ("loc_2AA574", 0, "{}"),
	"ui.options.text_speed_prompt": ("loc_2AA55E", 0, "{}"),
	"ui.common.money": ("WinTiles_Meseta", 0, "{{0}} {}"),
	"ui.status.exp": ("loc_2AA422", 0, "{} {{0}}"),
	"ui.stat.strength": ("loc_2AA3E6", 0, "{}"),
	"ui.stat.mental": ("loc_2AA3E6", 1, "{}"),
	"ui.stat.agility": ("loc_2AA3E6", 2, "{}"),
	"ui.stat.dexterity": ("loc_2AA3E6", 3, "{}"),
	"ui.stat.attack": ("loc_2AA3E6", 4, "{}"),
	"ui.stat.defense": ("loc_2AA3E6", 5, "{}"),
	"ui.battle.command.item": ("WinTiles_MainOptions", 0, "{}"),
	"ui.battle.command.technique": ("WinTiles_MainOptions", 1, "{}"),
	"ui.battle.command.skill": ("WinTiles_MainOptions", 2, "{}"),
	"ui.battle.command.attack": ("loc_27E756", 0, "{}"),
}


# Battle words read from the cartridge itself at the address their loc_ label names (the retranslation's
# disassembly rewrote some of them outside any option): (ROM address, string index, template). The strings are
# $FF-ended runs of window codes.
ROM_WORDS = {
	"ui.battle.command.macro": (0x27E6E8, 1, "{}"),
	"ui.battle.command.escape": (0x27E6E8, 2, "{}"),
	"ui.battle.defending": (0x27E70E, 0, "{}"),
	# The defend command is an icon in the original; its word is the one the battle prints while a member defends.
	"ui.battle.command.defend": (0x27E70E, 0, "{}"),
	"ui.battle.result.money": (0x27E5C8, 0, "{{0}}{}"),
	# The main options each round opens on (Battle_OpenMainOptions): COMD, MACR, RUN.
	"ui.battle.top.fight": (0x27E6E8, 0, "{}"),
	"ui.battle.top.macro": (0x27E6E8, 1, "{}"),
	"ui.battle.top.run": (0x27E6E8, 2, "{}"),
	# A vehicle battle's main options (ATTAC, OPTIN, RUN): OPTIN opens the vehicle's weapons.
	"ui.battle.command.options": (0x27E75E, 1, "{}"),
	"ui.battle.vehicle.attack": (0x27E75E, 0, "{}"),
	# A lost battle's message after the member who fell last (Battle_DefeatedMsg).
	"ui.battle.result.defeat": (0x27E732, 0, "{{0}}{}"),
	# A successful run's message after the first member standing (Battle_OpenRunMessage, loc_467A).
	"ui.battle.result.escaped": (0x27E716, 0, "{{0}}{}"),
}
# The level-up pages' lines (BattleResults_LevelUp, loc_4156's table, loc_42C8): the name before " LV increased!", the
# stat's gain in the string's run of blanks, the ability's name after "Technique " or "Skill ".
LEVEL_WORDS = {"ui.battle.result.level_step": 0x27E7EE, "ui.battle.result.stat_up.strength": 0x27E7FE, "ui.battle.result.stat_up.mental": 0x27E810,
	"ui.battle.result.stat_up.agility": 0x27E820, "ui.battle.result.stat_up.dexterity": 0x27E830, "ui.battle.result.stat_up.max_hp": 0x27E842,
	"ui.battle.result.stat_up.max_tp": 0x27E852, "ui.battle.result.learned_technique": 0x27E862, "ui.battle.result.learned_skill": 0x27E86E,
	"ui.battle.result.learned_end": 0x27E876}
# Two strings that print around a number: "Each got" n " EXP" (loc_27E5BA, loc_27E5C3).
ROM_PAIRS = {"ui.battle.result.experience": (0x27E5BA, 0x27E5C3)}
# The shop's BUY/SELL window draws "buy" and "sell" from its tile map, not from a string; the title's start screen
# draws PRESS START BUTTON from its art (loc_4295C, tiles from $D8).
TILE_WORDS = {"ui.shop.buy": "buy", "ui.shop.sell": "sell", "ui.title.press_start": "PRESS START BUTTON"}
WINDOW_CODES = {0x00: " ", 0x31: "-", 0x32: "!", 0x33: "?", 0x34: ":", 0x53: ".", 0x54: "'", 0x55: ","}
WINDOW_CODES.update({0x01 + i: chr(ord("A") + i) for i in range(26)})
WINDOW_CODES.update({0x39 + i: chr(ord("a") + i) for i in range(26)})
WINDOW_CODES.update({0x1B + i: str(i) for i in range(10)})


def rom_strings(rom, address, count):
	"""count $FF-ended window strings from address; a leading cursor cell ($67) is dropped."""
	out, cur, pos = [], [], address
	while len(out) < count:
		b = rom[pos]
		pos += 1
		if b == 0xFF:
			out.append("".join(cur))
			cur = []
		elif b != 0x67:
			cur.append(WINDOW_CODES.get(b, ""))
	return out


# The named labels' addresses in the USA cartridge (the USA disassembly, revision 1, as original-ui.json cites them); a
# loc_ label names its own. The words come from the cartridge's bytes whatever disassembly --disasm names (the
# retranslation's rewrites some of them).
LABEL_ROM = {"DyingString": 0x2AA01C, "ParalyzedString": 0x2AA022, "PoisonedString": 0x2AA028, "SYSTileData": 0x2AA4B2, "SystemTileData": 0x2AA48A, "WinTiles_ContStartEraseString": 0x2A9EE0,
	"WinTiles_ItemAction": 0x2AA0D6, "WinTiles_ItemString": 0x2AA0C8, "WinTiles_MACROString": 0x2AA2DE,
	"WinTiles_MainOptions": 0x2A9F7E, "WinTiles_MainOptionsAlone": 0x2A9FBA, "WinTiles_Meseta": 0x2A9FF6, "WinTiles_OrderString": 0x2AA436}
# TitleText: the title's intro lines (Title_FadingTextData's eight), $FF-ended, in the dialogue charset (RunText2).
TITLE_TEXT, TITLE_LINES = 0x2AAB9C, 8


def rom_label_strings(rom, label):
	"""The label's texts in the cartridge, to its first end ($FE a window's, $FF a message's): runs of window
	characters, any other byte (the cursor cell, $FB and $FC a line, the HP and TP letters) between them."""
	address = LABEL_ROM.get(label) or int(label[4:], 16)
	out, cur, pos = [], [], address
	while True:
		b = rom[pos]
		pos += 1
		ch = WINDOW_CODES.get(b)
		if ch is not None:
			cur.append(ch)
			continue
		if cur:
			out.append("".join(cur))
			cur = []
		if b in (0xFE, 0xFF):
			return out


PROFESSION_NAMES, PROFESSION_COUNT = 0x2A8DD8, 8
# The window's HP and TP letters: two tiles each, H or T then P.
LETTER_CODES = {0x78: "H", 0x7A: "T", 0x79: "P"}
# A field use's outcome after its "is used!" (HealingTextPtrs, loc_5BDA2): one member raised, one brought to its
# maximum, all of them, the dying stood up; game.json field_use_summary picks among them.
FIELD_USE_TEXT = {"game.field_use.healed": 0x2AA8E2, "game.field_use.healed_full": 0x2AA8F6, "game.field_use.healed_all": 0x2AA93E,
	"game.field_use.revived": 0x2AA982,
	# An all-allies heal with Demi or Wren in the party (loc_5BD18 sets $E286 bit 1: WinTiles_HumanHPIncreasedStr), and
	# an antidote's or a paralysis cure's line (HealingTextPtrs by the item).
	"game.field_use.healed_all.living": 0x2AA926, "game.field_use.cured.poison": 0x2AA956, "game.field_use.cured.paralysis": 0x2AA96C}
# A consumable spent to no effect (loc_5BDA2): WinTiles_NoEffectString, and on Demi or Wren (ItemUsed_NoEffectAndroids)
# or a Repair Kit on a human (ItemUsed_RepairKitNoEffect) the kind's line, each after "<name> is used!".
NO_EFFECT_TEXT = {"game.no_effect_used": 0x2AA9AC, "game.no_effect_used.machine": 0x2AA9C6, "game.no_effect_used.living": 0x2AA9DE}


def rom_window_text(rom, address):
	"""A window string to its $FE, the HP and TP letters spelled out, $FC a line break."""
	out, pos = [], address
	while rom[pos] != 0xFE:
		b = rom[pos]
		out.append("\n" if b == 0xFC else WINDOW_CODES.get(b, LETTER_CODES.get(b, "")))
		pos += 1
	return "".join(out).strip()


def title_text(rom, charset):
	out, pos = [], TITLE_TEXT
	while len(out) < TITLE_LINES:
		end = rom.index(0xFF, pos)
		out.append("".join(charset.get(b, "") for b in rom[pos:end]))
		pos = end + 1
	return out


# Sample keys the original has a word for, from a label's strings. Keys it has no word for (the combo log,
# auto-battle, a separate load entry) are written in its uppercase style.
UPPER_WORDS = {
	"ui.menu.tab.save": ("SystemTileData", 0),
	"ui.save_prompt.title": ("SystemTileData", 0),
	"ui.saves.load_title": ("WinTiles_ContStartEraseString", 0),
}
STYLE_WORDS = {"ui.menu.tab.combos": "COMBOS", "ui.battle.command.auto": "AUTO", "ui.title.load": "LOAD"}

# Shop and inn keepers (Win_ShopMessage), in the dialogue charset: $FC a new line, $FD a new box, $FF the end.
# Each inn's first byte at loc_68112 and each shop's at loc_68136 picks the first voice or the alt one; the Naura
# cake shop and the Bayamare gift store share a third. A key's parts are joined around the values the code
# prints between them, as the sample's keeper lines number them: an inn's price `{0}`; a shop's kind word `{0}`, the
# item `{1}` and the total `{3}` (the original sells one at a time: its price is the total).
KEEPER_FIRST = {"ui.inn": 0x2AC0DE, "ui.inn.alt": 0x2AC1B2, "ui.shop": 0x2AC26E, "ui.shop.alt": 0x2AC49C,
	"ui.shop.special": 0x2AC72C}
INN_LINES = [("welcome", "{}"), ("offer", "{{0}}{}"), ("no_money", "{}"), ("rested", "{}"), ("thanks", "{}"),
	("declined", "{}")]
SHOP_LINES = [("welcome", "{}{{0}}"), ("welcome", "{}"), ("confirm", "{{1}}{}"), ("bought", "{}"),
	("buy_declined", "{}"), ("anything_else", "{}"), ("bag_full", "{}"), ("no_money", "{}"), ("buy_more", "{}"),
	("sell_what", "{}"), ("sell_offer", "{{1}}{}{{3}}"), ("sell_offer", "{}"), ("sold", "{}"),
	("sell_declined", "{}"), ("nothing_to_sell", "{}"), ("cannot_sell", "{}"), ("goodbye", "{}")]
SPECIAL_LINES = [("confirm", "{{1}}{}"), ("bought", "{}"), ("buy_declined", "{}"), ("anything_else", "{}"),
	("bag_full", "{}"), ("no_money", "{}"), ("buy_more", "{}"), ("sell_what", "{}"),
	("sell_offer", "{{1}}?\n{{3}}{}"), ("sold", "{}"), ("sell_declined", "{}"), ("nothing_to_sell", "{}"),
	("cannot_sell", "{}"), ("goodbye", "{}")]
# The kind words the shop's welcome prints (loc_68198), then the two special shops' own welcomes.
KEEPER_WORDS = [("ui.shop.store.weapon", 0x2AC6A0), ("ui.shop.store.armor", 0x2AC6A8), ("ui.shop.store.tool", 0x2AC6AE),
	("ui.shop.special.welcome_cake", 0x2AC6B4), ("ui.shop.special.welcome_gift", 0x2AC6DA)]


def keeper_strings(rom, address, count, charset):
	"""count $FF-ended dialogue-charset strings from address, each at an even address."""
	out, pos = [], address
	while len(out) < count:
		cur = []
		while rom[pos] != 0xFF:
			b = rom[pos]
			cur.append("\n" if b == 0xFC else "\f" if b == 0xFD else charset.get(b, ""))
			pos += 1
		pos += 1 + (pos + 1) % 2
		out.append("".join(cur))
	return out


def keeper_words(rom, charset):
	words = {}
	for prefix, address in KEEPER_FIRST.items():
		lines = INN_LINES if prefix.startswith("ui.inn") else SPECIAL_LINES if prefix.endswith("special") else SHOP_LINES
		for (name, template), text in zip(lines, keeper_strings(rom, address, len(lines), charset)):
			key = f"{prefix}.{name}"
			words[key] = words.get(key, "") + template.format(text)
	for key, address in KEEPER_WORDS:
		words[key] = keeper_strings(rom, address, 1, charset)[0]
	for key in list(words):
		if "\f" not in words[key]:
			continue
		if key.startswith("ui.shop") and key.endswith(".welcome"):
			# A welcome of two boxes (the alt shop's `...shop.` $FD `What do you need?`): the first alone, the second over
			# BUY / SELL, the sample's `mode` line.
			first, rest = words[key].split("\f", 1)
			words[key], words[key[:-len("welcome")] + "mode"] = first, rest.replace("\f", "\n")
		elif key.startswith("ui.shop.special.welcome_"):
			# A special shop's welcome of two boxes (the gift store's `...around!` $FD `This is ... Termi!`): RunText waits
			# for a press at the $FD and clears the box, so the first box alone, the second the shop's `mode` line, as above.
			first, rest = words[key].split("\f", 1)
			words[key], words[key + "_mode"] = first, rest.replace("\f", "\n")
		else:
			words[key] = words[key].replace("\f", "\n")
	return words


# HuntersGuildData: per request its accepted, done and fee flags, three message ids, then the flags that list
# it and close it. The titles' offset table (HuntersGuildTextOffset) follows it in the cartridge, its titles
# in the window codes.
GUILD_TITLES = 0x71DBC
GUILD_ROWS = 8
GUILD_NEVER = "EventFlag_GuildPlaceholder"


def guild_jobs(disasm, rom):
	src = (disasm / "ps4.asm").read_text(encoding="latin-1")
	block = re.search(r"^HuntersGuildData:\n(.*?)^; ====", src, re.M | re.S)
	labels = re.search(r"^HuntersGuildTextOffset:\n((?:\s*dc\.w.*\n)+)", src, re.M)
	if not block or not labels:
		fail("no HuntersGuildData or HuntersGuildTextOffset in the disassembly")
	flags = re.findall(r"EventFlag_\w+", block.group(1))
	ids = [snake(m) for m in re.findall(r"GuildText_(\w+)-", labels.group(1))]
	if len(flags) != 5 * len(ids):
		fail(f"HuntersGuildData has {len(flags)} flags for {len(ids)} titles")
	jobs = []
	for n, job_id in enumerate(ids):
		accepted, done, fee, listed, closed = flags[5 * n:5 * n + 5]
		pos = GUILD_TITLES + int.from_bytes(rom[GUILD_TITLES + 2 * n:GUILD_TITLES + 2 * n + 2], "big")
		title = "".join(WINDOW_CODES.get(b, "") for b in rom[pos:rom.index(0xFE, pos)])
		job = {"id": job_id, "title": f"job.{job_id}", "text": title, "available": listed, "accepted": accepted,
			"done": done, "completed": fee}
		if closed != GUILD_NEVER:
			job["missed"] = closed
		jobs.append(job)
	return jobs


def guild_pending(rom):
	"""GuildText_ListingPending, the row the board draws for a job not listed yet: the string after the last title."""
	ends = [rom.index(0xFE, GUILD_TITLES + int.from_bytes(rom[GUILD_TITLES + 2 * n:GUILD_TITLES + 2 * n + 2], "big")) for n in range(GUILD_ROWS)]
	pos = max(ends) + 1
	pos += pos % 2
	return "".join(WINDOW_CODES.get(b, "") for b in rom[pos:rom.index(0xFE, pos)])


def ui_words(rom, charset):
	strings = {label: rom_label_strings(rom, label) for label in {v[0] for v in UI_WORDS.values()} | {v[0] for v in UPPER_WORDS.values()}
		| {"loc_2AA132", "loc_2AA14C", "loc_2AA162", "loc_2AA8BC", "loc_2AA896", "loc_2AA2C8"}}
	words = dict(TILE_WORDS)
	words.update(STYLE_WORDS)
	words.update(keeper_words(rom, charset))
	words.update({f"ui.title.intro.{i}": line for i, line in enumerate(title_text(rom, charset))})
	for key, (label, index) in UPPER_WORDS.items():
		found = strings.get(label, [])
		if index < len(found):
			words[key] = found[index].strip()
	for key, (address, index, template) in ROM_WORDS.items():
		text = rom_strings(rom, address, index + 1)[index]
		words[key] = template.format(text.rstrip() if template.startswith("{{0}}") else text.strip())
	for key, address in LEVEL_WORDS.items():
		text = rom_strings(rom, address, 1)[0]
		words[key] = ("{0}" + text if text.startswith(" ") else re.sub(r" {2,}", " {0} ", text) if "  " in text
			else text + "{0}" if text.endswith(" ") else text)
	for key, (before, after) in ROM_PAIRS.items():
		words[key] = rom_strings(rom, before, 1)[0].strip() + " {0}" + rom_strings(rom, after, 1)[0].rstrip()
	for key, (label, index, template) in UI_WORDS.items():
		found = strings.get(label, [])
		if index < len(found) and found[index].strip(" :"):
			words[key] = template.format(found[index].strip(" :"))
	# The speed selectors' line (loc_2AA53E, `FST 1 2 3 4 5 SLW`): its two ends, and the five levels' names for both
	# settings (the ids game.json's presentation.options gives them, UI.md).
	scale = rom_label_strings(rom, "loc_2AA53E")[0].split()
	words["ui.system.speed_fast"], words["ui.system.speed_slow"] = scale[0], scale[-1]
	for level in scale[1:-1]:
		words[f"ui.text_speed.{level}"] = words[f"ui.battle_speed.{level}"] = level
	# A chest's opening line (Win_TreasureChest): the container's word (loc_2AA71E Chest, loc_2AA724 Box) before
	# loc_2AA728's; a chest without a kind is a chest.
	opened = rom_label_strings(rom, "loc_2AA728")[0]
	for kind, label in (("chest", "loc_2AA71E"), ("box", "loc_2AA724")):
		words[f"game.chest_opened.{kind}"] = rom_label_strings(rom, label)[0] + opened
	words["game.chest_opened"] = words["game.chest_opened.chest"]
	# An item used up to no effect (loc_5C1E0): the name, loc_2AA0FC's ` is used!` and, on the next line, `But nothing
	# happened.`; the battle log's line is the second alone, after the use's own line.
	used, nothing = (p.strip() for p in rom_label_strings(rom, "loc_2AA0FC"))
	for key, address in NO_EFFECT_TEXT.items():
		words[key] = "{0} " + used + "\n" + rom_window_text(rom, address)
	# An item or a field technique or skill used (Win_ItemUsedMsg; loc_60B32 puts WinTiles_IsUsedString, the same
	# words, after the technique's name).
	words["game.used"] = "{0} " + used
	# The status page's profession words and AGE (Win_StatusCharList, ProfessionNameData, loc_2AA3C6's second line);
	# the profession has no label of its own and an age of 0 prints "--".
	pos = PROFESSION_NAMES
	for index in range(PROFESSION_COUNT):
		end = rom.index(0xFF, pos)
		words[f"ui.profession.{index}"] = "".join(WINDOW_CODES.get(b, "") for b in rom[pos:end])
		pos = end + 1
	words["ui.status.profile.profession"] = ""
	words["ui.status.profile.age"] = rom_label_strings(rom, "loc_2AA3C6")[1].strip(" :")
	words["ui.status.profile.age_none"] = "--"
	for key, address in FIELD_USE_TEXT.items():
		words[key] = rom_window_text(rom, address)
	# USE on an equipment piece (loc_5C1E0): the name, ` is used!` and `But nothing happened.`, and the piece stays; a
	# battle-only or key item the table has no line for says the same (core's field.not_usable_here).
	words["ui.items.piece_used"] = "{0} " + used + "\n" + nothing
	# The full bag's find (FieldRoutine_ItemFound loc_66CA4: 40 slots taken): "Itempack is full!" under the chest's
	# opening line, then "Discard one of your items." over the find (Win_ChestFoundItem) and the bag (Win_ChestItemList);
	# a bag item of type 9 or priced 0 is kept (loc_67B22); DSC / USE for a bag item, RET / USE for the find
	# (Win_ChestItemDecide); the YES / NO questions (Win_ChestItemConfirm); the outcomes (loc_67B96, loc_67D3E).
	def lines(label):
		return [p.strip() for p in rom_label_strings(rom, label)]
	words["game.bag_full"] = lines("loc_2AA748")[0]
	for key, label in (("ui.find.prompt", "loc_2AA75A"), ("ui.find.keep", "loc_2AA776"), ("ui.find.confirm_discard", "loc_2AA796"),
			("ui.find.confirm_leave", "loc_2AA7FC")):
		words[key] = "\n".join(lines(label))
	words["ui.find.left"] = "{0} " + lines("loc_2AA7BC")[0]
	words["ui.find.swapped"] = "{0} " + lines("loc_2AA7DA")[0] + "\n{1} " + lines("loc_2AA7CC")[0]
	words["ui.find.used"] = "{0} " + lines("loc_2AA7E6")[0]
	words["ui.find.used_bag"] = "{0} " + lines("loc_2AA7F0")[0] + "\n{1} " + lines("loc_2AA7E6")[0]
	words["ui.find.discard"], words["ui.find.use"] = lines("loc_2AA81E")
	words["ui.find.leave"] = lines("loc_2AA82C")[0]
	# LOOK on a piece (LookOpt_ChkCreateEquipWindow): the who-can-equip window's caption.
	words["ui.items.can_equip"] = lines("loc_2AE1BC")[0]
	# TECH or SKILL on a member with none usable here (Win_TechCharList loc_2AA84A, Win_SkillCharList loc_2AAA06).
	words["ui.abilities.none.techniques"] = "{0} " + "\n".join(lines("loc_2AA84A"))
	words["ui.abilities.none.skills"] = "{0} " + "\n".join(lines("loc_2AAA06"))
	words["game.used_ability"] = "{1} " + used
	words["ui.battle.log.no_effect_used"] = "  " + nothing
	if "ui.inn.offer" in words:
		words["ui.inn.cost"] = words["ui.inn.offer"]
	# DSCD's lines (the item's name, then the code's string after it on the next line): the question, the outcome and
	# the refusal, in the sample's parameters (the name `{0}` of the question and refusal, `{1}` of the notice).
	for key, label, name in (("ui.items.discard_confirm", "loc_2AA132", "{0}"), ("game.discarded", "loc_2AA14C", "{1}"),
			("game.refuse.not_discardable", "loc_2AA162", "{0}")):
		parts = [p.strip() for p in strings.get(label, [])]
		if parts:
			words[key] = name + (" " + parts[0] + "\n" + parts[1] if len(parts) > 1 else "\n" + parts[0])
	# Two-line messages: SAVE where the map refuses it (Win_SettingsMessage), ORDER and MACRO with one member
	# (Win_OrderAloneMsg, Win_MacroAloneMsg).
	for key, label in (("game.refuse.save_here", "loc_2AA522"), ("ui.order.alone", "loc_2AA470"), ("ui.macros.alone", "loc_2AA356")):
		lines = [p.strip() for p in rom_label_strings(rom, label)]
		if lines:
			words[key] = "\n".join(lines)
	# A vehicle's item used where the chunk refuses it (loc_5C1E0's table, loc_2AA2C8 for all three vehicles).
	called = [p.strip() for p in strings.get("loc_2AA2C8", [])]
	if called:
		words["game.refuse.call_outdoors"] = called[0]
	# Win_ItemTeleportMsg's refusal (loc_5CB66's second message): a travel item or technique used where it cannot take
	# the party anywhere.
	refused = [p.strip() for p in strings.get("loc_2AA8BC", [])]
	if refused:
		for key in ("game.refuse.not_dungeon", "game.refuse.no_way_out", "game.refuse.no_town"):
			words[key] = refused[0]
	# The sample's shop kind word is the welcome's `{0}`: the store words the cartridge's welcome prints.
	for kind in ("weapon", "armor", "tool"):
		if f"ui.shop.store.{kind}" in words:
			words[f"ui.shop_kind.{kind}"] = words[f"ui.shop.store.{kind}"]
	# The sample's keeper moments: the confirm and thanks of a purchase and of a sale, too little money, the choice of
	# buying or selling once more after Back from a list (Win_ShopBuyList's Cancel: loc_68354's line), the sell list's
	# question (loc_65AC2: loc_68344) and the sell list again after NO or Cancel on the offer (loc_658B2: loc_682E4).
	for voice in ("ui.shop", "ui.shop.alt", "ui.shop.special"):
		for moment, word in (("confirm_buy", "confirm"), ("confirm_sell", "sell_offer"), ("thanks_buy", "bought"), ("thanks_sell", "sold"),
				("cannot_afford", "no_money"), ("farewell", "goodbye"), ("again", "anything_else"), ("list_sell", "sell_what"),
				("declined_sell", "sell_declined")):
			if f"{voice}.{word}" in words:
				words[f"{voice}.{moment}"] = words[f"{voice}.{word}"]
	# The two special shops' own prefixes, each with its own welcome (Win_ShopMessage's loc_65F4A): the cake shop
	# speaks the alt keeper's lines (voice 2: the tables' third entries are the alt keeper's), the gift store the
	# special ones (voice 3).
	for special, lines in (("cake", "ui.shop.alt"), ("gift", "ui.shop.special")):
		for key, line in list(words.items()):
			rest = key[len(lines) + 1:]
			if key.startswith(lines + ".") and rest and "." not in rest and not rest.startswith("welcome"):
				words[f"ui.shop.{special}.{rest}"] = line
		if f"ui.shop.special.welcome_{special}" in words:
			words[f"ui.shop.{special}.welcome"] = words[f"ui.shop.special.welcome_{special}"]
		if f"ui.shop.special.welcome_{special}_mode" in words:
			words[f"ui.shop.{special}.mode"] = words[f"ui.shop.special.welcome_{special}_mode"]
	# The inn's moments: the price question, too little money.
	for voice in ("ui.inn", "ui.inn.alt"):
		for moment, word in (("confirm", "offer"), ("cannot_afford", "no_money"), ("decline", "declined")):
			if f"{voice}.{word}" in words:
				words[f"{voice}.{moment}"] = words[f"{voice}.{word}"]
	# Win_ItemTeleportMsg's first message: a travel item or technique on its way (loc_5CB66).
	leaving = [p.strip() for p in strings.get("loc_2AA896", [])]
	if leaving:
		words["ui.travel.leaving"] = "\n".join(leaving)
	return words


# The game's own notices where the cartridge has the words: a chest's money (the chest window prints the amount
# before loc_2AAACA's "00 meseta procured!", Found_Item being hundreds) and the inn's price and refusal.
# Discarding as the item window's Discard puts it; its outcome and refusal are the cartridge's (ui_words, DSCD).
GAME_WORDS = {"game.found_money": "{0} meseta procured!",
	"game.refuse.discard_menu_only": "Items are discarded from the menu.", "game.refuse.discard_one": "Discard at least one.",
	"game.refuse.discard_not_held": "You do not have that many {0}. Equipped items cannot be discarded."}
GAME_KEEPER_WORDS = {"game.inn_offer": "ui.inn.offer", "game.rest_no_money": "ui.inn.no_money"}

# Messages RunText2 writes straight into plane A, one line each, shown together: each group becomes its first message's
# one string of their lines, in the dialogue's boxless narration window, the others left empty in the key map.
# Event_GameStart's prologue: two screens of four over the landscape (rows 8, 11, 14 and 17) that convert_assets.py
# draws as the picture prologue_bg, each held without a button and going on into the events' waits after it
# (`{narration:nowait}`). Cutscene_Ending's last four, on the cleared planes (rows 8, 11, 14 and 17 from column 3)
# before the staff roll, taking down the story panels still up.
JOINED = [("prologue", "{narration:nowait}{picture:prologue_bg}", 17, [0x3A, 0x3B, 0x3C, 0x3D]),
	("prologue", "{narration:nowait}{picture:prologue_bg}", 17, [0x3E, 0x3F, 0x40, 0x41]),
	("ending", "{narration:nowait}{panels_clear}", 42, [0x12, 0x13, 0x14, 0x15])]
# The landscape goes when the opening loads Piata Academy, where Event_PiataChazAlone's line is the next one shown.
# The opening's script has no command to take a picture down, so that line starts by clearing it.
AFTER_PROLOGUE = "dlg.t01.109.1"


def join_lines(strings, keymap, deliveries, deliveries_ja, problems):
	for name, lead, n, indexes in JOINED:
		refs = [msg_ref(n, i) for i in indexes]
		keys = [keymap[r]["keys"] for r in refs]
		if any(len(k) != 1 for k in keys):
			problems.append(f"{name} {', '.join(refs)}: not one line a message; left as they are")
			continue
		keys = [k[0] for k in keys]
		text = dict(strings)
		joined = lead + "{br}".join(text[k] for k in keys)
		strings[:] = [(k, joined if k == keys[0] else t) for k, t in strings if k not in keys[1:]]
		for ref in refs[1:]:
			keymap[ref].update({"keys": [], "ops": [], "empty": True, "joined_into": refs[0]})
		for table in (deliveries, deliveries_ja):
			recs = [r for r in table.get(n, []) if f"{r['tree']}.{r['index']}" in keys]
			if len(recs) != len(keys):
				continue
			recs[0]["text"] = lead + "{br}".join(r["text"] for r in recs)
			recs[0]["codes"] = codes_in(recs[0]["text"])
			table[n] = [r for r in table[n] if r not in recs[1:]]
	strings[:] = [(k, "{pictures_clear}" + t if k == AFTER_PROLOGUE else t) for k, t in strings]
	for table in (deliveries, deliveries_ja):
		for r in table.get(1, []):
			if f"{r['tree']}.{r['index']}" == AFTER_PROLOGUE:
				r["text"] = "{pictures_clear}" + r["text"]
				r["codes"] = codes_in(r["text"])


# Interaction_ChkTiles: the faced block's message, by the map's Map_General_Var. A table of word offsets (one a
# tileset) leads to rows of block id, a pad byte and the message's address, each list ended by a zero byte.
TILE_TABLE = 0x58F12


def tile_messages(rom, charset, portraits, flag_names, strings, speakers, stats, problems):
	"""The examined blocks' messages: the rows of every tileset and one text key set per message, `tile.<address>.<k>`."""
	table, messages = {}, {}
	for var in range(int.from_bytes(rom[TILE_TABLE:TILE_TABLE + 2], "big") // 2):
		pos = TILE_TABLE + int.from_bytes(rom[TILE_TABLE + 2 * var:TILE_TABLE + 2 * var + 2], "big")
		rows = []
		while rom[pos]:
			rows.append((rom[pos], int.from_bytes(rom[pos + 2:pos + 6], "big")))
			pos += 6
		if rows:
			table[str(var)] = [[block, f"{address:06x}"] for block, address in rows]
	for address in sorted({int(a, 16) for rows in table.values() for _, a in rows}):
		name = f"{address:06x}"
		raw = rom[address:rom.index(0xFF, address)]
		tokens = tokenize(raw, False, charset, f"tile message {name}", problems)
		segments, ops = build_segments(tokens, 0, 0, False, portraits, flag_names, stats)
		entry = {"keys": [], "ops": []}
		for k, seg in enumerate(segments, 1):
			key = f"tile.{name}.{k}"
			strings.append((key, tidy(seg.text, stats, key=key)))
			entry["keys"].append(key)
			if seg.speaker:
				speakers.add(seg.speaker)
		for op in ops:
			if op["op"] != "say":
				problems.append(f"tile message {name}: unexpected {op['op']}")
				continue
			seg = segments[op["segment"] - 1]
			entry["ops"].append({"op": "say", "key": f"tile.{name}.{op['segment']}", "speaker": seg.speaker})
		messages[name] = entry
	stats["examined block messages"] = len(messages)
	return {"table": table, "messages": messages}


# What the talked-to object does when its message starts (Interaction_ProcessDialogueTree): the $FA flag tests
# first, each leading to another message when its flag is set; the first byte after them then decides. An event
# ($F6) runs at once and a message that opens with $F3 leaves the object as it is; any other start turns it
# toward the leader first. A message past the end of its tree is empty, which turns the object too.
def turn_classes(keymap):
	"""Per message: `own_turn` (what its own start does once its flag tests fail) and `turns`: "always", "never" or
	"by_flag" over every message its leading flag tests can lead to."""
	def start(entry):
		ops = entry["ops"]
		i = 0
		while i < len(ops) and ops[i]["op"] == "if_flag_goto" and "else" not in ops[i]:
			i += 1
		first = ops[i]["op"] if i < len(ops) else None
		return ops[:i], first not in ("event", "keep_facing")

	def leaves(ref, seen):
		entry = keymap.get(ref)
		if not entry or entry.get("empty") or not entry["ops"] or ref in seen:
			return {True}
		branches, own = start(entry)
		out = {own}
		for op in branches:
			if op["goto"] != "self":
				out |= leaves(op["goto"], seen | {ref})
		return out

	for ref, entry in keymap.items():
		if entry.get("empty") or not entry["ops"]:
			continue
		entry["own_turn"] = start(entry)[1]
		turns = leaves(ref, frozenset())
		entry["turns"] = "always" if turns == {True} else "never" if turns == {False} else "by_flag"


# Lines the cartridge writes wider than its 32-cell box takes, moved at a space onto the next box.
REFLOW = {"dlg.t15.038.1": ("Dezolisian sense{page}of humor", "Dezolisian{page}sense of humor")}


# The staff roll (CreditsStage1 to CreditsStage3): CreditTextHeaders and CreditTextNames, plain ASCII ended by $FF.
# CreditsLoop shows header n with the four name lines from 4 * n (CredText_A and CredText_B count in step); the
# headers past the name groups (THANK YOU FOR PLAYING, CREATED BY, TEAM PS, PRESENTED BY, SEGA) stand alone.
CREDITS_ID = "staff_roll"
CREDITS_PREFIX = "credits.staff_roll"


# The staff roll in the cartridge: CreditTextNames (four $FF-ended names a heading, in the dialogue charset) up to
# CreditTextHeaders (the headings, $FF-ended, in the credits' letters: A-Z from $80, the space 0, '-' $9A; $9B, the
# numeral of TEAM PS4's logo, is left out).
CREDIT_NAMES, CREDIT_HEADERS, CREDIT_HEADINGS = 0x1FEB42, 0x1FEE26, 37
CREDIT_LETTERS = {0: " ", 0x9A: "-", **{0x80 + i: chr(ord("A") + i) for i in range(26)}}


def rom_texts(rom, start, end, letters):
	out, pos = [], start
	while pos < end:
		stop = rom.index(0xFF, pos)
		out.append("".join(letters.get(b, "") for b in rom[pos:stop]).strip())
		pos = stop + 1
	return out


def staff_roll(rom, charset) -> tuple[dict, list]:
	"""Text keys for the staff roll and its entries in order, as game.json credits take them."""
	names = rom_texts(rom, CREDIT_NAMES, CREDIT_HEADERS, charset)
	headers = []
	pos = CREDIT_HEADERS
	while len(headers) < CREDIT_HEADINGS:
		stop = rom.index(0xFF, pos)
		headers.append("".join(CREDIT_LETTERS.get(b, "") for b in rom[pos:stop]).strip())
		pos = stop + 1
	keys, entries = {}, []
	for n, header in enumerate(headers):
		key = f"{CREDITS_PREFIX}.h{n:02d}"
		keys[key] = header
		entries.append({"heading": key, **({"gap": 1} if n else {})})
		for m, name in enumerate(names[4 * n:4 * n + 4]):
			if name:
				keys[f"{key}.l{m}"] = name
				entries.append({"line": f"{key}.l{m}"})
	return keys, entries


def main():
	ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
	ap.add_argument("--dump", required=True, type=Path, help="psiv-dump out/handoff folder")
	ap.add_argument("--out", type=Path, default=REPO / "source-material" / "import" / "text")
	ap.add_argument("--disasm", type=Path, help="ps4disasm folder: event flag names, the Talk table and the retranslation asm")
	ap.add_argument("--retranslation", type=Path, help="dialogue_full.json of the retranslation project, for the Japanese reference")
	ap.add_argument("--names", type=Path, help="names-usa.tsv from tools/extract_names.py, for glossary_shipped.csv")
	ap.add_argument("--base-text", type=Path, default=REPO / "game" / "data" / "text" / "en.json", help="text table whose game.* keys en.json keeps")
	ap.add_argument("--rom", type=Path, help="the USA ROM, for the battle words ui.json reads from the cartridge")
	ap.add_argument("--force", action="store_true")
	args = ap.parse_args()
	if args.retranslation and not args.disasm:
		fail("--retranslation needs --disasm, whose script/ folder holds the retranslation's dialogue asm")

	dump = args.dump
	charset = load_charset(dump)
	portraits = load_portraits(dump)
	trees = read_trees(dump)
	flag_names = load_flag_names(args.disasm)
	talk_gates = load_talk_gates(args.disasm, flag_names)
	refs, maps_used, maps_skipped = map_refs(dump, trees)
	problems = []
	notes = []
	stats = Counter()

	panel_frames = panel_load_frames(args.rom) if args.rom and args.rom.exists() else {}

	jp_map, jp_counts = ({}, Counter())
	if args.retranslation:
		jp_map, jp_counts = align_japanese(trees, args.disasm, args.retranslation, problems)

	check_out_dir(args.out, args.force)

	keymap = {}
	deliveries = defaultdict(list)
	deliveries_ja = defaultdict(list)
	strings = []
	speakers_used = set()
	us_checks = Counter()

	for n, messages in trees.items():
		talk = n in TALK_TREES
		for index, raw in enumerate(messages):
			ref = msg_ref(n, index)
			where = f"tree {n} message {index}"
			stats["messages"] += 1
			entry = {"tree": n, "index": index, "hex_index": f"${index:X}", "keys": [], "ops": []}
			if refs.get((n, index)):
				entry["candidate_refs"] = refs[(n, index)]
			if not raw:
				stats["empty messages"] += 1
				entry["empty"] = True
				keymap[ref] = entry
				continue
			tokens = tokenize(raw, talk, charset, where, problems)
			for kind, value in tokens:
				stats[f"code {kind}" if kind != "action" else f"code $F2 {value[0]}"] += 1
			segments, ops = build_segments(tokens, n, index, talk, portraits, flag_names, stats, panel_frames)
			namespace = "talk" if talk else "dlg"
			tree_id = f"{namespace}.{tree_label(n)}.{index:03d}"

			jp_segments = None
			jp_entry = jp_map.get((n, index))
			if jp_entry is not None:
				jp_stats = Counter()
				jsegs, _ = build_segments(jp_tokens(jp_entry["jp"], talk), n, index, talk, portraits, flag_names, jp_stats)
				if len(jsegs) == len(segments):
					jp_segments = jsegs
				else:
					stats["Japanese segment count differs"] += 1
				if "us" in jp_entry:
					mine = norm_words(" ".join(v for k, v in tokens if k == "text"))
					us_checks["same" if mine == norm_words(jp_entry["us"]) else "different"] += 1

			key_of = {}
			for k, seg in enumerate(segments, 1):
				key = f"{tree_id}.{k}"
				text = tidy(seg.text, stats, notes, key)
				if not visible(text):
					continue
				if key in REFLOW:
					old, new = REFLOW[key]
					if old not in text:
						problems.append(f"{key}: the reflow's text {old!r} is not in the line")
					text = text.replace(old, new)
					notes.append(f"{key}: reflowed {old!r} to {new!r} (the line is wider than the box)")
				key_of[k] = key
				if seg.speaker:
					speakers_used.add(seg.speaker)
				strings.append((key, text))
				entry["keys"].append(key)
				rec = {
					"tree": tree_id,
					"index": k,
					"speaker": seg.speaker,
					"text": text,
					"codes": codes_in(text),
					"branches": [],
					"map": None,
					"trigger": None,
					"kind": "dialogue",
				}
				if talk:
					rec["context"] = "Party talk (Talk command)"
				deliveries[n].append(rec)
				if jp_segments is not None:
					jtext = tidy(jp_segments[k - 1].text, Counter())
					if visible(jtext):
						deliveries_ja[n].append(dict(rec, text=jtext, codes=codes_in(jtext), branches=[]))
						stats["Japanese reference lines"] += 1
				if talk:
					stats["party talk lines"] += 1
				else:
					stats["dialogue lines"] += 1
			for op in ops:
				if op["op"] == "say":
					seg = segments[op["segment"] - 1]
					key = key_of.get(op["segment"])
					if key is None:
						continue
					item = {"op": "say", "key": key, "speaker": seg.speaker}
					if seg.position:
						item["position"] = seg.position
					entry["ops"].append(item)
				else:
					entry["ops"].append(op)
			if not entry["keys"]:
				stats["messages with logic only"] += 1
			if talk:
				entry["talk_id"] = index
			keymap[ref] = entry

	join_lines(strings, keymap, deliveries, deliveries_ja, problems)
	turn_classes(keymap)
	for ref, entry in keymap.items():
		for op in entry["ops"]:
			for t in (op.get("goto"), op.get("yes"), op.get("no")):
				if t not in (None, "continue", "self") and t not in keymap:
					notes.append(f"{ref}: {op['op']} goes to {t}, past the end of its tree")

	# Branch targets in the delivery, where both ends have text.
	first_key = {ref: e["keys"][0] for ref, e in keymap.items() if e["keys"]}
	rec_by_key = {f"{r['tree']}.{r['index']}": r for recs in deliveries.values() for r in recs}
	for ref, entry in keymap.items():
		says = [op["key"] for op in entry["ops"] if op["op"] == "say"]
		last = None
		for op in entry["ops"]:
			if op["op"] == "say":
				last = op["key"]
				continue
			if last is None or op["op"] not in ("ask", "if_flag_goto"):
				continue
			targets = [op.get("goto"), op.get("yes"), op.get("no")]
			later = says[says.index(last) + 1:]
			for t in targets:
				if t == "continue" and later:
					dest = later[0]
				elif t in first_key:
					dest = first_key[t]
				else:
					continue
				tree, idx = dest.rsplit(".", 1)
				rec = rec_by_key[last]
				value = int(idx) if tree == rec["tree"] else f"{tree}:{idx}"
				if value not in rec["branches"]:
					rec["branches"].append(value)

	rom = args.rom.read_bytes() if args.rom and args.rom.exists() else None
	tiles = tile_messages(rom, charset, portraits, flag_names, strings, speakers_used, stats, problems) if rom is not None else None
	words = ui_words(rom, charset) if rom is not None else {}
	jobs = guild_jobs(args.disasm, rom) if args.disasm and rom is not None else []
	for job in jobs:
		strings.append((job["title"], job.pop("text")))
	if jobs:
		strings.append(("job.listing_pending", guild_pending(rom)))
	stats["Hunters' Guild job titles"] = len(jobs)

	# en.strings
	lines = [
		"# Phantasy Star IV (USA) dialogue, converted by tools/import/convert_text.py.",
		"# Game text: never commit. Mapping: tools/import/TEXT.md.",
		"language en",
		"",
		# A question's YES / NO (Dialogue.$3) in the cartridge's words, as the menus' (loc_2AA126).
		f"choice.yes = {words.get('ui.confirm.yes', 'Yes')}",
		f"choice.no = {words.get('ui.confirm.no', 'No')}",
		"",
	]
	for pid in sorted(speakers_used):
		name = SPEAKER_NAMES.get(pid)
		if name is None:
			problems.append(f"speaker {pid}: no display name, wrote the ID")
			name = pid
		lines.append(f"speaker.{pid} = {name}")
	lines.append("")
	for key, text in strings:
		try:
			lines.append(f"{key} = {strings_value(text)}")
		except ValueError as err:
			problems.append(f"{key}: {err}")
	(args.out / "en.strings").write_text("\n".join(lines) + "\n", encoding="utf-8")

	# en.json: the engine notices, in the cartridge's words where it has them (area names come from the maps import).
	base = load_json(args.base_text)["text"]
	table = {k: v for k, v in base.items() if k.startswith("game.")}
	table.update(GAME_WORDS)
	table.update({k: words[w] for k, w in GAME_KEEPER_WORDS.items() if w in words})
	table.update({k: v for k, v in words.items() if k.startswith("game.")})
	credits = None
	if rom is not None:
		credit_keys, credit_entries = staff_roll(rom, charset)
		table.update(credit_keys)
		credits = {"id": CREDITS_ID, "entries": credit_entries}
	(args.out / "en.json").write_text(json.dumps({"text": table}, indent="\t", ensure_ascii=False) + "\n", encoding="utf-8")
	# ui.json: the sample's menu words that the cartridge's windows name, and the keepers' lines.
	if rom is not None:
		(args.out / "ui.json").write_text(json.dumps({"text": words}, indent="\t", ensure_ascii=False) + "\n", encoding="utf-8")

	# tools/text delivery
	for folder, recs_by_tree in (("delivery", deliveries), ("delivery_ja", deliveries_ja)):
		if folder == "delivery_ja" and not args.retranslation:
			continue
		(args.out / folder).mkdir(exist_ok=True)
		for n, recs in recs_by_tree.items():
			(args.out / folder / f"{tree_label(n)}.json").write_text(json.dumps(recs, indent="\t", ensure_ascii=False) + "\n", encoding="utf-8")
	(args.out / "codes.json").write_text(json.dumps(CODES, indent="\t") + "\n", encoding="utf-8")
	all_portraits = sorted(set(portraits.values()))
	(args.out / "portraits.txt").write_text("# Portrait IDs from the dump's portrait table.\n" + "\n".join(all_portraits) + "\n", encoding="utf-8")

	if args.names:
		rows = glossary_rows(args.names, problems)
		with open(args.out / "glossary_shipped.csv", "w", encoding="utf-8", newline="") as fh:
			w = csv.DictWriter(fh, fieldnames=["id", "category", "shipped", "restored", "reason", "pronunciation", "signoff"])
			w.writeheader()
			w.writerows(rows)
		stats["glossary entries (all kept)"] = len(rows)

	keymap_doc = {
		"source": "Phantasy Star IV (USA) dialogue trees, psiv-dump decompressed banks",
		"format": "see tools/import/TEXT.md",
		"portraits": {str(k): v for k, v in sorted(portraits.items())},
		"talk_gates": talk_gates,
		"talk_default": msg_ref(31, 0),
		"talk_area": load_talk_area(args.disasm),
		"guild_jobs": jobs,
		"credits": credits,
		"tile_messages": tiles,
		"messages": keymap,
	}
	(args.out / "keymap.json").write_text(json.dumps(keymap_doc, indent="\t", ensure_ascii=False) + "\n", encoding="utf-8")

	report = ["convert_text report", ""]
	for k, v in sorted(stats.items()):
		report.append(f"{k}: {v}")
	report.append(f"speakers: {len(speakers_used)}")
	report.append(f"maps naming a tree: {sum(maps_used.values())} (skipped {maps_skipped} map files whose tree address is not a dialogue tree)")
	report.append(f"messages a map object or area may name (candidate_refs): {len(refs)}")
	if args.retranslation:
		report.append("Japanese alignment: " + ", ".join(f"{k} {v}" for k, v in sorted(jp_counts.items())))
		report.append("US text against the retranslation's US column: " + ", ".join(f"{k} {v}" for k, v in sorted(us_checks.items())))
	report.append("")
	report.append(f"notes: {len(notes)}")
	report.extend(notes)
	report.append("")
	report.append(f"problems: {len(problems)}")
	report.extend(problems)
	(args.out / "report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
	print("\n".join(report[:60]))
	if any(p for p in problems if "glyph" in p or "unknown" in p):
		sys.exit(1)


if __name__ == "__main__":
	main()
