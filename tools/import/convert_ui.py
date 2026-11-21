#!/usr/bin/env python3
"""Writes the MonoGame sample's layout files (docs/ui-layout.md) from the original's extracted user interface.

`original-ui.json` (extract_ui.py) gives every window rectangle, text anchor, row step, cursor and palette of Phantasy
Star IV (USA). This turns them into `ui/styles.json` and one file per screen of the sample, in the original's 320x224
coordinates times `--scale` (3 by default: 960x672, see UI.md for why), so an asset directory draws the sample's
screens with the original's windows, 8x8 menu text, 8x16 dialogue text and red cursor. The art the files name
(`ui/frame.png`, `ui/frame_battle.png`, `ui/slot.png`, `ui/slot_battle.png`, `ui/mark.png`, `ui/divider_battle.png`,
`ui/title.png`, the battle's command icons and cursor `ui/battle_*.png`) and the fonts' scales come from
convert_assets.py's `ui` section.

Python 3 standard library only. Writes ROM-derived layout data: the output stays in source-material/, never commit it.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

# The Mega Drive DAC ladder convert_assets.py draws the art with; the extraction's colors are level x 36.
DAC = (0, 52, 87, 116, 144, 172, 206, 255)

# Every text draws at this size: with convert_assets.py's font scales (menu 1.2 over 8, dialogue 2.4 over 16) both
# fonts draw at 3 pixels a file pixel, the original's pixels at --scale 3.
SIZE = 20

# The screens whose built-in file is rewritten onto a fixed window rather than drawn from the original (it has no
# such screen): their `area_*` names become the window's content rectangle.
AREA_PAGES = ("menu_macros", "menu_combos", "menu_quests", "menu_codex", "menu_log")

# convert_assets.py's ui/battle_NAME.png: loc_771C's icons in the command byte's order. The sample's command menu starts
# with the command window's five (attack, technique, skill, item, defend), then escape, macro and auto.
BATTLE_ICONS = ("none", "attack", "technique", "skill", "item", "defend", "paralyzed", "asleep", "fallen", "empty")
COMMAND_ICONS = BATTLE_ICONS[1:6]


def ladder(hex_colour: str) -> str:
	"""#RRGGBB at level x 36 to the same levels on the DAC ladder."""
	v = [int(hex_colour[i : i + 2], 16) for i in (1, 3, 5)]
	return "#" + "".join(f"{DAC[min(7, round(c / 36))]:02x}" for c in v)


