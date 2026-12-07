"""A small 68000 interpreter for the field routines the motion decoders play.

It runs a routine's source from `ps4.asm` against a RAM image and the ROM: the
map update routines once per field frame, the map data manager routines once
at map load. Calls into other routines run their source too, except the ones
with effects outside RAM or answers from outside (`STUBS`): the event, chest
and temporary flag tests are answered from a set of held flags, flag writes,
decompression into RAM, DMA and plane refreshes are logged. Every RAM write
is logged (`Machine.log`) so a caller can say what a routine changed. Anything
it does not know (an instruction, an operand form, a write to the VDP ports)
raises `Unsupported`.
"""
from __future__ import annotations

import random
import re

from asm import Asm, num

MASK = {"b": 0xFF, "w": 0xFFFF, "l": 0xFFFFFFFF}
SIGN = {"b": 0x80, "w": 0x8000, "l": 0x80000000}
SIZES = {"b": 1, "w": 2, "l": 4}
FLAG_RAM = {"event": 0xF100, "chest": 0xF120, "temp": 0xF140}
FLAG_TESTS = {"EventFlags_Test": "event", "TempEveFlags_Test": "temp", "ChestFlags_Test": "chest"}
FLAG_WRITES = {f"{p}_{op}": (k, op) for p, k in (("EventFlags", "event"), ("TempEveFlags", "temp"), ("ChestFlags", "chest"))
	for op in ("Set", "Clear", "Toggle")}
# Routines with effects outside RAM: logged, not run.
EXTERNAL = {"KosDecomp", "NemDecomp", "NemDecomp_ToRAM", "QueueDMACommands", "RefreshPlaneFG", "RefreshPlaneBG",
	"DMAPlane_A_VInt", "DMAPlane_B_VInt", "DMAPlanes_VInt", "LoadVRAMAddressFromTileNumber", "LoadVRAMAddress",
	"VInt_Prepare", "SetupChunksFG", "SetupChunksBG", "DrawChunksFG", "DrawChunksBG", "Map_LoadChunks",
	"ChunkTilesToBuffer", "loc_545CA", "MapTrans_CheckHoles", "CalcPartyNumber"}

REAL_STARTS: set = set()
FLAG_NAMES: dict = {}


class Unsupported(Exception):
	pass


def assemble_conditionals(code: list[str], options: dict) -> list[str]:
	"""Keep the lines `if NAME=V` / `elseif` / `else` / `endif` select under the build's options."""
	out, stack, keep = [], [], True
	for line in code:
		t = line.strip()
		if m := re.fullmatch(r"(if|elseif)\s+(\w+)\s*=\s*(\w+)", t):
			hit = options.get(m.group(2)) == int(m.group(3))
			if m.group(1) == "if":
				stack.append([keep, hit])
				keep = keep and hit
			else:
				parent, taken = stack[-1]
				keep = parent and not taken and hit
				stack[-1][1] = taken or hit
			continue
		if t in ("else", "endif") and not stack:      # the routine starts inside an if: its own side is kept
			continue
		if t == "else":
			parent, taken = stack[-1]
			keep = parent and not taken
			stack[-1][1] = True
			continue
		if t == "endif":
			keep = stack.pop()[0]
			continue
		if keep:
			out.append(line)
	return out


def split_args(args: str) -> list[str]:
	out, depth, cur = [], 0, ""
	for ch in args:
		if ch == "(":
			depth += 1
		elif ch == ")":
			depth -= 1
		if ch == "," and depth == 0:
			out.append(cur.strip())
			cur = ""
		else:
			cur += ch
	if cur.strip():
		out.append(cur.strip())
	return out


def reglist(text: str) -> list[tuple[str, int]]:
	out = []
	for part in text.split("/"):
		if "-" in part:
			a, b = part.split("-")
			out += [(a[0], i) for i in range(int(a[1]), int(b[1]) + 1)]
		else:
			out.append((part[0], int(part[1]) if part != "sp" else 7))
	return out


class Body:
	"""A label's code lines and its local branch targets."""
	def __init__(self, a: Asm, label: str):
		self.label = label
		stop = lambda l: l != label and (l in REAL_STARTS or l.startswith("FieldControls_"))
		self.code = assemble_conditionals(a.body(label, stop=stop), a.options)
		self.targets = {}
		for i, line in enumerate(self.code):
			if not line.startswith(("\t", " ")):
				self.targets.setdefault(line.strip().rstrip(":"), i)


