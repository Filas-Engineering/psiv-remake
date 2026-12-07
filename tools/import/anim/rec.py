"""Recorder core: the capture harness's emulator plus VDP state and RAM write hooks.

`Rec` wraps `tools/import/capture/gpgx.Emu`. It reads the core's VDP memory
(VRAM, CRAM, VSRAM, registers, the sprite table) straight from the library's
exported arrays, and installs `hook.c` on the work RAM banks so that sound
requests are logged the frame the game writes them and chosen bytes can be
held at a value while the game writes them (the formation of the next battle).
"""
import ctypes as C
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / "capture"))
from gpgx import Emu  # noqa: E402

OUT = ROOT / "source-material/import/anim"
ROM = ROOT / "source-material/import/rom/psiv-usa.bin"
STATES = ROOT / "source-material/import/capture/states"
BUILD = OUT / "build"

SOUND_INDEX = 0x500A


def build_hook() -> Path:
	lib = BUILD / "hook.dylib"
	src = HERE / "hook.c"
	if not lib.exists() or lib.stat().st_mtime < src.stat().st_mtime:
		BUILD.mkdir(parents=True, exist_ok=True)
		# built beside its place and moved in, so that recorders started together do not load half a file
		tmp = BUILD / f"hook.{os.getpid()}.dylib"
		subprocess.run(["clang", "-O2", "-shared", "-o", str(tmp), str(src)], check=True)
		os.replace(tmp, lib)
	return lib


