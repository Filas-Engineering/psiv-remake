"""The battle tables of the Phantasy Star IV (USA) ROM, read as the battle code reads them (ps4disasm, ps4.asm).

This is the reference side of the verification: offsets and layouts come from the disassembly's routines, not
from the converter (tools/import/convert_battle.py), so a converter mistake shows up as a difference. Only the
id naming copies the converter's rule (slugs of the ROM names, numbered when repeated), since ids are names,
not values.

    EnemyData        $2816BC  48 bytes, Battle_FillEnemyStats
    EnemySkillData   $28336C  8 bytes (id 1 first), loc_26DA
    TechniqueData    $2A9BE8  8 bytes (id 1 first), loc_281E: effect, TP cost, target, power, defense stat, element
    SkillData        $2A9D28  8 bytes (id 1 first), loc_2836: effect, attack stat ($80 flag), target, power, ...
    InventoryData    $2A8E28  22 bytes (id 1 first), Battle_GetItemValue
    CharLevelTablePtrs $4074  per character: join level word, table pointer; rows of 22 bytes from join + 1
    VehicleData      $2855E2  26 bytes (Land Rover first), FillBattleStats (loc_77AE)
    VehicleSkillData $285670  8 bytes (id 1 first), loc_2812, read like SkillData
"""
import re
from collections import Counter
from pathlib import Path

ENEMY_DATA, ENEMY_COUNT = 0x2816BC, 153
ENEMY_SKILL_DATA, ENEMY_SKILL_COUNT = 0x28336C, 112
TECH_DATA, TECH_COUNT = 0x2A9BE8, 40
SKILL_DATA, SKILL_COUNT = 0x2A9D28, 54
INVENTORY_DATA, ITEM_COUNT = 0x2A8E28, 160
LEVEL_TABLE_POINTERS = 0x4074
VEHICLE_DATA, VEHICLE_SKILL_DATA = 0x2855E2, 0x285670
VEHICLE_IDS = {1: "land_rover", 2: "ice_digger", 3: "hydrofoil"}
# VehicleAttackNames (the US build's names)
VEHICLE_SKILL_NAMES = ["CLUSTER", "GRAVITN", "TH.GRID", "X-BURST", "NAPALM", "NOTHING", "N-SPHER", "NOTHING"]
ENEMY_NAMES, ITEM_NAMES = 0x280D42, 0x2AAFB4
BOSS_NAMES = {129: "CARNIVOROUS TREE", 130: "DARK FORCE", 131: "DARK FORCE", 132: "DARK FORCE",
	133: "PROFOUND DARKNESS", 134: "PROFOUND DARKNESS", 135: "PROFOUND DARKNESS"}
CHARACTERS = ["chaz", "alys", "hahn", "rune", "gryz", "rika", "demi", "wren", "raja", "kyra", "seth"]
PROPERTIES = ["physical", "energy", "fire", "gravity", "water", "anti_evil", "electric", "holyword", "brose",
	"biological", "psychic", "mechanical", "efess", "destroy"]
# Stat codes of ability rows (loc_275A, AbilityStatsOffs): offsets into a stat block. Code 0 is offset 0, the
# first byte of the fighter's name (characters' and enemies' blocks start with it), which Vision reads.
STAT_OFFSETS = {0: 0x00, 1: 0x1A, 2: 0x1D, 3: 0x20, 4: 0x23, 5: 0x26, 6: 0x2A, 7: 0x2E}
STAT_NAMES = {0: "name_byte", 1: "strength_byte", 2: "mental", 3: "agility", 4: "dexterity", 5: "attack", 6: "defense",
	7: "magic_defense"}

CHARSET = {0x00: " ", 0x31: "-", 0x32: "!", 0x33: "?", 0x34: ":", 0x53: ".", 0x54: "'", 0x55: ","}
CHARSET.update({0x01 + i: chr(ord("A") + i) for i in range(26)})
CHARSET.update({0x39 + i: chr(ord("a") + i) for i in range(26)})
CHARSET.update({0x1B + i: str(i) for i in range(10)})


