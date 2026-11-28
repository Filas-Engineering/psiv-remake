#!/usr/bin/env python3
"""Writes the asset directory blink_origin.txt plays: a copy of BASE (the test assets) whose title layout (EXPORT's
built-in one) has a window with a pointer in a cursor style that blinks from its window's showing (`blink_origin`
"window"): hidden 240 ms first, then shown 400 ms (`blink_shown_ms`), and so on.

Usage: make_blink_origin_assets.py EXPORT BASE OUT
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
	(out / "ui").mkdir(parents=True, exist_ok=True)
	styles = json.loads((export / "ui" / "styles.json").read_text())
	styles["cursors"] = dict(styles.get("cursors", {}), from_window={"type": "generated", "size": 12, "color": "accent", "blink_ms": 240,
		"blink_shown_ms": 400, "blink_origin": "window"})
	(out / "ui" / "styles.json").write_text(json.dumps(styles, indent="\t", ensure_ascii=False) + "\n")
	title = json.loads((export / "ui" / "title.json").read_text())
	title["windows"].append({"name": "blink", "x": 8, "y": 8, "w": 40, "h": 40,
		"elements": [{"type": "pointer", "cursor": "from_window", "x": 4, "y": 4, "size": 12}]})
	(out / "ui" / "title.json").write_text(json.dumps(title, indent="\t", ensure_ascii=False) + "\n")


if __name__ == "__main__":
	main()
