"""Plays a parity scenario on the remake (the MonoGame sample on the imported data) and writes what could be observed.

    ~/tools/venv/bin/python -I tools/import/parity/remake.py SCENARIO [--window] [--snap DIR] [--out DIR]

The sample plays a script file it reads once, so nothing here can react while it runs. The scenario's steps are
turned into sample script lines; steps that depend on the game ("read every line until the field has control") are
written as a run of conditional presses (`pressuntil Enter Field 2` presses once unless the field has control), long
enough for the original's count, and a first headless pass shows how many of them pressed. The second pass plays
exactly those presses, with every probe traced on every frame; `--window` plays that script again in a window, which
is the only way the sample writes screenshots.

Positions of the people drawn come from `expect actor ID hidden`, which fails with the place the person is drawn at;
script positions come from `expect statehas language @@NAME`, which fails with the line's frame. Both failures are
read as data, so the sample's failure count means nothing for these runs.

Written to OUT/SCENARIO/remake.json, the same shape as orig.json (tools/import/parity/orig.py).
"""
import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
import scenario  # noqa: E402
import screen  # noqa: E402

_, EXT = scenario.extensions()
FRAME_MS = 16
SCALE = (1000 / 59.9228) / FRAME_MS      # original frames to sample frames
KEYS = {"U": "Up", "D": "Down", "L": "Left", "R": "Right", "A": "M", "B": "X", "C": "Enter", "S": "Enter"}
DIRS = {"U": "Up", "D": "Down", "L": "Left", "R": "Right"}
TRACE = ["leader", "leaderpos", "pagetext", "dialoguepage", "reveal", "speaker", "lineportrait", "windows", "music", "party",
	"panels", "pictures", "dialogue", "camera", "walk", "battlephase", "battlemenu", "shown", "battlelog", "selected", "tab"]
ALL_PROBES = list(TRACE)
SCREENS = {"Title": "title", "Battle": "battle", "Field": "field"}
MAPHOLD = False       # the sample has the map load's black hold and its probe (set by `supported`)
INHERIT = {"LoadGame"}       # the file list opens over the title or over the field: it is the mode it was opened from


def mode_of(screen, before):
	return before or "field" if screen in INHERIT else SCREENS.get(screen, "field")
PARTY_IDS = ["chaz", "alys", "hahn", "rune", "gryz", "rika", "demi", "wren", "raja", "kyra", "seth"]


def frames(n) -> int:
	return max(1, round(int(n) * SCALE))


def after_press(n) -> int:
	"""The wait after a `press` (a frame down, a frame up) so that presses come N of the original's frames apart."""
	return max(1, frames(n) - 2)


# A loop iteration is a press (two frames, or none once the field has control), these two waits and one frame more:
# 21 frames, the original's 20.
LOOP_WAIT = (9, 9)
# steps that read every line through themselves
READERS = {"settle", "talk", "clear", "untilmap", "fight", "upto", "confirm", "round", "samebattle"}