def slug(name):
	return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def unique_ids(names, prefix=""):
	ids, seen = [], Counter()
	for name in names:
		base = prefix + slug(name)
		seen[base] += 1
		ids.append(base if seen[base] == 1 else f"{base}_{seen[base]}")
	return ids


def row8(raw):
	return {"effect": raw[0], "byte1": raw[1], "stat": raw[1] & 0x7F, "target": raw[2], "power": raw[3],
		"resist": raw[4], "element": raw[5]}


class Rom:
	def __init__(self, path):
		self.d = Path(path).read_bytes()
		d = self.d
		self.enemy_names = [BOSS_NAMES.get(i, n) for i, n in enumerate(self.names(ENEMY_NAMES, ENEMY_COUNT))]
		self.enemy_skill_names = self.names(ENEMY_NAMES, ENEMY_COUNT + ENEMY_SKILL_COUNT)[ENEMY_COUNT:]
		names = self.names(ITEM_NAMES, ITEM_COUNT + TECH_COUNT + SKILL_COUNT)
		self.item_names = names[:ITEM_COUNT]
		self.tech_names = names[ITEM_COUNT:ITEM_COUNT + TECH_COUNT]
		self.skill_names = names[ITEM_COUNT + TECH_COUNT:]
		self.enemy_ids = {i: e for i, (e, n) in enumerate(zip(unique_ids(self.enemy_names), self.enemy_names))
			if n != "NOTHING"}
		self.item_ids = dict(zip(range(1, ITEM_COUNT + 1), unique_ids(self.item_names)))
		self.tech_ids = dict(zip(range(1, TECH_COUNT + 1), unique_ids(self.tech_names)))
		skill_ids = dict(zip(range(1, SKILL_COUNT + 1), unique_ids(self.skill_names)))
		taken = set(self.tech_ids.values())
		self.skill_ids = {k: (v + "_skill" if v in taken else v) for k, v in skill_ids.items()}
		self.enemy_skill_ids = dict(zip(range(1, ENEMY_SKILL_COUNT + 1), unique_ids(self.enemy_skill_names, "enemy_")))
		self.techs = {i + 1: dict(row8(d[TECH_DATA + 8 * i:TECH_DATA + 8 * i + 8]), cost=d[TECH_DATA + 8 * i + 1])
			for i in range(TECH_COUNT)}
		self.skills = {i + 1: row8(d[SKILL_DATA + 8 * i:SKILL_DATA + 8 * i + 8]) for i in range(SKILL_COUNT)}
		self.enemy_skills = {i + 1: row8(d[ENEMY_SKILL_DATA + 8 * i:ENEMY_SKILL_DATA + 8 * i + 8])
			for i in range(ENEMY_SKILL_COUNT)}
		self.items = {i + 1: self.item(i + 1) for i in range(ITEM_COUNT)}
		self.vehicle_skill_ids = dict(zip(range(1, 9), unique_ids(VEHICLE_SKILL_NAMES, "vehicle_")))
		self.vehicle_skills = {i + 1: row8(d[VEHICLE_SKILL_DATA + 8 * i:VEHICLE_SKILL_DATA + 8 * i + 8]) for i in range(8)}

	def vehicle(self, index):
		"""VehicleData as FillBattleStats copies it into Vehicle_Stats."""
		r = self.d[VEHICLE_DATA + 26 * (index - 1):VEHICLE_DATA + 26 * index]
		mask = r[23]
		return {"hp": r[0] << 8 | r[1], "strength_byte": r[2], "mental": r[3], "agility": r[4], "dexterity": r[5],
			"attack": r[6], "defense": r[7], "magic_defense": r[8], "props": list(r[9:23]),
			"skills": [k + 1 for k in range(8) if mask >> k & 1], "uses": list(r[24:24 + bin(mask).count("1")])}

	def names(self, offset, count):
		out = []
		for _ in range(count):
			end = offset
			while self.d[end] not in (0xFE, 0xFF):
				end += 1
			out.append("".join(CHARSET.get(b, "?") for b in self.d[offset:end]).strip())
			offset = end + 1
		return out

	def item(self, item_id):
		r = self.d[INVENTORY_DATA + 22 * (item_id - 1):INVENTORY_DATA + 22 * item_id]
		return {"effect": r[0], "power": r[1], "target": r[2], "hit_chance": r[3], "resist": r[4], "element": r[5],
			"users": r[8] << 8 | r[9], "type": r[10], "str": r[11], "men": r[12], "agi": r[13], "dex": r[14],
			"attack": r[15], "defense": r[16], "magic_defense": r[17], "attack_element": r[18], "post_effect": r[19]}

	def enemy(self, index):
		"""The record as Battle_FillEnemyStats copies it into a stat block."""
		r = self.d[ENEMY_DATA + 48 * index:ENEMY_DATA + 48 * index + 48]
		return {"hp": r[0] << 8 | r[1], "attack_element": r[2], "attack_status": r[3], "strength_byte": r[4],
			"mental": r[5], "agility": r[6], "dexterity": r[7], "attack": r[8] << 8 | r[9], "defense": r[10],
			"magic_defense": r[11], "props": list(r[12:26]), "slots": list(r[36:44]),
			"exp": r[44] << 8 | r[45], "meseta": r[46] << 8 | r[47]}

	def level_row(self, char, level):
		"""(join level, the level's row or None at or below the join level)."""
		d, p = self.d, LEVEL_TABLE_POINTERS + 6 * char
		join = d[p] << 8 | d[p + 1]
		table = int.from_bytes(d[p + 2:p + 6], "big")
		if level <= join:
			return join, None
		r = d[table + 22 * (level - join - 1):table + 22 * (level - join)]
		return join, {"exp": int.from_bytes(r[0:4], "big"), "hp": r[4] << 8 | r[5], "tp": r[6] << 8 | r[7], "str": r[8],
			"men": r[9], "agi": r[10], "dex": r[11], "tech": r[12], "skill": r[13], "skill_uses": list(r[14:22])}


