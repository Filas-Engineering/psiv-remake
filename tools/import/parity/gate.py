"""The parity gate: every scenario against one build, results by difference id, a ratchet against a baseline.

    ~/tools/venv/bin/python -I tools/import/parity/gate.py [SCENARIO ...] [--build DIR] [--data DIR] [--assets DIR] [--label NAME]
        [--window] [--classic] [--jobs N] [--accept] [--baseline FILE] [--out DIR]

`--build` is a worktree (its bindings/monogame/Psiv.Sample/bin/Debug/net10.0 is taken) or a directory that holds
Psiv.Sample.dll; default this tree. Build it first: `make -C bindings build/libpsiv_session.dylib && dotnet build
monogame/Psiv.Sample`. `--data` is a converted game directory (default this tree's source-material/import/game_full,
with `core` beside it), `--assets` its asset directory (default this tree's assets_full). Build and data are copied to OUT/builds/LABEL/snap before anything plays, so a rebuild by
another session does not change a run halfway; LABEL defaults to the build directory's name.

Written under OUT (default source-material/import/parity):

    results.json    {"label", "build", "scenarios": {name: {...}}, "checks": {id: {"status": "pass" | "fail", "check",
                    "scenario", and for a failure "owner", "severity", "title"}}}
    SUMMARY.md      counts, what changed against the baseline, the distinct differences
    builds/LABEL/   the snapshot, runs/SCENARIO/ (logs, shots, findings.json, checks.json) and REPORT.md
    baseline.json   {"labels": {LABEL or LABEL+window: {"passing": [ids], "failing": {id: {...}}}}}; written only with --accept

Exit status: 1 when a check that passes in the baseline no longer does (it fails, or was not made), 2 when a scenario
could not be played, else 0. With no baseline for the label nothing is compared; `--accept` writes one, and only from a run in which every scenario played to its end.
A check's id is SCENARIO/CHECK/KEY, the key a checkpoint's or a stretch's name: the same difference has the same id
on every run. Owners and severities come from the rules of causes.py.
"""
import argparse
import json
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ORDER = ["blocker", "major", "minor", "cosmetic"]


def git_head(path: Path) -> str:
	out = subprocess.run(["git", "-C", str(path), "log", "-1", "--format=%h %s"], capture_output=True, text=True)
	return out.stdout.strip()[:100] if out.returncode == 0 else "-"


def snapshot(build: Path, data: Path, assets: Path, snap: Path) -> dict:
	bin_dir = build if (build / "Psiv.Sample.dll").exists() else build / "bindings/monogame/Psiv.Sample/bin/Debug/net10.0"
	if not (bin_dir / "Psiv.Sample.dll").exists():
		raise SystemExit(f"no Psiv.Sample.dll under {build}: build the sample there first")
	(snap / "data").mkdir(parents=True, exist_ok=True)
	subprocess.run(["rsync", "-a", "--delete", "--exclude", "saves", f"{bin_dir}/", f"{snap / 'bin'}/"], check=True)
	subprocess.run(["rsync", "-a", "--delete", str(data), str(snap / "data") + "/"], check=True)
	subprocess.run(["rsync", "-a", "--delete", str(data.parent / "core"), str(snap / "data") + "/"], check=True)
	if data.name != "game_full":
		(snap / "data/game_full").unlink(missing_ok=True)
		(snap / "data/game_full").symlink_to(data.name)
	# The assets are copied too (about a gigabyte, unchanged files are skipped the next time): a converter run by
	# another session rewrites the asset directory in place, and a sample that starts meanwhile finds files missing.
	pinned = snap / "assets"
	if pinned.is_symlink():
		pinned.unlink()
	subprocess.run(["rsync", "-a", "--delete", f"{assets}/", f"{pinned}/"], check=True)
	dll = bin_dir / "Psiv.Sample.dll"
	return {"path": str(bin_dir), "built": time.strftime("%Y-%m-%d %H:%M", time.localtime(dll.stat().st_mtime)), "head": git_head(build),
		"data": str(data), "data_written": time.strftime("%Y-%m-%d %H:%M", time.localtime((data / "game.json").stat().st_mtime))}