class Machine:
	def __init__(self, a: Asm, label: str, flags: set | None = None, rng: random.Random | None = None):
		self.asm = a
		self.label = label
		self.bodies: dict[str, Body] = {}
		self.code = self.body(label).code
		self.flags = set(flags or ())
		self.tested: list[tuple[str, str]] = []
		self.ram = bytearray(0x10000)
		self.d = [0] * 8
		self.a = [0] * 8
		self.z = self.c = self.n = False
		self.rng = rng or random.Random(0)
		self.writes: list[tuple[int, int]] = []       # palette buffer words written in the last run
		self.log: list[tuple[int, str, int]] = []     # every RAM write: (address, size, value)
		self.calls: list[tuple] = []                  # external calls and flag writes, with their arguments

	def body(self, label: str) -> Body:
		if label not in self.bodies:
			if label not in self.asm.labels:
				raise Unsupported(f"{self.label}: no label {label}")
			self.bodies[label] = Body(self.asm, label)
		return self.bodies[label]

	# --- memory --------------------------------------------------------
	@staticmethod
	def is_ram(addr: int) -> bool:
		return addr >= 0xFF0000

	def read(self, addr: int, size: str) -> int:
		n = SIZES[size]
		if self.is_ram(addr):
			o = addr & 0xFFFF
			return int.from_bytes(self.ram[o:o + n], "big")
		if addr >= 0xA00000:                          # Z80 bus and VDP status: never busy here
			return 0
		return int.from_bytes(self.asm.rom[addr:addr + n], "big")

	def write(self, addr: int, size: str, val: int):
		n = SIZES[size]
		if 0xA00000 <= addr < 0xFF0000:              # Z80 bus, VDP ports: outside RAM, logged
			self.calls.append(("io_write", addr, size, val & MASK[size]))
			return
		if not self.is_ram(addr):
			raise Unsupported(f"{self.label}: write at ${addr:X}")
		o = addr & 0xFFFF
		self.ram[o:o + n] = (val & MASK[size]).to_bytes(n, "big")
		self.log.append((o, size, val & MASK[size]))
		if 0xFB00 <= o < 0xFB80:
			for k in range(0, n, 2):
				self.writes.append((o + k, int.from_bytes(self.ram[o + k:o + k + 2], "big")))

	# --- operands ------------------------------------------------------
	def value(self, name: str) -> int:
		if name in self.asm.ram:
			return 0xFF0000 | self.asm.ram[name]
		if name in self.asm.constants:
			return self.asm.constants[name]
		if name.endswith("_End") and name[:-4] in self.asm.labels:
			return self.asm.address(name[:-4]) + len(self.asm.blob(name[:-4]))
		return self.asm.address(name)

	def symbol(self, text: str) -> int:
		"""An absolute operand or immediate: RAM names (as $FFxxxx), numeric constants, numbers and ROM labels
		with + - * / and parentheses."""
		text = text.replace("&$FFFFFF", "")
		expr = re.sub(r"\$([0-9A-Fa-f]+)", lambda m: str(int(m.group(1), 16)), text)
		expr = re.sub(r"[A-Za-z_]\w*", lambda m: str(self.value(m.group(0))), expr)
		if not re.fullmatch(r"[0-9+\-*/() ]+", expr):
			raise Unsupported(f"{self.label}: expression {text}")
		# only digits, + - * / and parentheses reach eval (the fullmatch above)
		v = eval(expr.replace("/", "//"), {"__builtins__": {}})
		return v & 0xFFFFFF if v >= 0xFFFF0000 else v

	def ea(self, op: str, size: str):
		"""(kind, value-or-address) for an operand: ("reg", (bank, n)), ("imm", v) or ("mem", address)."""
		op = op.strip()
		if m := re.fullmatch(r"([da])([0-7])", op):
			return "reg", (m.group(1), int(m.group(2)))
		if op == "sp":
			return "reg", ("a", 7)
		if op in ("sr", "ccr"):
			return "imm", 0x2700
		if op.startswith("#"):
			return "imm", self.symbol(op[1:])
		if m := re.fullmatch(r"\((a[0-7]|sp)\)\+", op):
			r = 7 if m.group(1) == "sp" else int(m.group(1)[1])
			addr = self.a[r]
			self.a[r] = (self.a[r] + SIZES[size]) & 0xFFFFFFFF
			return "mem", addr
		if m := re.fullmatch(r"-\((a[0-7]|sp)\)", op):
			r = 7 if m.group(1) == "sp" else int(m.group(1)[1])
			self.a[r] = (self.a[r] - SIZES[size]) & 0xFFFFFFFF
			return "mem", self.a[r]
		if m := re.fullmatch(r"(\w+)\(pc,\s*([da][0-7])(?:\.([wl]))?\)", op):
			bank = self.d if m.group(2)[0] == "d" else self.a
			idx = bank[int(m.group(2)[1])]
			if m.group(3) != "l":
				idx &= 0xFFFF
				idx = idx - 0x10000 if idx & 0x8000 else idx
			return "mem", (self.asm.address(m.group(1)) + idx) & 0xFFFFFFFF
		if m := re.fullmatch(r"(-?\$?[0-9A-Fa-f]*)\((a[0-7]|pc),\s*([da][0-7])(?:\.([wl]))?\)", op):
			disp = num(m.group(1)) if m.group(1) else 0
			bank = self.d if m.group(3)[0] == "d" else self.a
			idx = bank[int(m.group(3)[1])]
			if m.group(4) != "l":
				idx &= 0xFFFF
				if idx & 0x8000:
					idx -= 0x10000
			if m.group(2) == "pc":
				raise Unsupported(f"{self.label}: pc-relative index")
			return "mem", (self.a[int(m.group(2)[1])] + disp + idx) & 0xFFFFFFFF
		if m := re.fullmatch(r"(-?\$?[0-9A-Fa-f]*)\((a[0-7]|sp)\)", op):
			disp = num(m.group(1)) if m.group(1) else 0
			r = 7 if m.group(2) == "sp" else int(m.group(2)[1])
			return "mem", (self.a[r] + disp) & 0xFFFFFFFF
		if m := re.fullmatch(r"(\w+)\(pc\)", op):
			return "mem", self.asm.address(m.group(1))
		if m := re.fullmatch(r"(\w+)\((a[0-7])\)", op):         # named field offsets (curr_x_pos(a4))
			disp = self.asm.constants.get(m.group(1))
			if disp is None:
				raise Unsupported(f"{self.label}: operand {op}")
			return "mem", (self.a[int(m.group(2)[1])] + disp) & 0xFFFFFFFF
		if m := re.fullmatch(r"\((.+)\)(?:\.[wl])?", op):
			return "mem", self.symbol(m.group(1)) & 0xFFFFFF
		if re.fullmatch(r"[A-Za-z_]\w*(?:[+-].+)?", op):        # bare absolute (RAM_Start)
			return "mem", self.symbol(op) & 0xFFFFFF
		raise Unsupported(f"{self.label}: operand {op}")

	def get(self, op: str, size: str, kv=None) -> int:
		kind, v = kv or self.ea(op, size)
		if kind == "imm":
			return v & MASK[size]
		if kind == "reg":
			bank, n = v
			return (self.d if bank == "d" else self.a)[n] & MASK[size]
		return self.read(v, size)

	def put(self, op: str, size: str, val: int, kv=None):
		kind, v = kv or self.ea(op, size)
		if kind == "reg":
			bank, n = v
			if bank == "a":
				self.a[n] = val & 0xFFFFFFFF if size == "l" else ((val & 0xFFFF) - 0x10000 if val & 0x8000 else val & 0xFFFF) & 0xFFFFFFFF
			else:
				self.d[n] = (self.d[n] & ~MASK[size]) | (val & MASK[size])
		elif kind == "mem":
			self.write(v, size, val)
		else:
			raise Unsupported(f"{self.label}: write to an immediate")

	def nz(self, val: int, size: str):
		val &= MASK[size]
		self.z = val == 0
		self.n = bool(val & SIGN[size])

	# --- calls ---------------------------------------------------------
	def flag_name(self, kind: str) -> str:
		v = self.d[0] & 0xFF
		return FLAG_NAMES.get((kind, v)) or f"{kind}:${v:02X}"

	def flag_bit(self, kind: str) -> tuple[int, int]:
		v = self.d[0] & 0xFF
		return 0xFF0000 | (FLAG_RAM[kind] + v // 8), 7 - (v & 7)

	def call(self, name: str) -> bool:
		"""Run a stubbed call; False when the routine's own source should run."""
		if name in FLAG_TESTS:
			kind = FLAG_TESTS[name]
			flag = self.flag_name(kind)
			self.tested.append((kind, flag))
			addr, bit = self.flag_bit(kind)
			self.z = not (flag in self.flags or (self.read(addr, "b") >> bit) & 1)
			return True
		if name in FLAG_WRITES:
			kind, op = FLAG_WRITES[name]
			flag = self.flag_name(kind)
			addr, bit = self.flag_bit(kind)
			cur = self.read(addr, "b")
			new = cur | 1 << bit if op == "Set" else (cur & ~(1 << bit) if op == "Clear" else cur ^ 1 << bit)
			self.write(addr, "b", new)
			if op == "Clear":
				self.flags.discard(flag)
			self.calls.append(("flag_" + op.lower(), kind, flag))
			return True
		if name == "UpdateRNGSeed2":
			self.d[0] = (self.d[0] & ~0xFFFF) | self.rng.randrange(0x10000)
			return True
		if name in EXTERNAL:
			self.calls.append((name, self.a[0], self.a[1], self.d[0] & 0xFFFF, self.d[1] & 0xFFFF, self.d[2] & 0xFFFF))
			return True
		return False

	# --- running -------------------------------------------------------
	def target(self, body: Body, label: str, pc: int) -> tuple[Body, int]:
		code = body.code
		if label.startswith("+"):
			hits = [i for i in range(pc + 1, len(code)) if code[i].strip() == "+"]
			return body, hits[len(label) - 1]
		if label.startswith("-"):
			hits = [i for i in range(pc - 1, -1, -1) if code[i].strip() == "-"]
			return body, hits[len(label) - 1]
		if label in body.targets:
			return body, body.targets[label]
		if label in self.asm.labels:                  # a tail branch into another routine
			return self.body(label), 0
		raise Unsupported(f"{self.label}: branch to {label}")

	def run(self, frame: int = 0, max_steps: int = 200000):
		"""One call of the routine; Main_Frame_Count = frame first."""
		self.ram[0xEF1C:0xEF1E] = (frame & 0xFFFF).to_bytes(2, "big")
		self.writes = []
		self.a[7] = 0xFFFE00
		self.a[5], self.a[6] = 0xC00000, 0xC00004    # VDP data and control ports, as the field keeps them
		stack: list[tuple[Body, int]] = []
		body, pc, steps = self.body(self.label), 0, 0
		while True:
			if pc >= len(body.code):
				raise Unsupported(f"{self.label}: ran off the end of {body.label}")
			steps += 1
			if steps > max_steps:
				raise Unsupported(f"{self.label}: no rts")
			raw = body.code[pc]
			line = raw.strip()
			nxt = pc + 1
			if not raw.startswith(("\t", " ")) or line in ("+", "-", "even") or line.startswith("dc."):
				if line.startswith("dc."):
					raise Unsupported(f"{self.label}: ran into data in {body.label}")
				pc = nxt
				continue
			m = re.match(r"(\w+)(?:\.([bwls]))?\s*(.*)$", line)
			op, size, args = m.group(1), (m.group(2) or "w"), m.group(3)
			if size == "s":
				size = "w"
			ops = split_args(args)
			if op in ("rts", "rte"):
				if not stack:
					return
				body, pc = stack.pop()
				continue
			if op in ("jsr", "bsr", "jmp"):
				name = re.sub(r"[()]|\.[lw]$", "", ops[0]).replace(".l", "")
				if self.call(name):
					if op == "jmp":
						if not stack:
							return
						body, pc = stack.pop()
						continue
					pc = nxt
					continue
				if re.fullmatch(r"a[0-7],d[0-7]\.w", name.replace(" ", "")) or "(" in ops[0] and "," in ops[0]:
					raise Unsupported(f"{self.label}: computed call {ops[0]}")
				if op != "jmp":
					stack.append((body, nxt))
				body, pc = self.body(name), 0
				continue
			self.step(op, size, ops, line)
			if op == "dbf":
				r = int(ops[0][1])
				cnt = (self.d[r] - 1) & 0xFFFF
				self.d[r] = (self.d[r] & ~0xFFFF) | cnt
				if cnt != 0xFFFF:
					body, nxt = self.target(body, ops[1], pc)
			elif op in BRANCHES and BRANCHES[op](self):
				body, nxt = self.target(body, ops[0], pc)
			pc = nxt

	def step(self, op: str, size: str, ops: list[str], line: str):
		if op in BRANCHES or op == "dbf":
			return
		if op == "move" and ops[1] in ("sr", "ccr"):
			self.get(ops[0], "w")
			return
		if op in ("move", "movea"):
			val = self.get(ops[0], size)
			kv = self.ea(ops[1], size)
			self.put(ops[1], "l" if op == "movea" and size == "l" else size, val, kv)
			if op == "move":
				self.nz(val, size)
				self.c = False
		elif op == "moveq":
			v = self.symbol(ops[0][1:]) & 0xFF
			r = int(ops[1][1])
			self.d[r] = (v - 0x100) & 0xFFFFFFFF if v & 0x80 else v
			self.nz(self.d[r], "l")
		elif op == "movem":
			if ops[0].startswith(("d", "a")) and ops[1].startswith("-("):
				regs = reglist(ops[0])
				for bank, n in reversed(regs):
					self.a[7] = (self.a[7] - SIZES[size]) & 0xFFFFFFFF
					self.write(self.a[7], size, (self.d if bank == "d" else self.a)[n])
			elif ops[0].endswith(")+"):
				for bank, n in reglist(ops[1]):
					v = self.read(self.a[7], size)
					self.a[7] = (self.a[7] + SIZES[size]) & 0xFFFFFFFF
					self.put(f"{bank}{n}", size if bank == "d" else "l", v)
			else:
				raise Unsupported(f"{self.label}: {line}")
		elif op == "lea":
			self.a[int(ops[1][1]) if ops[1] != "sp" else 7] = self.ea(ops[0], "l")[1]
		elif op == "pea":
			self.a[7] = (self.a[7] - 4) & 0xFFFFFFFF
			self.write(self.a[7], "l", self.ea(ops[0], "l")[1])
		elif op in ("andi", "and", "ori", "or", "eori", "eor") and ops[1] in ("sr", "ccr"):
			pass
		elif op in ("andi", "and", "ori", "or", "eori", "eor"):
			kv = self.ea(ops[1], size)
			v = self.get(ops[0], size)
			cur = self.get(ops[1], size, kv)
			res = cur & v if op.startswith("and") else (cur | v if op.startswith("or") else cur ^ v)
			self.put(ops[1], size, res, kv)
			self.nz(res, size)
			self.c = False
		elif op in ("lsr", "lsl", "asr", "asl", "ror", "rol"):
			if len(ops) == 1:
				ops = ["#1", ops[0]]
			n = self.symbol(ops[0][1:]) if ops[0].startswith("#") else self.d[int(ops[0][1])] & 63
			kv = self.ea(ops[1], size)
			cur = self.get(ops[1], size, kv)
			bits = SIZES[size] * 8
			if op == "lsr":
				res = cur >> n
			elif op == "asr":
				res = (cur - (MASK[size] + 1) if cur & SIGN[size] else cur) >> n
			elif op in ("lsl", "asl"):
				res = cur << n
			elif op == "ror":
				n %= bits
				res = (cur >> n) | (cur << (bits - n))
			else:
				n %= bits
				res = (cur << n) | (cur >> (bits - n))
			self.put(ops[1], size, res, kv)
			self.nz(res, size)
		elif op in ("add", "addq", "addi", "adda", "sub", "subq", "subi", "suba"):
			kv = self.ea(ops[1], size)
			v = self.get(ops[0], size) if not ops[0].startswith("#") else self.symbol(ops[0][1:])
			if op in ("adda", "suba") and size == "w":
				v = (v & 0xFFFF) - 0x10000 if v & 0x8000 else v & 0xFFFF
				bank, n = kv[1]
				self.a[n] = (self.a[n] + (v if op == "adda" else -v)) & 0xFFFFFFFF
				return
			if kv[0] == "reg" and kv[1][0] == "a":
				bank, n = kv[1]
				self.a[n] = (self.a[n] + (v if op.startswith("add") else -v)) & 0xFFFFFFFF
				return
			cur = self.get(ops[1], size, kv)
			res = cur + (v & MASK[size]) if op.startswith("add") else cur - (v & MASK[size])
			self.c = res < 0 or res > MASK[size]
			self.put(ops[1], size, res, kv)
			self.nz(res, size)
		elif op in ("cmpi", "cmp", "cmpa"):
			v = self.get(ops[0], size) if not ops[0].startswith("#") else self.symbol(ops[0][1:]) & MASK[size]
			cur = self.get(ops[1], size)
			self.c = cur < v
			self.nz(cur - v, size)
		elif op in ("clr", "_clr"):
			self.put(ops[0], size, 0)
			self.z, self.n, self.c = True, False, False
		elif op == "tst":
			self.nz(self.get(ops[0], size), size)
			self.c = False
		elif op in ("btst", "bset", "bclr", "bchg"):
			bit = self.symbol(ops[0][1:]) if ops[0].startswith("#") else self.d[int(ops[0][1])]
			kv = self.ea(ops[1], "b")
			sz = "l" if kv[0] == "reg" else "b"
			bit %= 32 if sz == "l" else 8
			cur = self.get(ops[1], sz, kv)
			self.z = not (cur >> bit) & 1
			if op != "btst":
				new = cur | 1 << bit if op == "bset" else (cur & ~(1 << bit) if op == "bclr" else cur ^ 1 << bit)
				self.put(ops[1], sz, new, kv)
		elif op == "neg":
			kv = self.ea(ops[0], size)
			res = -self.get(ops[0], size, kv)
			self.put(ops[0], size, res, kv)
			self.nz(res, size)
		elif op == "not":
			kv = self.ea(ops[0], size)
			res = ~self.get(ops[0], size, kv)
			self.put(ops[0], size, res, kv)
			self.nz(res, size)
		elif op == "ext":
			r = int(ops[0][1])
			if size == "w":
				b = self.d[r] & 0xFF
				self.d[r] = (self.d[r] & ~0xFFFF) | ((b - 0x100) & 0xFFFF if b & 0x80 else b)
			else:
				w = self.d[r] & 0xFFFF
				self.d[r] = (w - 0x10000) & 0xFFFFFFFF if w & 0x8000 else w
		elif op == "swap":
			r = int(ops[0][1])
			self.d[r] = ((self.d[r] << 16) | (self.d[r] >> 16)) & 0xFFFFFFFF
		elif op == "exg":
			(b1, n1), (b2, n2) = [self.ea(x, "l")[1] for x in ops]
			r1, r2 = (self.d if b1 == "d" else self.a), (self.d if b2 == "d" else self.a)
			r1[n1], r2[n2] = r2[n2], r1[n1]
		elif op == "mulu":
			r = int(ops[1][1])
			self.d[r] = (self.d[r] & 0xFFFF) * (self.get(ops[0], "w") & 0xFFFF)
		elif op == "divu":
			r = int(ops[1][1])
			dv = self.get(ops[0], "w")
			q, rem = divmod(self.d[r] & 0xFFFFFFFF, dv)
			self.d[r] = ((rem & 0xFFFF) << 16) | (q & 0xFFFF)
		elif op == "trap" and ops[0] == "#0":       # Trap00Exception: clear d7 + 1 longwords at a0
			for _ in range((self.d[7] & 0xFFFF) + 1):
				self.write(self.a[0], "l", 0)
				self.a[0] = (self.a[0] + 4) & 0xFFFFFFFF
			self.d[7] |= 0xFFFF
		elif op == "trap" and ops[0] == "#1":       # Trap01Exception: copy d7 + 1 words from a0 to a1
			for _ in range((self.d[7] & 0xFFFF) + 1):
				self.write(self.a[1], "w", self.read(self.a[0], "w"))
				self.a[0] = (self.a[0] + 2) & 0xFFFFFFFF
				self.a[1] = (self.a[1] + 2) & 0xFFFFFFFF
			self.d[7] |= 0xFFFF
		elif op == "nop":
			pass
		else:
			raise Unsupported(f"{self.label}: {line}")


BRANCHES = {
	"bra": lambda m: True, "beq": lambda m: m.z, "bne": lambda m: not m.z, "bcs": lambda m: m.c,
	"bcc": lambda m: not m.c, "bls": lambda m: m.c or m.z, "bhi": lambda m: not (m.c or m.z),
	"bpl": lambda m: not m.n, "bmi": lambda m: m.n, "blo": lambda m: m.c, "bhs": lambda m: not m.c,
	"bgt": lambda m: not m.z and not m.n, "ble": lambda m: m.z or m.n, "bge": lambda m: not m.n, "blt": lambda m: m.n,
}


def setup(a: Asm, starts: set):
	"""The labels where a routine ends (the jump tables' targets) and the flag names by (kind, id)."""
	REAL_STARTS.clear()
	REAL_STARTS.update(starts)
	FLAG_NAMES.clear()
	for name, v in a.constants.items():
		for prefix, kind in (("EventFlag_", "event"), ("TempEveFlag_", "temp"), ("ChestFlag_", "chest")):
			if name.startswith(prefix):
				FLAG_NAMES.setdefault((kind, v), name)
