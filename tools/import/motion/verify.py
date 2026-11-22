"""Check the decoded motion against the emulator recordings (record.py).

* Palette cycles: the recorded CRAM of the track's slots, frame by frame, against the decoded steps. A
  global-clock track has to match at one fixed offset from Main_Frame_Count (the same for every track: the
  frame counter read after a frame is the pass's plus one); an entry-clock track at some phase. Flash
  tracks: every recorded colour is one of the steps or the hold colour. Tracks a flag switches off: the
  slots never change.
* Moving objects: per object slot, the frames per 16 px step, the pixels per frame while moving, the pauses
  and how far from its first cell it went, against the decoded speed and box.
* Per-line scroll: how much the horizontal scroll of the FG differs between lines and changes per frame.
"""
from __future__ import annotations


def slot_seq(frames: list[dict], slots: list) -> list[tuple]:
	return [tuple(f"${f['cram'][l * 16 + i]:04X}" for l, i in slots) for f in frames]


def predictor(track: dict):
	"""fc -> the colours the track shows, steps starting where fc is a multiple of the period."""
	steps, lengths = track["steps"], track["step_lengths"]
	bounds, t = [], 0
	for n in lengths:
		bounds.append(t)
		t += n
	period = track["period_frames"]

	def at(fc: int) -> tuple:
		p = fc % period
		k = max(i for i, b in enumerate(bounds) if b <= p)
		return tuple(steps[k])
	return at


def check_track(track: dict | None, frames: list[dict], slots: list | None) -> dict:
	if not frames:
		return {"ok": None, "why": "not recorded"}
	if track is None:
		return {"ok": None, "why": "no slots to check (the flags leave the palette alone)"}
	obs = slot_seq(frames, track["slots"])
	fcs = [f["fc"] for f in frames]
	kind = track["kind"]
	if kind == "fixed":
		want = tuple(track["colors"])
		hits = sum(o == want for o in obs)
		return {"ok": hits == len(obs), "frames": len(obs), "matching": hits, "kind": kind}
	if kind == "flash":
		allowed = {tuple(s) for s in track["steps"]} | {tuple([track["hold_color"]] * len(track["slots"]))}
		hits = sum(o in allowed for o in obs)
		return {"ok": hits == len(obs), "frames": len(obs), "matching": hits, "kind": kind,
			"distinct_seen": sorted({o[0] for o in obs})}
	if kind != "cycle":
		return {"ok": None, "why": f"track kind {kind}"}
	at = predictor(track)
	best = (-1, None)
	for k in range(track["period_frames"]):
		hits = sum(at(fc - k) == o for fc, o in zip(fcs, obs))
		if hits > best[0]:
			best = (hits, k)
	return {"ok": best[0] == len(obs), "frames": len(obs), "matching": best[0], "offset": best[1],
		"clock": track.get("clock"), "kind": kind}


def check_sim(sim: dict, frames: list[dict]) -> dict:
	"""Recorded frames against routines played together on the interpreter: the best alignment."""
	obs = slot_seq(frames, sim["slots"])
	best = (-1, None)
	for k in range(len(sim["frames"]) - len(obs)):
		hits = sum(sim["frames"][k + t] == o for t, o in enumerate(obs))
		if hits > best[0]:
			best = (hits, k)
		if hits == len(obs):
			break
	return {"ok": best[0] == len(obs), "frames": len(obs), "matching": best[0], "offset": best[1], "clock": "entry",
		"kind": "played together"}


def variant_for(entry: dict, flags: list[str]) -> dict | None:
	tested = entry.get("flags_tested", [])
	held = sorted(set(tested) & set(flags))
	for v in entry.get("variants", []):
		if v["flags_set"] == held:
			return v
	return None