class Builder:
	def __init__(self, spec: dict, k: int):
		self.spec = spec
		self.k = k
		self.screens = spec["screens"]

	def n(self, v: int) -> int:
		return v * self.k

	def e(self, template: str) -> str:
		"""An expression with `{N}` standing for N original pixels."""
		return re.sub(r"\{(-?\d+)\}", lambda m: str(int(m.group(1)) * self.k), template)

	def rect(self, screen: str, window_id: str) -> tuple[int, int, int, int]:
		for w in self.screens[screen]["windows"]:
			if w["id"] == window_id:
				r = w["rect"]["px"]
				return r["x"], r["y"], r["w"], r["h"]
		raise KeyError(f"{screen} {window_id}")

	def window(self, name: str, x, y, w, h, frame: str = "panel", elements: list | None = None, **extra) -> dict:
		out = {"name": name}
		for key, v in (("x", x), ("y", y), ("w", w), ("h", h)):
			out[key] = self.n(v) if isinstance(v, int) else self.e(v)
		out["frame"] = frame
		out.update(extra)
		out["elements"] = elements or []
		return out

	def text(self, value: str, x, y, **extra) -> dict:
		out = {"type": "text", "value": value, "x": self.n(x) if isinstance(x, int) else self.e(x), "y": self.n(y) if isinstance(y, int) else self.e(y), "size": SIZE}
		for key in ("w", "max_width", "line_height"):
			if key in extra and isinstance(extra[key], int):
				extra[key] = self.n(extra[key])
			elif key in extra and isinstance(extra[key], str):
				extra[key] = self.e(extra[key])
		out.update(extra)
		return out

	def number(self, value: str, right: int, y: int, digits: int, **extra) -> dict:
		"""A number right-aligned so its last digit ends at `right` (window-relative px), as the digit routines pad."""
		return self.text(value, right - 8 * digits, y, w=8 * digits, align="right", **extra)

	def hp_number(self, value: str, right: int, y: int, digits: int, **extra) -> list[dict]:
		"""An HP or TP number: the bold digits (convert_assets.py's battle numbers font), at size 30 for its scale of
		0.8, the 3x of the menu font's 1.2 at size 20."""
		number = self.number(value, right, y, digits, **extra)
		number["size"] = 30
		return [{"type": "role", "role": "battle_numbers"}, number, {"type": "role", "role": "menu"}]

	def slot(self, x, y, battle: bool = False, **extra) -> dict:
		return {"type": "pointer", "cursor": "slot_battle" if battle else "slot", "x": self.n(x) if isinstance(x, int) else self.e(x),
			"y": self.n(y) if isinstance(y, int) else self.e(y), "size": self.n(8), **extra}

	def red(self, x, y, **extra) -> dict:
		return {"type": "pointer", "cursor": "red", "x": self.n(x) if isinstance(x, int) else self.e(x), "y": self.n(y) if isinstance(y, int) else self.e(y),
			"size": self.n(8), **extra}

	def options(self, items: str, selected: str, x: int, y: int, text: str = "text", battle: bool = False, step: int = 16, enabled: str | None = None,
			first: str | None = None, most: int | None = None) -> dict:
		"""The original's option column: the empty slot box at x, the label two cells right, the red box over the
		chosen row's slot, `step` pixels a row (window-relative)."""
		shown = None
		row_y = f"i * {self.n(step)}"
		if first is not None:
			shown = f"i >= {first} && i < {first} + {most}"
			row_y = f"(i - ({first})) * {self.n(step)}"
		colour = f"({enabled}) ? 'text' : 'dim'" if enabled else "text"
		template = [
			self.slot(0, 0, battle),
			self.red(0, 0, visible=f"i == {selected}"),
			{"type": "text", "value": text, "x": self.n(16), "size": SIZE, "color": colour},
		]
		if shown:
			for el in template:
				el["visible"] = f"({el['visible']}) && {shown}" if "visible" in el else shown
				el["y"] = row_y
		return {"type": "repeater", "items": items, "x": self.n(x), "y": self.n(y), "layout": "column", "dy": 0 if shown else self.n(step), "template": template}

	def list_rows(self, items: str, state: str, x: int, y: int, w: int, h: int, text: str = "text", active: str | None = None, battle: bool = False,
			enabled: str | None = None, right: str | None = None, right_x: int | str = 0, extra_row: list | None = None, **more) -> dict:
		"""A scrolling list in the original's look: slot box, label two cells right, the red box on the cursor's row."""
		colour = f"({enabled}) ? 'text' : 'dim'" if enabled else "text"
		row = [
			self.slot(0, 0, battle),
			self.red(0, 0, visible="selected" if active is None else f"selected && ({active})"),
			{"type": "text", "value": text, "x": self.n(16), "size": SIZE, "color": colour, "max_width": self.n(w - 16), "ellipsis": False},
		]
		if right:
			row.append({"type": "text", "value": right, "x": 0, "w": self.n(right_x) if isinstance(right_x, int) else self.e(right_x), "align": "right", "size": SIZE, "color": colour})
		row += extra_row or []
		out = {"type": "list", "items": items, "state": state, "x": self.n(x), "y": self.n(y), "w": self.n(w), "h": self.n(h), "row_height": self.n(16), "row": row}
		if active is not None:
			out["active"] = active
		out.update(more)
		return out

	# ------------------------------------------------------------------ styles

	def styles(self) -> dict:
		field = self.spec["palettes"]["window_field"]["colours"]
		battle = self.spec["palettes"]["window_battle"]["colours"]
		roles = {int(i): v for i, v in self.spec["palettes"]["roles"].items()}
		fill, ink = ladder(field[14]["hex"]), ladder(field[15]["hex"])
		light, dark = ladder(field[2]["hex"]), ladder(field[3]["hex"])
		assert roles[14].startswith("window fill") and roles[15] == "text ink"
		blink = self.spec["cursors"]["red"]["blink"]
		# The red cursor shows 26 frames, then hides 26 and shows 16: one period of 26 frames is the nearest even blink.
		blink_ms = round(blink["hidden_frames"] * 1000 / 60)
		k = self.k
		return {
			"version": 1,
			"resolution": {"width": 320 * k, "height": 224 * k},
			"scaling": {"mode": "integer", "safe_area": [0, 0, 0, 0], "filter": "point"},
			"colors": {
				"background": "#000000",
				"panel": fill,
				"panel_top": fill,
				"panel_edge": light,
				"panel_shadow": dark,
				"row": fill,
				"text": ink,
				"dim": light,
				"accent": ink,
				"bad": ladder(field[12]["hex"]),
				"good": ladder(field[7]["hex"]),
				"tp": ladder(field[9]["hex"]),
				"track": fill,
				"black": "#000000",
				"white": "#ffffff",
				"battle_fill": ladder(battle[14]["hex"]),
				"clear": "#00000000",
			},
			"sizes": {"small": SIZE, "body": SIZE, "title": SIZE, "line": 16 * k},
			"text_styles": {
				"small": {"size": "size_small"},
				"small_dim": {"size": "size_small", "color": "dim"},
				"hint": {"size": "size_small", "color": "dim", "role": "hint"},
				"body": {"size": "size_body"},
				"title": {"size": "size_title"},
			},
			"frames": {
				"panel": {"type": "nine_slice", "image": "ui/frame.png", "border": 8, "scale": k},
				"battle": {"type": "nine_slice", "image": "ui/frame_battle.png", "border": 8, "scale": k},
				"divider": {"type": "nine_slice", "image": "ui/divider_battle.png", "border": 8, "scale": k},
				# A one-pixel border at the scale draws the 320x224 picture at exactly the scale over the whole frame.
				"title_art": {"type": "nine_slice", "image": "ui/title.png", "border": 1, "scale": k},
				**{f"icon_{name}": {"type": "nine_slice", "image": f"ui/battle_{name}.png", "border": 1, "scale": k} for name in BATTLE_ICONS},
				"fill": {"type": "fill", "color": "panel"},
				"none": {"type": "none"},
			},
			"cursors": {
				"pointer": {"type": "image", "image": "ui/cursor.png", "size": 8 * k},
				"red": {"type": "image", "image": "ui/cursor.png", "size": 8 * k, "blink_ms": blink_ms},
				"slot": {"type": "image", "image": "ui/slot.png", "size": 8 * k},
				"slot_battle": {"type": "image", "image": "ui/slot_battle.png", "size": 8 * k},
				"mark": {"type": "image", "image": "ui/mark.png", "size": 8 * k},
				"command": {"type": "image", "image": "ui/battle_cursor.png", "size": 16 * k},
			},
			"timings": {
				# Message_Speed + 1 frames a character: settings 4, 2 (the default) and 1 of the original's five.
				"text_speed": {"slow": 12, "normal": 20, "fast": 30},
				"punctuation_pauses": {},
				"auto_advance_ms_per_char": 50,
				"auto_advance_min_ms": 1000,
				"text_tick_ms": 50,
				"next_arrow_ms": blink_ms,
				"caret_ms": blink_ms,
				"cursor_blink_ms": 0,
				"toast_ms": 4000,
				"toast_fade_ms": 400,
				"panel_transition_ms": 350,
				"wait_unit_ms": 16,
				"list_repeat_delay_ms": 0,
				"list_repeat_ms": 0,
			},
		}

	# ------------------------------------------------------------------ dialogue, inn, confirm

	def message_box(self, name: str, value: str, visible: str | None = None, key: str | None = None, args: list | None = None, dialogue: bool = True) -> dict:
		"""The dialogue box (Dialogue.$1, 34x6 cells at the bottom): two 8x16 lines from cell (4, 21), 32 characters."""
		x, y, w, h = self.rect("dialogue", "Dialogue.$1")
		text = self.text(value, 8, 8, wrap=True, max_width=256, lines=2, line_height=16)
		if key:
			text.pop("value")
			text["key"] = key
			text["args"] = args or []
		elements = [{"type": "role", "role": "dialogue"}, text, {"type": "role", "role": "menu"}] if dialogue else [text]
		out = self.window(name, x, y, w, h, elements=elements)
		if visible:
			out["visible"] = visible
		return out

	def yes_no(self, name: str, items: str, selected: str, rect: tuple[int, int, int, int], visible: str | None = None, battle: bool = False,
			letters: int = 3) -> dict:
		"""A YES / NO window: `letters` wide labels (the original's three; wider for the sample's longer words)."""
		x, y, w, h = rect
		w += 8 * (letters - 3)
		out = self.window(name, x, y, w, f"{{16}} * len({items}) + {{8}}", frame="battle" if battle else "panel",
			elements=[self.options(items, selected, 8, 8, battle=battle)])
		if visible:
			out["visible"] = visible
		return out

	def dialogue(self) -> dict:
		bx, by, bw, bh = self.rect("dialogue", "Dialogue.$1")
		px, py, pw, ph = self.rect("dialogue", "Dialogue.$2")
		arrow = self.spec["screens"]["dialogue"]["more_arrow"]["position"]["rel_window1_frame_px"]
		placename = self.place_name_window()
		placename["visible"] = "banner_visible"
		box = self.window("box", bx, by, bw, bh, visible="box_visible", elements=[
			{"type": "role", "role": "dialogue"},
			{"type": "group", "visible": "has_line", "elements": [
				self.text("line", 8, 8, name="line", wrap=True, max_width=256, lines=2, line_height=16, reveal="revealed"),
				{"type": "image", "name": "arrow", "visible": "all_shown && clock_ms / next_arrow_ms % 2 == 0", "image": "arrow",
					"x": self.n(arrow["x"]), "y": self.n(arrow["y"]), "w": self.n(16), "h": self.n(8)},
			]},
			{"type": "group", "visible": "has_choice", "elements": [self.text("prompt", 8, 8, wrap=True, max_width=256, lines=2, line_height=16)]},
			{"type": "role", "role": "menu"},
		])
		# The portrait window opens instantly above the box (TextCtrlCode_Portrait): its own art fills the 6x6 cells.
		portrait = self.window("portrait", px, py, pw, ph, frame="none", visible="box_visible && portrait >= 0", elements=[
			{"type": "image", "name": "portrait", "image": "portrait", "x": 0, "y": 0, "w": self.n(pw), "h": self.n(ph)}])
		choice = self.yes_no("choice", "options", "cursor", self.rect("dialogue", "Dialogue.$3"), visible="has_choice")
		return {"version": 1, "tags": self.dialogue_tags(), "windows": [placename, box, portrait, choice]}

	def dialogue_tags(self) -> dict:
		# The text import's staging codes (TEXT.md): sounds by the ROM's sound number, comic panels by the original's
		# panel picture (the sample films live scenes only), and the palette update; none has a closer action.
		return {
			"sound": {"action": "cue"},
			"sound_alt": {"action": "cue"},
			"panel": {"action": "log"},
			"panel_hide": {"action": "log"},
			"panel_clear": {"action": "log"},
			"panels_clear": {"action": "panel_clear"},
			"portrait_off": {"action": "portrait_off"},
			"palette": {"action": "log"},
			"fx": {"action": "log"},
			"music_pause": {"action": "log"},
			"music_resume": {"action": "log"},
			"music": {"action": "music"},
			"music_stop": {"action": "music_stop"},
		}

	def place_name_window(self) -> dict:
		"""PlaceName.$0-$8: a 3-cell-tall window at y 56 as wide as the name and a cell each side, centered by whole
		cells (x = 160 - width / 16 cells); the name at cell (1, 1)."""
		w = "measure_unscaled(banner_title, size_body) + {16}"
		return self.window("banner", "{160} - (" + w + ") / {16} * {8}", 56, w, 24, elements=[
			self.text("banner_title", 8, 8, scaled=False)])

	def field(self) -> dict:
		placename = self.place_name_window()
		placename["visible"] = "banner_visible"
		return {"version": 1, "windows": [
			placename,
			{"name": "toasts", "elements": [
				{"type": "repeater", "items": "toasts", "x": self.n(8), "y": self.e("{224} - {32}"), "dy": -self.n(24), "template": [
					{"type": "box", "w": f"measure_unscaled(text, {SIZE}) + {self.n(16)}", "h": self.n(24), "opacity": "box_alpha", "scaled": False},
					{"type": "text", "value": "text", "x": self.n(8), "y": self.n(8), "size": SIZE, "alpha": "alpha", "scaled": False}]}]},
		]}

	def inn(self) -> dict:
		mx, my, mw, mh = self.rect("shop.main", "Shop.$0")
		return {"version": 1, "windows": [
			self.window("money", mx, my, mw, mh, elements=[self.number("money", 80 - mx, 8, 7), self.text("'MST'", 88 - mx, 8)]),
			self.message_box("box", "", key="ui.inn.cost", args=["cost", "money"]),
			self.yes_no("choice", "options", "cursor", self.rect("inn.rest", "Shop.$4"), letters=5),
		]}

	def confirm(self) -> dict:
		x, y, w, h = self.rect("dialogue", "Dialogue.$0")
		return {"version": 1, "windows": [
			self.window("box", x, y, w, h, elements=[self.text("question", 8, 8, wrap=True, max_width=w - 16, lines=2, line_height=16)]),
			self.yes_no("choice", "options", "on_yes ? 0 : 1", self.rect("dialogue", "Dialogue.$3")),
		]}

	# ------------------------------------------------------------------ title and the screens from it

	def title_art(self, name: str = "scene") -> dict:
		return self.window(name, 0, 0, 320, 224, frame="title_art")

	def title(self) -> dict:
		# Other.$4 (START alone, 14x3 at 13,12) and Other.$3 (three options, 14x7 at 13,10): the window grows a row of
		# two cells up per option; option text from cell (14, y + 1).
		x, y, w, _ = self.rect("title", "Other.$4")
		return {"version": 1, "windows": [
			self.title_art(),
			self.window("box", x, f"{{{y + 8}}} - {{8}} * len(options)", w, "{16} * len(options) + {8}", elements=[self.options("options", "cursor", 8, 8)]),
			{"name": "corner", "elements": [{"type": "slot", "slot": "toasts"}]},
		]}

	def sound_test(self) -> dict:
		bx, by, bw, bh = self.rect("title", "Other.$9")
		hx, hy, hw, hh = self.rect("title", "Other.$7")
		return {"version": 1, "windows": [
			self.title_art(),
			self.window("box", 32, 16, 256, 152, elements=[self.list_rows("tracks", "list", 8, 8, 240, 136)]),
			self.window("playing", hx, hy, hw, hh, visible="playing != ''", elements=[self.text("playing", 8, 8, max_width=hw - 16)]),
		]}

	def load_game(self) -> dict:
		return {"version": 1, "windows": [
			self.title_art(),
			{"name": "box", "x": 0, "y": 0, "elements": [
				{"type": "text", "visible": "!has_saves", "key": "ui.saves.none", "x": self.n(112), "y": self.n(104), "size": SIZE},
				{"type": "slot", "slot": "slot_list", "x": self.n(32), "y": self.n(48), "w": self.n(256), "h": self.n(128)},
				{"type": "slot", "slot": "toasts", "x": 0, "y": self.n(224), "w": self.n(320), "h": 0}]},
		]}

	# ------------------------------------------------------------------ the field menu

	def menu(self) -> dict:
		x, y, w, h = self.rect("field_menu.main", "Menu.$0")
		mx, my, mw, mh = self.rect("field_menu.main", "Menu.$1")
		rows = (h - 8) // 16
		# The sample's labels are up to seven letters, the original's five: the window is two cells wider.
		return {"version": 1, "windows": [
			{"name": "backdrop", "elements": [{"type": "slot", "slot": "backdrop"}]},
			self.window("box", x, y, w + 16, h, elements=[self.options("tabs", "tab", 8, 8, first=f"max(0, tab - {rows - 1})", most=rows)]),
			self.window("money", mx, my, mw, mh, elements=[self.text("money", 8, 8, w=mw - 16, align="right")]),
			{"name": "page", "elements": [{"type": "slot", "slot": "page", "x": 0, "y": 0, "w": self.n(320), "h": self.n(224)}]},
			{"name": "toasts", "elements": [{"type": "slot", "slot": "toasts", "y": self.n(176), "w": self.n(312), "h": 0}]},
		]}

	def message_window(self, name: str, value: str, visible: str, key: str | None = None) -> dict:
		"""The 26x5 message window (Menu.$35 and the like): two 8x8 lines from cell (8, 22), two cells apart."""
		x, y, w, h = self.rect("field_menu.items", "Menu.$35")
		text = self.text(value, 8, 8, wrap=True, max_width=w - 16, lines=2, line_height=16)
		if key:
			text.pop("value")
			text["key"] = key
		return self.window(name, x, y, w, h, visible=visible, elements=[text])

	def who(self, name: str, items: str, state: str, rect: tuple[int, int, int, int], visible: str, active: str | None = None) -> dict:
		"""A WHO? / TO? member list: as tall as the party (16 a row) with the slot column one cell in."""
		x, y, w, _ = rect
		return self.window(name, x, y, w, f"{{16}} * len({items}) + {{16}}", visible=visible,
			elements=[self.list_rows(items, state, 8, 8, w - 16, 80, active=active)])

	def menu_items(self) -> dict:
		x, y, w, h = self.rect("field_menu.items", "Menu.$7")
		return {"version": 1, "windows": [
			self.window("page", x, y, w, "{16} * clamp(len(items), 1, 8) + {16}", elements=[
				{"type": "text", "visible": "item_count == 0", "key": "ui.items.none", "x": self.n(24), "y": self.n(8), "size": SIZE},
				self.list_rows("items", "list", 8, 8, w - 16, 128, active="!picking")]),
			self.message_window("description", "description", "item_count > 0 && description != ''"),
			self.who("targets", "members", "member_list", self.rect("field_menu.items", "Menu.$30"), "picking"),
		]}

	def menu_status(self) -> dict:
		mx, my, mw, _ = self.rect("field_menu.status", "Menu.$C5")
		ix, iy, iw, ih = self.rect("field_menu.status", "Menu.$C9")
		cx, cy, cw, ch = self.rect("field_menu.status", "Menu.$CA")
		ax, ay, aw, ah = self.rect("field_menu.status", "Menu.$CB")
		ex, ey, ew, eh = self.rect("field_menu.status", "Menu.$CC")
		xx, xy, xw, xh = self.rect("field_menu.status", "Menu.$CD")
		kx, ky, kw, kh = self.rect("field_menu.skill", "Menu.$80")
		tx, ty, tw, th = self.rect("field_menu.tech", "Menu.$61")
		detail = "view == 'stats' || view == 'abilities'"

		def cells(index: int, x0: int, right: int) -> dict:
			return {"type": "repeater", "items": "cells", "count": index + 1, "template": [
				{"type": "group", "visible": f"i == {index} && shown", "elements": [
					# A heading (no value) dim, a bonus line (no label) indented, else the value at the right.
					self.text("label", x0, 0, visible="value == ''", max_width=right - x0, ellipsis=False, color="dim"),
					self.text("label", x0, 0, visible="value != '' && label != ''", max_width=f"{{{right - x0}}} - measure(value, {SIZE}) - {{8}}", ellipsis=False),
					self.text("value", x0, 0, visible="value != '' && label != ''", w=right - x0, align="right"),
					self.text("value", x0 + 16, 0, visible="label == ''", max_width=right - x0 - 16, ellipsis=False)]}]}

		return {"version": 1, "windows": [
			self.window("members", mx, my, mw, "{16} * len(members) + {16}", visible="view == 'members'",
				elements=[self.list_rows("members", "list", 8, 8, mw - 16, 80)]),
			# Menu.$C9 (portrait), $CA (name, level, HP, TP), $CD (experience), the original's status page.
			self.window("portrait", ix, iy, iw, ih, visible=detail, elements=[
				{"type": "image", "image": "portrait", "x": self.n(16), "y": self.n(16), "w": self.n(48), "h": self.n(48)}]),
			self.window("header", cx, cy, cw, ch, visible=detail, elements=[
				self.text("name", 112 - cx, 24 - cy, max_width=80),
				self.text("'LV'", 112 - cx, 56 - cy), self.number("level", 184 - cx, 56 - cy, 3),
				self.text("'HP:'", 112 - cx, 88 - cy), *self.hp_number("hp", 160 - cx, 88 - cy, 3), self.text("'/'", 160 - cx, 88 - cy),
				*self.hp_number("max_hp", 192 - cx, 88 - cy, 3),
				self.text("'TP:'", 112 - cx, 96 - cy), *self.hp_number("tp", 160 - cx, 96 - cy, 3), self.text("'/'", 160 - cx, 96 - cy),
				*self.hp_number("max_tp", 192 - cx, 96 - cy, 3)]),
			self.window("experience", xx, xy, xw, xh, visible=detail, elements=[
				self.text("'EX:'", 8, 8), self.number("experience", 288 - xx, 8, 7),
				self.text("'NX:'", 8, 24), self.number("experience_next", 288 - xx, 24, 7)]),
			# Menu.$CB (attributes) and $CC (equipment): the two columns of the sample's stat rows, scrolled together.
			self.window("stats", ax, ay, aw, ah, visible="view == 'stats'", elements=[
				{"type": "list", "items": "stat_rows", "state": "sub_list", "view": True, "x": self.n(8), "y": self.n(8), "w": self.n(aw - 16), "h": self.n(ah - 16),
					"row_height": self.n(16), "row": [cells(0, 0, aw - 16)]}]),
			self.window("abilities", kx, ky, kw, kh, visible="view == 'abilities'", elements=[
				{"type": "text", "visible": "len(abilities) == 0", "key": "ui.status.no_abilities", "x": self.n(8), "y": self.n(8), "size": SIZE},
				self.list_rows("abilities", "sub_list", 8, 8, kw - 16, kh - 16, text="label", active="!picking", enabled="usable", right="uses", right_x=kw - 16)]),
			self.window("equipment", ex, ey, ew, eh, visible="view == 'stats'", elements=[
				{"type": "list", "items": "stat_rows", "state": "sub_list", "view": True, "probe": False, "x": self.n(8), "y": self.n(8), "w": self.n(ew - 16), "h": self.n(eh - 16),
					"row_height": self.n(16), "row": [cells(1, 0, ew - 16)]}]),
			self.message_window("description", "description", "view == 'abilities' && description != ''"),
			self.who("targets", "targets", "target_list", (tx, ty, tw, th), "view == 'abilities' && picking"),
		]}

	def menu_equip(self) -> dict:
		wx, wy, ww, _ = self.rect("field_menu.equip", "Menu.$93")
		sx, sy, sw, _ = self.rect("field_menu.equip", "Menu.$C0")
		px, py, pw, _ = self.rect("field_menu.equip", "Menu.$98")
		cx, cy, cw, ch = self.rect("field_menu.equip", "Menu.$97")
		compare = {"type": "repeater", "items": "compare_rows", "x": self.n(8), "y": self.n(8), "dy": self.n(16), "count": "min(4, len(compare_rows))", "template": [
			self.text("label", 0, 0, max_width=64, ellipsis=False),
			self.number("before", 88, 0, 3),
			{"type": "pointer", "cursor": "mark", "x": self.n(88), "y": 0, "size": self.n(8)},
			self.number("after", 120, 0, 3)]}
		return {"version": 1, "windows": [
			self.window("page", wx, wy, ww, "{16} * len(members) + {16}", visible="view == 'members'",
				elements=[self.list_rows("members", "list", 8, 8, ww - 16, 80)]),
			self.window("slots", sx, sy, sw, "{16} * len(slot_rows) + {16}", visible="view != 'members'",
				elements=[self.list_rows("slot_rows", "slot_list", 8, 8, sw - 16, 96, active="view == 'slots'")]),
			self.window("pieces", px, py, pw, "{16} * clamp(len(choices), 1, 8) + {16}", visible="view == 'pieces'",
				elements=[self.list_rows("choices", "choice_list", 8, 8, pw - 16, 128, enabled="enabled")]),
			self.window("worn", cx, cy, cw, ch, visible="right == 'worn' && has_change", elements=[
				self.text("change_text", 8, 8, wrap=True, max_width=cw - 16, lines=3, line_height=16)]),
			# The code measures `effects` against this window's width.
			self.window("piece", cx, cy, cw, ch, visible="right == 'piece' && has_preview", elements=[compare]),
			self.message_window("description", "description", "right == 'piece' && has_preview && description != ''"),
			self.message_window("refusal", "refusal", "right == 'piece' && has_preview && !can_wear"),
		]}

	def save_slots(self) -> dict:
		# System.$1's rows two cells apart with the slot box one cell in; the field menu's page gives the whole screen,
		# so the list then takes the save window's place, widened for the sample's slot lines.
		full = "area_w >= W"
		x = f"{full} ? {{24}} : area_x"
		y = f"{full} ? {{24}} : area_y"
		w = f"{full} ? {{272}} : area_w"
		h = f"{full} ? {{16}} * min(len(slots), 8) + {{16}} : area_h"
		return {"version": 1, "windows": [self.window("slots", x, y, w, h, elements=[
			{"type": "list", "items": "slots", "state": "list", "active": "active", "x": self.n(8), "y": self.n(8), "w": "cw - " + str(self.n(16)),
				"h": "ch - " + str(self.n(16)), "row_height": self.n(16), "row": [
				self.slot(0, 0),
				self.red(0, 0, visible="selected && active"),
				{"type": "text", "value": "head", "x": self.n(16), "size": SIZE, "max_width": "cw - " + str(self.n(32)), "ellipsis": False, "color": "enabled ? 'text' : 'dim'"}]}])]}

	def menu_order(self) -> dict:
		x, y, w, _ = self.rect("field_menu.order", "Menu.$D2")
		return {"version": 1, "windows": [self.window("page", x, y, w + 16, "{16} * len(rows) + {16}", elements=[self.list_rows("rows", "list", 8, 8, w, 80)])]}

	def menu_options(self) -> dict:
		x, y, w, _ = self.rect("system.menu", "System.$0")
		return {"version": 1, "windows": [self.window("page", x + 96, y + 24, w + 32, 24, elements=[self.options("options", "0", 8, 8)])]}

	def area_page(self, builtin: dict, rect: tuple[int, int, int, int]) -> dict:
		"""A built-in page drawn into a fixed original-style window instead of the parent's area."""
		x, y, w, h = rect
		inner = {"area_x": str(self.n(x + 8)), "area_y": str(self.n(y + 8)), "area_w": str(self.n(w - 16)), "area_h": str(self.n(h - 16))}
		text = json.dumps(builtin)
		for name, value in inner.items():
			text = re.sub(rf"\b{name}\b", value, text)
		out = json.loads(text)
		out["windows"].insert(0, self.window("frame", x, y, w, h))
		return out

	# ------------------------------------------------------------------ shop, save prompt, overlays

	def shop(self) -> dict:
		mx, my, mw, mh = self.rect("shop.main", "Shop.$0")
		tx, ty, tw, th = self.rect("shop.main", "Shop.$3")
		bx, by, bw, _ = self.rect("shop.buy", "Shop.$7")
		sx, sy, sw, _ = self.rect("shop.sell", "Shop.$D")
		# Shop.$7: slot, name two cells in, the price from cell 13 (five digits); Shop.$D the sell list higher right.
		return {"version": 1, "windows": [
			{"name": "backdrop", "elements": [{"type": "slot", "slot": "backdrop"}]},
			self.window("money", mx, my, mw, mh, visible="open", elements=[self.text("money", 8, 8, w=mw - 16, align="right")]),
			self.window("tabs", tx, ty, tw, th, visible="open", elements=[self.options("tabs", "tab", 8, 8)]),
			self.window("box", f"tab == 0 ? {{{bx}}} : {{{sx}}}", f"tab == 0 ? {{{by}}} : {{{sy}}}", f"tab == 0 ? {{{bw}}} : {{{sw}}}",
				"{16} * clamp(len(rows), 1, 8) + {16}", visible="open", elements=[
				{"type": "text", "visible": "len(rows) == 0 && tab == 0", "key": "ui.shop.nothing_for_sale", "x": self.n(8), "y": self.n(8), "size": SIZE},
				{"type": "text", "visible": "len(rows) == 0 && tab != 0", "key": "ui.shop.nothing_to_sell", "x": self.n(8), "y": self.n(8), "size": SIZE},
				self.list_rows("rows", "list", 8, 8, bw - 16, 128, right="price", right_x=f"tab == 0 ? {{{bw - 16}}} : {{{sw - 16}}}", probe=False)]),
			self.message_box("description", "description", visible="open && len(rows) > 0"),
			{"name": "toasts", "elements": [{"type": "slot", "slot": "toasts", "x": self.n(8), "y": self.n(152)}]},
		]}

	def save_prompt(self) -> dict:
		return {"version": 1, "windows": [
			{"name": "backdrop", "elements": [{"type": "slot", "slot": "backdrop"}]},
			self.window("box", 24, 24, 272, 152, elements=[
				{"type": "slot", "slot": "slot_list", "x": 0, "y": 0, "w": self.n(256), "h": self.n(112)},
				{"type": "repeater", "items": "leave", "x": self.n(8), "y": self.n(120), "template": [
					self.slot(0, 0), self.red(0, 0, visible="leave_selected"), self.text("text", 16, 0)]}]),
			self.message_box("question", "", key="ui.save_prompt.question"),
		]}

	def pause(self) -> dict:
		x, y, w, _ = self.rect("system.menu", "System.$0")
		return {"version": 1, "windows": [
			{"name": "scene", "elements": [{"type": "slot", "slot": "scene"}]},
			self.window("box", x, y, w + 16, "{16} * len(rows) + {16}", elements=[self.options("rows", "cursor", 8, 8)]),
		]}

	def travel(self) -> dict:
		x, y, w, _ = self.rect("field_menu.items", "Menu.$36")
		return {"version": 1, "windows": [
			{"name": "backdrop", "elements": [{"type": "slot", "slot": "backdrop"}]},
			self.window("box", x - 32, y - 64, w + 64, "{16} * clamp(len(labels), 1, 8) + {16}", elements=[self.list_rows("labels", "list", 8, 8, w + 48, 128)]),
			self.message_window("question", "question", "true"),
			{"name": "toasts", "elements": [{"type": "slot", "slot": "toasts", "x": self.n(8), "y": self.n(160)}]},
		]}

	def overlay(self, slot: str) -> dict:
		return {"version": 1, "windows": [
			{"name": "backdrop", "elements": [{"type": "slot", "slot": "backdrop"}]},
			self.window("box", 16, 16, 288, 192, elements=[{"type": "slot", "slot": slot, "x": self.n(-8), "y": self.n(-8), "w": self.n(288), "h": self.n(192)}]),
		]}

	def name_entry(self) -> dict:
		return {"version": 1, "windows": [
			{"name": "backdrop", "elements": [{"type": "slot", "slot": "backdrop"}]},
			self.window("box", 16, 16, 288, 192, elements=[
				{"type": "image", "image": "portrait", "x": self.n(8), "y": self.n(8), "w": self.n(48), "h": self.n(48)},
				{"type": "text", "key": "ui.name_entry.prompt", "args": ["member_name"], "x": self.n(64), "y": self.n(8), "size": SIZE},
				{"type": "slot", "slot": "entry", "x": self.n(8), "y": self.n(64), "w": self.n(272), "h": "entry_h"}]),
		]}

	# ------------------------------------------------------------------ battle

	def battle(self) -> dict:
		b = self.screens["battle"]
		panel = next(w for w in b["windows"] if w["id"] == "battle.party_panel")
		px, py, pw, ph = (panel["rect"]["px"][k] for k in ("x", "y", "w", "h"))
		sections = {int(w["id"][-1]): w for w in b["windows"] if w["id"].startswith("battle.party_section.slot")}
		# Each member's section, in marching order: slot 0 in the middle, then alternately left and right.
		slots = []
		for i in range(5):
			a = sections[i]["anchors"]
			slots.append([self.n(a["name"]["col"] * 8 - px), 0])
		a0 = sections[0]["anchors"]
		name_y = a0["name"]["row"] * 8 - py
		hp_y, tp_y = a0["hp_label"]["row"] * 8 - py, a0["tp_label"]["row"] * 8 - py
		value_right = (a0["hp_value"]["col"] + a0["hp_value"]["digits"] - a0["name"]["col"]) * 8
		icon_x = (a0["command_icon"]["col"] - a0["name"]["col"]) * 8
		layouts = {len(l["x_centre_px"]): l["x_centre_px"] for l in b["enemy_layouts"]["layouts"]}
		assert layouts[2] == [112, 208] and layouts[3] == [72, 160, 248]
		k = self.k
		params = {
			"stage_bottom": 224 * k,
			# The leader stands at its section's middle; the code lines the others up left to right, a section apart.
			"party_x": 160 * k, "party_dx": 56 * k, "party_foot": 172 * k, "party_dy": 0, "party_size": 48 * k,
			"vehicle_x": 160 * k, "vehicle_foot": 200 * k, "vehicle_size": 64 * k,
			"step_gap": 0, "step_margin": 0,
			# The original's four enemy layouts: centres 160; 112, 208; 72, 160, 248; 64 ... 256 (96 apart at most,
			# 264 shared out), art bottom at y 120.
			"enemy_x": 160 * k, "enemy_row_max": 4, "enemy_row_span": 264 * k, "enemy_row_spacing_max": 96 * k, "enemy_row_foot": 120 * k,
			"enemy_row_stagger": 0, "enemy_ranks_interleaved": 1, "enemy_rank_span": 264 * k, "enemy_front_foot": 128 * k, "enemy_back_foot": 104 * k,
			"enemy_size": str(64 * k),
			"log_rows": 4, "log_wrap_margin": 16 * k,
		}
		# The chosen-command slot (loc_75D8): "?" until the member has a command, the fallen mark once down. The sample
		# says which command only as text, so a chosen one (and every member once the battle ends) leaves the slot clear.
		icon = lambda name, visible: {"type": "box", "frame": f"icon_{name}", "visible": visible, "x": self.n(icon_x), "y": self.n(name_y),  # noqa: E731
			"w": self.n(16), "h": self.n(16)}
		member = [
			self.text("name", 0, name_y, max_width=32, ellipsis=False, color="alive ? 'text' : 'bad'"),
			icon("none", "alive && next == '' && phase != 'ended'"),
			icon("fallen", "!alive"),
			{"type": "slot", "slot": "icons", "x": self.n(icon_x), "y": self.n(name_y)},
			self.text("'HP:'", 0, hp_y, color="alive ? 'text' : 'bad'"),
			*self.hp_number("hp", value_right, hp_y, 3, color="alive ? 'text' : 'bad'"),
			self.text("'TP:'", 0, tp_y, color="alive ? 'text' : 'bad'"),
			*self.hp_number("tp", value_right, tp_y, 3, color="alive ? 'text' : 'bad'"),
			{"type": "slot", "slot": "anchor", "x": -self.n(4), "y": -self.n(56), "w": self.n(56), "h": self.n(56)},
		]
		empty = [icon("empty", "true"), self.text("'HP:'", 0, hp_y), self.text("'TP:'", 0, tp_y)]
		dividers = [{"type": "box", "frame": "divider", "x": self.n(col * 8 - px - 8), "y": 0, "w": self.n(24), "h": self.n(ph)} for col in panel["dividers_cols"]]
		strip = self.window("strip", px, py, pw, ph, frame="battle", elements=dividers + [
			{"type": "repeater", "items": "members", "count": 5, "layout": "slots", "slots": slots, "template": member, "empty": empty}])
		# The command, technique, skill and item windows open by the chooser's party slot (Battle tables), the
		# list window's place: four rows two cells apart.
		cmd = next(w for w in b["windows"] if w["id"] == "battle.skill")
		xs = {v["slot"]: v["rect"]["x"] * 8 for v in cmd["variants"]}
		cy, cw, ch = cmd["rect"]["px"]["y"], cmd["rect"]["px"]["w"], cmd["rect"]["px"]["h"]
		# The window is drawn over the acting member's entry of a repeater over the members, at its slot's place; the
		# `command` window itself (whose width the code reads) holds it and the target pointer.
		places = [[self.n(xs[i]), self.n(cy)] for i in range(5)]
		# Choosing a command, the original's command window (Battle_OpenCharComd) by the chooser's party slot: its five
		# icons three cells apart from cell (1, 1), the command cursor (Battle_ComdCursorInitPos, 24 px a step) over the
		# chosen one's bottom edge. The sample's escape, macro and auto take COMD / MACR / RUN's window
		# (Battle_OpenMainOptions). A vehicle's menu is its skills, so it keeps the list.
		icons = "phase == 'command' && len(vehicle) == 0"
		comd = next(w for w in b["windows"] if w["id"] == "battle.command")
		comd_places = [[self.n(v["rect"]["x"] * 8), self.n(v["rect"]["y"] * 8)] for v in sorted(comd["variants"], key=lambda v: v["slot"])]
		kw, kh = comd["rect"]["px"]["w"], comd["rect"]["px"]["h"]
		ox, oy, ow, oh = (next(w for w in b["windows"] if w["id"] == "battle.main_options")["rect"]["px"][k] for k in ("x", "y", "w", "h"))
		# Its width is 1 so the members barely step aside for it (the original's command window covers its member).
		command = self.window("command", 0, 0, 1, ch, frame="none", visible="menu_shown", elements=[
			{"type": "repeater", "items": "members", "count": "len(members)", "layout": "slots", "slots": places, "template": [
				{"type": "box", "frame": "battle", "visible": f"acting && !({icons})", "w": self.n(cw), "h": self.n(ch)},
				{"type": "group", "visible": f"acting && !({icons})", "elements": [
					self.options("menu_items", "cursor", 8, 8, battle=True, enabled="usable", first="cursor / 4 * 4", most=4)]}]},
			{"type": "repeater", "items": "members", "count": "len(members)", "layout": "slots", "slots": comd_places, "template": [
				{"type": "group", "visible": f"acting && cursor < {len(COMMAND_ICONS)} && {icons}", "elements": [
					{"type": "box", "frame": "battle", "w": self.n(kw), "h": self.n(kh)},
					*({"type": "box", "frame": f"icon_{name}", "x": self.n(8 + 24 * j), "y": self.n(8), "w": self.n(16), "h": self.n(16)}
						for j, name in enumerate(COMMAND_ICONS)),
					{"type": "pointer", "cursor": "command", "x": f"cursor * {self.n(24)} + {self.n(8)}", "y": self.n(20), "size": self.n(16)}]}]},
			{"type": "group", "visible": f"cursor >= {len(COMMAND_ICONS)} && {icons}", "x": self.n(ox), "y": self.n(oy), "elements": [
				{"type": "box", "frame": "battle", "w": self.n(ow), "h": self.n(oh)},
				self.options("menu_items", "cursor", 8, 8, battle=True, first=str(len(COMMAND_ICONS)), most=3)]},
			{"type": "slot", "slot": "target_pointer"}])
		mx, my, mw, mh = next(w["rect"]["px"] for w in b["windows"] if w["id"] == "battle.message").values()
		message = lambda name, visible: self.window(name, mx, my, mw, mh, frame="battle", visible=visible, elements=[  # noqa: E731
			{"type": "group", "alpha": "banner_alpha", "elements": [self.text("banner", 8, 8, max_width=mw - 16, ellipsis=False, color="banner_cancel ? 'bad' : 'text'")]}])
		rx, ry, rw, rh = next(w["rect"]["px"] for w in b["windows"] if w["id"] == "battle.results").values()
		result = self.window("result", rx, f"{{{ry + rh}}} - {{16}} * min(len(result_lines) + 1, 6) - {{8}}", rw, "{16} * min(len(result_lines) + 1, 6) + {8}",
			frame="battle", visible="phase == 'ended'", elements=[
			self.text("outcome", 8, 8, max_width=rw - 16, ellipsis=False),
			{"type": "repeater", "items": "result_lines", "count": "min(len(result_lines), 5)", "x": self.n(8), "y": self.n(24), "dy": self.n(16), "template": [
				self.text("text", 0, 0, max_width=rw - 16, ellipsis=False, color="kind == 'fallen' ? 'bad' : 'text'")]}])
		windows = [
			{"name": "stage", "elements": [{"type": "slot", "slot": "stage"}]},
			strip,
			self.window("vehicle", 208, 144, 96, 24, frame="battle", visible="len(vehicle) > 0", elements=[
				{"type": "repeater", "items": "vehicle", "template": [self.text("name", 8, 8, max_width=80, ellipsis=False)]}]),
			message("name_plate", "banner != '' && banner_plate"),
			{"name": "effects", "elements": [{"type": "slot", "slot": "effects"}]},
			self.window("log", 16, 8, 288, 4 * 16 + 16, frame="battle", visible="log_shown", elements=[
				{"type": "repeater", "items": "log_lines", "x": self.n(8), "y": self.n(8), "dy": self.n(16), "template": [self.text("text", 0, 0, color="newest ? 'text' : 'dim'")]}]),
			message("banner", "banner != '' && !banner_plate"),
			command,
			# The original shows neither a description strip nor a keys line; the code places by both.
			self.window("description", 16, 8, 288, 40, frame="battle", visible="false"),
			self.window("keys", 0, 224, 320, 0, frame="none", visible="false"),
			result,
		]
		return {"version": 1, "params": params, "windows": windows}


