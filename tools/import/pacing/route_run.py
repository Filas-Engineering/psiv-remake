"""Measure the playthrough scripts' route, walk by walk, on the converted game.

    python3 -I tools/import/pacing/route_run.py [--seed 1] [--out source-material/import/pacing]

The scripts of tools/import/PLAYTHROUGH.md are concatenated in story order with the balance scaffolds (`dev level`)
left out, and `status` and `pacing` are run after every `walk` and `travel`, so each walk's steps, battles and
experience per area come from game_cli's own pacing recorder (it stops at the first developer command, hence no
scaffolds). The scripts run on a copy of game_full_w1still and core_w1still under OUT/fastwin/ whose enemies have 1 HP
each, and whose arrivals on a door cell walled in by the door's other cells are moved to the nearest floor (the
build's walk cannot leave them; tools/import/PLAYTHROUGH.md), and areas whose hooks the still build lost (no actor
among them) take game_full's: every battle is won on its first hits and the party never falls, so the walks are those of a complete
playthrough. Only the walks' cells, the party and the battles are read from the run; the levels are modelled by
model.py from the original's data.

Each script line is marked as a grinding round when it repeats the block of commands just before it (the rounds of
battles back and forth on a plain, the walk to the inn and back between them, `round`); the first copy of each
block and every other line are the route.

Writes OUT/route.json: one record per walk or travel (chapter, script line, area, cell before and after, steps and
battles per area, aboard, grinding, party) and every battle of the run (area, random or event, enemies, experience),
and OUT/route_run.txt, the transcript.
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
IMPORT = ROOT / "source-material/import"
CHAPTERS = ["opening", "zio_fort", "ladea_nurvus", "zelan_dezolis", "dezolis_kyra", "kyra_df2", "df2_df3",
	"df3_elsydeon", "reunion_anger", "edge_ending"]


def grinding_lines(cmds):
	"""Indexes of the commands that repeat the block before them back to back (a block that holds a walk or a round):
	the first copy is the route, the copies after it are rounds of grinding."""
	marked = set()
	n = len(cmds)
	for p in range(1, 120):
		i = 0
		while i + 2 * p <= n:
			block = cmds[i:i + p]
			if block == cmds[i + p:i + 2 * p] and any(c.startswith(("walk ", "round")) for c in block):
				j = i + p
				while j + p <= n and cmds[j:j + p] == block:
					j += p
				marked.update(range(i + p, j))
				i = j
			else:
				i += 1
	for i, c in enumerate(cmds):
		if c == "round":
			marked.add(i)
	return marked


def move_door_arrivals(area):
	"""Moves each marker standing on an exit cell with no floor beside it that is not an exit to the nearest such floor
	cell; game_cli's `walk` will not cross an exit cell (tools/import/PLAYTHROUGH.md, arrivals on door cells)."""
	grid = area.get("map") or []
	exits = {tuple(x["at"][:2]) for x in area.get("exits", [])}

	def floor(c):
		x, y = c
		return 0 <= y < len(grid) and 0 <= x < len(grid[y]) and grid[y][x] in ".:" and c not in exits

	changed = False
	for name, at in (area.get("markers") or {}).items():
		c = tuple(at[:2])
		if c not in exits or any(floor((c[0] + dx, c[1] + dy)) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))):
			continue
		seen, queue = {c}, [c]
		while queue:
			cur = queue.pop(0)
			if floor(cur):
				area["markers"][name] = [cur[0], cur[1]] + list(at[2:])
				changed = True
				break
			for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
				n = (cur[0] + dx, cur[1] + dy)
				if n not in seen and (n in exits or floor(n)):
					seen.add(n)
					queue.append(n)
	return changed


