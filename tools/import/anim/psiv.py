"""Names and tables of Phantasy Star IV (USA), read from the ps4disasm sources and the ROM.

Ids come from `ps4.constants.asm` (each `XxxID_Name = id(...)  ; $NN` line carries its value), battle object
names from the `BattleObjsGroupNPtrs` tables of `ps4.asm` (an object id is the group's first id plus 4 per entry,
the split `Battle_RunObjects` makes), code addresses from psivrecomp's `analysis/functions.json` and the `loc_XXXX`
labels. Nothing here is written to the repository.
"""
import json
import re
from functools import lru_cache
from pathlib import Path

DISASM = Path.home() / "ps4-sega/psivrecomp/disasm/ps4disasm"
FUNCTIONS = Path.home() / "ps4-sega/psivrecomp/analysis/functions.json"

# 68K RAM (ps4.constants.asm)
GAME_MODE = 0xEF00            # 0 Sega, 4 title, 8 load map, $C field, $10 load battle, $14 battle
FIELD_ROUTINE = 0xEC20        # $14 while the encounter transition plays
FIELD_MAP = 0xEC28
EVENT_BATTLE = 0xECFC         # Event_Battle_Index: $FF random, else a Battle_BossFormationData index
BATTLE_TYPE = 0xECEE
PARTY_SLOTS = 0xF40A
INVENTORY = 0xF410
VEHICLE = 0xF43C
BATTLE_SPEED = 0xF442
CHAR_STATS = 0xF500           # $80 per character id
ENEMY_STATS = 0x4200          # $80 per enemy slot
FIGHTERS = 0x4400             # $40 per fighter: 5 members, 4 enemies, 2 enemy groups, 1 more
BATTLE_ROUTINE = 0x4100
BATTLE_ROUTINE_2 = 0x4108
COMMAND_DATA = 0x410A         # 4 bytes per fighter 1..9: command, id, target word
TURN = 0x4140                 # 1-based index into Battle_Turn_Order
ACTOR, TARGET, CURRENT_COMMAND = 0x4142, 0x4144, 0x4146
HIT_FLAGS = 0x4150
HEAL_DAMAGE = 0x415A
ABILITY_EFFECTS = 0x4170
FORMATION = 0x41F0            # Enemy_Formation_Data, 16 bytes
TURN_ORDER = 0xEFB0           # Battle_Turn_Order: 9 x (fighter index word, agility word)
BATTLE_OBJECTS = 0xD000       # Battle_Objects_Memory: 64 x $40
ENEMY_SPRITES = 0xEA00        # 16 x $20
PALETTE_OBJECTS = 0x2A90      # Battle_Palette_Objects: 8 x $10
PALETTE = 0xFB00              # Palette_Table_Buffer, 64 words
BATTLE_PRIORITY = 0xEE45
SOUND_INDEX = 0x500A

CHARS = ["chaz", "alys", "hahn", "rune", "gryz", "rika", "demi", "wren", "raja", "kyra", "seth"]
GROUP_BASE = {1: 0, 2: 0x40, 3: 0x12C, 4: 0x240, 5: 0x320, 6: 0x400, 7: 0x4BC, 8: 0x700, 9: 0x818, 10: 0x8C0}


@lru_cache(maxsize=None)
def _constants() -> str:
	return (DISASM / "ps4.constants.asm").read_text(errors="replace")


@lru_cache(maxsize=None)
def ids(prefix: str) -> dict:
	"""{value: name} for `PREFIX_Name = id(...) ; $NN` (the first name wins)."""
	out = {}
	for m in re.finditer(rf"^{prefix}_(\w+)\s*=\s*id\([^)]*\)\s*;\s*\$?([0-9A-Fa-f]+)", _constants(), re.M):
		out.setdefault(int(m.group(2), 16), m.group(1))
	return out


@lru_cache(maxsize=None)
def weapon_ids() -> dict:
	"""{item name: battle weapon index} (`WeaponID_Name = N`)."""
	return {m.group(1): int(m.group(2).replace("$", ""), 16)
		for m in re.finditer(r"^WeaponID_(\w+)\s*=\s*(\$?[0-9A-Fa-f]+)", _constants(), re.M)}


def sound_name(v: int) -> str:
	for p in ("SFXID", "SpcSFXID", "MusicID"):
		if v in ids(p):
			return f"{p[:-2].lower()}_{ids(p)[v]}"
	return f"sound_{v:02X}"


@lru_cache(maxsize=None)
def _asm_lines():
	return (DISASM / "ps4.asm").read_text(errors="replace").splitlines()


