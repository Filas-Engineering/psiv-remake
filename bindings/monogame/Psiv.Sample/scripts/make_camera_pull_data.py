#!/usr/bin/env python3
"""Copies the placeholder data for small_camera_pull.txt with one more event, `camera_pull_warp`: a script's warp
within Saltgrass to the lamplighter's door.

Usage: make_camera_pull_data.py GAME_DATA CORE_DATA OUT

OUT gets game/data and core/data side by side, where game.json's core_data looks.
"""

import json
import shutil
import sys
from pathlib import Path

EVENTS = """# A script's warp within the area the party is in (small_camera_pull.txt).

event camera_pull_warp unskippable
	warp saltgrass lamplighter_front
end
"""


def main():
	game, core, out = (Path(a) for a in sys.argv[1:4])
	shutil.rmtree(out, ignore_errors=True)
	shutil.copytree(game, out / "game" / "data")
	shutil.copytree(core, out / "core" / "data")
	data = out / "game" / "data"
	(data / "events" / "camera_pull.ev").write_text(EVENTS)
	path = data / "game.json"
	g = json.loads(path.read_text())
	g["events"].append("events/camera_pull.ev")
	path.write_text(json.dumps(g, indent="\t", ensure_ascii=False) + "\n")


if __name__ == "__main__":
	main()