class Build:
	"""The sample script for one pass, and what each marker stands for."""

	def __init__(self, sc: scenario.Scenario, orig: dict | None, learned: dict | None, areas: Path, enc: dict | None = None, classic: bool = False):
		self.sc, self.orig, self.learned, self.areas, self.enc = sc, orig, learned, areas, enc or {}
		self.enc_loops = {}
		self.until = {}         # step -> (presses written, the words they press up to): an extension's `upto` step
		# Scripted keys go the way a key pressed in the window does, so a walk starts on the press as it does for a
		# player; the script player's own default is the classic path, kept for `input: classic` and --classic.
		self.lines = ([] if classic or sc.classic else ["fieldinput realtime"]) + list(sc.setup)
		self.loops = {}         # loop id -> iterations written
		self.shots = []
		self.n = 0
		self.lines.append("trace " + ",".join(self.probes()))
		self.lines += ["audio mark", "wait 2"]
		self.deferred = None       # a settle's run of presses held back past the checkpoints that follow it
		self.spent = 0             # frames a checkpoint's screenshot took, which the original's checkpoint does not
		self.late_status = []      # checkpoints among them that the field's status is read for once the presses are done
		self.started_battle = None # the samebattle step whose battle a `watch` already started (the original's random battle)
		for step in sc.steps:
			if step.side in ("both", "remake"):
				if self.deferred and not (step.side == "both" and step.words[0] in ("wait", "mark")):
					self.flush_deferred()
				self.marker(f"step:{step.index}")
				self.step(step)
		if self.deferred:
			self.flush_deferred()
		self.marker("end")
		self.lines += ["trace off", "wait 2"]

	def probes(self):
		return TRACE

	def flush_deferred(self):
		"""A settle's held-back presses (the party's numbers for the checkpoints taken meanwhile follow them, `loop`)."""
		self.loop(*self.deferred)
		self.deferred = None

	def marker(self, name):
		self.lines.append(f"expect statehas language @@{name}")

	def taps_in(self, step_index) -> int:
		"""How many times the original pressed C during the step, to size the remake's run of presses."""
		if not self.orig:
			return 40
		# the original's own steps that follow (`o:` lines) belong to the same stretch of the remake
		last = step_index
		for step in self.sc.steps[step_index + 1:]:
			if step.side != "orig":
				break
			last = step.index
		inside, taps = False, 0
		for ev in self.orig["events"]:
			if ev["k"] == "step":
				inside = step_index <= ev["v"] <= last
			elif inside and ev["k"] == "input" and "C" in ev["v"]:
				taps += 1
		return taps

	def keys_in(self, step_index) -> list[tuple[str, int]]:
		"""The original's pad during the step, as (keys, frames) runs from the step's start to the next step's."""
		runs, inside, pad, at, end = [], False, "", None, (self.orig or {}).get("frames", 0)
		for ev in (self.orig or {}).get("events", []):
			if ev["k"] == "step":
				if inside:
					end = ev["f"]
					break
				inside, at = ev["v"] == step_index, ev["f"]
			elif inside and ev["k"] == "input":
				runs.append((pad, ev["f"] - at))
				pad, at = ev["v"], ev["f"]
			elif ev["k"] == "input":
				pad = ev["v"]
		if at is None or not inside:
			return []
		runs.append((pad, end - at))
		return [(k, n) for k, n in runs if n > 0]

	def loop(self, step, iterations):
		"""Confirm every 20 of the original's frames (its `tap C 4 16`) while an event or a battle runs; nothing once the
		field has control."""
		key = str(step.index)
		if self.learned is not None:
			pattern = self.learned.get(key, [])
		else:
			pattern = [None] * iterations
		self.loops[key] = len(pattern)
		for j, pressed in enumerate(pattern):
			self.marker(f"it:{key}:{j}")
			if pressed is None:
				self.lines.append("pressuntil Enter Field 2")
			elif pressed:
				self.lines.append("press Enter")
			self.lines += [f"wait {LOOP_WAIT[0]}", "audio log", "audio mark"]
			self.actors(None)
			self.shot(f"pages/{key}_{j}")
			self.lines.append(f"wait {LOOP_WAIT[1]}")
		self.marker(f"loopend:{key}")
		# The party's numbers for checkpoints taken while a line was up, once the presses have read it (the status
		# command reads lines through, and a line changes none of them).
		for name in self.late_status:
			self.marker(f"status:{name}")
			self.lines.append("cmd status")
		self.late_status = []

	def shot(self, name):
		self.marker(f"shot:{name}")
		self.lines.append(f"shot shots/{name}.remake.png")
		self.shots.append(name)

	def actors(self, area: str | None):
		ids = list(PARTY_IDS)
		path = self.areas / f"{area}.json" if area else None
		if path and path.exists():
			# a person is drawn under its hook's id, or under the hook's `actor` where the data gives it one (people who walk)
			ids += list(dict.fromkeys(h.get("actor") or h["id"] for h in json.loads(path.read_text()).get("hooks", [])
				if h.get("actor") or h.get("trigger") == "interact"))
		for i in ids:
			self.lines.append(f"expect actor {i} hidden")

	def battle_in_watch(self, step, name: str):
		"""Where the original's random battle came during this `watch` (a step aboard that rolled one), when the next
		step the remake plays after it, past waits and checkpoints, is the `samebattle` that names it: (the remake's
		frames from the watch's start to the end of the original's last step before the battle, the encounter, that
		samebattle's index). The remake plays with random battles off and starts the encounter there."""
		events = (self.orig or {}).get("events", [])
		start = next((ev["f"] for ev in events if ev["k"] == "watch" and ev["v"] == [name, "start"]), None)
		end = next((ev["f"] for ev in events if ev["k"] == "watch" and ev["v"] == [name, "end"]), None)
		if start is None or end is None:
			return None
		load = next((ev["f"] for ev in events if ev["k"] == "mode" and ev["v"] in ("load_battle", "battle") and start < ev["f"] <= end), None)
		nxt = next((n for n in self.sc.steps[step.index + 1:] if n.side != "orig" and not (n.side == "both" and n.words[0] in ("wait", "mark"))), None)
		if load is None or nxt is None or nxt.words[0] != "samebattle":
			return None
		moved = [ev["f"] for ev in events if ev["k"] == "pos" and start < ev["f"] < load]
		named = next((ev["v"] for ev in events if ev["k"] == "formation" and ev["v"].get("step") == nxt.index), None)
		if not moved or not named:
			return None
		return math.floor((moved[-1] - start) * SCALE), named.get("encounter") or "formation_000", nxt.index

	def area_at(self, marker: str) -> str | None:
		return (self.learned or {}).get("areas", {}).get(marker)

	def step(self, step):
		op, a, out = step.words[0], step.words[1:], self.lines
		spent, self.spent = self.spent, 0
		if step.side == "remake":
			out.append(step.text)
		elif op == "tap":
			for _ in range(int(a[1]) if len(a) > 1 else 1):
				out += [f"press {KEYS[a[0]]}", f"wait {after_press(16)}"]       # the original's tap: 4 frames held, 12 not
		elif op == "hold":
			out.append(f"hold {'+'.join(KEYS[k] for k in a[0])} {frames(a[1])}")
		elif op == "wait":
			# a wait right after a checkpoint is shorter by the frame its screenshot took, so checkpoints a run of waits
			# apart fall as many of the original's frames apart
			if frames(a[0]) > spent:
				out.append(f"wait {frames(a[0]) - spent}")
		elif op == "goto" and "held" in a[2:] and self.keys_in(step.index):
			# a cell the walk cannot reach (people in the way that a click-walk plans around or gives up on): the
			# original's walk pushes on with held direction keys, and so does the remake, with the original's keys for as
			# long. The frames are counted from the step's start, so the scale's rounding does not add up; a hold ends on
			# the frame before its scaled end, as the original's lets go on the frame its last cell is reached (one frame
			# more would start a cell further on).
			done = at = 0
			for keys, n in self.keys_in(step.index):
				held = "+".join(dict.fromkeys(KEYS[k] for k in keys if k in KEYS))
				done += n
				until = (math.floor if held else round)(done * SCALE) - at
				if until > 0:
					out.append(f"hold {held} {until}" if held else f"wait {until}")
					at += until
		elif op == "goto":
			# click-to-walk plays the session's own walk at the area's step time. It ends at a door or when a scene
			# starts; the scenario reads the scene (`clear`) and walks on with another `goto`, which the original,
			# already there, passes through.
			out += [f"clickcell {a[0]} {a[1]}", "waitstate 4000 walk -", "wait 2"]
		elif op == "face":
			out += [f"press {DIRS[a[0]]}", f"wait {after_press(12)}"]       # the original's 2 frames held, 10 not
		elif op == "talk":
			out += ["press Enter", f"wait {after_press(24)}"]       # the original's `tap C 4 20`
			self.loop(step, self.taps_in(step.index) * 2 + 20)
			out.append(f"wait {frames(a[1] if len(a) > 1 else 60)}")
		elif op == "clear":
			self.loop(step, self.taps_in(step.index) * 2 + 20)
			# the original goes on once no window has been open for QUIET frames: the last of its own `o:` clears that
			# read the rest of the scene after this one, if any
			quiet = a[1] if len(a) > 1 else 60
			reads_on = False
			for nxt in self.sc.steps[step.index + 1:]:
				if nxt.side != "orig":
					# The original's own `until ... keys` read the rest of the scene and the `clear` after it waited for its
					# quiet frames once the scene was over: this run of presses reads the whole scene, and that clear's
					# wait is the only one (a wait here as well put the quiet frames in twice).
					if reads_on and nxt.words[0] == "clear":
						quiet = 0
					break
				if nxt.words[0] == "clear":
					quiet = nxt.words[2] if len(nxt.words) > 2 else 60
				elif nxt.words[0] == "until" and "keys" in nxt.words:
					reads_on = True
			if int(quiet):
				out.append(f"wait {frames(quiet)}")
		elif op == "untilmap":
			self.loop(step, self.taps_in(step.index) * 2 + 20)
		elif op == "fight":
			self.loop(step, self.taps_in(step.index) * 2 + 60)
		elif op == "step":
			out.append(f"hold {DIRS[a[0]]} {frames(int(a[1]) * 9)}")
		elif op == "encounter":
			# back and forth until a battle starts: as many rounds as an earlier pass needed
			key = str(step.index)
			count = self.enc.get(key, 80)
			self.enc_loops[key] = count
			for j in range(count):
				self.marker(f"it:{key}:{j}")
				out += ["hold Left 24", "hold Right 24"]
			self.marker(f"loopend:{key}")
		elif op in ("autofight", "party", "battle", "log", "checkpoint", "ram", "sram"):
			pass
		elif op == "settle":
			# the original waits until the field has run 40 frames in a row: here from the end of the map load's black hold;
			# an event that starts on arrival is read through at the original's pace, as its next walks do (so the run of
			# presses is sized by the original's presses up to the next step that reads text through itself)
			out += ["wait 20"] + (["waitstate 400 maphold 0"] if MAPHOLD else []) + [f"wait {frames(40)}"]
			taps = self.taps_in(step.index)
			for nxt in self.sc.steps[step.index + 1:]:
				if nxt.words[0] in READERS:
					break
				taps += self.taps_in(nxt.index) if nxt.side == "both" else 0
			# The original's settle presses nothing: an event that starts on arrival is still on its first line at a
			# checkpoint that follows (waits between), so the presses come after those checkpoints.
			after = [n for n in self.sc.steps[step.index + 1:] if n.side != "orig"]
			ahead = next((n for n in after if not (n.side == "both" and n.words[0] == "wait")), None)
			if ahead is not None and ahead.side == "both" and ahead.words[0] == "mark":
				self.deferred = (step, taps * 2 + 20)
			else:
				self.loop(step, taps * 2 + 20)
		elif op == "mark":
			# a checkpoint is of the area once shown, not of the black of its load
			out += ["waitstate 400 maphold 0"] if MAPHOLD else []
			self.marker(f"mark:{a[0]}")
			out.append("dump")
			out += ["audio log", "audio mark"]
			if self.learned is not None and self.learned.get("field_marks", {}).get(a[0]):
				out.append("cmd status")
			elif self.learned is not None and (self.deferred or self.learned.get("line_marks", {}).get(a[0])):
				# Taken while a line or a banner is up: the numbers once the next run of presses has read it.
				self.late_status.append(a[0])
			self.actors(self.area_at(f"mark:{a[0]}"))
			self.shot(a[0])
			self.spent = 1
		elif op == "watch":
			self.marker(f"watch:{a[0]}:start")
			area = self.area_at(f"watch:{a[0]}:start")
			total, key = frames(a[1]), "+".join(KEYS[k] for k in a[2]) if len(a) > 2 else None
			battle, fighting, done = self.battle_in_watch(step, a[0]), False, 0
			for _ in range(total // 4):
				if battle and not fighting and done + 4 > battle[0]:
					# the original's random battle comes on the step that ends here: the keys go up before the next
					# step starts, the step under way finishes, and the same encounter starts where the original's did
					if battle[0] > done:
						out.append(f"hold {key} {battle[0] - done}" if key else f"wait {battle[0] - done}")
					out += ["wait 1", f"dev battle {battle[1]}"] + ([f"wait {done + 3 - battle[0]}"] if done + 3 > battle[0] else [])
					self.started_battle, fighting = battle[2], True
				else:
					out.append(f"hold {key} 4" if key and not fighting else "wait 4")
				done += 4
				self.actors(area)
			self.marker(f"watch:{a[0]}:end")
		elif op in ("note", "setup"):
			pass
		elif op in EXT:
			EXT[op](self, step)
		else:
			raise SystemExit(f"{self.sc.name}:{step.line}: no remake translation for '{step.text}'")


def run_sample(snap: Path, script: Path, log: Path, saves: Path, seed: int, max_frames: int, window: bool, cwd: Path, dev: bool = False):
	shutil.rmtree(saves, ignore_errors=True)
	saves.mkdir(parents=True)
	env = dict(os.environ, PATH=f"{Path.home() / '.dotnet'}:{os.environ['PATH']}", DOTNET_ROOT=str(Path.home() / ".dotnet"))
	cmd = ["dotnet", str(snap / "bin/Psiv.Sample.dll"), "--script", str(script), "--data", str(snap / "data/game_full"),
		"--assets", str(snap / "assets"), "--saves", str(saves), "--seed", str(seed)]
	cmd += ["--window", "--mute", "--window-size", "320x224"] if window else ["--frames", str(max_frames)]
	cmd += ["--dev"] if dev else []
	with open(log, "w") as f:
		if window:
			subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, env=env, cwd=cwd, check=False)
			return
		# headless, the sample plays on to its frame count after the script's last line: stop it at the end marker
		proc = subprocess.Popen(cmd, stdout=f, stderr=subprocess.STDOUT, env=env, cwd=cwd)
		while proc.poll() is None:
			time.sleep(0.4)
			with open(log, "rb") as r:
				r.seek(max(0, os.path.getsize(log) - 4000))
				if b"@@end'" in r.read():
					proc.terminate()
					proc.wait()


