"""The map update routines (`MapUpdateJmpTbl`, run every field frame for each byte of a map's update list)
as data.

Palette routines (every routine that writes `Palette_Table_Buffer`) are played frame by frame on the small
interpreter (`m68k.py`) for every setting of the flags they test, and each run is reduced to a track: the
palette slots written, the colours of each step, the frames per step and whether the steps follow the
global frame counter (`Main_Frame_Count`, so the phase is the same on every entry) or a counter the map
loader clears ($FFECF2/$FFECF3, so the cycle starts at entry). The other routines are read by pattern:
camera step scaling, per-line scroll, conveyor chunk cycling, tile art streaming and flag setters.
"""
from __future__ import annotations


import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import random
import re

import m68k
from asm import Asm, num

TABLE = "MapUpdateJmpTbl"
FRAMES = 512           # frames played per run; every cycle here repeats within 256
START = 0x1000         # Main_Frame_Count at the first played frame (a multiple of every period)


def palette_slot(addr: int) -> tuple[int, int]:
	o = (addr - 0xFB00) // 2
	return o // 16, o % 16


def md_color(word: int) -> str:
	"""A Mega Drive colour word ($0BGR, 3 bits each on even nibble values) as #RRGGBB at level x 36 (the
	capture harness's convention: 0, 36, ..., 252)."""
	r, g, b = (word >> 1) & 7, (word >> 5) & 7, (word >> 9) & 7
	return f"#{r * 36:02X}{g * 36:02X}{b * 36:02X}"


def play(a: Asm, label: str, flags: set, start: int, frames: int, ram: dict | None = None, seed: int = 0):
	"""Play a routine from map entry (the loader clears $FFECF2-$FFECF3): per frame the palette words it has
	left (written slots only, cumulative), and the flags it tested."""
	m = m68k.Machine(a, label, flags, random.Random(seed))
	for addr, (size, val) in (ram or {}).items():
		m.write(0xFF0000 | addr, size, val)
	m.writes = []
	state: dict[int, int] = {}
	out = []
	for t in range(frames):
		m.run(start + t)
		for addr, w in m.writes:
			state[addr] = w
		out.append(dict(state))
	return out, m.tested


def play_list(a: Asm, labels: list[str], flags: set, start: int, frames: int, ram: dict | None = None):
	"""Several routines in a map's update order, every frame: the palette words they leave together."""
	ms = [m68k.Machine(a, l, flags, random.Random(0)) for l in labels]
	for m in ms:
		for addr, (size, val) in (ram or {}).items():
			m.write(0xFF0000 | addr, size, val)
	state: dict[int, int] = {}
	out = []
	for t in range(frames):
		for m in ms:
			m.ram[0xFB00:0xFB80] = bytes(0x80) if not state else m.ram[0xFB00:0xFB80]
			for addr, w in state.items():
				m.ram[addr:addr + 2] = w.to_bytes(2, "big")
			m.run(start + t)
			for addr, w in m.writes:
				state[addr] = w
		out.append(dict(state))
	return out


def combined(a: Asm, labels: list[str], flags: set, ram: dict | None = None) -> dict | None:
	"""The track of a map's palette routines played together (for maps where they write the same slots)."""
	states = play_list(a, labels, flags, START, FRAMES, ram)
	later = play_list(a, labels, flags, START + 3, FRAMES, ram)
	clock = "global" if all(later[t] == states[t + 3] for t in range(100, FRAMES - 3)) else "entry"
	return reduce_track(states, START, clock)


def runs(seq: list) -> list[tuple[object, int]]:
	out = []
	for v in seq:
		if out and out[-1][0] == v:
			out[-1][1] += 1
		else:
			out.append([v, 1])
	return [(v, n) for v, n in out]