def block(hexstr):
	"""A $80-byte stat block (characters or enemies) from a log line."""
	b = bytes.fromhex(hexstr)

	def w(o):
		return b[o] << 8 | b[o + 1]

	def sw(o):
		v = w(o)
		return v - 0x10000 if v & 0x8000 else v

	return {"level": w(0x08), "exp": int.from_bytes(b[0x0A:0x0E], "big"), "hp": sw(0x0E), "max_hp": w(0x10),
		"tp": w(0x12), "max_tp": w(0x14), "status": b[0x16], "str": b[0x18], "str_mod": b[0x19], "strength_byte": b[0x1A],
		"men": b[0x1B], "men_mod": b[0x1C], "mental": b[0x1D], "agi": b[0x1E], "agi_mod": b[0x1F], "agility": b[0x20],
		"dex": b[0x21], "dex_mod": b[0x22], "dexterity": b[0x23], "atk": w(0x24), "attack": w(0x26), "dfs": w(0x28),
		"defense": w(0x2A), "mdfs": w(0x2C), "magic_defense": w(0x2E), "props": [b[0x30 + 2 * i] for i in range(14)],
		"props_low": [b[0x31 + 2 * i] for i in range(14)], "equipment": list(b[0x4C:0x50]),
		"techs": [t for t in b[0x52:0x62] if t], "skills": [s for s in b[0x62:0x6A] if s],
		"skill_uses": [(b[0x6A + 2 * i], b[0x6B + 2 * i]) for i in range(8)], "enemy_index": w(0x68), "raw": b}


def stat_of(blk, code):
	"""The value an ability row's stat code reads (loc_275A: bytes below $26, words from $26)."""
	off = STAT_OFFSETS.get(code)
	if off is None:
		return 0
	b = blk["raw"]
	return b[off] if off < 0x26 else (b[off] << 8 | b[off + 1])