RECORD = re.compile(r"^\[(\d+)\] ", re.M)
TRACE_RE = re.compile(r"^" + "  ".join(f"{k}=(?P<{k}>.*?)" for k in TRACE) + r"$", re.S)


def records(text: str):
	"""(frame, body) for every log record; a record runs to the next line that starts with a frame number."""
	starts = [(m.start(), m.end(), int(m.group(1))) for m in RECORD.finditer(text)]
	for i, (s, e, f) in enumerate(starts):
		end = starts[i + 1][0] if i + 1 < len(starts) else len(text)
		yield f, text[e:end].rstrip("\n")


def strip_tags(text: str) -> list[str]:
	return [line.strip() for line in re.sub(r"\{[^}]*\}", "", text).split("\n") if line.strip()]


def parse_windows(value: str):
	out = []
	for part in value.split(", "):
		m = re.match(r"(\S+) (-?\d+) (-?\d+) (\d+)x(\d+)$", part)
		if m:
			out.append([m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5))])
	return out


def parse(log_text: str, tracks: dict[str, str]):
	"""The log as events, marker frames, and the state at each marker."""
	events, markers, last, state = [], {}, {}, {}
	at_marker, statuses, dumps, audio, actors_at, shots = None, {}, {}, [], {}, {}

	def emit(f, k, v):
		events.append({"f": f, "k": k, "v": v})

	def change(key, value):
		if last.get(key) != value:
			last[key] = value
			return True
		return False

	for f, body in records(log_text):
		if body.startswith("trace| "):
			m = TRACE_RE.match(body[7:])
			if not m:
				continue
			s = dict.fromkeys(ALL_PROBES, "-") | m.groupdict()
			state = s
			at_marker = None
			if s["leader"] != "-":
				area, x, y = s["leader"].split()
				if change("map", area):
					emit(f, "map", area)
				if s["leaderpos"] != "-" and change("pos", s["leaderpos"]):
					px, py = (float(v) for v in s["leaderpos"].split())
					emit(f, "pos", [px, py, int(x), int(y)])
			text = strip_tags(s["pagetext"]) if s["pagetext"] != "-" else []
			if change("text", (tuple(text), s["speaker"], s["lineportrait"])):
				if last.get("typed"):
					emit(last["typed"][1], "typed", last["typed"][0])
				emit(f, "text", {"lines": text, "speaker": s["speaker"], "portrait": s["lineportrait"], "page": s["dialoguepage"]})
				# a page is whole on the last frame its reveal count grew (the frame it appeared on if it never did),
				# as the original's page is the frame its last character is drawn on
				last["typed"] = [f, f] if text else None
			# the reveal's pace: characters added by a growth of the count over the frames since the one before, where one or
			# two came at a time and at most 6 frames apart, as compare.py measures the original's: a page that is whole and
			# waits for Confirm counts nothing (the count is the whole line's, so it stays below it there)
			if s["reveal"] != "-":
				shown, whole = (int(v) for v in s["reveal"].split("/"))
				prev = last.get("reveal")
				grew = last.get("grew")
				if prev is not None and prev[2] == s["pagetext"] and 0 < shown - prev[0] <= 2 and prev[0] < whole:
					if grew is not None and grew[1] == s["pagetext"] and f - grew[0] <= 6:
						rate = last.setdefault("rate", [0, 0])
						rate[0] += shown - prev[0]
						rate[1] += f - grew[0]
				if prev is None or shown != prev[0] or prev[2] != s["pagetext"]:
					last["grew"] = (f, s["pagetext"])
				if prev is not None and prev[2] == s["pagetext"] and shown > prev[0] and last.get("typed"):
					last["typed"][1] = f
				last["reveal"] = (shown, f, s["pagetext"])
			if change("win", s["windows"]):
				emit(f, "win", parse_windows(s["windows"]))
			if change("music", s["music"]):
				emit(f, "snd", "music:" + tracks.get(s["music"], s["music"]) if s["music"] != "-" else "stop:music")
				emit(f, "music_id", s["music"])
			if change("party", s["party"]):
				emit(f, "party", [p.strip().lower() for p in s["party"].split(",") if p.strip()])
			for key in ("panels", "pictures", "dialogue", "camera", "battlephase", "battlemenu", "shown", "selected", "battlelog"):
				if change(key, s[key]):
					emit(f, key, s[key])
		elif body.startswith("FAIL: "):
			m = re.search(r"expected it to hold '@@([^']+)'", body)
			if m:
				at_marker = m.group(1)
				markers[at_marker] = f
				kind = at_marker.split(":")[0]
				if kind == "mark":
					shots[at_marker[5:]] = {"state": dict(state), "screen": last.get("screen"), "mode": last.get("mode", "field"), "frame": f}
				if kind in ("mark", "watch", "step"):
					emit(f, kind, at_marker.split(":", 1)[1].split(":") if kind == "watch" else (int(at_marker[5:]) if kind == "step" else at_marker[5:]))
				continue
			# (the sample writes these two numbers in the machine's locale: a decimal comma on some)
			m = re.search(r": (\S+) is drawn at (-?[\d.,]+) (-?[\d.,]+)", body)
			if m:
				x, y = float(m.group(2).replace(",", ".")), float(m.group(3).replace(",", "."))
				if change(("actor", m.group(1)), (x, y)):
					emit(f, "actor", [m.group(1), x, y])
				if at_marker and at_marker.startswith("mark:"):
					actors_at.setdefault(at_marker[5:], {})[m.group(1)] = [x, y]
				continue
			emit(f, "fail", body[6:])
		elif body.startswith("screen: "):
			emit(f, "screen", body[8:])
			mode = mode_of(body[8:], last.get("mode"))
			if change("mode", mode):
				emit(f, "mode", mode)
			last["screen"] = body[8:]
		elif body.startswith("notice: "):
			emit(f, "notice", body[8:])
		elif body.startswith("action: "):
			emit(f, "action", body[8:])
		elif body.startswith("line: "):
			emit(f, "line", body[6:])
		elif body.startswith("audio| "):
			words = body[7:].split()
			if words[0] == "cue" and tracks.get(words[1], words[1]) != "silence":
				emit(f, "snd", "sfx:" + tracks.get(words[1], words[1]))
				emit(f, "cue_id", words[1])
			elif words[0] != "cue":
				emit(f, "audio", body[7:])
		elif body.startswith("cmd| ") and at_marker and at_marker.startswith(("mark:", "status:")):
			statuses.setdefault(at_marker.split(":", 1)[1], []).append(body[5:])
		elif body.startswith("| ") and at_marker and at_marker.startswith("mark:"):
			dumps.setdefault(at_marker[5:], []).append(body[2:])
		elif body.startswith("screenshot: "):
			pass
	if last.get("typed"):
		emit(last["typed"][1], "typed", last["typed"][0])
	if last.get("rate", [0, 0])[1]:
		emit(0, "reveal_rate", round(last["rate"][0] * 1000 / (last["rate"][1] * FRAME_MS), 1))
	return events, markers, shots, statuses, dumps, actors_at


