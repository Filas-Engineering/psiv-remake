"""Turn the recorded sequences into engine-neutral data.

    ~/tools/venv/bin/python -I tools/import/anim/build.py

Reads source-material/import/anim/frames/**/(meta.json, trace.json.gz) and sheets/frames*, writes under
source-material/import/anim/:

    sheets/NAME.png, sheets.json    one grid per battle object, member and enemy: every picture it showed
    animations.json                 one timeline per sequence (60 Hz frames from the turn's first frame)
    ability_map.json                converted ability, item, enemy action, combination and attack ids to animations
    battle_presentation.draft.json  the same, cut down to the sample's presentation table
    assets_effects.draft.json       the `effects` entries of assets.json for the sheets the draft names
    RECONCILE.md, COVERAGE.md       mapping-frame durations in the ROM against the recorded runs; what is covered

The schema of animations.json is described in SPEC.md ("animations.json").
"""
import gzip
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import psiv  # noqa: E402
from battle import ROUTINE_NAMES  # noqa: E402
from rec import OUT, ROM, ROOT  # noqa: E402

CORE = ROOT / "source-material/import/core"
UI_OBJECTS = {"BattleObj_ComdCursor", "BattleObj_ComdCursorFixed", "BattleObj_EnemyTargetCursor",
	"BattleObj_AllyTargetCursor", "BattleObj_Null"}
FIGHTER_BASE = 0xFFFF4400


def colour(c):
	return f"#{(c >> 1 & 7) * 36:02x}{(c >> 5 & 7) * 36:02x}{(c >> 9 & 7) * 36:02x}"


def rgb(c):
	return ((c >> 1 & 7) * 36, (c >> 5 & 7) * 36, (c >> 9 & 7) * 36)


# --- sheets ------------------------------------------------------------
OBJECT_BASE = 0xFFFFD000


def load_index():
	"""The recorders' picture indexes, merged: {label: {key: entry}}."""
	merged = defaultdict(dict)
	for p in sorted((OUT / "sheets").glob("frames_*.json")):
		for label, entries in json.loads(p.read_text()).items():
			for key, e in sorted(entries.items(), key=lambda kv: kv[1]["n"]):
				merged[label].setdefault(key, e)
	return merged


def group_of(objs, o, generic, seq):
	"""The object that drives a generic one (BattleObj_AbilityAnim plays the pictures of every technique): its
	parent pointer followed to an object that is not generic, else the frame's first such object, else the
	sequence. None for an object that has its own sheet."""
	if o["label"] not in generic:
		return None
	by_slot = {x["slot"]: x for x in objs}
	cur = o
	for _ in range(4):
		p = int(cur["raw"][0x78:0x80], 16)
		slot = (p - OBJECT_BASE) // 0x40
		if not (OBJECT_BASE <= p < OBJECT_BASE + 64 * 0x40) or slot not in by_slot or by_slot[slot] is cur:
			break
		cur = by_slot[slot]
		if cur["label"] not in generic:
			return cur["label"]
	for x in sorted(objs, key=lambda x: x["slot"]):
		if x["label"] not in generic and x["label"] not in UI_OBJECTS:
			return x["label"]
	return seq


def sheet_name(label, group):
	name = re.sub(r"[^a-z0-9_]", "_", label.lower().replace("battleobj_", ""))
	if group:
		name += "_" + re.sub(r"[^a-z0-9_]", "_", group.lower().replace("battleobj_", "").replace("/", "_"))
	return name