def build_data(out):
	fast = out / "fastwin"
	if fast.exists():
		shutil.rmtree(fast)
	shutil.copytree(IMPORT / "game_full_w1still", fast / "game")
	shutil.copytree(IMPORT / "core_w1still", fast / "core")
	g = json.loads((fast / "game/game.json").read_text())
	g["core_data"] = "../core"
	(fast / "game/game.json").write_text(json.dumps(g))
	moved, hooked = [], []
	for p in sorted((fast / "game/areas").glob("*.json")):
		a = json.loads(p.read_text())
		full = IMPORT / "game_full/areas" / p.name
		hooks = json.loads(full.read_text()).get("hooks") if full.exists() else None
		if hooks and not a.get("hooks") and not any("actor" in h for h in hooks):
			a["hooks"] = hooks
			hooked.append(a["id"])
		if move_door_arrivals(a):
			moved.append(a["id"])
		if a["id"] in moved or a["id"] in hooked:
			p.write_text(json.dumps(a))
	print("arrivals moved off shut-in door cells:", ", ".join(moved), "; hooks from game_full:", ", ".join(hooked))
	en = json.loads((fast / "core/enemies.json").read_text())
	for e in en["enemies"]:
		e["stats"]["hp"] = 1
	(fast / "core/enemies.json").write_text(json.dumps(en))
	return fast / "game"


def build_script(out, reuse):
	"""The instrumented script and one record per walk; with reuse, from the commands of the run in OUT."""
	saved = out / "route_cmds.json"
	if reuse:
		chapters = json.loads(saved.read_text())
	else:
		chapters = {}
		for ch in CHAPTERS:
			raw = (ROOT / "tools/import" / f"{ch}.txt").read_text().splitlines()
			cmds = [(no + 1, l.split("#")[0].strip()) for no, l in enumerate(raw)]
			chapters[ch] = [(no, c) for no, c in cmds if c and not c.startswith("dev level")]
		saved.write_text(json.dumps(chapters))
	lines, meta = [], []
	vehicle = None
	for ch, cmds in chapters.items():
		grind = grinding_lines([c for _, c in cmds])
		aboard = False
		for k, (no, c) in enumerate(cmds):
			if c.startswith("autobattle"):
				aboard = c.split()[-1] == "aboard"
			if c.split()[:2] in (["item", "land_rover"], ["item", "ice_digger"], ["item", "hydrofoil"]):
				vehicle = c.split()[1]
			lines.append(c)
			if c.startswith(("walk ", "travel ")):
				meta.append({"chapter": ch, "line": no, "cmd": c, "grinding": k in grind, "aboard": aboard,
					"vehicle": vehicle if aboard else None})
				lines += ["status", "pacing"]
	if not reuse:
		(out / "route_script.txt").write_text("\n".join(lines) + "\n")
	return meta


ROW = re.compile(r"^(\S+)\s+(\d+)\s+(\d+)\s+(\d+)\s+[\d.]+\s+[\d.]+\s+[\d.]+\s+\S+\s+\S+\s+(\d+)\s+(\d+)$")
STATUS = re.compile(r"^Mode (\w+), (.+?) \((\d+),(\d+)\) facing")
MEMBER = re.compile(r"^  (\w+) Lv(\d+) HP (\d+)/(\d+)")