def cost(lines: list[str]) -> int:
	"""An upper bound of the frames a script takes."""
	total = 0
	for line in lines:
		w = line.split()
		if w[0] in ("wait", "hold", "padhold"):
			total += int(w[-1])
		elif w[0] in ("press", "pad"):
			total += 2 * (int(w[2]) if len(w) > 2 else 1)
		elif w[0] in ("pressuntil", "paduntil"):
			total += int(w[3]) + 2
		elif w[0] in ("waitstate", "waitstatehas"):
			total += int(w[1]) + 1
		elif w[0] in ("shot", "click", "clickcell"):
			total += 2
	return total


def status(lines: list[str]):
	"""`cmd status` output: the lineup's numbers, the money and the items."""
	out = {"stats": {}, "money": None, "items": []}
	for line in lines:
		m = re.match(r"\s*(\S+) Lv(\d+) HP (\d+)/(\d+) TP (\d+)/(\d+) EXP (\d+)", line)
		if m:
			out["stats"][m.group(1).lower()] = {"level": int(m.group(2)), "exp": int(m.group(7)), "hp": int(m.group(3)), "max_hp": int(m.group(4)),
				"tp": int(m.group(5)), "max_tp": int(m.group(6))}
		m = re.match(r"\s*Money (\d+)\. Items: (.*)\.$", line)
		if m:
			out["money"] = int(m.group(1))
			out["items"] = [] if m.group(2) == "none" else m.group(2).split(", ")
		m = re.match(r"Mode (\w+), (.*) \((\d+),(\d+)\) facing (\w+)", line)
		if m:
			out["facing"] = m.group(5)
	return out


