#!/usr/bin/env python3
"""Copies the placeholder data for battle_members.txt with one more event: the scout joins, a scene moves it a cell
north of the leader, a battle starts, and a line follows the battle while the scene still runs.

Usage: make_battle_members_data.py GAME_DATA CORE_DATA OUT

OUT gets game/data and core/data side by side, where game.json's core_data looks.
"""

import shutil
import sys
from pathlib import Path

EVENT = """
event battle_members unskippable
	party add scout silent
	move scout to party.1 by 0 0 -1
	battle training
	win
		narrate @tidewater.hold.cleared
	end
end
"""


def main():
	game, core, out = (Path(a) for a in sys.argv[1:4])
	shutil.rmtree(out, ignore_errors=True)
	shutil.copytree(game, out / "game" / "data")
	shutil.copytree(core, out / "core" / "data")
	events = out / "game" / "data" / "events" / "tidewater.ev"
	events.write_text(events.read_text() + EVENT)


if __name__ == "__main__":
	main()