def play(name: str, base: Path, window: bool, compare_only: bool = False, classic: bool = False) -> tuple[str, int, str]:
	cmd = [sys.executable, "-I", str(HERE / "run.py"), name, "--out", str(base), "--snap", str(base / "snap"), "--no-report"]
	cmd += ["--compare-only"] if compare_only else ["--window"] if window else []
	cmd += ["--classic"] if classic else []
	done = subprocess.run(cmd, capture_output=True, text=True)
	(base / "runs").mkdir(parents=True, exist_ok=True)
	(base / "runs" / f"{name}.gate.log").write_text(done.stdout + done.stderr)
	return name, done.returncode, done.stdout


def main():
	ap = argparse.ArgumentParser()
	ap.add_argument("scenarios", nargs="*")
	ap.add_argument("--build", default=str(ROOT))
	ap.add_argument("--data", default=str(ROOT / "source-material/import/game_full"))
	ap.add_argument("--assets", default=str(ROOT / "source-material/import/assets_full"))
	ap.add_argument("--label")
	ap.add_argument("--out", default=str(ROOT / "source-material/import/parity"))
	ap.add_argument("--baseline")
	ap.add_argument("--window", action="store_true", help="also play each scenario in a window, for the screenshot checks (real time)")
	ap.add_argument("--jobs", type=int, default=4)
	ap.add_argument("--accept", action="store_true", help="write this run as the label's baseline")
	ap.add_argument("--accept-results", help="write a saved results.json of a complete run as the baseline of its line (LABEL, +window, +classic as given) and stop")
	ap.add_argument("--keep-snapshot", action="store_true", help="play the label's snapshot as it is")
	ap.add_argument("--classic", action="store_true", help="scripted keys through the sample's classic field input (its own baseline line)")
	ap.add_argument("--compare-only", action="store_true", help="play nothing: compare the label's last runs again (after a change to the checks)")
	ap.add_argument("--hold", default="", help="scenarios (comma-separated) that a known fault blocks: an accepted baseline keeps its old word for them, "
		"and what they lose does not fail the gate")
	args = ap.parse_args()
	out, build = Path(args.out).resolve(), Path(args.build).resolve()
	label = args.label or (build.name if build != ROOT else "import")
	line = label + ("+window" if args.window else "") + ("+classic" if args.classic else "")       # checkpoints read pixels with screenshots and probes without: two baselines
	base = out / "builds" / label
	if args.accept_results:
		# a run whose results were kept aside (the headless run, before a window run played over its folders)
		kept = json.loads(Path(args.accept_results).read_text())
		bad = sorted(n for n, sc in kept["scenarios"].items() if sc["status"] != "played" or sc.get("crash") or not sc.get("reached_end"))
		if bad or kept["label"] != label:
			raise SystemExit(f"not accepted: {'label ' + kept['label'] if kept['label'] != label else 'did not play to the end: ' + ', '.join(bad)}")
		path = Path(args.baseline) if args.baseline else out / "baseline.json"
		store = json.loads(path.read_text()) if path.exists() else {"labels": {}}
		before = store["labels"].get(line, {"passing": [], "failing": {}})
		held = {n for n in args.hold.split(",") if n}
		free = {i: c for i, c in kept["checks"].items() if i.split("/")[0] not in held}
		skip = {i for i, c in free.items() if c["status"] == "skip"}
		store["labels"][line] = {"accepted": kept["generated"], "build": kept["build"],
			"passing": sorted({i for i, c in free.items() if c["status"] == "pass"} | (skip & set(before["passing"]))
				| {i for i in before["passing"] if i.split("/")[0] in held}),
			"failing": {i: {k: c[k] for k in ("check", "owner", "severity", "title")} for i, c in free.items() if c["status"] == "fail"}
				| {i: c for i, c in before["failing"].items() if i in skip or i.split("/")[0] in held}}
		path.write_text(json.dumps(store, indent="\t"))
		print(f"gate: baseline of {line} written from {args.accept_results}: {len(store['labels'][line]['passing'])} pass, {len(store['labels'][line]['failing'])} fail")
		return
	if args.keep_snapshot and (base / "snap/build.json").exists():
		info = json.loads((base / "snap/build.json").read_text())
	else:
		info = snapshot(build, Path(args.data).resolve(), Path(args.assets).resolve(), base / "snap")
		(base / "snap/build.json").write_text(json.dumps(info))
	names = args.scenarios or sorted(p.stem for p in (HERE / "scenarios").glob("*.txt"))
	started = time.time()
	with ThreadPoolExecutor(max_workers=min(args.jobs, 4) if args.window else args.jobs) as pool:
		played = list(pool.map(lambda n: play(n, base, args.window, args.compare_only, args.classic), names))
	scenarios, checks = {}, {}
	for name, rc, _ in played:
		path = base / "runs" / name / "checks.json"
		if rc != 0 or not path.exists():
			scenarios[name] = {"status": "error", "log": str(base / "runs" / f"{name}.gate.log")}
			continue
		mine = json.loads(path.read_text())
		for i, c in mine.items():
			checks[i] = dict(c, scenario=name)
		count = Counter(c["status"] for c in mine.values())
		remake = json.loads((base / "runs" / name / "remake.json").read_text())
		scenarios[name] = {"status": "played", "pass": count["pass"], "fail": count["fail"], "reached_end": remake.get("reached_end", True), "crash": remake.get("crash"),
			"screenshots": bool(list((base / "runs" / name / "shots").glob("*.remake.png")))}
	subprocess.run([sys.executable, "-I", str(HERE / "report.py"), "--out", str(base)], check=False, capture_output=True)
	results = {"label": label, "build": info, "generated": time.strftime("%Y-%m-%d %H:%M"), "seconds": round(time.time() - started),
		"scenarios": scenarios, "checks": checks}
	partial = bool(args.scenarios)
	if not partial:
		(out / "results.json").write_text(json.dumps(results, indent="\t"))

	# the ratchet
	path = Path(args.baseline) if args.baseline else out / "baseline.json"
	store = json.loads(path.read_text()) if path.exists() else {"labels": {}}
	old = store["labels"].get(line)
	passing = sorted(i for i, c in checks.items() if c["status"] == "pass")
	failing = {i: {k: c[k] for k in ("check", "owner", "severity", "title")} for i, c in checks.items() if c["status"] == "fail"}
	# a check that could not be compared in this run ("skip") is neither: it keeps the baseline's word
	skipped = {i: c["title"] for i, c in checks.items() if c["status"] == "skip"}
	played_names = {n for n, s in scenarios.items() if s["status"] == "played"}
	lost = fixed = new = blocked = []
	held = {n for n in args.hold.split(",") if n}
	if old:
		scope = lambda i: not partial or i.split("/")[0] in names
		lost = sorted(i for i in old["passing"] if scope(i) and i not in passing and i not in skipped and i.split("/")[0] not in held)
		blocked = sorted(i for i in old["passing"] if scope(i) and i not in passing and i not in skipped and i.split("/")[0] in held)
		fixed = sorted(i for i in old["failing"] if i in passing)
		new = sorted(i for i in failing if i not in old["failing"] and i not in old["passing"])
	errors = sorted(n for n, s in scenarios.items() if s["status"] == "error")
	# a baseline is only taken from a run in which every scenario played to its end
	broken = errors + sorted(n for n, s in scenarios.items() if s["status"] == "played" and (s.get("crash") or not s.get("reached_end")))
	accepted = args.accept and not broken and not partial
	if args.accept and not accepted:
		print(f"gate: not accepted as a baseline: {'a partial run' if partial else 'did not play to the end: ' + ', '.join(broken)}", file=sys.stderr)
	if accepted:
		kept_pass = set(skipped) & set(old["passing"]) if old else set()
		mine = lambda i: i.split("/")[0] not in held       # noqa: E731
		store["labels"][line] = {"accepted": results["generated"], "build": info,
			"passing": sorted({i for i in passing if mine(i)} | {i for i in kept_pass if mine(i)} | ({i for i in old["passing"] if not mine(i)} if old else set())),
			"failing": {i: c for i, c in failing.items() if mine(i)} | ({i: c for i, c in old["failing"].items() if i in skipped or not mine(i)} if old else {})}
		path.write_text(json.dumps(store, indent="\t"))

	groups = {}
	for i, c in failing.items():
		groups.setdefault((c["check"], c["title"], c["owner"], c["severity"]), []).append(i)
	ranked = sorted(groups.items(), key=lambda g: (ORDER.index(g[0][3]), -len(g[1])))
	sev, own = Counter(c["severity"] for c in failing.values()), Counter(c["owner"] for c in failing.values())
	L = [f"# Parity gate: {line}", "",
		f"* Build: `{info['path']}` (built {info['built']}; {info['head']}). Data: `{info['data']}` (written {info['data_written']}).",
		f"* {len(played_names)} of {len(names)} scenarios played in {results['seconds']} s" + (f"; **could not play: {', '.join(errors)}**" if errors else "") +
		("" if all(s.get("screenshots") for s in scenarios.values() if s["status"] == "played") else "; headless (no screenshot checks) for some or all: run with `--window`") + ".",
		f"* Checks: {len(passing)} pass, {len(failing)} fail ({', '.join(f'{sev[s]} {s}' for s in ORDER if sev[s])}); by owner: {', '.join(f'{n} {o}' for o, n in own.most_common())}.", ""]
	if old:
		L += [f"## Against the baseline of {old['accepted']}", "",
			f"* Passing before: {len(old['passing'])}. No longer passing: **{len(lost)}**. Fixed since: {len(fixed)}. New failing checks (not in the baseline at all): {len(new)}.", ""]
		for title, ids in (("No longer passing (the gate fails on these)", lost), ("Fixed", fixed), ("New failing checks", new)):
			if ids:
				L += [f"### {title}", ""] + [f"* `{i}`" + (f": {checks[i]['title']} ({checks[i]['owner']}, {checks[i]['severity']})" if checks.get(i, {}).get("status") == "fail"
					else "" if i in checks else ": the check was not made") for i in ids[:60]] + ([f"* and {len(ids) - 60} more"] if len(ids) > 60 else []) + [""]
	else:
		L += [f"No baseline for `{line}` in `{path}`: nothing compared. `--accept` writes this run as the baseline.", ""]
	if held:
		L += [f"## Held: {', '.join(sorted(held))} (a known fault blocks them; the baseline keeps its old word)", "",
			f"* {len(blocked)} checks of theirs that passed in the baseline do not now" + (": " + ", ".join(f"`{i}`" for i in blocked[:30]) if blocked else "") + ".", ""]
	if skipped:
		L += ["## Not comparable in this run (the baseline's word is kept)", ""] + [f"* `{i}`: {why}" for i, why in sorted(skipped.items())] + [""]
	L += ["## Scenarios", "", "| Scenario | Pass | Fail | Reached its end |", "| --- | --- | --- | --- |"]
	L += [f"| `{n}` | {s.get('pass', '-')} | {s.get('fail', '-')} | {'yes' if s.get('reached_end') else '**no**' if s['status'] == 'played' else '**not played**'} |" for n, s in scenarios.items()]
	crashes = sorted({s["crash"] for s in scenarios.values() if s.get("crash")})
	if crashes:
		L += ["", "**The sample stopped with an exception** (build and data do not fit, or a crash): " + " / ".join(f"`{c}`" for c in crashes)]
	L += ["", "## Distinct differences", "", "| Severity | Owner | Check | Difference | Checks failing | Scenarios |", "| --- | --- | --- | --- | --- | --- |"]
	L += [f"| {sv} | {ow} | `{ck}` | {title} | {len(ids)} | {', '.join(sorted({i.split('/')[0] for i in ids}))} |" for (ck, title, ow, sv), ids in ranked]
	L += ["", f"Details, causes and sheets: `{base / 'REPORT.md'}`."]
	(out / ("SUMMARY.md" if not partial else "SUMMARY.partial.md")).write_text("\n".join(L) + "\n")
	print("\n".join(L[:14]))
	print(f"gate: {len(passing)} pass, {len(failing)} fail, {len(lost)} no longer passing, {len(fixed)} fixed, {len(new)} new" +
		("; baseline written" if accepted else ""))
	if lost and not accepted:
		sys.exit(1)
	if errors:
		sys.exit(2)


if __name__ == "__main__":
	main()
