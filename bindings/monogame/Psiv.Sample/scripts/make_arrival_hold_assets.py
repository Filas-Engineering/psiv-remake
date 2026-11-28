#!/usr/bin/env python3
"""Writes the asset directory arrival_hold.txt plays: a copy of BASE (the test assets) with the built-in layouts of
EXPORT changed as docs/ui-layout.md describes under "The title's music after its intro, events through the map load hold":

* title: an `intro` of one step (`studio`, 600 ms) and `intro_end_music` "victory_bright_sail", the track that takes over
  once the intro ends or is skipped; alt/title_stop.json the same with "stop", alt/title_broken.json with a value that is
  no track id, which the Makefile checks on copies;
* field: `map_hold_events` "wait", so an event waits through the map load hold and its fade-in; alt/styles_event_delay.json
  the styles with the timing `map_hold_event_ms` 100, so it waits that much longer (arrival_hold_delay.txt).

Usage: make_arrival_hold_assets.py EXPORT BASE OUT
"""

import json
import shutil
import sys
from pathlib import Path


def load(path):
	return json.loads(path.read_text())


def save(path, data):
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(json.dumps(data, indent="\t", ensure_ascii=False) + "\n")


def main():
	export, base, out = (Path(a) for a in sys.argv[1:4])
	if out.exists():
		shutil.rmtree(out)
	shutil.copytree(base, out)
	ui = export / "ui"

	title = load(ui / "title.json")
	title["intro"] = [{"name": "studio", "ms": 600}]
	title["params"] = dict(title.get("params", {}), intro_end_music="victory_bright_sail")
	for window in title["windows"]:
		window["visible"] = f"({window['visible']}) && !intro" if "visible" in window else "!intro"
	title["windows"].append({"name": "intro", "visible": "intro", "z": 10, "elements": [
		{"type": "text", "value": "'A test studio'", "y": "H / 2 - 10", "w": "W", "align": "center"}]})
	save(out / "ui" / "title.json", title)
	title["params"]["intro_end_music"] = "stop"
	save(out / "alt" / "title_stop.json", title)
	# alt/title_logo.json: a logo step a press skips alone (`intro_logo_step`), then the crawl: a press during it leaves with
	# `intro_skip_music`, the crawl playing out with `intro_end_music`.
	logo = json.loads(json.dumps(title))
	logo["intro"] = [{"name": "logo", "ms": 300}, {"name": "crawl", "ms": 600}]
	logo["params"].update(intro_logo_step="logo", intro_skip_music="victory_bright_sail", intro_end_music="stop")
	save(out / "alt" / "title_logo.json", logo)
	# alt/title_boot.json: the logo step silent for its first 200 ms (`intro_music_ms`), and a quit back to the title playing
	# the intro again (`after_quit`).
	boot = json.loads(json.dumps(logo))
	boot["params"].update(intro_music_ms=200, after_quit="intro")
	save(out / "alt" / "title_boot.json", boot)
	title["params"]["intro_end_music"] = "Victory Sail"
	save(out / "alt" / "title_broken.json", title)

	field = load(ui / "field.json")
	field["params"] = dict(field.get("params", {}), map_hold_events="wait")
	save(out / "ui" / "field.json", field)
	styles = load(ui / "styles.json")
	styles["timings"]["map_hold_event_ms"] = 100
	save(out / "alt" / "styles_event_delay.json", styles)


if __name__ == "__main__":
	main()
