"""Decode the original's field motion and write source-material/import/motion/.

    python3 -I tools/import/motion/build.py targets          # decode, write work/*.json and targets.json
    ~/tools/venv/bin/python -I tools/import/motion/record.py # record every target on the emulator
    python3 -I tools/import/motion/build.py                  # decode, verify against the recordings, write
                                                             # motion.json and SPEC.md

Reads the disassembly (`asm.py`), the ROM, psiv-dump's map records and the converted areas' extras. Writes
only under source-material/import/motion/ (git-ignored: ROM-derived).
"""
from __future__ import annotations

import gzip
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import m68k  # noqa: E402
import managers  # noqa: E402
import maps as mapmod  # noqa: E402
import objects  # noqa: E402
import transport  # noqa: E402
import updates  # noqa: E402
import verify  # noqa: E402
from asm import ROOT, Asm  # noqa: E402

OUT = ROOT / "source-material/import/motion"
WORK = OUT / "work"
RECORDINGS = OUT / "recordings"
CAPS = "capabilities.json"


def decode_all(a: Asm) -> dict:
	maps = mapmod.load(a)
	ups = updates.decode(a, maps)
	mans = managers.decode(a, maps)
	objs = objects.decode(a)
	m68k.setup(a, set(a.jump_table("MapUpdateJmpTbl")) | {l for l in a.labels if l.startswith(("RunEvent_", "Event_"))})
	belts = transport.belts(a, maps)
	plats = transport.platforms(a)
	return {"maps": maps, "map_updates": ups, "data_managers": mans, "object_types": objs, "conveyors": belts,
		"platforms": plats}


def cycling_flags(entry: dict) -> list[str]:
	"""The flags of the first variant of a palette routine whose track cycles (the state worth recording)."""
	for v in entry.get("variants", []):
		t = v.get("track") or {}
		if t.get("kind") in ("cycle", "flash"):
			return v["flags_set"]
	return []


def targets(d: dict, a: Asm) -> list[dict]:
	ups = {e["index"]: e for e in d["map_updates"]}
	objs = {e["type"]: e for e in d["object_types"]}
	out, seen = [], set()
	listed = [m for m in d["maps"] if m.get("listed") and not m.get("unused")]
	def add(name, mp, flags, why):
		if mp["area"] in seen:
			return
		seen.add(mp["area"])
		ids = []
		for f in flags:
			for prefix, kind in (("EventFlag_", "event"), ("TempEveFlag_", "temp"), ("ChestFlag_", "chest")):
				if f.startswith(prefix):
					ids.append([kind, a.constants[f]])
		out.append({"name": name, "map_id": mp["map_id"], "area": mp["area"], "flags": flags, "flag_ids": ids, "why": why})
	# one map per motion routine (palette, scroll, wave, conveyor, tile stream)
	for i, e in sorted(ups.items()):
		if e["kind"] in ("none", "flag_set", "music", "chest_flag_clear", "random_battles_by_position"):
			continue
		users = [m for m in listed if i in m.get("map_updates", [])]
		if not users:
			continue
		mp = users[0]
		flags = sorted({f for j in mp["map_updates"] if j in ups for f in cycling_flags(ups[j])})
		add(mp["area"], mp, flags, f"map update {e['hex']} {e['label']}")
	# one map per moving object type (animals, NPC drivers)
	movers = {t for t, e in objs.items() if e["kind"] in ("animal", "npc") and e.get("movement", {}).get("behavior")
		not in (None, "static", "static_animated", "scripted")}
	done = set()
	for mp in listed:
		for o in mp.get("objects", []):
			if o["type"] in movers and o["type"] not in done:
				done.add(o["type"])
				add(mp["area"], mp, [], f"object {o['type']} {objs[o['type']]['label']}")
	return out


def load_recordings() -> dict:
	out = {}
	for p in sorted(RECORDINGS.glob("*.json.gz")):
		with gzip.open(p, "rt") as f:
			out[p.name[:-8]] = json.load(f)
	return out


A = None


