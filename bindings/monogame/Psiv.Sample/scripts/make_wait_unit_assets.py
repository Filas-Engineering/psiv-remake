#!/usr/bin/env python3
"""Writes the asset directory wait_unit.txt plays: a copy of BASE (the test assets) whose styles (EXPORT's built-in
ones) have the timing `wait_unit_us` 32000, so a `{wait:N}` holds the reveal N times 32 ms instead of wait_unit_ms.

Usage: make_wait_unit_assets.py EXPORT BASE OUT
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
	styles = json.loads((export / "ui" / "styles.json").read_text())
	styles["timings"] = dict(styles.get("timings", {}), wait_unit_us=32000)
	(out / "ui").mkdir(parents=True, exist_ok=True)
	(out / "ui" / "styles.json").write_text(json.dumps(styles, indent="\t", ensure_ascii=False) + "\n")


if __name__ == "__main__":
	main()
