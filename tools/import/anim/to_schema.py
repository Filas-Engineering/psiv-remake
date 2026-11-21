"""Convert animations.json to the sample's draft battle animation schema (docs/battle-animation.md on main).

    ~/tools/venv/bin/python -I tools/import/anim/to_schema.py

Reads source-material/import/anim/(animations.json, sheets.json, ability_map.json) and the converted core data,
writes beside them:

    battle_animation.json         version 1: select, scripts, effects, figures, numbers, transitions
    battle_animation.assets.json  the assets.json entries the scripts name: `effects` (one per sheet) and
                                  `figures` (members seen from behind, enemies) with their animations
    battle_animation.report.json  what the draft could not take: per script and in total

animations.json stays the source of truth; this file only re-expresses it. Times are the recorded 60 Hz frames.
A recorded turn has no banner or animate step of its own (the name window opens while the member comes out),
so `forward` runs to the first effect, `effect` to the hit, `result` to the number's end and `back` to the
turn's end; `banner` and `animate` are 0 long.
"""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import psiv  # noqa: E402
from rec import OUT, ROOT  # noqa: E402

CORE = ROOT / "source-material/import/core"
MAX_SCRIPT = 600


def ms(frames):
	return max(1, round(frames * 1000 / 60))


def ct(transform):
	if "multiply" in transform:
		return {"multiply": transform["multiply"]}
	if "tint" in transform:
		return {"tint": transform["tint"], "amount": transform["amount"]}
	if "add" in transform:
		return {"add": transform["add"]}
	return {"tint": transform["recolor"], "amount": 0.5}