def per_map(d: dict, checks: dict) -> dict:
	ups = {e["index"]: e for e in d["map_updates"]}
	mans = {e["index"]: e for e in d["data_managers"]}
	objs = {e["type"]: e for e in d["object_types"]}
	belts = {b["area"]: b for b in d["conveyors"]}
	plat_by_area = {}
	for mp in d["maps"]:
		if 0x15 in mp.get("data_managers", []):
			plat_by_area[mp["area"]] = [p for p in d["platforms"] if "VahFort" in p["label"]]
		if 0x16 in mp.get("data_managers", []):
			plat_by_area[mp["area"]] = [p for p in d["platforms"] if "WpnPlnt" in p["label"]]
	out = {}
	for mp in d["maps"]:
		if mp.get("unused"):
			continue
		area = mp["area"]
		rec = {"map_id": mp["map_id"], "map_label": mp["map_label"], "listed": mp["listed"],
			"map_updates": [f"${i:02X}" for i in mp["map_updates"]], "data_managers": [f"${i:02X}" for i in mp["data_managers"]]}
		cycles, scroll, other = [], [], []
		for i in mp["map_updates"]:
			e = ups.get(i)
			if not e or e["kind"] == "none":
				continue
			ref = {"routine": e["hex"], "label": e["label"]}
			if e["kind"] == "palette_cycle":
				src = e.get("per_map", {}).get(area, e)
				cycles.append(ref | {"flags_tested": src.get("flags_tested", []), "variants": src.get("variants", [])})
			elif e["kind"] in ("scroll_rate", "scroll_bands", "line_wave", "column_wave"):
				scroll.append(ref | {k: v for k, v in e.items() if k in ("kind", "camera_step_scale", "detail")})
			else:
				other.append(ref | {"kind": e["kind"]} | ({"detail": e["detail"]} if "detail" in e else {}))
		if cycles:
			rec["palette_cycles"] = cycles
			slots = [tuple(s) for c in cycles for v in c["variants"][:1] if v["track"] for s in v["track"]["slots"]]
			if len(slots) != len(set(slots)):
				# routines that write the same slots: the map's result is their order's, played together
				labels = [ups[i]["label"] for i in mp["map_updates"] if ups.get(i, {}).get("kind") == "palette_cycle"]
				ram = {A.ram["Map_Palettes_Addr"]: ("l", int(mp["palette_ptr_at"][1:], 16))} if mp.get("palette_ptr_at") else None
				m68k.setup(A, set(A.jump_table("MapUpdateJmpTbl")) | set(A.jump_table("MapDataManagerJmpTbl")))
				track = updates.combined(A, labels, set(), ram)
				rec["palette_combined"] = {"routines": labels, "flags_set": [], "track": track,
					"note": "later routines in the list overwrite the slots earlier ones wrote, every frame"}
				if track and track.get("kind") == "irregular":
					# the periods do not divide: keep the played frames for the check (not written out)
					states = updates.play_list(A, labels, set(), updates.START, 3000, ram)
					keys = sorted({k for st in states for k in st})
					rec["palette_combined"]["_sim"] = {"slots": [list(updates.palette_slot(k)) for k in keys],
						"frames": [tuple(f"${st.get(k, 0):04X}" for k in keys) for st in states]}
					# over the longer run the joint period shows (the least common multiple of the routines')
					joint = updates.reduce_track(states, updates.START, "entry")
					if joint and joint.get("kind") != "irregular":
						rec["palette_combined"]["track"] = joint
		if scroll:
			rec["scroll"] = scroll
		if other:
			rec["other_updates"] = other
		if area in belts:
			rec["conveyors"] = belts[area]["belts"]
			rec["conveyor_triggers"] = belts[area]["regions"]
		if area in plat_by_area:
			rec["platforms"] = plat_by_area[area]
		loads = []
		for i in mp["data_managers"]:
			e = mans.get(i)
			if not e or e.get("kind") in ("none", "unused_slot"):
				continue
			src = e.get("per_map", {}).get(area, e)
			loads.append({"routine": e["hex"], "label": e["label"], "flags_tested": src.get("flags_tested", []),
				"effects": src.get("effects", [])} | ({"error": src["error"]} if "error" in src else {}))
		if loads:
			rec["on_load"] = loads
		ambient, movers = [], []
		for o in mp.get("objects", []):
			t = objs.get(o["type"])
			if not t:
				continue
			beh = t.get("movement", {}).get("behavior")
			item = {"object": o["n"], "cell": o["cell"], "facing": o["facing"], "type": o["type"], "label": t["label"],
				"art": o["art"], "behavior": beh}
			if t["kind"] in ("animal", "effect"):
				ambient.append(item | {"kind": t["kind"]})
			elif t["kind"] == "npc" and beh not in ("static", "static_animated", None):
				movers.append(item)
		if ambient:
			rec["ambient"] = ambient
		if movers:
			rec["npc_movers"] = movers
		if area in checks:
			rec["verified"] = checks[area]
		out[area] = rec
	return out


