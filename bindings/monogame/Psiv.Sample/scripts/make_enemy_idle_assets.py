#!/usr/bin/env python3
"""Writes the asset directory enemy_idle.txt plays: the placeholder export with a battle animation file whose only
entry is `settings.enemy_idle_menu_ms` 250, so every enemy's idle run reads 250 ms as the first command menu opens.

Usage: make_enemy_idle_assets.py EXPORT OUT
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
	(out / "battle_animation.json").write_text(json.dumps({"version": 1, "settings": {"enemy_idle_menu_ms": 250}}, indent="\t") + "\n")
	manifest = json.loads((out / "assets.json").read_text())
	manifest["battle_animation"] = "battle_animation.json"
	(out / "assets.json").write_text(json.dumps(manifest, indent="\t") + "\n")


if __name__ == "__main__":
	main()
