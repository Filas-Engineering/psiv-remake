"""Compares what orig.py and remake.py observed for a scenario and lists every difference.

    ~/tools/venv/bin/python -I tools/import/parity/compare.py SCENARIO [--out DIR]

Reads OUT/SCENARIO/orig.json and remake.json, writes OUT/SCENARIO/findings.json: a list of
{"scenario", "check", "where", "severity", "owner", "title", "orig", "remake", "repro", "cause"}.
report.py turns the findings of every scenario into REPORT.md.

Times are compared in milliseconds (the original's frames at 59.92 a second, the sample's at 16 ms). Both runs
confirm text the same way (a press every 20 frames while something waits on it), so a scene's length can be compared.
"""
import argparse
import difflib
import json
import re
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
import causes  # noqa: E402
import scenario  # noqa: E402
import screen  # noqa: E402

SEVERITY = {"blocker": 0, "major": 1, "minor": 2, "cosmetic": 3}


def slug(text: str) -> str:
	return re.sub(r"[^a-z0-9]+", "_", str(text).lower()).strip("_")[:48] or "all"


# Field object routines that are people the remake stands as actors: townspeople (803C wanders, 8088 walks its row),
# Hahn by the basement, a shopper. Any other object the original lists (a keeper behind a counter, 8108, which the
# remake draws as an actor in one place and as a picture of the map in another) pairs with an actor on its cell.
PEOPLE = {"803C", "8040", "804C", "8038", "8068", "806C", "8088", "813C"}
ROAMS = {"803C", "8088"}
NOTICE = re.compile(r"Autosaved|^\(.*\)\.?$|\[area banner\]|joins the party|leaves the party|^You arrive|^New job|^Bought \d|^Sold \d|no way there|^Enter +[a-z]+$|^DEV( +marked)?$|Developer tools|^\.\.\.$")


def norm(text: str) -> str:
	return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def similar(a: str, b: str) -> float:
	return difflib.SequenceMatcher(None, norm(a), norm(b)).ratio()


def one_box(box, rects) -> list:
	"""The rectangles (x, y, w, h) inside `box` that read as that one box of fill in the pixels: those that touch or
	overlap each other as drawn, joined, and together span it. A rectangle inside the box that touches none of them is a
	window of its own (a list over a big frame), not part of the box. Empty when no such group spans the box."""
	inside = [r for r in rects if r[0] >= box[0] and r[1] >= box[1] and r[0] + r[2] <= box[0] + box[2] and r[1] + r[3] <= box[1] + box[3]]
	touch = lambda p, q: p[0] <= q[0] + q[2] and q[0] <= p[0] + p[2] and p[1] <= q[1] + q[3] and q[1] <= p[1] + p[3]       # noqa: E731
	groups = []
	for r in inside:
		joined = [g for g in groups if any(touch(r, s) for s in g)]
		groups = [g for g in groups if g not in joined] + [[r] + [s for g in joined for s in g]]
	for g in groups:
		if len(g) >= 2 and min(r[0] for r in g) == box[0] and min(r[1] for r in g) == box[1] \
				and max(r[0] + r[2] for r in g) == box[0] + box[2] and max(r[1] + r[3] for r in g) == box[1] + box[3]:
			return g
	return []


def growing(part, whole) -> bool:
	"""`part` (x, y, w, h) is `whole` part of the way through opening from its middle: the same rows, centered in it."""
	return part != whole and part[1] == whole[1] and part[3] == whole[3] and part[0] >= whole[0] and part[0] + part[2] <= whole[0] + whole[2] \
		and abs(2 * part[0] + part[2] - 2 * whole[0] - whole[2]) <= 16


def nested_on_edge(inner, outer) -> bool:
	"""`inner` (x, y, w, h) lies inside `outer` and ends on one of its edges."""
	ix, iy, iw, ih = inner
	ox, oy, ow, oh = outer
	if not (ix >= ox and iy >= oy and ix + iw <= ox + ow and iy + ih <= oy + oh):
		return False
	return ix == ox or iy == oy or ix + iw == ox + ow or iy + ih == oy + oh


class Side:
	def __init__(self, data: dict):
		self.d = data
		self.ms = 1000 / data["fps"]
		self.events = data["events"]
		self.remake = data["side"] == "remake"

	def of(self, kind):
		return [e for e in self.events if e["k"] == kind]

	def t(self, frame) -> float:
		return frame * self.ms

	def unmeasured(self, start, end) -> float:
		"""Milliseconds between two frames that a step of the measurement's own took (ext_battle.py's walk into the
		original's random battle, which the remake does not play), to leave out of the stretch's length."""
		return sum(max(0, min(end, e["v"][1]) - max(start, e["v"][0])) for e in self.of("unmeasured")) * self.ms

	def span(self, start, end):
		return [e for e in self.events if start <= e["f"] <= end]

	def watch(self, name):
		at = {e["v"][1]: e["f"] for e in self.of("watch") if e["v"][0] == name}
		return (at.get("start"), at.get("end"))

	def music_list(self, as_music=()):
		"""Tracks in order. `as_music`: names the other side plays as music, which this side may play as a cue (a fanfare)."""
		out = []
		for e in self.of("snd"):
			kind, _, name = e["v"].partition(":")
			name = name.removeprefix("sfx_")
			if (kind == "music" or (kind == "sfx" and name in as_music)) and (not out or out[-1] != name):
				out.append(name)
		return out

	def sfx(self, as_music=()):
		out = {}
		for e in self.of("snd"):
			name = e["v"][4:].removeprefix("sfx_")
			if e["v"].startswith("sfx:") and name not in as_music:
				out[name] = out.get(name, 0) + 1
		return out

	def pages(self):
		"""Text pages in order: {"f", "lines", "windows", "area", "shot", "boxed"}."""
		if not self.remake:
			return self.orig_pages()
		out, wins, area = [], [], None
		texts = self.of("text")
		brief = {e["f"] for e, n in zip(texts, texts[1:]) if n["f"] - e["f"] <= 1}       # the unpaged line, up for one frame
		# a page's time is the frame it is whole (remake.py's `typed`), as the original's is the frame its last character
		# is drawn on; "shown" is the frame it appeared on
		typed = {e["v"]: e["f"] for e in self.of("typed")}
		for e in self.events:
			if e["k"] == "win":
				wins = e["v"]
				if out and "end" not in out[-1]:
					out[-1]["windows"] = [w for w in wins if w[0].startswith("dialogue/")]
					out[-1]["boxed"] = out[-1]["boxed"] or any(w[0] == "dialogue/box" for w in wins)
			elif e["k"] == "map":
				area = e["v"]
			elif e["k"] == "text" and not e["v"]["lines"] and out:
				out[-1].setdefault("end", e["f"])
			elif e["k"] == "text" and e["v"]["lines"] and e["f"] not in brief:
				if out and out[-1]["lines"] != e["v"]["lines"]:
					out[-1].setdefault("end", e["f"])
				if out and out[-1]["lines"] == e["v"]["lines"]:
					out[-1]["portrait"] = e["v"]["portrait"]
					out[-1]["f"] = max(out[-1]["f"], typed.get(e["f"], e["f"]))
					continue
				out.append({"f": typed.get(e["f"], e["f"]), "shown": e["f"], "lines": e["v"]["lines"], "speaker": e["v"]["speaker"], "portrait": e["v"]["portrait"], "area": area,
					"windows": [w for w in wins if w[0].startswith("dialogue/")], "boxed": any(w[0] == "dialogue/box" for w in wins)})
		return out

	def mode_at(self, frame):
		mode = "field"
		for e in self.of("mode"):
			if e["f"] > frame:
				break
			mode = e["v"]
		return mode

	def orig_pages(self):
		"""The glyph match's text states that are whole: not one still being typed, not what a scroll leaves for a few frames."""
		shots = {tuple(p["lines"]): p["shot"] for p in self.d.get("pages", [])}
		states, wins, area = [], [], None
		def encloses(box, inner):
			return box[0] <= inner[0] and box[1] <= inner[1] and inner[0] + inner[2] <= box[0] + box[2] and inner[1] + inner[3] <= box[1] + box[3]
		for e in self.events:
			if e["k"] == "win":
				# a menu's windows that come to touch read as one box around them all (the Ice Digger's refusal typed in the
				# item menu's message window joins it to the item list and the party window): still those windows
				if not (len(e["v"]) == 1 and len(wins) > 1 and all(encloses(e["v"][0], w) for w in wins)):
					wins = e["v"]
			elif e["k"] == "map":
				area = e["v"]
			elif e["k"] == "text":
				states.append({"f": e["f"], "lines": e["v"], "windows": wins, "area": area})
		out = []
		for prev, st, nxt in zip([None] + states[:-1], states, states[1:] + [None]):
			lines = st["lines"]
			if not lines or self.d["marks"] and st["f"] < 0:
				continue
			if nxt is not None and "\n".join(nxt["lines"]).startswith("\n".join(lines)) and nxt["lines"] != lines:
				continue          # still being typed
			if out and all(any(x in y and x != y for y in out[-1]["lines"]) or x in out[-1]["lines"] for x in lines) and len(lines) <= len(out[-1]["lines"]):
				continue          # a scroll's leftover of the page before
			if out and out[-1]["lines"] == lines:
				continue
			if not self.text_windows(st["windows"]) or self.mode_at(st["f"]) != "field":
				continue          # a menu, a shop or a battle: their text is compared at the checkpoints
			typed = prev is not None and prev["lines"] and "\n".join(lines).startswith("\n".join(prev["lines"])) and prev["lines"] != lines
			if nxt is not None and nxt["f"] - st["f"] <= 12 and len(lines) == 1 and len(lines[0]) < 16 and not typed:
				continue          # a hyphenated line's tail as it scrolls (a short page typed out to its end is a page however soon it goes)
			st = dict(st, shot=shots.get(tuple(lines)), boxed=any(w[1] >= 144 and w[2] >= 200 for w in st["windows"]))
			out.append(st)
		return out

	@staticmethod
	def text_windows(wins) -> bool:
		"""The windows of a line of the story: none (a picture's text), or one window with at most small ones above it that
		hold no text (a speaker's portrait, the pictures of a scene drawn in window frames)."""
		if len(wins) <= 1:
			return True
		low = max(wins, key=lambda w: (w[1], w[2]))
		return all(w is low or (w[2] <= 64 and w[3] <= 64 and w[1] + w[3] <= low[1]) for w in wins)

	def transcript(self):
		"""Every line shown, in order; a page that scrolls repeats its last line as the next page's first."""
		out = []
		for p in self.pages():
			lines = list(p["lines"])
			while lines and out and lines[0] in out[-2:]:
				lines.pop(0)
			out += lines
		return out

	def leader_track(self, start, end):
		"""[(frame, x, y)] in pixels."""
		return [(e["f"], e["v"][0], e["v"][1]) for e in self.span(start, end) if e["k"] == "pos"]

	def actor_tracks(self, start, end):
		out = {}
		for e in self.span(start, end):
			if e["k"] == "actor":
				if self.remake:
					out.setdefault(e["v"][0], []).append((e["f"], e["v"][1] * 16, e["v"][2] * 16))
				elif e["v"][1] is not None:
					out.setdefault(e["v"][0], []).append((e["f"], e["v"][2], e["v"][3]))
		return out


