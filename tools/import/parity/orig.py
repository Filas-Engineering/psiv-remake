"""Plays a parity scenario on the original (Genesis Plus GX) and writes what could be observed.

    ~/tools/venv/bin/python -I tools/import/parity/orig.py SCENARIO [--out DIR]

Every emulated frame is observed, whatever command is running: the capture harness's Emu is wrapped so each
`retro_run` is followed by a read of 68K RAM (and of the frame's pixels while a window or a battle is up).
Changes become events with the frame they happened on; `mark` writes a snapshot and a screenshot.

Written to OUT/SCENARIO/orig.json: {"fps", "events": [{"f", "k", "v"}], "marks": {name: snapshot},
"watches": {name: {...}}, "marks_order": [...]}. Event kinds: mode, map, snd, text, win, party, pos (the leader),
actor (any other object), stat, money, items, flag, battle, input, mark.
"""
import argparse
import json
import os
import re
import struct
import sys
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / "capture"))
sys.path.insert(0, str(HERE))
from gpgx import Emu  # noqa: E402
import capture  # noqa: E402
import nav  # noqa: E402
import psivram  # noqa: E402
import scenario  # noqa: E402
import screen  # noqa: E402

EXT, _ = scenario.extensions()
FPS = 59.9228
MODES = {0x00: "sega", 0x04: "title", 0x08: "load_map", 0x0C: "field", 0x10: "load_battle", 0x14: "battle"}
FACING = {0: "south", 4: "north", 8: "east", 0xC: "west"}
VEHICLE_INDEX = 0xF43C      # Vehicle_Index: 0 on foot, 1 Land Rover, 2 Ice Digger, 3 Hydrofoil
GAME_ROUTINE, ROUTINE_MENU = 0xEC20, 4      # Game_Mode_Routine, FieldRoutine_Menu's
WINDOWS_OPEN = 0xEC9A       # Windows_Opened_Num
CHARS = [n.lower() for n in psivram.NAMES]
OBJ, OBJ_SIZE, OBJ_COUNT = 0xC000, 0x40, 64
UNOBSERVED = {"text", "win", "snd", "input"}      # what an unobserved setup step does not record
FLAGS = (0xF100, 0x80)      # Event_Flags, Chest_Flags, Temp_Event_Flags, Town_Flags


def sound_names(constants: Path) -> dict[int, str]:
	out = {0xFB: "stop:music", 0xFC: "stop:sfx", 0xFD: "stop:spcsfx", 0xFE: "stop:all"}
	for kind, name, value in re.findall(r"^(MusicID|SFXID|SpcSFXID)_(\w+)\s*=\s*id\(\w+\)\s*;\s*\$([0-9A-Fa-f]+)", constants.read_text(errors="replace"), re.M):
		out[int(value, 16)] = {"MusicID": "music", "SFXID": "sfx", "SpcSFXID": "sfx"}[kind] + ":" + scenario.snake(name)
	return out


