#!/usr/bin/env python3
"""Writes the asset directory reveal_start.txt plays: a copy of BASE (the test assets) whose dialogue layout (EXPORT's
built-in one) has `reveal_start` "at_once", so a line's first character shows as its reveal starts.

Usage: make_reveal_start_assets.py EXPORT BASE OUT
"""

import json
import shutil
import sys
from pathlib import Path


def main():
	export, base, out = (Path(a) for a in sys.argv[1:4])
	if out.exists():
		shutil.rmtree(out)
	shutil.copytree(base, out)
	dialogue = json.loads((export / "ui" / "dialogue.json").read_text())
	dialogue["params"] = dict(dialogue.get("params", {}), reveal_start="at_once")
	(out / "ui").mkdir(parents=True, exist_ok=True)
	(out / "ui" / "dialogue.json").write_text(json.dumps(dialogue, indent="\t", ensure_ascii=False) + "\n")


if __name__ == "__main__":
	main()