def build_sheets(merged, usage):
	"""Pack each sheet's pictures into one grid. usage: {(label, group): {key: None}} for the split labels.
	Returns the index and {(label, group): (sheet name, {key: frame})}."""
	index, lookup = {}, {}
	jobs = [((label, None), list(entries)) for label, entries in merged.items() if not any(l == label for l, g in usage)]
	jobs += [(k, list(v)) for k, v in usage.items()]
	for (label, group), keys in sorted(jobs, key=lambda j: (j[0][0], j[0][1] or "")):
		entries = {k: merged[label][k] for k in keys}
		left = max(e["ox"] for e in entries.values())
		top = max(e["oy"] for e in entries.values())
		right = max(e["w"] - e["ox"] for e in entries.values())
		bottom = max(e["h"] - e["oy"] for e in entries.values())
		cw, ch = max(1, left + right), max(1, top + bottom)
		# one empty cell follows the pictures (`blank`): a frame for the moments the object hides itself
		cols = min(len(keys) + 1, max(1, min(16, 2048 // cw)))
		rows = -(-(len(keys) + 1) // cols)
		sheet = Image.new("RGBA", (cols * cw, rows * ch), (0, 0, 0, 0))
		for n, key in enumerate(keys):
			e = entries[key]
			im = Image.open(OUT / "sheets/frames" / label / f"{key}.png")
			sheet.paste(im, ((n % cols) * cw + left - e["ox"], (n // cols) * ch + top - e["oy"]))
		name = sheet_name(label, group)
		sheet.save(OUT / "sheets" / f"{name}.png")
		kind = "member" if label.startswith("party_") else "enemy" if label.startswith("enemy_") else "effect"
		index[name] = {"image": f"sheets/{name}.png", "kind": kind, "source": label, "cell": [cw, ch],
			"origin": [left, top], "columns": cols, "frames": len(keys), "blank": len(keys),
			"lines": sorted({line for e in entries.values() for line in e["lines"]}),
			"boxes": [[left - e["ox"], top - e["oy"], e["w"], e["h"]] for e in entries.values()]}
		if group:
			index[name]["driven_by"] = group
		lookup[(label, group)] = (name, {k: n for n, k in enumerate(keys)})
	(OUT / "sheets.json").write_text(json.dumps({"version": 1, "sheets": index}, separators=(",", ":")))
	return index, lookup


# --- timelines ---------------------------------------------------------
def runs(values):
	"""[[first frame, value]] for each change."""
	out, last = [], object()
	for t, v in enumerate(values):
		if v != last:
			out.append([t, v])
			last = v
	return out


def linear_keys(points):
	"""points: [(t, x, y)] for consecutive frames. Keys such that linear interpolation between them, rounded
	toward the earlier key's step, gives every point back: a new key where the per-frame step changes."""
	if not points:
		return []
	keys = [list(points[0])]
	step = None
	for a, b in zip(points, points[1:]):
		d = (b[1] - a[1], b[2] - a[2])
		if step is not None and d != step:
			keys.append(list(a))
		step = d
	if len(points) > 1:
		keys.append(list(points[-1]))
	out = []
	for k in keys:
		if not out or out[-1] != k:
			out.append(k)
	return out


def fighter_fields(raw):
	b = bytes.fromhex(raw)
	x = int.from_bytes(b[0x0C:0x0E], "big", signed=True) - 128
	return int.from_bytes(b[2:4], "big") & 0x7FFF, x


def ct_summary(base, now):
	"""How a palette line changed from its resting colours, as the nearest colour transform."""
	pairs = [(rgb(a), rgb(b)) for a, b in zip(base[1:], now[1:])]
	if all(a == b for a, b in pairs):
		return None
	if len({b for _, b in pairs}) == 1:
		return {"tint": "#%02x%02x%02x" % pairs[0][1], "amount": 1}
	if all(b[i] <= a[i] for a, b in pairs for i in range(3)):
		mul = []
		for i in range(3):
			num, den = sum(b[i] for _, b in pairs), sum(a[i] for a, _ in pairs)
			mul.append(round(num / den, 3) if den else 1)
		return {"multiply": mul}
	if all(b[i] >= a[i] for a, b in pairs for i in range(3)):
		add = [round(sum(b[i] - a[i] for a, b in pairs) / len(pairs)) for i in range(3)]
		return {"add": "#%02x%02x%02x" % tuple(min(255, v) for v in add)}
	mean = [round(sum(b[i] for _, b in pairs) / len(pairs)) for i in range(3)]
	return {"recolor": "#%02x%02x%02x" % tuple(mean)}


def animation(meta, frames, lookup, sheets, rom, durations, generic):
	n = len(frames)
	enemy_names = psiv.ids("EnemyID")
	party = meta.get("party", [])
	out = {"source": {k: meta[k] for k in ("name", "kind", "rom_id", "ability", "actions", "parts", "enemy",
		"enemy_name", "weapon_index", "item_type", "vehicle", "start_frame") if k in meta}, "length": n}

	# figures: every fighter's state, picture and place
	figures, rects = [], {}
	for slot in range(12):
		key = str(slot)
		present = [key in f["fighters"] for f in frames]
		if not any(present):
			continue
		routines = [fighter_fields(f["fighters"][key])[0] if key in f["fighters"] else None for f in frames]
		if slot < 5:
			if slot >= len(party) or party[slot] >= 11:
				continue
			label, role_kind = f"party_{psiv.CHARS[party[slot]]}", "member"
			who = psiv.CHARS[party[slot]]
		elif slot < 9:
			eid = (meta.get("enemies") or [None] * 4)[slot - 5]
			name = enemy_names.get(eid, "unknown").lower() if eid is not None else "unknown"
			label, role_kind, who = f"enemy_{eid:02X}_{name}" if eid is not None else None, "enemy", name
			if label is None:
				# an enemy that joined during the recording: the sheet that holds its first picture
				first_key = next((f["figs"][key] for f in frames if key in f["figs"]), None)
				label = next((l for (l, g), (_, km) in lookup.items() if l.startswith("enemy_") and first_key in km), None)
				who = label.split("_", 2)[2] if label else "unknown"
		else:
			continue
		sheet, keymap = lookup.get((label, None), (None, {}))
		pics = [keymap.get(f["figs"].get(key), -1) if key in f["figs"] else -1 for f in frames]
		xs = [f["figs"].get(key + "x") if slot < 5 else (fighter_fields(f["fighters"][key])[1] if key in f["fighters"] else None)
			for f in frames]
		first = next((t for t, p in enumerate(pics) if p >= 0), None)
		rect = None
		if first is not None and sheet:
			bx, by, bw, bh = sheets[sheet]["boxes"][pics[first]]
			ox, oy = sheets[sheet]["origin"]
			cx = xs[first] if xs[first] is not None else 160
			rect = [cx - ox + bx, (168 if slot < 5 else 120) - oy + by, bw, bh]
			# where the figure stands at each frame it is shown (a member moves to the middle to act)
			rects[slot] = [[(xs[t] if xs[t] is not None else cx) - ox + bx, rect[1], bw, bh] if pics[t] >= 0 else None
				for t in range(n)]
		fig = {"fighter": slot, "side": role_kind, "id": who, "sheet": sheet, "rect": rect,
			"states": [[t, ROUTINE_NAMES.get(v, f"routine_{v:X}") if v is not None else "absent"] for t, v in runs(routines)],
			"frames": runs(pics), "x": runs(xs)}
		figures.append(fig)
	out["figures"] = figures

	# roles from the commands written for the sequence
	roles = {}
	for k, a in enumerate(meta.get("actions", [])):
		roles[a["actor"] - 1] = "user" if k == 0 else f"actor:{k}"
	reacted = []
	for fig in figures:
		if fig["fighter"] in roles:
			continue
		if any(s in ("damage_animation", "take_damage", "show_damage", "open_damage_window", "dead", "targeted")
				for _, s in fig["states"]):
			reacted.append(fig["fighter"])
	for k, slot in enumerate(reacted):
		roles[slot] = f"target:{k}"
	for fig in figures:
		fig["role"] = roles.get(fig["fighter"])

	def anchor_for(o_raw, x, y, t):
		"""The figure a sprite belongs with: the one it starts on or beside, else the fighter its target or
		parent pointer names."""
		shown = {slot: r[min(t, n - 1)] for slot, r in rects.items() if r[min(t, n - 1)]}
		best = None
		for slot, (rx, ry, rw, rh) in shown.items():
			dx = max(rx - x, 0, x - (rx + rw))
			dy = max(ry - y, 0, y - (ry + rh))
			d = dx + dy + (abs(rx + rw / 2 - x) + abs(ry + rh / 2 - y)) / 100
			if dx + dy <= 24 and (best is None or d < best[0]):
				best = (d, slot)
		if best:
			return best[1], "position"
		b = bytes.fromhex(o_raw)
		for off in (0x38, 0x3C):
			p = int.from_bytes(b[off:off + 4], "big")
			slot = (p - FIGHTER_BASE) // 0x40
			if FIGHTER_BASE <= p < FIGHTER_BASE + 12 * 0x40 and (p - FIGHTER_BASE) % 0x40 == 0 and slot in shown:
				return slot, "target_pointer" if off == 0x38 else "parent_pointer"
		return None, "screen"

	# sprites: one track per battle object instance
	tracks, live = [], {}
	for t in range(n + 1):
		objs = {o["slot"]: o for o in frames[t]["objs"]} if t < n else {}
		for slot in list(live):
			o = objs.get(slot)
			if o is None or o["label"] != live[slot]["label"]:
				tracks.append(live.pop(slot))
		for slot, o in objs.items():
			if o["label"] in UI_OBJECTS:
				continue
			tr = live.get(slot)
			if tr is None:
				tr = live[slot] = {"label": o["label"], "object_id": o["id"], "start": t, "_pos": [], "_pic": [], "_raw": o["raw"],
					"_maps": [], "_group": group_of(frames[t]["objs"], o, generic, meta["name"])}
			tr["_pos"].append((t, o["x"], o["y"]))
			tr["_pic"].append(o.get("frame"))
			tr["_maps"].append(int(o["raw"][0x18:0x20], 16) & 0xFFFFFF if o.get("frame") else None)
			tr["priority"] = bool(o.get("pri")) or tr.get("priority", False)
	sprites = []
	for tr in sorted(tracks, key=lambda tr: tr["start"]):
		if not any(tr["_pic"]):
			continue
		sheet, keymap = lookup.get((tr["label"], tr["_group"]), (None, {}))
		pics = [keymap.get(k, -1) if k else -1 for k in tr["_pic"]]
		t0, x0, y0 = next((t, x, y) for (t, x, y), p in zip(tr["_pos"], pics) if p >= 0)
		slot, how = anchor_for(tr["_raw"], x0, y0, t0)
		rel = None
		if slot is not None:
			rx, ry, rw, rh = rects[slot][min(t0, n - 1)]
			rel = {"to": roles.get(slot, f"fighter:{slot}"), "fighter": slot, "found_by": how,
				"offset": [x0 - (rx + rw // 2), y0 - (ry + rh // 2)]}
		frames_rl = [[v, 0] for _, v in runs(pics)]
		edges = [t for t, _ in runs(pics)] + [len(pics)]
		for k in range(len(frames_rl)):
			frames_rl[k][1] = edges[k + 1] - edges[k]
		sprites.append({"sheet": sheet, "object": tr["label"], "object_id": f"${tr['object_id']:03X}", "start": tr["start"],
			"length": len(pics), "priority": tr["priority"], "frames": frames_rl, "anchor": rel or {"to": "screen"},
			"path": linear_keys(tr["_pos"])})
		# the ROM's duration of each mapping frame against the run it was shown for
		maps = tr["_maps"]
		mruns = runs(maps)
		for k, (t0, m) in enumerate(mruns):
			if m is None or m >= len(rom) or k == 0 or k == len(mruns) - 1:
				continue   # the first and last runs are cut by the object's own start and end
			shown = mruns[k + 1][0] - t0
			durations.append((meta["name"], tr["label"], m, rom[m - 1], shown))
	out["sprites"] = sprites
	out["objects"] = sorted({o["label"] for f in frames for o in f["objs"] if o["label"] not in UI_OBJECTS})

	# palette: lines that change, with the nearest colour transform
	pal = [0] * 64
	pals = []
	for f in frames:
		for i, c in (f.get("pal") or {}).items():
			pal[int(i)] = c
		pals.append(list(pal))
	enemy_lines = {line for fig in figures if fig["side"] == "enemy" and fig["sheet"] for line in sheets[fig["sheet"]]["lines"]}
	# the resting palette is the first frame's, unless the battle is still fading in
	base = pals[0]
	palette = []
	for line in range(4):
		rows = [p[line * 16:line * 16 + 16] for p in pals]
		if all(r == rows[0] for r in rows):
			continue
		role = "backdrop" if line == 0 else "enemies" if line in enemy_lines else "members_and_windows" if line == 3 else "effects"
		keys = []
		for t, row in runs(rows):
			key = {"t": t, "colors": [colour(c) for c in row]}
			ct = ct_summary(base[line * 16:line * 16 + 16], row)
			if ct:
				key["transform"] = ct
			keys.append(key)
		palette.append({"line": line, "role": role, "keys": keys})
	out["palette"] = palette

	# scroll: screen shakes
	base_scroll = frames[0]["scroll"]
	moved = [[s[i] - base_scroll[i] for i in range(4)] for s in (f["scroll"] for f in frames)]
	if any(any(m) for m in moved):
		out["scroll"] = {"keys": [[t] + v for t, v in runs(moved)], "plane_order": ["h_a", "h_b", "v_a", "v_b"],
			"amplitude": max(abs(v) for m in moved for v in m)}
	out["sounds"] = [[t, s, psiv.sound_name(s)] for t, f in enumerate(frames) for s in f["snd"]]
	redraws = [t for t, v in runs([f.get("plane_b") for f in frames])][1:]
	if redraws:
		out["backdrop_redraws"] = redraws

	# windows (cell rectangles to pixels) and the damage numbers
	wins = runs([tuple(tuple(w) for w in f["wins"]) for f in frames])
	out["windows"] = [[t, [[c0 * 8, r0 * 8, (c1 - c0) * 8, (r1 - r0) * 8] for c0, r0, c1, r1 in w]] for t, w in wins]
	numbers = []
	for fig in figures:
		st = fig["states"] + [[n, "end"]]
		for k, (t, s) in enumerate(st[:-1]):
			if s == "open_damage_window":
				show = next((st[j] for j in range(k + 1, len(st)) if st[j][1] != "open_damage_window"), None)
				end = next((st[j][0] for j in range(k + 1, len(st)) if st[j][1] not in ("open_damage_window", "show_damage")), n)
				value = frames[min(n - 1, show[0] if show else t)]["damage"][fig["fighter"]]
				numbers.append({"fighter": fig["fighter"], "role": fig["role"], "open": t,
					"shown": show[0] if show and show[1] == "show_damage" else None, "close": end, "value": value})
	out["numbers"] = numbers

	# marks
	marks = {}
	fx = [s["start"] for s in sprites]
	if fx:
		marks["effect"] = min(fx)
	hits = [t for fig in figures for t, s in fig["states"] if s == "damage_animation" and fig["fighter"] not in
		[a["actor"] - 1 for a in meta.get("actions", [])]]
	if hits:
		marks["hit"] = min(hits)
	if numbers:
		marks["number"] = min(x["open"] for x in numbers)
	turns = runs([f["turn"][0] for f in frames])
	marks["turns"] = [t for t, _ in turns]
	br = [f["br"][0] for f in frames]
	over = next((t for t in range(8, n) if br[t] in (4, 0x1C, 6) ), None)
	if over is not None:
		marks["round_end"] = over
	out["marks"] = marks
	return out


# --- mapping converted ids ---------------------------------------------
def ability_map(anims, core_dir=CORE):
	"""The converted ids (abilities, items, enemies' action slots, combinations, attacks) to their animations, from the
	core data in `core_dir`; to_schema.py builds it again from the data it converts for."""
	core = lambda name: json.loads((core_dir / f"{name}.json").read_text())
	by_seq = {a["source"]["name"]: k for k, a in anims.items()}
	have = lambda name: by_seq.get(name)
	techs, skills, items = psiv.ids("TechID"), psiv.ids("SkillID"), psiv.ids("ItemID")
	eskills, enemies = psiv.ids("EnemySkillID"), psiv.ids("EnemyID")
	tech_n = {psiv.norm(n): f"tech/{i:02X}_{n.lower()}" for i, n in techs.items()}
	skill_n = {psiv.norm(n): f"skill/{i:02X}_{n.lower()}" for i, n in skills.items()}
	item_n = {psiv.norm(n): f"item/{i:02X}_{n.lower()}" for i, n in items.items()}
	eskill_n = sorted(((psiv.norm(n), i, n) for i, n in eskills.items()), key=lambda x: -len(x[0]))
	out = {"abilities": {}, "items": {}, "enemies": {}, "combos": {}, "attacks": [], "vehicles": {}, "missing": []}
	conv = core("abilities")["abilities"]
	enemy_list = core("enemies")["enemies"]
	for a in conv:
		aid, kind = a["id"], a.get("kind")
		key = psiv.norm(aid)
		seq = None
		if aid.startswith("combo_"):
			seq = f"combo/{aid[6:]}"
			out["combos"][aid] = have(seq)
		elif aid.startswith("use_"):
			seq = item_n.get(psiv.norm(aid[4:]))
			out["abilities"][aid] = have(seq) if seq else None
		elif aid.startswith("vehicle_"):
			sk = psiv.norm(aid[8:])
			found = {v: next((k for s, k in by_seq.items() if s.startswith(f"vehicle/{v}_") and
				(s.endswith("_attack") if sk == "attack" else psiv.norm(s.split("_")[-1]) == sk)), None)
				for v in ("land_rover", "ice_digger", "hydrofoil")}
			out["vehicles"][aid] = found
			continue
		elif aid.startswith("enemy_") or aid.startswith("attack_"):
			continue   # per enemy, below
		elif aid == "attack":
			continue
		else:
			seq = tech_n.get(key) or skill_n.get(key)
			out["abilities"][aid] = have(seq) if seq else None
		if seq is None or not have(seq):
			out["missing"].append(aid)
	for it in core("items")["items"]:
		seq = item_n.get(psiv.norm(it["id"]))
		out["items"][it["id"]] = have(seq) if seq else None
	for eid, e in enumerate(enemy_list):
		base = f"enemy/{eid:02X}_{enemies.get(eid, 'unknown').lower()}"
		actions = {}
		# The abilities in its slots, then those only its AI's overrides use (recorded as record.py's override_skills).
		for slot in dict.fromkeys(e.get("slots", []) + [o["ability"] for o in e.get("overrides", []) if o.get("ability")]):
			body = psiv.norm(slot[6:] if slot.startswith("enemy_") else slot)
			if body.startswith("attack"):
				seq = f"{base}/attack"
			else:
				hit = next(((i, n) for nn, i, n in eskill_n if body.startswith(nn)), None)
				seq = f"{base}/skill_{hit[0]:02X}_{hit[1].lower()}" if hit else None
				# A skill only its AI's overrides use, not recorded for this enemy, plays another enemy's recording of the
				# same EnemySkillID (the skill's animation objects are the skill's, whoever uses it), when that recording
				# draws or plays anything: an empty one (Float Mine's WAITING) may be that enemy's own way of doing nothing.
				if hit and not have(seq) and slot not in e.get("slots", []):
					tail = f"/skill_{hit[0]:02X}_{hit[1].lower()}"
					seq = next((s for s in sorted(by_seq) if s.startswith("enemy/") and s.endswith(tail)
						and (anims[by_seq[s]].get("sprites") or anims[by_seq[s]].get("sounds"))), seq)
			actions[slot] = have(seq) if seq else None
			if not actions[slot]:
				out["missing"].append(f"{e['id']}/{slot}")
		actions["felled"] = have(f"{base}/felled")
		out["enemies"][e["id"]] = actions
	for seq, k in sorted(by_seq.items()):
		if seq.startswith("attack/"):
			src = anims[k]["source"]
			char, rest = seq[7:].split("_", 1)
			out["attacks"].append({"character": char, "weapon_index": src.get("weapon_index"), "item": src.get("ability"),
				"hands": rest.rsplit("_", 1)[1], "item_type": src.get("item_type"), "animation": k})
	# converted equipment ids that share each battle weapon index
	wid = {psiv.norm(k): v for k, v in psiv.weapon_ids().items()}
	by_index = defaultdict(list)
	for e in core("equipment")["equipment"]:
		if psiv.norm(e["id"]) in wid:
			by_index[wid[psiv.norm(e["id"])]].append(e["id"])
	out["weapon_indexes"] = {f"{k:02X}": v for k, v in sorted(by_index.items())}
	return out


def presentation(anims, amap, sheets):
	"""The sample's presentation table, as far as its vocabulary goes: one effect, one cue, two lengths."""
	actions, effects = {}, {}

	def look(a, pose):
		if not a["sprites"]:
			return None
		main = max(a["sprites"], key=lambda s: s["length"] * (sheets[s["sheet"]]["cell"][0] * sheets[s["sheet"]]["cell"][1]))
		sh = sheets[main["sheet"]]
		frames = [f for f, d in main["frames"] if f >= 0]
		per = round(sum(d for f, d in main["frames"] if f >= 0) / max(1, len(frames)) * 1000 / 60)
		effects[main["sheet"]] = {"id": main["sheet"], "image": sh["image"], "frame": sh["cell"], "frames": frames, "ms": max(1, per)}
		start = a["marks"].get("effect", 0)
		hit = a["marks"].get("hit", a["marks"].get("number", main["start"] + main["length"]))
		entry = {"animation": pose, "effect": main["sheet"], "animate_ms": round(start * 1000 / 60),
			"effect_ms": round(max(1, hit - start) * 1000 / 60)}
		cue = next((s for s in a["sounds"] if s[0] >= start), None)
		if cue:
			entry["cue"] = cue[2]
		if "scroll" in a:
			entry["shake"] = a["scroll"]["amplitude"]
		if any(k.get("transform", {}).get("tint") == "#fcfcfc" for p in a["palette"] if p["role"] == "backdrop" for k in p["keys"]):
			entry["flash"] = True
		return entry

	for aid, k in list(amap["abilities"].items()) + list(amap["combos"].items()):
		if k:
			pose = "item" if aid.startswith("use_") else "cast"
			e = look(anims[k], pose)
			if e:
				actions[aid] = e
	for iid, k in amap["items"].items():
		if k:
			e = look(anims[k], "item")
			if e:
				actions[iid] = e
	enemy_table = {}
	for eid, acts in amap["enemies"].items():
		for act, k in acts.items():
			if k and act != "felled":
				e = look(anims[k], "attack")
				if e:
					enemy_table.setdefault(eid, {})["attack" if act.startswith("enemy_attack") or act.startswith("attack") else act] = e
	return {"actions": actions, "enemies": enemy_table}, list(effects.values())


def main():
	rom = ROM.read_bytes()
	merged = load_index()
	# an object with this many pictures plays other objects' animations: its sheet is split by who drives it
	generic = {label for label, e in merged.items() if not label.startswith(("party_", "enemy_")) and len(e) > 100}
	metas = sorted((OUT / "frames").rglob("meta.json"))

	def trace(meta_path):
		with gzip.open(meta_path.with_name("trace.json.gz"), "rt") as fh:
			return json.load(fh)

	usage = defaultdict(dict)
	for meta_path in metas:
		name = json.loads(meta_path.read_text())["name"]
		groups = {}
		for f in trace(meta_path):
			live = set()
			for o in f["objs"]:
				if o["label"] not in generic:
					continue
				live.add(o["slot"])
				if o["slot"] not in groups:
					groups[o["slot"]] = group_of(f["objs"], o, generic, name)
				if o.get("frame"):
					usage[(o["label"], groups[o["slot"]])][o["frame"]] = None
			for slot in [s for s in groups if s not in live]:
				del groups[slot]
	sheets, lookup = build_sheets(merged, usage)
	anims, durations, coverage = {}, [], Counter()
	for meta_path in metas:
		meta = json.loads(meta_path.read_text())
		frames = trace(meta_path)
		aid = meta["name"].replace("/", ".")
		anims[aid] = animation(meta, frames, lookup, sheets, rom, durations, generic)
		anims[aid]["complete"] = bool(meta.get("complete"))
		coverage[meta["name"].split("/")[0]] += 1
	(OUT / "animations.json").write_text(json.dumps({"version": 1, "fps": 60, "screen": [320, 224],
		"sheets": "sheets.json", "animations": anims}, separators=(",", ":")))
	amap = ability_map(anims)
	(OUT / "ability_map.json").write_text(json.dumps(amap, indent="\t"))
	table, effects = presentation(anims, amap, sheets)
	(OUT / "battle_presentation.draft.json").write_text(json.dumps(table, indent="\t"))
	(OUT / "assets_effects.draft.json").write_text(json.dumps({"effects": effects}, indent="\t"))

	# reconcile: ROM mapping-frame durations against the recorded runs
	same = sum(1 for d in durations if d[3] == d[4])
	by_obj = defaultdict(lambda: [0, 0, Counter()])
	for seq, label, m, want, got in durations:
		e = by_obj[label]
		e[0] += 1
		if want == got:
			e[1] += 1
		else:
			e[2][(want, got)] += 1
	lines = ["# Decoded against recorded", "",
		"Each battle object draws a mapping frame whose first byte, in the ROM, is its duration in frames",
		"(`Battle_AnimateSprite`). For every run of a mapping frame inside a recorded object (the first and last runs",
		"are left out: the object's own start and end cut them) the recorded length is compared with that byte.", "",
		f"Runs compared: {len(durations)}. Equal: {same} ({100 * same / max(1, len(durations)):.1f}%).", "",
		"Most common (ROM duration, recorded) pairs that differ: " + ", ".join(f"({w}, {g}) x{c}" for (w, g), c in
			Counter((d[3], d[4]) for d in durations if d[3] != d[4]).most_common(12)) + ".", "",
		"Objects whose runs differ set their frames from their own code (a timer, a table or a position) instead",
		"of the mapping's duration; the recorded lengths are the ones to use.", "",
		"| Object | Runs | Equal | Most common (ROM duration, recorded) |", "| --- | --- | --- | --- |"]
	for label, (total, ok, diff) in sorted(by_obj.items(), key=lambda kv: kv[1][1] / kv[1][0]):
		if ok != total:
			common = ", ".join(f"({w}, {g}) x{c}" for (w, g), c in diff.most_common(3))
			lines.append(f"| `{label}` | {total} | {ok} | {common} |")
	objnames = {psiv.norm(v.replace("BattleObj_", "")): v for v in psiv.object_names().values()}
	lines += ["", "## Namesake objects", "",
		"A technique or skill whose name is also a battle object's (`BattleObj_Foi`) must have shown that object.", ""]
	miss = []
	for k, a in anims.items():
		if a["source"].get("kind") in ("tech", "skill") and a["source"].get("ability"):
			want = objnames.get(psiv.norm(a["source"]["ability"]))
			if want and want not in a["objects"]:
				miss.append(f"* `{k}`: `{want}` did not appear; objects: {a['objects'] or 'none'}")
	lines += miss or ["All of them did."]
	lines += ["", "## Sequences that did not finish", ""]
	lines += [f"* `{k}`: {a['length']} frames recorded, the round never ended" for k, a in anims.items() if not a["complete"]] or ["None."]
	(OUT / "RECONCILE.md").write_text("\n".join(lines) + "\n")

	empty = [k for k, a in anims.items() if not a["sprites"] and a["source"].get("kind") in ("tech", "skill", "item", "enemy", "combo")]
	cov = ["# Coverage", "", "| Category | Sequences |", "| --- | --- |"]
	cov += [f"| {c} | {n} |" for c, n in sorted(coverage.items())]
	cov += ["", f"Sheets: {len(sheets)} ({sum(s['frames'] for s in sheets.values())} pictures).", "",
		f"Converted ids without an animation ({len(amap['missing'])}):", ""]
	cov += [f"* `{m}`" for m in amap["missing"]] or ["None."]
	cov += ["", f"Sequences in which no battle object drew anything ({len(empty)}): the action is a message, a figure's own",
		"animation or a palette change only.", ""]
	cov += [f"* `{k}`" for k in empty]
	redrawn = [k for k, a in anims.items() if a.get("backdrop_redraws") and not k.startswith("system.")]
	cov += ["", f"Sequences that redraw the backdrop plane's cells ({len(redrawn)}): the picture drawn there is in the",
		"reference frames only; `backdrop_redraws` lists the frames.", ""]
	cov += [f"* `{k}`: {len(anims[k]['backdrop_redraws'])} redraws" for k in redrawn]
	(OUT / "COVERAGE.md").write_text("\n".join(cov) + "\n")
	print(f"{len(anims)} animations, {len(sheets)} sheets, {len(durations)} duration runs ({same} equal), "
		f"{len(amap['missing'])} converted ids without an animation")


if __name__ == "__main__":
	main()
