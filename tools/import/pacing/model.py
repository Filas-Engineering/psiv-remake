"""Monte Carlo of the party's levels along the original's main route, from the original's data.

    python3 -I tools/import/pacing/model.py [--trials 1000] [--out source-material/import/pacing]

Reads OUT/route.json (route_run.py: the playthrough scripts' walks with their steps per area and the party after
each walk, and the event battles with their experience), the converted battle data (source-material/import/core:
each enemy's experience, the formations, the experience tables), game_full's join levels and the formation tables
per area zone (with the vehicle tables aboard).

The original's rules, as the disassembly runs them:

* RunRandomBattles: the counter at $ECE4 is 10 after a map load or a battle and counts down per finished step; from
  0 each step rolls a battle. The measured odds (verify/encounters.py on the emulator) are 1 in 37.3 on foot and 1
  in 33.0 aboard; the zones carry 37 and 33.
* The formation is drawn from the zone's table by weight. Its experience is the sum of its enemies' (a word that
  stops at 65535, loc_2D960), halved aboard (Battle_VictoryMessage), then divided by the members standing, rounded
  down; every member standing gets that share.
* Until EventFlag_Reunion, every character who has won a battle in the party gets the same share while out of it.
* A level is reached when the total experience reaches the experience_table total for it; a member joins at its
  join level with that level's total.

The party standing in every battle is the party after the walk before it in the scripts' run (nobody falls: the
best case for the shares). Steps are those of route.json; the zone of each step is read on the straight line from
the walk's start cell to its end cell. Scenarios:

* route: the scripts' route without their grinding rounds, every random battle fought (none run from);
* route+25, route+50, route+100, route+200: the same with 25, 50, 100 or 200 percent more steps in every zone (a player who
  explores, opens every chest, gets lost);
* scripts: the scripts as they are, grinding rounds included;
* scripts_cli: the scripts under game_cli's encounter rules instead (game.json grace_ms after every battle, in field
  time), to check the model against route_run.py's own run, whose battles and levels come from game_cli.

Writes OUT/model.json (per checkpoint, scenario and member: the levels' quantiles) and prints the tables.
"""
import argparse
import bisect
import json
import math
import random
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
IMPORT = ROOT / "source-material/import"
SCENARIOS = {"route": (False, 1.0, False), "route+25": (False, 1.25, False), "route+50": (False, 1.5, False),
	"route+100": (False, 2.0, False), "route+200": (False, 3.0, False),
	"scripts": (True, 1.0, False), "scripts_cli": (True, 1.0, True)}
GRACE = 9
# event battles that give no experience in the original: the first Zio cannot be won (EVENTS.md), Ryre and the
# Profound Darkness end in a cutscene or the credits
NO_EXP = {("ZIO", "zio_fort_f4"), ("RYRE", None), ("PROFOUND DARKNESS", None)}


class Data:
	def __init__(self, core, game):
		en = json.loads((core / "enemies.json").read_text())
		self.enemy_exp = {e["id"]: e.get("experience", 0) for e in en["enemies"]}
		self.formation_exp = {}
		for f in en["encounters"]:
			ids = [x if isinstance(x, str) else x["enemy"] for x in f["enemies"] if x]
			self.formation_exp[f["id"]] = min(65535, sum(self.enemy_exp.get(i, 0) for i in ids))
		party = json.loads((core / "party.json").read_text())
		self.tables = {c["id"]: c["experience_table"] for c in party["characters"]}
		g = json.loads((game / "game.json").read_text())
		self.join = g.get("join_levels", {})
		self.vehicle_tables = {v["id"]: self.table(v.get("encounters", [])) for v in g["vehicles"]}
		self.vehicle_speed = {v["id"]: v.get("speed_percent", 100) for v in g["vehicles"]}
		self.grace_ms = g.get("grace_ms", 0)
		self.step_ms = 133.5
		self.areas = {}
		for p in (game / "areas").glob("*.json"):
			a = json.loads(p.read_text())
			zones = []
			for z in a.get("zones") or []:
				r = z.get("random") or {}
				zones.append({"id": z["id"], "from": z["from"], "to": z["to"], "table": self.table(z.get("table", [])),
					"foot": 1 / r.get("step_chance", 37), "aboard": 1 / r.get("vehicle_step_chance", 33)})
			self.areas[a["id"]] = zones

	def table(self, rows):
		cum, exps, total = [], [], 0
		for r in rows:
			total += r["weight"]
			cum.append(total)
			exps.append(self.formation_exp.get(r["encounter"], 0))
		return (cum, exps, total) if total else None

	def zone(self, area, cell):
		zones = self.areas.get(area) or []
		if not zones:
			return None
		if cell is None:
			return zones[0]
		x, y = cell
		for z in zones:
			if z["from"][0] <= x <= z["to"][0] and z["from"][1] <= y <= z["to"][1]:
				return z
		return None

	def level(self, cid, exp):
		t = self.tables[cid]
		return min(99, 1 + bisect.bisect_right(t, exp))

	def join_exp(self, cid):
		lv = self.join.get(cid, 1)
		return self.tables[cid][lv - 2] if lv >= 2 else 0


