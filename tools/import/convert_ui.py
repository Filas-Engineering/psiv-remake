#!/usr/bin/env python3
"""Writes the MonoGame sample's layout files (docs/ui-layout.md) from the original's extracted user interface.

`original-ui.json` (extract_ui.py) gives every window rectangle, text anchor, row step, cursor and palette of Phantasy
Star IV (USA). This turns them into `ui/styles.json` and one file per screen of the sample, in the original's 320x224
coordinates (times `--scale`, 1 by default: the sample fits the frame to the window at whole multiples), so an asset
directory draws the sample's screens with the original's windows, 8x8 menu text, 8x16 dialogue text and red cursor,
on a 16-pixel field cell. The art the files name (`ui/frame.png`, `ui/frame_battle.png`, `ui/slot.png`,
`ui/slot_battle.png`, `ui/mark.png`, `ui/divider_battle.png`, `ui/title.png`, the battle's command icons and cursor
`ui/battle_*.png`), the fonts' scales and the story panels' value map (`pictures/panel_values.json`) come from
convert_assets.py; the sound values from the audio import's catalog and manifest.

Python 3 standard library only. Writes ROM-derived layout data: the output stays in source-material/, never commit it.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from convert_assets import SEGA_END, SEGA_FINAL, SEGA_LOOP, sega_strip  # noqa: E402

REPO = Path(__file__).resolve().parents[2]

# The Mega Drive DAC ladder convert_assets.py draws the art with; the extraction's colors are level x 36.
DAC = (0, 52, 87, 116, 144, 172, 206, 255)

# Every text draws at 8 times the scale: with convert_assets.py's font scales (menu 1 over 8, dialogue 2 over 16) both
# fonts draw one file pixel a pixel at scale 1.
TEXT = 8

# HP and TP as the original writes them in every window (text bytes $78-$7A): the font's private-use letters
# (convert_assets.py).
HP_LABEL, TP_LABEL = "\ue000\ue001:", "\ue002\ue001:"
# The battle skill list's uses mark (convert_assets.py: tile $6FF of the battle).
USES_MARK = "\ue003"

# The letters of the list captions' cartridge words (convert_text.py's UI_WORDS): ITEM, WHO?, WHOSE?, TO?, SYS.
CAPTIONS = {"ui.menu.tab.items": 4, "ui.menu.caption.who": 4, "ui.menu.caption.whose": 6, "ui.menu.caption.to": 3, "ui.menu.caption.system": 3, "ui.items.can_equip": 5}

# convert_assets.py's ui/battle_NAME.png: loc_771C's icons in the command byte's order. The sample's command menu starts
# with the command window's five (attack, technique, skill, item, defend), then escape, macro and auto.
BATTLE_ICONS = ("none", "attack", "technique", "skill", "item", "defend", "paralyzed", "asleep", "fallen", "empty")
COMMAND_ICONS = BATTLE_ICONS[1:6]


def ladder(hex_colour: str) -> str:
	"""#RRGGBB at level x 36 to the same levels on the DAC ladder."""
	v = [int(hex_colour[i : i + 2], 16) for i in (1, 3, 5)]
	return "#" + "".join(f"{DAC[min(7, round(c / 36))]:02x}" for c in v)


