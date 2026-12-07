#!/usr/bin/env python3
"""Writes the asset directory figure_wave.txt plays: the placeholder export with a battle animation file whose intro
step waves the enemies' figures (a `wave` track): 8 pixels each way along a 16-row wave that moves a wave every 30
frames, on the 16 rows above each figure's ground line only, full for 20 frames and then down to nothing at frame 60.

Usage: make_figure_wave_assets.py EXPORT OUT
"""

import json
import shutil
import sys
from pathlib import Path


def main():
	export, out = (Path(a) for a in sys.argv[1:3])
	if out.exists():
		shutil.rmtree(out)
	shutil.copytree(export, out)
	wave = {"type": "wave", "on": "enemies", "at": 0, "length": 60, "amplitude": 8, "wavelength": 16, "period": 30, "phase": 0.25,
		"band": 1, "decay": "linear", "hold": 20, "rows": [[-16, 0]]}
	doc = {"version": 1, "scripts": {"test.wave": {"length": 60, "tracks": [wave]}}, "select": {"step:intro": "test.wave"}}
	(out / "battle_animation.json").write_text(json.dumps(doc, indent="\t") + "\n")
	manifest = json.loads((out / "assets.json").read_text())
	manifest["battle_animation"] = "battle_animation.json"
	(out / "assets.json").write_text(json.dumps(manifest, indent="\t") + "\n")


if __name__ == "__main__":
	main()