def line_cells(a, b, n):
	"""n cells on the straight line from a to b."""
	if n <= 0:
		return []
	return [(round(a[0] + (b[0] - a[0]) * (k + 0.5) / n), round(a[1] + (b[1] - a[1]) * (k + 0.5) / n)) for k in range(n)]


def build_runs(data, route):
	"""Per walk: segments (zone, steps, map load first, aboard, vehicle), its party, its event battles."""
	walks = route["walks"]
	events = {}
	for b in route["battles"]:
		if b.get("event"):
			events.setdefault(b["walk"], []).append(b)
	out = []
	prev_area, prev_party = None, []
	for i, w in enumerate(walks):
		party = [p["id"] for p in (prev_party or w["party"])]
		segs = []
		for area, d in w["per_area"].items():
			n = d["steps"]
			if n <= 0 and not d["visits"]:
				continue
			entry = d["visits"] > 0
			zones = data.areas.get(area) or []
			if not zones:
				segs.append((None, n, entry))
				continue
			if area == w["area"] and area == prev_area and w["from"] and w["to"] and len(zones) > 1:
				cells = line_cells(w["from"], w["to"], n)
				run, count = None, 0
				for c in cells:
					z = data.zone(area, c)
					if run is not None and z is not run:
						segs.append((run, count, entry))
						entry, count = False, 0
					run = z
					count += 1
				if count:
					segs.append((run, count, entry))
			else:
				cell = w["to"] if area == w["area"] else (w["from"] if area == prev_area else None)
				segs.append((data.zone(area, cell), n, entry))
		ev = []
		for b in events.get(i, []):
			name = sorted(set(b["enemies"]))[0] if b["enemies"] else "?"
			ev.append({"name": name, "area": b.get("area"), "exp": b.get("exp") or 0,
				"outcome": b.get("outcome")})
		out.append({"segs": segs, "party": party, "events": ev, "grinding": w.get("grinding", False),
			"aboard": w.get("aboard", False) and bool(w.get("vehicle")), "vehicle": w.get("vehicle"),
			"chapter": w["chapter"], "line": w["line"], "status": w["party"]})
		prev_area, prev_party = w["area"], w["party"]
	return out


def geometric(rng, p):
	return int(math.log(1.0 - rng.random()) / math.log(1.0 - p)) + 1


