#!/usr/bin/env python3
"""The remake's screen at a parity checkpoint, in seconds: no window, no real-time replay, beside the original's.

	~/.psiv-venv/bin/python -I tools/import/fast/fast_shot.py SCENARIO/MARK [SCENARIO/MARK ...] [--overlay DIR] [--data-overlay DIR]
	~/.psiv-venv/bin/python -I tools/import/fast/fast_shot.py --list [SCENARIO]
	~/.psiv-venv/bin/python -I tools/import/fast/fast_shot.py --learn SCENARIO

A checkpoint is a `mark` of a parity scenario (tools/import/parity/scenarios). Its remake script is the parity run's
pass-2 script (runs/SCENARIO/remake.txt: the setup and every press, learned against the game), cut after the mark's
`shot` line. It plays headless through shot/ (the sample's own script player; the frame a `shot` line reaches is
rasterized from the recorded draw list, which matches the window's screenshot pixel for pixel), so the setup takes
milliseconds of frames. Startup is the asset load, and nearly all of that is the whole-area pictures: the run reads an
asset directory of symlinks that holds only the maps of the checkpoint's area (map pictures change no rule or timing).

Written to OUT/SCENARIO/ (default source-material/import/fast/shots): MARK.remake.png, MARK.orig.png (the original's,
recorded by the parity run), MARK.diff.png (original | remake | differing pixels in red) and MARK.prev.png (the
previous remake shot, for a before and after). Printed: the paths, the share of pixels that differ from the original
and from the previous shot, and where the run found the game against where the parity run did (a script that no
longer fits the data, a changed dialogue page count say, goes off its route: `--learn SCENARIO` learns it again).

`--overlay DIR` puts DIR's files over the asset directory (a staging ui/ from fast_ui.py, say), `--data-overlay DIR`
over the data directory; neither changes the directories themselves. Paths default to PSIV_BIN (the sample build),
PSIV_TREE (the converter tree: its source-material/import/game_full and assets_full) and PSIV_PARITY (the tree with
the parity tool and its recorded runs).
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
HOME = Path.home()
BIN = Path(os.environ.get("PSIV_BIN", HOME / "Code/psiv-remake-rules/bindings/monogame/Psiv.Sample/bin/Debug/net10.0"))
TREE = Path(os.environ.get("PSIV_TREE", HOME / "Code/psiv-remake-integrate"))
PARITY = Path(os.environ.get("PSIV_PARITY", HOME / "Code/psiv-remake-import"))
CACHE = REPO / "source-material/import/fast"
ENV = dict(os.environ, PATH=f"{HOME / '.dotnet'}:{os.environ['PATH']}", DOTNET_ROOT=str(HOME / ".dotnet"))
# a pixel differs from the original's past this many levels on a channel, as the parity tool counts it (the two
# games' DAC ladders differ by up to 19)
TOLERANCE = 24


def parity_runs(scenario: str) -> list[Path]:
	"""The parity runs of a scenario that have a pass-2 script, newest first, a learned one (--learn) before them."""
	found = sorted((p for p in (PARITY / "source-material/import/parity/builds").glob(f"*/runs/{scenario}") if (p / "remake.txt").exists()),
		key=lambda p: (p / "remake.txt").stat().st_mtime, reverse=True)
	mine = CACHE / "runs" / scenario
	return ([mine] if (mine / "remake.txt").exists() else []) + found


def scenario_options(scenario: str) -> tuple[int, bool]:
	"""The scenario file's seed and whether the remake runs with the developer tools."""
	path = PARITY / "tools/import/parity/scenarios" / f"{scenario}.txt"
	if not path.exists():
		path = path.parent / "wip" / path.name
	text = path.read_text() if path.exists() else ""
	seed = re.search(r"^seed:\s*(\d+)", text, re.M)
	return int(seed.group(1)) if seed else 7, bool(re.search(r"^dev:\s*on\b", text, re.M))


def marks_of(script: Path) -> list[str]:
	return re.findall(r"^shot shots/([^/\s]+)\.remake\.png$", script.read_text(), re.M)


def orig_shot(scenario: str, mark: str) -> Path | None:
	for run in parity_runs(scenario) + sorted((PARITY / "source-material/import/parity/builds").glob(f"*/runs/{scenario}"), reverse=True):
		if (run / "shots" / f"{mark}.orig.png").exists():
			return run / "shots" / f"{mark}.orig.png"
	return None


