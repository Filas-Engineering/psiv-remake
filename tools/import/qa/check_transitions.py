"""Compares the transitions run's log with the areas: where each exit should arrive and where it did.

    python3 -I tools/import/qa/check_transitions.py [LOG] [SCRIPT]
"""
import glob
import json
import os
import re
import sys

log = sys.argv[1] if len(sys.argv) > 1 else "source-material/import/qa/runs/transitions.log"
script = sys.argv[2] if len(sys.argv) > 2 else "tools/import/qa/scripts/transitions.txt"
cases = []
for n, line in enumerate(open(script), 1):
	m = re.match(r"# case (\d+) (\S+) \((\d+),(\d+)\) (\w+) -> (\S+):(\S+) \((\d+),(\d+)\)", line)
	if m:
		cases.append({"n": int(m[1]), "src": m[2], "exit": (int(m[3]), int(m[4])), "key": m[5], "dst": m[6], "at": (int(m[8]), int(m[9])), "line": n})
traces, fails = [], []
for line in open(log, errors="replace"):
	m = re.match(r"\[(\d+)\] trace\| area=(.*?)  leader=(\S+) (\d+) (\d+)  music=(\S+)", line)
	if m:
		traces.append((m[3], (int(m[4]), int(m[5])), m[6], m[2]))
	m = re.match(r"\[\d+\] FAIL: \S+?:(\d+): (.*)", line)
	if m:
		fails.append((int(m[1]), m[2]))
ok = 0
for c, t in zip(cases, traces):
	mine = [f for f in fails if c["line"] < f[0] <= c["line"] + 11]
	area, cell, music, name = t
	step = {"Up": (0, -1), "Down": (0, 1), "Left": (-1, 0), "Right": (1, 0)}[c["key"]]
	note = []
	if area != c["dst"]:
		note.append(f"ARRIVED IN {area} {cell}")
	elif cell != c["at"]:
		note.append(f"at {cell}, marker {c['at']}")
	if not music.startswith("music."):
		note.append(f"music {music}")
	if mine:
		note.append("; ".join(f[1] for f in mine))
	if not note:
		ok += 1
	print(f"{c['n']:02d} {c['src']} {c['exit']} {c['key']} -> {c['dst']} {c['at']}: {'ok' if not note else ' | '.join(note)}  [{music}]")
print(f"{ok} of {len(cases)} as the data says; traces {len(traces)}")
