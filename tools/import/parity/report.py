"""Writes source-material/import/parity/REPORT.md from every scenario's findings.json.

    ~/tools/venv/bin/python -I tools/import/parity/report.py [--out DIR]
"""
import argparse
import json
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ORDER = ["blocker", "major", "minor", "cosmetic"]
# within a severity: what a player meets first
RANK = ["run", "mark.missing", "npc.moving", "walk.followers", "page.box", "text", "mark.windows", "mark.text", "mark.money", "timing", "camera", "mark.npcs",
	"battle.damage", "battle.reward", "order.music", "mark.music", "order.areas", "order.party", "mark.party", "mark.area", "mark.leader", "mark.followers",
	"mark.stats", "mark.items", "walk.speed", "walk.distance", "timing.text", "timing.input", "sfx", "page.lines", "shot"]


NOTES = """## How the comparison works, and what it cannot see

* Steps. A scenario (`tools/import/parity/scenarios/*.txt`) is a list of steps both games play: timed pad input, walks to a cell, "read every line until the field has control", battles confirmed through. The original plays them on the capture harness with its inputs closed on RAM; the remake plays the same steps as a sample script (C is Enter, B is X, A is M, directions are the arrows; the original's frames are scaled to the sample's 16 ms frames). Text is confirmed the same way on both sides, one press every 20 frames while something waits, so scene lengths compare.
* Sync is by events, not frames: an area change, a line of text, the field getting control back, a checkpoint (`mark`). Stretches between two such points both runs have are compared in milliseconds.
* The original is read from 68K RAM every frame (mode, map, party slots, every field object's position and facing, Sound_Index, stats, money, inventory, event flags, battle HP and damage lists) and from the frame's pixels (text by matching the cartridge's 8x8 and 8x16 glyphs, windows by their fill colour). The remake is read from the sample's probes on every frame (leader, page text, windows, music, party, panels and pictures, battle log), its notices and audio calls, the people it draws (`expect actor`), and, with `--window`, its screenshots read with the same glyph and window match.
* Screenshots are compared after both are brought to Mega Drive colour levels (the harness writes level x 36, the import's pictures use the console's measured ramp), with a 40x48 box masked around every object of the original. Sheets are original, remake, difference.
* Not seen: sound effects that the original starts twice in one frame (one Sound_Index read a frame); the remake's sound effects between two reads of its audio log (every 20 frames in scenes, at checkpoints otherwise); people the remake draws are sampled every 20 frames in scenes and every 4 frames in a `watch`; the remake's numbers (level, HP, money, items) only at checkpoints where the field has control; random battles are random on both sides (the original mixes the beam counter into its rolls), so battle numbers compare as ranges, not hit for hit.
* Kept out on purpose: HP and TP after a random battle (only level, maxima and experience are compared then), which side of the leader a follower stands on and how far a held direction got (both depend on the route and on who stood in the way: the speed is compared), a wanderer's exact cell (it only has to have somebody within its range; whether people move at all is its own check), objects that are not people, and the sample's banners and notices, which are one entry a scenario instead of one at every checkpoint.
* Ids: SCENARIO/CHECK/KEY, the key a checkpoint's or a stretch's name. `gate.py` writes them to results.json with pass or fail, owner and severity, and holds them against baseline.json.
* A difference in an early step moves everything after it. The first entries of a scenario are the ones to trust; a checkpoint that reports another area or mode means the two runs had already parted, and the entries on text and timing say where.
"""


def cell(v, limit=600) -> str:
	text = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
	text = text.replace("|", "\\|").replace("\n", " ")
	return text if len(text) <= limit else text[:limit] + " …"