def main():
	global A
	a = A = Asm()
	d = decode_all(a)
	WORK.mkdir(parents=True, exist_ok=True)
	for k in ("map_updates", "data_managers", "object_types", "conveyors", "platforms"):
		(WORK / f"{k}.json").write_text(json.dumps(d[k], indent=1))
	tg = targets(d, a)
	(OUT / "targets.json").write_text(json.dumps(tg, indent=1))
	if sys.argv[1:] == ["targets"]:
		print(f"{len(tg)} targets")
		return
	recs = load_recordings()
	premaps = per_map(d, {})
	checks = verify.check_all(d, tg, recs, premaps)
	(WORK / "verification.json").write_text(json.dumps(checks, indent=1))
	caps = json.loads((Path(__file__).with_name(CAPS)).read_text())
	motion = {"source": "Phantasy Star IV (USA) field motion, decoded from the disassembly and checked on Genesis Plus GX",
		"schema": "SPEC.md", "frame_rate_hz": 59.92, "color_format": "$0BGR Mega Drive words; #RRGGBB = level x 36",
		"routines": {"map_updates": d["map_updates"], "data_managers": d["data_managers"], "object_types": d["object_types"],
			"platforms": d["platforms"]},
		"maps": strip(per_map(d, checks.get("by_area", {}))), "capabilities": caps}
	motion["counts"] = counts(motion)
	(OUT / "motion.json").write_text(json.dumps(motion, indent=1))
	import spec
	(OUT / "SPEC.md").write_text(spec.render(motion, checks))
	print(json.dumps(motion["counts"], indent=1))


def strip(v):
	"""Drop the private `_` keys (check-only data)."""
	if isinstance(v, dict):
		return {k: strip(x) for k, x in v.items() if not k.startswith("_")}
	if isinstance(v, list):
		return [strip(x) for x in v]
	return v


def counts(m: dict) -> dict:
	r = m["routines"]
	ups = Counter(e["kind"] for e in r["map_updates"])
	mans = [e for e in r["data_managers"] if e["kind"] != "unused_slot"]
	maps = m["maps"]
	return {
		"map_update_routines": len(r["map_updates"]), "map_update_kinds": dict(ups),
		"data_manager_entries": len(r["data_managers"]), "data_manager_routines": len({e["label"] for e in mans}),
		"data_manager_kinds": dict(Counter(k for e in mans for k in e["kind"].split("+"))),
		"object_types": len(r["object_types"]),
		"object_kinds": dict(Counter(e["kind"] for e in r["object_types"])),
		"object_behaviors": dict(Counter(e.get("movement", {}).get("behavior") for e in r["object_types"])),
		"maps": len(maps), "maps_listed": sum(1 for v in maps.values() if v["listed"]),
		"maps_with_palette_cycles": sum(1 for v in maps.values() if v.get("palette_cycles")),
		"maps_with_scroll": sum(1 for v in maps.values() if v.get("scroll")),
		"maps_with_conveyors": sum(1 for v in maps.values() if v.get("conveyors")),
		"maps_with_platforms": sum(1 for v in maps.values() if v.get("platforms")),
		"maps_with_on_load_effects": sum(1 for v in maps.values() if v.get("on_load")),
		"maps_with_ambient": sum(1 for v in maps.values() if v.get("ambient")),
		"maps_with_npc_movers": sum(1 for v in maps.values() if v.get("npc_movers")),
		"ambient_objects": sum(len(v.get("ambient", [])) for v in maps.values()),
		"npc_movers": sum(len(v.get("npc_movers", [])) for v in maps.values()),
	}


if __name__ == "__main__":
	main()