@lru_cache(maxsize=None)
def object_names() -> dict:
	"""{battle object id: label}."""
	out, group, n = {}, None, 0
	for line in _asm_lines():
		m = re.match(r"BattleObjsGroup(\d+)Ptrs:", line)
		if m:
			group, n = int(m.group(1)), 0
			continue
		if group is None:
			continue
		m = re.match(r"\s+dc\.l\s+(\w+)", line)
		if m:
			out[GROUP_BASE[group] + 4 * n] = m.group(1)
			n += 1
		elif line.strip() and not line.lstrip().startswith(";"):
			group = None
	return out


@lru_cache(maxsize=None)
def labels() -> dict:
	"""{label: ROM address} for functions psivrecomp's analysis names and for `loc_XXXX` labels."""
	out = {}
	if FUNCTIONS.exists():
		for f in json.loads(FUNCTIONS.read_text())["functions"]:
			out[f["name"]] = int(f["entry"].lstrip("$"), 16)
	for line in _asm_lines():
		m = re.match(r"(loc_([0-9A-Fa-f]+)):", line)
		if m:
			out.setdefault(m.group(1), int(m.group(2), 16))
	return out


@lru_cache(maxsize=None)
def _by_address():
	return sorted((a, n) for n, a in labels().items())


def label_at(addr: int) -> str:
	"""The label at or before a ROM address, as `Name+$N`."""
	import bisect
	t = _by_address()
	i = bisect.bisect_right(t, (addr, "￿")) - 1
	if i < 0:
		return f"${addr:X}"
	a, n = t[i]
	return n if a == addr else f"{n}+${addr - a:X}"


def kosinski(rom: bytes, pos: int) -> bytes:
	"""Standard Kosinski decompression from ROM offset `pos`."""
	out = bytearray()
	desc = rom[pos] | rom[pos + 1] << 8
	pos += 2
	bits = 16

	def bit():
		nonlocal desc, bits, pos
		b = desc & 1
		desc >>= 1
		bits -= 1
		if bits == 0:
			desc = rom[pos] | rom[pos + 1] << 8
			pos += 2
			bits = 16
		return b

	while True:
		if bit():
			out.append(rom[pos])
			pos += 1
			continue
		if bit():
			lo, hi = rom[pos], rom[pos + 1]
			pos += 2
			off = (0xFFFFFF00 | hi) << 5 & 0xFFFFFF00 | lo
			off -= 1 << 32
			n = hi & 7
			if n == 0:
				n = rom[pos]
				pos += 1
				if n == 0:
					break
				if n == 1:
					continue
				n += 1
			else:
				n += 2
		else:
			n = (bit() << 1 | bit()) + 2
			off = rom[pos] - 256
			pos += 1
		for _ in range(n):
			out.append(out[off])
	return bytes(out)


FORMATION_BANKS = (0x283E6C, 0x2842BC, 0x28471C, 0x284B8C)   # Battle_FormationData1..4 (Kosinski)
BOSS_FORMATIONS = 0x284F7C                                   # Battle_BossFormationData (Kosinski)


def _split(data: bytes):
	out, start = [], 0
	for i, b in enumerate(data):
		if b == 0xFF:
			out.append(data[start:i + 1])
			start = i + 1
	return out


@lru_cache(maxsize=None)
def formations(rom: bytes):
	"""Every formation: (bank, index, the 16 bytes Battle_SetupEnemyData copies, [enemy ids]).

	Banks 0 to 3 are the random formations, bank 4 the event battles (index = Event_Battle_Index).
	"""
	out = []
	for bank, pos in enumerate(FORMATION_BANKS + (BOSS_FORMATIONS,)):
		raw = kosinski(rom, pos)
		# a formation starts where the previous one's $FF ended; the game copies 16 bytes from there
		off = 0
		for n, slot in enumerate(_split(raw)):
			body = (raw[off:off + 16] + b"\xff" * 16)[:16]
			enemies = []
			for k in range(7, len(slot) - 1, 2):
				enemies.append(slot[k])
			out.append((bank, n, body, enemies))
			off += len(slot)
	return out


TECH_DATA, SKILL_DATA, VEHICLE_SKILL_DATA, ITEM_DATA = 0x2A9BE8, 0x2A9D28, 0x285670, 0x2A8E28   # 8, 8, 8 and 22 bytes a row
ENEMY_SKILL_DATA = 0x283364


def norm(name: str) -> str:
	"""A name without case, spaces or punctuation, to match the disassembly's names with the converted ids."""
	return re.sub(r"[^a-z0-9]", "", name.lower())


def target_kind(rom: bytes, table: int, row: int, index: int) -> str:
	"""`enemy`, `ally` or `all` from a tech, skill or item row's range nibble (Battle_ComdTechTarget's index)."""
	n = rom[table + row * (index - 1) + 2] & 0xF
	return {1: "enemy", 4: "ally", 6: "ally", 8: "ally"}.get(n, "all")