def simulate(data, runs, grind, scale, rng, reunion_index, engine=False):
	exp, fought = {}, set()
	counter = GRACE
	snaps = []
	battles = 0

	def share(party, total):
		for c in party:
			exp.setdefault(c, data.join_exp(c))
		d1 = total // max(1, len(party))
		for c in party:
			exp[c] += d1
			fought.add(c)
		if reunion_index is None or i < reunion_index:
			for c in fought:
				if c not in party:
					exp[c] += d1

	for i, r in enumerate(runs):
		party = r["party"]
		for c in party:
			exp.setdefault(c, data.join_exp(c))
		for ev in r["events"]:
			snaps.append((i, ev, {c: data.level(c, exp[c]) for c in party}))
			if ev["outcome"] == "victory" and not ((ev["name"], ev["area"]) in NO_EXP or (ev["name"], None) in NO_EXP):
				share(party, ev["exp"])
		if r["grinding"] and not grind:
			continue
		for zone, n, entry in r["segs"]:
			if entry:
				counter = GRACE
			if zone is None:
				continue
			if r["aboard"]:
				table, p = data.vehicle_tables.get(r["vehicle"]), zone["aboard"]
			else:
				table, p = zone["table"], zone["foot"]
			if table is None:
				continue
			left = n * scale
			left = int(left) + (1 if rng.random() < left - int(left) else 0)
			while left > 0:
				if counter >= left:
					counter -= left
					break
				left -= counter
				counter = 0
				k = geometric(rng, p)
				if k > left:
					break
				left -= k
				cum, exps, total = table
				e = exps[bisect.bisect_right(cum, rng.random() * total)]
				share(party, e // 2 if r["aboard"] else e)
				battles += 1
				counter = GRACE
				if engine:
					# game_cli: grace_ms after every battle, counted in field time (a step takes step_ms, less aboard)
					speed = data.vehicle_speed.get(r["vehicle"], 100) if r["aboard"] else 100
					counter = max(GRACE, math.ceil(data.grace_ms / (data.step_ms * 100 / speed)))
	snaps.append((len(runs), {"name": "END", "area": None}, {c: data.level(c, exp[c]) for c in runs[-1]["party"]}))
	return snaps, battles


def quant(values, q):
	v = sorted(values)
	return v[min(len(v) - 1, max(0, int(round(q * (len(v) - 1)))))]


def main():
	ap = argparse.ArgumentParser()
	ap.add_argument("--trials", type=int, default=1000)
	ap.add_argument("--out", default=str(IMPORT / "pacing"))
	ap.add_argument("--core", default=str(IMPORT / "core"))
	ap.add_argument("--game", default=str(IMPORT / "game_full"))
	args = ap.parse_args()
	out = Path(args.out)
	route = json.loads((out / "route.json").read_text())
	data = Data(Path(args.core), Path(args.game))
	runs = build_runs(data, route)
	reunion = next((i for i, r in enumerate(runs) if r["chapter"] == "reunion_anger"), None)
	cli_random = sum(1 for b in route["battles"] if not b.get("event"))
	result = {"checkpoints": [], "battles": {"route_run (game_cli, 1 HP enemies)": cli_random}}
	stats = {}
	for name, (grind, scale, engine) in SCENARIOS.items():
		rng = random.Random(name)
		per = {}
		nb = []
		for t in range(args.trials):
			snaps, battles = simulate(data, runs, grind, scale, rng, reunion, engine)
			nb.append(battles)
			for k, (i, ev, levels) in enumerate(snaps):
				per.setdefault(k, (i, ev, {}))
				for c, lv in levels.items():
					per[k][2].setdefault(c, []).append(lv)
		stats[name] = per
		result["battles"][name] = {"median": statistics.median(nb), "p10": quant(nb, 0.1), "p90": quant(nb, 0.9)}
	for k in stats["route"]:
		i, ev, _ = stats["route"][k]
		status = {p["id"]: p["level"] for p in (runs[i - 1]["status"] if 0 < i <= len(runs) else [])}
		cp = {"index": i, "name": ev["name"], "area": ev.get("area"), "chapter": runs[min(i, len(runs) - 1)]["chapter"],
			"scripts_run": status, "levels": {}}
		for name in SCENARIOS:
			cp["levels"][name] = {c: {"median": statistics.median(v), "p10": quant(v, 0.1), "p90": quant(v, 0.9),
				"min": min(v), "max": max(v)} for c, v in stats[name][k][2].items()}
		result["checkpoints"].append(cp)
	(out / "model.json").write_text(json.dumps(result, indent=1))
	print("random battles per playthrough:", result["battles"])
	for cp in result["checkpoints"]:
		print(f"\n{cp['name']} ({cp['area']}, {cp['chapter']}); scripts' run (1 HP enemies) {cp['scripts_run']}")
		for name in SCENARIOS:
			lv = cp["levels"][name]
			print(f"  {name:9s} " + ", ".join(f"{c} {v['median']:g} [{v['p10']}-{v['p90']}]" for c, v in lv.items()))


if __name__ == "__main__":
	sys.dont_write_bytecode = True
	main()