def main():
	ap = argparse.ArgumentParser()
	ap.add_argument("--out", default=str(ROOT / "source-material/import/parity"))
	args = ap.parse_args()
	out = Path(args.out)
	import scenario
	runs = sorted(p for p in (out / "runs").iterdir() if (p / "findings.json").exists())
	found, summary = [], []
	for run in runs:
		items = json.loads((run / "findings.json").read_text())
		found += items
		o, r = json.loads((run / "orig.json").read_text()), json.loads((run / "remake.json").read_text())
		shots = len(list((run / "shots").glob("*.remake.png")))
		first = min((f for m, f in r.get("markers", {}).items() if m.startswith("step:")), default=0)     # the remake's setup is not part of the scenario
		summary.append((run.name, scenario.load(run.name).title, o["frames"] / o["fps"], (r["frames"] - first) / r["fps"], len(o["marks"]), len(items), r.get("reached_end", True), shots))
	found.sort(key=lambda f: (ORDER.index(f["severity"]), f["scenario"], f["check"]))
	# one difference seen in several scenarios is one entry with its places
	groups = {}
	for f in found:
		groups.setdefault((f["check"].split(".")[0] if f["check"].startswith("timing") else f["check"], f["title"], f["cause"]), []).append(f)
	ranked = sorted(groups.values(), key=lambda g: (ORDER.index(g[0]["severity"]), RANK.index(g[0]["check"]) if g[0]["check"] in RANK else len(RANK), -len(g)))
	sev, own = Counter(f["severity"] for f in found), Counter(f["owner"] for f in found)
	L = ["# Parity report: the original against the remake", "",
		"Written by `tools/import/parity/report.py` from the runs in `source-material/import/parity/runs/`. Each scenario was played on Genesis Plus GX "
		"(`tools/import/capture`) and on the MonoGame sample over the imported data, with the same steps; `compare.py` lists what could be observed to differ. "
		"Nothing here was judged by eye.", "",
		"## Counts", "",
		f"* {len(found)} differences in {len(runs)} scenarios; {len(ranked)} distinct ones.",
		"* By severity: " + ", ".join(f"{sev[s]} {s}" for s in ORDER if sev[s]) + ".",
		"* By owner: " + ", ".join(f"{n} {o}" for o, n in own.most_common()) + ".",
		"* By check: " + ", ".join(f"{n} {c}" for c, n in Counter(f["check"] for f in found).most_common()) + ".", "",
		"| Scenario | What it plays | Original | Remake | Checkpoints | Differences | Remake reached the end | Remake screenshots |", "| --- | --- | --- | --- | --- | --- | --- | --- |"]
	for name, title, ta, tb, marks, n, end, shots in summary:
		L.append(f"| `{name}` | {title} | {ta:.0f} s | {tb:.0f} s | {marks} | {n} | {'yes' if end else '**no**'} | {shots or 'none (headless only)'} |")
	L += ["", "## Top differences", "", "Distinct differences, the most severe and the most widespread first. Repro: `~/tools/venv/bin/python -I tools/import/parity/run.py SCENARIO`.", ""]
	for i, g in enumerate(ranked, 1):
		f = g[0]
		places = sorted({(x["scenario"], x["where"]) for x in g})
		L += [f"### {i}. {f['title']} ({', '.join(sorted({x['scenario'] for x in g}))})", "",
			f"* Severity: {f['severity']}. Owner: {f['owner']}. Check: `{f['check']}`. Seen {len(g)} time{'s' if len(g) > 1 else ''}.",
			"* Where: " + "; ".join(f"`{s}`" + (f" {w}" if w else "") for s, w in places[:8]) + (f"; and {len(places) - 8} more" if len(places) > 8 else "") + ".",
			f"* Original: {cell(f['orig'])}", f"* Remake: {cell(f['remake'])}", f"* Likely cause: {f['cause']}",
			f"* Repro: `~/tools/venv/bin/python -I {f['repro'].split(' (')[0]}`" + (f"; sheet `source-material/import/parity/{f['sheet']}`" if f.get("sheet") else ""), ""]
	L += ["## Every difference, by scenario", ""]
	for name, title, *_ in summary:
		items = [f for f in found if f["scenario"] == name]
		L += [f"### `{name}`: {title}", "", "| Id | Severity | Owner | Where | Difference | Original | Remake |", "| --- | --- | --- | --- | --- | --- | --- |"]
		for f in items:
			L.append(f"| `{f['id']}` | {f['severity']} | {f['owner']} | {cell(f['where'], 80)} | {cell(f['title'], 120)} | {cell(f['orig'], 220)} | {cell(f['remake'], 220)} |")
		L.append("")
	L += [NOTES.rstrip(), ""]
	(out / "REPORT.md").write_text("\n".join(L) + "\n")
	print(f"{out / 'REPORT.md'}: {len(found)} differences, {len(ranked)} distinct, {dict(sev)}")


if __name__ == "__main__":
	import sys
	sys.path.insert(0, str(HERE))
	main()
