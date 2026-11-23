#!/usr/bin/env python3
"""convert_ui.py alone, into a staging directory, in a tenth of a second: what changed in the layout files, then the
checkpoints with the staged files over the asset directory.

	~/.psiv-venv/bin/python -I tools/import/fast/fast_ui.py [SCENARIO/MARK ...] [--converter FILE] [--lines N]

Writes CACHE/ui_stage/ui/*.json (CACHE is source-material/import/fast) with the converter given (default PSIV_TREE's
tools/import/convert_ui.py, on that tree's original-ui.json and audio catalog), prints a diff of every layout file
that differs from the asset directory's (the build's output: a snapshot test of the converter with no run at all), then
plays the checkpoints named with fast_shot.py --overlay CACHE/ui_stage. The asset directory itself is not touched; a
full build_all.py run writes the same files there.
"""
import argparse
import difflib
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fast_shot  # noqa: E402

STAGE = fast_shot.CACHE / "ui_stage"


def main():
	ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
	ap.add_argument("checkpoints", nargs="*", help="SCENARIO/MARK, played with the staged layout files")
	ap.add_argument("--converter", default=str(fast_shot.TREE / "tools/import/convert_ui.py"))
	ap.add_argument("--tree", default=str(fast_shot.TREE), help="the tree whose source-material/import/ui and audio the converter reads")
	ap.add_argument("--assets", default=str(fast_shot.TREE / "source-material/import/assets_full"), help="the asset directory to compare with and lay the files over")
	ap.add_argument("--bin", default=str(fast_shot.BIN), help="the sample build; its source's ui/ is the converter's --builtin")
	ap.add_argument("--lines", type=int, default=60, help="diff lines shown per file")
	args, rest = ap.parse_known_args()
	tree, assets = Path(args.tree), Path(args.assets)
	# convert_ui.py reads only the built-in panels.json from --builtin: the sample embeds its source's ui/ files as they are
	builtin = fast_shot.CACHE / "builtin"
	source_ui = Path(args.bin).resolve().parents[2] / "ui"
	shutil.rmtree(builtin, ignore_errors=True)
	builtin.mkdir(parents=True)
	(builtin / "ui").symlink_to(source_ui)
	shutil.rmtree(STAGE, ignore_errors=True)
	(STAGE / "pictures").mkdir(parents=True)
	if (assets / "pictures/panel_values.json").exists():
		(STAGE / "pictures/panel_values.json").symlink_to((assets / "pictures/panel_values.json").resolve())
	done = subprocess.run([sys.executable, "-I", args.converter, "--builtin", str(builtin), "--ui", str(tree / "source-material/import/ui"),
		"--audio", str(tree / "source-material/import/audio"), "-o", str(STAGE)], capture_output=True, text=True)
	print((done.stdout + done.stderr).strip())
	if done.returncode != 0:
		return done.returncode
	changed = 0
	for new in sorted((STAGE / "ui").glob("*.json")):
		old = assets / "ui" / new.name
		a = old.read_text().splitlines() if old.exists() else []
		b = new.read_text().splitlines()
		if a == b:
			continue
		changed += 1
		diff = list(difflib.unified_diff(a, b, f"assets/ui/{new.name}", f"staged/ui/{new.name}", n=2, lineterm=""))
		plus, minus = sum(1 for d in diff if d.startswith("+") and not d.startswith("+++")), sum(1 for d in diff if d.startswith("-") and not d.startswith("---"))
		print(f"ui/{new.name}: +{plus} -{minus}" + ("" if old.exists() else " (new file)"))
		print("\n".join(diff[:args.lines]) + (f"\n... {len(diff) - args.lines} more diff lines" if len(diff) > args.lines else ""))
	print(f"fast_ui: {changed} layout files differ from {assets / 'ui'}; staged in {STAGE / 'ui'}", flush=True)
	if args.checkpoints:
		return subprocess.run([sys.executable, "-I", str(HERE / "fast_shot.py"), *args.checkpoints, "--overlay", str(STAGE), "--assets", str(assets), "--bin", args.bin, *rest]).returncode
	return 0


if __name__ == "__main__":
	sys.exit(main())