class Builder:
	def __init__(self, spec: dict, k: int, panel_values: dict, sound_values: dict):
		self.spec = spec
		self.k = k
		self.size = TEXT * k
		self.screens = spec["screens"]
		self.panel_values = panel_values
		self.sound_values = sound_values
		# Converted piece ids whose browsing in the stock opens no equip window (shop_no_wear_window).
		self.no_wear_window: list[str] = []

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

	def window(self, name: str, x, y, w, h, frame: str = "panel", elements: list | None = None, grow: bool = True, **extra) -> dict:
		out = {"name": name}
		for key, v in (("x", x), ("y", y), ("w", w), ("h", h)):
			out[key] = self.n(v) if isinstance(v, int) else self.e(v)
		out["frame"] = frame
		# Window_Draw and Battle_CreateWindow open a window from its middle, full height, two cells wider a frame, its
		# contents once it has its width; closing runs the other way. Both work in whole cells (`cell`): the first two
		# cells start at the cell left of the middle (Window_Draw's lea -$2(a0,d3.w), loc_FBE's (width - shown) & $FFFE),
		# the left side moves a cell a frame until it meets the window's, and a window of an odd number of cells takes its
		# last cell on the right.
		# The battle's (loc_FBE, loc_FF8, EnemyGroup_ShowNames) start at two cells on their first frame and step a frame
		# (`step_ms` 16, the sample's frame).
		if grow and frame == "battle":
			out["open"] = {"kind": "grow_x", "step": self.n(16), "step_ms": 16, "cell": self.n(8)}
			out["close"] = {"kind": "grow_x", "step": self.n(16), "step_ms": 16, "cell": self.n(8)}
		elif grow and frame == "panel":
			ms = round(-(-(w if isinstance(w, int) else 160) // 16) * 1000 / 60)
			out["open"] = {"kind": "grow_x", "ms": ms, "step": self.n(16), "cell": self.n(8)}
			out["close"] = {"kind": "grow_x", "ms": ms, "step": self.n(16), "cell": self.n(8)}
		out.update(extra)
		out["elements"] = elements or []
		return out

	def text(self, value: str, x, y, **extra) -> dict:
		out = {"type": "text", "value": value, "x": self.n(x) if isinstance(x, int) else self.e(x), "y": self.n(y) if isinstance(y, int) else self.e(y), "size": self.size}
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
		"""An HP or TP number: the bold digits (convert_assets.py's battle numbers font)."""
		number = self.number(value, right, y, digits, **extra)
		return [{"type": "role", "role": "battle_numbers"}, number, {"type": "role", "role": "menu"}]

	def slot(self, x, y, battle: bool = False, **extra) -> dict:
		return {"type": "pointer", "cursor": "slot_battle" if battle else "slot", "x": self.n(x) if isinstance(x, int) else self.e(x),
			"y": self.n(y) if isinstance(y, int) else self.e(y), "size": self.n(8), **extra}

	def red(self, x, y, cursor: str = "red", **extra) -> dict:
		return {"type": "pointer", "cursor": cursor, "x": self.n(x) if isinstance(x, int) else self.e(x), "y": self.n(y) if isinstance(y, int) else self.e(y),
			"size": self.n(8), **extra}

	def options(self, items: str, selected: str, x: int, y: int, text: str = "text", battle: bool = False, step: int = 16, enabled: str | None = None,
			first: str | None = None, most: int | None = None, cursor: str = "red") -> dict:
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
			self.red(0, 0, cursor, visible=f"i == {selected}"),
			{"type": "text", "value": text, "x": self.n(16), "size": self.size, "color": colour},
		]
		if shown:
			for el in template:
				el["visible"] = f"({el['visible']}) && {shown}" if "visible" in el else shown
				el["y"] = row_y
		return {"type": "repeater", "items": items, "x": self.n(x), "y": self.n(y), "layout": "column", "dy": 0 if shown else self.n(step), "template": template}

	def list_rows(self, items: str, state: str, x: int, y: int, w: int, h: int, text: str = "text", active: str | None = None, battle: bool = False,
			enabled: str | None = None, right: str | None = None, right_x: int | str = 0, extra_row: list | None = None, text_width: int | None = None,
			two_lines: bool = False, **more) -> dict:
		"""A scrolling list in the original's look: slot box, label two cells right, the red box on the cursor's row. The
		list reaches 8 pixels past `w`, under the window frame's right edge, so the scroll bar stands clear of the rows."""
		colour = f"({enabled}) ? 'text' : 'dim'" if enabled else "text"
		row = [
			self.slot(0, 0, battle),
			self.red(0, 0, visible="selected" if active is None else f"selected && ({active})"),
			{"type": "text", "value": text, "x": self.n(16), "size": self.size, "color": colour, "max_width": self.n(text_width or w - 16), "ellipsis": False},
		]
		# A row longer than the list wraps over two 8-pixel lines in its 16.
		if two_lines:
			row[-1].update({"wrap": True, "lines": 2, "line_height": self.n(8)})
		if right:
			row.append({"type": "text", "value": right, "x": 0, "w": self.n(right_x) if isinstance(right_x, int) else self.e(right_x), "align": "right", "size": self.size, "color": colour})
		row += extra_row or []
		out = {"type": "list", "items": items, "state": state, "x": self.n(x), "y": self.n(y), "w": self.n(w + 8), "h": self.n(h), "row_height": self.n(16), "row": row}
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
		# Battle_UpdateRedCursor(2): the red box $19 frames, the empty one $F ($FFFF41D2, $FFFF41D4), counted only while a
		# battle menu waits; the battle clears both as it loads ($FFFF4000-$47FF), so its first wait starts on the empty
		# box. The sample times it from the window's showing.
		battle_blink = {"blink_ms": round(0xF * 1000 / 60), "blink_shown_ms": round(0x19 * 1000 / 60), "blink_origin": "window"}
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
				# The guild board (loc_71A96) inks a paid job with $A000 and a job not listed yet with $E000: colour 15 of
				# the guild map's ($57) lines 1 and 3. Line 3's is the window palette's colour 11.
				"done": "#ff3474",
				"pending": ladder(field[11]["hex"]),
				"tp": ladder(field[9]["hex"]),
				"track": fill,
				"black": "#000000",
				"white": "#ffffff",
				"battle_fill": ladder(battle[14]["hex"]),
				# loc_7634's status inks (colour 15 of battle lines 0, 1 and 2: $2CE, $CC4, $62E) on the DAC ladder.
				"poisoned": "#ffce34",
				"paralyzed": "#57cece",
				"asleep": "#57cece",
				"fallen": "#ff3474",
				"clear": "#00000000",
			},
			"sizes": {"small": self.size, "body": self.size, "title": self.size, "line": 16 * k},
			"text_styles": {
				"small": {"size": "size_small"},
				"small_dim": {"size": "size_small", "color": "dim"},
				"hint": {"size": "size_small", "color": "dim", "role": "hint"},
				"body": {"size": "size_body"},
				"title": {"size": "size_title"},
				# The boxless text (the prologue's, the ending's): palette line 2's colour 15 at $EEE.
				"narration": {"size": "size_body", "color": "white"},
			},
			"frames": {
				"panel": {"type": "nine_slice", "image": "ui/frame.png", "border": 8, "scale": k},
				"battle": {"type": "nine_slice", "image": "ui/frame_battle.png", "border": 8, "scale": k},
				"vehicle": {"type": "nine_slice", "image": "ui/frame_vehicle.png", "border": 8, "scale": k},
				"divider": {"type": "nine_slice", "image": "ui/divider_battle.png", "border": 8, "scale": k},
				**{f"icon_{name}": {"type": "nine_slice", "image": f"ui/battle_{name}.png", "border": 1, "scale": k} for name in BATTLE_ICONS},
				"fill": {"type": "fill", "color": "panel"},
				# The title's glowing block around the slot chosen (its light green, as the capture shows it).
				"chosen": {"type": "outline", "color": "#6cfc6c", "thickness": k},
				"none": {"type": "none"},
			},
			"cursors": {
				"pointer": {"type": "image", "image": "ui/cursor.png", "size": 8 * k},
				"red": {"type": "image", "image": "ui/cursor.png", "size": 8 * k, "blink_ms": blink_ms},
				# A list's red box stays drawn, steady, while a window it opened takes the cursor.
				"red_still": {"type": "image", "image": "ui/cursor.png", "size": 8 * k},
				"slot": {"type": "image", "image": "ui/slot.png", "size": 8 * k},
				"slot_battle": {"type": "image", "image": "ui/slot_battle.png", "size": 8 * k},
				"slot_vehicle": {"type": "image", "image": "ui/slot_vehicle.png", "size": 8 * k},
				"slot_vehicle_menu": {"type": "image", "image": "ui/slot_vehicle_menu.png", "size": 8 * k},
				"red_battle": {"type": "image", "image": "ui/cursor.png", "size": 8 * k, **battle_blink},
				"red_vehicle": {"type": "image", "image": "ui/cursor_vehicle.png", "size": 8 * k, **battle_blink},
				"red_vehicle_still": {"type": "image", "image": "ui/cursor_vehicle.png", "size": 8 * k},
				"mark": {"type": "image", "image": "ui/mark.png", "size": 8 * k},
				"command": {"type": "image", "image": "ui/battle_cursor.png", "size": 16 * k},
			},
			"timings": {
				# RunText waits Message_Speed + 1 frames a character (settings 0 to 4: 1 to 5 frames, 59.9 to 12.0 a second
				# at 59.92 Hz): FST (0), the default (2) and SLW (4).
				"text_speed": {"slow": 12, "normal": 20, "fast": 60},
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
				# The sound driver starts a track at once: the original cuts.
				"music_fade_ms": 0,
				# Sound_StopMusic is the driver's FadeOut: 15 volume steps, one each 2 frames.
				"music_stop_ms": round(30 * 1000 / 59.92),
				# An exit fades the screen out before the map loads (PalFadeOut_ClrSpriteTbl: every color nibble down 1 a
				# frame, black within 14 frames).
				"map_fade_out_ms": round(14 * 1000 / 59.92),
				# GameMode_LoadFieldMap ends on FieldRoutine_PlaceName's frame (loc_664B0, no name to show: VInt_Prepare) and
				# FieldRoutine_Controls' RunEvents finds an arrival event the frame after; FieldRoutine_Event runs it on the
				# third (map_hold_events "wait" holds it past the fade-in that long).
				"map_hold_event_ms": round(2 * 1000 / 59.92),
				# BattleObj_BattleEnd counts 120 frames after a win and 60 after the party runs, then loc_44CA plays the
				# field's track again (Saved_Sound_Index) under the result window.
				"victory_field_music_ms": round(120 * 1000 / 59.92),
				"escape_field_music_ms": round(60 * 1000 / 59.92),
				# A lost battle's message waits 120 frames before the game goes back to the Sega screen.
				"game_over_return_ms": round(120 * 1000 / 59.92),
			},
			# The field's cell is the original's 16 pixels; a shake moves it 3 (the sample's 10 at 48). The notices the
			# code draws (the menus', shop's, travel's and Load screen's `toasts` slots) are one-row windows at the 26x5
			# message window's place (chests, saves and purchases speak in it in the original), stacked up to four.
			# The developer tools at half their 1280x720 sizes, the bitmap font's text too, and the badge in the bottom left
			# corner under the windows (in the tools' units, the frame's pixels times two). The camera follows the leader
			# only past the view's center, as the original's does, so a scene that places the leader leaves it.
			"params": {"field_cell": 16 * k, "field_camera_pull": 1, "field_interact_faced": 1, "field_shake": 3 * k, "toast_h": 24 * k, "toast_gap": 0, "toast_pad": 8 * k, "toast_text_y": 8 * k, "dev_scale": 50,
				"dev_scale_bitmap": 1, "dev_badge_x": 4, "dev_badge_y": 430 * k},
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
		"""A YES / NO window: `letters` wide labels (the original's three; wider for the sample's longer words, growing
		leftward from the original's right edge)."""
		x, y, w, h = rect
		x -= 8 * (letters - 3)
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
		# The windows hold their place against the frame's bottom and middle (`top` is the box's y, the frame's bottom less
		# the box and its margin), so a wider or taller frame (fill window) does not leave them floating: at 320x224
		# every one lands where it did.
		ox, oy = "(W - {320}) / 2", "H - {224}"
		box = self.window("box", f"{ox} + {{{bx}}}", "top", bw, bh, visible="box_visible", elements=[
			{"type": "role", "role": "dialogue"},
			{"type": "group", "visible": "has_line", "elements": [
				self.text("line", 8, 8, name="line", wrap=True, max_width=256, lines=2, line_height=16, reveal="revealed"),
				# The page arrow blinks from the moment the box is all shown, when more of the line follows (TextCtrlCode_Interrupt
				# draws none before $FF or $F7; RunText3 none at all): 26 frames shown, then 26 hidden and 16 shown.
				{"type": "image", "name": "arrow", "visible": f"all_shown && more && !auto_line && (shown_ms < {round(26000 / 60)} || (shown_ms - {round(26000 / 60)}) % {round(42000 / 60)} >= {round(26000 / 60)})",
					"image": "page_arrow",
					"x": self.n(arrow["x"]), "y": self.n(arrow["y"]), "w": self.n(16), "h": self.n(8)},
			]},
			{"type": "group", "visible": "has_choice", "elements": [self.text("prompt", 8, 8, wrap=True, max_width=256, lines=2, line_height=16)]},
			{"type": "role", "role": "menu"},
		])
		# Interaction_DisplayDialogue slides the box with Window_Render_Mode bit 1, two steps a frame: half the frames.
		steps = -(-bw // 16)
		for way in ("open", "close"):
			box[way]["ms"] = round(-(-steps // 2) * 1000 / 59.92)
		# The portrait window opens instantly above the box (TextCtrlCode_Portrait): its own art fills the 6x6 cells. In a
		# panel cutscene it is Event.$4, on the box's top edge (portrait.window_cutscene).
		cutscene = self.screens["dialogue"]["facts"]["portrait.window_cutscene"]["value"]["screen_px"]
		portrait = self.window("portrait", f"{ox} + {{{px}}}", f"top - {{{by - py}}}", pw, ph, frame="none", visible="box_visible && portrait >= 0 && len(pictures) == 0", elements=[
			{"type": "image", "name": "portrait", "image": "portrait", "x": 0, "y": 0, "w": self.n(pw), "h": self.n(ph)}])
		portrait_panels = self.window("portrait_cutscene", f"{ox} + {{{cutscene['x']}}}", f"{oy} + {{{cutscene['y']}}}", pw, ph, frame="none", visible="box_visible && portrait >= 0 && len(pictures) > 0", elements=[
			{"type": "image", "name": "portrait", "image": "portrait", "x": 0, "y": 0, "w": self.n(pw), "h": self.n(ph)}])
		# Every question of the original but the Hunters' Guild's board is a YES / NO (`ask`); the board is the one list
		# (`choice`, more than two options). It opens in Event.$B's place, 160 wide from cell (16, 2), with its prompt's
		# first page (the cursor comes with the last, `prompt_pages`), its options two cells apart with their slot boxes,
		# a paid job in red and one not listed yet in yellow (`option_states`), and stays up, the answered row marked,
		# under the job's description and its YES / NO (the kept choice).
		listed = "len(option_rows) > 2"
		active = f"has_choice && {listed}"
		choice = self.yes_no("choice", "options", "cursor", self.rect("dialogue", "Dialogue.$3"), visible=f"has_choice && !({listed})")
		cx, cy = choice["x"], choice["y"]
		choice["x"] = f"{ox.replace('{320}', str(320 * self.k))} + {cx}"
		choice["y"] = f"top - {by * self.k - cy}"
		guild = next(e for e in self.spec["window_groups"]["Event"]["entries"] if e["id"] == "Event.$B")
		gx, gy, gw = (guild["rect"]["px"][k] for k in ("x", "y", "w"))
		rows = f"({listed}) ? option_rows : kept_rows"
		chosen = f"({active}) ? cursor : ({listed}) ? -1 : kept_cursor"
		board = self.window("board", f"{ox} + {{{gx}}}", gy, gw,f"{{16}} * len({rows}) + {{8}}", visible=f"({listed}) || kept_visible", elements=[
			{"type": "repeater", "items": rows, "x": self.n(8), "y": self.n(8), "layout": "column", "dy": self.n(16), "template": [
				self.slot(0, 0), self.red(0, 0, visible=f"i == ({chosen})"),
				{"type": "text", "value": "text", "x": self.n(16), "size": self.size, "color": "state_color != '' ? state_color : 'text'"}]}])
		# convert_assets.py's story panels are whole-screen pictures, each clear but for its own cells: the stack of
		# those up, bottom first, at the origin under the windows, as the original's planes are.
		# The intro's narration picture is opaque: in a frame larger than the screen it takes the whole frame in black.
		backdrop = {"name": "picture_backdrop", "visible": "picture_top == 'prologue_bg'", "frame": "none", "elements": [{"type": "fill", "w": "W", "h": "H", "color": "black"}]}
		picture = {"name": "picture", "visible": "len(pictures) > 0", "x": self.e(ox), "y": self.e(oy), "w": self.n(320), "h": self.n(224), "frame": "none", "elements": [
			{"type": "repeater", "items": "pictures", "dx": 0, "template": [
				{"type": "image", "image": "picture", "w": "picture_w", "h": "picture_h"}]}]}
		# The box always sits at the bottom (Dialogue.$1): `top` and the inn and the panels' room follow it. The panels
		# stack (Panel_Create draws over those up, Panel_Destroy puts back what the last one covered).
		params = {"box_h": self.n(bh), "box_margin": self.n(224 - by - bh), "box_top": f"H - {self.n(224 - by)}", "picture_stack": 1}
		# The text import starts the lines the original writes without a box with `{narration}` (the prologue's screens,
		# the ending's last four as one): RunText2 (d4 = 1) writes each line whole, as soon as it comes up (the events
		# put the landscape up and wait Event_GameStart's 60 frames first), and keeps each screen up without a button for the
		# 20 frames of GameStart_FadeToWhite's loop and the 900 of VInt_PrepareLoop $383, then fades it out (the
		# window's close). The window takes a fifth row so a four-line screen does not fill it (a full window waits for a
		# press); the next screen starts it afresh. The events must not wait those 920 frames again after the line.
		# VInt_PrepareLoop clears Joypad_Held each frame of the hold, so no press hurries or ends a screen.
		params.update({"narration_when": "tagged", "narration_lines": 5, "narration_cps": 100000, "narration_delay_ms": 0,
			"narration_wait": "auto", "narration_hold_ms": round(920 * 1000 / 59.92), "narration_press": "ignore"})
		# A held button speeds the reveal to a character a frame (RunText skips its wait while A, B or C is held) but never
		# completes the page at once.
		params.update({"reveal_confirm": "hold", "reveal_hold_cps": 60})
		# The ending's `auto` lines (RunText3): a character a frame, each page held 9 frames a character.
		params.update({"auto_cps": 60, "auto_hold_ms_per_char": round(9 * 1000 / 59.92)})
		# RunText draws a character and then waits (Message_Speed + 1 frames, RunText3 a frame): a page's first character
		# is on screen the frame its text starts, as the ending's lines show (Window_Create's box and the waits before it,
		# then the character on the next frame).
		params["reveal_start"] = "at_once"
		# A dialogue opens with the selection sound (the captures, INTEGRATION.md 98).
		params["dialogue_open_sound"] = "sfx_selection"
		# A question is part of its message: RunText types it out with its portraits and staging codes, its pages wait
		# with the arrow and no sound, and TextCtrlCode_YesNo opens over its last page (`prompt_reveal`).
		params.update({"prompt_reveal": 1, "prompt_advance_sound": ""})
		# B, C and A go on and speed up the text, Start too before the last page (RunText, loc_6A428); B answers NO with no
		# sound (loc_6A32E).
		params.update({"back_advances": 1, "yes_no_back": 1})
		return {"version": 1, "params": params, "tags": self.dialogue_tags(), "option_states": {"done": "done", "pending": "pending"},
			"windows": [backdrop, picture, placename, board, box, portrait, portrait_panels, choice, self.narration_window()]}

	def narration_window(self) -> dict:
		"""The boxless text (screens.narration): four 8x16 lines straight on plane A, three rows apart from row 8, 32
		characters wide, in palette line 2's colour 15: from cell (5, 8) over the prologue's landscape, from cell (3, 8)
		on the ending's black (Cutscene_Ending, rev 1: $FFFF8406). The colour starts at $666 and GameStart_FadeToWhite
		adds $222 every 4 frames to $EEE (16 frames); GameStart_PlaneAFadeOut takes it back to $666 over 16 frames and
		clears the plane, in its 20-frame loop."""
		facts = self.spec["screens"]["narration"]["facts"]["narration.game_start_layout"]["value"]
		lines = facts["lines"]
		x, y = 8 * lines[0]["abs_cell"]["col"], 8 * lines[0]["abs_cell"]["row"]
		pitch = 8 * facts["line_pitch_rows"]
		fade = round(16 * 1000 / 60)
		return self.window("narration", f"(W - {{320}}) / 2 + (picture_top == 'prologue_bg' ? {{{x}}} : {{24}})", f"H - {{224}} + {{{y}}}", 256, pitch * (len(lines) - 1) + 16, frame="none", visible="narration_visible", z=10,
			open={"kind": "fade", "ms": fade}, close={"kind": "fade", "ms": fade}, elements=[
				{"type": "role", "role": "narration"},
				{"type": "repeater", "items": "narration_rows", "dy": self.n(pitch), "template": [
					{"type": "text", "value": "text", "style": "narration"}]},
				{"type": "role", "role": "menu"}])

	def dialogue_tags(self) -> dict:
		# The text import's staging codes (TEXT.md). `{sound:N}` and `{sound_alt:N}` carry the ROM's sound number: a
		# music number ($81 on) plays that track as the scene's music, the driver's Sound_StopMusic ($FB) fades it
		# out and Sound_StopAll ($FE) cuts it, its effect stops ($FC, $FD) do nothing here, and the effects the audio import
		# gives a cue for play it. `{panel:N}` puts convert_assets.py's picture of panel N on the stack and
		# `{panel_hide:N}` takes it off. TextAction_PauseMusic and TextAction_ResumeMusic pause and resume the music. The
		# palette and effect codes have no action.
		sound = {"action": "cue", "values": self.sound_values["cues"], "cases": self.sound_cases()}
		return {
			"sound": sound,
			"sound_alt": sound,
			"panel": {"action": "picture", "values": self.panel_values},
			"panel_hide": {"action": "picture_hide", "values": self.panel_values},
			"panel_clear": {"action": "picture_clear"},
			"panels_clear": {"action": "picture_clear"},
			"portrait_off": {"action": "portrait_off"},
			"palette": {"action": "log"},
			"fx": {"action": "log"},
			"music_pause": {"action": "music_pause"},
			"music_resume": {"action": "music_resume"},
			"music": {"action": "music"},
			"music_stop": {"action": "music_stop"},
			"music_cut": {"action": "music_cut"},
		}

	def sound_cases(self) -> list[dict]:
		cases = []
		music = sorted((int(n), track) for n, track in self.sound_values["music"].items())
		for n, track in music:
			if cases and cases[-1]["to"] == n - 1:
				cases[-1]["to"] = n
				cases[-1]["ids"].append(track)
			else:
				cases.append({"from": n, "to": n, "action": "music", "ids": [track]})
		return cases + [{"value": "251", "action": "music_stop"}, {"value": "252", "action": "log"},
			{"value": "253", "action": "log"}, {"value": "254", "action": "music_cut"}]

	def place_name_window(self) -> dict:
		"""PlaceName.$0-$8: a 3-cell-tall window at y 56 as wide as the name and a cell each side, centered by whole
		cells (x = 160 - width / 16 cells); the name at cell (1, 1)."""
		w = "measure_unscaled(banner_title, size_body) + {16}"
		return self.window("banner", "W / 2 - (" + w + ") / {16} * {8}", 56, w, 24, grow=False, elements=[
			self.text("banner_title", 8, 8, scaled=False)])

	def field(self) -> dict:
		placename = self.place_name_window()
		placename["visible"] = "banner_visible"
		# A chest's find, a save or a purchase shows in the 26x5 message window at the bottom (TreasureChest.$0,
		# System.$6): the newest notice over its two rows, or the two newest a row each, the older on top (a chest's
		# opening line over its find, as the chest window writes them).
		x, y, w, h = self.rect("chest", "TreasureChest.$0")
		shown = "min(2, len(toasts))"
		toasts = self.window("toasts", x, y, w, h, visible="len(toasts) > 0", elements=[
			{"type": "repeater", "items": "toasts", "count": shown, "x": self.n(8), "y": self.n(8), "dy": 0, "template": [
				{**self.text("text", 0, 0, wrap=True, max_width=w - 16, lines=2, line_height=16, alpha="alpha", scaled=False),
					"y": f"({shown} - 1 - i) * {self.n(16)}", "lines": f"3 - {shown}"}]}])
		# The original has no interaction prompt (FieldControls_GetInput acts on the press alone): the field draws none.
		# The original says nothing on arriving in an area, and an arrival's event waits for the map load's black hold and
		# its fade-in (`map_hold_events`).
		# Field notices' sounds (`notice_cues`): the Ice Digger breaking a block plays SFXID_IceBroken (TileColl_IceBlock);
		# poison, paralysis wearing off and a machine standing up play none.
		# Nor has it a line of its own for a job taken, a save loaded, a rest (RecoverStats heals without a word: the inns'
		# keepers speak, Event_Recovery only flashes the palette), or a pointer whose walk can find no path:
		# `quiet_notices`.
		# A follower is an object that only walks toward the one ahead once it moves (FieldObj_GetAutoInput): a member an
		# event put down stands there until the leader sets off (`scene_members`); a battle an event starts (RunEventBattle, into
		# FieldRoutine_Battle2) loads the map again on its end, every member back on the leader's cell (`battle_members`).
		# The Ladea Tower's and the Air Castle's song (build_all.py's comment over SONG_LOOPS): after a battle (loc_44CA) or a
		# load the entrance maps play MusicID_DungeonArrange2Cont, the song without its opening (`music_loops`); the maps
		# past them have that track as their song, which finds Dungeon Arrange 2 playing as Saved_Sound_Index says it is
		# (`music_kept`).
		# A chest's message window (loc_66D66: the found line and ChestFlags_Set, then loc_66DEE waits for a press and
		# destroys the window) closes before the field loop runs the map's run events again (RunEvent_PsycoWandFound on
		# ChestFlag_PsycoWand): `chest_events`.
		# Nothing gives the map's song back when an event ends: only a map load whose song is not Saved_Sound_Index
		# (GameMode_LoadFieldMap, loc_51818's cmp) or a battle's end (loc_44CA) plays it, so a scene's music goes on over the
		# field (`scene_end_music`).
		# Win_PlaceName's window goes on a press 6 frames after it opens, on the map's first visible frame 68 frames after
		# the exit (`banner_skip_ms`, with game.json's `arrive_hold_skip_ms`).
		return {"version": 1, "params": {"arrive_toast": 0, "map_hold_events": "wait", "banner_skip_ms": round((68 + 0x78 - 0x72) * 1000 / 59.92), "music_loops": "music.dungeon_arrange2=music.dungeon_arrange2_cont",
			"music_kept": "music.dungeon_arrange2_cont=music.dungeon_arrange2", "chest_events": "wait", "scene_end_music": "keep",
			"notice_cues": "game.barrier_broken=ice_broken", "quiet_notices": "game.job.available game.loaded game.rested ui.field.no_way", "scene_members": "stay", "battle_members": "line"},
			"windows": [placename, toasts]}

	def margin_toasts(self, x: int, y: int, w: int, h: int) -> dict:
		"""The shop's and travel screen's `toasts` slot, whose `x` is the margin from the screen's right edge and `y` the
		bottom the notices stack up from: right-aligned to the window `x, y, w, h`'s right edge, up from its bottom."""
		return {"name": "toasts", "elements": [{"type": "slot", "slot": "toasts", "x": self.n(320 - x - w), "y": self.n(y + h), "w": 0, "h": 0}]}

	def toasts_slot(self, x: int, y: int, w: int, h: int) -> dict:
		"""The code's notices as the 26x5 message window: a `toasts` slot whose right edge and bottom the boxes take
		(the menu's, Load screen's and options' slots stack them up from `y + h`, right-aligned to `x + w`)."""
		return {"name": "toasts", "elements": [{"type": "slot", "slot": "toasts", "x": self.n(x), "y": self.n(y), "w": self.n(w), "h": self.n(h)}]}

	def keeper(self) -> dict:
		"""Shop.$1: the keeper's portrait (Win_ShopMain draws it at cell (6, 7), its own art holding the frame)."""
		x, y, w, h = self.rect("shop.main", "Shop.$1")
		return self.window("keeper", x, y, w, h, frame="none", visible="keeper >= 0", elements=[
			{"type": "image", "image": "keeper", "w": self.n(w), "h": self.n(h)}])

	def inn(self) -> dict:
		"""Win_ShopMessage's inn: the welcome alone, then on a button the price, YES / NO (Shop.$4) once it is shown (a
		button later in the captures), then the rest's outcome (the keeper's thanks, and the inn closes) or on NO the
		keeper's declined line (`decline`); the keeper's lines in the message window (`voice_line`). The keeper's screen opens
		with the selection sound (Interaction_ChkShop) and the presses that turn the keeper's lines play none, only YES / NO
		does (the captures: the talk press and the YES sound, the welcome's and the price's presses do not)."""
		mx, my, mw, mh = self.rect("shop.main", "Shop.$0")
		return {"version": 1, "flow": ["welcome", "price", "choice", "result", "decline"],
			"params": {"open_sound": "confirm", "silent_steps": "welcome price result"}, "windows": [
			self.window("money", mx, my, mw, mh, elements=[self.number("money", 64, 8, 7), self.text("'MST'", 72, 8)]),
			self.keeper(),
			self.message_box("box", "voice_line"),
			self.yes_no("choice", "options", "cursor", self.rect("inn.rest", "Shop.$4"), visible="step == 'choice'"),
		]}

	def confirm(self) -> dict:
		x, y, w, h = self.rect("dialogue", "Dialogue.$0")
		return {"version": 1, "windows": [
			self.window("box", x, y, w, h, elements=[self.text("question", 8, 8, wrap=True, max_width=w - 16, lines=2, line_height=16)]),
			self.yes_no("choice", "options", "cursor", self.rect("dialogue", "Dialogue.$3"), letters=12),
		]}

	# ------------------------------------------------------------------ title and the screens from it

	def title_art(self, name: str = "scene") -> dict:
		"""The title's plane B: the assets' title art in the scene slot (convert_assets.py's title_art; the logo is the
		start screen's, which the sample has not, so no window draws it)."""
		return {"name": name, "elements": [{"type": "slot", "slot": "scene"}]}

	def title(self) -> dict:
		# The start screen first ("start": the logo at cell (11, 3) and PRESS START BUTTON at cell (11, 22)), then the
		# menu: Other.$4 (START alone, 14x3 at 13,12) grows a row of two cells up per option to Other.$3 (three options,
		# 14x7 at 13,10); option text from cell (14, y + 1). CONTINUE, START and ERASE DATA are the original's entries,
		# START alone without a save; Load picks a slot as the original's CONTINUE does, and the sound test follows a
		# finished story as in the original.
		logo = self.spec["screens"]["title"]["facts"]["title.logo.placement"]["value"]["cell"]
		x, _, w, _ = self.rect("title", "Other.$4")
		options = [{"id": "continue", "when": "has_save"}, "new_game", "sound_test", {"id": "erase", "when": "has_save"}, "controls", "options", "enhancements"]
		# The first Start press skips the intro to the title picture (PRESS START BUTTON), the second opens the menu; the
		# music plays on through the crawl and its skip and stops when Start opens the menu (`start_music`).
		# The intro opens on the SEGA logo (GameMode_Sega), at power on and after the reset that is the original's only way
		# back to the title (`after_quit`); its music starts once the logo has faded in, and Start during the logo goes on
		# to its fade (`intro_logo_step`).
		params = {"continue": "choose", "after_defeat": "intro", "after_quit": "intro", "intro_end_music": "keep", "start_music": "stop",
			"intro_logo_step": "sega", "intro_music_ms": round(SEGA_LOOP * 1000 / 60)}
		return {"version": 1, "start": True, "intro": self.intro_steps(), "params": params, "options": options, "windows": [
			self.title_art(),
			# The logo picture holds PRESS START BUTTON and the copyright line under it (convert_assets.py's title_art).
			{"name": "logo", "visible": "start && logo >= 0", "elements": [
				{"type": "image", "image": "logo", "x": f"(W - {self.n(320)}) / 2 + {self.n(40)}", "y": self.n(logo[1] * 8), "w": "logo_w", "h": "logo_h"}]},
			self.window("box", x, "{104} - {8} * len(options)", w, "{16} * len(options) + {8}", visible="!start && !intro",
				elements=[self.options("options", "cursor", 8, 8)]),
			self.window("navigation", 8, 166, 304, 48, visible="!start && !intro", grow=False,
				elements=[self.text("hint", 8, 8, max_width=288, wrap=True, lines=2, line_height=12)]),
			self.intro_window(),
			{"name": "toasts", "elements": [{"type": "slot", "slot": "toasts"}]},
		]}

	# TitleRoutine_FadingTextLoop: Title_FadingTextData's four screens of two lines (TitleText), each line faded in and
	# out by $222 every 8 frames as plane B's scroll counts on. After a defeat the game resets and plays it as at power
	# on; the frames after the reset in the capture, each line from half its fade in to half its fade out (first line
	# up, second up, first gone, second gone), then the logo after the background's side wipe.
	INTRO_LINES = [(536, 606, 702, 766), (924, 996, 1092, 1148), (1301, 1381, 1469, 1533), (1693, 1765, 1917, 1981)]
	INTRO_LOGO = 2140

	def intro_steps(self) -> list[dict]:
		marks = [0, SEGA_FINAL, SEGA_END] + [frame for screen in self.INTRO_LINES for frame in screen] + [self.INTRO_LOGO]
		names = ["sega", "sega_out", "dark"] + [f"s{i}{part}" for i in range(len(self.INTRO_LINES)) for part in "abcd"]
		ms = lambda frames: round(frames * 1000 / 60)  # noqa: E731
		return [{"name": name, "ms": ms(b) - ms(a)} for name, a, b in zip(names, marks, marks[1:])]

	# Under the lines plane B's planet column (the title background's cells 6 to 13, x 48 to 111) scrolls up $2280 a
	# frame (16.16) and comes to rest where the title shows it 2048 frames after the reset (the capture).
	INTRO_SCROLL_END = 2048

	def intro_window(self) -> dict:
		"""The intro's lines over black: the first from cell (9, 11), the second from cell (9, 15), in the dialogue font
		(RunText2), over the planet's column of the title background, lower the earlier it is."""
		starts, at = [], 0
		for step in self.intro_steps():
			starts.append(at)
			at += step["ms"]
		elapsed = " : ".join(f"intro_index == {i} ? {ms}" for i, ms in enumerate(starts[:-1])) + f" : {starts[-1]}"
		end_ms = round(self.INTRO_SCROLL_END * 1000 / 60)
		px_a_ms = 0x2280 / 0x10000 * 60 / 1000
		down = f"max(0, ({end_ms} - (({elapsed}) + intro_ms)) * {px_a_ms:.6f})"
		# `src` in the picture's own pixels, the rest on the screen's.
		column = {"type": "image", "image": "'title:background'", "visible": f"{down} < 224", "src": [48, 0, 64, f"224 - {down}"],
			"x": self.n(48), "y": f"({down}) * {self.k}", "w": self.n(64), "h": f"(224 - {down}) * {self.k}"}
		elements = [{"type": "fill", "w": "W", "h": "H", "color": "black"}, column, *self.sega_logo(), {"type": "role", "role": "dialogue"}]
		for i in range(len(self.INTRO_LINES)):
			for line, steps, y in ((2 * i, ("a", "b"), 88), (2 * i + 1, ("b", "c"), 120)):
				elements.append({"type": "text", "key": f"ui.title.intro.{line}", "x": self.n(72), "y": self.n(y), "size": self.size, "color": "white",
					"visible": " || ".join(f"intro_step == 's{i}{step}'" for step in steps)})
		elements.append({"type": "role", "role": "menu"})
		return {"name": "intro", "visible": "intro", "elements": elements}

	def sega_logo(self) -> list[dict]:
		"""The SEGA logo's two steps: convert_assets.py's title/sega.png, the frame of the palette each moment shows."""
		_, runs = sega_strip()
		ms = lambda frames: round(frames * 1000 / 60)  # noqa: E731
		out = []
		for step, first, last in (("sega", 0, SEGA_FINAL), ("sega_out", SEGA_FINAL, None)):
			mine = [(f - first, i) for f, i in runs if f >= first and (last is None or f < last)]
			frame = str(mine[-1][1])
			for f, i in reversed(mine[:-1]):
				nxt = mine[mine.index((f, i)) + 1][0]
				frame = f"intro_ms < {ms(nxt)} ? {i} : {frame}"
			out.append({"type": "image", "image": "'title/sega.png'", "visible": f"intro_step == '{step}'", "src": [0, f"224 * ({frame})", 320, 224],
				"x": f"(W - {self.n(320)}) / 2", "y": 0, "w": self.n(320), "h": self.n(224)})
		return out

	def sound_test(self) -> dict:
		bx, by, bw, bh = self.rect("title", "Other.$9")
		hx, hy, hw, hh = self.rect("title", "Other.$7")
		return {"version": 1, "windows": [
			self.title_art(),
			self.window("box", 32, 16, 256, 152, elements=[self.list_rows("tracks", "list", 8, 8, 240, 136)]),
			self.window("playing", hx, hy, hw, hh, visible="playing != ''", elements=[self.text("playing", 8, 8, max_width=hw - 16)]),
		]}

	def load_game(self) -> dict:
		"""CONTINUE's three slot blocks side by side (Other.$0-$2, 12x10 cells from cells (2, 16), (14, 16), (26, 16)):
		the slot's number on the top frame row two cells in, the party's field figures, Chaz's LV from cell (1, 6)
		with his level's two digits at cell 8 ($E221, whoever leads), the money from cell (1, 8) with M at cell 9, NO DATA
		from cell (2, 4) for an empty slot; Left and Right choose
		(`navigation` "row"), the glowing frame on the slot chosen. The sample's slots past three come three to a page.
		The slot cursor starts on the last save (SRAM $200027), as the original's."""
		x, y, w, h = self.rect("system.load_title", "Other.$0")
		block = [
			{"type": "box", "frame": "panel", "w": self.n(w), "h": self.n(h)},
			{"type": "box", "frame": "chosen", "visible": "selected", "w": self.n(w), "h": self.n(h)},
			{"type": "role", "role": "battle_numbers"}, self.text("number", 16, 0), {"type": "role", "role": "menu"},
			{"type": "text", "visible": "empty", "key": "ui.saves.no_data", "x": self.n(16), "y": self.n(32), "size": self.size},
			{"type": "group", "visible": "!empty && !damaged", "elements": [
				{"type": "repeater", "items": "members", "x": self.n(8), "y": self.n(8), "layout": "row", "dx": self.n(16), "template": [
					{"type": "image", "image": "sprite", "w": self.n(16), "h": self.n(32)}]},
				{"type": "text", "key": "ui.saves.hero_level", "x": self.n(8), "y": self.n(48), "size": self.size},
				{"type": "repeater", "items": "members", "dy": 0, "template": [
					{**self.number("level", 80, 48, 2), "visible": "id == 'chaz'"}]},
				# The money, seven digits from cell (1, 8), and M at cell 9 (a save from before schema 16 has none).
				{**self.number("money", 64, 64, 7), "visible": "money != ''"}, self.text("'M'", 72, 64, visible="money != ''")]},
			{"type": "text", "visible": "damaged", "key": "ui.saves.damaged", "x": self.n(8), "y": self.n(32), "size": self.size, "color": "bad"}]
		return {"version": 1, "params": {"select_newest": 1, "navigation": "row", "show_empty": 1}, "windows": [
			self.title_art(),
			{"name": "box", "x": 0, "y": 0, "elements": [
				{"type": "text", "visible": "!has_saves", "key": "ui.saves.none", "x": self.n(112), "y": self.n(104), "size": self.size},
				{"type": "repeater", "items": "slots", "x": self.n(x), "y": self.n(y), "dy": 0, "template": [
					{"type": "group", "visible": "i / 3 == cursor / 3", "x": f"(i % 3) * {self.n(w)}", "elements": block}]}]},
			self.toasts_slot(*self.rect("system.save", "System.$6")),
		]}

	# ------------------------------------------------------------------ the field menu

	def menu(self) -> dict:
		x, y, w, _ = self.rect("field_menu.main", "Menu.$0")
		mx, my, mw, mh = self.rect("field_menu.main", "Menu.$1")
		# Menu.$0's seven entries (ITEM, TECH, SKILL, EQUIP, STATE, TALK, MACRO) as a list (`navigation` "list": Up and
		# Down choose, Confirm opens, Back returns), STATE's STATUS and ORDER under it on its confirm (Menu.$C4,
		# `menu_children`), TALK talking as it opens; the system menu opens with its own action (System.$0, Start in the
		# original).
		entries = [{"page": "items"}, {"page": "techniques"}, {"page": "skills"}, {"page": "equip"},
			{"page": "status", "label": "ui.menu.tab.state", "children": [{"page": "status"}, {"page": "order"}]}, {"page": "party_talk", "immediate": True}, {"page": "macros"}]
		# The system menu (and a page the Extras menu opens) comes up alone, without the field menu's windows.
		whole = "len(tabs) > 1"
		tabs = self.options("tabs", "tab", 8, 8)
		tabs["template"][1]["visible"] = "i == tab && !page_open"
		tabs["template"].insert(2, self.red(0, 0, cursor="red_still", visible="i == tab && page_open"))
		# With one member (the academy's start) STATUS, TECH and SKILL go straight to that member and a single-ally use
		# needs no TO? (Win_StatusCharList, MenuOptions_Tech/Skill, Win_ItemActionSingleTarget); ORDER and MACRO refuse
		# (Win_OrderAloneMsg, Win_MacroAloneMsg). The field plays SFXID_Selection as A/C open the menu or Start the system
		# menu (FieldControls_GetInput), and the windows play it on each confirm, the one that closes them included, and
		# nothing on cancel (`screen_cues` press, menu_open as SFXID_Selection in convert_audio.py).
		return {"version": 1, "params": {"navigation": "list", "alone": 1, "screen_cues": "press"}, "entries": entries, "windows": [
			{"name": "backdrop", "elements": [{"type": "slot", "slot": "backdrop"}]},
			self.window("box", x, y, w, 16 * len(entries) + 8, visible=whole, elements=[tabs]),
			self.window("money", mx, my, mw, mh, visible=whole, elements=[self.number("money_value", 64, 8, 7), self.text("'MST'", 72, 8)]),
			{**self.party_panel(), "visible": whole},
			{"name": "page", "elements": [{"type": "slot", "slot": "page", "x": 0, "y": 0, "w": self.n(320), "h": self.n(224)}]},
			self.toasts_slot(*self.rect("system.save", "System.$6")),
		]}

	def party_panel(self) -> dict:
		"""Menu.$2 (Win_CharStatsOverview): five rows a member from cell (27, 2): the name and LV with the level's two
		digits, a blank row, HP and TP as current/maximum in the bold digits; the window as tall as the party."""
		x, y, w, _ = self.rect("field_menu.main", "Menu.$2")
		# loc_5838C inks the member's rows by status (dying $A000, paralyzed $8000, poisoned $E000, else $C000), and
		# loc_583BE puts the status word (DyingString, ParalyzedString, PoisonedString) on the row under the name.
		colour = "status == 'dead' ? 'done' : status == 'paralysis' ? 'bad' : status == 'poison' ? 'pending' : 'text'"
		word = "status == 'dead' || status == 'paralysis' || status == 'poison'"
		member = [
			self.text("name", 0, 0, max_width=48, ellipsis=False, color=colour),
			self.text("'LV'", 48, 0, color=colour), self.number("level", 80, 0, 2),
			self.text("t('ui.party.status.' + status)", 0, 8, visible=word, color=colour),
			self.text(f"'{HP_LABEL}'", 0, 16, color=colour), *self.hp_number("hp", 48, 16, 3, color=colour), self.text("'/'", 48, 16, color=colour),
			*self.hp_number("max_hp", 80, 16, 3, color=colour),
			self.text(f"'{TP_LABEL}'", 0, 24, color=colour), *self.hp_number("tp", 48, 24, 3, color=colour), self.text("'/'", 48, 24, color=colour),
			*self.hp_number("max_tp", 80, 24, 3, color=colour),
		]
		return self.window("party", x, y, w, "{40} * len(party) + {8}", elements=[
			{"type": "repeater", "items": "party", "x": self.n(8), "y": self.n(8), "layout": "column", "dy": self.n(40), "template": member}])

	def message_window(self, name: str, value: str, visible: str, key: str | None = None) -> dict:
		"""The 26x5 message window (Menu.$35 and the like): two 8x8 lines from cell (8, 22), two cells apart."""
		x, y, w, h = self.rect("field_menu.items", "Menu.$35")
		text = self.text(value, 8, 8, wrap=True, max_width=w - 16, lines=2, line_height=16)
		if key:
			text.pop("value")
			text["key"] = key
		return self.window(name, x, y, w, h, visible=visible, elements=[text])

	def caption(self, key: str, x: int, rows: str) -> list[dict]:
		"""A list's caption on its bottom frame row (ITEM, WHO?, TO?), `x` pixels in, letters on the window's paper (as
		wide as the cartridge's word: a layout cannot measure a text key)."""
		y = f"{{16}} * ({rows}) + {{8}}"
		return [{"type": "box", "frame": "fill", "x": self.n(x), "y": self.e(y), "w": self.n(8 * CAPTIONS[key]), "h": self.n(8)},
			{"type": "text", "key": key, "x": self.n(x), "y": self.e(y), "size": self.size}]

	def who(self, name: str, items: str, state: str, rect: tuple[int, int, int, int], visible: str, active: str | None = None,
			caption: str = "ui.menu.caption.who") -> dict:
		"""A WHO? / TO? member list: as tall as the party (16 a row) with the slot column one cell in, the caption two cells
		in on the bottom frame row."""
		x, y, w, _ = rect
		return self.window(name, x, y, w, f"{{16}} * len({items}) + {{16}}", visible=visible,
			elements=[self.list_rows(items, state, 8, 8, w - 16, 80, active=active), *self.caption(caption, 16, f"len({items})")])

	def menu_items(self) -> dict:
		x, y, w, h = self.rect("field_menu.items", "Menu.$7")
		# One row per copy with no count (`stack_rows` "single"), as the original holds one item a slot: the Inventory
		# bytes in the order they came, equipment pieces among them, compacted as one goes (ReorderInventory); pages of 8
		# (Win_ItemList) that Left and Right turn, Up and Down wrapping inside the page (Win_ItemListMain). An item opens
		# USE / LOOK / DSCD (Menu.$2F); LOOK's description, DSCD's question ("Do You want to discard?") and every outcome
		# show in the message window (Menu.$35), as the original's. A row is the name alone.
		ax, ay, aw, _ = self.rect("field_menu.items", "Menu.$2F")
		# DSCD (Win_ItemActionDiscard) is always listed, refuses a key item, throws one slot away and asks YES / NO with
		# the cursor on NO; the YES / NO stands where the actions window was. After a USE, a discard or a message the list
		# opens again at its top (bset #0,$FFFFEC4D). A USE the field refuses (loc_5B804: Win_MenuItemMessage over the list
		# and USE / LOOK / DSCD, then loc_5C1E0's line) waits for A, B, C or Start and destroys every window: `use_refusal`
		# "close_menu".
		return {"version": 1, "params": {"actions": 1, "bag_order": "acquired", "discard": 1, "discard_flow": "yes_no", "page_rows": 8, "pieces": 1, "reset_cursor": 1,
			"stack_rows": "single", "count_format_one": "", "use_refusal": "close_menu"}, "windows": [
			self.window("page", x, y, w, "{16} * clamp(len(items), 1, 8) + {16}", elements=[
				{"type": "text", "visible": "item_count == 0", "key": "ui.items.none", "x": self.n(24), "y": self.n(8), "size": self.size},
				self.list_rows("item_rows", "list", 8, 8, w - 16, 128, text="name", active="!picking && !acting"),
				# Win_ItemList's ITEM five cells in.
				*self.caption("ui.menu.tab.items", 40, "clamp(len(items), 1, 8)")]),
			self.window("actions", ax, ay, aw, "{16} * len(actions) + {16}", visible="acting", elements=[
				self.list_rows("actions", "action_list", 8, 8, aw - 16, 48, active="acting && !looking && !discarding")]),
			self.message_window("look", "look_text", "looking"),
			# LOOK on a piece (LookOpt_ChkCreateEquipWindow, Menu.$4C, 12 cells tall whatever the party): the party's
			# names two cells in from row 10, the flipped $66 mark before each who can equip it, EQUIP on the frame.
			self.window("can_equip", *self.rect("field_menu.items", "Menu.$4C"), visible="looking && look_piece", elements=[
				{"type": "repeater", "items": "look_members", "x": self.n(8), "y": self.n(8), "layout": "column", "dy": self.n(16), "template": [
					{"type": "pointer", "cursor": "mark", "x": 0, "y": 0, "size": self.n(8), "visible": "can_wear"},
					self.text("name", 16, 0, max_width=48, ellipsis=False)]},
				*self.caption("ui.items.can_equip", 8, "5")]),
			self.message_window("discard", "discard_text", "discarding"),
			self.yes_no("discard_confirm", "confirm_options", "discard_cursor", self.rect("field_menu.items", "Menu.$2F"), visible="discard_step == 'confirm'"),
			self.message_window("result", "result_text", "!looking && !discarding && result_text != ''"),
			self.who("targets", "members", "member_list", self.rect("field_menu.items", "Menu.$30"), "picking", caption="ui.menu.caption.to"),
		]}

	def menu_status(self) -> dict:
		mx, my, mw, _ = self.rect("field_menu.status", "Menu.$C5")
		ix, iy, iw, ih = self.rect("field_menu.status", "Menu.$C9")
		cx, cy, cw, ch = self.rect("field_menu.status", "Menu.$CA")
		ax, ay, aw, ah = self.rect("field_menu.status", "Menu.$CB")
		ex, ey, ew, eh = self.rect("field_menu.status", "Menu.$CC")
		xx, xy, xw, xh = self.rect("field_menu.status", "Menu.$CD")
		kx, ky, kw, _ = self.rect("field_menu.status", "Menu.$D0")
		tx, ty, tw, th = self.rect("field_menu.tech", "Menu.$61")
		detail = "view == 'stats' || view == 'abilities'"
		size = self.size

		def cells(index: int, width: int) -> dict:
			"""One column's cell of a stat row, `width` pixels: a heading (no value) dim, a bonus line (no label), a
			label and value on one line where both fit, else the label over the value; what is longer wraps over two
			8-pixel lines."""
			fits = self.e(f"measure(label, {size}) + measure(value, {size}) + {{8}} <= {{{width}}}")
			two = {"wrap": True, "lines": 2, "line_height": 8}
			return {"type": "repeater", "items": "cells", "count": index + 1, "template": [
				{"type": "group", "visible": f"i == {index} && shown", "elements": [
					self.text("label", 0, 0, visible="value == ''", max_width=width, color="dim", **two),
					self.text("value", 8, 0, visible="label == ''", max_width=width - 8, **two),
					self.text("label", 0, 0, visible=f"value != '' && label != '' && {fits}"),
					self.text("value", 0, 0, visible=f"value != '' && label != '' && {fits}", w=width, align="right"),
					self.text("label", 0, 0, visible=f"value != '' && label != '' && !({fits})", max_width=width, ellipsis=False, color="dim"),
					self.text("value", 0, 8, visible=f"value != '' && label != '' && !({fits})", w=width, align="right")]}]}

		def stat_list(width: int, rows: int, index: int, **more) -> dict:
			# The list runs under the frame's right edge, where the scroll bar then stands clear of the values, and its
			# last row's text down to the bottom border, as the original's rows two cells apart do.
			return {"type": "list", "items": "stat_rows", "state": "sub_list", "view": True, "x": self.n(8), "y": self.n(8), "w": self.n(width + 8),
				"h": self.n(16 * rows), "row_height": self.n(16), "row": [cells(index, width)], **more}

		# The original's status page: Menu.$C9 (portrait), $CA (name, profession, level, HP, TP), $CB (attributes, six
		# rows: the sample's stat rows without the equipment's bonus), $CC (equipment, four rows), $CD (experience). The two
		# columns scroll together; the equipment draws last, so the scroll's page is its four rows and the longer column
		# reaches its end.
		# The abilities open over the page in Menu.$D0's place (the original's camp skills, $CE its techniques): the name
		# and either the TP cost or the uses left (a technique costs TP, a skill has uses), field abilities in the text
		# colour, the rest dim; four cells wider for the cost, six rows to stay clear of the message window.
		kw += 32
		kh = 16 * 6 + 16
		ability_right = "cost != '-' ? cost : uses != '-' ? uses : ''"
		# STATE's window and the WHOSE? list stay open under the status pages, as the original leaves them; the member
		# rows start with the name, which is all the original's list shows.
		# $CB's six rows (Win_StatusTechBattle): STR, MNT, AGI, DEX, ATK, DEF, equipment included.
		return {"version": 1, "params": {"stat_bonus": 0, "stats_shown": "'strength mental agility dexterity attack defense'"}, "profile": ["data"], "windows": [
			self.state_window(0),
			self.window("members", mx, my, mw, "{16} * len(members) + {16}",
				elements=[self.list_rows("members", "list", 8, 8, mw - 16, 80, text_width=48), *self.caption("ui.menu.caption.whose", 16, "len(members)")]),
			self.window("portrait", ix, iy, iw, ih, visible=detail, elements=[
				{"type": "image", "image": "portrait", "x": self.n(16), "y": self.n(16), "w": self.n(48), "h": self.n(48)}]),
			self.window("header", cx, cy, cw, ch, visible=detail, elements=[
				# The name from cell (15, 3), " LV  :" from cell (14, 7), the level's three digits from cell 20; the profession
				# from cell (15, 5) and " AGE :" from cell (14, 9) with its digits from cell 20, the character's party.json
				# profile rows in that order.
				self.text("name", 120 - cx, 24 - cy, max_width=72),
				self.text("'LV'", 120 - cx, 56 - cy), self.text("':'", 152 - cx, 56 - cy), self.number("level", 184 - cx, 56 - cy, 3),
				{"type": "repeater", "items": "profile", "count": 2, "y": self.n(40 - cy), "dy": self.n(32), "template": [
					{"type": "group", "visible": "i == 0", "elements": [self.text("value", 120 - cx, 0, max_width=72)]},
					{"type": "group", "visible": "i == 1", "elements": [self.text("label", 120 - cx, 0), self.text("':'", 152 - cx, 0),
						self.number("value", 184 - cx, 0, 3)]}]},
				self.text(f"'{HP_LABEL}'", 112 - cx, 88 - cy), *self.hp_number("hp", 160 - cx, 88 - cy, 3), self.text("'/'", 160 - cx, 88 - cy),
				*self.hp_number("max_hp", 192 - cx, 88 - cy, 3),
				self.text(f"'{TP_LABEL}'", 112 - cx, 96 - cy), *self.hp_number("tp", 160 - cx, 96 - cy, 3), self.text("'/'", 160 - cx, 96 - cy),
				*self.hp_number("max_tp", 192 - cx, 96 - cy, 3)]),
			self.window("experience", xx, xy, xw, xh, visible=detail, elements=[
				self.text("'EX:'", 8, 8), self.number("total_experience", 288 - xx, 8, 7),
				self.text("'NX:'", 8, 24), self.number("experience_next", 288 - xx, 24, 7)]),
			self.window("stats", ax, ay, aw, ah, visible="view == 'stats'", elements=[stat_list(aw - 16, (ah - 8) // 16, 0, probe=False)]),
			self.window("equipment", ex, ey, ew, eh, visible="view == 'stats'", elements=[stat_list(ew - 16, (eh - 8) // 16, 1)]),
			self.window("abilities", kx, ky, kw, kh, visible="view == 'abilities'", elements=[
				{"type": "text", "visible": "len(abilities) == 0", "key": "ui.status.no_abilities", "x": self.n(8), "y": self.n(8), "size": self.size},
				self.list_rows("abilities", "sub_list", 8, 8, kw - 16, kh - 16, active="!picking", enabled="usable", right=ability_right, right_x=kw - 16)]),
			self.message_window("description", "description", "view == 'abilities' && description != ''"),
			self.who("targets", "targets", "target_list", (tx, ty, tw, th), "view == 'abilities' && picking", caption="ui.menu.caption.to"),
		]}

	def menu_equip(self) -> dict:
		wx, wy, ww, _ = self.rect("field_menu.equip", "Menu.$93")
		sx, sy, sw, _ = self.rect("field_menu.equip", "Menu.$C0")
		cx, cy, cw, ch = self.rect("field_menu.equip", "Menu.$97")
		px, py, pw, _ = self.rect("field_menu.equip", "Menu.$98")
		# The original's four places in Menu.$C0's order (head, right hand, left hand, body), each the piece worn there
		# (the place's name, dim, when none is). Its pieces' list (Menu.$98) is three cells wider for the sample's count
		# ("CRMC-SWORD x1"). Menu.$97 shows the stats only while a piece is browsed (ATK POW 13 > 15), four rows; a piece
		# the member cannot wear says why in Menu.$C1, as the original's "No equippable item." does.
		pw += 24
		compare = {"type": "repeater", "items": "compare_rows", "x": self.n(8), "y": self.n(8), "dy": self.n(16), "count": "min(4, len(compare_rows))", "template": [
			self.text("label", 0, 0, max_width=64, ellipsis=False),
			self.number("before", 88, 0, 3),
			{"type": "pointer", "cursor": "mark", "x": self.n(88), "y": 0, "size": self.n(8)},
			self.number("after", 120, 0, 3)]}
		places = [{"slot": "head"}, {"slot": "weapon"}, {"slot": "left_hand"}, {"slot": "body"}]
		return {"version": 1, "params": {"members_first": 0, "stats_preview_only": 1}, "places": places, "windows": [
			self.window("page", wx, wy, ww, "{16} * len(members) + {16}", visible="view == 'members'",
				elements=[self.list_rows("members", "list", 8, 8, ww - 16, 80, text_width=32), *self.caption("ui.menu.caption.who", 16, "len(members)")]),
			self.window("slots", sx, sy, sw, f"{{16}} * {len(places)} + {{16}}", visible="view != 'members'",
				elements=[self.list_rows("places", "slot_list", 8, 8, sw - 16, 16 * len(places), text="worn ? piece : label", enabled="worn",
					active="view == 'slots'")]),
			self.window("pieces", px, py, pw, "{16} * clamp(len(choices), 1, 8) + {16}", visible="view == 'pieces'",
				elements=[self.list_rows("choices", "choice_list", 8, 8, pw - 16, 128, enabled="enabled", text_width=104)]),
			# The code measures `effects` against this window's width.
			self.window("piece", cx, cy, cw, ch, visible="right == 'piece' && has_preview && can_wear", elements=[compare]),
			self.message_window("description", "description", "right == 'piece' && has_preview && can_wear && description != ''"),
			self.message_window("refusal", "refusal", "right == 'piece' && has_preview && !can_wear"),
		]}

	def save_slots(self) -> dict:
		# The system menu's slots in System.$1's place, rows two cells apart: the slot's number, the box, the leader's level
		# ("1 [] LV 3"), three rows high as the original's three slots (the list scrolls through the sample's eight), and
		# its question ("Save in number- ?") in the message window under it (System.$6). The Load screen and the save
		# prompt give their own rectangle: there a row also names the leader, the area and the play time.
		x, y, w, _ = self.rect("system.save", "System.$1")
		mx, my, mw, mh = self.rect("system.save", "System.$6")
		full = "area_w >= W"
		wide = self.e("!(area_w >= W)")
		# After a save's confirmation DestroyAllWindows closes the menu back to the field (594BE, 5981A).
		return {"version": 1, "flow": ["slots", "confirm", "saved", "close"], "params": {"over_page": 1}, "windows": [
			self.window("slots", f"{full} ? {{{x}}} : area_x", f"{full} ? {{{y}}} : area_y", f"{full} ? {{{w}}} : area_w",
				f"{full} ? {{16}} * min(len(slots), 3) + {{8}} : area_h", elements=[
				{"type": "list", "items": "slots", "state": "list", "active": "active", "x": self.n(8), "y": self.n(8), "w": "cw - " + str(self.n(8)),
					"h": "ch - " + str(self.n(8)), "row_height": self.n(16), "row": [
					self.text("number", 0, 0, color="damaged ? 'bad' : 'text'"),
					self.slot(16, 0),
					self.red(16, 0, visible="selected && active"),
					self.text("'LV'", 32, 0, visible="!empty && !damaged"),
					# The hero's level whoever leads, as the original's slot shows, in the bold digits (loc_595EA: ConvertToDec3Digits'
					# d1 1, loc_6A070's $A4 set).
					{"type": "repeater", "visible": "!empty && !damaged", "items": "members", "dy": 0, "template": [
						{"type": "role", "role": "battle_numbers"}, self.text("level", 56, 0, visible="id == 'chaz'"), {"type": "role", "role": "menu"}]},
					self.text("leader + '  ' + area + '  ' + play_time", 88, 0, visible=f"{wide} && !empty && !damaged", wrap=True, max_width="cw - {96}", lines=2,
						line_height=8),
					{"type": "text", "visible": f"{wide} && empty", "key": "ui.saves.empty", "x": self.n(32), "size": self.size, "color": "dim"},
					{"type": "text", "visible": f"{wide} && damaged", "key": "ui.saves.damaged", "x": self.n(32), "size": self.size, "color": "bad"}]}]),
			# The message window (System.$6): the question while a slot is chosen, the overwrite question with YES / NO
			# (System.$5), then "1-File has been saved." with the slot's number (`flow`), the system page kept behind
			# (`over_page`).
			self.window("question", mx, my, mw, mh, visible=f"{full} && (flow_step == 'slots' || flow_step == 'confirm' || flow_step == 'saved')", elements=[
				{"type": "role", "role": "dialogue"},
				{"type": "text", "visible": "flow_step == 'slots'", "key": "ui.system.save_question", "x": self.n(8), "y": self.n(8), "size": self.size},
				self.text("message", 8, 8, visible="flow_step == 'confirm' || (flow_step == 'saved' && !message_ok)", wrap=True, max_width=mw - 16, lines=2,
					line_height=16, color="message_ok ? 'text' : 'bad'"),
				{"type": "repeater", "visible": "flow_step == 'saved' && message_ok", "items": "slots", "x": self.n(8), "y": self.n(8), "dy": 0, "template": [
					# The slot just written is the newest save.
					{"type": "text", "visible": "newest", "key": "ui.system.saved", "args": ["number"], "size": self.size}]},
				{"type": "role", "role": "menu"}]),
			self.yes_no("confirm", "confirm_options", "confirm_cursor", self.rect("system.save", "System.$5"), visible=f"{full} && flow_step == 'confirm'"),
		]}

	def state_window(self, chosen: int) -> dict:
		"""Menu.$C4, STATE's STATUS / ORDER window (two rows from cell (3, 6)), the red box on the page shown."""
		x, y, w, h = self.rect("field_menu.status", "Menu.$C4")
		rows = []
		for i, key in enumerate(("ui.menu.tab.status", "ui.menu.tab.order")):
			rows += [self.slot(8, 8 + 16 * i), *([self.red(8, 8 + 16 * i)] if i == chosen else []),
				{"type": "text", "key": key, "x": self.n(24), "y": self.n(8 + 16 * i), "size": self.size}]
		return self.window("state", x, y, w, h, elements=rows)

	def menu_children(self) -> dict:
		"""STATE's STATUS / ORDER (Menu.$C4), the list its confirm opens."""
		x, y, w, h = self.rect("field_menu.status", "Menu.$C4")
		params = {"list_w": self.n(w), "row_h": self.n(16), "rows": 2, "pad": self.n(8), "text_size": self.size}
		return {"version": 1, "params": params, "windows": [self.window("list", x, y, "list_w", "rows_max * row_h + 2 * list_pad", elements=[
			{**self.list_rows("children", "list", 8, 8, w - 16, h - 8), "row_height": "row_h"}])]}

	def menu_order(self) -> dict:
		# Menu.$D2 lists the members not yet placed and Menu.$D6 beside it those placed, both as tall as the party; the
		# sample's page is the one lineup list, its rows the names (the first of a swap marked), so $D6 stands empty as
		# the original's does when ORDER opens.
		x, y, w, _ = self.rect("field_menu.order", "Menu.$D2")
		nx, ny, nw, _ = self.rect("field_menu.order", "Menu.$D6")
		height = "{16} * len(lineup) + {16}"
		return {"version": 1, "windows": [
			self.state_window(1),
			self.window("page", x, y, w, height, elements=[self.list_rows("lineup", "list", 8, 8, w - 16, 80, text="(picked ? '>' : '') + name")]),
			self.window("placed", nx, ny, nw, height),
		]}

	def menu_abilities(self) -> dict:
		"""TECH and SKILL: WHO? (Menu.$4D, Menu.$7C), then the list (Menu.$51 for techniques, four cells wider for the
		sample's "12 TP"; Menu.$80 for skills, 144 wide; the sample's both-kinds page as the skills') with the TP cost or
		the uses at the right, only those usable here (`unusable` "hide", as the original lists them), and TO? (Menu.$61) for an
		ally target."""
		who = self.rect("field_menu.tech", "Menu.$4D")
		_, _, tw, th = self.rect("field_menu.tech", "Menu.$51")
		tw += 32
		lx, ly, sw, _ = self.rect("field_menu.skill", "Menu.$80")
		width = f"kind == 'techniques' ? {{{tw}}} : {{{sw}}}"
		rows = (th - 16) // 16
		listing = self.list_rows("abilities", "sub_list", 8, 8, sw - 16, 16 * rows, enabled="usable", active="!picking",
			right="cost != '-' ? cost : uses != '-' ? uses : ''", right_x="cw - {16}")
		# In a row `kind` is the ability's own: the rows measure the window by `cw`.
		listing["w"] = self.e("cw - {8}")
		listing["row"][2]["max_width"] = self.e("cw - {56}")
		return {"version": 1, "params": {"unusable": "hide"}, "windows": [
			self.who("members", "members", "list", who, "view == 'members'"),
			self.window("abilities", lx, ly, width, f"{{16}} * clamp(len(abilities), 1, {rows}) + {{16}}", visible="view == 'list' && len(abilities) > 0",
				elements=[listing]),
			# A member with none usable here: "<name> cannot use the Technique!" (loc_60772's first line).
			self.message_window("none", "none_text", "view == 'list' && len(abilities) == 0"),
			# A travel technique refused (Ryuka, Hinas) in the message window, as the cartridge's.
			self.message_window("result", "result_text", "view == 'list' && result_text != ''"),
			self.who("targets", "targets", "target_list", self.rect("field_menu.tech", "Menu.$61"), "picking", caption="ui.menu.caption.to"),
		]}

	def menu_system(self) -> dict:
		"""System.$0's SAVE, MESSAGE, BTL SPD and BUTTONS (the save, text speed, battle speed and controls rows) in the
		cartridge's words without their values, 96 wide, SYS on the bottom frame row; no quit (the original has none).
		Confirm on a speed opens its selector (System.$2, System.$3: `FST 1 2 3 4 5 SLW` over five slot boxes, the red
		box on the level) under its question in the message window (System.$6); Confirm sets the level and closes the
		menu, Back only the selector (Win_MessageSpeed). The slots draw through save_slots."""
		x, y, w, _ = self.rect("system.menu", "System.$0")
		words = {"save": "ui.menu.tab.save", "text_speed": "ui.system.row.text_speed", "battle_speed": "ui.system.row.battle_speed",
			"controls": "ui.system.row.controls"}
		label = [{"type": "text", "visible": f"id == '{row}'", "key": key, "x": self.n(16), "size": self.size} for row, key in words.items()]
		px, py, pw, ph = self.rect("system.options", "System.$2")
		# The levels' digits from cell 4, two cells apart, the slot boxes a row under them. A list draws one row under
		# another: rows a pixel high, each drawn back up to the first and across by its index.
		level = {"x": f"{self.n(32)} + i * {self.n(16)}", "y": f"-i * {self.n(1)}"}
		picker = self.window("picker", px, py, pw, ph, visible="picking", elements=[
			{"type": "text", "key": "ui.system.speed_fast", "x": self.n(8), "y": self.n(8), "size": self.size},
			{"type": "text", "key": "ui.system.speed_slow", "x": self.n(120), "y": self.n(8), "size": self.size},
			{"type": "list", "items": "picker_rows", "state": "picker_list", "active": "picking", "x": self.n(8), "y": self.n(8),
				"w": self.n(pw - 16), "h": self.e(f"len(picker_rows) * {self.n(1)}"), "row_height": self.n(1), "row": [
				{"type": "text", "value": "text", "size": self.size, **level},
				{**self.slot(0, 0), **level, "y": f"{self.n(8)} - i * {self.n(1)}"},
				{**self.red(0, 0, visible="selected"), **level, "y": f"{self.n(8)} - i * {self.n(1)}"}]}])
		return {"version": 1, "params": {"system_action": 1, "settings": "picker", "picker_confirm": "close", "row_value": "hide"},
			"rows": list(words), "windows": [
			self.window("page", x, y, w, "{16} * len(rows) + {16}", elements=[
				{"type": "list", "items": "rows", "state": "list", "active": "!picking", "x": self.n(8), "y": self.n(8), "w": self.n(w - 8),
					"h": "len(rows) * " + str(self.n(16)), "row_height": self.n(16), "row": [self.slot(0, 0), self.red(0, 0, cursor="red_still", visible="picking && id == picker_setting"),
					self.red(0, 0, visible="selected && !picking"), *label]},
				*self.caption("ui.menu.caption.system", 16, "len(rows)")]),
			picker,
			self.message_window("question", "picker_prompt", "picking"),
		]}

	def extras(self) -> dict:
		"""The pages and settings the original has no menu for, in one window as the options screen's: the options,
		enhancements and controls, the photosensitivity notice, the developer console, the combos, quests, codex and log
		pages, and the settings rows the system menu does not have. A settings row's help in the message window under it.
		Ten rows show at most (the box would leave the screen), the rest scrolled to."""
		entries = [{"page": p} for p in ("flashing", "auto_advance", "text_size", "options", "enhancements", "controls", "photosensitivity", "combos", "quests", "codex", "log", "dev")]
		return {"version": 1, "entries": entries, "windows": [
			{"name": "scene", "elements": [{"type": "slot", "slot": "scene"}]},
			self.window("box", 16, 16, 288, "view == 'notice' ? {192} : {16} * min(len(rows), 10) + {40}", elements=[
				{"type": "text", "key": "ui.extras.title", "x": self.n(8), "y": self.n(8), "size": self.size},
				{"type": "list", "visible": "view == 'list'", "items": "rows", "state": "list", "x": self.n(8), "y": self.n(24), "w": self.n(280),
					"h": "min(len(rows), 10) * " + str(self.n(16)), "row_height": self.n(16), "row": [
					self.slot(0, 0), self.red(0, 0, visible="selected"),
					self.text("label", 16, 0, max_width="value == '' ? {264} : {144}", ellipsis=False),
					self.text("value == '' ? '' : selected && changeable ? '< ' + value + ' >' : value", 168, 0, max_width=104, ellipsis=False)]},
				self.text("notice", 8, 24, visible="view == 'notice'", wrap=True, max_width=272, lines=10, line_height=16)]),
			self.message_window("description", "description", "view == 'list' && description != ''"),
			self.toasts_slot(*self.rect("system.save", "System.$6")),
		]}

	def page_window(self, name: str, elements: list, rect: tuple[int, int, int, int] = (16, 16, 288, 192), **extra) -> dict:
		full = "area_w >= W"
		x, y, w, h = rect
		return self.window(name, f"{full} ? {{{x}}} : area_x", f"{full} ? {{{y}}} : area_y", f"{full} ? {{{w}}} : area_w", f"{full} ? {{{h}}} : area_h",
			elements=elements, **extra)

	def menu_quests(self) -> dict:
		# A heading on one row, an entry indented over two 8-pixel lines.
		return {"version": 1, "windows": [self.page_window("page", [
			{"type": "list", "items": "rows", "state": "list", "view": True, "x": self.n(8), "y": self.n(8), "w": "cw - " + str(self.n(8)),
				"h": "ch - " + str(self.n(16)), "row_height": self.n(16), "row": [
				self.text("text", 0, 0, visible="text != '' && heading", max_width="cw - {24}", ellipsis=False),
				self.text("text", 16, 0, visible="text != '' && !heading", wrap=True, max_width="cw - {40}", lines=2, line_height=8)]}])]}

	def menu_codex(self) -> dict:
		# The titles' list at the left, ten letters wide; the entry's title and its text (12-pixel lines) at the right.
		body_x = 136
		return {"version": 1, "windows": [self.page_window("page", [
			{"type": "text", "visible": "len(titles) == 0", "key": "ui.codex.none", "x": self.n(8), "y": self.n(8), "size": self.size, "color": "dim"},
			{"type": "group", "visible": "len(titles) > 0", "elements": [
				self.list_rows("titles", "list", 8, 8, body_x - 24, 160),
				self.text("title", body_x, 8, max_width="cw - {" + str(body_x + 8) + "}", ellipsis=False),
				self.text("body", body_x, 24, wrap=True, max_width="cw - {" + str(body_x + 8) + "}", lines=self.e("(ch - {32}) / {12}"), line_height=12)]}])]}

	def menu_log(self) -> dict:
		# The text log's lines 12 pixels apart in the window less its frame and the scroll bar's room.
		full = "area_w >= W"
		return {"version": 1, "params": {"wrap_width": self.e(f"({full} ? {{288}} : area_w) - {{24}}"), "rows": self.e(f"max(1, (({full} ? {{192}} : area_h) - {{16}}) / {{12}})")},
			"windows": [self.page_window("page", [
				{"type": "repeater", "items": "lines", "x": self.n(8), "y": self.n(8), "dy": self.n(12), "template": [self.text("text", 0, 0)]},
				{"type": "scroll_bar", "visible": "total > rows", "x": "cw - " + str(self.n(6)), "y": self.n(8), "h": "rows * " + str(self.n(12)) + " - " + str(self.n(4)),
					"top": "first", "rows": "rows", "count": "total"}])]}

	def menu_combos(self) -> dict:
		# "Discovered 2 of 9", five rows of combinations, then the highlighted one's members, abilities and when it was
		# first found, each over two 8-pixel lines.
		lines = {"wrap": True, "max_width": "cw - {16}", "lines": 2, "line_height": 8}
		return {"version": 1, "windows": [self.page_window("page", [
			{"type": "text", "key": "ui.combos.discovered", "args": ["discovered", "log_total"], "x": self.n(8), "y": self.n(8), "size": self.size},
			self.list_rows("rows", "list", 8, 24, 272, 80, enabled="enabled", two_lines=True),
			{"type": "group", "visible": "has_entry", "elements": [
				self.text("members_text", 8, 112, **lines),
				self.text("abilities_text", 8, 132, **lines),
				{"type": "text", "key": "ui.combos.first_found", "args": ["found_time", "make_key"], "x": self.n(8), "y": self.n(152), "size": self.size, "color": "dim",
					"wrap": True, "max_width": self.e(lines["max_width"]), "lines": 2, "line_height": self.n(8)}]},
			{"type": "text", "visible": "!has_entry && total > 0", "key": "ui.combos.not_discovered", "x": self.n(8), "y": self.n(112), "size": self.size, "color": "dim",
				"wrap": True, "max_width": self.e(lines["max_width"]), "lines": 3, "line_height": self.n(16)}])]}

	def menu_macros(self) -> dict:
		# The macro list in a window of its own (the count, nine rows of names), what the macro does in another: its
		# actions, steps and the step being built, each list as many rows as the room under what is above it leaves.
		lx, ly, lw, lh = 16, 16, 96, 192
		dx, dy, dw, dh = lx + lw, ly, 304 - (lx + lw), lh
		inner = dw - 16
		steps_h = "{16} * min(4, len(steps))"
		return {"version": 1, "params": self.pad_params(), "windows": [
			self.window("macros", lx, ly, lw, lh, elements=[
				{"type": "text", "key": "ui.macros.count", "args": ["macro_count"], "x": self.n(8), "y": self.n(8), "size": self.size},
				self.list_rows("macro_rows", "list", 8, 24, lw - 16, lh - 32, active="stage == 'list'", two_lines=True)]),
			self.window("detail", dx, dy, dw, dh, elements=[
				{"type": "text", "visible": "!has_macro && stage != 'name'", "key": "ui.macros.new_help", "x": self.n(8), "y": self.n(8), "size": self.size, "color": "dim",
					"wrap": True, "max_width": self.n(inner), "lines": 6, "line_height": self.n(16)},
				self.text("title", 8, 8, visible="has_macro", max_width=inner, ellipsis=False),
				{"type": "group", "visible": "stage == 'name'", "elements": [
					self.text("name_prompt", 8, 24, wrap=True, max_width=inner, lines=2, line_height=16),
					{"type": "slot", "slot": "name_pad", "x": self.n(8), "y": self.n(56), "w": self.n(inner)}]},
				{"type": "group", "visible": "has_macro && stage == 'actions'", "elements": [
					self.list_rows("actions", "sub_list", 8, 24, inner, 112, two_lines=True),
					{"type": "repeater", "items": "step_notes", "x": self.n(8), "y": self.n(144), "dy": self.n(12), "count": "min(2, len(step_notes))", "template": [
						self.text("text", 0, 0, max_width=inner, ellipsis=False, color="ok ? 'dim' : 'bad'")]}]},
				{**self.list_rows("steps", "sub_list", 8, 24, inner, 160, active="stage == 'steps'", enabled="enabled", two_lines=True),
					"visible": "has_macro && stage != 'name' && stage != 'actions'", "h": f"stage == 'list' ? {self.n(160)} : {self.e(steps_h)}"},
				{"type": "group", "visible": "has_macro && building", "y": self.e(f"{{24}} + {steps_h} + {{8}}"), "elements": [
					self.text("what", 8, 0, max_width=inner, ellipsis=False),
					{**self.list_rows("stage_rows", "stage_list", 8, 16, inner, 64, two_lines=True), "h": self.e(f"{{152}} - ({steps_h}) - {{16}}")}]}]),
		]}

	def options_screen(self, controls: bool = True) -> dict:
		# The settings in one window over the field (or the title's art): a row's label from two cells in, its value from
		# cell 21 (`< value >` while it can be changed), three 12-pixel lines of help under the rows; the Controls page in
		# the rows' place. The page (`pages`) stands on the title's row as `< NAME >` from cell 16, the red box before it
		# while Up has reached it. Enhancements (`controls` False) is the same window without the Controls page.
		pages = [
			self.red(112, 8, visible="on_tabs"),
			{**self.text("'<'", 128, 8), "name": "page_prev"},
			{**self.text("tab_name", 136, 8, w=136, align="center"), "name": "page"},
			{**self.text("'>'", 272, 8), "name": "page_next"}]
		rows = [
			{"type": "list", "name": "rows", "items": "rows", "state": "list", "active": "!on_tabs", "x": self.n(8), "y": self.n(24), "w": self.n(280), "h": self.n(112),
				"row_height": self.n(16), "row": [
				self.slot(0, 0), self.red(0, 0, visible="selected"),
				self.text("label", 16, 0, max_width=144, ellipsis=False, color="enabled ? 'text' : 'dim'"),
				{**self.text("value == '' ? '' : selected && changeable ? '< ' + value + ' >' : value", 168, 0, max_width=104, ellipsis=False,
					color="enabled ? 'text' : 'dim'"), "name": "value"}]},
			self.text("description", 8, 140, wrap=True, max_width=272, lines=3, line_height=12, color="dim")]
		body = [
			{"type": "group", "visible": "len(tabs) > 0 && !on_controls", "elements": pages},
			{"type": "group", "visible": "!on_controls", "elements": rows},
			{"type": "slot", "visible": "on_controls", "slot": "controls", "x": self.n(8), "y": self.n(24), "w": self.n(272), "h": self.n(152)},
		] if controls else [{"type": "group", "visible": "len(tabs) > 0", "elements": pages}, *rows]
		return {"version": 1, "params": {"backdrop_dim": 0, "pages": 1}, "windows": [
			{"name": "scene", "visible": "title_mode", "elements": [{"type": "slot", "slot": "scene"}]},
			{"name": "backdrop", "visible": "!title_mode", "elements": [{"type": "slot", "slot": "backdrop"}]},
			self.window("box", 16, 16, 288, 192, elements=[self.text("title", 8, 8), *body]),
			self.toasts_slot(16, 168, 280, 40),
		]}

	def controls(self) -> dict:
		return {"version": 1, "windows": [
			{"name": "page", "x": "area_x", "y": "area_y", "w": "area_w", "h": "area_h", "elements": [
				{"type": "list", "items": "actions", "state": "list", "active": "active", "probe": False,
					"w": "cw", "h": "ch", "row_height": self.n(76), "row": [
					self.slot(0, 0), self.red(0, 0, visible="selected && active"),
					self.text("label", 16, 0),
					self.text("description", 16, 12, max_width=248, wrap=True, lines=3, line_height=10, color="dim"),
					{"type": "text", "key": "ui.options.keys", "visible": "!reset", "x": self.n(16), "y": self.n(44), "size": self.size, "color": "dim"},
					self.text("keys", 88, 44, visible="!reset", max_width=176),
					{"type": "text", "key": "ui.options.gamepad", "visible": "!reset", "x": self.n(16), "y": self.n(56), "size": self.size, "color": "dim"},
					self.text("buttons", 88, 56, visible="!reset", max_width=176, wrap=True, lines=2, line_height=10)]}]},
			self.window("action", "area_x + area_w - {112}", "area_y + {16}", 112, "{16} * len(choices) + {16}", visible="picking",
				elements=[self.options("choices", "choice", 8, 8)]),
			self.window("capture", 16, 88, 288, 48, visible="capturing", elements=[self.text("ask", 8, 8, wrap=True, max_width=272, lines=2, line_height=16)]),
		]}

	def menu_options(self) -> dict:
		"""One row (the party talk's, the Extras entry's) beside the menu, as wide as the sample's "Talk with the party".
		TALK (MenuOptions_Talk) closes the menu's windows, opens its label (Menu.$DB) and talks in the dialogue box
		(Menu.$DC, Dialogue.$1's place) with each speaker's portrait above it, one speaker a box, two
		8x16 lines, the page arrow when more follows; the menu comes back when the talk ends."""
		x, y, _, _ = self.rect("system.menu", "System.$0")
		lx, ly, lw, lh = self.rect("field_menu.talk", "Menu.$DB")
		bx, by, bw, bh = self.rect("field_menu.talk", "Menu.$DC")
		px, py, pw, ph = self.rect("dialogue", "Dialogue.$2")
		arrow = self.spec["screens"]["dialogue"]["more_arrow"]["position"]["rel_window1_frame_px"]
		top = min(ly, py)
		at = lambda v, origin: self.n(v - origin)  # noqa: E731
		speaker = {"name": "talk_speaker", "visible": "talk_count > 0", "x": self.n(bx), "y": self.n(top), "w": self.n(bw), "h": self.n(by + bh - top),
			"frame": "none", "elements": [
			{"type": "box", "frame": "panel", "x": at(lx, bx), "y": at(ly, top), "w": self.n(lw), "h": self.n(lh)},
			{"type": "text", "value": "talk_label", "x": at(lx + 8, bx), "y": at(ly + 8, top), "size": self.size},
			# The menu's talk portraits (Menu.$DD-$DF) stand 12 cells apart from cell 5 by the line's slot, the speakers'
			# order here.
			{"type": "image", "name": "portrait", "image": "talk_portrait", "visible": "talk_portrait >= 0",
				"x": self.e(f"{{{px - bx}}} + ((talk_index - 1) % 3) * {{96}}"), "y": at(py, top), "w": self.n(pw), "h": self.n(ph)},
			{"type": "box", "frame": "panel", "x": 0, "y": at(by, top), "w": self.n(bw), "h": self.n(bh)},
			{"type": "role", "role": "dialogue"},
			{**self.text("talk_text", 8, by - top + 8, wrap=True, max_width=256, lines=2, line_height=16), "name": "talk_text", "reveal": "talk_shown"},
			{"type": "role", "role": "menu"},
			{"type": "image", "visible": "talk_more", "image": "page_arrow", "x": self.n(arrow["x"]), "y": at(by + arrow["y"], top), "w": self.n(16), "h": self.n(8)}]}
		return {"version": 1, "params": {"party_talk": "speakers", "talk_hide_menu": 1}, "windows": [
			self.window("page", x + 96, y + 24, 184, 24, visible="talk_count == 0", elements=[self.options("options", "0", 8, 8)]),
			speaker]}

	# ------------------------------------------------------------------ shop, save prompt, overlays

	def shop(self) -> dict:
		"""The original's conversation (`flow`): the keeper's welcome with the meseta box and portrait (Shop.$0, $1), then
		BUY / SELL (Shop.$3), the stock (Shop.$7: slot, name two cells in, the price from cell 13, five digits) or the bag
		(Shop.$D, higher right; both a row's 16 pixels and 8 more, as Shop.$7 to $C), the item's question alone, then YES / NO (Shop.$5 and $6: one at a time), the outcome, and the farewell on
		leaving. The message window (Shop.$2, the dialogue's box) has the keeper's line and the browsed item's description
		while the list is up, as the original's."""
		mx, my, mw, mh = self.rect("shop.main", "Shop.$0")
		tx, ty, tw, th = self.rect("shop.main", "Shop.$3")
		bx, by, bw, _ = self.rect("shop.buy", "Shop.$7")
		sx, sy, sw, _ = self.rect("shop.sell", "Shop.$D")
		listed = "open && (flow_step == 'list' || flow_step == 'question' || flow_step == 'confirm' || flow_step == 'result')"
		# Win_SellItemList draws no description: the keeper's line stays (loc_65AC2: loc_68344's question, after a sale
		# loc_68374's thanks).
		message = self.message_box("message", "flow_step == 'list' && len(rows) > 0 && tab == 0 ? description : voice_line", visible="open")
		# The session's shop notices (the shop opening, a trade) go to `result_text` once the layout reads it: the original
		# shows only the keeper's lines.
		message["elements"].append({"type": "text", "value": "result_text", "visible": "false", "size": self.size})
		# The outcome (loc_659D4's thanks and the rest) is typed (RunText, Message_Speed + 1 = 3 frames a character at the
		# default setting) and a press while it types does nothing.
		result_ms = f"(len(voice_line) + 1) * {round(3 * 1000 / 59.92)}"
		# The keeper's lines RunText types, in frames (`frame_ms` turns them into the sample's milliseconds): 3 a letter, a
		# line break ($FC) none. Joypad_Held makes it 1 a letter while a button is down (`held_hurry`), and no press is read
		# while a line types.
		letters = "(len(voice_line) - lines(voice_line) + 1)"
		frame_ms = lambda frames: f"({frames}) * {round(100000 / 59.92)} / 100"       # noqa: E731
		# The welcome's first box (Win_ShopMessage): the $FD that ends it reads the press from the frame its last letter's
		# wait ends. RunText starts once the shop's windows are up: a frame after the screen's first, the meseta window
		# (Shop.$0) a Window_Draw step a frame, the portrait (Shop.$1) and the message window (Shop.$2) two steps a frame,
		# then RunText's own frame (the captures: the first letter 21 frames after the press that opens the shop).
		steps = lambda w: len(range(2, w // 8, 2)) + 1       # noqa: E731
		opening = 1 + steps(mw) + -(-steps(self.rect("shop.main", "Shop.$1")[2]) // 2) + -(-steps(self.rect("shop.main", "Shop.$2")[2]) // 2) + 1
		welcome_ms = frame_ms(f"{opening} + {letters} * 3")
		# The box after it, the `mode` line: the $FF's frame (TextCtrlCode_Terminate), the routine's next call, then
		# Window_Create of BUY / SELL (Shop.$3, the choices shown by `choices_ready`).
		mode_ms = frame_ms(f"{letters} * 3 + 2")
		# A welcome of one box (no $FD, so no `mode` line) reads no press: Win_ShopMessage's next call after its $FF creates
		# BUY / SELL at once (loc_65FF4), so the welcome goes on by itself as the mode line would (`welcome_auto_ms`).
		welcome_auto_ms = frame_ms(f"{opening} + {letters} * 3 + 2")
		# Win_ShopBuyList's loc_65A60 types the question, then the $FF's frame, Window_Destroy of the equip window when it
		# is up (Shop.$35 under Window_Render_Mode 2: its closing steps wait a frame every other one), then Window_Create
		# grows the YES / NO (Shop.$5, Win_ShopBuyConfirm): a press during all of it does nothing, and the YES / NO reads
		# none until it has grown (two cells wider a frame from two, the pad read on the routine's first call after).
		ex, ey, ew, eh = self.rect("shop.buy", "Shop.$35")
		closing = len(range(ew // 8, 2, -2)) + 1
		yx, yy, yw, yh = self.rect("shop.buy", "Shop.$5")
		growing = len(range(2, yw // 8, 2)) + 1
		# Win_ShopBuyList's loc_65BF2: a piece browsed in the stock (InventoryData byte $A 1 to 7) opens Shop.$35 over BUY /
		# SELL and the portrait: the party's names three cells in, the $CEE6 mark one cell in before each who can equip it
		# (the piece's word $8), "equip" (loc_2AE1BC) on the bottom frame row; a cancel closes it. ItemID_AlisSword ($8A,
		# the gift store's) is passed over: no window.
		# It stays up while the question types (loc_65A60 runs before the Window_Destroy). BUY / SELL and the portrait stay up
		# under it (drawn first), as the original's: Window_Destroy puts back the tiles it covered, so they show again at once.
		# The question typed and its $FF's frame, Window_Destroy takes it down (`flow_ms`, the question's time), so it has
		# closed before the YES / NO grows.
		no_window = " && ".join(f"item_id != '{i}'" for i in self.no_wear_window)
		typed = frame_ms(f"{letters} * 3 + 1")
		wearing = (f"open && (flow_step == 'list' || (flow_step == 'question' && flow_ms < {typed})) && tab == 0 && equipment"
			+ (" && " + no_window if no_window else ""))
		wears = "tab == 0 && equipment" + (" && " + no_window if no_window else "")
		question_ms = frame_ms(f"{letters} * 3 + 1 + ({wears} ? {(closing + 1) // 2} : 0)")
		# Its closing steps over those frames: one step fewer than its width on the first, gone at none.
		close_step_ms = round((closing + 1) // 2 * 1000 / 59.92) // max(1, -(-ew // 16) - 1)
		# The keeper's screen opens with the selection sound (Interaction_ChkShop); the presses that turn the keeper's lines
		# (the welcome, the question, loc_65A48 after the outcome) play none, the choices (BUY / SELL, the list, YES / NO) do.
		# Win_SellItemList lists the bag a row a slot (Inventory, the slot order), in pages of 8 (Shop.$D, each page's
		# window a cell right of the one before, Right and Left turning them); a sale (Win_ShopSellConfirm's YES) goes
		# straight back to the list's first page and row with the thanks typed (loc_658A8 to loc_65AC2), no press waited.
		return {"version": 1, "flow": ["welcome", "mode", "list", "question", "confirm", "result", "farewell"],
			"params": {"count_format_one": "", "question_ms": question_ms, "result_ms": result_ms, "open_sound": "confirm",
				"silent_steps": "welcome question result", "bag_order": "acquired", "page_rows": 8, "sale_result": "list",
				"welcome_ms": welcome_ms, "mode_ms": mode_ms, "question_press": "ignore", "confirm_wait_ms": frame_ms(growing),
				"held_hurry": 3, "welcome_auto_ms": welcome_auto_ms}, "windows": [
			{"name": "backdrop", "elements": [{"type": "slot", "slot": "backdrop"}]},
			self.window("money", mx, my, mw, mh, visible="open", elements=[self.number("money_value", 64, 8, 7), self.text("'MST'", 72, 8)]),
			{**self.keeper(), "visible": "open && keeper >= 0"},
			self.window("tabs", tx, ty, tw, th, visible="open && flow_step != 'welcome' && flow_step != 'farewell' && choices_ready",
				elements=[self.options("choices", "choice_cursor", 8, 8)]),
			self.window("equip", *self.rect("shop.buy", "Shop.$35"), visible=wearing, close={"kind": "grow_x", "step": self.n(16), "step_ms": close_step_ms,
				"cell": self.n(8)}, elements=[
				{"type": "repeater", "items": "wear_members", "x": self.n(8), "y": self.n(8), "layout": "column", "dy": self.n(16), "template": [
					{"type": "pointer", "cursor": "mark", "x": 0, "y": 0, "size": self.n(8), "visible": "can_wear"},
					self.text("name", 16, 0, max_width=48, ellipsis=False)]},
				*self.caption("ui.items.can_equip", 8, "5")]),
			self.window("box", f"tab == 0 ? {{{bx}}} : {{{sx}}} + {{8}} * page", f"tab == 0 ? {{{by}}} : {{{sy}}}", f"tab == 0 ? {{{bw}}} : {{{sw}}}",
				"{16} * clamp(len(rows), 1, 8) + {8}", visible=listed, elements=[
				{"type": "text", "visible": "len(rows) == 0 && tab == 0", "key": "ui.shop.nothing_for_sale", "x": self.n(8), "y": self.n(8), "size": self.size},
				{"type": "text", "visible": "len(rows) == 0 && tab != 0", "key": "ui.shop.nothing_to_sell", "x": self.n(8), "y": self.n(8), "size": self.size},
				self.list_rows("rows", "list", 8, 8, bw - 16, 128, text="name", right="price", right_x=f"tab == 0 ? {{{bw - 16}}} : {{{sw - 16}}}", probe=False,
					active="flow_step == 'list'")]),
			# Window_Draw's steps come an original frame apart (`step_ms` 17, the whole milliseconds nearest 1000 / 59.92): the
			# YES / NO opens when the question and the equip window's closing are done, and grows as the original's.
			{**self.yes_no("confirm", "confirm_options", "confirm_cursor", self.rect("shop.buy", "Shop.$5"), visible="open && flow_step == 'confirm'"),
				"open": {"kind": "grow_x", "step": self.n(16), "step_ms": round(1000 / 59.92), "cell": self.n(8)}},
			message,
		]}

	def find(self) -> dict:
		"""The full bag's find (FieldRoutine_ItemFound, TreasureChest windows): the message window (TreasureChest.$0) with
		the chest's lines, "Itempack is full!" and then "Discard one of your items."; the find (TreasureChest.$1) and the
		bag in pages of 8 (TreasureChest.$4 to $8, a cell right a page) with the cursor first on the find; DSC / USE or
		RET / USE (TreasureChest.$2), YES / NO starting on NO (TreasureChest.$3), TO? (TreasureChest.$9). The party panel
		the original opens beside TO? is left out."""
		mx, my, mw, mh = self.rect("chest", "TreasureChest.$0")
		fx, fy, fw, fh = self.rect("chest", "TreasureChest.$1")
		bx, by, bw, _ = self.rect("chest", "TreasureChest.$4")
		choosing = "step != 'full' && step != 'result'"
		message = self.window("message", mx, my, mw, mh, elements=[
			self.text("message", 8, 8, wrap=True, max_width=mw - 16, lines=2, line_height=16)])
		return {"version": 1, "params": {"page_rows": 8, "pieces": 1, "stack_rows": "single"}, "windows": [
			message,
			self.window("found", fx, fy, fw, fh, visible=choosing, elements=[
				self.slot(8, 8), self.red(8, 8, visible="on_found && step == 'list'"), self.text("found_name", 24, 8, max_width=fw - 32, ellipsis=False)]),
			self.window("bag", f"{{{bx}}} + {{8}} * page", by, bw, "{16} * clamp(len(item_rows), 1, 8) + {8}", visible=choosing, elements=[
				self.list_rows("item_rows", "list", 8, 8, bw - 16, 128, text="name", active="!on_found && step == 'list'")]),
			self.window("decide", *self.rect("chest", "TreasureChest.$2"), visible="step == 'decide' || step == 'member'",
				elements=[self.options("options", "option_cursor", 8, 8)]),
			self.yes_no("confirm", "confirm_options", "confirm_cursor", self.rect("chest", "TreasureChest.$3"), visible="step == 'confirm'"),
			self.who("members", "member_rows", "member_list", self.rect("chest", "TreasureChest.$9"), "step == 'member'", caption="ui.menu.caption.to"),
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
		# The sample's pause (the original has none): its rows in a window at the middle of the screen, by whole cells.
		return {"version": 1, "windows": [
			{"name": "scene", "elements": [{"type": "slot", "slot": "scene"}]},
			self.window("box", 88, "({224} - h) / {16} * {8}", 144, "{16} * len(rows) + {16}", elements=[self.options("rows", "cursor", 8, 8)]),
		]}

	def travel(self) -> dict:
		"""Win_TelepipePlaceList (Menu.$36) over the field menu's windows and its open page (`over_menu`, `over_page`: the
		item list and USE / LOOK / DSCD stay up): the towns' names two cells apart,
		TO? five cells in on the bottom frame row, no Cancel row (`cancel_row` 0, Back cancels), even for one town; the
		way out of a dungeon goes at once. Win_ItemTeleportMsg's message (`leave_key`) stays in the message window
		(Menu.$35) until a button, the town list still open under it (`listed`: Win_TelepipePlaceList opens the message
		over its own window, which DestroyAllWindows closes with it); the original says nothing on using it or arriving (`used_toast` 0), and a refusal shows
		in the page's message window (`refusal` "page")."""
		x, y, w, _ = self.rect("field_menu.items", "Menu.$36")
		params = {"one_destination": "go", "cancel_row": 0, "leave_key": "ui.travel.leaving", "message_ms": 0, "over_menu": 1, "over_page": 1,
			"used_toast": 0, "refusal": "page"}
		# The Telepipe and Ryuka always list their towns (TO?), the Escapipe and Hinas go at once; over the menu's windows.
		return {"version": 1, "params": params, "one_destination_for": {"town": "list", "dungeon_exit": "go"}, "windows": [
			{"name": "backdrop", "elements": [{"type": "slot", "slot": "backdrop"}]},
			self.window("box", x, y, w, "{16} * clamp(len(destinations), 1, 5) + {16}", visible="phase == 'list' || listed", elements=[
				self.list_rows("destinations", "list", 8, 8, w - 16, 80, text="name"),
				*self.caption("ui.menu.caption.to", 40, "clamp(len(destinations), 1, 5)")]),
			self.message_window("message", "message", "phase != 'list' && message != ''"),
			self.margin_toasts(*self.rect("system.save", "System.$6")),
		]}

	def overlay(self, slot: str) -> dict:
		# The page the slot draws (menu_quests, menu_log) frames its own window on the slot's rectangle.
		return {"version": 1, "windows": [
			{"name": "backdrop", "elements": [{"type": "slot", "slot": "backdrop"}]},
			{"name": "box", "elements": [{"type": "slot", "slot": slot, "x": self.n(16), "y": self.n(16), "w": self.n(288), "h": self.n(192)}]},
		]}

	def pad_params(self) -> dict:
		"""The name pad (name entry, macro name) in the menu's 8x8 letters: a box a row of 8-pixel text high with a cell
		of inset, the cells 16 high (the slot's width over 13 wide), as the original's option rows."""
		return {k: self.n(v) for k, v in {"pad_box_h": 24, "pad_gap": 4, "pad_cell_h": 16, "pad_entry_size": 8, "pad_label_size": 8,
			"pad_text_x": 8, "pad_text_y": 8, "pad_label_y": 4}.items()}

	def name_entry(self) -> dict:
		# The member's portrait and the question at the top of one window; the code draws the letter grid (slot `entry`)
		# under them at the pad's sizes.
		return {"version": 1, "params": self.pad_params(), "windows": [
			{"name": "backdrop", "elements": [{"type": "slot", "slot": "backdrop"}]},
			self.window("box", 16, 16, 288, 192, elements=[
				{"type": "image", "image": "portrait", "x": self.n(8), "y": self.n(8), "w": self.n(48), "h": self.n(48)},
				{"type": "text", "key": "ui.name_entry.prompt", "args": ["member_name"], "x": self.n(64), "y": self.n(8), "size": self.size,
					"wrap": True, "max_width": self.n(208), "lines": 3, "line_height": self.n(16)},
				{"type": "slot", "slot": "entry", "x": self.n(8), "y": self.n(64), "w": self.n(272), "h": "entry_h"}]),
		]}

	# ------------------------------------------------------------------ battle

	def battle(self) -> dict:
		b = self.screens["battle"]
		win = {w["id"]: w for w in b["windows"]}
		panel = win["battle.party_panel"]
		px, py, pw, ph = (panel["rect"]["px"][k] for k in ("x", "y", "w", "h"))
		sections = {int(w["id"][-1]): w for w in b["windows"] if w["id"].startswith("battle.party_section.slot")}
		# Each member's section, in marching order: slot 0 in the middle, then alternately left and right.
		slots = [[self.n(sections[i]["anchors"]["name"]["col"] * 8 - px), 0] for i in range(5)]
		a0 = sections[0]["anchors"]
		name_y = a0["name"]["row"] * 8 - py
		hp_y, tp_y = a0["hp_label"]["row"] * 8 - py, a0["tp_label"]["row"] * 8 - py
		value_right = (a0["hp_value"]["col"] + a0["hp_value"]["digits"] - a0["name"]["col"]) * 8
		icon_x = (a0["command_icon"]["col"] - a0["name"]["col"]) * 8
		layouts = {len(l["x_centre_px"]): l["x_centre_px"] for l in b["enemy_layouts"]["layouts"]}
		assert layouts[2] == [112, 208] and layouts[3] == [72, 160, 248]
		k = self.k
		params = {
			"stage_bottom": "H",
			"party_x": "W/2", "party_dx": 56 * k, "party_foot": 168 * k, "party_dy": 0, "party_size": 48 * k,
			"vehicle_x": "W/2", "vehicle_foot": 200 * k, "vehicle_size": 64 * k,
			# While a command is chosen the members step past the window in their slots' order left to right.
			"step_gap": 0, "step_margin": 0, "step_aside": 1,
			# The original's four enemy layouts: centres 160; 112, 208; 72, 160, 248; 64 ... 256 (96 apart at most,
			# 264 shared out), art bottom at y 120.
			"enemy_x": "W/2", "enemy_row_max": 4, "enemy_row_span": f"W-{56 * k}", "enemy_row_spacing_max": 96 * k, "enemy_row_foot": 120 * k,
			"enemy_row_stagger": 0, "enemy_ranks_interleaved": 1, "enemy_rank_span": f"W-{56 * k}", "enemy_front_foot": 128 * k, "enemy_back_foot": 104 * k,
			"enemy_size": str(64 * k),
			"log_rows": 4, "log_wrap_margin": 16 * k,
			# Plane B fills the screen from the top (convert_assets.py cuts each backdrop to it with the shake's margin).
			"backdrop_h": f"H+{8 * k}", "ground_h": f"H+{8 * k}",
			# The original names the enemy groups in windows (below) and shows no HP bars.
			"enemy_labels": 0, "enemy_bars": 0,
			"label_max_width": 80 * k, "label_y": 2 * k, "label_h": 10 * k, "label_pad": 2 * k, "label_text_y": 1 * k,
			"enemy_bar_y": 12 * k, "enemy_bar_w": 32 * k, "enemy_bar_h": 2 * k, "enemy_icons_y": 4 * k, "icon_size": 8 * k, "icon_gap": 0,
			"pointer_size": 16 * k, "pointer_y": 16 * k, "pointer_member_y": 8 * k, "pointer_bob": 2 * k,
			"number_size": self.size, "number_critical_size": self.size, "number_tp_size": self.size, "number_word_size": self.size,
			"number_y": 8 * k, "number_member_y": 12 * k, "number_rise": 10 * k, "number_gap": 2 * k,
			# The number windows show the plain number: no weak, resisted, critical or miss words.
			"effectiveness_marks": 0, "critical_marks": 0, "miss_marks": 0,
			"effect_scale": k, "effect_scale_large": k, "motion_percent": 25,
			"dev_badge_y": "H - " + str(10 * k),
		}
		# loc_8684 draws each member's 6x6-cell body at its party slot's x ($120/$F0/$150/$C0/$180: centres 160, 112, 208,
		# 64, 256), rows 15 to 20, so the feet stand on the panel's top. The sections under them are 56 apart, the bodies 48.
		bodies = b["facts"]["layering.party_bodies"]["value"]
		for i in range(5):
			# Beside the frame's middle, and up from its bottom, so a wider or taller frame (fill window) keeps them there.
			offset = (bodies["slot_x_screen_centre"][f"slot{i}"] - 160) * k
			params[f"party_slot_{i}_x"] = "W / 2" if offset == 0 else f"W / 2 {'+' if offset > 0 else '-'} {abs(offset)}"
			params[f"party_slot_{i}_foot"] = f"H - {224 * k - (bodies['row'] + bodies['rect_tiles_each']['h']) * 8 * k}"
		assert params["party_slot_0_foot"] == f"H - {224 * k - py * k}"
		# Battle_DrawCommandIcons: a member's name, labels and numbers take its status's palette line (poisoned, then
		# paralyzed or asleep, then fallen); the command slot shows the command chosen, "?" before, or the paralyzed,
		# asleep and fallen marks. The statuses table names the colours, so `status_color` tells the marks apart. The
		# command is Battle_Command_Data's, which Battle_TechCommand (and the skill, item and attack commands) write as
		# their list or target cursor opens: the slot shows the command row picked meanwhile (`chosen_icon`).
		ink = "fallen ? 'fallen' : status_color != '' ? status_color : 'text'"
		still = "status_color == 'paralyzed' || status_color == 'asleep'"
		icon = lambda name, visible: {"type": "box", "frame": f"icon_{name}", "visible": visible, "x": self.n(icon_x), "y": self.n(name_y),  # noqa: E731
			"w": self.n(16), "h": self.n(16)}
		member = [
			self.text("name", 0, name_y, max_width=32, ellipsis=False, color=ink),
			icon("none", f"alive && command_icon < 0 && chosen_icon < 0 && !({still}) && phase != 'ended'"),
			{"type": "image", "visible": f"alive && (command_icon >= 0 || chosen_icon >= 0) && !({still})", "image": "command_icon >= 0 ? command_icon : chosen_icon",
				"x": self.n(icon_x), "y": self.n(name_y),
				"w": self.n(16), "h": self.n(16)},
			icon("paralyzed", "alive && status_color == 'paralyzed'"),
			icon("asleep", "alive && status_color == 'asleep'"),
			icon("fallen", "!alive"),
			self.text(f"'{HP_LABEL}'", 0, hp_y, color=ink),
			*self.hp_number("hp", value_right, hp_y, 3, color=ink),
			self.text(f"'{TP_LABEL}'", 0, tp_y, color=ink),
			*self.hp_number("tp", value_right, tp_y, 3, color=ink),
			{"type": "slot", "slot": "anchor", "x": -self.n(4), "y": -self.n(56), "w": self.n(56), "h": self.n(56)},
		]
		empty = [icon("empty", "true"), self.text(f"'{HP_LABEL}'", 0, hp_y), self.text(f"'{TP_LABEL}'", 0, tp_y)]
		dividers = [{"type": "box", "frame": "divider", "x": self.n(col * 8 - px - 8), "y": 0, "w": self.n(24), "h": self.n(ph)} for col in panel["dividers_cols"]]
		# loc_7382 copies the panel's map into plane A whole: it does not open as the windows do.
		# The original writes the panel after the battle-in slide, with the members' bodies.
		# Aboard a vehicle the cockpit (the vehicle overlay, loc_740E's plane map) stands in the panel's place.
		strip = self.window("strip", px, py, pw, ph, frame="battle", grow=False, visible="!transition_playing && len(vehicle) == 0", elements=dividers + [
			{"type": "repeater", "items": "members", "count": 5, "layout": "slots", "slots": slots, "template": member, "empty": empty}])

		# Each round opens on COMD / MACR / RUN (Battle_OpenMainOptions, `command_top`); COMD opens the original's command
		# window (Battle_OpenCharComd) by the chooser's party slot (`actor_slot`): its five icons three cells apart from
		# cell (1, 1), Left and Right moving the command cursor (Battle_ComdCursorInitPos, 24 px a step) over the chosen
		# one's bottom edge. The members' rows are those five only (`command_rows`): escape and macros are the main
		# options' RUN and MACR, and the original has no auto command. A vehicle's menu is its skills, so it keeps a list.
		comd = win["battle.command"]
		by_slot = lambda values: " : ".join(f"actor_slot == {i} ? {v}" for i, v in enumerate(values[:-1])) + f" : {values[-1]}"  # noqa: E731
		comd_rects = sorted(comd["variants"], key=lambda v: v["slot"])
		kw, kh = comd["rect"]["px"]["w"], comd["rect"]["px"]["h"]
		ox, oy, ow, oh = (win["battle.main_options"]["rect"]["px"][k] for k in ("x", "y", "w", "h"))
		# The command window stays up under the list or the target cursor a command opens (Battle_OpenTechs and
		# Battle_PickTargetEnemy leave it; Battle_CharComdSelected closes it with the list), its rows then `command_items`;
		# its cursor goes with the list (Battle_TechCommand's clr.w (a4)) and stays still over ATTACK while a target is
		# picked (BattleObj_ComdCursorFixed).
		icons = "(list_kind == 'command' || chosen_command != '') && len(vehicle) == 0"
		icon_rows = "list_kind == 'command' ? menu_items : command_items"
		# The main options open as a window of their own each round (Battle_CreateWindow from its middle).
		top = self.window("top", ox, oy, ow, oh, frame="battle", visible="menu_shown && list_kind == 'top'",
			elements=[self.options("menu_items", "cursor", 8, 8, battle=True, cursor="red_battle")])
		command_icons = self.window("command_icons", by_slot([self.n(v["rect"]["x"] * 8) for v in comd_rects]), comd_rects[0]["rect"]["y"] * 8, kw, kh,
			frame="battle", visible=f"menu_shown && {icons}", elements=[
			{"type": "repeater", "items": icon_rows, "count": f"min({len(COMMAND_ICONS)}, len({icon_rows}))", "x": self.n(8), "y": self.n(8), "layout": "row",
				"dx": self.n(24), "template": [{"type": "image", "image": "icon", "visible": "usable", "w": self.n(16), "h": self.n(16)}]},
			{"type": "pointer", "cursor": "command", "visible": "list_kind == 'command' || (list_kind == 'target' && chosen_command == 'attack')",
				"x": f"(list_kind == 'command' ? cursor : list_index) * {self.n(24)} + {self.n(8)}", "y": self.n(20), "size": self.n(16)}])
		# A technique, skill or item list opens in its own window by the chooser's party slot (the three share the place,
		# four rows two cells apart, each its own width: 96, 120, 112): a technique shows its TP cost at the right, a skill
		# its uses. The macro list stands in the main options' place, as wide as the item list.
		tech, skill, item = (win[f"battle.{n}"] for n in ("tech", "skill", "item"))
		ch = tech["rect"]["px"]["h"]
		tech_rects = sorted(tech["variants"], key=lambda v: v["slot"])
		width = (f"list_kind == 'technique' ? {self.n(tech['rect']['px']['w'])} : list_kind == 'skill' ? {self.n(skill['rect']['px']['w'])} : "
			f"{self.n(item['rect']['px']['w'])}")
		first = "cursor / 4 * 4"
		shown = f"i >= {first} && i < {first} + 4"
		row_y = f"(i - ({first})) * {self.n(16)}"
		right = f"({width}) - {self.n(16)}"
		rows = {"type": "repeater", "items": "menu_items", "x": self.n(8), "y": self.n(8), "layout": "column", "dy": 0, "template": [
			*({**self.slot(0, 16 * r, True), "visible": f"i == {first}"} for r in range(4)),
			{**self.slot(0, 0, True), "visible": shown, "y": row_y},
			{**self.red(0, 0, "red_battle"), "visible": f"{shown} && i == cursor", "y": row_y},
			# An item's name has the row to the count's column (ten letters in the item window), the others stop short of the cost.
			{"type": "text", "value": "name", "visible": shown, "x": self.n(16), "y": row_y, "size": self.size, "color": "usable ? 'text' : 'dim'",
				"max_width": f"({right}) - (list_kind == 'item' ? {self.n(16)} : {self.n(40)})", "ellipsis": False},
			{"type": "text", "value": "cost", "visible": f"{shown} && cost > 0", "x": 0, "y": row_y, "w": right, "align": "right", "size": self.size},
			# A skill's uses a cell after the uses mark (tile $6FF, the font's U+E003), as the captures show it (loc_5102).
			{"type": "text", "value": f"'{USES_MARK} ' + uses", "visible": f"{shown} && list_kind == 'skill' && uses >= 0", "x": 0, "y": row_y, "w": right, "align": "right", "size": self.size},
			# The original lists each item a row: a stack's count only where there are more than one (`count_format_one` "").
			{"type": "text", "value": "count_text", "visible": f"{shown} && list_kind == 'item'", "x": 0, "y": row_y, "w": right, "align": "right", "size": self.size},
		]}
		lists = "list_kind == 'technique' || list_kind == 'skill' || list_kind == 'item' || (list_kind == 'command' && len(vehicle) > 0)"
		ability_list = self.window("ability_list", f"actor_slot >= 0 ? {by_slot([self.n(v['rect']['x'] * 8) for v in tech_rects])} : {self.n(32)}",
			tech_rects[0]["rect"]["y"] * 8, width, ch, frame="battle", visible=f"menu_shown && ({lists})", elements=[rows])
		# MACR's letters (Battle_OpenMacroLetters: a 5x17-cell window at cell (4, 4), a slot box and a letter every two
		# rows from cell (1, 1)), the highlighted macro's lines beside them (Battle_OpenMacroChar: 17x11 cells at (10, 9),
		# a member's step a line every two rows from cell (1, 1)).
		# Each is a window of its own (Battle_SetupWindow), drawn at once.
		macro_shown = "menu_shown && list_kind == 'macro'"
		macro_letters = self.window("macro_letters", 32, 32, 40, 136, frame="battle", grow=False, visible=macro_shown, elements=[
			{"type": "repeater", "items": "menu_items", "x": self.n(8), "y": self.n(8), "layout": "column", "dy": self.n(16), "template": [
				self.slot(0, 0, True), self.red(0, 0, "red_battle", visible="i == cursor"),
				{"type": "text", "value": "slot_label", "x": self.n(16), "size": self.size, "color": "state_color != '' ? state_color : 'text'"}]}])
		macro_lines = self.window("macro_lines", 80, 72, 136, 88, frame="battle", grow=False, visible=macro_shown, elements=[
			{"type": "repeater", "items": "macro_lines", "x": self.n(8), "y": self.n(8), "layout": "column", "dy": self.n(16), "template": [
				self.text("text", 0, 0, max_width=120, ellipsis=False)]}])
		# The command window, each list and each enemy group's name are windows of their own (Battle_SetupWindow each), so a
		# later one covers an earlier one where they meet; `command` keeps the macro windows and the target pointer, one
		# pixel wide so the members do not step aside for it.
		command = self.window("command", 0, 0, 1, ch, frame="none", visible="menu_shown", elements=[
			{"type": "slot", "slot": "target_pointer"}])
		# A one-line message (loc_4928's 18x3 window on row 18) as wide as its words need, 38 letters at most, centered by
		# whole cells: the sample's outcome and notices are longer than the original's 16 letters.
		mx, my, mw, mh = win["battle.message"]["rect"]["px"].values()
		message_w = self.e(f"min({{304}}, max({{{mw}}}, measure(banner, {self.size}) + {{16}})) / {{16}} * {{16}}")
		message = self.window("banner", f"{{160}} - ({message_w}) / 2", my, message_w, mh, frame="battle", visible="banner != '' && !banner_plate", elements=[
			{"type": "group", "alpha": "banner_alpha", "elements": [self.text("banner", 8, 8, max_width="cw - {16}", ellipsis=False, color="banner_cancel ? 'bad' : 'text'")]}])
		# loc_4624's results window (20x5 cells on row 16, lines from cells (11, 17) and (11, 19)), each page waiting for a
		# button (end.victory_sequence): the outcome alone (`result_sequence` victory), the experience and money two lines
		# a page (`result_page_lines`), then the level-ups as many. Two cells wider than the original's 18 letters for the
		# sample's level-up lines.
		rx, ry, rw, rh = win["battle.results"]["rect"]["px"].values()
		arrow = {"type": "image", "visible": "result_more", "image": "page_arrow", "x": f"cw - {self.n(24)}", "y": f"ch - {self.n(8)}", "w": self.n(16), "h": self.n(8)}
		victory = self.window("victory", rx, ry, rw, rh, frame="battle", visible="phase == 'ended' && result_phase == 'victory'",
			elements=[self.text("outcome", 8, 8, max_width=rw - 16, ellipsis=False)])
		# A successful run: Battle_OpenRunMessage's "<name> retreated!" in the one-line message window (the first member
		# standing, loc_467A), the enemy groups' names and the party panel still up, until a button (Battle_LastMessage).
		escape = self.window("escape", mx, my, mw, mh, frame="battle", visible="phase == 'ended' && result_phase == 'escape'",
			elements=[self.text("escape_text", 8, 8, max_width=mw - 16, ellipsis=False)])
		rx, rw = rx - 16, rw + 32
		result = self.window("result", rx, ry, rw, rh, frame="battle", visible="phase == 'ended' && result_phase == 'result'", elements=[
			{"type": "repeater", "items": "result_lines", "x": self.n(8), "y": self.n(8), "dy": self.n(16), "template": [
				self.text("text", 0, 0, max_width=rw - 16, ellipsis=False, color="kind == 'fallen' ? 'bad' : 'text'")]},
			arrow])
		# The level-ups two lines a page in the same window (`level_page_lines`), each page waiting for a button.
		levels = self.window("levels", rx, ry, rw, rh, frame="battle", visible="phase == 'ended' && result_phase == 'level_ups'", elements=[
			{"type": "repeater", "items": "level_lines", "x": self.n(8), "y": self.n(8), "dy": self.n(16),
				"template": [self.text("text", 0, 0, max_width=rw - 16, ellipsis=False)]},
			{**arrow, "visible": "level_more"}])
		# loc_7B94: the enemy groups' names, the first at cell (2, 1), the second at (26, 1), 12x3 cells each.
		groups = [win[f"battle.enemy_group_name.{i}"]["rect"]["px"] for i in range(2)]
		# The group names come after the battle-in slide too.
		# They stay up under a run's message (Battle_OpenRunMessage).
		enemies = [self.window("enemies" if i == 0 else f"enemies_{i + 1}", g["x"], g["y"], g["w"], g["h"], frame="battle",
			visible=f"len(enemy_groups) > {i} && (phase != 'ended' || result_phase == 'escape') && !transition_playing", elements=[
			{"type": "repeater", "items": "enemy_groups", "count": f"min({i + 1}, len(enemy_groups))", "template": [
				self.text("name", 8, 8, visible=f"i == {i}", max_width=g["w"] - 16, ellipsis=False)]}]) for i, g in enumerate(groups)]
		# loc_4A94: a member's technique, skill, item, combination or DEFENSE opens a 12x3-cell window on row 18 placed by its
		# party slot (x 40, 136, 88, 88, 136), the name at cell (1, 1); a plain attack opens none (`action_chosen`). An
		# enemy's ability name takes the first enemy group's window (the recordings).
		act = win["battle.action_name"]
		aw, ah, ay = act["rect"]["px"]["w"], act["rect"]["px"]["h"], act["rect"]["px"]["y"]
		act_x = {v["slot"]: v["rect"]["x"] * 8 for v in act["variants"]}
		plate = lambda w, h: [  # noqa: E731
			{"type": "box", "frame": "battle", "w": self.n(w), "h": self.n(h)},
			self.text("banner", 8, 8, max_width=w - 16, ellipsis=False, color="banner_cancel ? 'bad' : 'text'")]
		name_plate = {"name": "name_plate", "visible": "banner != '' && banner_plate", "elements": [
			{"type": "group", "visible": "actor_slot < 0", "x": self.n(groups[0]["x"]), "y": self.n(groups[0]["y"]), "alpha": "banner_alpha",
				"elements": plate(groups[0]["w"], groups[0]["h"])},
			{"type": "group", "visible": "actor_slot >= 0 && action_chosen", "x": by_slot([self.n(act_x[i]) for i in range(5)]), "y": self.n(ay), "alpha": "banner_alpha",
				"elements": plate(aw, ah)}]}
		windows = [
			{"name": "stage", "elements": [{"type": "slot", "slot": "stage"}]},
			strip,
			*enemies,
			# Battle_DrawVehicleCommandIcons: the vehicle's SP in the cockpit's window, "SP:" from cell (6, 19), three digits.
			{"name": "vehicle", "visible": "len(vehicle) > 0 && !transition_playing", "elements": [
				{"type": "repeater", "items": "vehicle", "x": self.n(48), "y": self.n(152), "template": [self.text("'SP:'", 0, 0), *self.hp_number("hp", 48, 0, 3)]}]},
			name_plate,
			{"name": "effects", "elements": [{"type": "slot", "slot": "effects"}]},
			self.window("log", 16, 8, 288, 4 * 16 + 16, frame="battle", visible="log_shown", elements=[
				{"type": "repeater", "items": "log_lines", "x": self.n(8), "y": self.n(8), "dy": self.n(16), "template": [self.text("text", 0, 0, color="newest ? 'text' : 'dim'")]}]),
			message,
			top,
			command_icons,
			ability_list,
			macro_letters,
			macro_lines,
			command,
			# The original shows no description strip: only the sample's MACR without macros says so there, in the message
			# window's place. The code places by the strip and the keys line.
			self.window("description", mx - 32, my, mw + 64, mh, frame="battle", visible="list_kind == 'top' && description_shown && description != ''", elements=[
				self.text("description", 8, 8, max_width=mw + 48, ellipsis=False)]),
			self.window("keys", 0, 224, 320, 0, frame="none", visible="false"),
			victory,
			escape,
			result,
			levels,
		]
		statuses = {
			"poison": {"color": "poisoned", "icon": "none", "priority": 1},
			"sleep": {"color": "asleep", "icon": "none", "priority": 2},
			"paralysis": {"color": "paralyzed", "icon": "none", "priority": 3},
			"seal": {"icon": "none"},
		}
		# Left and Right walk the command icons, each round opens on COMD / MACR / RUN, the results go two lines a page, and the
		# enemies' status icons follow the statuses table (none, as the original shows).
		# The members stand only while they choose or act (loc_8684): none on the result screen, and none during the
		# battle-in slide, which writes them after it with the panel. A lost battle's message waits 120 frames
		# (Battle_DefeatedMsg, $78), then the game goes back without a button.
		params.update({"command_axis": "row", "command_top": 1, "result_page_lines": 2, "enemy_statuses": 1,
			"party_figures": "result_step || transition_playing ? 0 : 1", "game_over_confirm": 0,
			# The number windows show the damage computed, not what the target had left (loc_29B4 prints the damage
			# list); the Item list puts the four worn pieces first (loc_204E).
			"damage_numbers": "rolled", "item_order": "equipment_then_items",
			# Every worn piece in its equipment byte (both hands, head, body), then the bag's things, unworn pieces included,
			# in their Inventory slots' order (Battle_FillItemList), each pickable.
			"item_list": "all", "worn_order": "weapon left_hand head body", "bag_order": "acquired",
			# Zio's first battle, which Cutscene_DemiRescue's script ends after its rounds, goes from the battle's track to the
			# scene's next one with no fanfare (the captures: laughter, then red_alert).
			"scripted_end_music": "battle",
			# The lists show four rows a window; Right and Left open the next or the previous four on its first row
			# (loc_2310, loc_235C).
			"option_page": 4,
			# The main options start opening 12 frames after the enemy groups' names (the captures).
			"command_open_delay": round(12 * 1000 / 59.92), "count_format_one": "", "level_page_lines": 2,
			# A lost battle: Battle_OpenDefeatedMsg's "<name> defeated...!" alone in the results window, no outcome banner,
			# back to the title after 120 frames; the name is the leader's ($FFFF4404: Current_Party_Slots' first member's
			# stats, set as the battle opens).
			"defeat_message": "ui.battle.result.defeat", "defeat_member": "leader",
			# A successful run: "<name> retreated!" in its own step (the `escape` phase), no outcome banner, no result
			# window; the name is the first member still standing (loc_467A skips the dead).
			"escape_message": "ui.battle.result.escaped", "escape_member": "leader",
			# The round plays at its own pace: only the menus (RunBattleRoutines2) read the pad, not the turns' motion.
			"playback_confirm": "ignore",
			# Battle_MainOptions and Battle_CharCommand keep their cursors in Battle_Main_Option_Index and
			# Battle_Char_Comd_Index (a word per member), which only the battle's load clears ($FFFF4000-$47FF): each
			# round's COMD / MACR / RUN and each member's icons open where they were, and Back from a list
			# (Battle_BackFromTechs and the like) leaves the icon on it.
			"command_cursor": "kept",
			# Battle_FillTechList and Battle_FillSkillList read a member's slots from the last learned down
			# (techs+$F, skills+7). Battle_DrawCommandIcons draws no attack icon without a weapon in either hand, and
			# Battle_AttackCommand then returns with no sound. ATTACK and a one-enemy technique, skill or item count the
			# enemies standing and take a lone one at once (loc_1684, Battle_ComdTechTarget_SingleEnemy and kin); a one-ally
			# one in a party of one takes that member (loc_1AE0).
			"ability_order": "latest_first", "attack_unarmed": "none", "lone_target": "auto",
			# The press that turns the victory message (Battle_VictoryMessage) and each that opens a level's page
			# (BattleResults_LevelUp) plays SFXID_Selection; BattleResults_LevelUpStats' pages play nothing.
			"result_advance_sound": "confirm", "level_advance_sound": "level",
			# Each level gained is its own run of pages (BattleResults_PartyExp, one level a pass): "<name> LV increased!"
			# alone, then the stats it raised two a page from loc_4156's table (strength, mental, agility, dexterity, max
			# HP, max TP), then the technique and the skill learned, each a page of two lines (loc_42A6, loc_4318).
			"level_lines": "steps"})
		# A vehicle's COMD is its attack and its weapons; MACR and RUN stay the main options' (Battle_MainOptions has no
		# vehicle case), and the original has no auto command.
		command_rows = {"top": ["fight", "macro", "run"], "member": ["attack", "technique", "skill", "item", "defend"], "vehicle": ["attack", "skills"]}
		result_sequence = [{"phase": "victory", "ms": 0}, {"phase": "escape", "ms": 0}, {"phase": "result", "ms": 0}, {"phase": "level_ups", "ms": 0}]
		# The eight macro letters, an empty one in battle line 2's ink ($C000: colour 15, $62E), a set one in the text's.
		return {"version": 1, "params": params, "command_rows": command_rows, "macro_slots": list("ABCDEFGH"),
			"option_states": {"empty": "fallen", "set": "text"}, "statuses": statuses, "result_sequence": result_sequence, "windows": windows}


def anchor_battle_windows(data: dict, k: int) -> None:
	"""Anchors a battle layout's windows to the middle and the bottom of the frame (the top ones to the top), so a wider
	or taller frame (fill window) keeps them where the original had them. At 320x224 every window lands where it did."""
	top_left = {"enemies", "top"}
	top = {"log"}
	for w in data.get("windows", []):
		x, y, wd, ht = w.get("x"), w.get("y"), w.get("w"), w.get("h")
		if w.get("name") in top_left or x is None or y is None or wd is None or ht is None:
			continue
		if w["name"] == "enemies_2":
			w["anchor"] = "top_right"
			w["x"] = 320 * k - x - wd if all(isinstance(v, int) for v in (x, wd)) else f"{320 * k} - ({x}) - w"
			continue
		top_anchored = w["name"] in top
		w["anchor"] = "top" if top_anchored else "bottom"
		w["x"] = x - (320 * k - wd) // 2 if all(isinstance(v, int) for v in (x, wd)) else f"({x}) - ({320 * k} - w) / 2"
		if not top_anchored:
			w["y"] = 224 * k - y - ht if all(isinstance(v, int) for v in (y, ht)) else f"{224 * k} - ({y}) - h"


def vehicle_battle(front: dict, k: int) -> dict:
	"""A vehicle battle's layout: the battle's windows in the vehicles' green (loc_7634's line 3 for a vehicle), opening
	on the vehicle's own menu in the main options' place (attack, OPTIN, run: no COMD / MACR step); OPTIN opens the
	vehicle's weapons in the technique list's place, the first menu staying up (`command_items`)."""
	text = json.dumps(front)
	text = text.replace('"frame": "battle"', '"frame": "vehicle"').replace('"cursor": "slot_battle"', '"cursor": "slot_vehicle"')
	# Battle_UpdateRedCursor's lit phase aboard is $197, the vehicle art's own box, not the red one.
	text = text.replace('"cursor": "red_battle"', '"cursor": "red_vehicle"').replace('"cursor": "red_still"', '"cursor": "red_vehicle_still"')
	text = text.replace(" || (list_kind == 'command' && len(vehicle) > 0)", " || list_kind == 'options'")
	text = text.replace("list_kind == 'skill' && uses >= 0", "(list_kind == 'skill' || list_kind == 'options') && uses >= 0")
	data = json.loads(text)
	top = next(w for w in data["windows"] if w["name"] == "top")
	top["visible"] = "menu_shown && (list_kind == 'command' || list_kind == 'options')"
	top["h"] = f"{16 * k} * len(list_kind == 'options' ? command_items : menu_items) + {8 * k}"
	rows = top["elements"][0]
	rows["items"] = "list_kind == 'options' ? command_items : menu_items"
	for part in rows["template"]:
		if part.get("visible") == "i == cursor":
			part["visible"] = "i == (list_kind == 'options' ? list_index : cursor)"
		# The main options' rows each start with $E196 (Battle_VehOpenMainOptions).
		if part.get("cursor") == "slot_vehicle":
			part["cursor"] = "slot_vehicle_menu"
	# Its own words for the attack (ATTAC, loc_27E75E), in a window 9 cells by 7 (Battle_VehOpenMainOptions' d1, d2).
	top["w"] = 72 * k
	for i, part in enumerate(list(rows["template"])):
		if part.get("type") == "text" and part.get("value") == "text":
			rows["template"][i:i + 1] = [{**part, "visible": "command != 'attack'"},
				{**{key: v for key, v in part.items() if key != "value"}, "key": "ui.battle.vehicle.attack", "visible": "command == 'attack'"}]
			break
	# A run's message on row 12 aboard ($FFFF8616 in Battle_OpenRunMessage).
	next(w for w in data["windows"] if w["name"] == "escape")["y"] = 96 * k
	data["params"]["command_top"] = 0
	data["command_rows"] = {"vehicle": ["attack", "options", "escape"]}
	return data


def sound_values(audio: Path) -> dict[str, dict[str, str]]:
	"""The ROM's sound numbers ({sound:N}) to the ids the audio import gives a file (catalog.json's rom_id): `cues`
	the effects the game data plays (assets.json's cue entries), `music` the tracks (its music entries)."""
	if not (audio / "catalog.json").exists():
		return {"cues": {}, "music": {}}
	entries = json.loads((audio / "assets.json").read_text())["audio"]
	sounds = sorted(json.loads((audio / "catalog.json").read_text())["sounds"].values(), key=lambda v: v["rom_id"])
	ids = {kind: {e["id"] for e in entries if e["kind"] == kind} for kind in ("cue", "music")}
	return {"cues": {str(v["rom_id"]): v["id"] for v in sounds if v["id"] in ids["cue"]},
		"music": {str(v["rom_id"]): v["id"] for v in sounds if v["id"] in ids["music"]}}


def shop_no_wear_window(disasm: Path, core: Path) -> list[str]:
	"""The converted ids of the items Win_ShopBuyList's loc_65BF2 passes over before it opens the equip window
	(`cmpi.b #ItemID, d0` then `beq.w loc_65D10`): ItemID_AlisSword."""
	lines = (disasm / "ps4.asm").read_text(errors="replace").splitlines()
	constants = (disasm / "ps4.constants.asm").read_text(errors="replace")
	names = {int(m.group(2), 16): m.group(1) for m in re.finditer(r"^ItemID_(\w+)\s*=\s*id\([^)]*\)\s*;\s*\$([0-9A-Fa-f]+)", constants, re.M)}
	norm = lambda name: re.sub(r"[^a-z0-9]", "", name.lower())  # noqa: E731
	ids = {norm(e["id"]): e["id"] for e in json.loads((core / "equipment.json").read_text())["equipment"]}
	start = lines.index("loc_65BF2:")
	out = []
	for a, b in zip(lines[start + 1:start + 12], lines[start + 2:start + 13]):
		m = re.fullmatch(r"cmpi\.b\s+#\$([0-9A-Fa-f]+),\s*d0", a.split(";", 1)[0].strip())
		if m and re.fullmatch(r"beq(\.[sw])?\s+loc_65D10", b.split(";", 1)[0].strip()):
			name = names.get(int(m.group(1), 16), "")
			if norm(name) in ids:
				out.append(ids[norm(name)])
	return out


def unnamed_enemies(disasm: Path, core: Path) -> list[str]:
	"""The converted ids of the enemies whose EnemyInitRoutinesOffs routine sets $FFFF4660 (the first enemy group
	object's $20): EnemyGroup_ShowNames then opens no name window (loc_B40C). The routine is followed through its
	branches and calls to its rts; the table's index is the enemy id, as core/enemies.json's order."""
	lines = (disasm / "ps4.asm").read_text(errors="replace").splitlines()
	labels = {}
	for i, line in enumerate(lines):
		if m := re.match(r"^([A-Za-z_]\w*):", line):
			labels.setdefault(m.group(1), i)

	def sets(label: str, seen: set) -> bool:
		if label in seen or label not in labels:
			return False
		seen.add(label)
		for line in lines[labels[label] + 1:]:
			code = line.split(";", 1)[0].strip()
			if re.fullmatch(r"st\s+\(\$FFFF4660\)\.l", code):
				return True
			if m := re.fullmatch(r"(jsr|bsr(?:\.[sw])?|b[a-z]{2}(?:\.[sw])?|bra(?:\.[sw])?)\s+\(?(\w+)\)?(?:\(pc\)|\.l)?", code):
				if sets(m.group(2), seen):
					return True
				if m.group(1).startswith("bra"):
					return False
			if code == "rts" or code.startswith("jmp"):
				return False
		return False

	start = labels["EnemyInitRoutinesOffs"]
	routines = []
	for line in lines[start + 1:]:
		m = re.match(r"\s*dc\.w\s+(\w+)-EnemyInitRoutinesOffs", line)
		if not m:
			break
		routines.append(m.group(1))
	enemies = json.loads((core / "enemies.json").read_text())["enemies"]
	out = [enemies[i]["id"] for i, r in enumerate(routines) if i < len(enemies) and sets(r, set())]
	# The flag stays set for the battle, so the forms such an enemy changes into (The Profound Darkness's, whose
	# routines are EnemyInit_ProfoundDarkness2's bare rts and EnemyInit_Nothing) show no name either.
	forms = {e["id"]: e.get("transforms_into") or e.get("next_form") for e in enemies}
	for eid in list(out):
		while (eid := forms.get(eid)) and eid not in out:
			out.append(eid)
	return out


def main() -> int:
	ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
	ap.add_argument("--ui", type=Path, default=REPO / "source-material/import/ui", help="extract_ui.py's output (original-ui.json)")
	ap.add_argument("--builtin", type=Path, required=True, help="the sample's --export-placeholders directory (its ui/ files)")
	ap.add_argument("-o", "--out", type=Path, default=REPO / "source-material/import/assets", help="the asset directory to write ui/ into")
	ap.add_argument("--audio", type=Path, default=REPO / "source-material/import/audio", help="convert_audio.py's output (catalog.json, assets.json)")
	ap.add_argument("--scale", type=int, default=1, help="screen pixels per original pixel (1: 320x224 on a 16-pixel field cell)")
	ap.add_argument("--disasm", type=Path, help="the community disassembly (ps4disasm), for the enemies with no name window")
	ap.add_argument("--core", type=Path, default=REPO / "source-material/import/core", help="convert_battle.py's output (enemies.json)")
	args = ap.parse_args()

	spec = json.loads((args.ui / "original-ui.json").read_text())
	if spec.get("format") != "psiv-original-ui" or spec["logical_resolution"] != {"w": 320, "h": 224}:
		sys.exit("convert_ui: not an original-ui.json for the 320x224 screen")
	panels_path = args.out / "pictures" / "panel_values.json"
	panel_values = json.loads(panels_path.read_text()) if panels_path.exists() else {}
	b = Builder(spec, args.scale, panel_values, sound_values(args.audio))
	if args.disasm:
		b.no_wear_window = shop_no_wear_window(args.disasm, args.core)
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
		"menu_children": b.menu_children(),
		"menu_abilities": b.menu_abilities(),
		"menu_system": b.menu_system(),
		"extras": b.extras(),
		"menu_options": b.menu_options(),
		"save_slots": b.save_slots(),
		"shop": b.shop(),
		"save_prompt": b.save_prompt(),
		"find": b.find(),
		"pause": b.pause(),
		"travel": b.travel(),
		"quest_log": b.overlay("quests"),
		"text_log": b.overlay("log"),
		"name_entry": b.name_entry(),
		"menu_macros": b.menu_macros(),
		"menu_combos": b.menu_combos(),
		"menu_quests": b.menu_quests(),
		"menu_codex": b.menu_codex(),
		"menu_log": b.menu_log(),
		"options": b.options_screen(),
		"enhancements": b.options_screen(controls=False),
		"controls": b.controls(),
	}
	# The comic panels keep the built-in windows (every rectangle comes from the screen) inside a cell's margins.
	panels = json.loads((builtin / "panels.json").read_text())
	files["panels"] = {**panels, "params": {"margin": 8 * args.scale, "gutter": 8 * args.scale, "slide": 16 * args.scale}}
	front = b.battle()
	# RunEventBattle plays EventBattleMusicData's track for the event battle (Sound_StopAll first), whatever the
	# cutscene played; the field's track comes back after it.
	front["params"]["event_battle_music"] = "encounter"
	if args.disasm:
		front["params"]["unnamed_enemies"] = " ".join(unnamed_enemies(args.disasm, args.core))
	files["battle_front"] = front
	files["battle_side"] = json.loads(json.dumps(front))
	files["battle_front_vehicle"] = vehicle_battle(front, args.scale)
	files["battle_side_vehicle"] = vehicle_battle(front, args.scale)
	for layout in ("battle_front", "battle_side", "battle_front_vehicle", "battle_side_vehicle"):
		anchor_battle_windows(files[layout], args.scale)
	# The original's windows open over the field as it is: no screen dims it, and none shows the sample's notices.
	for data in files.values():
		if any(e.get("slot") == "backdrop" for w in data.get("windows", []) for e in w.get("elements", [])):
			data["params"] = {**data.get("params", {}), "backdrop_dim": 0}
	# A screen laid out on the original's 320x224 keeps those windows together, centered, in a larger frame (fill window);
	# a window with no rectangle of its own fills the whole frame. The field's, dialogue's and battles' windows anchor
	# to the frame's edges themselves.
	for name, data in files.items():
		if name in ("field", "dialogue", "panels") or name.startswith("battle") or "windows" not in data:
			continue
		data["design"] = {"w": 320 * args.scale, "h": 224 * args.scale}
		for w in data["windows"]:
			if all(w.get(key) is None for key in ("x", "y", "w", "h")):
				w["free"] = True
	out = args.out / "ui"
	out.mkdir(parents=True, exist_ok=True)
	for name, data in files.items():
		(out / f"{name}.json").write_text(json.dumps(data, indent="\t", ensure_ascii=False) + "\n")
	print(f"convert_ui: {len(files) - 1} screen files and styles.json in {out} at {320 * args.scale}x{224 * args.scale}, "
		f"{len(panel_values)} panel, {len(b.sound_values['cues'])} sound and {len(b.sound_values['music'])} music values")
	return 0


if __name__ == "__main__":
	raise SystemExit(main())
