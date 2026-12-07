"""Headless Genesis Plus GX (libretro) driver for reference captures.

Loads the libretro core with ctypes, runs the cartridge frame by frame with
scripted pad input, and exposes the frame buffer, 68K work RAM, battery RAM
and save states. No window, no audio device: audio samples are kept only
when asked for (`Emu.audio`).

Colours: the core renders RGB565 from 4-bit channels (normal colours use the
even levels 0..14, shadow and highlight the odd ones). `frame()` converts
each channel as level4 * 18, so a normal Mega Drive level L comes out as
L * 36, the convention of tools/import/extract_ui.py.

68K RAM: the core keeps work RAM in host word order (bytes of each 16-bit
word swapped on little-endian hosts), so `r8(a)` reads index a ^ 1.
"""
import ctypes as C
import os
import struct
import wave
from pathlib import Path

import numpy as np

DEFAULT_CORE = Path.home() / "tools" / "lib" / "genesis_plus_gx_libretro.dylib"

# libretro joypad ids; the core maps Y -> A, B -> B, A -> C
_ID = {"B": 0, "Y": 1, "SELECT": 2, "START": 3, "UP": 4, "DOWN": 5, "LEFT": 6, "RIGHT": 7, "A": 8}
# movie letters (psivrecomp's movie format): U D L R A B C S
PAD = {"U": "UP", "D": "DOWN", "L": "LEFT", "R": "RIGHT", "A": "Y", "B": "B", "C": "A", "S": "START"}

RETRO_MEMORY_SAVE_RAM = 0
RETRO_MEMORY_SYSTEM_RAM = 2
RETRO_DEVICE_ID_JOYPAD_MASK = 256


class GameInfo(C.Structure):
	_fields_ = [("path", C.c_char_p), ("data", C.c_void_p), ("size", C.c_size_t), ("meta", C.c_char_p)]


class Geometry(C.Structure):
	_fields_ = [("base_width", C.c_uint), ("base_height", C.c_uint), ("max_width", C.c_uint),
		("max_height", C.c_uint), ("aspect_ratio", C.c_float)]


class Timing(C.Structure):
	_fields_ = [("fps", C.c_double), ("sample_rate", C.c_double)]


class AVInfo(C.Structure):
	_fields_ = [("geometry", Geometry), ("timing", Timing)]


class Variable(C.Structure):
	_fields_ = [("key", C.c_char_p), ("value", C.c_char_p)]


ENV_CB = C.CFUNCTYPE(C.c_bool, C.c_uint, C.c_void_p)
VIDEO_CB = C.CFUNCTYPE(None, C.c_void_p, C.c_uint, C.c_uint, C.c_size_t)
AUDIO_CB = C.CFUNCTYPE(None, C.c_int16, C.c_int16)
AUDIO_BATCH_CB = C.CFUNCTYPE(C.c_size_t, C.POINTER(C.c_int16), C.c_size_t)
POLL_CB = C.CFUNCTYPE(None)
INPUT_CB = C.CFUNCTYPE(C.c_int16, C.c_uint, C.c_uint, C.c_uint, C.c_uint)