class Observed(Emu):
	"""An Emu that looks at the machine after every frame."""

	def start(self, maps: nav.Maps, sounds: dict[int, str], out: Path):
		self.maps, self.sounds, self.out = maps, sounds, out
		self.events, self.marks, self.pages, self.order = [], {}, [], []
		self.text_at, self.paged = 0, None
		self.last = {}
		self.pad = ""
		self.fb_crc = None
		self.watching = None
		self.frame0 = self.frames

	def set_pad(self, keys: str):
		super().set_pad(keys)
		self.pad = "".join(sorted(keys))

	def run(self, n: int = 1, keys: str | None = None):
		if keys is not None:
			self.set_pad(keys)
		for _ in range(n):
			self.lib.retro_run()
			self.frames += 1
			if hasattr(self, "events"):
				self.observe()

	# --- reading ---------------------------------------------------------
	def emit(self, kind, value):
		# a setup step played unobserved (ext_late.py's `unobserved`): what it shows and plays stands for the remake's
		# setup, which is not traced either; state changes are still recorded
		if getattr(self, "unobserved", False) and kind in UNOBSERVED:
			return
		# an effect played while a step of the measurement's own runs (ext_battle.py's walk into a random battle)
		if getattr(self, "unheard", False) and kind == "snd" and str(value).startswith("sfx:"):
			return
		self.events.append({"f": self.frames - self.frame0, "k": kind, "v": value})

	def changed(self, key, value):
		if self.last.get(key) != value:
			self.last[key] = value
			return True
		return False

	def area(self, m) -> str:
		index = struct.unpack_from(">H", m, psivram.FIELD_MAP)[0]
		return self.maps.ids[index] if index < len(self.maps.ids) else f"map_{index:02x}"

	def shown_area(self, m, mode) -> str:
		"""The area on screen: a Telepipe or an Escapipe picked on the field menu writes Field_Map_Index while the menu's
		windows are still open; the trip starts once they close (DestroyAllWindows, then MenuExit_Teleport)."""
		routine, = struct.unpack_from(">H", m, GAME_ROUTINE)
		if mode == 0x0C and routine == ROUTINE_MENU and m[WINDOWS_OPEN] and self.last.get("map"):
			return self.last["map"]
		return self.area(m)

	def objects(self, m):
		out = {}
		for i in range(OBJ_COUNT):
			b = OBJ + OBJ_SIZE * i
			oid, = struct.unpack_from(">H", m, b)
			if oid:
				face, = struct.unpack_from(">H", m, b + 6)
				x, y = struct.unpack_from(">H", m, b + 0x30)[0], struct.unpack_from(">H", m, b + 0x34)[0]
				out[i] = (oid, x, y, FACING.get(face, f"{face:X}"))
		return out

	def party(self, m):
		return [CHARS[c] for c in m[psivram.PARTY_SLOTS:psivram.PARTY_SLOTS + 5] if c < len(CHARS)]

	def stats(self, m):
		out = {}
		for c in m[psivram.PARTY_SLOTS:psivram.PARTY_SLOTS + 5]:
			if c < len(CHARS):
				b = psivram.CHAR_STATS + 0x80 * c
				lv, = struct.unpack_from(">H", m, b + psivram.LEVEL)
				exp, = struct.unpack_from(">I", m, b + psivram.EXP)
				hp, mhp, tp, mtp = struct.unpack_from(">4H", m, b + psivram.CURR_HP)
				out[CHARS[c]] = {"level": lv, "exp": exp, "hp": hp, "max_hp": mhp, "tp": tp, "max_tp": mtp}
		return out

	def read_screen(self):
		rgb = screen.normalize(self.frame(), "orig")
		m = self.ram()
		mode, vehicle = struct.unpack_from(">H", m, psivram.GAME_MODE)[0], struct.unpack_from(">H", m, VEHICLE_INDEX)[0]
		return screen.text_lines(rgb), screen.windows(rgb, vehicle=mode == 0x14 and vehicle != 0)

	def observe(self):
		m = self.ram()
		mode, = struct.unpack_from(">H", m, psivram.GAME_MODE)
		mode_name = MODES.get(mode, f"{mode:02X}")
		if self.changed("mode", mode_name):
			self.emit("mode", mode_name)
		area = self.shown_area(m, mode)
		if mode in (0x0C, 0x10, 0x14) and self.changed("map", area):
			self.emit("map", area)
		# Sound_Index holds a command for the frame it is written on; the driver clears it at the next vertical blank
		snd = m[0x500A]
		if snd and snd != self.last.get("snd"):
			self.emit("snd", self.sounds.get(snd, f"sound:{snd:02X}"))
		self.last["snd"] = snd
		if self.changed("pad", self.pad):
			self.emit("input", self.pad)
		party = self.party(m)
		if self.changed("party", party):
			self.emit("party", party)
		if mode in (0x0C, 0x14):
			st = self.stats(m)
			if self.changed("stat", st):
				self.emit("stat", st)
			money, = struct.unpack_from(">I", m, psivram.MONEY)
			if self.changed("money", money):
				self.emit("money", money)
			items = [i for i in m[0xF410:0xF410 + 40] if i]
			if self.changed("items", items):
				self.emit("items", [f"{i:02X}" for i in items])
			flags = m[FLAGS[0]:FLAGS[0] + FLAGS[1]]
			old = self.last.get("flags")
			if old is not None and old != flags:
				for i, (a, b) in enumerate(zip(old, flags)):
					for bit in range(8):
						if (a ^ b) >> (7 - bit) & 1:
							self.emit("flag", f"{'set' if b >> (7 - bit) & 1 else 'clear'} {['event', 'chest', 'temp', 'town'][i // 0x20]}:{(i % 0x20) * 8 + bit:02X}")
			self.last["flags"] = flags
		if mode == 0x0C:
			objs = self.objects(m)
			for slot, (oid, x, y, face) in objs.items():
				if self.changed(("obj", slot), (oid, x, y, face)):
					if slot == 0:
						self.emit("pos", [x, y, face])
					else:
						self.emit("actor", [slot, f"{oid:04X}", x, y, face])
			for key in [k for k in self.last if isinstance(k, tuple) and k[0] == "obj" and k[1] not in objs and self.last[k] is not None]:
				self.last[key] = None
				self.emit("actor", [key[1], None, 0, 0, ""])
		elif mode == 0x14:
			hp = psivram.hp_snapshot(self)
			old = self.last.get("battle_hp")
			if old is not None and old != hp and old[1] != [0, 0, 0, 0]:
				dmg = [psivram.s16(struct.unpack_from(">H", m, psivram.HEAL_DAMAGE + 2 * i)[0]) for i in range(10)]
				change = {}
				for c, v in hp[0].items():
					if old[0].get(c, v) != v:
						change[CHARS[c]] = v - old[0][c]
				for i, (a, b) in enumerate(zip(old[1], hp[1])):
					if a != b:
						change[f"enemy{i}"] = b - a
				self.emit("battle", {"actor": struct.unpack_from(">H", m, psivram.ACTOR)[0],
					"target": psivram.s16(struct.unpack_from(">H", m, psivram.TARGET)[0]), "change": change, "damage": dmg,
					"hits": [m[psivram.HIT_FLAGS + i] for i in range(10)]})
			self.last["battle_hp"] = hp
		# pixels: only while something that shows text can be up, and only when the frame changed
		win_open = m[0xEC9A] > 0 or struct.unpack_from(">H", m, psivram.WIN_PLANE_END)[0] > 0x6040
		# (a story picture's text has no window, so every fourth frame is read whatever is up)
		if (win_open or mode != 0x0C or self.last.get("text") or self.frames % 4 == 0) and self._fb is not None:
			crc = zlib.crc32(self._fb.tobytes())
			if crc != self.fb_crc:
				self.fb_crc = crc
				lines, wins = self.read_screen()
				if self.changed("text", lines):
					self.emit("text", lines)
					self.text_at = self.frames
				if self.changed("win", wins):
					self.emit("win", wins)
		# a page: text that has stood for 8 frames; each new one gets a screenshot
		lines = self.last.get("text")
		if lines and self.frames - self.text_at == 8 and lines != self.paged and mode == 0x0C and not getattr(self, "unobserved", False):
			self.paged = lines
			shot = f"shots/pages/orig_{len(self.pages):03d}.png"
			self.screenshot(self.out / shot, 1)
			self.pages.append({"frame": self.frames - self.frame0, "lines": lines, "windows": self.last.get("win") or [], "shot": shot,
				"area": self.last.get("map")})

	# --- snapshots -----------------------------------------------------------
	def snapshot(self):
		m = self.ram()
		mode, = struct.unpack_from(">H", m, psivram.GAME_MODE)
		objs = self.objects(m) if mode == 0x0C else {}
		party = self.party(m)
		lines, wins = self.read_screen()
		snap = {"frame": self.frames - self.frame0, "mode": MODES.get(mode, f"{mode:02X}"),
			"area": self.shown_area(m, mode) if mode in (0x0C, 0x10, 0x14) else None, "party": party, "stats": self.stats(m),
			"money": struct.unpack_from(">I", m, psivram.MONEY)[0], "items": [f"{i:02X}" for i in m[0xF410:0xF410 + 40] if i],
			"text": lines, "windows": wins, "windows_open": m[0xEC9A], "camera": list(psivram.camera(self))}
		if 0 in objs:
			_, x, y, face = objs[0]
			snap["leader"] = {"px": [x, y], "cell": [x // 16, y // 16 + 1], "facing": face}
			snap["followers"] = [{"name": party[i] if i < len(party) else f"slot{i}", "px": [objs[i][1], objs[i][2]], "facing": objs[i][3]}
				for i in range(1, 5) if i in objs]
			snap["npcs"] = [{"slot": i, "kind": f"{o[0]:04X}", "px": [o[1], o[2]], "cell": [o[1] // 16, o[2] // 16 + 1], "facing": o[3]}
				for i, o in objs.items() if i >= 5]
		snap["music"] = self.last.get("music")
		return snap


class Runner(capture.Runner):
	"""The capture harness's commands plus the parity ones."""

	def do(self, words):
		e, op, a = self.emu, words[0], words[1:]
		if op == "mark":
			snap = e.snapshot()
			snap["shot"] = f"shots/{a[0]}.orig.png"
			e.screenshot(e.out / snap["shot"], 1)
			e.marks[a[0]] = snap
			e.order.append(a[0])
			e.emit("mark", a[0])
			print(f"  mark {a[0]} @ {snap['frame']}: {snap['mode']} {snap['area']} leader {snap.get('leader', {}).get('cell')} party {snap['party']} text {snap['text']}")
		elif op == "watch":
			# N frames with no input (or holding KEYS), every object's position kept by the events
			e.emit("watch", [a[0], "start"])
			e.run(int(a[1]), a[2] if len(a) > 2 else "")
			e.set_pad("")
			e.emit("watch", [a[0], "end"])
		elif op == "untilmap":
			# until the field shows another area than now, tapping C through text on the way
			area, t, limit = e.last.get("map"), 0, int(a[0]) if a else 12000
			while t < limit and e.last.get("map") == area:
				if psivram.text_open(e):
					e.tap("C", 4, 16)
					t += 20
				else:
					e.run(1, "")
					t += 1
		elif op == "note":
			e.emit("note", " ".join(a))
		elif op == "setup":
			# setup ADDR VALUE [VALUE ...] [# why]: bytes written to 68K RAM to stand in for play that was not captured
			self.setup(int(a[0], 16), [int(v, 16) for v in a[1:]], "scenario")
		elif op in EXT:
			EXT[op](self, a)
		else:
			super().do(words)

	def setup(self, addr: int, values: list[int], why: str):
		"""A logged RAM write (the style of tools/import/verify/battlelog.py): the only way a scenario changes the original."""
		for i, v in enumerate(values):
			self.emu.w8(addr + i, v)
		self.emu.emit("setup", {"addr": f"{addr:04X}", "bytes": [f"{v:02X}" for v in values], "why": why})
		print(f"  setup ${addr:04X} <- {' '.join(f'{v:02X}' for v in values)} ({why})")


def play(name: str, out: Path, rom: Path, disasm: Path, areas: Path):
	sc = scenario.load(name)
	out = out / sc.name
	out.mkdir(parents=True, exist_ok=True)
	devnull = os.open(os.devnull, os.O_WRONLY)
	saved = os.dup(2)
	os.dup2(devnull, 2)       # the core lists every BIOS it did not find
	try:
		emu = Observed(rom, workdir=out / ".work")
	finally:
		os.dup2(saved, 2)
	# a map this tree's conversion lacks (made reachable since) is walked on the played build's grid (gate.py's snapshot)
	maps = nav.Maps(areas, disasm / "ps4.constants.asm", out.parent.parent / "snap/data/game_full/areas")
	if sc.resume:
		emu.load_state(ROOT / "source-material/import/capture/states" / f"{sc.resume}.state")
	emu.start(maps, sound_names(disasm / "ps4.constants.asm"), out)
	run = Runner(emu, out, 1, maps)
	for step in sc.steps:
		if step.side in ("both", "orig"):
			emu.emit("step", step.index)
			run.do(step.words)
	# the music that plays is the last music command seen; give each mark the one current at its frame
	music, at = "?" if sc.resume else None, {}      # a run from a state has heard nothing yet
	for ev in emu.events:
		if ev["k"] == "snd" and ev["v"].startswith("music:"):
			music = ev["v"][6:]
		elif ev["k"] == "snd" and ev["v"] in ("stop:music", "stop:all"):
			music = None
		elif ev["k"] == "mark":
			at[ev["v"]] = music
	for k, v in at.items():
		emu.marks[k]["music"] = v
	result = {"side": "orig", "scenario": sc.name, "fps": FPS, "frames": emu.frames - emu.frame0, "events": emu.events,
		"marks": emu.marks, "marks_order": emu.order, "pages": emu.pages}
	(out / "orig.json").write_text(json.dumps(result))
	print(f"{sc.name}: {result['frames']} frames, {len(emu.events)} events, {len(emu.marks)} marks -> {out / 'orig.json'}")
	return result


def main():
	ap = argparse.ArgumentParser()
	ap.add_argument("scenario")
	ap.add_argument("--out", default=str(ROOT / "source-material/import/parity/runs"))
	ap.add_argument("--rom", default=str(ROOT / "source-material/import/rom/psiv-usa.bin"))
	ap.add_argument("--disasm", default=str(Path.home() / "ps4-sega/psivrecomp/disasm/ps4disasm"))
	ap.add_argument("--areas", default=str(ROOT / "source-material/import/game_full/areas"))
	args = ap.parse_args()
	play(args.scenario, Path(args.out), Path(args.rom), Path(args.disasm), Path(args.areas))


if __name__ == "__main__":
	main()
