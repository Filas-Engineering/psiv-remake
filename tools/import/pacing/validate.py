"""Check model.py's rules against the original on the emulator harness.

    python3 -I tools/import/pacing/validate.py [--trials 4000] [--out source-material/import/pacing]

* Route segments (OUT/realgame.json, realgame.py): each run's steps per map, start experience and encounter counter
  are fed to the same rules as model.py (the counter, the zone's odds and formation table, the experience shares,
  the experience tables); the runs' battles, experience gained and levels at the end are set against the model's
  distribution for the same walk.
* Battle logs of tools/import/verify (battlelog.py, real random battles on Motavia south of Piata, in the Academy
  basement and in the formation groups across the game): each battle's experience share and meseta against the
  converted formations of the zone it was drawn from (which formations give exactly that share and that meseta),
  and how often each formation came up against its table weight.

Writes OUT/validate.json and prints the tables.
"""
import argparse
import bisect
import json
import math
import random
import re
import statistics
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
IMPORT = ROOT / "source-material/import"
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))
import model as M  # noqa: E402

CHAR_IDS = ["chaz", "alys", "hahn", "rune", "gryz", "rika", "demi", "wren", "raja", "kyra", "seth"]
CONSTANTS = Path.home() / "ps4-sega/psivrecomp/disasm/ps4disasm/ps4.constants.asm"
VERIFY_LOGS = IMPORT / "verify/logs"


def snake(name):
	return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower().replace("__", "_")


def map_ids():
	return [snake(n) for n in re.findall(r"^MapID_(\w+)\s*=", CONSTANTS.read_text(), re.M)]


def char_block(hexs):
	b = bytes.fromhex(hexs)
	return {"level": int.from_bytes(b[8:10], "big"), "exp": int.from_bytes(b[0x0A:0x0E], "big"), "status": b[0x16]}


class Formations:
	def __init__(self, core):
		en = json.loads((core / "enemies.json").read_text())
		exp = {e["id"]: e.get("experience", 0) for e in en["enemies"]}
		money = {e["id"]: e.get("currency", 0) for e in en["enemies"]}
		self.exp, self.money = {}, {}
		for f in en["encounters"]:
			ids = [x if isinstance(x, str) else x["enemy"] for x in f["enemies"] if x]
			self.exp[f["id"]] = min(65535, sum(exp.get(i, 0) for i in ids))
			self.money[f["id"]] = min(65535, sum(money.get(i, 0) for i in ids))


def segment_model(data, run, ids, trials, rng):
	"""The model's battles, experience per member and end levels for one real run's walk."""
	order = list(run["steps"].items())
	start = {CHAR_IDS[int(c)]: v["exp"] for c, v in run["start"].items()}
	party = list(start)
	cell = {"basement": None, "motavia_rounds": (60, 128)}[run["segment"]]
	battles, gains, levels = [], {c: [] for c in party}, {c: [] for c in party}
	for _ in range(trials):
		exp = dict(start)
		counter = max(0, run["counter_start"] - 1)
		nb = 0
		for k, (m, n) in enumerate(order):
			area = ids[int(m, 16)]
			zone = data.zone(area, cell)
			if k > 0:
				counter = M.GRACE
			left = n
			while left > 0 and zone:
				if counter >= left:
					counter -= left
					break
				left -= counter
				counter = 0
				g = M.geometric(rng, zone["foot"])
				if g > left:
					break
				left -= g
				cum, exps, total = zone["table"]
				e = exps[bisect.bisect_right(cum, rng.random() * total)]
				for c in party:
					exp[c] += e // len(party)
				nb += 1
				counter = M.GRACE
		battles.append(nb)
		for c in party:
			gains[c].append(exp[c] - start[c])
			levels[c].append(data.level(c, exp[c]))
	return battles, gains, levels