def reduce_track(states: list[dict], start: int, clock: str) -> dict | None:
	"""The cycle in a run: slots, steps (colour words per slot) with their lengths, or a fixed write.
	Global clock: the steps start where Main_Frame_Count is a multiple of the period. Entry clock: they start
	at the first write after entry (`first_step_frame` frames after entry, 0 = the entry frame)."""
	slots = sorted({k for s in states for k in s})
	if not slots:
		return None
	seq = [tuple(s.get(k) for k in slots) for s in states]
	tail = seq[64:]
	period = next((p for p in range(1, len(tail) // 2) if all(tail[i] == tail[i + p] for i in range(len(tail) - p))), None)
	desc = {"slots": [list(palette_slot(k)) for k in slots], "lines": sorted({palette_slot(k)[0] for k in slots})}
	if period is None:
		desc["kind"] = "irregular"
		return desc
	if period == 1:
		desc.update(kind="fixed", colors=[f"${w:04X}" for w in tail[0]])
		return desc
	if clock == "global":
		off = (-(start + 64)) % period
		cycle = [tail[(off + i) % period] for i in range(period)]
		first = None
	else:
		first = next(t for t, v in enumerate(seq) if None not in v)
		cycle = seq[first:first + period]
	r = runs(cycle)
	lengths = sorted({n for _, n in r})
	desc.update(kind="cycle", clock=clock, period_frames=period,
		step_frames=lengths[0] if len(lengths) == 1 else lengths,
		steps=[[f"${w:04X}" for w in v] for v, _ in r], step_lengths=[n for _, n in r])
	if first is not None:
		desc["first_step_frame"] = first
		desc["first_step_rule"] = "the first frame after entry with Main_Frame_Count % 8 == 0" if \
			all(((start + first + sum(n for _, n in r[:i])) % 8) == 0 for i in range(len(r))) else "frames after entry"
	return desc


def palette_routine(a: Asm, label: str, ram: dict | None = None) -> dict:
	_, tested = play(a, label, set(), START, FRAMES, ram)
	names = []
	for _, f in tested:
		if f not in names:
			names.append(f)
	variants = []
	for k in range(1 << len(names)):
		held = {f for i, f in enumerate(names) if k >> i & 1}
		states, more = play(a, label, held, START, FRAMES, ram)
		for _, f in more:
			if f not in names:
				names.append(f)
		# global clock: entering three frames later gives the same colours at the same absolute frames
		later, _ = play(a, label, held, START + 3, FRAMES, ram)
		clock = "global" if all(later[t] == states[t + 3] for t in range(100, FRAMES - 3)) else "entry"
		variants.append({"flags_set": sorted(held), "track": reduce_track(states, START, clock)})
	return {"flags_tested": names, "variants": variants}


def flash_random(a: Asm, label: str) -> dict:
	"""MapUpdate_RykCrystalsPal: a flash through the table's colours, one step on each frame where
	Main_Frame_Count % 4 == 0, then a wait of a random byte from UpdateRNGSeed2 (0 = 256) frames holding the
	first colour, written every frame of the wait."""
	code = m68k.Machine(a, label).code
	table = next(m.group(1) for line in code if (m := re.search(r"lea\s+\((\w+)\)\.l,\s*a2", line)))
	data = a.blob(table)
	steps = [int.from_bytes(data[i:i + 2], "big") for i in range(0, len(data), 2)]
	offs = sorted({int(m.group(1), 16) for line in code if (m := re.search(r"move\.w\s+\(a2\),\s*\$([0-9A-F]+)\(a1\)", line))})
	hold = next(m.group(1) for line in code if (m := re.search(r"move\.w\s+#\$([0-9A-F]+),\s*\(Palette_Table_Buffer", line)))
	return {"slots": [list(palette_slot(0xFB00 + o)) for o in offs], "kind": "flash", "clock": "entry",
		"steps": [[f"${w:04X}"] * len(offs) for w in steps], "step_rule": "a frame with Main_Frame_Count % 4 == 0",
		"hold_color": f"${int(hold, 16):04X}", "wait_frames": "random 1-256 (UpdateRNGSeed2 low byte, 0 = 256)",
		"lines": sorted({palette_slot(0xFB00 + o)[0] for o in offs})}


def table_labels(a: Asm, label: str) -> list[str]:
	code = m68k.Machine(a, label).code
	return [m.group(1) for line in code if (m := re.search(r"lea\s+\((\w+)\)\.l,\s*a[23]", line))]


# --- the routines that are not palette cycles ------------------------------------------------------------
def camera_scale(a: Asm, label: str) -> dict | None:
	code = m68k.Machine(a, label).code
	out = {}
	for i, line in enumerate(code):
		m = re.search(r"move\.l\s+\(Camera_([XY])_Step_Counter_(BG|FG)\)\.w,\s*d0", line)
		if m and i + 2 < len(code):
			sh = re.search(r"asr\.l\s+#(\d+),\s*d0", code[i + 1])
			op = code[i + 2].strip().split()[0]
			if sh:
				n = int(sh.group(1))
				factor = 1 - 2 ** -n if op == "sub.l" else 2 ** -n
				out[f"{m.group(2).lower()}_{m.group(1).lower()}"] = factor
	return out or None


def ops_after_sine(code: list[str]) -> list[str]:
	"""The operations on d0 between the sine lookup and the store, in order."""
	out, on = [], False
	for line in (l.strip() for l in code):
		if "loc_423B4" in line:
			on = True
			continue
		if on:
			if m := re.match(r"(lsr|asr)\.w\s+#(\d+),\s*d0$", line):
				out.append(f"{m.group(1)} {m.group(2)}" + (" (unsigned)" if m.group(1) == "lsr" else ""))
			elif re.match(r"ext\.w\s+d0$", line):
				out.append("ext.w (signed byte)")
			elif m := re.match(r"subi\.w\s+#(\$[0-9A-F]+),\s*d0$", line):
				out.append(f"- {num(m.group(1))}")
			elif line.startswith("move.w") and "(a0)+" in line:
				break
	return out


def wave_detail(code: list[str], layout: str) -> dict:
	"""A sine wave over lines or columns: loc_423B4 is a 256-entry sine (signed byte << 8)."""
	text = "\n".join(code)
	counter = re.search(r"addq\.b\s+#1,\s*\((\$[0-9A-F]+)\)\.w", text)
	step = re.findall(r"(?:addi|addq)\.w\s+#(\$?[0-9A-F]+),\s*d1", text)
	count = re.search(r"move\.w\s+#(\$[0-9A-F]+),\s*d7", text)
	return {"layout": layout, "phase_counter": counter.group(1) if counter else None,
		"phase_per_frame": "1/256 cycle", "phase_per_line": f"{num(step[0])}/256 cycle" if step else None,
		"entries": num(count.group(1)) + 1 if count else None,
		"value": "s = sine(phase), a signed byte in the high byte of a word; then " + ", ".join(ops_after_sine(code))}


def describe(a: Asm, index: int, label: str, maps: list | None = None) -> dict:
	code = m68k.Machine(a, label).code
	text = "\n".join(code)
	entry = {"index": index, "hex": f"${index:02X}", "label": label, "line": a.label_line(label)}
	if re.fullmatch(r"\s*moveq\s+#0,\s*d0\s*\n\s*rts\s*", text):
		entry["kind"] = "none"
		return entry
	if "Palette_Table_Buffer" in text or "Palette_Line_" in text:
		entry["kind"] = "palette_cycle"
		entry["tables"] = table_labels(a, label)
		if "UpdateRNGSeed2" in text:
			entry.update(flags_tested=[], variants=[{"flags_set": [], "track": flash_random(a, label)}])
		elif "Map_Palettes_Addr" in text:
			# the colours come from the map's own palette data: played once per map that lists the routine
			entry["source"] = "map palette data (Map_Palettes_Addr), rows from offset $60"
			entry["per_map"] = {}
			for mp in maps or []:
				if index in mp.get("map_updates", []) and mp.get("palette_ptr_at"):
					ram = {a.ram["Map_Palettes_Addr"]: ("l", int(mp["palette_ptr_at"][1:], 16))}
					entry["per_map"][mp["area"]] = palette_routine(a, label, ram)
		else:
			entry.update(palette_routine(a, label))
		return entry
	if "Camera_X_Pos_FG" in text and "QueueDMACommands" in text and "loc_423B4" in text:
		entry["kind"] = "line_wave"
		entry["detail"] = wave_detail(code, "per line: FG word = -camera x, BG word = the wave")
		return entry
	if "Camera_Y_Pos_BG" in text and "loc_423B4" in text:
		entry["kind"] = "column_wave"
		entry["detail"] = wave_detail(code, "per 16 px column: FG vertical scroll = the wave, BG = the BG camera y (VSRAM by DMA)")
		return entry
	if "ZioFortTunnels" in label:
		entry["kind"] = "scroll_bands"
		entry["detail"] = {"bg_step_scale": 0.25, "mode": "cell-row horizontal scroll (one entry per 8 lines)",
			"rows": [{"rows": [0, 31], "fg": "-camera x"}, {"rows": [0, 15], "bg": "-BG camera x"},
				{"rows": [16, 31], "bg": "-2 x BG camera x"}]}
		return entry
	scale = camera_scale(a, label)
	if scale:
		entry["kind"] = "scroll_rate"
		entry["camera_step_scale"] = scale
		return entry
	if "ConveyorBelts" in label:
		entry["kind"] = "conveyor"
		return entry
	if "QueueDMACommands" in text:
		entry["kind"] = "tile_stream"
		blocks = [m.group(1) for line in code if (m := re.search(r"move\.w\s+#((?:TempEveFlag|EventFlag)_\w+),\s*d0", line))]
		size = re.search(r"move\.l\s+#(\$[0-9A-F]+),\s*d1", text)
		vram = re.search(r"move\.w\s+#(\$[0-9A-F]+),\s*d1", text)
		words_ = re.search(r"move\.w\s+#(\$[0-9A-F]+),\s*d2", text)
		entry["detail"] = {"block_flags": blocks, "step_rule": "a frame with Main_Frame_Count % 8 == 0",
			"frames": "0, 1, 2, 2, 1, 0 ... (ping-pong over 3 art frames, $FFECF2 the frame, $FFECF3 the direction)",
			"source": f"RAM $FF0000 + frame x {size.group(1) if size else '?'} (art the loader decompressed to RAM)",
			"dma_vram_word": vram.group(1) if vram else None, "dma_words": words_.group(1) if words_ else None}
		return entry
	if "EventFlags_Set" in text:
		entry["kind"] = "flag_set"
		return entry
	if "Random_Battles_Flag" in text:
		entry["kind"] = "random_battles_by_position"
		return entry
	if "Saved_Sound_Index" in text:
		entry["kind"] = "music"
		return entry
	if "ChestFlags_Clear" in text:
		entry["kind"] = "chest_flag_clear"
		return entry
	entry["kind"] = "unknown"
	return entry


def decode(a: Asm, maps: list | None = None) -> list[dict]:
	names = a.jump_table(TABLE)
	m68k.setup(a, set(names) | set(a.jump_table("MapDataManagerJmpTbl")))
	out = []
	for i, label in enumerate(names):
		try:
			out.append(describe(a, i, label, maps))
		except m68k.Unsupported as e:
			out.append({"index": i, "hex": f"${i:02X}", "label": label, "kind": "unknown", "error": str(e)})
	return out


if __name__ == "__main__":
	import json
	import maps as mapmod
	A = Asm()
	for e in decode(A, mapmod.load(A)):
		print(json.dumps(e)[:600])