def banner_press(pressed: list, at: list, events: list, skip: int) -> list:
	"""A run of presses through an announced arrival: the original's presses, one every 20 frames whatever is up, take its
	place-name window down once it has been up 6 frames (Win_PlaceName), which ends the field's hold before the map's
	events; the remake's (`pressuntil ... Field`) wait while its field screen holds, so pass 1 let the hold run out. One
	press goes where the area banner is up `skip` milliseconds after the area change (game.json `arrive_hold_skip_ms`),
	and the presses pass 1 made after the hold ran out (its event's first line) move up as many places as the press
	saved."""
	def last(kind, f):
		return next((e["v"] for e in reversed(events) if e["k"] == kind and e["f"] <= f), None)
	count = len(at) - 1
	banner = [at[j] is not None and last("screen", at[j]) in (None, "Field") and any(w[0] == "field/banner" for w in last("win", at[j]) or [])
		for j in range(count)]
	first = next((j for j in range(count) if banner[j] and (at[j] - next((e["f"] for e in reversed(events) if e["k"] == "map" and e["f"] <= at[j]), at[j])) * 16 >= skip), None)
	if first is None:
		return pressed
	end = next((j for j in range(first + 1, count) if at[j] is not None and last("screen", at[j]) not in (None, "Field")), first + 1)
	padded = pressed + [False] * (count - len(pressed))
	out = padded[:first] + [True] + padded[end:]
	while out and not out[-1]:
		out.pop()
	return out