def check_segments(data, out, trials):
	path = out / "realgame.json"
	if not path.exists():
		return {}
	ids = map_ids()
	real = json.loads(path.read_text())
	rng = random.Random("segments")
	res = {}
	for name, runs in real.items():
		mb, mg, ml = [], {}, {}
		for run in runs:
			b, g, l = segment_model(data, run, ids, max(1, trials // len(runs)), rng)
			mb += b
			for c in g:
				mg.setdefault(c, []).extend(g[c])
				ml.setdefault(c, []).extend(l[c])
		rb = [len(r["battles"]) for r in runs]
		rg = {CHAR_IDS[int(c)]: [r["end"][c]["exp"] - r["start"][c]["exp"] for r in runs] for c in runs[0]["start"]}
		rl = {CHAR_IDS[int(c)]: [r["end"][c]["level"] for r in runs] for c in runs[0]["start"]}
		steps = statistics.mean(sum(r["steps"].values()) for r in runs)
		res[name] = {
			"runs": len(runs), "steps": steps, "real_battles_mean": statistics.mean(rb), "model_battles_mean": statistics.mean(mb),
			"real_battles": sorted(rb),
			"members": {c: {"real_exp_mean": statistics.mean(rg[c]), "model_exp_mean": statistics.mean(mg[c]),
				"real_levels": dict(sorted(Counter(rl[c]).items())),
				"model_levels": {k: round(v / len(ml[c]), 3) for k, v in sorted(Counter(ml[c]).items())}} for c in rg}}
	return res


def check_logs(data, forms, ids):
	res = {}
	motavia_zone = data.zone("motavia", (60, 128))
	for log, zone_of in (("motavia_attack", lambda b: motavia_zone), ("basement", lambda b: data.zone("academy_basement", None)),
			("groups", lambda b: data.zone(ids[b["forced_map"]], None) if b.get("forced_map") is not None else None),
			("escape", None)):
		path = VERIFY_LOGS / f"{log}.jsonl"
		if not path.exists() or zone_of is None:
			continue
		start = None
		n = exact = ambiguous = none = android = 0
		picks = Counter()
		zone_rows = None
		unmatched = []
		for line in path.open():
			d = json.loads(line)
			if d["kind"] == "battle_start":
				start = d
			elif d["kind"] == "battle_end" and start:
				zone = zone_of(start)
				if zone is None or start.get("event_battle", 255) != 255:
					start = None
					continue
				before = {c: char_block(h) for c, h in start["chars"].items() if c.isdigit()}
				after = {c: char_block(h) for c, h in d["chars"].items() if c.isdigit()}
				standing = [c for c in after if not after[c]["status"] & 0x44]
				if not standing:
					start = None
					continue
				gain = after[standing[0]]["exp"] - before[standing[0]]["exp"]
				money = d["money"] - start["money"]
				rows = zone["rows"]
				zone_rows = rows
				cands = [f for f, _ in rows if forms.exp[f] // len(standing) == gain and forms.money[f] == money]
				if not cands and len(standing) > 1:
					# a fallen android stands up on the walk after the battle (1 HP a step): it was not standing at
					# the victory
					cands = [f for f, _ in rows if forms.exp[f] // (len(standing) - 1) == gain and forms.money[f] == money]
					android += bool(cands)
				n += 1
				if len(cands) == 1:
					exact += 1
					picks[cands[0]] += 1
				elif cands:
					ambiguous += 1
					for f in cands:
						picks[f] += 1 / len(cands)
				else:
					none += 1
					unmatched.append({"gain": gain, "standing": len(standing), "money": money, "map": start.get("forced_map")})
				start = None
		entry = {"battles": n, "one_formation": exact, "several": ambiguous, "none": none, "android_fallen": android,
			"unmatched": unmatched[:10]}
		if log != "groups" and zone_rows:
			total = sum(w for _, w in zone_rows)
			entry["formations"] = {f: {"seen": round(picks.get(f, 0), 1), "expected": round(n * w / total, 1)} for f, w in zone_rows}
			chi = sum((picks.get(f, 0) - n * w / total) ** 2 / (n * w / total) for f, w in zone_rows)
			entry["chi2"] = round(chi, 1)
			entry["dof"] = len(zone_rows) - 1
		res[log] = entry
	return res


def main():
	ap = argparse.ArgumentParser()
	ap.add_argument("--trials", type=int, default=4000)
	ap.add_argument("--out", default=str(IMPORT / "pacing"))
	args = ap.parse_args()
	out = Path(args.out)
	data = M.Data(IMPORT / "core", IMPORT / "game_full")
	# formation ids per zone, for the battle logs
	for p in (IMPORT / "game_full/areas").glob("*.json"):
		a = json.loads(p.read_text())
		for z, zz in zip(data.areas.get(a["id"], []), a.get("zones") or []):
			z["rows"] = [(r["encounter"], r["weight"]) for r in zz.get("table", [])]
	forms = Formations(IMPORT / "core")
	result = {"segments": check_segments(data, out, args.trials), "logs": check_logs(data, forms, map_ids())}
	(out / "validate.json").write_text(json.dumps(result, indent=1))
	for name, s in result["segments"].items():
		print(f"{name}: {s['runs']} real runs, {s['steps']:.0f} steps; battles real {s['real_battles_mean']:.2f} "
			f"{s['real_battles']} model {s['model_battles_mean']:.2f}")
		for c, m in s["members"].items():
			print(f"  {c}: experience real {m['real_exp_mean']:.0f} model {m['model_exp_mean']:.0f}; levels real {m['real_levels']} "
				f"model {m['model_levels']}")
	for log, e in result["logs"].items():
		print(f"{log}: {e['battles']} battles, share and meseta match one formation {e['one_formation']}, several "
			f"{e['several']}, none {e['none']} (one fewer standing: {e['android_fallen']})" + (f"; formation counts chi2 {e['chi2']} on {e['dof']} dof" if "chi2" in e else ""))
		if e["unmatched"]:
			print("   unmatched:", e["unmatched"][:5])


if __name__ == "__main__":
	main()
