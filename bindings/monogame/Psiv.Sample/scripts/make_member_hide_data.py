#!/usr/bin/env python3
"""Copies the placeholder data for member_hide.txt: a scene that hides a party member and shows it again.

* the tide chart (`tidewater_chart`) hides the mystic once it has spoken by the chart and shows it again once the medic
  has spoken, so the sample must leave the mystic out of the frames between and draw it where it stood after.

Usage: make_member_hide_data.py GAME_DATA CORE_DATA OUT
OUT gets game/data and core/data side by side, where game.json's core_data looks.
"""

import shutil
import sys
from pathlib import Path


def main():
	game, core, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
	shutil.rmtree(out, ignore_errors=True)
	shutil.copytree(game, out / "game/data")
	shutil.copytree(core, out / "core/data")
	events = out / "game/data/events/tidewater.ev"
	text = events.read_text()
	for line, after in (("\tsay mystic @tidewater.chart.mystic\n", "\thide mystic\n"), ("\tsay medic @tidewater.chart.medic\n", "\tshow mystic\n")):
		if text.count(line) != 1:
			sys.exit(f"make_member_hide_data.py: {line.strip()!r} is not in tidewater.ev once")
		text = text.replace(line, line + after)
	events.write_text(text)


if __name__ == "__main__":
	main()
