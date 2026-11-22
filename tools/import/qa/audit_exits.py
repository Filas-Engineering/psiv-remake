"""Static audit of every exit of the imported areas.

    python3 -I tools/import/qa/audit_exits.py [DATA_DIR] > source-material/import/qa/audit_exits.txt

For each exit (cell, destination area, marker) it checks that the arrival cell exists and is walkable,
whether the arrival stands on an exit cell of the destination, whether the destination has an exit back to
the source within a few cells of the arrival (and where that one arrives relative to the cell left), and
whether any other exit of the destination can be reached on foot from the arrival. Exits are grouped per
(source, destination, marker), since a doorway is usually several cells wide.
"""
import collections
import glob
import json
import os
import sys

data = sys.argv[1] if len(sys.argv) > 1 else "source-material/import/qa/data/game_full"
areas = {}
for path in sorted(glob.glob(os.path.join(data, "areas", "*.json"))):
	a = json.load(open(path))
	areas[a["id"]] = a


def walkable(a, x, y):
	m = a["map"]
	return 0 <= y < len(m) and 0 <= x < len(m[y]) and m[y][x] in ".:%"


def reach(a, start):
	seen = {tuple(start)}
	todo = collections.deque(seen)
	exits = {tuple(e["at"]) for e in a.get("exits", [])}
	while todo:
		x, y = todo.popleft()
		if (x, y) in exits and (x, y) != tuple(start):
			continue
		for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
			n = (x + dx, y + dy)
			if n not in seen and (walkable(a, *n) or n in exits):
				seen.add(n)
				todo.append(n)
	return seen


groups = collections.OrderedDict()
for a in areas.values():
	for e in a.get("exits", []):
		groups.setdefault((a["id"], e["to"], e["marker"]), []).append(e)

problems = collections.defaultdict(list)
for (src, dst, marker), exits in groups.items():
	a = areas[src]
	cells = [tuple(e["at"]) for e in exits]
	where = f"{src} {cells[0]}{'+%d' % (len(cells) - 1) if len(cells) > 1 else ''} -> {dst}:{marker}"
	if dst not in areas:
		problems["missing destination area"].append(where)
		continue
	b = areas[dst]
	if marker not in b["markers"]:
		problems["missing marker"].append(where)
		continue
	ax, ay = b["markers"][marker]
	if not walkable(b, ax, ay):
		row = b["map"][ay][ax] if 0 <= ay < len(b["map"]) and 0 <= ax < len(b["map"][ay]) else "off map"
		problems["arrival on a blocked cell"].append(f"{where} ({ax},{ay}) is '{row}'")
		continue
	bexits = {tuple(e["at"]): e for e in b.get("exits", [])}
	if (ax, ay) in bexits:
		problems["arrival stands on an exit cell"].append(f"{where} ({ax},{ay}) -> {bexits[(ax, ay)]['to']}")
	seen = reach(b, (ax, ay))
	if b.get("exits") and not any(c in seen for c in bexits if c != (ax, ay)):
		problems["no exit reachable from the arrival"].append(f"{where} ({ax},{ay})")
	if len(seen) <= 2:
		problems["arrival boxed in (2 cells or fewer reachable)"].append(f"{where} ({ax},{ay})")
	back = [(abs(c[0] - ax) + abs(c[1] - ay), c, e) for c, e in bexits.items() if e["to"] == src]
	if not back:
		problems["one-way: destination has no exit back to the source"].append(where)
		continue
	dist, c, e = min(back, key=lambda t: t[0])
	if dist > 4:
		problems["nearest exit back is more than 4 cells from the arrival"].append(f"{where} ({ax},{ay}), back exit at {c} ({dist} cells)")
	rx, ry = a["markers"].get(e["marker"], (None, None))
	if rx is not None:
		away = min(abs(rx - x) + abs(ry - y) for x, y in cells)
		if away > 4:
			problems["round trip does not return near the door (more than 4 cells)"].append(
				f"{where}; back via {dst} {c} -> {src}:{e['marker']} ({rx},{ry}), {away} cells from the door")
	# The arrival should not face straight back into the exit: one step in some direction other than the exit.
	for x, y in cells:
		if not any(walkable(a, x + dx, y + dy) or (x + dx, y + dy) in {tuple(q['at']) for q in a['exits']} for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))):
			problems["exit cell not reachable from any neighbour"].append(f"{src} ({x},{y}) -> {dst}")

# Areas no exit leads to, and exits unreachable from every arrival of their area.
arrivals = collections.defaultdict(set)
for (src, dst, marker), exits in groups.items():
	if dst in areas and marker in areas[dst]["markers"]:
		arrivals[dst].add(tuple(areas[dst]["markers"][marker]))
for aid, a in areas.items():
	if not arrivals[aid]:
		problems["area no exit leads to (reached by script, port or not at all)"].append(aid)
		continue
	seen = set()
	for s in arrivals[aid]:
		if walkable(a, *s):
			seen |= reach(a, s)
	for (src, dst, marker), exits in groups.items():
		if src == aid and not any(tuple(e["at"]) in seen for e in exits):
			problems["exit unreachable from every arrival of its area"].append(f"{src} {tuple(exits[0]['at'])} -> {dst}:{marker}")
	for h in a.get("hooks", []):
		if "at" in h and h.get("trigger") in ("interact", "step"):
			x, y = h["at"]
			near = [(x, y), (x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)]
			if h["trigger"] == "interact" and not any(n in seen for n in near):
				problems["talk point unreachable from every arrival"].append(f"{aid} {h['id']} ({x},{y}) {h['event']}")
			if h["trigger"] == "step" and (x, y) not in seen:
				problems["step point unreachable from every arrival"].append(f"{aid} {h['id']} ({x},{y}) {h['event']}")
	for kind in ("chests", "shops", "rests"):
		for h in a.get(kind, []):
			x, y = h["at"]
			if not any(n in seen for n in ((x, y), (x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1), (x, y + 2), (x, y - 2), (x + 2, y), (x - 2, y))):
				problems[f"{kind[:-1]} unreachable from every arrival"].append(f"{aid} {h['id']} ({x},{y})")

print(f"areas {len(areas)}, exit cells {sum(len(v) for v in groups.values())}, transitions {len(groups)}")
for name, rows in sorted(problems.items(), key=lambda kv: -len(kv[1])):
	print(f"\n## {name}: {len(rows)}")
	for r in rows:
		print("  " + r)
