"""Plays parity scenarios on the original and the remake, compares them and writes the report.

    ~/tools/venv/bin/python -I tools/import/parity/run.py [SCENARIO ...] [--window] [--snapshot] [--skip-orig]

With no scenario, every file of tools/import/parity/scenarios/ in name order. `--snapshot` first copies the sample's
build and the converted data to source-material/import/parity/snap, so a rebuild by another session does not change a
run halfway (build the sample before: `make -C bindings build/libpsiv_session.dylib && dotnet build monogame/Psiv.Sample`).
`--window` also plays each final script in a window for the screenshots; a window run takes the scene's real time.
Outputs: source-material/import/parity/runs/SCENARIO/ and source-material/import/parity/REPORT.md.
"""
import argparse
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
import compare  # noqa: E402
import remake  # noqa: E402


def snapshot(snap: Path):
	snap.mkdir(parents=True, exist_ok=True)
	subprocess.run(["rsync", "-a", "--delete", "--exclude", "saves", str(ROOT / "bindings/monogame/Psiv.Sample/bin/Debug/net10.0") + "/", str(snap / "bin") + "/"], check=True)
	(snap / "data").mkdir(exist_ok=True)
	for name in ("game_full", "core"):
		subprocess.run(["rsync", "-a", "--delete", str(ROOT / "source-material/import" / name), str(snap / "data") + "/"], check=True)
	link = snap / "assets"
	if not link.exists():
		link.symlink_to(ROOT / "source-material/import/assets_full")


def main():
	ap = argparse.ArgumentParser()
	ap.add_argument("scenarios", nargs="*")
	ap.add_argument("--out", default=str(ROOT / "source-material/import/parity"))
	ap.add_argument("--window", action="store_true")
	ap.add_argument("--snapshot", action="store_true")
	ap.add_argument("--skip-orig", action="store_true", help="keep each scenario's orig.json")
	ap.add_argument("--compare-only", action="store_true")
	ap.add_argument("--snap", help="the snapshot directory to play (default: OUT/snap)")
	ap.add_argument("--no-report", action="store_true")
	ap.add_argument("--classic", action="store_true", help="the remake's scripted keys through the sample's classic field input (default: as a pressed key, `fieldinput realtime`)")
	args = ap.parse_args()
	out = Path(args.out).resolve()
	snap = Path(args.snap) if args.snap else out / "snap"
	if args.snapshot or not snap.exists():
		snapshot(snap)
	names = args.scenarios or sorted(p.stem for p in (HERE / "scenarios").glob("*.txt"))
	for name in names:
		if not args.compare_only:
			if not (args.skip_orig and (out / "runs" / name / "orig.json").exists()):
				# the core is one per process
				subprocess.run([sys.executable, "-I", str(HERE / "orig.py"), name, "--out", str(out / "runs")], check=True)
			remake.play(name, out / "runs", snap, args.window, classic=args.classic)
		cmp = compare.Compare(name, out / "runs")
		found = cmp.run()
		print(f"{name}: {len(found)} differences")
		# where each checkpoint found the two games: the quickest way to see a scenario that went off its route
		for mark in cmp.o.d["marks_order"]:
			a, b = cmp.o.d["marks"][mark], cmp.r.d["marks"].get(mark, {})
			print(f"  {mark}: original {a['mode']} {a.get('area')} {a.get('leader', {}).get('cell')} | remake {b.get('mode')} {b.get('area')} {b.get('leader', {}).get('cell')}")
	if not args.no_report:
		subprocess.run([sys.executable, "-I", str(HERE / "report.py"), "--out", str(out)], check=True)


if __name__ == "__main__":
	main()