class Emu:
	def __init__(self, rom: Path, core: Path = DEFAULT_CORE, workdir: Path | None = None, options: dict | None = None):
		# the core is a process-wide singleton: one Emu per process
		self.lib = C.CDLL(str(core))
		self.workdir = Path(workdir or Path(rom).parent / ".gpgx")
		self.workdir.mkdir(parents=True, exist_ok=True)
		self._dir = str(self.workdir).encode()
		self.options = {k: v.encode() for k, v in (options or {}).items()}
		self.buttons = 0
		self.frames = 0
		self._fb = None
		self._fbsize = (320, 224)
		self.audio = None  # set to a list to collect int16 stereo bytes
		self._cbs = [ENV_CB(self._env), VIDEO_CB(self._video), AUDIO_CB(lambda l, r: None),
			AUDIO_BATCH_CB(self._audio_batch), POLL_CB(lambda: None), INPUT_CB(self._input)]
		L = self.lib
		L.retro_set_environment(self._cbs[0])
		L.retro_set_video_refresh(self._cbs[1])
		L.retro_set_audio_sample(self._cbs[2])
		L.retro_set_audio_sample_batch(self._cbs[3])
		L.retro_set_input_poll(self._cbs[4])
		L.retro_set_input_state(self._cbs[5])
		L.retro_init()
		data = Path(rom).read_bytes()
		self._rom = C.create_string_buffer(data, len(data))
		info = GameInfo(str(rom).encode(), C.cast(self._rom, C.c_void_p), len(data), None)
		L.retro_load_game.restype = C.c_bool
		if not L.retro_load_game(C.byref(info)):
			raise SystemExit("core refused the ROM")
		av = AVInfo()
		L.retro_get_system_av_info(C.byref(av))
		self.fps, self.sample_rate = av.timing.fps, av.timing.sample_rate
		L.retro_get_memory_data.restype = C.c_void_p
		L.retro_get_memory_size.restype = C.c_size_t
		L.retro_serialize_size.restype = C.c_size_t
		L.retro_serialize.restype = C.c_bool
		L.retro_unserialize.restype = C.c_bool

	def _env(self, cmd, data):
		if cmd == 10:  # SET_PIXEL_FORMAT
			return C.cast(data, C.POINTER(C.c_uint))[0] == 2  # RGB565 only
		if cmd in (9, 31):  # GET_SYSTEM_DIRECTORY, GET_SAVE_DIRECTORY
			C.cast(data, C.POINTER(C.c_char_p))[0] = self._dir
			return True
		if cmd == 3:  # GET_CAN_DUPE
			C.cast(data, C.POINTER(C.c_bool))[0] = True
			return True
		if cmd == 15:  # GET_VARIABLE
			var = C.cast(data, C.POINTER(Variable))[0]
			key = var.key.decode() if var.key else ""
			if key in self.options:
				C.cast(data, C.POINTER(Variable))[0].value = self.options[key]
				return True
			return False
		if cmd == 17:  # GET_VARIABLE_UPDATE
			C.cast(data, C.POINTER(C.c_bool))[0] = False
			return True
		return False

	def _video(self, data, w, h, pitch):
		if data:
			raw = C.string_at(data, pitch * h)
			self._fb = np.frombuffer(raw, dtype="<u2").reshape(h, pitch // 2)[:, :w]
			self._fbsize = (w, h)

	def _audio_batch(self, data, frames):
		if self.audio is not None:
			self.audio.append(C.string_at(data, frames * 4))
		return frames

	def _input(self, port, device, index, id_):
		if port != 0 or device != 1:
			return 0
		if id_ == RETRO_DEVICE_ID_JOYPAD_MASK:
			return self.buttons
		return (self.buttons >> id_) & 1

	# --- control -------------------------------------------------------
	def set_pad(self, keys: str):
		"""keys in movie letters, e.g. "UC"; "" releases everything."""
		self.buttons = 0
		for k in keys:
			self.buttons |= 1 << _ID[PAD[k]]

	def run(self, n: int = 1, keys: str | None = None):
		if keys is not None:
			self.set_pad(keys)
		for _ in range(n):
			self.lib.retro_run()
			self.frames += 1

	def tap(self, keys: str, hold: int = 4, after: int = 8):
		self.run(hold, keys)
		self.run(after, "")

	# --- memory --------------------------------------------------------
	def _ram(self):
		p = self.lib.retro_get_memory_data(RETRO_MEMORY_SYSTEM_RAM)
		return (C.c_uint8 * 0x10000).from_address(p)

	def r8(self, addr: int) -> int:
		return self._ram()[(addr & 0xFFFF) ^ 1]

	def r16(self, addr: int) -> int:
		return self.r8(addr) << 8 | self.r8(addr + 1)

	def r32(self, addr: int) -> int:
		return self.r16(addr) << 16 | self.r16(addr + 2)

	def w8(self, addr: int, val: int):
		self._ram()[(addr & 0xFFFF) ^ 1] = val & 0xFF

	def w16(self, addr: int, val: int):
		self.w8(addr, val >> 8)
		self.w8(addr + 1, val)

	def ram(self) -> bytes:
		"""68K RAM $FF0000-$FFFFFF in 68K byte order."""
		raw = bytearray(bytes(self._ram()))
		raw[0::2], raw[1::2] = raw[1::2], raw[0::2]
		return bytes(raw)

	def sram(self) -> bytes:
		p = self.lib.retro_get_memory_data(RETRO_MEMORY_SAVE_RAM)
		n = self.lib.retro_get_memory_size(RETRO_MEMORY_SAVE_RAM)
		return C.string_at(p, n) if p and n else b""

	def set_sram(self, data: bytes):
		p = self.lib.retro_get_memory_data(RETRO_MEMORY_SAVE_RAM)
		n = self.lib.retro_get_memory_size(RETRO_MEMORY_SAVE_RAM)
		C.memmove(p, data, min(n, len(data)))

	# --- states --------------------------------------------------------
	def save_state(self, path: Path):
		n = self.lib.retro_serialize_size()
		buf = C.create_string_buffer(n)
		if not self.lib.retro_serialize(buf, n):
			raise RuntimeError("serialize failed")
		Path(path).parent.mkdir(parents=True, exist_ok=True)
		fb = np.ascontiguousarray(self._fb, dtype="<u2").tobytes() if self._fb is not None else b""
		w, h = self._fbsize
		Path(path).write_bytes(struct.pack("<QIII", self.frames, w, h, len(fb)) + fb + buf.raw)

	def load_state(self, path: Path):
		raw = Path(path).read_bytes()
		self.frames, w, h, n = struct.unpack_from("<QIII", raw)
		if n:
			self._fb = np.frombuffer(raw[20:20 + n], dtype="<u2").reshape(h, w)
			self._fbsize = (w, h)
		body = raw[20 + n:]
		buf = C.create_string_buffer(body, len(body))
		if not self.lib.retro_unserialize(buf, len(body)):
			raise RuntimeError("unserialize failed")

	# --- video ---------------------------------------------------------
	def frame(self) -> np.ndarray:
		"""Last frame as uint8 RGB, height x width x 3."""
		px = self._fb.astype(np.uint16)
		r4, g4, b4 = px >> 12, (px >> 7) & 15, (px >> 1) & 15
		rgb = np.stack([r4, g4, b4], axis=-1) * 18
		return np.minimum(rgb, 255).astype(np.uint8)

	def screenshot(self, path: Path, scale: int = 1):
		from PIL import Image
		im = Image.fromarray(self.frame(), "RGB")
		Path(path).parent.mkdir(parents=True, exist_ok=True)
		im.save(path)
		if scale > 1:
			p = Path(path)
			im.resize((im.width * scale, im.height * scale), Image.NEAREST).save(p.with_name(f"{p.stem}@{scale}x{p.suffix}"))

	def write_wav(self, path: Path):
		with wave.open(str(path), "wb") as w:
			w.setnchannels(2)
			w.setsampwidth(2)
			w.setframerate(int(round(self.sample_rate)))
			w.writeframes(b"".join(self.audio or []))