def supported(snap: Path):
	"""Newer samples list their script verbs and probes (`--capabilities`) and refuse the rest: trace only what is listed."""
	global TRACE, TRACE_RE, MAPHOLD
	dll = snap / "bin/Psiv.Sample.dll"
	if "--capabilities".encode("utf-16-le") not in dll.read_bytes():
		return
	env = dict(os.environ, PATH=f"{Path.home() / '.dotnet'}:{os.environ['PATH']}", DOTNET_ROOT=str(Path.home() / ".dotnet"))
	try:
		listed = subprocess.run(["dotnet", str(dll), "--capabilities", "--data", str(snap / "data/game_full"), "--assets", str(snap / "assets")],
			capture_output=True, text=True, env=env, timeout=60).stdout
	except subprocess.TimeoutExpired:
		return
	words = set(re.findall(r"[A-Za-z_][\w.]*", listed))
	if len(words) < 20:
		return
	MAPHOLD = "maphold" in words
	dropped = [k for k in TRACE if k not in words]
	if dropped:
		print(f"  this sample does not list the probes {', '.join(dropped)}: not traced", file=sys.stderr)
		TRACE = [k for k in TRACE if k in words]
		TRACE_RE = re.compile(r"^" + "  ".join(f"{k}=(?P<{k}>.*?)" for k in TRACE) + r"$", re.S)