def parse(transcript, meta, names):
	"""Walk records and battles from the transcript."""
	walks, battles = [], []
	tables, cur_table, in_table = [], None, False
	prev_rows = {}
	area = None
	cell = None
	status_party = []
	pending_event = False
	battle = None
	status_seen = None
	for line in transcript.splitlines():
		if line.startswith("area ") and "visits" in line:
			in_table, cur_table = True, {}
			continue
		if in_table:
			if line.startswith("boss_flag"):
				in_table = False
				rows = cur_table
				d = {}
				for a, r in rows.items():
					p = prev_rows.get(a, (0, 0, 0, 0, 0))
					diff = tuple(x - y for x, y in zip(r, p))
					if any(diff):
						d[a] = {"visits": diff[0], "battles": diff[1], "steps": diff[2], "exp": diff[3]}
				prev_rows = rows
				# the area now: a status name among those whose rows changed, else the one before
				cands = names.get(status_seen[1], []) if status_seen else []
				changed = [a for a in d if a in cands]
				entered = [a for a in changed if d[a]["visits"]]
				if entered:
					area = entered[-1]
				elif changed:
					area = changed[-1]
				elif area not in cands and len(cands) == 1:
					area = cands[0]
				rec = dict(meta[len(walks)]) if len(walks) < len(meta) else {"chapter": "?", "line": 0, "cmd": "?"}
				rec.update({"from": cell, "area": area, "to": [int(status_seen[2]), int(status_seen[3])] if status_seen else None,
					"mode": status_seen[0] if status_seen else None, "per_area": d, "party": status_party})
				walks.append(rec)
				cell = rec["to"]
				continue
			m = ROW.match(line)
			if m:
				cur_table[m.group(1)] = tuple(int(m.group(k)) for k in (2, 3, 4, 5, 6))
			continue
		m = STATUS.match(line)
		if m:
			status_seen = m.groups()
			status_party = []
			continue
		m = MEMBER.match(line)
		if m and status_seen is not None:
			status_party.append({"id": m.group(1).lower(), "level": int(m.group(2)), "hp": int(m.group(3))})
			continue
		if "before an event battle" in line:
			if battle is not None and not battle["enemies"]:
				battle["event"] = True
			else:
				pending_event = True
		if line.startswith("Battle!"):
			battle = {"walk": len(walks), "event": pending_event, "enemies": []}
			pending_event = False
		elif battle is not None and line.startswith("Enemies: "):
			battle["enemies"] = [re.sub(r" [A-J]$", "", x) for x in line[9:].rstrip(".").split(", ")]
		elif battle is not None and " joins the battle." in line:
			battle["enemies"].append(re.sub(r" [A-J]$", "", line.strip()[:-len(" joins the battle.")]))
		elif battle is not None and line.startswith("Outcome: "):
			battle["outcome"] = line[9:].strip()
			if battle["outcome"] != "victory":
				battle["area"] = area
				battles.append(battle)
				battle = None
		elif battle is not None and line.startswith("Victory. "):
			battle["exp"] = int(re.match(r"Victory\. (\d+) experience", line).group(1))
			battle["area"] = area
			battles.append(battle)
			battle = None
	return walks, battles


def main():
	ap = argparse.ArgumentParser()
	ap.add_argument("--seed", type=int, default=1)
	ap.add_argument("--out", default=str(IMPORT / "pacing"))
	ap.add_argument("--reuse", action="store_true", help="parse OUT/route_run.txt again without running")
	args = ap.parse_args()
	out = Path(args.out)
	out.mkdir(parents=True, exist_ok=True)
	meta = build_script(out, args.reuse)
	if not args.reuse:
		data = build_data(out)
		saves = out / "saves"
		shutil.rmtree(saves, ignore_errors=True)
		saves.mkdir()
		with open(out / "route_run.txt", "w") as f:
			subprocess.run([str(ROOT / "game/build/game_cli"), "--data", str(data), "--seed", str(args.seed), "--auto-battle",
				"--script", str(out / "route_script.txt"), "--saves", str(saves)], stdout=f, stderr=subprocess.STDOUT)
	text = json.loads((IMPORT / "game_full_w1still/text/en.json").read_text())["text"]
	names = {}
	for k, v in text.items():
		if k.startswith("area."):
			names.setdefault(v, []).append(k[5:])
	walks, battles = parse((out / "route_run.txt").read_text(errors="replace"), meta, names)
	(out / "route.json").write_text(json.dumps({"seed": args.seed, "walks": walks, "battles": battles}, indent=0))
	print(f"{len(walks)} walks of {len(meta)}, {len(battles)} battles; last: {walks[-1]['chapter'] if walks else None} "
		f"line {walks[-1]['line'] if walks else None} in {walks[-1]['area'] if walks else None}")


if __name__ == "__main__":
	sys.dont_write_bytecode = True
	main()
