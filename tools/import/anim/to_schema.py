"""Convert animations.json to the sample's battle animation scripts (docs/battle-animation.md, as built).

    ~/tools/venv/bin/python -I tools/import/anim/to_schema.py [--assets DIR] [--data GAME_DATA]

Reads source-material/import/anim/(animations.json, sheets.json), the converted core data (`--data`'s) and the
art import's asset directory (its figures, which the recorded pictures are matched against), and writes beside the
recordings:

    battle_animation.json         settings, weapon_classes, placements, select, scripts, figures, numbers, transitions
    battle_animation.assets.json  what install.py adds to the asset directory: one effect per recorded sheet, and per
                                  figure the recorded pictures to append and the poses the scripts play
    battle_animation.report.json  coverage, and what the schema could not take: per script and in total
    ability_map.json              build.py's map again, from --data's core ids

animations.json stays the source of truth; this file only re-expresses it, frame for frame, at the original's
59.92 Hz. Phases follow the recording: `forward` until the name window opens, `banner` until the first effect,
`effect` until the first hit, `result` until the last number closes, `back` until the next turn.
"""
import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from build import ability_map  # noqa: E402
from sheetlib import FigureSheet, SheetCache, hex_level  # noqa: E402

ROOT = HERE.parents[2]
OUT = ROOT / "source-material/import/anim"
GAME = ROOT / "source-material/import/game_full"
RATE = 59.92            # NTSC Genesis frames a second: the recordings' frame
GROUND = 120            # the enemies' ground row on the 320x224 screen
MIDDLE = 160            # the acting member's column centre
PARTY_FOOT = 168
MAX_KEYS = 64
MAX_OFFSETS = 600
PHASES = ["forward", "banner", "animate", "effect", "result", "back"]
GENERATED = {"slash", "burst", "nova", "ring_status", "ring_stat", "ring_cure", "motes_heal", "motes_revive", "motes_item", "shield",
	"motes_join", "ring_merge", "nova_transform", "mark_defeat"}
ASSET = 100000          # a recovered picture: the art import's frame ASSET + N
DAMP = 0.25             # the reduced flash damping the built-in policy gives figures
# The recorded sounds of a miss and an enemy's death are the sample's `miss` and `enemy_down` event cues (the audio
# import gives them these files): a take has them only when it had that event, so they play when it happens. And a
# script that plays the file of another event cue itself (`critical` is the slasher's whoosh, `hit` the sword's) turns
# that cue off.
EVENT_SOUNDS = {"sfx_attack_miss", "sfx_enemy_killed"}
# Sound_Index values $FB to $FE are the driver's stop commands (music, sound effects, all), not sounds to play.
DRIVER_COMMANDS = range(0xFB, 0xFF)
# CloseRangeWpns_SoundIndexes: the sounds of the weapons BattleObj_ClsRngAttackTrail swings.
CLOSE_RANGE_SOUNDS = {"sfx_sword", "sfx_rod", "sfx_claw"}
SCRIPT_EVENT_CUES = {"sfx_slasher": "critical", "sfx_sword": "hit", "sfx_recovery": "heal", "sfx_buff_cast": "status"}
NUMBER_KINDS = ["damage", "critical", "weak", "resisted", "immune", "heal", "tp", "revive", "felled"]


def snake(name: str) -> str:
	"""`sfx_EnemyAttack3` -> `sfx_enemy_attack3`, as the audio import names cues."""
	head, _, rest = name.partition("_")
	rest = re.sub(r"(?<=[a-z0-9])([A-Z])", r"_\1", rest)
	return f"{head}_{rest}".lower().strip("_")


def pose_name(sid: str, role: str) -> str:
	return re.sub(r"[^a-z0-9_]", "_", f"a_{sid}_{role}".lower())


def runs_at(runs, t, default=None):
	"""The value of `[[frame, value], ...]` change keys at frame t."""
	v = default
	for f, x in runs:
		if f > t:
			break
		v = x
	return v


def frames_ms(seq):
	"""[(frames, index)] -> manifest frames and ms, each boundary at the nearest millisecond of 59.92 Hz frames."""
	frames, ms, cum, last = [], [], 0, 0
	for n, idx in seq:
		if n <= 0:
			continue
		cum += n
		edge = round(cum * 1000 / RATE)
		if frames and frames[-1] == idx:
			ms[-1] += edge - last
		else:
			frames.append(idx)
			ms.append(max(1, edge - last))
		last = edge
	return {"frames": frames, "ms": ms}