class Compare:
	def __init__(self, name: str, out: Path):
		self.name, self.out = name, out / name
		self.o = Side(json.loads((self.out / "orig.json").read_text()))
		self.r = Side(json.loads((self.out / "remake.json").read_text()))
		self.findings = []
		self.failed, self.universe, self.notices = set(), [], []
		self.shifts = {}
		self.ignore = scenario.load(name).ignore
		self.dev = scenario.load(name).dev
		self._cycles, self.cycled_px = None, {}
		self._moving, self.moving_px = {}, {}
		self.skipped = {}       # check id -> why it could not be compared in this run

	def ident(self, check, key) -> str:
		return f"{self.name}/{check}/{slug(key)}"

	def add(self, check, where, title, orig, remake, severity=None, owner=None, cause=None, sheet=None, key=None):
		"""A difference. Its id is the scenario, the check and a key that does not change from run to run (the
		checkpoint's or the stretch's name, or what the caller gives where the place holds numbers or text)."""
		if check in self.ignore:
			return
		if key is None:
			key = re.sub(r"^(mark|watch|in) ", "", where) or "all"
		fid = self.ident(check, key)
		if any(f["id"] == fid for f in self.findings):
			return
		self.failed.add(fid)
		self.failed.add(self.ident(check, "all") if check in ("text", "page.box", "page.lines", "page.area") else fid)
		rule = causes.lookup(check, title, where, self.name, f"{orig} {remake}")
		self.findings.append({"id": fid, "scenario": self.name, "check": check, "where": where, "title": title, "orig": orig, "remake": remake,
			"severity": severity or rule["severity"], "owner": owner or rule["owner"], "cause": cause or rule["cause"],
			"repro": f"tools/import/parity/run.py {self.name}" + (f" (at {where})" if where else ""), "sheet": sheet})

	# --- checkpoints -------------------------------------------------------------
	def marks(self):
		for name in self.o.d["marks_order"]:
			a, b = self.o.d["marks"][name], self.r.d["marks"].get(name)
			where = f"mark {name}"
			if b is None:
				self.add("mark.missing", where, "The remake's run has no such checkpoint", a["mode"], "not reached")
				continue
			if a["mode"] != b["mode"]:
				self.add("mark.mode", where, "Different game mode", a["mode"], f"{b['mode']} (screen {b['screen']})")
			if a.get("area") != b.get("area") and not (a["mode"] == "title" and b["mode"] == "title"):       # at the title the sample still names the last area
				self.add("mark.area", where, "Different area", a.get("area"), b.get("area"))
			la, lb = a.get("leader"), b.get("leader")
			# A wandering person on the cell a walk aimed at stops the remake's leader a cell short: where the people are
			# is random on both sides, so the place and the view of this checkpoint say nothing in this run.
			blocked = bool(la and lb and a.get("area") == b.get("area") and la["cell"] != lb["cell"]
				and abs(la["cell"][0] - lb["cell"][0]) + abs(la["cell"][1] - lb["cell"][1]) == 1
				and any(n.startswith("obj.") and [round(x), round(y)] == la["cell"] for n, (x, y) in b.get("actors", {}).items()))
			if blocked:
				for k in ("mark.leader", "mark.followers", "mark.npcs", "shot"):
					self.skipped[self.ident(k, name)] = f"a wandering person stood on the walk's target cell {la['cell']}"
			elif la and lb and a.get("area") == b.get("area") and la["cell"] != lb["cell"]:
				self.add("mark.leader", where, "The leader stands on another cell", la["cell"], lb["cell"])
			if a["mode"] == "field" and a["party"] != b["party"]:
				self.add("mark.party", where, "Different party or party order", a["party"], b["party"])
			ta = a["text"]
			tb = b.get("text") if "text" in b else b.get("text_drawn", [])
			tb = [y for y in tb if "no way there" not in y]       # the second click of a walk's translation, already there
			only_a = [x for x in ta if not any(similar(x, y) > 0.9 or norm(x) in norm(y) for y in tb)]
			# (a line still being revealed on one side is the same line: the reveal's pace is the timing.text check's)
			only_b = [y for y in tb if not any(similar(x, y) > 0.9 or norm(y) in norm(x) or len(norm(x)) >= 4 and norm(y).startswith(norm(x)) for x in ta)]
			if "text" not in b:
				# headless, the sample's draw list has a number and its unit, a name and its price as items of their own
				drawn = {w for y in tb for w in norm(y).split()}
				# and a label and its number in two items where the original's pixels run them together (a two-digit level
				# right after LV is read as one word, `LV28`)
				def covered(w):
					return w in drawn or any(w[:i] in drawn and w[i:] in drawn for i in range(1, len(w)))
				only_a = [x for x in only_a if not all(covered(w) for w in norm(x).split())]
				# and the party window's HP and TP digits, which the reader of the original's pixels does not know
				read = {w for x in ta for w in norm(x).split()}
				only_b = [y for y in only_b if not (norm(y) and (set(norm(y).split()) <= read or norm(y).replace(" ", "").isdigit()))]
				# and a lone letter: the reader of the original's pixels takes runs of two glyphs or more (the macro
				# list's slot letters A to H, each alone on its row)
				only_b = [y for y in only_b if len(norm(y).replace(" ", "")) > 1]
			# the sample's arrival banner is the area's name
			place = norm((b.get("area") or "").replace("_", " "))
			only_b = [y + " [area banner]" if place and len(norm(y)) > 3 and place.startswith(norm(y)) else y for y in only_b]
			# the sample's notices wrap and are cut with dots in their box: a line that is a piece of one the session sent is a notice
			said = self.said()
			def notice(y):
				piece = norm(y.rstrip(".… "))
				return bool(NOTICE.search(y)) or (len(piece) >= 4 and piece in said)
			self.notices += [y for y in only_b if notice(y)] if not blocked else []       # (the prompt to talk to who is in the way)
			only_b = [y for y in only_b if not notice(y)]
			if only_a or only_b:
				self.add("mark.text", where, "Different text on screen", only_a or "(all of the original's is there)", only_b or "(nothing more)")
			if "windows" in b:
				wa, wb = [tuple(w) for w in a["windows"]], [tuple(w) for w in b["windows"]]
			else:
				wa = [tuple(w) for w in a["windows"]]
				# headless: the rectangles the sample names, less a portrait's frame (no box of fill in the original's pixels;
				# a cutscene's portrait window, beside its lines, is no box either)
				wb = [tuple(w[1:]) for w in b.get("windows_named", []) if w[3] * w[4] < 320 * 224 and w[3] > 16
					and not w[0].endswith(("/keeper", "/portrait", "/portrait_cutscene"))]
				# and windows that touch are one box of fill in the original's pixels
				for w in [w for w in wa if w not in wb]:
					parts = one_box(w, wb)
					if parts:
						wb = [x for x in wb if x not in parts] + [w]
				# as is a window inside one the original shows that ends on that window's frame (a YES / NO over the bottom
				# rows of a list): its fill joins the outer window's
				wb = [w for w in wb if not any(o != w and o in wa and nested_on_edge(w, o) for o in wb)]
				# and a box inside a picture the sample draws over the screen (a scene's framed panels: the ending's sword
				# and the sky of its last pictures) that it names no window for: the picture's own pixels, which the window
				# run reads on both sides and finds the same boxes in
				pictures = [tuple(w[1:]) for w in b.get("windows_named", []) if w[0].endswith("/picture")] if b.get("pictures", "-") != "-" else []
				wa = [w for w in wa if w in wb or not any(w[0] >= p[0] and w[1] >= p[1] and w[0] + w[2] <= p[0] + p[2]
					and w[1] + w[3] <= p[1] + p[3] for p in pictures)]
			named = {tuple(w[1:]): w[0] for w in b.get("windows_named", [])}
			# Two windows that touch read as one box of fill in the pixels (the interaction prompt over a message):
			# such a box is taken apart by the rectangles the sample says it drew.
			for w in [w for w in wb if w not in wa and w not in named]:
				parts = one_box(w, [r for r in named if r[2] * r[3] < 320 * 224])
				if parts:
					wb = [x for x in wb if x != w] + parts
			prompts = [r for r, n in named.items() if n.startswith("field/prompt")]
			furniture = [w for w in wb if w not in wa and (named.get(w, "").startswith(("field/toasts", "field/banner", "field/prompt")) or (w[1] == 168 and w[3] == 40 and w not in named)
				or (w[1] == 56 and w[3] == 24)
				# the prompt over a notice that is fading out: no longer named, its box still in the pixels
				or any(w[:3] == r[:3] and w[3] == r[3] + 40 for r in prompts))]
			self.notices += [f"{named.get(w, 'notice box')} {list(w)}" for w in furniture] if not blocked else []
			wb = [w for w in wb if w not in furniture]
			# a window caught opening or closing on one side (Window_Draw grows it from its middle, as the layouts' do) is
			# the same window as the whole one the other side shows
			for w in [w for w in wa if w not in wb]:
				whole = next((r for r in wb if r not in wa and (growing(w, r) or growing(r, w))), None)
				if whole:
					wb = [x for x in wb if x != whole] + [w]
			if a["mode"] != "title" and sorted(wa) != sorted(wb):
				self.add("mark.windows", where, "Different windows open", [list(w) for w in sorted(set(wa) - set(wb))] or "(none that the remake lacks)",
					[f"{named.get(w, 'window')} {list(w)}" for w in sorted(set(wb) - set(wa))] or "(none that the original lacks)")
			if a.get("music") != "?" and (a.get("music") or None) != (b.get("music") or None):
				self.add("mark.music", where, "Different music playing", a.get("music"), f"{b.get('music')} ({b.get('music_id')})")
			if b.get("stats"):
				for who, sa in a["stats"].items():
					sb = b["stats"].get(who)
					if sb is None:
						continue
					# after a random battle the two runs took different hits: only what a battle cannot roll is compared
					fought = any(e["k"] == "mode" and e["v"] == "battle" and e["f"] < a["frame"] for e in self.o.events)
					# Experience is not compared: the original's number is the total, the session's `status` gives what was
					# earned within the level (Alys's 2,457 reads 0). To put back when the engine shows totals.
					keys = ("level", "max_hp", "max_tp") if fought else ("level", "hp", "max_hp", "tp", "max_tp")
					bad = {k: (sa[k], sb[k]) for k in keys if sa[k] != sb[k]}
					if bad:
						# a start value that is off shows at every checkpoint: reported once
						self.add("mark.stats", where, f"{who.capitalize()}'s numbers differ", {k: v[0] for k, v in bad.items()}, {k: v[1] for k, v in bad.items()},
							key=f"{who}_exp" if set(bad) == {"exp"} else None)
				if b.get("money") is not None and a["money"] != b["money"]:
					self.add("mark.money", where, "Different money", a["money"], b["money"])
				if len(a["items"]) != sum(int(i.rsplit(" x", 1)[1]) for i in b.get("items", [])):
					self.add("mark.items", where, "Different number of items carried", a["items"], b.get("items"))
			if la and lb and a.get("area") == b.get("area") and not blocked:
				self.followers(where, a, b)
				self.npcs(where, a, b)
			if b.get("shot") and a.get("shot") and not blocked:
				self.shot(where, self.out / a["shot"], self.out / b["shot"], a, b)

	def said(self) -> str:
		if not hasattr(self, "_said"):
			self._said = " | ".join(norm(e["v"]) for e in self.r.of("notice"))
		return self._said

	def followers(self, where, a, b):
		lead = a["leader"]["px"]
		# (a member standing on the leader's own cell is not drawn by the sample, and hidden behind the leader in the original)
		fa = [(f["name"], f["px"][0] - lead[0], f["px"][1] - lead[1]) for f in a.get("followers", []) if f["px"] != lead]
		lb = b["leader"]["cell"]
		# in party order, as the original's follower objects are: the sample lists its actors in an order of its own
		actors = b.get("actors", {})
		fb = [(n, round((actors[n][0] - lb[0]) * 16), round((actors[n][1] - lb[1]) * 16)) for n in b["party"][1:]
			if n in actors and (round(actors[n][0]), round(actors[n][1])) != tuple(lb)]
		if len(fa) != len(fb):
			self.add("mark.followers", where, "Different number of party members drawn behind the leader",
				[f"{n} at {dx:+d},{dy:+d} px" for n, dx, dy in fa] or "none", [f"{n} at {dx:+d},{dy:+d} px" for n, dx, dy in fb] or "none")
			return
		for (n, dx, dy), (m, ex, ey) in zip(fa, fb):
			# which side of the leader depends on the last step taken; the distance does not
			if abs(abs(dx) + abs(dy) - abs(ex) - abs(ey)) > 8:
				self.add("mark.followers", where, f"{n.capitalize()} stands elsewhere behind the leader", f"{dx:+d},{dy:+d} px from the leader",
					f"{m} {ex:+d},{ey:+d} px from the leader")

	def npcs(self, where, a, b):
		# people within the screen around the leader on both sides (the remake's list holds everyone it places)
		def near(cell, lead):
			return abs(cell[0] - lead[0]) <= 9 and abs(cell[1] - lead[1]) <= 6
		# (only people have to be found: a chest, a boss's parts, a keeper the remake draws as a picture of the map need no actor)
		seen = [n for n in a.get("npcs", []) if near(n["cell"], a["leader"]["cell"]) and n["kind"] in PEOPLE]
		nb = {n: (round(p[0]), round(p[1])) for n, p in b.get("actors", {}).items() if n not in b["party"] and near((p[0], p[1]), b["leader"]["cell"])}
		# Wanderers (object $803C) are away from their home cells by now, which the entry on people walking about covers:
		# here each one only has to have somebody within its range. Everything else has to stand within a cell.
		# A person at the edge of the view on one side is past it on the other after a random step, so each one seen is
		# looked for among everyone the other side places, and only those in view have to be found.
		everyone = {n: (round(p[0]), round(p[1])) for n, p in b.get("actors", {}).items() if n not in b["party"]}
		left, missing = dict(everyone), []
		for n in sorted(a.get("npcs", []), key=lambda n: (n["kind"] in ROAMS, n["kind"] not in PEOPLE)):
			reach = 5 if n["kind"] in ROAMS else 1
			within = [k for k, p in left.items() if abs(p[0] - n["cell"][0]) <= reach and abs(p[1] - n["cell"][1]) <= reach]
			if within:
				del left[min(within, key=lambda k: abs(left[k][0] - n["cell"][0]) + abs(left[k][1] - n["cell"][1]))]
			elif n in seen:
				missing.append(list(n["cell"]))
		left = {k: p for k, p in left.items() if k in nb}
		if missing or left:
			self.add("mark.npcs", where, "Different people or objects standing in the area", f"{len(seen)} objects; not in the remake at: {missing}",
				f"{len(nb)} drawn; not in the original at: {left}")

	def cycled(self, area) -> set:
		"""The colors an area's palette tracks step through (the asset manifest's `maps.areas[].palettes`), as the
		screenshots are normalized. A checkpoint finds the two games on different steps of a cycle."""
		if self._cycles is None:
			import numpy as np
			self._cycles = {}
			manifest = self.out.parent.parent / "snap/assets/assets.json"
			areas = json.loads(manifest.read_text()).get("maps", {}).get("areas", []) if manifest.exists() else []
			for entry in areas:
				colors = {c for t in entry.get("palettes", []) if len(t.get("steps", [])) > 1 for step in t["steps"] for c in step.values()}
				if colors:
					rgb = np.array([[int(c[i:i + 2], 16) for i in (1, 3, 5)] for c in sorted(colors)], dtype=np.uint8)
					self._cycles[entry["area"]] = {tuple(int(v) for v in row) for row in screen.normalize(rgb, "remake")}
		return self._cycles.get(area, set())

	def moving(self, area):
		"""What of an area plays on a clock or an offset of its own (the asset manifest's `maps.areas[]`): the frame
		runs' rectangles (belts, streamed tiles) and, where plane B is a scrolling layer, the ground picture's clear
		pixels it shows through, both in the area's pixels (16 a cell)."""
		if area not in self._moving:
			import numpy as np
			from PIL import Image
			snap_assets = self.out.parent.parent / "snap/assets"
			manifest = snap_assets / "assets.json"
			areas = json.loads(manifest.read_text()).get("maps", {}).get("areas", []) if manifest.exists() else []
			entry = next((e for e in areas if e["area"] == area), {})
			rects = [[c * 16 for c in r["cells"]] for r in entry.get("animated", []) if "cells" in r]
			clear = None
			if any(l.get("place", "back") == "back" for l in entry.get("layers", [])) and entry.get("image"):
				clear = np.asarray(Image.open(snap_assets / entry["image"]).convert("RGBA"))[..., 3] == 0
			self._moving[area] = (rects, clear)
		return self._moving[area]

	def shot(self, where, pa: Path, pb: Path, snap, other=None):
		a, b = screen.load(pa, "orig"), screen.load(pb, "remake")
		import numpy as np
		mask = np.zeros(a.shape[:2], bool)
		cam = snap.get("camera")
		if cam and snap.get("leader"):
			people = [snap["leader"]["px"]] + [f["px"] for f in snap.get("followers", [])] + [n["px"] for n in snap.get("npcs", [])]
			# and where the remake has its own (a wanderer is elsewhere on each side): a cell's pixel is a row under the original's
			people += [[round(x * 16), round(y * 16) - 16] for x, y in (other or {}).get("actors", {}).values()]
			for x, y in people:
				sx, sy = x - cam[0], y - cam[1]
				mask[max(sy - 24, 0):max(sy + 24, 0), max(sx - 12, 0):max(sx + 28, 0)] = True
		# the sample's prompt, arrival banner and notice box are one entry a scenario (notices), not a difference of every screen
		for name, x, y, w, h in (other or {}).get("windows_named", []):
			if name.startswith(("field/prompt", "field/banner", "field/toasts")):
				mask[max(y, 0):y + h, max(x, 0):x + w] = True
		if self.dev:
			mask[212:, :104] = True       # the developer badge's corner, where the badge is cut by the screen's edge and not read
		for it in screen.text_items(b):
			if it["text"].startswith("DEV"):
				mask[max(it["y"] - 8, 0):it["y"] + 16, max(it["x"] - 16, 0):it["x"] + 8 * len(it["text"]) + 16] = True
		# the red cursor blinks on both sides and a checkpoint finds each in its own phase: cursor red on one side over
		# window fill on the other is that, not a difference of the screen
		red = lambda im: (im[..., 0] > 180) & (im[..., 2] < 120) & (im[..., 0].astype(int) - im[..., 2] > 100)       # its red and its highlight  # noqa: E731
		fill = lambda im: (im[..., 0] < 30) & (im[..., 1] < 60) & (im[..., 2] > 80) & (im[..., 2] < 140)       # noqa: E731
		if a.shape == b.shape:
			mask |= (red(a) & fill(b)) | (red(b) & fill(a))
		# a pixel that is one of the area's cycled colors on both sides is the same water on another step
		colors = self.cycled((other or {}).get("area")) if snap["mode"] == "field" and a.shape == b.shape else set()
		if colors:
			keys = np.array(sorted(c[0] << 16 | c[1] << 8 | c[2] for c in colors))
			packed = lambda im: im[..., 0].astype(int) << 16 | im[..., 1].astype(int) << 8 | im[..., 2]       # noqa: E731
			other_step = np.isin(packed(a), keys) & np.isin(packed(b), keys) & ~mask & (np.abs(a.astype(int) - b.astype(int)).max(axis=-1) > 24)
			self.cycled_px[where] = int(other_step.sum())
			mask |= other_step
		# frame runs and scrolling layers: on another frame or offset when the two games took another path or time to
		# get here; counted per shot like the cycled colors
		if cam and snap["mode"] == "field" and a.shape == b.shape:
			rects, clear = self.moving((other or {}).get("area"))
			moving = np.zeros(a.shape[:2], bool)
			for x, y, w, h in rects:
				moving[max(y - cam[1], 0):max(y + h - cam[1], 0), max(x - cam[0], 0):max(x + w - cam[0], 0)] = True
			if clear is not None:
				hgt, wid = a.shape[:2]
				ys, xs = np.mgrid[0:hgt, 0:wid]
				wy, wx = ys + cam[1], xs + cam[0]
				inside = (wy >= 0) & (wy < clear.shape[0]) & (wx >= 0) & (wx < clear.shape[1])
				moving[inside] |= clear[wy[inside], wx[inside]]
			moving &= ~mask & (np.abs(a.astype(int) - b.astype(int)).max(axis=-1) > 24)
			if moving.any():
				self.moving_px[where] = int(moving.sum())
				mask |= moving
		d = screen.diff(a, b, mask)
		if d["share"] > 0.05 and snap["mode"] == "field":
			self.shifted(where, a, b)
		if d["share"] > 0.02:
			sheet = self.out / "diff" / f"{pa.stem.replace('.orig', '')}.png"
			screen.side_by_side(a, b, sheet, mask)
			note = f", {self.cycled_px[where]} px of cycled colors on another step left out" if self.cycled_px.get(where) else ""
			note += f", {self.moving_px[where]} px of frame runs and scrolling layers left out" if self.moving_px.get(where) else ""
			self.add("shot", where, "The screens differ outside the sprites", f"{d['share']:.0%} of the pixels{note}; {pa.relative_to(self.out)}",
				str(pb.relative_to(self.out)) + f", box {d['box']}", sheet=str(sheet.relative_to(self.out.parent.parent)))

	def shifted(self, where, a, b):
		"""A view that is the same picture moved: the camera centres on another point."""
		dx, dy, share = screen.best_shift(a, b)
		flat = float((abs(a[:152].astype(int) - b[:152].astype(int)).max(axis=-1) > 24).mean())
		if (dx or dy) and share < 0.5 * flat:
			self.shifts.setdefault((dx, dy), []).append((where, flat, share))
			return True
		return False

	def shift_findings(self):
		if self.shifts:
			rows = sorted(self.shifts.items(), key=lambda kv: -len(kv[1]))
			self.add("camera", "; ".join(f"{dx:+d},{dy:+d} px at {', '.join(w for w, _, _ in places[:4])}" for (dx, dy), places in rows),
				"The field is drawn shifted: the camera centres on another point", "the original's view is the remake's moved by " +
				", ".join(f"{dx:+d},{dy:+d} px ({len(places)} places)" for (dx, dy), places in rows),
				f"{rows[0][1][0][1]:.0%} of the field pixels differ as drawn, {rows[0][1][0][2]:.0%} once moved", key="view")

	# --- timelines ------------------------------------------------------------------
	def sequences(self):
		# an area passed through in a frame or two is never drawn (the import's opening registers the start town that way)
		def shown(side):
			maps = side.of("map")
			return [e["v"] for i, e in enumerate(maps) if i == 0 or i + 1 == len(maps) or maps[i + 1]["f"] - e["f"] > 2]
		ma, mb = shown(self.o), shown(self.r)
		if ma != mb:
			self.add("order.areas", "", "The areas come in another order", " > ".join(ma), " > ".join(mb))
		ua = self.o.music_list()
		ub = self.r.music_list(set(ua))
		if self.o.d["marks"] and any(m.get("music") == "?" for m in self.o.d["marks"].values()) or (ua and ua[0] in ub and not self.r.of("mark")[:0]):
			# a run from a state: what played before it is not known, so the lists are compared from the first track the original starts
			ub = ub[ub.index(ua[0]):] if ua and ua[0] in ub else (ub if ua else [])
		if ua != ub:
			self.add("order.music", "", "Different music, or music at other moments", " > ".join(ua) or "none", " > ".join(ub) or "none")
		sa, sb = self.o.sfx(), self.r.sfx(set(ua))
		off = [cue for cue in sorted(set(sa) | set(sb)) if sa.get(cue, 0) != sb.get(cue, 0)
			and abs(sa.get(cue, 0) - sb.get(cue, 0)) > max(1, 0.3 * sa.get(cue, 0)) or (not sa.get(cue) or not sb.get(cue)) and max(sa.get(cue, 0), sb.get(cue, 0)) >= 2]
		if off:
			self.add("sfx", ", ".join(off), "Sound effects are heard another number of times", {c: sa.get(c, 0) for c in off}, {c: sb.get(c, 0) for c in off}, key="counts")
		pa, pb = [e["v"] for e in self.o.of("party") if e["v"] and len(set(e["v"])) == len(e["v"])], [e["v"] for e in self.r.of("party") if e["v"]]
		# a lineup read again as it was (the console reset's power-on slots skipped between) is no change
		pa, pb = ([p for i, p in enumerate(x) if i == 0 or p != x[i - 1]] for x in (pa, pb))
		if pa != pb:
			self.add("order.party", "", "The party changes differently", " > ".join("+".join(p) for p in pa), " > ".join("+".join(p) for p in pb))

	def transcript(self):
		ta, tb = self.o.transcript(), self.r.transcript()
		sm = difflib.SequenceMatcher(None, [norm(x) for x in ta], [norm(x) for x in tb], autojunk=False)
		for op, i1, i2, j1, j2 in sm.get_opcodes():
			if op == "equal":
				continue
			xa, xb = ta[i1:i2], tb[j1:j2]
			# a line the glyph match read with holes (a sprite or a bright pixel under it) is the same line
			if len(xa) == len(xb) and all(similar(x, y) > 0.8 for x, y in zip(xa, xb)):
				continue
			if not xb and all(len(x) < 12 for x in xa):
				continue          # a scroll's fragments
			if not xa and all(len(y) < 16 for y in xb):
				continue          # a short line the original shows for less than the glyph match needs to call it a page
			if not xa and all(norm(y) in self.orig_lines() for y in xb):
				continue          # the original shows them in another window than the dialogue box (the guild's, under its header)
			if not xb and all(len(norm(x)) >= 4 and norm(x) in self.said() for x in xa):
				continue          # the remake shows them as notices (a chest's lines), which the notices check compares
			near = ta[i1 - 1] if i1 else (ta[i2] if i2 < len(ta) else "start")
			cause = None
			if xa and not xb:
				keys = self.string_keys(xa[0])
				cause = (f"The text table has the line ({', '.join(keys[:3])}) but nothing showed it on this route: look for the event that should `say`/`call` it "
					"(a `NOTE(dialogue)` or `NOTE(branch)` in events/import/handlers.ev marks what convert_events.py could not follow)." if keys
					else "The line is not in the text table as the original draws it (convert_text.py), or the glyph match misread it.")
			self.add("text", f"after '{near[:40]}'", "The original shows lines the remake does not" if xa and not xb else
				"The remake shows lines the original does not" if xb and not xa else "The lines shown differ", xa or "(nothing)", xb or "(nothing)", cause=cause, key=(xa or xb)[0][:40])

	def orig_lines(self) -> set:
		if not hasattr(self, "_orig_lines"):
			self._orig_lines = {norm(line) for e in self.o.of("text") for line in e["v"]}
		return self._orig_lines

	def string_keys(self, line: str) -> list[str]:
		if not hasattr(self, "strings"):
			path = self.out.parent.parent / "snap/data/game_full/text/en.strings"
			self.strings = [(k.strip(), norm(re.sub(r"\{[^}]*\}|\\n", " ", v))) for k, _, v in
				(row.partition("=") for row in path.read_text().splitlines() if "=" in row)] if path.exists() else []
		want = norm(line)
		return [k for k, v in self.strings if want and want in v]

	def pages(self):
		pa, pb = self.o.pages(), self.r.pages()
		used, pairs = set(), []
		for p in pa:
			best = None
			for j, q in enumerate(pb):
				if j in used:
					continue
				s = similar(" ".join(p["lines"][:2]), " ".join(q["lines"][:2]))
				if s > 0.75 and (best is None or s > best[0]):
					best = (s, j)
			if best:
				used.add(best[1])
				pairs.append((p, pb[best[1]]))
		self.page_pairs = pairs
		groups = {}
		for p, q in pairs:
			if p["boxed"] != q["boxed"]:
				groups.setdefault(("box", p["boxed"], q["boxed"]), []).append(p)
			if len(p["lines"]) != len(q["lines"]) and not (len(p["lines"]) < len(q["lines"])):
				groups.setdefault(("lines", len(p["lines"]), len(q["lines"])), []).append(p)
			if p.get("area") != q.get("area"):
				groups.setdefault(("area", p.get("area"), q.get("area")), []).append(p)
		self.page_shots(pairs, pb)
		for (kind, x, y), ps in groups.items():
			first = ps[0]["lines"][0][:40]
			where = f"page '{first}'" + (f" and {len(ps) - 1} more" if len(ps) > 1 else "")
			if kind == "box":
				self.add("page.box", where, "Text drawn straight over the picture in the original, inside the dialogue window in the remake" if not x
					else "Text inside a window in the original, without one in the remake", f"window: {x}; {ps[0].get('shot')}", f"window: {y}", key=first)
			elif kind == "lines":
				self.add("page.lines", where, "A screen of text holds another number of lines", f"{x} lines up together", f"{y} lines a page", key=first)
			else:
				self.add("page.area", where, "The line is shown in another area", x, y, key=first)

	def page_shots(self, pairs, pb):
		"""Each page both runs showed: the original's screenshot against the remake's shot taken while the page was up."""
		shots = sorted((f, m[5:]) for m, f in self.r.d.get("markers", {}).items() if m.startswith("shot:pages/"))
		rows = []
		for p, q in pairs:
			end = q.get("end", self.r.d["frames"])
			mine = [name for f, name in shots if q.get("shown", q["f"]) + 4 <= f < end and (self.out / f"shots/{name}.remake.png").exists()]
			if not p.get("shot") or not mine:
				continue
			a, b = screen.load(self.out / p["shot"], "orig"), screen.load(self.out / f"shots/{mine[-1]}.remake.png", "remake")
			d = screen.diff(a, b)
			if d["share"] > 0.05 and self.shifted(f"page '{p['lines'][0][:36]}'", a, b):
				sheet = self.out / "diff" / f"page_{len(rows):02d}_shifted.png"
				screen.side_by_side(a, b, sheet)
				continue
			if d["share"] > 0.05:
				sheet = self.out / "diff" / f"page_{len(rows):02d}.png"
				screen.side_by_side(a, b, sheet)
				rows.append((d["share"], p["lines"][0][:36], str(sheet.relative_to(self.out.parent.parent))))
		if rows:
			rows.sort(reverse=True)
			self.add("shot", f"{len(rows)} dialogue pages, the most different: '{rows[0][1]}'", "The screen behind or around a line of dialogue differs",
				"; ".join(f"'{n}' {s:.0%}" for s, n, _ in rows[:8]), "sheets (original | remake | difference): " + ", ".join(r[2] for r in rows[:8]), sheet=rows[0][2], key="pages")

	def durations(self):
		"""Stretches between sync points both runs have: area changes, pages, marks."""
		def points(side: Side):
			out, seen = [], {}
			# The original names the map only once the field runs: a load from a save (not a door, whose map is named
			# before its load) shows the map as its load ends, so its entry is taken from the load's start, where the
			# remake's (whose hold follows the area change) is.
			load, loaded = None, None      # the load under way, and (its start, the frame the field came back) once done
			for e in side.events:
				if e["k"] == "mode":
					loaded = (load, e["f"]) if e["v"] == "field" and load is not None else None
					load = e["f"] if e["v"] == "load_map" else None
				if e["k"] == "map":
					n = seen[e["v"]] = seen.get(e["v"], 0) + 1
					at = loaded[0] if loaded and loaded[1] == e["f"] else e["f"]
					out.append((f"enters {e['v']}" + (f" ({n})" if n > 1 else ""), side.t(at)))
				elif e["k"] == "mark":
					out.append((f"mark {e['v']}", side.t(e["f"])))
			return out
		first = min((f for m, f in self.r.d.get("markers", {}).items() if m.startswith("step:")), default=0)
		a = [p for p in points(self.o) if p[1] > 100 or p[0].startswith("mark")]              # not the area a state starts in
		b = {n: t for n, t in points(self.r) if t >= self.r.t(first) or n.startswith("mark")}   # nor the remake's setup
		seen = {}
		for p, q in self.page_pairs:
			# a line said twice ("What?") is two sync points, each paired with its own
			name = f"page '{p['lines'][0][:32]}'"
			n = seen[name] = seen.get(name, 0) + 1
			name += f" ({n})" if n > 1 else ""
			a.append((name, self.o.t(p["f"])))
			b[name] = self.r.t(q["f"])
		a.sort(key=lambda x: x[1])
		common = [(n, t, b[n]) for n, t in a if n in b]
		rows = []
		for (n0, t0, u0), (n1, t1, u1) in zip(common, common[1:]):
			da, db = t1 - t0 - self.o.unmeasured(t0 / self.o.ms, t1 / self.o.ms), u1 - u0
			if n0.startswith("mark title") or da < 0 or db < 0:
				continue
			if abs(da - db) > 1500 and (db < 0.6 * da or db > 1.6 * da):
				rows.append((abs(da - db), f"{n0} to {n1}", da, db))
		if rows:
			total_a, total_b = sum(r[2] for r in rows), sum(r[3] for r in rows)
			rows.sort(reverse=True)
			self.add("timing", f"{len(rows)} stretches, the largest: {rows[0][1]}", "Scenes run at another pace (same confirm cadence on both sides)",
				f"{total_a / 1000:.0f} s over these stretches: " + "; ".join(f"{n}: {da / 1000:.1f} s" for _, n, da, _ in rows[:10]),
				f"{total_b / 1000:.0f} s: " + "; ".join(f"{db / 1000:.1f} s" for _, _, _, db in rows[:10]), key="scenes")

	def reveal(self):
		# the original's pace: characters added by a text change over the frames it took, where one or two came at a time
		chars = frames = 0
		prev = None
		for e in self.o.of("text"):
			text = "".join(e["v"])
			if prev and text.startswith(prev[1]) and 0 < len(text) - len(prev[1]) <= 2 and e["f"] - prev[0] <= 6:
				chars += len(text) - len(prev[1])
				frames += e["f"] - prev[0]
			prev = (e["f"], text)
		rate = next((e["v"] for e in self.r.of("reveal_rate")), None)
		if frames > 60 and rate:
			orig = chars * 1000 / (frames * self.o.ms)
			if abs(orig - rate) > 0.2 * orig:
				self.add("timing.text", "", "Dialogue text appears at another pace", f"{orig:.0f} characters a second", f"{rate:.0f} characters a second")

	# --- watches -----------------------------------------------------------------------
	def watches(self):
		for name in dict.fromkeys(e["v"][0] for e in self.o.of("watch")):
			a0, a1 = self.o.watch(name)
			b0, b1 = self.r.watch(name)
			where = f"watch {name}"
			if b0 is None or b1 is None:
				self.add("mark.missing", where, "The remake's run has no such stretch", f"{(a1 - a0) * self.o.ms / 1000:.0f} s", "not reached")
				continue
			la, lb = self.o.leader_track(a0, a1), self.r.leader_track(b0, b1)
			moved_a = len({(x, y) for _, x, y in la}) > 2
			if moved_a or len({(x, y) for _, x, y in lb}) > 2:
				self.walk(where, la, lb, a0, b0, a1, b1)
			else:
				self.people(where, a0, a1, b0, b1)

	def speed(self, track, ms):
		"""Pixels a second while moving: the median over steps between consecutive frames that moved."""
		v = [(abs(x1 - x0) + abs(y1 - y0)) * 1000 / ((f1 - f0) * ms) for (f0, x0, y0), (f1, x1, y1) in zip(track, track[1:]) if f1 - f0 <= 2 and (x1, y1) != (x0, y0)]
		return statistics.median(v) if v else 0.0

	def walk(self, where, la, lb, a0, b0, a1, b1):
		va, vb = self.speed(la, self.o.ms), self.speed(lb, self.r.ms)
		da = abs(la[-1][1] - la[0][1]) + abs(la[-1][2] - la[0][2]) if la else 0
		db = abs(lb[-1][1] - lb[0][1]) + abs(lb[-1][2] - lb[0][2]) if lb else 0
		if va and vb and abs(va - vb) > 0.1 * va:
			self.add("walk.speed", where, "Walking speed differs", f"{va:.0f} px/s", f"{vb:.0f} px/s")
		if la and lb:
			ta, tb = (la[0][0] - a0) * self.o.ms, (lb[0][0] - b0) * self.r.ms
			if abs(ta - tb) > 70:
				self.add("timing.input", where, "The first step starts another time after the direction is pressed", f"{ta:.0f} ms", f"{tb:.0f} ms")
		# followers: how far behind the leader each party member ends, and whether it moved at all
		fa = {k: v for k, v in self.o.actor_tracks(a0, a1).items() if k in (1, 2, 3, 4)}
		party = [e["v"] for e in self.r.events if e["k"] == "party" and e["f"] <= b1]
		ids = party[-1][1:] if party else []
		fb = {k: v for k, v in self.r.actor_tracks(b0, b1).items() if k in ids}
		# (a member the sample lists on the leader's own place all the way rides with it, aboard a vehicle: none is drawn; the
		# drawn leader may lead that place by up to a cell while it moves, but where it has stood still for a few frames a
		# member more than a few pixels from it walks on its own, as members gathering onto the leader do)
		def rides(v):
			def apart(f, x, y):
				_, lx, ly = min(lb, key=lambda p: abs(p[0] - f))
				still = not any(f - 4 < p[0] <= f for p in lb)
				return abs(x - lx) + abs(y - ly) > (4 if still else 16)
			return bool(lb) and not any(apart(f, x, y) for f, x, y in v)
		fb = {k: v for k, v in fb.items() if not rides(v)}
		moving_a = sum(1 for v in fa.values() if len({(x, y) for _, x, y in v}) > 1)
		moving_b = sum(1 for v in fb.values() if len({(x, y) for _, x, y in v}) > 1)
		if moving_a != moving_b:
			self.add("walk.followers", where, "Another number of party members follow the leader as it walks", f"{moving_a} follow", f"{moving_b} follow (party {party[-1] if party else []})")
		elif moving_a and la and lb:
			gap_a = sorted(abs(v[-1][1] - la[-1][1]) + abs(v[-1][2] - la[-1][2]) for v in fa.values() if len(v) > 1)
			gap_b = sorted(abs(v[-1][1] - lb[-1][1]) + abs(v[-1][2] - lb[-1][2]) for v in fb.values() if len(v) > 1)
			if any(abs(x - y) > 8 for x, y in zip(gap_a, gap_b)):
				self.add("walk.followers", where, "Followers trail at another distance", f"{gap_a} px behind", f"{[round(g) for g in gap_b]} px behind")

	def people(self, where, a0, a1, b0, b1):
		"""Who walks about while the party stands. The original only moves the people on screen, so the remake's are
		split by whether they are in view of the leader; how many move in a given half minute is chance on both sides."""
		def stats(tracks):
			out = {}
			for k, v in tracks.items():
				if len({(x, y) for _, x, y in v}) > 1:
					xs, ys = [x for _, x, _ in v], [y for _, _, y in v]
					out[k] = f"x {min(xs):.0f}..{max(xs):.0f}, y {min(ys):.0f}..{max(ys):.0f}"
			return out
		ta = {k: v for k, v in self.o.actor_tracks(a0, a1).items() if k >= 5}
		tb = {k: v for k, v in self.r.actor_tracks(b0, b1).items() if not str(k).isalpha()}
		lead = next(((x, y) for f, x, y in reversed(self.r.leader_track(0, b1))), None)
		# the original's test (FieldObj_OnScreenTest) passes a sprite from $60 to $1E0 across and $60 to $180 down: 32 pixels
		# past each edge of the 320x224 screen, which is centred on the leader
		in_view = {k: v for k, v in tb.items() if lead is None or (abs(v[0][1] - lead[0]) <= 160 + 32 and abs(v[0][2] - lead[1]) <= 112 + 32)}
		ma, mb, far = stats(ta), stats(in_view), stats({k: v for k, v in tb.items() if k not in in_view})
		seconds = (a1 - a0) * self.o.ms / 1000
		if bool(ma) != bool(mb):
			self.add("npc.moving", where, "People walk about in the original and stand still in the remake" if ma else "People walk about in the remake and stand still in the original",
				f"{len(ma)} move in {seconds:.0f} s (pixels): {ma}", f"{len(mb)} in view move: {mb}")
		if far:
			self.add("npc.offscreen", where, "People out of view walk in the remake; the original only moves those on screen", "none move out of view", f"{len(far)} move out of view: {far}")

	def scene_followers(self):
		"""In each area both runs pass through: do the party members behind the leader move when the leader does?"""
		def visits(side):
			# a visit ends the frame before the next area's: on that frame the party and the people are already the next area's
			maps = side.of("map")
			return [(e["v"], e["f"], (maps[i + 1]["f"] - 1 if i + 1 < len(maps) else side.d["frames"])) for i, e in enumerate(maps)]
		va, vb = visits(self.o), visits(self.r)
		taken = set()
		for area, a0, a1 in va:
			hit = next((j for j, (n, _, _) in enumerate(vb) if n == area and j not in taken), None)
			if hit is None:
				continue
			taken.add(hit)
			_, b0, b1 = vb[hit]
			lead_a = self.o.leader_track(a0, a1)
			if len({(x, y) for _, x, y in lead_a}) < 8:
				continue
			fa = {k: v for k, v in self.o.actor_tracks(a0, a1).items() if k in (1, 2, 3, 4) and len({(x, y) for _, x, y in v}) > 4}
			party = [e["v"] for e in self.r.events if e["k"] == "party" and e["f"] <= b1 and e["v"]]
			ids = party[-1][1:] if party else []
			tb = self.r.actor_tracks(b0, b1)
			fb = {k: v for k, v in tb.items() if k in ids and len({(x, y) for _, x, y in v}) > 1}
			if not party or len({(round(x), round(y)) for _, x, y in tb.get(party[-1][0], [])}) < 4:
				continue          # the remake's people were not sampled on this stretch (a walk between checkpoints)
			if len(fa) != len(fb):
				def path(v):
					return f"{v[0][1]:.0f},{v[0][2]:.0f} to {v[-1][1]:.0f},{v[-1][2]:.0f}"
				self.add("walk.followers", f"in {area}", "Party members that walk behind the leader in the original stay put (or are not drawn) in the remake" if len(fa) > len(fb)
					else "Party members walk in the remake that do not in the original",
					f"{len(fa)} follow: " + "; ".join(f"slot {k} px {path(v)}" for k, v in fa.items()),
					f"{len(fb)} of {ids} move; drawn: " + ("; ".join(f"{k} px {path(v)}" for k, v in tb.items()) or "nobody"))

	# --- battles ----------------------------------------------------------------------
	def battles(self):
		"""Battles are random on both sides, so what is compared is what a hit does: each party member's numbers as ranges,
		the reward lines, and whether a battle happened at all."""
		# (actor 0's rises before any command are the formation's hit points being set as the battle loads, no blow)
		hits = [e for e in self.o.of("battle") if all(abs(v) < 1000 for v in e["v"]["change"].values())
			and not (e["v"]["actor"] == 0 and all(v > 0 for v in e["v"]["change"].values()))]
		logs = [e["v"] for e in self.r.of("battlelog") if e["v"]]
		# the remake's log starts over with each battle: one final log a battle
		fights = [v for v, nxt in zip(logs, logs[1:] + [""]) if not nxt.startswith(v[:60]) or len(nxt) < len(v)]
		lines = [x.strip() for v in fights for x in v.split(" | ")]
		# the formation's names (ui.battle.log.enemies) are no blow: a battle left at its first command shows only them, as
		# the original's has no HP change
		if all(x.startswith("Enemies: ") for x in lines):
			lines = []
		if not hits and not lines:
			return
		# a battle in which no HP changes on either side (Zio's first: every blow evaded, his own turns a barrier and a
		# wait) leaves the original nothing to record, and the remake's log no line of damage or recovery
		if not hits and not any(re.search(r"\btakes \d+ damage|\brecovers\b|\bfalls\b|\brevived?\b", x) for x in lines):
			return
		if bool(hits) != bool(lines):
			self.add("battle.missing", "", "A battle is fought on one side only", f"{len(hits)} HP changes", f"{len(lines)} log lines")
			return
		party = [e["v"] for e in self.o.of("party") if e["v"]]
		names = party[-1] if party else []
		# A random battle draws one of an area's formations on each side: what a hit does and what a win pays are only
		# compared when both fought the same enemies (a scenario's `samebattle` step makes the remake fight the original's).
		self.same_enemies = self.same_formations(fights)
		if not self.same_enemies:
			return
		by_a, by_b, attacker = {}, {}, None
		# The blow that fells an enemy is the full roll in the original (its HP goes under zero) and the HP that was left
		# in the remake's log: it is left out on both sides. In the original it is the last hit each enemy takes in a battle.
		fights_a, mode = [], None
		for e in self.o.events:
			if e["k"] == "mode":
				if e["v"] == "battle" and mode != "battle":
					fights_a.append(e["f"])
				mode = e["v"]
		felled = {}
		for h in hits:
			battle = max((f for f in fights_a if f <= h["f"]), default=0)
			for target, v in h["v"]["change"].items():
				if target.startswith("enemy") and v < 0:
					felled[(battle, target)] = h["f"]
		for h in hits:
			who = names[h["v"]["actor"] - 1] if 1 <= h["v"]["actor"] <= len(names) else "enemy"
			battle = max((f for f in fights_a if f <= h["f"]), default=0)
			by_a.setdefault(who, []).extend(-v for target, v in h["v"]["change"].items() if v < 0 and felled.get((battle, target)) != h["f"])
		mine = {p for e in self.r.of("party") for p in e["v"]}
		for line, after in zip(lines, lines[1:] + [""]):
			m = re.match(r"(.+?) uses (\S+)", line)
			if m:
				attacker = m.group(1).lower() if m.group(1).lower() in mine else "enemy"
			m = re.match(r"(.+?) takes (\d+) damage", line)
			# the blow that fells its target is logged as the HP that was left, not as what the hit would do
			if m and attacker and not after.endswith("falls."):
				by_b.setdefault(attacker, []).append(int(m.group(2)))

		def rng(v):
			return f"{sorted(v)}" if v else "no hit"
		rows = [(who, by_a.get(who, []), by_b.get(who, [])) for who in dict.fromkeys(list(by_a) + list(by_b))]
		# an enemy's hit depends on whom it picked: only compared over four hits or more on each side
		bad = [r for r in rows if min(len(r[1]), len(r[2])) >= (4 if r[0] == "enemy" else 2)
			and abs(statistics.median(r[1]) - statistics.median(r[2])) > max(2, 0.35 * statistics.median(r[1]))]
		if bad:
			self.add("battle.damage", ", ".join(r[0] for r in bad), "A fighter's hits land in another range",
				"; ".join(f"{who}: {rng(a)}" for who, a, _ in rows), "; ".join(f"{who}: {rng(b)}" for who, _, b in rows), key="battle")
		# rewards, battle by battle in order: the original's result window against the remake's outcome line
		# The original shares the total among the members standing at the end (Battle_VictoryMessage counts the slots
		# whose status has neither dead bit and divides, rounding down): the remake's total is divided by the original's
		# count of standing members, read from its last party numbers before the window, so a member who fell on one
		# side only does not change what the converted enemies pay.
		won, last, stat = [], None, {}
		for e in self.o.events:
			if e["k"] == "stat":
				stat = e["v"]
				continue
			if e["k"] != "text":
				continue
			m = re.search(r"Each got (\d+) EXP.*?(\d+) meseta!", " ".join(e["v"]))
			pair = (int(m.group(1)), int(m.group(2))) if m else None
			if pair and pair != last:
				standing = sum(1 for v in stat.values() if 0 < v.get("hp", 0) < 0xFFFF) if stat else len(names)
				won.append((pair[0], pair[1], max(standing, 1)))
			last = pair
		paid = [(int(m.group(1)), int(m.group(2))) for v in fights for m in [re.search(r"(\d+) experience, (\d+) money", v)] if m]
		bad = [(i + 1, a, b) for i, (a, b) in enumerate(zip(won, paid)) if a[0] != b[0] // a[2] or a[1] != b[1]]
		if bad:
			self.add("battle.reward", "", "A battle's reward differs", "; ".join(f"battle {i}: each of {a[2]} got {a[0]} EXP, {a[1]} meseta" for i, a, _ in bad),
				"; ".join(f"battle {i}: {b[0]} experience for {a[2]}, {b[1]} money" for i, a, b in bad))

	def same_formations(self, fights) -> bool:
		mine = [sorted(re.sub(r" [A-Z]$", "", n).lower() for n in m.group(1).split(", ")) for v in fights for m in [re.match(r"Enemies: (.*?)\.( \||$)", v)] if m]
		named = [sorted(n.replace("_", " ") for n in e["v"].get("enemies", [])) for e in self.o.of("formation")]
		if named and len(named) == len(mine):
			return named == [[n.replace("-", " ").replace("_", " ") for n in group] for group in mine] or all(set(a) == set(b) for a, b in zip(named, mine))
		# no formation record: the enemy names the original's battle screens showed
		shown = norm(" ".join(l for e in self.o.of("text") for l in e["v"]))
		return bool(mine) and all(norm(n)[:8] in shown for group in mine for n in group)

	def encounter_rate(self) -> list[str]:
		"""Random battles per step over the scenario's `rollwalk` stretches (ext_battle.py): the cells the leader entered
		on the field and the battles that started from it, on each side. The rolls are random on both, so the rates are
		compared with a tolerance of three standard errors of their difference. Returns the ids it checks."""
		walks = {s.index for s in scenario.load(self.name).steps if s.words[0] == "rollwalk"}
		if not walks:
			return []

		def count(side: Side):
			inside, mode, cell, steps, gaps, since = False, None, None, 0, [], 0
			for e in side.events:
				if e["k"] == "step":
					inside = e["v"] in walks
				elif e["k"] == "mode":
					if inside and mode == "field" and e["v"] in ("load_battle", "battle"):
						gaps.append(since)
						since = 0
					mode = e["v"]
				elif e["k"] == "pos":
					# the original's are pixels, the remake's pixels then the cell
					v = e["v"]
					now = (int(v[0]) // 16, int(v[1]) // 16) if len(v) == 3 else (v[2], v[3])
					if inside and mode == "field" and cell is not None and now != cell:
						steps += 1
						since += 1
					cell = now
			return steps, gaps

		(sa, ga), (sb, gb) = count(self.o), count(self.r)
		if not sa or not sb:
			return []
		pa, pb = len(ga) / sa, len(gb) / sb
		pooled = (len(ga) + len(gb)) / (sa + sb)
		if abs(pa - pb) > 3 * (pooled * (1 - pooled) * (1 / sa + 1 / sb)) ** 0.5:
			def show(steps, gaps):
				rate = f"1 in {steps / len(gaps):.0f}" if gaps else "none"
				return f"{len(gaps)} battles in {steps} steps ({rate}); steps to each: {gaps}"
			self.add("encounter.rate", "", "Random battles come at another rate per step", show(sa, ga), show(sb, gb), key="rate")
		return [self.ident("encounter.rate", "rate")]

	def run(self):
		if not self.r.d.get("reached_end", True):
			crash = self.r.d.get("crash")
			self.add("run", "", "The sample stopped with an exception" if crash else "The remake's script did not reach its end", "ended",
				crash or "stuck: see runs/%s/remake.log" % self.name, key="end")
		sync = self.r.d.get("window_sync")
		if sync and (not sync["same"] or sync["drift"] > 4):
			self.add("run", "", "In a window the same presses play another way than headless", "one script, two runs of the sample",
				sync["first"] or f"the same notices up to {sync['drift']} frames apart", severity="major", owner="sample/engine", key="window",
				cause="The screenshots are of the window run, the other checks of the headless run of the same script: the sample has to play both alike. "
				"Seen so far: the opening's `place chaz 35 0 27` right after the warp into Chaz's house is not shown in a window (the leader is drawn at the "
				"warp's spawn 34,29 and walks from there), so the scene's first walk ends 8 frames sooner and later presses land on other pages.")
		self.marks()
		self.sequences()
		self.transcript()
		self.pages()
		self.durations()
		self.reveal()
		self.watches()
		self.scene_followers()
		self.battles()
		self.rate_ids = self.encounter_rate()
		self.shift_findings()
		if self.notices:
			self.add("notices", "", "The remake shows notices and banners the original does not", "none",
				sorted(set(re.sub(r"\d+", "N", n) for n in self.notices))[:12], key="all")
		self.findings.sort(key=lambda f: (SEVERITY[f["severity"]], f["check"]))
		(self.out / "findings.json").write_text(json.dumps(self.findings, indent="\t"))
		(self.out / "checks.json").write_text(json.dumps(self.checks(), indent="\t"))
		# per screenshot, the differing pixels left out as cycled colors on another step
		(self.out / "cycled.json").write_text(json.dumps(self.cycled_px, indent="\t"))
		(self.out / "moving.json").write_text(json.dumps(self.moving_px, indent="\t"))
		return self.findings

	def checks(self) -> dict:
		"""Every check this scenario makes, by id: "fail" with the finding's owner and severity, or "pass".
		A check is listed only where both runs gave it something to compare."""
		ids = [self.ident("run", "end")]
		o, r = self.o.d, self.r.d
		for name in o["marks_order"]:
			a, b = o["marks"][name], r["marks"].get(name)
			kinds = ["mark.missing"]
			if b is not None:
				kinds += ["mark.mode", "mark.area", "mark.text", "mark.windows"]
				same = a.get("area") == b.get("area") and a.get("leader") and b.get("leader")
				kinds += ["mark.leader", "mark.followers", "mark.npcs"] if same else []
				kinds += ["mark.party"] if a["mode"] == "field" else []
				kinds += ["mark.music"] if a.get("music") != "?" else []
				kinds += ["mark.stats", "mark.money", "mark.items"] if b.get("stats") else []
				kinds += ["shot"] if a.get("shot") and b.get("shot") else []
			ids += [self.ident(k, name) for k in kinds]
		for name in dict.fromkeys(e["v"][0] for e in self.o.of("watch")):
			a0, a1 = self.o.watch(name)
			moved = len({(x, y) for _, x, y in self.o.leader_track(a0, a1)}) > 2
			ids += [self.ident(k, name) for k in (("walk.speed", "walk.followers", "timing.input") if moved else ("npc.moving", "npc.offscreen"))]
		ids += [self.ident(k, "all") for k in ("order.areas", "order.music", "order.party", "notices")]
		ids += [self.ident("sfx", "counts"), self.ident("timing", "scenes")]
		if self.o.pages():
			ids += [self.ident(k, "all") for k in ("text", "page.box", "page.lines", "page.area", "timing.text")]
		if any(m.get("shot") for m in r["marks"].values()):
			ids += [self.ident("camera", "view"), self.ident("shot", "pages")]
		if r.get("window_sync"):
			ids += [self.ident("run", "window")]
		if self.o.of("battle"):
			ids += [self.ident("battle.missing", "all")]
			ids += [self.ident("battle.damage", "battle"), self.ident("battle.reward", "all")] if getattr(self, "same_enemies", False) else []
		ids += getattr(self, "rate_ids", [])
		by_id = {f["id"]: f for f in self.findings}
		out = {}
		for i in dict.fromkeys(ids + [f["id"] for f in self.findings]):
			f = by_id.get(i)
			if f:
				out[i] = {"status": "fail", "check": f["check"], "severity": f["severity"], "owner": f["owner"], "title": f["title"]}
			elif i in self.skipped:
				out[i] = {"status": "skip", "check": i.split("/")[1], "title": self.skipped[i]}
			elif i not in self.failed and i.split("/")[1] not in self.ignore:
				out[i] = {"status": "pass", "check": i.split("/")[1]}
		return out


def main():
	ap = argparse.ArgumentParser()
	ap.add_argument("scenario")
	ap.add_argument("--out", default=str(ROOT / "source-material/import/parity/runs"))
	args = ap.parse_args()
	found = Compare(args.scenario, Path(args.out)).run()
	for f in found:
		print(f"[{f['severity']:8}] {f['check']:16} {f['where'][:44]:44} {f['title']}\n{'':10} original: {str(f['orig'])[:150]}\n{'':10} remake:   {str(f['remake'])[:150]}")
	print(f"{args.scenario}: {len(found)} differences")


if __name__ == "__main__":
	main()