def object_motion(frames: list[dict], slot: int) -> dict:
	pos = [next(((o["x"], o["y"]) for o in f["objects"] if o["slot"] == slot), None) for f in frames]
	pos = [p for p in pos if p is not None]
	if len(pos) < 2:
		return {}
	moving = [pos[i] != pos[i - 1] for i in range(1, len(pos))]
	# steps and pauses from the frames the object stands exactly on a cell (x and y multiples of 16)
	aligned = [(i, p) for i, p in enumerate(pos) if p[0] % 16 == 0 and p[1] % 16 == 0]
	move_runs, pauses, stay = [], [], 0
	for (i0, p0), (i1, p1) in zip(aligned, aligned[1:]):
		if p1 == p0 and i1 == i0 + 1:
			stay += 1
			continue
		if stay:
			pauses.append(stay + 1)
			stay = 0
		if p1 != p0:
			move_runs.append(i1 - i0)
	if aligned and len(aligned) > 1:
		move_runs = move_runs[1:] if move_runs and aligned[0][0] > 0 else move_runs
	deltas = [abs(pos[i][0] - pos[i - 1][0]) + abs(pos[i][1] - pos[i - 1][1]) for i in range(1, len(pos)) if moving[i - 1]]
	x0, y0 = pos[0]
	return {"frames": len(pos), "moving_frames": sum(moving),
		"px_per_frame": sorted(set(deltas)) if deltas else [],
		"frames_per_step": sorted(set(move_runs)), "pause_frames": [min(pauses), max(pauses)] if pauses else [],
		"x_cells": [(min(p[0] for p in pos) - x0) // 16, (max(p[0] for p in pos) - x0) // 16],
		"y_cells": [(min(p[1] for p in pos) - y0) // 16, (max(p[1] for p in pos) - y0) // 16]}


def check_all(d: dict, targets: list[dict], recs: dict, permap: dict | None = None) -> dict:
	ups = {e["index"]: e for e in d["map_updates"]}
	objs = {int(e["type"][1:], 16): e for e in d["object_types"]}
	maps = {m["area"]: m for m in d["maps"]}
	out = {"palette": [], "objects": [], "scroll": [], "by_area": {}, "not_loaded": []}
	for t in targets:
		rec = recs.get(t["name"])
		mp = maps[t["area"]]
		if rec is None or not rec.get("loaded"):
			out["not_loaded"].append(t["area"])
			continue
		frames = [f for f in rec["frames"] if f["mode"] == 0x0C and f.get("routine", 0) == 0]
		if len(frames) < 120:
			# an event that does not end: its frames, when the event runs the map updates itself
			frames = [f for f in rec["frames"] if f["mode"] == 0x0C]
		area = out["by_area"].setdefault(t["area"], {"recorded_frames": len(frames), "flags_set": t["flags"]})
		comb = (permap or {}).get(t["area"], {}).get("palette_combined")
		if comb and not t["flags"]:
			res = check_sim(comb["_sim"], frames) if "_sim" in comb else check_track(comb["track"], frames, None)
			res = res | {"routine": "+".join(comb["routines"]), "label": "combined", "area": t["area"]}
			out["palette"].append(res)
			area.setdefault("palette", []).append({k: res.get(k) for k in ("routine", "ok", "matching", "frames", "offset", "clock", "why")})
		for i in mp.get("map_updates", []):
			e = ups.get(i)
			if not e:
				continue
			if e["kind"] == "palette_cycle" and comb and not t["flags"]:
				continue
			if e["kind"] == "palette_cycle":
				src = e.get("per_map", {}).get(t["area"], e)
				v = variant_for(src, t["flags"])
				res = check_track(v and v["track"], frames, None) | {"routine": e["hex"], "label": e["label"], "area": t["area"]}
				out["palette"].append(res)
				area.setdefault("palette", []).append({k: res.get(k) for k in ("routine", "ok", "matching", "frames", "offset", "clock", "why")})
			elif e["kind"] in ("line_wave", "column_wave", "scroll_bands"):
				res = {"routine": e["hex"], "label": e["label"], "area": t["area"], "frames": len(frames)}
				for name, col in (("fg", 0), ("bg", 1)):
					rows = [[row[col] for row in f["hscroll"]] for f in frames]
					res[f"{name}_line_spread_px"] = max(max(r) - min(r) for r in rows) if rows else 0
					res[f"{name}_frames_changed"] = sum(rows[k] != rows[k - 1] for k in range(1, len(rows)))
				res["vsram_distinct"] = len({tuple(f["vsram"]) for f in frames})
				out["scroll"].append(res)
				area.setdefault("scroll", []).append(res)
		slots_seen = {}
		for f in frames:
			for o in f["objects"]:
				if o["slot"] >= 12:
					slots_seen.setdefault(o["slot"], o["type"])
		for slot, typ in sorted(slots_seen.items()):
			e = objs.get(typ)
			if not e or e["kind"] not in ("animal", "npc"):
				continue
			beh = e.get("movement", {}).get("behavior")
			if beh in (None, "static", "static_animated", "scripted"):
				continue
			mot = object_motion(frames, slot)
			want = (e.get("speed") or {}).get("px_per_frame")
			res = {"area": t["area"], "object": slot - 12, "type": e["type"], "label": e["label"], "behavior": beh,
				"decoded_px_per_frame": want, "decoded_frames_per_step": (e.get("speed") or {}).get("frames_per_step"),
				"decoded_box": e.get("box_steps")} | mot
			fps = res["decoded_frames_per_step"]
			if fps and mot.get("frames_per_step"):
				# a 0.5 px step starts half a pixel in, so the cell-to-cell count reads one frame short
				res["speed_ok"] = all(abs(n - fps) <= 1 for n in mot["frames_per_step"])
			out["objects"].append(res)
			area.setdefault("objects", []).append({k: res.get(k) for k in ("object", "label", "behavior", "px_per_frame",
				"frames_per_step", "pause_frames", "x_cells", "y_cells", "speed_ok")})
	pal = [p for p in out["palette"] if p.get("ok") is not None]
	out["summary"] = {"palette_tracks_checked": len(pal), "palette_tracks_matching": sum(1 for p in pal if p["ok"]),
		"global_offsets": sorted({p["offset"] for p in pal if p.get("clock") == "global" and p.get("ok")}),
		"objects_checked": len(out["objects"]), "maps_recorded": len(out["by_area"]), "not_loaded": len(out["not_loaded"])}
	return out