def fastshot_dll(bin_dir: Path) -> Path:
	"""shot/ built against this sample build (again only when the sample or shot/ changed: about two seconds)."""
	dll = bin_dir / "Psiv.Sample.dll"
	key = hashlib.sha1(b"".join(p.read_bytes() for p in sorted((HERE / "shot").glob("*.cs*"))) + str(dll.resolve()).encode()
		+ str(dll.stat().st_mtime_ns).encode()).hexdigest()[:12]
	out = CACHE / "fastshot" / key
	if not (out / "FastShot.dll").exists():
		obj = CACHE / "fastshot/obj"
		done = subprocess.run(["dotnet", "build", str(HERE / "shot/FastShot.csproj"), "-c", "Release", "-nologo", "-v", "q", f"-p:SampleBin={bin_dir}",
			f"-p:BaseIntermediateOutputPath={obj}/", f"-p:IntermediateOutputPath={obj}/{key}/", "-o", str(out)], env=ENV, capture_output=True, text=True)
		if done.returncode != 0:
			raise SystemExit("fast_shot: shot/ did not build against " + str(bin_dir) + ":\n" + done.stdout[-3000:])
	return out / "FastShot.dll"


def farm(base: Path, dest: Path, overlays: list[Path], maps: set[str] | None = None, styles=None):
	"""dest as base made of symlinks, with every file of each overlay over it, maps/ cut to the pictures of `maps`'
	areas (None: all) and, with `styles`, ui/styles.json rewritten by it."""
	shutil.rmtree(dest, ignore_errors=True)
	dest.mkdir(parents=True)
	over = {}
	for o in overlays:
		for f in o.rglob("*"):
			if f.is_file() or f.is_symlink() and f.resolve().is_file():
				over[f.relative_to(o)] = f
	touched = {p for rel in over for p in rel.parents if p != Path(".")}
	if styles:
		touched.add(Path("ui"))
	if maps is not None:
		touched.add(Path("maps"))

	def fill(src: Path, rel: Path):
		for entry in src.iterdir():
			r = rel / entry.name
			if r == Path("maps") and maps is not None:
				(dest / r).mkdir()
				for f in entry.iterdir():
					if re.match(r"(.+?)(_above)?(@.+)?\.png$", f.name).group(1) in maps:
						(dest / r / f.name).symlink_to(f.resolve())
			elif r in touched and entry.is_dir():
				(dest / r).mkdir()
				fill(entry, r)
			else:
				(dest / r).symlink_to(entry.resolve())
	fill(base, Path("."))
	for rel, f in over.items():
		(dest / rel).parent.mkdir(parents=True, exist_ok=True)
		(dest / rel).unlink(missing_ok=True)
		(dest / rel).symlink_to(f.resolve())
	if styles:
		path = dest / "ui/styles.json"
		data = json.loads(path.read_text())
		styles(data)
		path.unlink()
		path.write_text(json.dumps(data, indent="\t"))


def data_dir(data: Path, overlays: list[Path], dest: Path) -> Path:
	"""The data directory, or a symlinked copy with the overlays over it (core beside it, as game.json's core_data
	finds it)."""
	if not overlays:
		return data
	farm(data, dest / data.name, overlays)
	core = dest / "core"
	core.unlink(missing_ok=True)
	core.symlink_to((data.parent / "core").resolve())
	return dest / data.name


def compare(a: Path, b: Path, tolerance: int) -> tuple[float, np.ndarray] | None:
	"""The share of pixels that differ by more than `tolerance` on a channel, and where."""
	if not a.exists() or not b.exists():
		return None
	x, y = (np.asarray(Image.open(p).convert("RGB")).astype(np.int16) for p in (a, b))
	if x.shape != y.shape:
		y = np.asarray(Image.open(b).convert("RGB").resize((x.shape[1], x.shape[0]), Image.NEAREST)).astype(np.int16)
	bad = np.abs(x - y).max(axis=2) > tolerance
	return float(bad.mean() * 100), bad