class Rec:
	def __init__(self, rom: Path = ROM):
		self.emu = Emu(rom, workdir=OUT / ".work")
		lib = self.emu.lib
		self.vram = np.frombuffer((C.c_uint8 * 0x10000).in_dll(lib, "vram"), dtype=np.uint8)
		self.cram = np.frombuffer((C.c_uint8 * 0x80).in_dll(lib, "cram"), dtype="<u2")
		self.vsram = np.frombuffer((C.c_uint8 * 0x80).in_dll(lib, "vsram"), dtype="<u2")
		self.reg = np.frombuffer((C.c_uint8 * 0x20).in_dll(lib, "reg"), dtype=np.uint8)
		p = lib.retro_get_memory_data(2)
		self._ram = np.frombuffer((C.c_uint8 * 0x10000).from_address(p), dtype=np.uint8)
		self.hook = C.CDLL(str(build_hook()))
		self.hook.hook_init(C.c_void_p(p))
		self.hook.hook_shown.restype = C.c_void_p
		# work RAM as it was at the end of the pass the next picture shows (hook.c)
		self._shown = np.frombuffer((C.c_uint8 * 0x10000).from_address(self.hook.hook_shown()), dtype=np.uint8)
		self._install(p)
		self._la = (C.c_uint32 * 8192)()
		self._lv = (C.c_uint32 * 8192)()
		self.hook.hook_watch(SOUND_INDEX, 1)
		self.rom = Path(rom).read_bytes()

	def _install(self, ram_ptr):
		# m68k.memory_map[256] is the CPU struct's first member: base, read8, read16, write8, write16
		m68k = C.addressof(C.c_uint8.in_dll(self.emu.lib, "m68k"))
		w8 = C.cast(self.hook.hook_w8, C.c_void_p).value
		w16 = C.cast(self.hook.hook_w16, C.c_void_p).value
		for bank in range(0xE0, 0x100):
			slot = (C.c_uint64 * 5).from_address(m68k + bank * 40)
			if slot[0] != ram_ptr:
				raise SystemExit(f"bank {bank:02X} is not work RAM: the core's memory map layout changed")
			slot[3], slot[4] = w8, w16

	# --- running -------------------------------------------------------
	def run(self, n=1, keys=""):
		self.emu.run(n, keys)

	def load(self, name_or_path):
		p = Path(name_or_path)
		if not p.exists():
			p = STATES / f"{name_or_path}.state"
		self.emu.load_state(p)
		self.drain()
		self.hook.hook_resync()

	def save(self, path):
		self.emu.save_state(path)

	def snap(self):
		"""The machine's state, in memory."""
		n = self.emu.lib.retro_serialize_size()
		buf = C.create_string_buffer(n)
		if not self.emu.lib.retro_serialize(buf, n):
			raise RuntimeError("serialize failed")
		return self.emu.frames, buf.raw

	def restore(self, snap):
		self.emu.frames = snap[0]
		buf = C.create_string_buffer(snap[1], len(snap[1]))
		if not self.emu.lib.retro_unserialize(buf, len(snap[1])):
			raise RuntimeError("unserialize failed")
		self.drain()
		self.hook.hook_resync()

	@property
	def frames(self):
		return self.emu.frames

	# --- RAM -----------------------------------------------------------
	def r8(self, a):
		return int(self._ram[(a & 0xFFFF) ^ 1])

	def r16(self, a):
		return self.r8(a) << 8 | self.r8(a + 1)

	def s16(self, a):
		v = self.r16(a)
		return v - 0x10000 if v & 0x8000 else v

	def r32(self, a):
		return self.r16(a) << 16 | self.r16(a + 2)

	def w8(self, a, v):
		self._ram[(a & 0xFFFF) ^ 1] = v & 0xFF

	def w16(self, a, v):
		self.w8(a, v >> 8)
		self.w8(a + 1, v)

	def w32(self, a, v):
		self.w16(a, v >> 16)
		self.w16(a + 2, v & 0xFFFF)

	def block(self, a, n) -> bytes:
		"""n bytes from an even address, in 68K order."""
		a &= 0xFFFF
		return self._ram[a:a + n].reshape(-1, 2)[:, ::-1].tobytes()

	# the same reads, of the state the next picture shows
	def sr8(self, a):
		return int(self._shown[(a & 0xFFFF) ^ 1])

	def sr16(self, a):
		return self.sr8(a) << 8 | self.sr8(a + 1)

	def ss16(self, a):
		v = self.sr16(a)
		return v - 0x10000 if v & 0x8000 else v

	def sblock(self, a, n) -> bytes:
		a &= 0xFFFF
		return self._shown[a:a + n].reshape(-1, 2)[:, ::-1].tobytes()

	def shown_writes(self):
		"""Watched writes of the passes that reached the screen since the last call: [(address, value)]."""
		n = self.hook.hook_drain_shown(self._la, self._lv, 8192)
		return [(self._la[i], self._lv[i]) for i in range(n)]

	def force(self, a, v):
		"""Hold a RAM byte at v whatever the game writes there (until `release`)."""
		self.hook.hook_force(a & 0xFFFF, 1, v & 0xFF)

	def release(self, a):
		self.hook.hook_force(a & 0xFFFF, 0, 0)

	def drain(self):
		"""Watched writes since the last call: [(address, value)]."""
		n = self.hook.hook_drain(self._la, self._lv, 8192)
		return [(self._la[i], self._lv[i]) for i in range(n)]

	# --- VDP -----------------------------------------------------------
	def vram_bytes(self) -> bytes:
		"""VRAM in VDP byte order (the core keeps it in host words)."""
		return self.vram.reshape(-1, 2)[:, ::-1].tobytes()

	def palette(self):
		"""64 colours as 0BGR nibbles-of-3-bits words (the game's own format, $0EEE white)."""
		out = []
		for v in self.cram[:64]:
			v = int(v)
			r, g, b = v & 7, (v >> 3) & 7, (v >> 6) & 7
			out.append(b << 9 | g << 5 | r << 1)
		return out

	def sat(self):
		"""The sprite table as the VDP walks it: [(x, y, w, h, tile, pal, pri, hflip, vflip)], screen pixels."""
		base = (int(self.reg[5]) & 0x7F) << 9
		v = self.vram
		rd = lambda a: int(v[(a ^ 1) & 0xFFFF])
		out, link, seen = [], 0, 0
		while seen < 80:
			a = base + link * 8
			y = (rd(a) << 8 | rd(a + 1)) & 0x3FF
			size, nxt = rd(a + 2), rd(a + 3) & 0x7F
			attr = rd(a + 4) << 8 | rd(a + 5)
			x = (rd(a + 6) << 8 | rd(a + 7)) & 0x1FF
			out.append((x - 128, y - 128, ((size >> 2) & 3) + 1, (size & 3) + 1, attr & 0x7FF, (attr >> 13) & 3,
				attr >> 15, (attr >> 11) & 1, (attr >> 12) & 1))
			seen += 1
			if nxt == 0:
				break
			link = nxt
		return out

	def scroll(self):
		"""(hscroll A, hscroll B, vscroll A, vscroll B) of the first line / column."""
		base = (int(self.reg[13]) & 0x3F) << 10
		v = self.vram
		rd = lambda a: int(v[(a ^ 1) & 0xFFFF])
		s = lambda x: x - 0x400 if x & 0x200 else x
		ha, hb = (rd(base) << 8 | rd(base + 1)) & 0x3FF, (rd(base + 2) << 8 | rd(base + 3)) & 0x3FF
		return s(ha), s(hb), int(self.vsram[0]) & 0x3FF, int(self.vsram[1]) & 0x3FF

	def frame(self):
		return self.emu.frame()
