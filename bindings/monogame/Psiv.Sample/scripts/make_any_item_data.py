#!/usr/bin/env python3
"""Copies the placeholder data for battle_any_item.txt with rules.json `battle_any_item` on, so the battle's Item command
takes the worn pieces that have no use and the bag's travel items.

Usage: make_any_item_data.py GAME_DATA CORE_DATA OUT

OUT gets game/data and core/data side by side, where game.json's core_data looks.
"""

import json
import shutil
import sys
from pathlib import Path


def main():
	game, core, out = (Path(a) for a in sys.argv[1:4])
	shutil.rmtree(out, ignore_errors=True)
	shutil.copytree(game, out / "game" / "data")
	shutil.copytree(core, out / "core" / "data")
	rules = out / "core" / "data" / "rules.json"
	data = json.loads(rules.read_text())
	data["battle_any_item"] = True
	rules.write_text(json.dumps(data, indent="\t") + "\n")


if __name__ == "__main__":
	main()