class Converter:
	def __init__(self):
		self.anims = json.loads((OUT / "animations.json").read_text())["animations"]
		self.sheets = json.loads((OUT / "sheets.json").read_text())["sheets"]
		self.amap = json.loads((OUT / "ability_map.json").read_text())
		self.enemy_ids = [e["id"] for e in json.loads((CORE / "enemies.json").read_text())["enemies"]]
		self.combos = json.loads((CORE / "combos.json").read_text())["combos"]
		self.equipment = json.loads((CORE / "equipment.json").read_text())["equipment"]
		self.scripts, self.effects, self.select = {}, {}, {}
		self.figure_anims = defaultdict(dict)       # figure key -> {animation: {"frames", "ms"}}
		self.figure_sheet = {}
		self.figure_states = defaultdict(dict)
		self.gaps = defaultdict(list)
		self.gap_count = Counter()

	def gap(self, script, kind, detail=None):
		self.gap_count[kind] += 1
		self.gaps[script].append(kind if detail is None else f"{kind}: {detail}")

	# --- figures -------------------------------------------------------
	def figure_key(self, fig):
		if fig["side"] == "member":
			return f"party:{fig['id']}"
		eid = int(fig["sheet"].split("_")[1], 16) if fig["sheet"] else None
		return f"enemy:{self.enemy_ids[eid]}" if eid is not None and eid < len(self.enemy_ids) else None

	def add_pose(self, fig, name, t0, t1):
		"""A figure animation from the pictures a figure showed in [t0, t1)."""
		key = self.figure_key(fig)
		if not key or not fig["sheet"]:
			return None
		self.figure_sheet[key] = fig["sheet"]
		runs = fig["frames"] + [[t1, None]]
		frames, lengths = [], []
		for (a, f), (b, _) in zip(runs, runs[1:]):
			a, b = max(a, t0), min(b, t1)
			if b > a and f is not None and f >= 0:
				frames.append(f)
				lengths.append(b - a)
		if not frames:
			return None
		self.figure_anims[key].setdefault(name, {"frames": frames, "ms": [ms(x) for x in lengths]})
		self.figure_states[key].setdefault(name.replace("attack_", "attack:", 1) if name.startswith("attack_") else name,
			{"pose": name, "length": sum(lengths)})
		return name

	def state_span(self, fig, names, end):
		spans = [(t, s) for t, s in fig["states"]] + [(end, "end")]
		t0 = next((t for t, s in spans if s in names), None)
		if t0 is None:
			return None
		t1 = next((t for t, s in spans if t > t0 and s not in names), end)
		return t0, t1

	# --- one script ----------------------------------------------------
	def script(self, sid, a, pose_name):
		marks, length = a["marks"], a["length"]
		turns = marks.get("turns", [0])
		end = min(marks.get("round_end", length), length)
		user = next((f for f in a["figures"] if f.get("role") == "user"), None)
		t_fx = marks.get("effect")
		t_hit = marks.get("hit", marks.get("number"))
		sounds = [s for s in a["sounds"] if s[0] < end]
		if t_fx is None:
			t_fx = t_hit if t_hit is not None else (sounds[0][0] if sounds else end)
		if t_hit is None:
			t_hit = max([s["start"] + s["length"] for s in a["sprites"]] + [t_fx])
			t_hit = min(t_hit, end)
		t_hit = max(t_hit, t_fx)
		closes = [x["close"] for x in a["numbers"]]
		t_res = min(end, max(closes)) if closes else t_hit
		t_res = max(t_res, t_hit)
		phases = {"forward": t_fx, "banner": 0, "animate": 0, "effect": t_hit - t_fx, "result": t_res - t_hit,
			"back": max(0, end - t_res)}
		total = sum(phases.values())
		if total > MAX_SCRIPT:
			self.gap(sid, "longer than 600 frames", total)
			over = total - MAX_SCRIPT
			for ph in ("back", "result", "effect", "forward"):
				cut = min(over, phases[ph])
				phases[ph] -= cut
				over -= cut
			total = MAX_SCRIPT
		tracks = []
		if user and pose_name:
			name = self.add_pose(user, pose_name, 0, end)
			if name:
				tracks.append({"id": "user", "type": "pose", "on": "user", "at": 0, "pose": name, "length": min(end, total)})
		for k, s in enumerate(a["sprites"]):
			if s["start"] >= total or not s["sheet"]:
				continue
			sh = self.sheets[s["sheet"]]
			eid = f"{sid}.{k}"
			frames = [f if f >= 0 else sh["blank"] for f, d in s["frames"]]
			eff = {"sheet": s["sheet"], "frames": frames, "durations": [d for f, d in s["frames"]],
				"origin": [round(sh["origin"][0] / sh["cell"][0], 4), round(sh["origin"][1] / sh["cell"][1], 4)],
				"anchor": "center"}
			track = {"id": f"sprite{k}", "type": "sprite", "at": s["start"], "effect": eid, "length": min(s["length"], total - s["start"])}
			anc = s["anchor"]
			path = s["path"]
			moves = len(path) > 2 or (len(path) == 2 and path[0][1:] != path[-1][1:])
			if anc["to"] == "screen" or anc["to"].startswith("fighter:"):
				x, y = path[0][1], path[0][2]
				track["spawn"] = f"screen:{x / 3.2:.1f}%,{y / 2.24:.1f}%"
				if anc["to"] != "screen":
					self.gap(sid, "sprite beside a figure that is neither the user nor a target")
			else:
				track["spawn"] = anc["to"]
				fig = next(f for f in a["figures"] if f["fighter"] == anc["fighter"])
				w, h = fig["rect"][2], fig["rect"][3]
				eff["offset"] = [f"{anc['offset'][0] / w:.3f}w", f"{anc['offset'][1] / h:.3f}h"]
			if s["priority"]:
				track["layer"] = "top"
			if moves:
				self.gap(sid, "sprite moves along a recorded path", f"{s['object']} {len(path)} keys")
			self.effects[eid] = eff
			tracks.append(track)
		for t, _, name in sounds:
			if t < total:
				tracks.append({"type": "sound", "at": t, "cue": name.lower()})
		for line in a["palette"]:
			on = {"backdrop": "backdrop", "enemies": "enemies", "members_and_windows": "party"}.get(line["role"])
			if not on:
				continue
			keys = [[k["t"], ct(k["transform"]) if "transform" in k else {}] for k in line["keys"] if k["t"] < total]
			if any(c for _, c in keys):
				tracks.append({"type": "color", "on": on, "at": 0, "mode": "keys", "keys": keys, "ease": "step"})
				if any("recolor" in k.get("transform", {}) for k in line["keys"]):
					self.gap(sid, "palette line recolored (not a multiply, add or single tint)", line["role"])
		if "scroll" in a:
			keys = [k for k in a["scroll"]["keys"] if k[0] < total]
			busy = [k[0] for k in keys if any(k[1:])]
			if busy:
				t0 = busy[0]
				t1 = next((k[0] for k in keys if k[0] > busy[-1]), total)
				tracks.append({"type": "shake", "at": t0, "amplitude": min(32, a["scroll"]["amplitude"] * 3),
					"length": max(1, t1 - t0), "decay": "none", "pattern": "script"})
				self.gap(sid, "shake follows recorded scroll offsets (per plane, per frame)")
		opens = sorted({x["open"] for x in a["numbers"] if x["open"] >= t_hit and x["open"] < total})
		if opens:
			tracks.append({"type": "release", "at": [max(t_hit, t) for t in opens] if len(opens) > 1 else max(t_hit, opens[0]),
				"unit": "target"})
		if len(turns) > 2 and a["source"].get("kind") not in ("combo",):
			self.gap(sid, "sequence holds more than one turn; the script is the first", len(turns) - 1)
		self.scripts[sid] = {"phases": phases, "tracks": tracks}
		return sid

	# --- everything ----------------------------------------------------
	def run(self):
		sid_of = lambda k: k.lower()
		for aid, k in self.amap["abilities"].items():
			if not k:
				continue
			kind = self.anims[k]["source"].get("kind")
			pose = "cast" if kind == "tech" else "item" if kind == "item" else f"skill_{aid}"
			sid = self.script(sid_of(k), self.anims[k], pose)
			self.select[f"item:{aid[4:]}" if aid.startswith("use_") else f"ability:{aid}"] = sid
		for iid, k in self.amap["items"].items():
			if k:
				self.select[f"item:{iid}"] = self.script(sid_of(k), self.anims[k], "item")
		for combo_id, k in self.amap["combos"].items():
			if not k:
				continue
			sid = self.script(sid_of(k), self.anims[k], f"combo_{combo_id[6:]}")
			for recipe in self.combos:
				if recipe["result"] == combo_id:
					self.select[f"combo:{recipe['id']}"] = sid
		for enemy, acts in self.amap["enemies"].items():
			for act, k in acts.items():
				if not k:
					continue
				a = self.anims[k]
				if act == "felled":
					fig = next((f for f in a["figures"] if f["side"] == "enemy" and f.get("role", "") and f["role"].startswith("target")), None)
					if fig:
						hurt = self.state_span(fig, ("damage_animation",), a["length"])
						dead = self.state_span(fig, ("dead",), a["length"])
						if hurt:
							self.add_pose(fig, "hurt", *hurt)
							self.add_pose(fig, "idle", 0, hurt[0])
						if dead and self.add_pose(fig, "defeat", *dead):
							self.figure_states[self.figure_key(fig)]["defeat"] = {"kind": "fade", "pose": "defeat",
								"length": dead[1] - dead[0]}
					continue
				action = "attack" if "attack" in act.split("_")[:2] else act
				pose = "attack" if action == "attack" else f"skill_{act[6:] if act.startswith('enemy_') else act}"
				self.select[f"enemy:{enemy}/{action}"] = self.script(sid_of(k), a, pose)
		for aid, found in self.amap["vehicles"].items():
			for veh, k in found.items():
				if k:
					sid = self.script(sid_of(k), self.anims[k], None)
					self.select.setdefault(f"ability:{aid}", sid)
		variants = []
		cat_of = {psiv.norm(e["id"]): e["category"] for e in self.equipment if e.get("slot") == "weapon"}
		for at in self.amap["attacks"]:
			k = at["animation"]
			pose = f"attack_w{at['weapon_index']:02x}_{at['hands']}"
			sid = self.script(sid_of(k), self.anims[k], pose)
			cat = cat_of.get(psiv.norm(at["item"]))
			variants.append({"character": at["character"], "weapon_index": at["weapon_index"], "hands": at["hands"],
				"category": cat, "items": self.amap["weapon_indexes"].get(f"{at['weapon_index']:02X}", []), "script": sid})
			if cat:
				self.select.setdefault(f"weapon:{cat}", sid)
		# members hit, felled and defending: figure states
		for k, a in self.anims.items():
			if not k.startswith("reaction."):
				continue
			char, what = k[9:].rsplit("_", 1)
			fig = next((f for f in a["figures"] if f["side"] == "member" and f["id"] == char), None)
			if not fig:
				continue
			if what == "hit":
				span = self.state_span(fig, ("damage_animation",), a["length"])
				if span:
					self.add_pose(fig, "hurt", *span)
				idle = self.state_span(fig, ("targeted",), a["length"])
				if idle:
					self.add_pose(fig, "idle", idle[0], idle[0] + 1)
			elif what == "felled":
				span = self.state_span(fig, ("dead",), a["length"])
				if span:
					self.add_pose(fig, "defeat", *span)
			elif what == "defend":
				span = self.state_span(fig, ("defend",), a["length"])
				if span:
					self.add_pose(fig, "defend", *span)
		transitions, battle = self.transition()
		self.scripts.update(battle)
		numbers = self.numbers()
		figures = {key: {"states": states} for key, states in sorted(self.figure_states.items())}
		doc = {"version": 1, "select": dict(sorted(self.select.items())), "scripts": self.scripts, "effects": self.effects,
			"figures": figures, "numbers": numbers, "transitions": transitions}
		(OUT / "battle_animation.json").write_text(json.dumps(doc, separators=(",", ":")))
		used = {e["sheet"] for e in self.effects.values()}
		assets = {"effects": [{"id": name, "image": sh["image"], "frame": sh["cell"], "frames": list(range(sh["frames"] + 1)),
				"ms": 17, "scale": 1} for name, sh in sorted(self.sheets.items()) if name in used],
			"figures": []}
		for key, anims in sorted(self.figure_anims.items()):
			side, fid = key.split(":")
			sh = self.sheets[self.figure_sheet[key]]
			entry = {"id": fid, "side": side, "image": sh["image"], "frame": sh["cell"], "foot": sh["origin"][1], "scale": 1,
				"idle": anims.get("idle", {"frames": [0], "ms": [400]}),
				"animations": {n: v for n, v in anims.items() if n != "idle"}}
			if side == "party":
				entry["view"] = "back"
			assets["figures"].append(entry)
		(OUT / "battle_animation.assets.json").write_text(json.dumps(assets, separators=(",", ":")))
		report = {"scripts": len(self.scripts), "select_keys": len(self.select), "effects": len(self.effects),
			"figures": len(assets["figures"]), "not_expressible": dict(self.gap_count.most_common()),
			"attack_variants": variants, "by_script": dict(sorted(self.gaps.items()))}
		(OUT / "battle_animation.report.json").write_text(json.dumps(report, indent="\t"))
		print(f"{len(self.scripts)} scripts, {len(self.select)} select keys, {len(self.effects)} effect animations, "
			f"{len(assets['figures'])} figures; not expressible: {dict(self.gap_count.most_common())}")

	def transition(self):
		"""The encounter's way in, measured on system.encounter_normal: the field's palette rises to white, the
		screen stays white while the battle loads, then the battle's palette comes down from white."""
		a = self.anims.get("system.encounter_normal")
		line = next((l for l in (a or {}).get("palette", []) if l["line"] == 0), None)
		if not line:
			return {}, {}
		white = [k["t"] for k in line["keys"] if set(k["colors"][1:]) == {"#fcfcfc"}]
		if not white:
			return {}, {}
		cover, last_white = white[0], white[-1]
		reveal_end = max(k["t"] for k in line["keys"]) + 2
		transitions = {"psiv.encounter": {"kind": "fade", "color": "#fcfcfc"}}
		script = {"psiv.transition_in": {"phases": {"cover": cover, "hold": last_white - cover, "reveal": reveal_end - last_white},
			"tracks": [{"type": "transition", "transition": "psiv.encounter"}]}}
		self.select["battle:transition_in"] = "psiv.transition_in"
		self.gap("psiv.transition_in", "the cover rises to white one colour level every 4 frames, the reveal falls one level every "
			"2 frames (stepped, not smooth), and during the reveal the figures' plane slides up into place while the backdrop "
			"slides down into place, 16 px a frame for 14 frames")
		return transitions, script

	def numbers(self):
		"""The damage window's timing: frames it takes to open, stays and closes, over every recording."""
		opening, shown = Counter(), Counter()
		for a in self.anims.values():
			for x in a["numbers"]:
				if x["shown"] is not None:
					opening[x["shown"] - x["open"]] += 1
					shown[x["close"] - x["shown"]] += 1
		if not shown:
			return {}
		o, s = opening.most_common(1)[0][0], shown.most_common(1)[0][0]
		style = {"motion": "pop", "pop": 1, "pop_time": o, "life": o + s, "fade": 1, "rise": 0}
		self.gap("numbers", "the number stands in a framed window that opens sideways over the target's column, at a fixed row; it does not rise or fade")
		return {k: dict(style) for k in ("damage", "critical", "weak", "resisted", "heal", "miss")}


if __name__ == "__main__":
	Converter().run()