def window_sync(headless: str, drawn: str) -> dict:
	"""Whether the window run of a script went the way its headless run did: the notices of both from the first
	checkpoint on, in order, and how many frames apart the same notice falls, counted from that checkpoint (a setup
	waits on the game, so its length may differ; a line's frame is the last stamped one)."""
	def notices(text):
		out, frame, start = [], 0, None
		for line in text.split("\n"):
			m = re.match(r"\[(\d+)\] ", line)
			if m:
				frame, line = int(m.group(1)), line[m.end():]
			if start is None and "@@mark:" in line:
				start = frame
			if start is not None and line.startswith("notice: "):
				out.append((frame - start, line[8:68]))
		return out
	a, b = notices(headless), notices(drawn)
	first = next((f"at frame {x[0]} the headless run has `{x[1]}`, the window run `{y[1]}` (frame {y[0]})" for x, y in zip(a, b) if x[1] != y[1]), None)
	if first is None and len(a) != len(b):
		extra = (a[len(b):] or b[len(a):])[0]
		first = f"the {'headless' if len(a) > len(b) else 'window'} run goes on with `{extra[1]}` at frame {extra[0]}"
	drift = max((abs(x[0] - y[0]) for x, y in zip(a, b) if x[1] == y[1]), default=0)
	return {"same": first is None, "first": first, "drift": drift, "notices": len(a)}