class Converter:
	def __init__(self, assets: Path, data: Path = GAME):
		self.anims = json.loads((OUT / "animations.json").read_text())["animations"]
		self.sheets = json.loads((OUT / "sheets.json").read_text())["sheets"]
		game = json.loads((data / "game.json").read_text())
		core = (data / game["core_data"]).resolve()
		# The ids move with each battle import (an enemy's action slots carry its chance, a shared skill its user), so
		# the map is built from the core data the scripts are for, not read from build.py's run.
		self.amap = ability_map(self.anims, core)
		(OUT / "ability_map.json").write_text(json.dumps(self.amap, indent="\t"))
		self.enemy_ids = [e["id"] for e in json.loads((core / "enemies.json").read_text())["enemies"]]
		self.combos = json.loads((core / "combos.json").read_text())["combos"]
		self.equipment = json.loads((core / "equipment.json").read_text())["equipment"]
		abilities = json.loads((core / "abilities.json").read_text())
		self.ability_ids = {a["id"] for a in abilities.get("abilities", abilities)}
		self.encounters = {e["id"]: e for e in json.loads((core / "enemies.json").read_text()).get("encounters", [])}
		self.manifest = json.loads((assets / "assets.json").read_text())
		# A directory install.py changed keeps the art import's figure entries in figures/anim/base.json.
		base = json.loads((assets / "figures/anim/base.json").read_text()) if (assets / "figures/anim/base.json").exists() else {}
		self.manifest["figures"] = [base.get(f"{f['side']}:{f.get('view', 'side')}:{f['id']}", f) for f in self.manifest.get("figures", [])]
		self.cache = SheetCache(OUT, self.sheets, assets)
		self.entries = {}
		self.characters = json.loads((core / "party.json").read_text())["characters"]
		characters = {c["id"] for c in self.characters}
		for f in self.manifest.get("figures", []):
			if f["side"] == "party" and f["id"] not in characters or "frame" not in f:
				continue
			key = f"party:{f['id']}" if f["side"] == "party" and f.get("view") == "back" else f"enemy:{f['id']}" if f["side"] == "enemy" else None
			if key:
				self.entries[key] = f
		self.fig: dict[str, FigureSheet] = {}
		self.poses = defaultdict(dict)          # figure key -> pose name -> [(frames, index or -2)]
		self.scripts, self.select, self.states = {}, {}, defaultdict(dict)
		self.effects_used = set()
		self.target_map = {}
		self.gaps = defaultdict(list)
		self.gap_count = Counter()
		self.used = set()
		self.flash_peak = (0, None)

	@staticmethod
	def px(xy):
		"""Screen pixels as logical pixel distances, which motion_percent does not scale."""
		return [f"{int(v) if v == int(v) else round(v, 3)}px" for v in xy]

	def gap(self, script, kind, detail=None):
		self.gap_count[kind] += 1
		self.gaps[script].append(kind if detail is None else f"{kind}: {detail}")

	# --- figures ----------------------------------------------------------
	def figure_key(self, f):
		if f["side"] == "member":
			return f"party:{f['id']}"
		if not f.get("sheet") or not f["sheet"].startswith("enemy_"):
			return None
		eid = int(f["sheet"].split("_")[1], 16)
		return f"enemy:{self.enemy_ids[eid]}" if eid < len(self.enemy_ids) else None

	def sheet_of(self, key):
		if key not in self.entries:
			return None
		if key not in self.fig:
			self.fig[key] = FigureSheet(self.cache, self.entries[key], cut_below=key.startswith("enemy:"))
		return self.fig[key]

	def is_white(self, sheet, picture):
		cell = self.cache.cell(sheet, picture)
		# The figure's cells all white (its shadow under it stays black).
		colors = {c for c in cell.get_flattened_data() if c[3]}
		return (255, 255, 255, 255) in colors and colors <= {(255, 255, 255, 255), (0, 0, 0, 255)}

	def member_roles(self, key):
		"""Art import frame -> (animation name, position) for a member, from its manifest entry."""
		e = self.entries[key]
		roles = {}
		for name, run in [("idle", e["idle"])] + sorted(e.get("animations", {}).items()):
			for k, idx in enumerate(run["frames"]):
				roles.setdefault(idx, (name, k))
		return roles

	def frame_for_role(self, key, role):
		e = self.entries[key]
		name, k = role
		run = e["idle"] if name == "idle" else e.get("animations", {}).get(name)
		if not run:
			return e["idle"]["frames"][0]
		return run["frames"][min(k, len(run["frames"]) - 1)]

	def member_pose(self, sid, role, f, t0, t1):
		"""The recorded member's pictures in [t0, t1) as a pose every member has: the recorded member's own pictures,
		and for the others the frames of the same standard animation (a picture none of theirs is holds the last)."""
		key = self.figure_key(f)
		fs = self.sheet_of(key)
		if not fs:
			return None
		runs = f["frames"] + [[t1, None]]
		seq = []      # (frames, token): an index of the figure's sheet, or 'blank'
		shown = ASSET + self.entries[key]["idle"]["frames"][0]
		for (a, p), (b, _) in zip(runs, runs[1:]):
			# A white picture is the hit's flash, drawn as a color track over the picture before it.
			if p is not None and 0 <= p < ASSET and self.is_white(f["sheet"], p):
				p = shown
			elif p is not None and p >= 0:
				shown = p
			a, b = max(a, t0), min(b, t1)
			if b <= a:
				continue
			seq.append((b - a, "blank" if p is None or p < 0 else p - ASSET if p >= ASSET else fs.index(f["sheet"], p)))
		if not seq:
			return None
		name = pose_name(sid, role)
		own_roles = self.member_roles(key)
		self.poses[key][name] = [(n, -2 if tok == "blank" else tok) for n, tok in seq]
		for other in self.entries:
			if not other.startswith("party:") or other == key:
				continue
			out, last = [], None
			for n, tok in seq:
				if tok == "blank":
					out.append((n, -2))
					self.sheet_of(other).blank()
					continue
				role_k = own_roles.get(tok)
				if role_k is not None:
					last = self.frame_for_role(other, role_k)
				out.append((n, last if last is not None else self.entries[other]["idle"]["frames"][0]))
			self.poses[other][name] = out
		fs.blank()
		return name

	def enemy_pose(self, sid, role, f, t0, t1):
		key = self.figure_key(f)
		fs = self.sheet_of(key) if key else None
		if not fs:
			return None
		runs = f["frames"] + [[t1, None]]
		seq = []
		for (a, p), (b, _) in zip(runs, runs[1:]):
			a, b = max(a, t0), min(b, t1)
			if b > a:
				seq.append((b - a, -2 if p is None or p < 0 else fs.index(f["sheet"], p)))
		if any(i == -2 for _, i in seq):
			fs.blank()
		name = pose_name(sid, role)
		self.poses[key][name] = seq
		return name

	# --- one turn ---------------------------------------------------------
	def turn(self, sid, a, *, vehicle=False, start=0, until=None):
		a = self.one_target_first(sid, a)
		marks, length = a["marks"], a["length"]
		turns = marks.get("turns", [0])
		last = min(marks.get("round_end", length), length)
		if until is not None:
			last = until
			marks = {k: v for k, v in marks.items() if not isinstance(v, int) or v < until}
		fx = marks.get("effect")
		hit = marks.get("hit")
		opens = sorted(x["open"] for x in a["numbers"] if start <= x["open"] < last)
		closes = [min(x["close"], last) for x in a["numbers"] if start <= x["open"] < last and x["close"] is not None]
		if hit is None:
			hit = opens[0] if opens else None
		if hit is None:
			ends = [s["start"] + s["length"] for s in a["sprites"]]
			hit = min(max(ends), last) if ends else (fx if fx is not None else start)
		if opens:
			hit = min(hit, opens[0])
		if fx is None or fx > hit:
			fx = min(hit, fx) if fx is not None else hit
		res = max([hit] + closes)
		end = next((t for t in turns if t >= res and t > start), last)
		end = max(end, res)
		# The action's name window: from its first frame to the frame it is gone.
		name_spans = self.name_windows(a, start, end)
		banner = name_spans[0][0] if name_spans and name_spans[0][0] <= fx else fx
		banner = max(banner, start)
		fx = max(fx, banner)
		phases = {"forward": banner - start, "banner": fx - banner, "animate": 0, "effect": hit - fx, "result": res - hit, "back": end - res}
		starts, s = {}, start
		for p in PHASES:
			starts[p] = s
			s += phases[p]
		total = end - start

		def at(frame):
			frame = min(max(frame, start), end)
			for p in reversed(PHASES):
				if frame >= starts[p] and (phases[p] > 0 or p == "forward"):
					off = frame - starts[p]
					return p if off == 0 else f"{p}+{off}"
			return "forward"

		tracks = []
		for o, c, fade in name_spans:
			tracks.append({"type": "name_window", "at": at(o), "length": max(1, c - o), "fade": fade})
		figs = {f["fighter"]: f for f in a["figures"]}
		user = next((f for f in a["figures"] if f.get("role") == "user"), None)
		self.flashes = []
		tracks += self.figure_tracks(sid, a, start, end, at, user, vehicle)
		tracks += self.sprite_tracks(sid, a, start, end, at, figs, user)
		seen = set()
		# A slasher's flight plays the sword's sound at each enemy it crosses (Slasher_LoadHitPointXPos_*: SFXID_Sword on
		# the target's hit point, SFXID_AttackMiss on a miss): one track per target, at the recording's spacing.
		slasher = sid.startswith("attack.") and any(n == "sfx_Slasher" for _, _, n in a["sounds"])
		crossings = sorted(t for t, value, name in a["sounds"] if slasher and snake(name) == "sfx_sword" and start <= t < end)
		# An enemy attack's critical hit plays its hit sound four times, 4 frames apart (loc_357E2 and loc_3582C load object $310
		# with a count of 4; a plain hit plays it once): a take recorded on one keeps the three after the first for one.
		played = {(t, name) for t, _, name in a["sounds"]}
		critical = {(t + d, name) for t, _, name in a["sounds"] if sid.startswith("enemy.") and sid.endswith(".attack") and all((t + d, name) in played for d in (4, 8, 12))
			and (t - 4, name) not in played for d in (4, 8, 12)}
		# An enemy's hit sound comes from the hit check (loc_3582C, loc_3587A: SFXID_EnemyAttack1 only for a target whose
		# Fighters_Hit_Flags entry is not $FF), so a miss plays none; and Sound_Index holds one command a frame, so on a hit
		# it replaces a sound the action wrote earlier in that frame (King Rappy's second SFXID_Phonon), heard on a miss only.
		hits = {t for t, _, name in a["sounds"] if sid.startswith("enemy.") and snake(name) == "sfx_enemy_attack1" and (t, name) not in critical}
		for t, value, name in a["sounds"]:
			if snake(name) in EVENT_SOUNDS or value in DRIVER_COMMANDS:
				continue
			if start <= t < end and not name.startswith("music_") and (t, name) not in seen:
				seen.add((t, name))
				if (t, name) in critical:
					tracks.append({"type": "sound", "at": at(t), "cue": snake(name), "if": "critical"})
					continue
				if t in hits:
					tracks.append({"type": "sound", "at": at(t), "cue": snake(name), "if": "!miss" if snake(name) == "sfx_enemy_attack1" else "miss"})
					continue
				if len(crossings) > 1 and snake(name) == "sfx_sword":
					if t == crossings[0]:
						tracks.append({"type": "sound", "at": at(t), "cue": snake(name), "per": "each", "stagger": crossings[1] - crossings[0]})
					continue
				close = sid.startswith("attack.") and snake(name) in CLOSE_RANGE_SOUNDS and not any(n == "sfx_Slasher" for _, _, n in a["sounds"])
				# BattleObj_ClsRngAttackTrail's loc_370C0: on a miss the weapon's sound object plays SFXID_AttackMiss instead
				# (the `miss` event cue), so the weapon's own sound is for a hit only.
				tracks.append({"type": "sound", "at": at(t), "cue": snake(name), **({"if": "!miss"} if close else {})})
				# BattleObj_ClsRngAttackTrail: a critical hit loads the close-range weapon's sound three more times, 4, 8
				# and 12 frames after the first (the recordings hit without one).
				if close:
					tracks += [{"type": "sound", "at": at(t + d), "cue": snake(name), "if": "critical"} for d in (4, 8, 12)]
		tracks += self.palette_tracks(sid, a, start, end, at)
		tracks += self.shake_tracks(sid, a, start, end, at)
		# A hit's white goes over any colour the line has then.
		for f, subject in self.flashes:
			tracks += self.white_flash(f, subject, start, end, at)
		rel = [x for x in a["numbers"] if start <= x["open"] < end]
		by_target = {}
		for x in sorted(rel, key=lambda x: x["open"]):
			if x["role"] and x["role"].startswith("target:"):
				by_target.setdefault(int(x["role"].split(":")[1]), x["open"])
		if by_target:
			ats = [at(by_target[k]) for k in sorted(by_target)]
			tracks.append({"type": "release", "at": ats if len(ats) > 1 else ats[0], "unit": "target"})
		elif rel:
			tracks.append({"type": "release", "at": at(min(x["open"] for x in rel)), "unit": "all"})
		# A script with its own sounds is heard as the original's action (an axe's, a technique's): the hit, heal and
		# status cues would add the sample's on top, so they are off, and so is any cue whose file it plays itself; a
		# miss and a felled enemy keep theirs.
		script = {"phases": phases, "tracks": tracks}
		cues = {t["cue"] for t in tracks if t["type"] == "sound"}
		off = sorted(({"hit", "heal", "status"} if cues else set()) | {SCRIPT_EVENT_CUES[c] for c in cues if c in SCRIPT_EVENT_CUES})
		if off:
			script["event_cues_off"] = off
		self.scripts[sid] = script
		return sid

	def one_target_first(self, sid, a):
		"""When every effect stands on one target that is not the first (the recorder hit every enemy, the effect played
		on the middle one), that target becomes target:0, so a turn on one target still shows its effect."""
		figs = {f["fighter"]: f for f in a["figures"]}
		user = next((f for f in a["figures"] if f.get("role") == "user"), None)
		used = set()
		for sp in a["sprites"]:
			if sp["sheet"]:
				spawn = self.resolve_anchor(sid, sp, figs, user, 0, a["length"], quiet=True)[0]
				if spawn.startswith("target:"):
					used.add(int(spawn.split(":")[1]))
		order = {}
		for f in a["figures"]:
			if (f.get("role") or "").startswith("target:"):
				order[int(f["role"].split(":")[1])] = f["fighter"]
		if len(used) != 1 or used == {0}:
			self.target_map[sid] = [order[k] for k in sorted(order)]
			return a
		n = used.pop()
		swap = {f"target:{n}": "target:0", "target:0": f"target:{n}"}
		a = json.loads(json.dumps(a))
		for f in a["figures"]:
			f["role"] = swap.get(f.get("role"), f.get("role"))
		for x in a["numbers"]:
			x["role"] = swap.get(x.get("role"), x.get("role"))
		order[0], order[n] = order.get(n), order.get(0)
		self.target_map[sid] = [order[k] for k in sorted(order)]
		return a

	def name_windows(self, a, start, end):
		"""The name window's spans: (first frame, frame gone, frames it takes to open). It is 24 pixels high on row 144."""
		spans, cur, widest, opened = [], None, 0, None
		for t, rects in a["windows"] + [[end, []]]:
			has = [r for r in rects if r[3] == 24 and r[1] == 144]
			if has and cur is None and start <= t < end:
				cur, widest, opened = t, has[0][2], t
			elif has and cur is not None:
				if has[0][2] > widest:
					widest, opened = has[0][2], t
			elif not has and cur is not None:
				spans.append((cur, min(t, end), max(1, opened - cur + 1)))
				cur = None
		return spans

	def figure_tracks(self, sid, a, start, end, at, user, vehicle):
		tracks = []
		members = [f for f in a["figures"] if f["side"] == "member" and f["fighter"] <= 4]
		if a["source"].get("kind") == "combo":
			members = [self.recovered(a, f, start, end) for f in members]
		# A member is hidden while the recording does not draw it; slots the recording has no member in for the whole turn.
		if not vehicle and members:
			recorded = {f["fighter"] for f in members}
			for n in range(5):
				if n not in recorded:
					tracks.append({"type": "pose", "on": f"slot:{n}", "at": at(start), "length": end - start, "pose": "hidden"})
		action = (a["source"].get("actions") or [{}])[0]
		user_x = runs_at(user["x"], start) if user and user["side"] == "enemy" else None
		for f in members:
			role = f.get("role")
			if role is None:
				target = action.get("target")
				role = "target:0" if action.get("cmd") and target == f["fighter"] + 1 else f"slot:{f['fighter']}"
			subject = role
			# Visible spans, each at one column.
			spans, cur = [], None
			for t in range(start, end):
				p = runs_at(f["frames"], t)
				x = runs_at(f["x"], t)
				on = p is not None and p >= 0 and x is not None
				if on and (cur is None or cur[2] != x):
					if cur:
						spans.append((cur[0], t, cur[2]))
					cur = [t, None, x]
				elif not on and cur:
					spans.append((cur[0], t, cur[2]))
					cur = None
			if cur:
				spans.append((cur[0], end, cur[2]))
			if not vehicle:
				edges = [start] + [e for s0, s1, _ in spans for e in (s0, s1)] + [end]
				for g0, g1 in zip(edges[::2], edges[1::2]):
					if g1 > g0:
						tracks.append({"type": "pose", "on": subject, "at": at(g0), "length": g1 - g0, "pose": "hidden"})
			if not spans:
				continue
			slot_x = runs_at(f["x"], a["length"] - 1)
			for t0, t1, x in spans:
				track = {"type": "pose", "on": subject, "at": at(t0), "length": t1 - t0}
				if x == MIDDLE:
					track.update({"place_of": "slot:0", "offset": [0, 0]})
				elif user_x is not None and x == user_x:
					track.update({"place_of": "user", "offset": self.px([0, PARTY_FOOT - GROUND])})
				elif x == slot_x:
					track.update({"place_of": subject, "offset": [0, 0]})
				else:
					track.update({"place_of": "slot:0", "offset": self.px([x - MIDDLE, 0])})
				tracks.append(track)
			t0, t1 = spans[0][0], spans[-1][1]
			name = self.member_pose(sid, role.replace(":", ""), f, t0, t1)
			if name:
				tracks.append({"type": "pose", "on": subject, "at": at(t0), "length": t1 - t0, "pose": name})
			self.flashes.append((f, subject))
		for f in a["figures"]:
			if f["side"] != "enemy" or not f.get("role"):
				continue
			role = f["role"]
			if role.startswith("actor:"):
				continue
			if role == "user":
				name = self.enemy_pose(sid, role.replace(":", ""), f, start, end)
				if name:
					tracks.append({"type": "pose", "on": role, "at": at(start), "length": end - start, "pose": name})
				x0 = runs_at(f["x"], start)
				for t, x in f["x"]:
					if start < t < end and x is not None and x0 is not None and x != x0:
						tracks.append({"type": "move", "on": role, "at": at(max(start, t - 1)), "kind": "offset", "by": self.px([x - x0, 0]), "length": 1, "ease": "linear"})
				continue
			self.flashes.append((f, role))
		return tracks

	def white_flash(self, f, subject, start, end, at):
		"""A hit: the figure's own cells redrawn white, as an added white."""
		keys, white = [], False
		for t, p in f["frames"]:
			if not start <= t < end:
				continue
			w = p is not None and 0 <= p < ASSET and self.is_white(f["sheet"], p)
			if w != white:
				keys.append([t - start, {"add": "#ffffff"} if w else {}])
				white = w
		return self.segments(subject, keys, start, end, at)

	def recovered(self, a, f, start, end):
		"""A combination's participant the recorder never found: its pictures read off the recorded frames in the
		middle column, against its own art import frames."""
		role = f.get("role") or ""
		if not (role == "user" or role.startswith("actor:")) or any(p is not None and p >= 0 for t, p in f["frames"] if start <= t < end):
			return f
		key = self.figure_key(f)
		if key not in self.entries:
			return f
		from PIL import Image, ImageChops
		from sheetlib import converted
		frames_dir = OUT / "frames" / a["source"]["name"]
		fs = self.sheet_of(key)
		fw, fh = fs.size
		x0, y0 = MIDDLE - fw // 2, PARTY_FOOT - fs.foot
		masks = [fr.getchannel("A") for fr in fs.frames]
		runs, xs, last = [], [], None
		for t in range(start, end):
			path = frames_dir / f"{t:04d}.png"
			if not path.exists():
				continue
			screen = converted(Image.open(path)).crop((x0, y0, x0 + fw, y0 + fh))
			best, best_score = -1, 0.0
			for i, (fr, m) in enumerate(zip(fs.frames, masks)):
				n = m.histogram()[255]
				if not n:
					continue
				diff = ImageChops.difference(fr.convert("RGB"), screen.convert("RGB")).convert("L").point(lambda v: 255 if v > 8 else 0)
				bad = ImageChops.darker(diff, m.point(lambda v: 255 if v else 0)).histogram()[255]
				score = 1 - bad / n
				if score > best_score:
					best, best_score = i, score
			pic = ASSET + best if best_score >= 0.9 else -1
			if pic != last:
				runs.append([t, pic])
				xs.append([t, MIDDLE if pic >= 0 else None])
				last = pic
		if not any(p >= 0 for _, p in runs):
			return f
		return dict(f, frames=[[0, -1]] + runs, x=[[0, None]] + xs)

	@staticmethod
	def segments(subject, keys, start, end, at):
		"""Colour changes as one `set` track per span that is not the figure's own colours: an identity key in a
		long track would hide another track's colour on the same figure, since the last track drawn wins."""
		tracks = []
		keys = sorted(keys, key=lambda k: k[0]) + [[end - start, None]]
		for (t0, ct), (t1, _) in zip(keys, keys[1:]):
			if ct and t1 > t0:
				if tracks and tracks[-1]["to"] == ct and tracks[-1]["_end"] == t0:
					tracks[-1]["length"] += t1 - t0
					tracks[-1]["_end"] = t1
				else:
					tracks.append({"type": "color", "on": subject, "at": at(start + t0), "length": t1 - t0, "mode": "set", "to": ct, "_end": t1})
		for t in tracks:
			del t["_end"]
		return tracks

	@staticmethod
	def chunks(keys):
		for i in range(0, len(keys), MAX_KEYS):
			yield keys[i:i + MAX_KEYS]

	def dominant(self, s, start, end):
		"""Where a sprite spends its visible frames: the time-weighted median of its origin's x and y."""
		xs, ys = [], []
		t, runs = s["start"], []
		for p, d in s["frames"]:
			runs.append((t, p, d))
			t += d
		keys = s["path"]
		for t0, p, d in runs:
			if p < 0:
				continue
			for t in range(max(t0, start), min(t0 + d, end)):
				x, y = self.pos_at(keys, t)
				xs.append(x)
				ys.append(y)
		if not xs:
			x, y = keys[0][1], keys[0][2]
			return x, y
		xs.sort()
		ys.sort()
		return xs[len(xs) // 2], ys[len(ys) // 2]

	def resolve_anchor(self, sid, s, figs, user, start, end, quiet=False):
		"""Where a recorded sprite is placed: (spawn, base x, base y). The recorder names the figure the object was
		near when it started; one that then stands on an enemy is placed on that enemy, so the effect follows it in
		another formation."""
		anc = s["anchor"]
		to = anc["to"]
		f = figs.get(anc.get("fighter"))
		t = max(s["start"], start)
		dx, dy = self.dominant(s, start, end)
		if f is not None and f["side"] == "enemy" and f.get("role") and abs((runs_at(f["x"], t) or -999) - dx) <= 40:
			return f"{f['role']}:place", runs_at(f["x"], t), GROUND
		if dy < GROUND:
			# Over the enemies' row: the target (or the enemy acting) whose column it sits in.
			best = None
			for g in figs.values():
				role = g.get("role") or ""
				if g["side"] != "enemy" or not (role.startswith("target:") or role == "user"):
					continue
				gx = runs_at(g["x"], t)
				if gx is None or not 0 <= gx <= 320:
					continue
				if abs(gx - dx) <= 40 and (best is None or abs(gx - dx) < abs(best[1] - dx)):
					best = (role, gx)
			if best:
				return f"{best[0]}:place", best[1], GROUND
		if to == "screen" or f is None:
			return "screen:0,0", 0, 0
		if f["side"] == "enemy":
			x = runs_at(f["x"], t)
			if x is None:
				x = next((v for _, v in f["x"] if v is not None), MIDDLE)
			if to.startswith("fighter:") or not f.get("role"):
				if not quiet:
					self.gap(sid, "sprite beside an enemy that is neither the user nor a target: placed by formation place")
				return f"place:{f['fighter'] - 5}:place", x, GROUND
			return f"{f['role']}:place", x, GROUND
		# A member: drawn in the middle, under the enemy that attacks it, or at its own place.
		x = runs_at(f["x"], t)
		if user and user["side"] == "enemy" and x == runs_at(user["x"], t):
			return "user:place", x, GROUND
		return "screen:0,0", 0, 0

	def sprite_tracks(self, sid, a, start, end, at, figs, user):
		tracks = []
		for k, s in enumerate(a["sprites"]):
			if not s["sheet"] or s["start"] >= end or s["start"] + s["length"] <= start:
				continue
			sh = self.sheets[s["sheet"]]
			self.effects_used.add(s["sheet"])
			spawn, bx, by = self.resolve_anchor(sid, s, figs, user, start, end)
			ox, oy = sh["origin"]
			# Sprites without priority go under the members' cells (plane A with priority) but over the enemies.
			layer = "top" if s["priority"] else "under_figures" if self.dominant(s, start, end)[1] >= GROUND else "effects"
			# The picture runs as (frame, picture, frames shown) from the sprite's start.
			runs, t = [], s["start"]
			for p, d in s["frames"]:
				runs.append((t, p, d))
				t += d
			# A few recorded objects sit at nonsense coordinates while hidden: kept off the screen, inside the schema's range.
			clamp = lambda v: max(-999, min(999, v))  # noqa: E731
			keys = [(f, clamp(x - ox - bx), clamp(y - oy - by)) for f, x, y in s["path"]]
			t0, t1 = max(s["start"], start), min(s["start"] + s["length"], end)
			# Split into windows of at most 64 path keys and 256 frames.
			cuts = [t0]
			while True:
				inside = [f for f, _, _ in keys if cuts[-1] < f < t1]
				pics = [r for r in runs if cuts[-1] <= r[0] < t1]
				if len(inside) < MAX_KEYS - 2 and len(pics) < 250:
					break
				nxt = min(inside[MAX_KEYS - 3] if len(inside) >= MAX_KEYS - 2 else t1, pics[249][0] if len(pics) >= 250 else t1)
				cuts.append(max(nxt, cuts[-1] + 1))
			cuts.append(t1)
			for w0, w1 in zip(cuts, cuts[1:]):
				if w1 <= w0:
					continue
				frames, durations = [], []
				for r0, p, d in runs:
					a0, a1 = max(r0, w0), min(r0 + d, w1)
					if a1 > a0:
						frames.append(p if p >= 0 else -1)
						durations.append(a1 - a0)
				path = [[0, *self.pos_at(keys, w0)]]
				path += [[f - w0, x, y] for f, x, y in keys if w0 < f < w1]
				if len(path) > 1 or keys[-1][0] > w0:
					path.append([w1 - w0, *self.pos_at(keys, w1)])
				path = [k for i, k in enumerate(path) if i == 0 or k[1:] != path[i - 1][1:] or i == len(path) - 1]
				if all(k[1:] == path[0][1:] for k in path):
					path = [path[0]]
				path = [[k[0], *self.px(k[1:])] for k in path]
				track = {"type": "sprite", "at": at(w0), "length": w1 - w0, "effect": s["sheet"], "spawn": spawn, "frames": frames,
					"durations": durations, "origin": [0, 0], "path": path}
				if layer != "effects":
					track["layer"] = layer
				tracks.append(track)
		return tracks

	@staticmethod
	def pos_at(keys, t):
		if t <= keys[0][0]:
			return [keys[0][1], keys[0][2]]
		for (f0, x0, y0), (f1, x1, y1) in zip(keys, keys[1:]):
			if f0 <= t < f1:
				u = (t - f0) / (f1 - f0)
				return [round(x0 + (x1 - x0) * u), round(y0 + (y1 - y0) * u)]
		return [keys[-1][1], keys[-1][2]]

	def palette_tracks(self, sid, a, start, end, at):
		tracks, done = [], set()
		for line in sorted(a["palette"], key=lambda p: p["line"]):
			on = {"backdrop": "backdrop", "enemies": "enemies", "members_and_windows": "party"}.get(line["role"])
			if not on or on in done:
				continue
			if on == "backdrop":
				done.add(on)
				tracks += self.backdrop_tracks(sid, line, start, end, at)
				continue
			rest = [hex_level(c) for c in line["keys"][0]["colors"]]
			keys = []
			for k in line["keys"]:
				if not start <= k["t"] < end:
					continue
				tr = k.get("transform")
				colors = [hex_level(c) for c in k["colors"]]
				if not tr:
					ct = {}
				else:
					ct = self.figure_ct(sid, line["role"], rest, colors)
				keys.append([k["t"] - start, ct])
			if not any(c for _, c in keys):
				continue
			done.add(on)
			tracks += self.segments(on, keys, start, end, at)
		return tracks

	def figure_ct(self, sid, role, rest, colors):
		"""A figures' line change: the multiply and add nearest it when they reproduce it (any enemy's own colours
		then change the same way), else the recorded colours mapped one by one."""
		m, a = self.fit(rest, colors)
		err = 0
		for r, c in [(r, c) for r, c in zip(rest[1:], colors[1:]) if r != c]:
			for ch in range(3):
				rv, cv = int(r[1 + 2 * ch:3 + 2 * ch], 16), int(c[1 + 2 * ch:3 + 2 * ch], 16)
				err = max(err, abs(min(255, m[ch] * rv + a[ch]) - cv))
		if err <= 40:
			ct = {}
			if any(v < 0.999 for v in m):
				ct["multiply"] = m
			if any(v > 2 for v in a):
				ct["add"] = "#" + "".join(f"{v:02x}" for v in a)
			return ct
		pairs, seen = [], set()
		for i, (r, c) in enumerate(zip(rest, colors)):
			if i and r != c and r not in seen:
				seen.add(r)
				pairs.append([r, c])
		if pairs:
			self.gap(sid, "palette line recolored: exact for the recorded figures only (a palette maps colours, not palette indexes)", role)
		return {"palette": pairs[:64]} if pairs else {}

	@staticmethod
	def fit(rest, colors):
		"""Per channel, the multiply m (0 to 1) and add a (0 to 255) with m * rest + a nearest the new colours, least
		squares over the line's 15 colours."""
		# Entries the change leaves alone (reserved colours) say nothing about it.
		moved = [(r, c) for r, c in zip(rest[1:], colors[1:]) if r != c]
		if not moved:
			return [1.0] * 3, [0] * 3
		m, add = [], []
		for ch in range(3):
			r = [int(a[1 + 2 * ch:3 + 2 * ch], 16) for a, _ in moved]
			k = [int(b[1 + 2 * ch:3 + 2 * ch], 16) for _, b in moved]
			n = len(r)
			sse = lambda mm, aa: sum((min(255.0, mm * x + aa) - y) ** 2 for x, y in zip(r, k))  # noqa: E731
			cands = []
			den = sum(x * x for x in r)
			cands.append((max(0.0, min(1.0, sum(x * y for x, y in zip(r, k)) / den)) if den else 1.0, 0.0))
			cands.append((1.0, max(0.0, min(255.0, sum(y - x for x, y in zip(r, k)) / n))))
			mr, mk = sum(r) / n, sum(k) / n
			var = sum((x - mr) ** 2 for x in r)
			if var:
				mj = sum((x - mr) * (y - mk) for x, y in zip(r, k)) / var
				aj = mk - mj * mr
				if 0 <= mj <= 1 and 0 <= aj <= 255:
					cands.append((mj, aj))
			mm, aa = min(cands, key=lambda c: sse(*c))
			m.append(round(mm, 3))
			add.append(round(aa))
		return m, add

	def backdrop_tracks(self, sid, line, start, end, at):
		"""A backdrop palette change as the backdrop's multiply and added light. With reduced flash a brightening plays
		at a quarter of its light, as the built-in policy damps figures."""
		rest = [hex_level(c) for c in line["keys"][0]["colors"]]
		keys = []
		for k in line["keys"]:
			if not start <= k["t"] < end:
				continue
			if not k.get("transform"):
				m, a = [1.0] * 3, [0] * 3
			else:
				m, a = self.fit(rest, [hex_level(c) for c in k["colors"]])
			ct = {"multiply": m} if any(v < 0.999 for v in m) else {}
			if any(v > 2 for v in a):
				ct["add"] = "#" + "".join(f"{v:02x}" for v in a)
			keys.append([k["t"] - start, ct])
		if not keys:
			return []
		# Screen-wide flashes: added light above the flash limit's 64 starting.
		onsets, was = [], False
		for t0, ct in keys:
			bright = "add" in ct and max(int(ct["add"][i:i + 2], 16) for i in (1, 3, 5)) > 64
			if bright and not was:
				onsets.append(t0)
			was = bright
		peak = max((sum(1 for o in onsets if t0 <= o < t0 + 60) for t0 in onsets), default=0)
		if peak > self.flash_peak[0]:
			self.flash_peak = (peak, sid)
		tracks = self.segments("backdrop", keys, start, end, at)
		for tr in tracks:
			if "add" in tr["to"]:
				calm = dict(tr["to"], add="#" + "".join(f"{round(int(tr['to']['add'][i:i + 2], 16) * DAMP):02x}" for i in (1, 3, 5)))
				tr["reduced"] = {k: v for k, v in tr.items() if k != "at"} | {"to": calm}
		return tracks

	def shake_tracks(self, sid, a, start, end, at):
		if "scroll" not in a:
			return []
		keys = [k for k in a["scroll"]["keys"]]
		frames = list(range(start, end))
		vals = [runs_at([[k[0], k[1:]] for k in keys], t, [0, 0, 0, 0]) for t in frames]
		busy = [i for i, v in enumerate(vals) if any(v)]
		if not busy:
			return []
		if max(abs(x) for v in vals for x in v) > 64:
			self.gap(sid, "screen scrolled by more than 64 pixels (a scene change, not a shake)")
			return []
		tracks = []
		i0, i1 = busy[0], busy[-1] + 2
		for c0 in range(i0, min(i1, len(vals)), MAX_OFFSETS):
			c1 = min(c0 + MAX_OFFSETS, i1, len(vals))
			chunk = vals[c0:c1]
			tracks.append({"type": "shake", "at": at(frames[c0]), "length": c1 - c0, "amplitude": 0,
				"offsets": {"figures": [[v[0], -v[2]] for v in chunk], "backdrop": [[v[1], -v[3]] for v in chunk]}})
		return tracks

	# --- the battle's own moments ------------------------------------------
	def transitions(self):
		trans, scripts = {}, {}
		# The reveal scrolls the figures' plane up from below and the backdrop's down from above, 16 pixels a frame.
		trans["psiv.slide_in"] = {"kind": "split", "color": "#ffffff00", "axis": "vertical", "speed": 16, "frames": 14}
		events = [(k, None) for k in sorted(self.anims) if k.startswith("system.encounter_event_")]
		for name, opening in [("system.encounter_normal", None), ("system.encounter_surprise", "party_first"), ("system.encounter_ambush", "enemy_first")] + events:
			a = self.anims.get(name)
			if not a:
				continue
			self.used.add(name)
			line = next((l for l in a["palette"] if l["line"] == 0), None)
			white = [k["t"] for k in line["keys"] if set(hex_level(c) for c in k["colors"][1:]) == {"#ffffff"}] if line else []
			if not white:
				continue
			cover = white[0]
			cover_keys = [k["t"] for k in line["keys"] if 0 < k["t"] <= cover]
			# The reveal: the run of steps from the first change after the last white, each a few frames after the one
			# before. The planes scroll in from the last white on, under the white when the reveal starts later.
			after = [k["t"] for k in line["keys"] if k["t"] > white[-1]]
			rstart = after[0] - 1 if after else white[-1]
			reveal_keys, prev = [], rstart
			for k in after:
				if k - prev > 4:
					break
				reveal_keys.append(k)
				prev = k
			reveal = (reveal_keys[-1] - rstart + 1) if reveal_keys else 14
			slid = white[-1] + trans["psiv.slide_in"]["frames"] <= rstart
			steps = max(2, len(reveal_keys))
			reveal_step = max(1, round(reveal / steps))
			gaps = [b - a2 for a2, b in zip(cover_keys, cover_keys[1:])]
			cover_step = Counter(gaps).most_common(1)[0][0] if gaps else reveal_step
			event = name.startswith("system.encounter_event_")
			suffix = opening or (name.rsplit("_event_", 1)[1] if event else "")
			sid = "psiv.transition_in" + ("." + suffix if suffix else "")
			# The normal battle's whiteout, and its own for a battle that steps differently.
			white_def = {"kind": "fade", "color": "#ffffff", "steps": steps, "cover_step_frames": cover_step, "reveal_step_frames": reveal_step}
			trans.setdefault("psiv.white", white_def)
			white_id = "psiv.white" if trans["psiv.white"] == white_def else f"psiv.white.{suffix}"
			trans[white_id] = white_def
			phases = {"cover": cover, "hold": rstart - cover, "reveal": reveal}
			if any(white[0] < k["t"] < white[-1] for k in line["keys"]):
				self.gap(sid, "the white goes dark between two whites while it holds: a transition holds one colour")
			ways = [{"type": "transition", "transition": white_id}] + ([] if slid else [{"type": "transition", "transition": "psiv.slide_in"}])
			# The members come out after the slide (the panel and their bodies are written once it ends), so they do not
			# rise with the enemies from below the panel.
			appear = min((t for f in a["figures"] if f["side"] == "member" for t, p in f["frames"] if p is not None and p >= 0), default=None)
			done = rstart + reveal
			if appear is None or appear >= done:
				ways.append({"type": "pose", "on": "party", "at": 0, "length": sum(phases.values()), "pose": "hidden"})
			if event:
				# An event battle: its own script when it times differently, on the boss encounters of its enemy.
				if phases == scripts.get("psiv.transition_in", {}).get("phases"):
					continue
				squash = lambda v: re.sub(r"[^a-z0-9]", "", v)  # noqa: E731
				foes = {squash(k.split(":", 1)[1]) for k in (self.figure_key(f) for f in a["figures"] if f["side"] == "enemy" and f.get("sheet")) if k}
				encs = [e for e, d in self.encounters.items() if e.startswith("boss_") and foes & {squash(x) for x in d.get("enemies", []) if x}]
				scripts[sid] = {"phases": phases, "tracks": ways}
				for e in encs:
					self.select[f"battle:transition_in/encounter:{e}"] = sid
				continue
			if opening and phases == scripts.get("psiv.transition_in", {}).get("phases"):
				continue
			scripts[sid] = {"phases": phases, "tracks": ways}
			self.select["battle:transition_in" + (f"/opening:{opening}" if opening else "")] = sid
			# The intro: from the reveal's end to the members coming out.
			if opening is None:
				if appear and appear > done:
					scripts["psiv.intro"] = {"phases": {"step": appear - done}, "tracks": [
						{"type": "pose", "on": "party", "at": 0, "length": appear - done, "pose": "hidden"}]}
					self.select["step:intro"] = "psiv.intro"
		for name in ("system.victory", "system.defeat"):
			a = self.anims.get(name)
			if not a:
				continue
			line = next((l for l in a["palette"] if l["line"] == 0), None)
			fade = [k["t"] for k in (line["keys"] if line else []) if k.get("transform", {}).get("multiply")]
			if fade and name == "system.victory":
				self.used.add(name)
				gaps = [b - a2 for a2, b in zip(fade, fade[1:])] or [2]
				step_frames = max(1, Counter(gaps).most_common(1)[0][0])
				trans["psiv.black"] = {"kind": "fade", "color": "#000000", "steps": len(fade) + 1, "step_frames": step_frames}
				cover = (len(fade) + 1) * step_frames
				scripts["psiv.transition_out"] = {"phases": {"cover": cover, "hold": 2, "reveal": cover}, "tracks": [{"type": "transition", "transition": "psiv.black"}]}
				self.select["battle:transition_out"] = "psiv.transition_out"
				self.gap("psiv.transition_out", "the field's way back after the black is not recorded: the reveal mirrors the cover")
		# Victory: from the last enemy gone to the result window.
		a = self.anims.get("system.victory")
		if a:
			gone = max((t for f in a["figures"] if f["side"] == "enemy" for t, x in f["x"] if x is None and t > 0), default=None)
			window = min((t for t, rects in a["windows"] if gone and t > gone and rects), default=None)
			if gone and window:
				# loc_8684 draws a member only while it chooses or acts: none stands there from the last action on, through
				# the victory and its notices (the result screen is the layout's, `result_step`).
				drawn = any(p is not None and p >= 0 for f in a["figures"] if f["side"] == "member" for t, p in f["frames"] if t >= gone)
				hidden = [] if drawn else [{"type": "pose", "on": "party", "at": 0, "length": "$phase", "pose": "hidden"}]
				scripts["psiv.outcome.victory"] = {"phases": {"step": window - gone}, "tracks": hidden}
				self.select["step:outcome.victory"] = "psiv.outcome.victory"
				if hidden:
					scripts["psiv.notice"] = {"tracks": hidden}
					self.select["step:notice"] = "psiv.notice"
		# The round's banner and its end: none in the original, the command window comes back after the members.
		scripts["psiv.none_step"] = {"phases": {"step": 0}, "tracks": []}
		for key in ("step:round", "step:opening.normal"):
			self.select[key] = "psiv.none_step"
		return trans, scripts

	def escape(self):
		a = self.anims.get("system.flee")
		if not a:
			return
		self.used.add("system.flee")
		chosen = next((t for t, _, n in a["sounds"] if n == "sfx_Selection"), 0) + 1
		gone = max((t for f in a["figures"] if f["side"] == "member" for t, x in f["x"] if x is None), default=a["length"])
		end = min(a["marks"].get("turns", [0, a["length"]])[-1], a["length"])
		tracks = []
		for f in a["figures"]:
			if f["side"] == "member" and f["fighter"] <= 4:
				name = self.member_pose("psiv.escape", f"slot{f['fighter']}", f, chosen, gone)
				if name:
					tracks.append({"type": "pose", "on": f"slot:{f['fighter']}", "at": 0, "length": gone - chosen, "pose": name})
		for t, value, n in a["sounds"]:
			if chosen <= t < gone and not n.startswith("music_") and value not in DRIVER_COMMANDS:
				tracks.append({"type": "sound", "at": "banner+" + str(t - chosen) if t > chosen else "banner", "cue": snake(n)})
		self.scripts["psiv.escape"] = {"phases": {"forward": 0, "banner": gone - chosen, "animate": 0, "effect": 0, "result": max(0, end - gone), "back": 0},
			"tracks": tracks}
		self.select["turn:escape"] = "psiv.escape"

	def escape_refused(self):
		"""A failed run (Battle_ProcessRUN to loc_54B6): Battle_OpenRunFailMsg's "Cannot escape!" window for $EE66 frames,
		nobody moving, then the enemies' round; the turn lasts from the RUN press to the recording's next turn."""
		a = self.anims.get("system.flee_refused")
		if not a:
			return
		self.used.add("system.flee_refused")
		chosen = next((t for t, _, n in a["sounds"] if n == "sfx_Selection"), 0) + 1
		after = next((t for t in a["marks"].get("turns", []) if t > chosen), a["length"])
		self.scripts["psiv.escape_failed"] = {"phases": {"forward": 0, "banner": 0, "animate": 0, "effect": 0, "result": after - chosen, "back": 0},
			"tracks": []}
		self.select["turn:escape.failed"] = "psiv.escape_failed"

	def defeat_states(self):
		for enemy, acts in self.amap["enemies"].items():
			k = acts.get("felled")
			if not k:
				continue
			a = self.anims[k]
			self.used.add(k)
			f = next((f for f in a["figures"] if f["side"] == "enemy" and (f.get("role") or "").startswith("target")), None)
			if not f:
				continue
			key = self.figure_key(f)
			dead = next((t for t, s in f["states"] if s == "dead"), None)
			gone = next((t for t, x in f["x"] if x is None and dead is not None and t > dead), None)
			if key is None or dead is None or gone is None or not self.sheet_of(key):
				continue
			name = self.enemy_pose("defeat", "fall", f, dead, gone)
			self.poses[key]["defeat"] = self.poses[key].pop(name)
			self.states[key]["defeat"] = {"kind": "frames", "pose": "defeat", "length": gone - dead, "outlast": gone - dead}
		for k, a in self.anims.items():
			if not k.startswith("reaction.") or not k.endswith("_felled"):
				continue
			char = k[9:-7]
			f = next((f for f in a["figures"] if f["side"] == "member" and f["id"] == char), None)
			if not f:
				continue
			dead = next((t for t, s in f["states"] if s == "dead"), None)
			gone = next((t for t, x in f["x"] if x is None and dead is not None and t >= dead), None)
			if dead is None or gone is None or gone <= dead:
				continue
			self.used.add(k)
			key = f"party:{char}"
			name = self.member_pose("defeat", "fall", f, dead, gone)
			if name:
				for other in list(self.poses):
					if name in self.poses[other] and other.startswith("party:"):
						if other == key:
							self.poses[other]["defeat"] = self.poses[other].pop(name)
						else:
							self.poses[other].pop(name)
				self.states[key]["defeat"] = {"kind": "frames", "pose": "defeat", "length": gone - dead}

	def numbers(self):
		opening, shown = Counter(), Counter()
		for a in self.anims.values():
			for x in a["numbers"]:
				if x["shown"] is not None and x["close"] is not None:
					opening[x["shown"] - x["open"]] += 1
					shown[x["close"] - x["shown"]] += 1
		o = opening.most_common(1)[0][0] if opening else 2
		s = shown.most_common(1)[0][0] if shown else 39
		# loc_29B4's box: a battle window on row 5 over an enemy, row 18 over a member, 8 pixels of frame round the digits
		# beside them and 4 above and below; it closes over the two frames after the number goes.
		style = {"motion": "window", "row": {"party": 144, "enemy": 40}, "open": o, "pad": [8, 4], "frame": "battle", "close": 2, "life": o + s + 2}
		out = {k: dict(style) for k in NUMBER_KINDS}
		out["miss"] = {"motion": "none", "color": "#00000000", "shadow": False}
		return out

	# --- everything -------------------------------------------------------
	def run(self):
		sid_of = lambda k: k.lower()
		for aid, k in self.amap["abilities"].items():
			if not k:
				continue
			self.used.add(k)
			sid = self.turn(sid_of(k), self.anims[k])
			self.select[f"ability:{aid}"] = sid
		# A worn piece cast through the Item command plays its use ability's recording (the check knows weapons only).
		for e in self.equipment:
			if e.get("slot") == "weapon" and f"ability:{e.get('use')}" in self.select:
				self.select[f"item:{e['id']}"] = self.select[f"ability:{e['use']}"]
		for iid, k in self.amap["items"].items():
			if k:
				self.used.add(k)
				self.select[f"item:{iid}"] = self.turn(sid_of(k), self.anims[k])
		for combo_id, k in self.amap["combos"].items():
			if not k:
				continue
			self.used.add(k)
			sid = self.turn(sid_of(k), self.anims[k])
			for recipe in self.combos:
				if recipe["result"] == combo_id:
					self.select[f"combo:{recipe['id']}"] = sid
			if combo_id in self.ability_ids:
				self.select[f"ability:{combo_id}"] = sid
		for enemy, acts in self.amap["enemies"].items():
			for act, k in acts.items():
				if not k or act == "felled":
					continue
				self.used.add(k)
				sid = self.turn(sid_of(k), self.anims[k])
				self.select[f"enemy:{enemy}/{act}"] = sid
				if "attack" in act.split("_")[:2]:
					self.select.setdefault(f"enemy:{enemy}/attack", sid)
		# Zio's MAG.BARRIR has no recording: BattleObj_MagBarrir ($908) waits 10 frames ($A), plays SFXID_Moonshad 4 frames
		# into its next phase ($1C = 4) and SFXID_Recovery 34 frames later ($1C = $26) as its second picture comes; the
		# captures show its banner up for 110 frames, the first sound 10 frames in. The sounds and the banner only.
		barrir = [f"enemy:{enemy}/{act}" for enemy, acts in self.amap["enemies"].items() for act, k in acts.items() if not k and act == "enemy_mag_barrir"]
		if barrir:
			# Its cure of sleep on Zio himself has no result to show, so the banner step holds the time.
			self.scripts["psiv.enemy_mag_barrir"] = {"phases": {"forward": 0, "banner": 110, "animate": 0, "effect": 0, "result": 0, "back": 0},
				"tracks": [{"type": "name_window", "at": "banner", "length": 110, "fade": 4},
					{"type": "sound", "at": "banner+10", "cue": "sfx_moonshad"}, {"type": "sound", "at": "banner+44", "cue": "sfx_recovery"}],
				"event_cues_off": ["heal", "hit", "status"]}
			for key in barrir:
				self.select[key] = "psiv.enemy_mag_barrir"
		for aid, found in self.amap["vehicles"].items():
			for veh, k in found.items():
				if k:
					self.used.add(k)
					sid = self.turn(sid_of(k), self.anims[k], vehicle=True)
					self.select[f"ability:{aid}/vehicle:{veh}"] = sid
					self.select.setdefault(f"ability:{aid}", sid)
		# Basic attacks: one class per battle weapon index of the original.
		weapon_classes, variants = {}, []
		equip_ids = {e["id"] for e in self.equipment if e.get("slot") == "weapon"}
		norm = lambda name: re.sub(r"[^a-z0-9]", "", name.lower())  # noqa: E731
		by_norm = {norm(e): e for e in equip_ids}
		for at in self.amap["attacks"]:
			k = at["animation"]
			self.used.add(k)
			cls = f"w{at['weapon_index']:02x}"
			for item in self.amap["weapon_indexes"].get(f"{at['weapon_index']:02X}", []):
				eid = item if item in equip_ids else by_norm.get(norm(item))
				if eid:
					weapon_classes[f"equipment:{eid}"] = cls
			hands = "both" if at["hands"] == "two" else "one"
			sid = self.turn(sid_of(k), self.anims[k])
			self.select[f"weapon:{cls}/{hands}/character:{at['character']}"] = sid
			self.select.setdefault(f"weapon:{cls}/{hands}", sid)
			self.select.setdefault(f"weapon:{cls}", sid)
			variants.append({"character": at["character"], "class": cls, "hands": hands, "script": sid})
		# Defend: a member's own Defend turn, one standing at its own place (not the middle one's, which hides that).
		characters = {c["id"] for c in self.characters}
		for k in sorted(self.anims):
			char = k[9:-7] if k.startswith("reaction.") and k.endswith("_defend") else None
			if char in characters:
				self.used.add(k)
				d = self.anims[k]
				self.select[f"shape:defend/character:{char}"] = self.turn(f"psiv.defend.{char}", d, until=d["marks"]["turns"][1])
		if "shape:defend/character:alys" in self.select:
			self.select["shape:defend"] = self.select["shape:defend/character:alys"]
		self.escape()
		self.escape_refused()
		self.defeat_states()
		# The table's own reactions draw what the original does not: a shake and a red tint at the release.
		self.scripts["psiv.react_none"] = {"length": "$rest", "tracks": []}
		for key in ("react:damage", "react:critical", "react:instant_defeat"):
			self.select[key] = "psiv.react_none"
		transitions, battle = self.transitions()
		self.scripts.update(battle)
		placements = self.placements()
		numbers = self.numbers()
		# Poses: blanks resolved, then frames and ms.
		figure_plans = []
		for key, fs in sorted(self.fig.items()):
			plan = fs.plan()
			anims = {}
			for name, seq in self.poses.get(key, {}).items():
				blank = fs.final_blank()
				anims[name] = frames_ms([(n, blank if i == -2 else i) for n, i in seq])
			if plan or anims:
				side, fid = key.split(":")
				figure_plans.append({"side": side, "id": fid, "view": "back" if side == "party" else "side", "plan": plan, "animations": anims})
		figures = {key: {"states": states} for key, states in sorted(self.states.items())}
		# The engine's default flash limit stays on: some original strobes are faster, and the reduced replacements damp them.
		# loc_8684 writes the body of the member choosing alone; the actions' recordings say which members they draw.
		doc = {"version": 1, "settings": {"rate": RATE, "log_timing": "release", "solo": ["command"]}, "weapon_classes": dict(sorted(weapon_classes.items())),
			"placements": placements, "select": dict(sorted(self.select.items())), "scripts": self.scripts, "figures": figures,
			"numbers": numbers, "transitions": transitions}
		(OUT / "battle_animation.json").write_text(json.dumps(doc, separators=(",", ":")))
		effects = []
		for name in sorted(self.effects_used):
			sh = self.sheets[name]
			if name in GENERATED or any(name.startswith(g + "_") for g in ("slash", "burst", "nova")):
				raise SystemExit(f"sheet '{name}' collides with a generated effect id")
			effects.append({"id": name, "image": f"effects/anim/{name}.png", "frame": sh["cell"], "frames": list(range(sh["frames"] + 1)), "ms": 17, "scale": 1,
				"source": sh["image"]})
		(OUT / "battle_animation.assets.json").write_text(json.dumps({"effects": effects, "figures": figure_plans}, separators=(",", ":")))
		unused = sorted(set(self.anims) - self.used)
		report = {"scripts": len(self.scripts), "select_keys": len(self.select), "effects": len(effects), "figures_changed": len(figure_plans),
			"recordings": len(self.anims), "flash_peak": {"count": self.flash_peak[0], "script": self.flash_peak[1]}, "recordings_used": len(self.used & set(self.anims)), "recordings_unused": unused,
			"keys_by_kind": dict(Counter(k.split(":")[0] for k in self.select)), "not_expressible": dict(self.gap_count.most_common()),
			"attack_variants": variants, "target_fighters": self.target_map, "by_script": dict(sorted(self.gaps.items()))}
		(OUT / "battle_animation.report.json").write_text(json.dumps(report, indent="\t"))
		print(f"{len(self.scripts)} scripts, {len(self.select)} select keys, {len(effects)} effect sheets, {len(figure_plans)} figures; "
			f"{report['recordings_used']}/{len(self.anims)} recordings used")
		for kind, n in self.gap_count.most_common():
			print(f"  {n:5d}  {kind}")

	def placements(self):
		places = defaultdict(Counter)
		for a in self.anims.values():
			en = [f for f in a["figures"] if f["side"] == "enemy" and f["fighter"] <= 8]
			xs = [runs_at(f["x"], 0) for f in en]
			xs = [x for x in xs if x is not None and 0 <= x <= 320]
			if xs and len(xs) == len([f for f in en if runs_at(f["x"], 0) is not None]):
				places[len(xs)][tuple(xs)] += 1
		return {f"count:{n}": [[x, GROUND] for x in c.most_common(1)[0][0]] for n, c in sorted(places.items()) if 1 <= n <= 5}


def main():
	ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
	ap.add_argument("--assets", type=Path, default=ROOT / "source-material/import/assets", help="the art import's asset directory")
	ap.add_argument("--data", type=Path, default=GAME, help="the game data the scripts are for (its game.json's core_data)")
	args = ap.parse_args()
	Converter(args.assets, args.data).run()


if __name__ == "__main__":
	main()