def main() -> int:
	ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
	ap.add_argument("--ui", type=Path, default=REPO / "source-material/import/ui", help="extract_ui.py's output (original-ui.json)")
	ap.add_argument("--builtin", type=Path, required=True, help="the sample's --export-placeholders directory (its ui/ files)")
	ap.add_argument("-o", "--out", type=Path, default=REPO / "source-material/import/assets", help="the asset directory to write ui/ into")
	ap.add_argument("--scale", type=int, default=3, help="screen pixels per original pixel (3: 960x672, the sample's 48-pixel field cell)")
	args = ap.parse_args()

	spec = json.loads((args.ui / "original-ui.json").read_text())
	if spec.get("format") != "psiv-original-ui" or spec["logical_resolution"] != {"w": 320, "h": 224}:
		sys.exit("convert_ui: not an original-ui.json for the 320x224 screen")
	b = Builder(spec, args.scale)
	builtin = args.builtin / "ui"
	files = {
		"styles": b.styles(),
		"dialogue": b.dialogue(),
		"field": b.field(),
		"inn": b.inn(),
		"confirm": b.confirm(),
		"title": b.title(),
		"sound_test": b.sound_test(),
		"load_game": b.load_game(),
		"menu": b.menu(),
		"menu_items": b.menu_items(),
		"menu_status": b.menu_status(),
		"menu_equip": b.menu_equip(),
		"menu_order": b.menu_order(),
		"menu_options": b.menu_options(),
		"save_slots": b.save_slots(),
		"shop": b.shop(),
		"save_prompt": b.save_prompt(),
		"pause": b.pause(),
		"travel": b.travel(),
		"quest_log": b.overlay("quests"),
		"text_log": b.overlay("log"),
		"name_entry": b.name_entry(),
	}
	front = b.battle()
	files["battle_front"] = front
	files["battle_side"] = json.loads(json.dumps(front))
	for screen in AREA_PAGES:
		files[screen] = b.area_page(json.loads((builtin / f"{screen}.json").read_text()), (16, 16, 288, 192))
	out = args.out / "ui"
	out.mkdir(parents=True, exist_ok=True)
	for name, data in files.items():
		(out / f"{name}.json").write_text(json.dumps(data, indent="\t", ensure_ascii=False) + "\n")
	print(f"convert_ui: {len(files) - 1} screen files and styles.json in {out} at {320 * args.scale}x{224 * args.scale}")
	return 0


if __name__ == "__main__":
	raise SystemExit(main())