def play(name: str, out: Path, snap: Path, window: bool, reparse: bool = False, classic: bool = False):
	supported(snap)
	sc = scenario.load(name)
	out = out / sc.name
	(out / "shots/pages").mkdir(parents=True, exist_ok=True)
	orig = json.loads((out / "orig.json").read_text()) if (out / "orig.json").exists() else None
	areas = snap / "data/game_full/areas"
	manifest = json.loads((snap / "assets/assets.json").read_text())
	tracks = {e["id"]: Path(e["file"]).stem for e in manifest.get("audio", []) if "file" in e}

	# pass 1: every run of presses long enough, to learn which of them press. A walk into a random battle is not
	# harmless past its end, so each one is cut to its length and the pass played again, one at a time.
	if not reparse:
		for old in (out / "shots").rglob("*.remake.png"):       # a headless run must not read an earlier window run's shots
			old.unlink()
	enc, events, markers, shots = {}, [], {"end": 0}, {}
	for _ in range(0 if reparse else 24):
		first = Build(sc, orig, None, areas, enc, classic)
		(out / "pass1.txt").write_text("\n".join(first.lines) + "\n")
		run_sample(snap, out / "pass1.txt", out / "pass1.log", out / "saves", sc.seed, cost(first.lines) + 50, False, out, sc.dev)
		log = (out / "pass1.log").read_text(errors="replace")
		events, markers, shots, *_ = parse(log, tracks)
		todo = sorted((k for k in list(first.enc_loops) + list(first.until) if k not in enc), key=int)
		if not todo:
			break
		key = todo[0]
		if key in first.until:
			# presses up to the words: as many as were made before the state first had them
			count, what = first.until[key]
			at = {markers[f"it:{key}:{j}"]: j for j in range(count) if f"it:{key}:{j}" in markers}
			# (parts joined by `&` all have to be in the state: a window and no page up, `dialoguepage=- reveal=-`)
			wants = [re.sub(r"[^a-z0-9]+", " ", w.lower()).strip() for w in what.split("&")]
			seen = {}       # press -> its frame's traced state and drawn text
			for f, body in records(log):
				if f in at and body.startswith(("trace|", "| ")):
					seen[at[f]] = seen.get(at[f], "") + " " + re.sub(r"[^a-z0-9]+", " ", re.sub(r"\{[^}]*\}", " ", body).lower())
			enc[key] = next((j for j in sorted(seen) if all(w in seen[j] for w in wants)), count)
			if enc[key] == count:
				print(f"  {sc.name}: the remake never showed `{what}` in {count} presses (step {key})", file=sys.stderr)
			continue
		start = markers.get(f"it:{key}:0", 0)
		battle = next((e["f"] for e in events if e["k"] == "screen" and e["v"] == "Battle" and e["f"] >= start), None)
		enc[key] = sum(1 for j in range(first.enc_loops[key]) if battle is None or markers.get(f"it:{key}:{j}", 1 << 30) < battle)
		if battle is None:
			print(f"  {sc.name}: no battle started in the remake's encounter walk (step {key})", file=sys.stderr)
	if "end" not in markers:
		print(f"  {sc.name}: pass 1 did not reach the end of the script", file=sys.stderr)
	learned = {"areas": {}, "field_marks": {}, "line_marks": {}}
	skip = json.loads((snap / "data/game_full/game.json").read_text()).get("arrive_hold_skip_ms", 0)
	for key, count in ({} if reparse else first.loops).items():
		at = [markers.get(f"it:{key}:{j}") for j in range(count)] + [markers.get(f"loopend:{key}")]
		pressed = [at[j] is not None and at[j + 1] is not None and at[j + 1] - at[j] > sum(LOOP_WAIT) + 1 for j in range(count)]
		while pressed and not pressed[-1]:
			pressed.pop()
		learned[key] = banner_press(pressed, at, events, skip) if skip else pressed
	area = None
	if reparse:
		markers, events, shots = {}, [], {}
	by_frame = sorted(((f, m) for m, f in markers.items()), key=lambda p: p[0])
	maps = [(e["f"], e["v"]) for e in events if e["k"] == "map"]
	for f, m in by_frame:
		area = next((a for mf, a in reversed(maps) if mf <= f), None)
		learned["areas"][m] = area
	for mark, s in shots.items():
		learned["field_marks"][mark] = s["screen"] == "Field"
		learned["line_marks"][mark] = s["screen"] == "Dialogue"

	# pass 2: the presses that happened, and nothing else that waits on the game except walks
	if not reparse:
		final = Build(sc, orig, learned, areas, enc, classic)
		(out / "remake.txt").write_text("\n".join(final.lines) + "\n")
		run_sample(snap, out / "remake.txt", out / "remake.log", out / "saves", sc.seed, cost(final.lines) + 50, False, out, sc.dev)
	if window:
		run_sample(snap, out / "remake.txt", out / "window.log", out / "saves_window", sc.seed, 0, True, out, sc.dev)
	events, markers, shots, statuses, dumps, actors_at = parse((out / "remake.log").read_text(errors="replace"), tracks)
	marks, order = {}, []
	for mark, s in shots.items():
		st, snapshot = s["state"], {"frame": s["frame"], "screen": s["screen"], "mode": s["mode"]}
		if st.get("leader", "-") != "-":
			area, x, y = st["leader"].split()
			px, py = (float(v) for v in st["leaderpos"].split()) if st["leaderpos"] != "-" else (None, None)
			snapshot["area"] = area
			snapshot["leader"] = {"px": [px, py], "cell": [int(x), int(y)]}
		else:
			snapshot["area"] = None
		snapshot["party"] = [p.strip().lower() for p in st.get("party", "").split(",") if p.strip()]
		snapshot["text_drawn"] = dumps.get(mark, [])
		snapshot["page"] = strip_tags(st["pagetext"]) if st.get("pagetext", "-") != "-" else []
		snapshot["windows_named"] = parse_windows(st.get("windows", ""))
		snapshot["music_id"] = st.get("music")
		snapshot["music"] = tracks.get(st.get("music"), st.get("music")) if st.get("music", "-") != "-" else None
		snapshot["actors"] = actors_at.get(mark, {})
		snapshot["panels"], snapshot["pictures"], snapshot["dialogue_at"] = st.get("panels"), st.get("pictures"), st.get("dialogue")
		if mark in statuses:
			snapshot.update(status(statuses[mark]))
		shot = out / f"shots/{mark}.remake.png"
		if shot.exists():
			snapshot["shot"] = f"shots/{mark}.remake.png"
			rgb = screen.load(shot, "remake")
			vehicle = "_vehicle/" in st.get("windows", "")  # a vehicle battle's layouts; their windows have a fill of their own
			snapshot["text"], snapshot["windows"] = screen.text_lines(rgb), screen.windows(rgb, vehicle=vehicle)
		marks[mark] = snapshot
		order.append(mark)
	total = markers.get("end", max((e["f"] for e in events), default=0))
	head = (out / "remake.log").read_text(errors="replace")[:4000]
	crash = re.search(r"Unhandled exception\. (.{0,220})|(Could not execute[^\n]{0,120})", head)
	result = {"side": "remake", "scenario": sc.name, "fps": 1000 / FRAME_MS, "frames": total, "events": events, "marks": marks,
		"marks_order": order, "markers": markers, "reached_end": "end" in markers,
		"crash": (crash.group(1) or crash.group(2)).split("\n")[0] if crash else None}
	if any(m.get("shot") for m in marks.values()) and (out / "window.log").exists():
		result["window_sync"] = window_sync((out / "remake.log").read_text(errors="replace"), (out / "window.log").read_text(errors="replace"))
	(out / "remake.json").write_text(json.dumps(result))
	print(f"{sc.name}: {total} frames, {len(events)} events, {len(marks)} marks, end reached: {'end' in markers} -> {out / 'remake.json'}")
	return result


def main():
	ap = argparse.ArgumentParser()
	ap.add_argument("scenario")
	ap.add_argument("--out", default=str(ROOT / "source-material/import/parity/runs"))
	ap.add_argument("--snap", default=str(ROOT / "source-material/import/parity/snap"))
	ap.add_argument("--window", action="store_true", help="play the final script in a window as well, for the screenshots")
	ap.add_argument("--classic", action="store_true", help="scripted keys through the sample's classic field input")
	ap.add_argument("--reparse", action="store_true", help="read the last run's remake.log again (and with --window, only play the window pass)")
	args = ap.parse_args()
	play(args.scenario, Path(args.out), Path(args.snap), args.window, args.reparse, args.classic)


if __name__ == "__main__":
	main()
