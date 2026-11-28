#!/usr/bin/env python3
"""Copies the placeholder data with two more events: `camera_pull_warp`, a script's warp within Saltgrass to the
lamplighter's door (small_camera_pull.txt), and `tint_pulse`, a yellow tint fading halfway up and back, then a white one over a black
fade (tint_fade.txt).

Usage: make_scene_extras_data.py GAME_DATA CORE_DATA OUT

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

# A tint added over the scene, halfway up and back, then a white tint over a black fade, which the tint leaves black
# (tint_fade.txt).

event tint_pulse unskippable
	fade out 0.5 tint 255 255 0 to 0.5
	wait 0.5
	fade in 0.5 tint 255 255 0 to 0.5
	wait 0.5
	fade out 0.25
	fade out 0.5 tint 255 255 255
	fade in 0.5 tint 255 255 255
	wait 0.5
	fade in 0.25
end
"""


def main():
	game, core, out = (Path(a) for a in sys.argv[1:4])
	shutil.rmtree(out, ignore_errors=True)
	shutil.copytree(game, out / "game" / "data")
	shutil.copytree(core, out / "core" / "data")
	data = out / "game" / "data"
	(data / "events" / "scene_extras.ev").write_text(EVENTS)
	path = data / "game.json"
	g = json.loads(path.read_text())
	g["events"].append("events/scene_extras.ev")
	path.write_text(json.dumps(g, indent="\t", ensure_ascii=False) + "\n")


if __name__ == "__main__":
	main()