def sheet(orig: Path | None, remake: Path, d: np.ndarray | None, out: Path):
	"""original | remake | the remake dimmed with the differing pixels in red."""
	r = Image.open(remake).convert("RGB")
	o = Image.open(orig).convert("RGB").resize(r.size, Image.NEAREST) if orig else Image.new("RGB", r.size)
	marked = (np.asarray(r).astype(np.int16) // 3).astype(np.uint8)
	if d is not None:
		marked[d] = (255, 0, 0)
	w, h = r.size
	img = Image.new("RGB", (w * 3 + 8, h), (40, 40, 40))
	img.paste(o, (0, 0))
	img.paste(r, (w + 4, 0))
	img.paste(Image.fromarray(marked), (w * 2 + 8, 0))
	img.save(out)


def play(scenario: str, marks: list[str], args) -> int:
	runs = parity_runs(scenario)
	if args.run:
		runs = [Path(args.run) / scenario if (Path(args.run) / scenario).exists() else Path(args.run)]
	if not runs:
		print(f"{scenario}: no parity run with a remake.txt: play it once (tools/import/parity/gate.py {scenario}) or --learn {scenario}")
		return 1
	run = runs[0]
	script = run / "remake.txt"
	have = marks_of(script)
	missing = [m for m in marks if m not in have]
	if missing:
		print(f"{scenario}: no checkpoint {', '.join(missing)}; it has {', '.join(have)}")
		return 1
	seed, dev = scenario_options(scenario)
	out = Path(args.out) / scenario
	out.mkdir(parents=True, exist_ok=True)
	work = CACHE / "work" / scenario
	work.mkdir(parents=True, exist_ok=True)
	lines = script.read_text().splitlines()
	targets = {f"shots/{m}.remake.png": out / f"{m}.new.png" for m in marks}
	last = max(i for i, line in enumerate(lines) if line.startswith("shot ") and line.split()[1] in targets)
	# every other shot line becomes the one frame with no keys it plays
	cut = [(f"shot {targets[line.split()[1]]}" if line.split()[1] in targets else "wait 1") if line.startswith("shot ") else line for line in lines[:last + 1]]
	(work / "fast.txt").write_text("\n".join(cut) + "\n")
	parity = {}
	if (run / "remake.json").exists():
		parity = json.loads((run / "remake.json").read_text()).get("marks", {})
	orig_marks = json.loads((run / "orig.json").read_text()).get("marks", {}) if (run / "orig.json").exists() else {}
	areas = {parity[m]["area"] for m in marks if parity.get(m, {}).get("area")}
	assets_base = Path(args.assets)
	data = data_dir(Path(args.data), [Path(p) for p in args.data_overlay], work / "data")
	dll = fastshot_dll(Path(args.bin))
	styles = (lambda s: s.setdefault("params", {}).__setitem__("dev_draw", 0)) if dev else None
	for _ in range(2):
		assets = work / "assets"
		farm(assets_base, assets, [Path(p) for p in args.overlay], None if args.all_maps else areas, styles)
		shutil.rmtree(work / "saves", ignore_errors=True)
		started = time.time()
		cmd = ["dotnet", str(dll), "--bin", str(args.bin), "--script", str(work / "fast.txt"), "--frames", "2000000", "--data", str(data),
			"--assets", str(assets), "--saves", str(work / "saves"), "--seed", str(seed)] + (["--dev"] if dev else [])
		log = subprocess.run(cmd, env=ENV, capture_output=True, text=True, cwd=work)
		(work / "fast.log").write_text(log.stdout + log.stderr)
		seconds = time.time() - started
		found = dict(re.findall(r"fastshot: \S+/([^/\s]+)\.new\.png (.*)", log.stdout))
		seen = {m.group(1) for s in found.values() if (m := re.search(r"leader=(\S+) ", s))} - {"-"}
		if args.all_maps or seen <= areas or not any((assets_base / "maps").glob(f"{a}*.png") for a in seen - areas):
			break
		areas |= seen       # the checkpoint's area was not known or not the parity run's: again with its maps
	crash = re.search(r"FAIL: exception: (.{0,300})|Unhandled exception\. (.{0,300})", log.stdout + log.stderr)
	if crash or len(found) < len(marks):
		print(f"{scenario}: the run stopped before its checkpoints ({(crash.group(1) or crash.group(2)) if crash else 'see the log'}): {work / 'fast.log'}")
		return 1
	print(f"{scenario}: played {re.search(r'fastshot: (\d+) frames', log.stdout).group(1)} frames in {seconds:.1f} s (script {script}; log {work / 'fast.log'})")
	for m in marks:
		new, cur, prev = out / f"{m}.new.png", out / f"{m}.remake.png", out / f"{m}.prev.png"
		before = compare(cur, new, 0)
		if cur.exists() and before and before[0] > 0:
			shutil.move(cur, prev)
		shutil.move(new, cur)
		orig = orig_shot(scenario, m)
		if orig:
			shutil.copy(orig, out / f"{m}.orig.png")
		vs = compare(out / f"{m}.orig.png", cur, TOLERANCE) if orig else None
		sheet(out / f"{m}.orig.png" if orig else None, cur, vs[1] if vs else None, out / f"{m}.diff.png")
		state = re.match(r"screen=(?P<screen>\S+) mode=(?P<mode>\S+) leader=(?P<leader>.*?) windows=", found[m]).groupdict()
		want = parity.get(m, {})
		where = f"{state.get('screen')} {state.get('leader')}"
		then = f"{want.get('screen')} {want.get('area') or '-'} {' '.join(map(str, (want.get('leader') or {}).get('cell', [])))}".strip() if want else "-"
		# the same screen, area and window names as the parity run found there (a layout change moves windows, not names)
		state["windows"] = re.search(r" windows=(.*)$", found[m]).group(1)
		names = sorted({w.split()[0] for w in state["windows"].split(", ") if w.strip() and w != "-"})
		same = state["screen"] == want.get("screen") and (want.get("area") or "-") == state["leader"].split()[0] and (
			"windows_named" not in want or names == sorted({w[0] for w in want["windows_named"]}))
		route = "" if not want or same else f"  OFF ROUTE: not where the parity run was (windows {' '.join(names) or '-'}); --learn {scenario}"
		print(f"  {m}: {cur}")
		print(f"    vs original: {f'{vs[0]:.2f}% of pixels differ' if vs else 'no recorded original shot'}"
			+ (f"; the original: {orig_marks.get(m, {}).get('mode', '?')}" if orig_marks else ""))
		print(f"    vs previous: {f'{before[0]:.2f}% of pixels changed, {prev}' if before and before[0] > 0 else 'unchanged' if before else 'no previous shot'}")
		print(f"    sheet: {out / f'{m}.diff.png'}")
		print(f"    at: {where} | parity remake: {then}{route}")
	return 0


def learn(scenario: str, args) -> int:
	"""The parity tool's two headless passes on this build and data, into CACHE/runs (map pictures left out)."""
	runs = [r for r in parity_runs(scenario) if r.parent.parent != CACHE] or sorted((PARITY / "source-material/import/parity/builds").glob(f"*/runs/{scenario}"))
	src = next((r for r in runs if (r / "orig.json").exists()), None)
	if src is None:
		print(f"{scenario}: no parity run with the original's orig.json to learn from (play it once with tools/import/parity/gate.py)")
		return 1
	snap = CACHE / "snap"
	shutil.rmtree(snap, ignore_errors=True)
	snap.mkdir(parents=True)
	(snap / "bin").symlink_to(Path(args.bin).resolve())
	data = data_dir(Path(args.data), [Path(p) for p in args.data_overlay], CACHE / "work/learn_data")
	(snap / "data").mkdir()
	(snap / "data/game_full").symlink_to(data.resolve())
	(snap / "data/core").symlink_to((data.parent / "core").resolve())
	farm(Path(args.assets), snap / "assets", [Path(p) for p in args.overlay], set())
	dest = CACHE / "runs" / scenario
	shutil.rmtree(dest, ignore_errors=True)
	(dest / "shots").mkdir(parents=True)
	shutil.copy(src / "orig.json", dest / "orig.json")
	for f in (src / "shots").glob("*.orig.png"):
		shutil.copy(f, dest / "shots" / f.name)
	started = time.time()
	done = subprocess.run([sys.executable, "-I", str(PARITY / "tools/import/parity/remake.py"), scenario, "--out", str(CACHE / "runs"), "--snap", str(snap)],
		env=ENV, capture_output=True, text=True)
	print(done.stdout.strip() + ("\n" + done.stderr.strip() if done.stderr.strip() else ""))
	print(f"{scenario}: learned in {time.time() - started:.0f} s -> {dest / 'remake.txt'} (fast_shot now plays it before the parity runs)")
	return done.returncode


def main():
	ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
	ap.add_argument("checkpoints", nargs="*", help="SCENARIO/MARK; several marks of one scenario play in one run")
	ap.add_argument("--list", nargs="?", const="", metavar="SCENARIO", help="the scenarios and their checkpoints")
	ap.add_argument("--learn", metavar="SCENARIO", help="learn the scenario's presses again on this build and data")
	ap.add_argument("--bin", default=str(BIN), help="the sample build (its Psiv.Sample.dll)")
	ap.add_argument("--data", default=str(TREE / "source-material/import/game_full"))
	ap.add_argument("--assets", default=str(TREE / "source-material/import/assets_full"))
	ap.add_argument("--overlay", action="append", default=[], help="a directory whose files go over the asset directory")
	ap.add_argument("--data-overlay", action="append", default=[], help="a directory whose files go over the data directory")
	ap.add_argument("--run", help="a parity runs directory (or one scenario's run) to take the script from")
	ap.add_argument("--all-maps", action="store_true", help="every map picture (a checkpoint that draws another area's)")
	ap.add_argument("--out", default=str(CACHE / "shots"))
	args = ap.parse_args()
	if args.list is not None:
		names = [args.list] if args.list else sorted({p.name for p in (PARITY / "source-material/import/parity/builds").glob("*/runs/*") if p.is_dir()})
		for name in names:
			runs = parity_runs(name)
			if runs:
				print(f"{name}: {' '.join(m + ('' if orig_shot(name, m) else '(no original shot)') for m in marks_of(runs[0] / 'remake.txt'))}")
		return 0
	if args.learn:
		return learn(args.learn, args)
	if not args.checkpoints:
		ap.error("name a checkpoint: SCENARIO/MARK (--list shows them)")
	wanted = {}
	for c in args.checkpoints:
		scenario, _, mark = c.partition("/")
		wanted.setdefault(scenario, []).append(mark)
	return max(play(s, m, args) for s, m in wanted.items())


if __name__ == "__main__":
	sys.exit(main())
