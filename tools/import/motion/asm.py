"""The community disassembly and the USA ROM, as the motion decoders read them.

Labels, routine bodies, constants and data blobs come from `ps4.asm` and
`ps4.constants.asm`; a named data label's ROM address is found by looking its
assembled bytes up in the ROM (they are unique for every table used here), a
`loc_XXXXXX` label is its own address, a routine's address comes from
psivrecomp's `analysis/functions.json`.
"""
from __future__ import annotations

import json
import re
import struct
from functools import cached_property
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DISASM = Path.home() / "ps4-sega/psivrecomp/disasm/ps4disasm"
FUNCTIONS = Path.home() / "ps4-sega/psivrecomp/analysis/functions.json"
ROM = ROOT / "source-material/import/rom/psiv-usa.bin"

LABEL = re.compile(r"^([A-Za-z_]\w*):")


def num(text: str) -> int:
	text = text.strip()
	neg = text.startswith("-")
	text = text.lstrip("-#")
	v = int(text[1:], 16) if text.startswith("$") else int(text)
	return -v if neg else v


class Asm:
	def __init__(self, disasm: Path = DISASM, rom: Path = ROM):
		self.dir = Path(disasm)
		self.lines = (self.dir / "ps4.asm").read_text(errors="replace").splitlines()
		self.rom = Path(rom).read_bytes()

	# --- lookups -------------------------------------------------------
	@cached_property
	def labels(self) -> dict[str, int]:
		"""{label: line index} for every top-level label."""
		out = {}
		for i, line in enumerate(self.lines):
			m = LABEL.match(line)
			if m and m.group(1) not in out:
				out[m.group(1)] = i
		return out

	@cached_property
	def _consts(self) -> tuple[dict[str, int], dict[str, int]]:
		nums, ram = {}, {}
		text = (self.dir / "ps4.constants.asm").read_text(errors="replace")
		for line in text.splitlines():
			line = line.split(";", 1)[0]
			m = re.match(r"^(\w+)\s*=\s*(.+)$", line)
			if not m:
				continue
			name, val = m.group(1), m.group(2).strip()
			if mm := re.fullmatch(r"ramaddr\(\$([0-9A-Fa-f]+)\)", val):
				ram[name] = int(mm.group(1), 16) & 0xFFFF
			elif re.fullmatch(r"\$[0-9A-Fa-f]+|\d+", val):
				nums[name] = num(val)
		return nums, ram

	@cached_property
	def options(self) -> dict[str, int]:
		"""The build options of ps4.options.asm (revision 1 = English, bugfixes 0 = the cartridge)."""
		out = {}
		for line in (self.dir / "ps4.options.asm").read_text(errors="replace").splitlines():
			if m := re.match(r"^(\w+)\s*=\s*(\d+)", line):
				out[m.group(1)] = int(m.group(2))
		return out

	@property
	def constants(self) -> dict[str, int]:
		"""Flag ids, music ids, object ids and the other numeric constants."""
		return self._consts[0]

	@property
	def ram(self) -> dict[str, int]:
		"""RAM addresses (`ramaddr($FFFFxxxx)`), as the low word."""
		return self._consts[1]

	@cached_property
	def map_ids(self) -> dict[int, str]:
		"""{map id: MapID_ label} in FieldMapPtrs order."""
		out, n = {}, 0
		for line in (self.dir / "ps4.constants.asm").read_text(errors="replace").splitlines():
			if m := re.match(r"^(MapID_\w+)\s*=\s*id\(", line):
				out[n] = m.group(1)
				n += 1
		return out

	@cached_property
	def functions(self) -> dict[str, int]:
		if not FUNCTIONS.exists():
			return {}
		return {f["name"]: int(f["entry"].lstrip("$"), 16) for f in json.loads(FUNCTIONS.read_text())["functions"]}

	def body(self, label: str, stop=None) -> list[str]:
		"""The code lines of a routine, comments dropped, up to the next top-level label that is not a local
		`loc_` branch target inside it (`stop(label)` decides; default: a label that some jump table names)."""
		out = []
		for line in self.lines[self.labels[label] + 1:]:
			m = LABEL.match(line)
			if m and (stop(m.group(1)) if stop else not m.group(1).startswith("loc_")):
				break
			text = line.split(";", 1)[0].rstrip()
			if text.strip():
				out.append(text)
		return out

	def jump_table(self, label: str) -> list[str]:
		"""The `bra.w X` targets of a jump table, in order (the revision 1 side of `if revision=0`)."""
		out, skip = [], False
		for line in self.lines[self.labels[label] + 1:]:
			text = line.split(";", 1)[0].strip()
			if text.startswith("if revision=0"):
				skip = True
				continue
			if text == "else":
				skip = False
				continue
			if text == "endif":
				skip = False
				continue
			if not text:
				continue
			m = re.match(r"(?:bra\.w|jmp)\s+\(?(\w+)\)?", text)
			if not m:
				break
			if not skip:
				out.append(m.group(1))
		return out

	def blob(self, label: str) -> bytes:
		"""The bytes of the dc.b / dc.w / dc.l lines after a label, up to the next code line or label that is
		not an `_End` marker."""
		out = bytearray()
		started = False
		for line in self.lines[self.labels[label] + 1:]:
			m = LABEL.match(line)
			if m and not m.group(1).endswith("_End"):
				if started:
					break
				continue
			text = line.split(";", 1)[0].strip()
			if not text or text == "even":
				continue
			m = re.match(r"dc\.([bwl])\s+(.+)$", text)
			if not m:
				break
			started = True
			size = {"b": 1, "w": 2, "l": 4}[m.group(1)]
			for item in m.group(2).split(","):
				if not re.fullmatch(r"\s*-?(\$[0-9A-Fa-f]+|\d+)\s*", item):
					raise KeyError(f"{label}: {item.strip()} is not a number")
				out += (num(item) & ((1 << 8 * size) - 1)).to_bytes(size, "big")
		return bytes(out)

	def address(self, label: str) -> int:
		"""A label's ROM address."""
		if m := re.fullmatch(r"loc_([0-9A-Fa-f]+)", label):
			return int(m.group(1), 16)
		if label in self.functions:
			return self.functions[label]
		return self._data_address(label)

	@cached_property
	def _data_cache(self) -> dict:
		return {}

	def _data_address(self, label: str) -> int:
		if label in self._data_cache:
			return self._data_cache[label]
		data = self.blob(label)
		if len(data) < 4:
			raise KeyError(f"{label}: too short to find in the ROM")
		hits = [m.start() for m in re.finditer(re.escape(data), self.rom)]
		even = [h for h in hits if h % 2 == 0] if len(data) > 1 else hits
		if len(even) > 1:
			line = self.labels[label]
			lo, hi, lo_line = self._bounds(line)
			even = [h for h in even if lo < h < hi]
			if len(even) > 1:
				# identical tables in one stretch: the n-th copy in the source is the n-th in the ROM
				before = sum(1 for i in range(lo_line + 1, line) if (m := LABEL.match(self.lines[i]))
					and not m.group(1).endswith("_End") and self._blob_at(i) == data)
				even = even[before:before + 1]
		if len(even) != 1:
			raise KeyError(f"{label}: {len(even)} places in the ROM")
		self._data_cache[label] = even[0]
		return even[0]

	def _bounds(self, line: int) -> tuple[int, int]:
		"""The addresses of the nearest labels with a known address before and after a line."""
		def known(i):
			m = LABEL.match(self.lines[i])
			if not m:
				return None
			name = m.group(1)
			if mm := re.fullmatch(r"loc_([0-9A-Fa-f]+)", name):
				return int(mm.group(1), 16)
			return self.functions.get(name)
		lo, lo_line = next(((v, i) for i in range(line - 1, -1, -1) if (v := known(i)) is not None), (0, 0))
		hi = next((v for i in range(line + 1, len(self.lines)) if (v := known(i)) is not None), len(self.rom))
		return lo, hi, lo_line

	def _blob_at(self, i: int) -> bytes:
		m = LABEL.match(self.lines[i])
		try:
			return self.blob(m.group(1)) if self.labels.get(m.group(1)) == i else b""
		except (KeyError, ValueError):
			return b""

	# --- ROM -----------------------------------------------------------
	def u8(self, a: int) -> int:
		return self.rom[a]

	def u16(self, a: int) -> int:
		return struct.unpack_from(">H", self.rom, a)[0]

	def u32(self, a: int) -> int:
		return struct.unpack_from(">I", self.rom, a)[0]

	def label_line(self, label: str) -> int:
		"""1-based line of a label in ps4.asm (for citing)."""
		return self.labels[label] + 1
