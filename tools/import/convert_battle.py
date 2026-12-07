#!/usr/bin/env python3
"""Convert Phantasy Star IV (USA) battle data into the remake's data formats.

Usage:
	python3 -I tools/import/convert_battle.py --dump PSIV_DUMP/out/handoff \
		[--rom source-material/usa/psiv-usa.md] [--out source-material/import]

Writes the ten core files into OUT/core and a game data directory into OUT/game.
Both stay inside source-material/, which git ignores. What is mapped, lost or
guessed is in tools/import/README.md.
"""
import argparse
import hashlib
import json
import re
import shutil
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ROM_SHA1 = "bc7ff6d6a8408f38562bc610f24645cad6c42629"

# USA ROM offsets of the tables psiv-dump does not export (skills, vehicles, boss
# formations) or exports from the wrong offset (enemies, enemy skills, initial
# character stats, level tables, combo rows).
ENEMY_DATA = 0x2816BC
ENEMY_COUNT = 153
ENEMY_SKILL_DATA = 0x28336C
ENEMY_SKILL_COUNT = 112
SKILL_DATA = 0x2A9D28
SKILL_COUNT = 54
COMBO_DATA = 0x28542C
COMBO_COUNT = 14
COMBO_SETUP_DATA = 0x28549C
VEHICLE_DATA = 0x2855E2
VEHICLE_SKILL_DATA = 0x285670
INITIAL_CHAR_STATS = 0x2A8ACA
# The status page's header (Win_StatusCharList): the profession word by the character's `profession` (loc_5DE10,
# ProfessionNameData, $FF after each) and the AGE number by character (loc_2A8E12, a word each; 0 prints "--").
PROFESSION_NAMES = 0x2A8DD8
PROFESSION_COUNT = 8
CHARACTER_AGES = 0x2A8E12
LEVEL_TABLE_POINTERS = 0x4074
BOSS_FORMATION_DATA = 0x284F7C
ENEMY_NAMES = 0x280D42
ITEM_NAMES = 0x2AAFB4
# InventoryDescriptions: the text the shop prints for the item under its cursor, one per inventory id from 1.
ITEM_DESCRIPTIONS = 0x2AC944
COMBO_NAMES = 0x28554B
TECH_COUNT = 40
ITEM_COUNT = 160

# The window font codes names use (general/tables/wincharset.asm in the disassembly).
WINDOW_CHARSET = {0x00: " ", 0x31: "-", 0x32: "!", 0x33: "?", 0x34: ":", 0x53: ".", 0x54: "'", 0x55: ","}
WINDOW_CHARSET.update({0x01 + i: chr(ord("A") + i) for i in range(26)})
WINDOW_CHARSET.update({0x39 + i: chr(ord("a") + i) for i in range(26)})
WINDOW_CHARSET.update({0x1B + i: str(i) for i in range(10)})

CHARACTERS = ["chaz", "alys", "hahn", "rune", "gryz", "rika", "demi", "wren", "raja", "kyra", "seth"]
VEHICLE_ITEMS = [150, 151, 152]
# Item types: 1 to 7 equipment, 8 consumables, 9 key items, 10 souvenirs and vehicles.
KEY_ITEM_TYPES = {9, 10}
# VehicleSkillData rows in order; bit k of a vehicle's skill byte enables row k.
VEHICLE_SKILLS = ["CLUSTER", "GRAVITN", "TH.GRID", "X-BURST", "NAPALM", "NOTHING", "N-SPHER", "NOTHING"]
# Bosses whose entry in the enemy name table reads NOTHING; names from the disassembly's labels.
BOSS_NAMES = {129: "CARNIVOROUS TREE", 130: "DARK FORCE", 131: "DARK FORCE", 132: "DARK FORCE",
	133: "PROFOUND DARKNESS", 134: "PROFOUND DARKNESS", 135: "PROFOUND DARKNESS"}

# Elemental property bytes: 1 physical, 2 energy, 3 fire, 4 gravity, 5 water, 6 anti-evil,
# 7 electric, 8 holyword, 9 brose, 10 biological, 11 psychic, 12 mechanical, 13 efess, 14 destroy.
# Each is an element of its own (rules.json `elements`), named after the disassembly's *_prop fields.
PROPERTIES = ["physical", "energy", "fire", "gravity", "water", "anti_evil", "electric", "holyword", "brose",
	"biological", "psychic", "mechanical", "efess", "destroy"]
PROPERTY_NAMES = {"physical": "Physical", "energy": "Energy", "fire": "Fire", "gravity": "Gravity", "water": "Water",
	"anti_evil": "Anti-evil", "electric": "Electric", "holyword": "Holyword", "brose": "Brose", "biological": "Biological",
	"psychic": "Psychic", "mechanical": "Mechanical", "efess": "Efess", "destroy": "Destroy"}
BUILT_IN_ELEMENTS = {"heat": "Heat", "chill": "Chill", "shock": "Shock", "gale": "Gale", "holy": "Holy"}
# Battle_CalculateDamage multiplies by the property and shifts right by 2: affinities are 50 x property
# over 200, so a property of 2 (what nearly everyone has) is 100.
AFFINITY_DIVISOR = 200
# The ROM's normal property is 2 (every character's physical property, and nearly every enemy's): 100 at the divisor
# of 200. Character_Defend sets the defender's battle physical property to 1 for the round: 50.
NEUTRAL_AFFINITY = 100
DEFEND_AFFINITY = 50
PHYSICAL = 1
# Instant death rolls against the target's property for the ability's element; 0 is immunity.
DEATH_PROPERTIES = (8, 9, 10, 12, 14)
# AbilityStatsOffs: the stat a row names as the user's (byte 2) and the target's resistance (byte 5). Strength is the
# strength byte (a character's with the pieces' strength bonuses, strength_mod) and core's attack stat is the attack
# word: a character's strength plus every piece's attack bonus (atk_pow, ModStatsUpdate_Attack), an enemy's or a
# vehicle's record word.
ATTACK_STATS = {1: "strength", 2: "mental", 3: "agility", 4: "dexterity", 5: "attack", 6: "defense", 7: "magic_defense"}
# Engine names (core/README.md): the effect roll keys, the derived attack stat and its weapon bonus, the label
# baseline, and the form keys. Each is a one-line switch.
ROLL_USER_STAT = "user_stat"
ROLL_TARGET_STAT = "target_stat"
ROLL_USER_POWER = "user_power"
ROLL_ELEMENT = "element"
ROLL_ALWAYS = "always_lands"
WEAPON_ATTACK_BONUS = "attack"
ENEMY_ATTACK = "attack"
SKILL_USES = "skill_uses"
COMBO_ORDERS = "orders"
EFFECTIVENESS_BASELINE = ("effectiveness_baseline", 100)
FIRST_TURN = "first_turn"
KEEPS_AMBUSH = "keeps_ambush"
# The effects whose landing is the original's roll (loc_6652): statuses, lowered stats and instant death.
ROLLED = {"apply_status", "instant_defeat"}
PROFESSION_ANDROID = 5

# Target codes name sides, not the user's foes: 1 and 2 are the enemy side, 4 to 9 the party (human,
# android or anyone), 0 every opponent of the user. The remake's targets are relative to the user.
TARGETS = {1: "one_enemy", 2: "all_enemies", 3: "self", 4: "one_ally", 5: "all_allies", 6: "one_ally",
	7: "all_allies", 8: "one_ally", 9: "all_allies", 0: "all_enemies"}
TARGET_KINDS = {4: ["living"], 5: ["living"], 6: ["machine"], 7: ["machine"]}
FROM_ENEMY_SIDE = {"one_enemy": "one_ally", "all_enemies": "all_allies", "one_ally": "one_enemy", "all_allies": "all_enemies"}
STATUS_EFFECTS = {0x07: "sleep", 0x08: "seal", 0x1B: "poison", 0x1C: "paralysis"}
# 0x03 and 0x09 move the attack word alone (AbilityEffect_AttackDown, _AttackUp: atk_pow_battle); 0x0B raises
# magic_dfs_battle (AbilityEffect_MagicDefenseUp).
STAT_DOWN = {0x03: "attack", 0x04: "defense", 0x06: "agility", 0x21: "dexterity"}
STAT_UP = {0x09: "attack", 0x0A: "defense", 0x0B: "magic_defense", 0x0C: "agility", 0x26: "dexterity"}
CURES = {0x0E: "sleep", 0x13: "poison", 0x14: "paralysis"}
# Enemy AI condition codes (EnemyAIInstructionsOffs). The original's ambush bit is set on an Enemy
# first opening (loc_B62A). Three Xe-A-Thouls hit by a group ability reads as hit_by_group.
AI_CONDITIONS = {0x01: "free_slot_beside", 0x02: "self_hp_half", 0x07: "hit_by_attack", 0x08: "hit_by_ability",
	0x09: "last_standing", 0x0A: "hit_by_technique", 0x0B: "ambushed", 0x0C: "techniques_blocked",
	0x0F: "any_ally_hp_half", 0x11: "self_hp_quarter_once", 0x12: "hit_by_group"}
# Conditions on particular enemies of the formation, as counts of the other living enemies of a kind: C-Ray
# Tube between two Sat.Minions, exactly two Zol Slugs, the Wiredine with the other Arthropod gone
# (EnemyAI_WiredineExists), exactly one Arthropod beside the Wiredine (EnemyAI_ArthroPodExists), and no other
# Blade Right with exactly one Haken Left, or the reverse (EnemyAI_HakenLeftExists, EnemyAI_BladeRightExists).
AI_PARTNERS = {0x05: {40: 42, 42: 40}, 0x06: {34: 34}, 0x03: {23: 25}, 0x04: {25: 23}, 0x0D: {84: 86}, 0x0E: {86: 84}}
# Per condition: the exact count of the partner, and of the user's own kind besides the user, when the ROM tests one.
AI_PARTNER_COUNTS = {0x06: (1, None), 0x03: (None, 0), 0x04: (1, None), 0x0D: (1, 0), 0x0E: (1, 0)}
# Conditions that never hold: a flag nothing sets, and the table's trailing no-op, which leaves the
# result register as it was.
AI_NEVER = {0x10, 0x13}
ENEMY_ATTACK_THRESHOLD = 0x70
# The property an enemy basic attack's status rolls against (the d3 offsets AbilityEffect_Poison, _Paralyze, _SleepParalyze
# and _SealTech pass: $48 efess, $44 psychic).
ENEMY_ATTACK_PROPERTY = {"poison": "efess", "paralysis": "efess", "sleep": "psychic", "seal": "psychic"}
ENEMY_SKILL_USES = 99
FIELD_EFFECTS = {"heal", "cure_status", "revive", "travel", "set_hp_percent"}
# Effects whose roll or amount reads the user's stat (a modify_stat with a power does not).
STAT_SCALED = {"apply_status", "modify_stat", "instant_defeat"}
# A no-op: a sleeping combatant never acts, so curing its own sleep changes nothing.
NO_EFFECT = {"type": "cure_status", "status": "sleep"}

# Enemy skill effect codes the per-enemy attack routines act on (EnemyAttackOffs).
ENEMY_DAMAGE_CODES = {0x01, 0x20, 0x23, 0x24}
SUMMON_CODES = {0x1E}
MERGE_CODE = 0x1F
STRIP_CODE = 0x27
FEEVE_CODE = 0x0D
BLACK_WAVE_CODES = {0x2A, 0x2C}
# Effect $2A is Zio's Black Wave and $2C the first Zio's (enemy 152, EnemyAttack_Zio3's fifth turn): instant defeat with
# no roll.
WAITING = 23
# Enemies whose attack routine counts turns (EnemyAttackOffs) instead of drawing a slot: the turns' skills in
# order, the last one for every later turn. The fortress Zio of Nurvus (EnemyAttack_Zio): Mag.Barrir, then
# Nightmare, then Black Wave. The first Zio (EnemyAttack_Zio3): Mag.Barrir, two turns with no action, Nightmare,
# his Black Wave, then no action.
SCRIPTED_TURNS = {"zio": [0x6B, 0x53, 0x54], "zio_3": [0x6B, WAITING, WAITING, 0x53, 0x70, WAITING]}
# EnemyInit_Igglanova and EnemyInit_Tower hide the side slots of these enemies' formations; Fission and
# Warning fill them again with the enemy the formation placed there. A FLOATMINE flank starts in view.
FLANK_SUMMONERS = {12, 13, 39, 45}
VISIBLE_FLANK = 44
# Effect $25 (Fract Ooze's Fission, BattleObj_SlugFission): the row's target byte is the enemy and its value
# the count. The routine clears every enemy slot and loads a formation of that many, outside Enemy_Dead
# (loc_2D960 adds the experience and meseta), so the Fract Ooze pays nothing.
SPLIT_CODE = 0x25
# Effect $1F rows name the partner in the target byte (0: none, the enemy changes alone) and the result in the
# value byte: Zol Slugs into a Meta Slug, Arthropod and Wiredine into Life Deleter, Blade Right and Haken Left
# into Twin Arms, Infant Worm alone into a Sand Worm, Profound Darkness into its next form.
# EnemyAttack_FloatMine: Explosion (loc_18478) and Cyanicbomb (loc_1836A) clear the user's fighter slot when
# they end, outside Enemy_Dead, so the user leaves without experience or meseta.
SELF_DESTRUCT_SKILLS = {24, 26}
# Commnd Ball's Detonation (loc_17B5E) clears the fighter slots beside the user after the damage, outside
# Enemy_Dead, so they leave without experience or meseta; the user stays.
REMOVE_BESIDE_SKILLS = {"DETONATION"}
# Reinforce (effect $2B, AbilityEffect_IncreaseStats) adds 20 to every battle stat's current value, so casts stack, the
# byte stats wrapping (add.b).
REINFORCE_CODE = 0x2B
REINFORCE_POWER = 20
REINFORCE_STATS = ["strength", "mental", "agility", "dexterity", "defense", "magic_defense"]
# loc_7F22 refills Enemy_Stats on a form change and keeps the fighter object, so the ambush bit loc_B62A set at the
# Enemy first opening ($EE87, EnemyInit_ProfoundDarkness1) stays until the third form's condition 0x0B (MEGID) fires
# on its first turn.
KEEP_AMBUSH = {133, 134}
# EnemyAttack_DarkForce1, _DarkForce2, _ProfoundDarkness1 and _CarnivorousTree spend the turn the Enemy first round
# gives them ($EE87) on an animation with no ability and no target (measured: no member changes on Dark Force's first
# turn).
OPENING_WAITS = {129, 130, 131, 133}
# Enemy_Dead gives the last Profound Darkness form death object $8B8 (loc_2D954), which goes to the ending without the
# experience and meseta loc_2D960 adds for the others (logged: nothing paid).
UNPAID = {135}
# BattleObj_PsycoWand (loc_3CF60) turns the fortress Zio ($8B) into Zio 2 ($8C) when he is the first enemy, and
# loc_7F22 refills him from Zio 2's record: the wand's use transforms him.
PSYCO_WAND = "psyco_wand"
PSYCO_WAND_FORMS = {0x8B: 0x8C}
# Abilities events write into a character's slots (Event_ReFaze: Megid; Event_Phonon: Phonon; Event_Hijammer,
# Event_Burstroc, Event_PosiBolt: Wren's skills). The events import teaches them with `learn`.
TAUGHT = {"chaz": [("tech", 16)], "demi": [("skill", 17)], "wren": [("skill", 32), ("skill", 14), ("skill", 15)]}
# UpdateCharElems: a shield, headgear or body armor sets its element byte's property to 1 for the wearer.
ARMOR_SLOTS = {"shield", "head", "body"}
# Carnivorous Tree stands up again at full HP whenever it falls (loc_27644).
REVIVES = {129}

STATUSES = [
	{"id": "poison", "name": "Poison", "stacking": "keep", "persists_outside_battle": True},
	{"id": "paralysis", "name": "Paralysis", "action": "cannot_act", "stats_to_one": ["agility", "dexterity"],
		"removes": ["sleep"], "enemy_duration": 1, "stacking": "keep", "counts_toward_defeat": True,
		"persists_outside_battle": True},
	# AbilityEffect_SleepParalyze skips a target already asleep or paralyzed.
	{"id": "sleep", "name": "Sleep", "action": "cannot_act", "stats_to_one": ["agility"], "recover_chance": 50,
		"stacking": "keep", "blocked_by": ["paralysis"]},
	{"id": "seal", "name": "Seal", "blocks_techniques": True, "stacking": "keep", "survives_defeat": True},
	{"id": "defeated", "name": "Defeated"},
]
STATUS_TEXT = {
	"poison": ("{0} is poisoned!", "{0} cannot be poisoned.", "The poison leaves {0}.", "{0} resists the poison.", "{0} is already poisoned."),
	"paralysis": ("{0} is paralyzed!", "{0} cannot be paralyzed.", "{0} can move again.", "{0} resists the paralysis.", "{0} is already paralyzed."),
	"sleep": ("{0} falls asleep!", "{0} cannot be put to sleep.", "{0} wakes up.", "{0} stays awake.", "{0} is already asleep."),
	"seal": ("{0}'s techniques are sealed!", "{0} cannot be sealed.", "{0} can use techniques again.", "{0} resists the seal.", "{0} is already sealed."),
}

# Placeholder game data ids and the imported ids that stand in for them, so the
# placeholder areas, events and journal still refer to data that exists.
PLACEHOLDER_IDS = {
	"fighter": "chaz", "mystic": "alys", "medic": "hahn", "scout": "rune", "engineer": "gryz", "cogwright": "wren",
	"hallow": "tsu", "gear_salve": "repair_kit", "sentinel": "boss_10", "hive": "formation_149",
	"oozes": "formation_210", "crabs": "formation_291", "echoes": "formation_442",
	"reed_skimmer": "hydrofoil", "dune_crawler": "land_rover", "rime_borer": "ice_digger",
	"skimmer_reed": "aero_prism", "dune_horn": "land_rover", "rime_bell": "rykr_ring", "vault_key": "controlkey",
	"lancer": "raja", "harpooner": "kyra", "sunstone": "dynamite", "bulwark": "formation_002", "kites": "formation_003",
	"gill_knife": "hunt_knife", "kelp_cleaver": "stel_sword", "driftwood_buckler": "crbnshield",
	"reef_targe": "titnshield", "lantern_charm": "pennant", "storm_rod": "force_cane", "ward_mantle": "whitemantl",
	"training": "formation_000", "marsh": "formation_001", "warden": "boss_00",
	"tonic": "monomate", "clear_gel": "antidote", "wake_chime": "cure_paral", "second_wind": "moon_dew",
	"spark_flask": "dynamite", "loosen_oil": "dimate", "jolt_pod": "trimate", "homing_shell": "telepipe",
	"waymark_chalk": "escapipe", "sprites": "formation_004", "jelly": "formation_005", "beetles": "formation_006",
	"pupa": "formation_007",
	"copper_blade": "dagger", "ember_rod": "wood_cane", "volley_sling": "boomerang", "tin_cap": "lthr_helm",
	"padded_coat": "lthr_cloth", "rivet_plate": "crbn_suit", "grip_bands": "lthrshield", "calm_charm": "circlet",
	"spark_ring": "lthr_crown", "drift_feather": "lthr_band",
}
START_LINEUP = ["chaz"]


def signed(byte):
	return byte - 256 if byte > 127 else byte


def slug(name):
	return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def unique_ids(names, prefix=""):
	ids, seen = [], Counter()
	for name in names:
		base = prefix + slug(name)
		seen[base] += 1
		ids.append(base if seen[base] == 1 else f"{base}_{seen[base]}")
	return ids


def kosinski(data, pos):
	"""The game's KosDecomp: Kosinski with little-endian descriptor words."""
	out = bytearray()
	word = data[pos] | data[pos + 1] << 8
	pos += 2
	left = 16

	def bit():
		nonlocal word, left, pos
		b = word & 1
		word >>= 1
		left -= 1
		if left == 0:
			word = data[pos] | data[pos + 1] << 8
			pos += 2
			left = 16
		return b

	while True:
		if bit():
			out.append(data[pos])
			pos += 1
			continue
		if not bit():
			count = (bit() << 1 | bit()) + 2
			offset = data[pos] - 0x100
			pos += 1
		else:
			low, high = data[pos], data[pos + 1]
			pos += 2
			offset = ((high & 0xF8) << 5 | low) - 0x2000
			count = (high & 7) + 2
			if high & 7 == 0:
				count = data[pos] + 1
				pos += 1
				if count == 1:
					return bytes(out)
				if count == 2:
					continue
		for _ in range(count):
			out.append(out[offset])


class Rom:
	def __init__(self, path):
		self.data = Path(path).read_bytes()
		if hashlib.sha1(self.data).hexdigest() != ROM_SHA1:
			sys.exit(f"{path}: not the Phantasy Star IV (USA) ROM (SHA1 {ROM_SHA1})")

	def rows(self, offset, count, size):
		return [self.data[offset + i * size:offset + (i + 1) * size] for i in range(count)]

	def word(self, offset):
		return self.data[offset] << 8 | self.data[offset + 1]

	def long(self, offset):
		return self.word(offset) << 16 | self.word(offset + 2)

	def descriptions(self, offset, count, charset):
		"""Texts ended by $FF in the dialogue charset, $FC a new line."""
		texts = []
		for _ in range(count):
			end = self.data.index(0xFF, offset)
			texts.append("".join("\n" if b == 0xFC else charset.get(b, "") for b in self.data[offset:end]))
			offset = end + 1
		return texts

	def names(self, offset, count):
		"""Names ended by $FE or $FF, decoded with the window font."""
		names = []
		for _ in range(count):
			end = offset
			while self.data[end] not in (0xFE, 0xFF):
				end += 1
			names.append("".join(WINDOW_CHARSET[b] for b in self.data[offset:end]).strip())
			offset = end + 1
		return names


def parse_enemy(raw):
	return {
		"hp": raw[0] << 8 | raw[1], "attack_element": raw[2], "attack_status": raw[3], "str": raw[4], "men": raw[5], "agi": raw[6],
		"dex": raw[7], "attack": raw[8] << 8 | raw[9], "defense": raw[10], "magic_defense": raw[11], "props": list(raw[12:26]),
		"conditions": list(raw[28:32]), "condition_abilities": list(raw[32:36]), "slots": list(raw[36:44]),
		"exp": raw[44] << 8 | raw[45], "meseta": raw[46] << 8 | raw[47],
	}


def parse_ability_row(raw):
	"""The 8-byte row of techniques, skills, enemy skills, vehicle skills and combos."""
	return {"effect": raw[0], "stat": raw[1] & 0x7F, "target": raw[2], "value": raw[3], "resist": raw[4], "element": raw[5]}


def parse_character(raw):
	return {
		"profession": raw[0] << 8 | raw[1], "level": raw[2] << 8 | raw[3], "hp": raw[8] << 8 | raw[9], "tp": raw[10] << 8 | raw[11],
		"str": raw[12], "men": raw[13], "agi": raw[14], "dex": raw[15], "props": list(raw[16:30]),
		"equipment": list(raw[30:34]), "techs": [t for t in raw[34:50] if t], "skills": [s for s in raw[50:58] if s],
		"skill_uses": list(raw[58:66]), "exp": raw[4] << 24 | raw[5] << 16 | raw[6] << 8 | raw[7],
	}


def parse_level(raw):
	return {"exp": raw[0] << 24 | raw[1] << 16 | raw[2] << 8 | raw[3], "hp": raw[4] << 8 | raw[5], "tp": raw[6] << 8 | raw[7], "str": raw[8], "men": raw[9], "agi": raw[10],
		"dex": raw[11], "tech": raw[12], "skill": raw[13], "skill_uses": list(raw[14:22])}


def parse_vehicle(raw):
	"""loc_77AE: hit points, the strength byte, mental, agility, dexterity, attack, defense, magic defense, the 14
	properties, the skill bits and the uses of the skills they enable."""
	return {"hp": raw[0] << 8 | raw[1], "str": raw[2], "men": raw[3], "agi": raw[4], "dex": raw[5], "attack": raw[6],
		"defense": raw[7], "magic_defense": raw[8], "props": list(raw[9:23]), "skills": raw[23], "uses": [raw[24], raw[25]]}


def parse_formation(raw):
	"""Awareness, escape rating, drop rate, drop item, count, two group masks, then (enemy, placement)
	pairs. The game reads pairs up to the $FF, not the count byte, which one record overstates."""
	return {"awareness": raw[0], "escape_rating": raw[1], "drop_rate": raw[2], "drop_item": raw[3], "enemies": list(raw[7::2])}


def split_records(data):
	records, start = [], 0
	for i, byte in enumerate(data):
		if byte == 0xFF:
			records.append(data[start:i])
			start = i + 1
	return records


def parse_combo_setups(data, pos):
	"""Per combo a size byte ($80 = ordered) then component codes ended by $FF; codes of 128 and up are skills."""
	setups = []
	for _ in range(COMBO_COUNT):
		size = data[pos] & 0x7F
		ordered = bool(data[pos] & 0x80)
		pos += 1
		codes = []
		while data[pos] != 0xFF:
			codes.append(data[pos])
			pos += 1
		pos += 1
		setups.append({"ordered": ordered, "sequences": [codes[i:i + size] for i in range(0, len(codes), size)]})
	return setups


def load_source(dump_dir, rom_path):
	dump = Path(dump_dir)
	rom = Rom(rom_path)
	enemy_names = rom.names(ENEMY_NAMES, ENEMY_COUNT + ENEMY_SKILL_COUNT)
	item_names = rom.names(ITEM_NAMES, ITEM_COUNT + TECH_COUNT + SKILL_COUNT)
	levels = {}
	for i, character in enumerate(CHARACTERS):
		join = rom.word(LEVEL_TABLE_POINTERS + 6 * i)
		table = rom.long(LEVEL_TABLE_POINTERS + 6 * i + 2)
		levels[character] = {join + 1 + n: parse_level(raw) for n, raw in enumerate(rom.rows(table, 99 - join, 22))}
	formations = json.loads((dump / "formations.json").read_text())
	regular = [parse_formation(slot["raw"]) for bank in ("bank1", "bank2", "bank3", "bank4")
		for slot in formations["slots_by_bank"][bank]]
	techs = json.loads((dump / "techniques.json").read_text())
	charset = {int(code.lstrip("$"), 16): ch for code, ch in json.loads((dump / "charset.json").read_text())["by_code"].items()}
	return {
		"item_descriptions": rom.descriptions(ITEM_DESCRIPTIONS, ITEM_COUNT, charset),
		"enemies": [parse_enemy(r) for r in rom.rows(ENEMY_DATA, ENEMY_COUNT, 48)],
		"enemy_names": [BOSS_NAMES.get(i, name) for i, name in enumerate(enemy_names[:ENEMY_COUNT])],
		"enemy_skills": [parse_ability_row(r) for r in rom.rows(ENEMY_SKILL_DATA, ENEMY_SKILL_COUNT, 8)],
		"enemy_skill_names": enemy_names[ENEMY_COUNT:],
		"items": json.loads((dump / "items.json").read_text()),
		"item_names": item_names[:ITEM_COUNT],
		"techs": [{"effect": t["effect"], "cost": t["tp_cost"], "target": t["targeting"], "value": t["power"],
			"resist": t["resist_stat"], "element": t["element"], "stat": 2} for t in techs],
		"tech_names": item_names[ITEM_COUNT:ITEM_COUNT + TECH_COUNT],
		"skills": [parse_ability_row(r) for r in rom.rows(SKILL_DATA, SKILL_COUNT, 8)],
		"skill_names": item_names[ITEM_COUNT + TECH_COUNT:],
		"characters": [parse_character(r) for r in rom.rows(INITIAL_CHAR_STATS, len(CHARACTERS), 66)],
		"ages": [rom.word(CHARACTER_AGES + 2 * i) for i in range(len(CHARACTERS))],
		"levels": levels,
		"vehicles": [parse_vehicle(r) for r in rom.rows(VEHICLE_DATA, len(VEHICLE_ITEMS), 26)],
		"vehicle_skills": [parse_ability_row(r) for r in rom.rows(VEHICLE_SKILL_DATA, len(VEHICLE_SKILLS), 8)],
		"combos": [parse_ability_row(r) for r in rom.rows(COMBO_DATA, COMBO_COUNT, 8)],
		"combo_setups": parse_combo_setups(rom.data, COMBO_SETUP_DATA),
		"combo_names": rom.names(COMBO_NAMES, COMBO_COUNT),
		"formations": regular,
		"boss_formations": [parse_formation(r) for r in split_records(kosinski(rom.data, BOSS_FORMATION_DATA))],
	}


def element(prop):
	return PROPERTIES[prop - 1] if 1 <= prop <= len(PROPERTIES) else None


def creature_kind(props):
	"""Machines have a mechanical property, spirits a holyword one (they never share both)."""
	if props[11]:
		return "machine"
	if props[7]:
		return "spirit"
	return "living"


def affinities(props):
	"""Damage scales with property / 4; with the divisor at 200 that is 50 x property (normal 2, 100). Every
	property is written: core takes an element left out as the divisor, a property of 4."""
	return {name: props[i] * 50 for i, name in enumerate(PROPERTIES)}


def convert_effect(row, source):
	"""The remake effects for one ROM effect code, or [] when the remake has none.
	source is technique, skill, enemy, vehicle, item, equipment or combo."""
	code = row["effect"]
	value = row["value"]
	combo = source == "combo"
	if code == 0x01 or source == "enemy" and code in ENEMY_DAMAGE_CODES:
		# Effect_DoItem attacks with the item's power as the stat and its value as the bonus (stat_value).
		power = row["item_power"] if source == "item" else value
		physical = row["element"] >= 0x10 or row["resist"] in (5, 6)
		effect = {"type": "physical_damage"} if physical else {"type": "elemental_damage", "element": element(row["element"]) or "physical"}
		# A physical row reads the target's property for its element byte (loc_659E); $10 and up is the user's
		# weapon element (loc_26DA). An enemy's physical-element hit keeps its element, so a vehicle's physical
		# property 1 halves it and Defend halves it.
		if physical and element(row["element"]):
			effect["element"] = element(row["element"])
		elif physical and row["element"] >= 0x10 and source in ("technique", "skill"):
			effect["element"] = "weapon"
		if not combo:
			effect["power"] = power
		if source == "item":
			effect["stat_value"] = value
		return [effect]
	if code in STATUS_EFFECTS:
		return [{"type": "apply_status", "status": STATUS_EFFECTS[code], "threshold": value}]
	if code in STAT_DOWN:
		return [{"type": "modify_stat", "stat": STAT_DOWN[code], "direction": "down", "threshold": value}]
	if code in STAT_UP:
		effect = {"type": "modify_stat", "stat": STAT_UP[code], "direction": "up"}
		if source in ("item", "equipment"):
			# Effect_DoItem: the raise is the piece's power byte, worn or from the bag.
			effect["power"] = row["item_power"]
		return [effect]
	if code == REINFORCE_CODE:
		return [{"type": "modify_stat", "stat": stat, "direction": "up", "power": REINFORCE_POWER, "stacks": True}
			for stat in REINFORCE_STATS]
	if code in CURES:
		return [{"type": "cure_status", "status": CURES[code]}]
	if code == 0x12:
		# The technique heal formula; an item heals with its power byte as the stat and its value byte as the bonus.
		if source == "item":
			return [{"type": "heal", "power": row["item_power"], "stat_value": value}]
		return [{"type": "heal", "power": value}]
	if code in (0x15, 0x16):
		# The battle objects act on any member the menu picks, fallen or not. BattleObj_Rever (Rever, Regen) clears
		# poison, paralysis and sleep and sets HP to a quarter of the maximum (Rever) or all of it (Regen), lowering
		# it too; BattleObj_MoonDew stands the fallen up at a quarter (Moon-Dew) or all (Sol-Dew), and Sol-Dew sets a
		# living member's HP to the maximum; BattleObj_RepairKit (code $16, android target) sets HP to the maximum.
		percent = 25 if code == 0x15 else 100
		revive = {"type": "revive", "power": percent}
		if source == "technique":
			return [dict(revive, living_target=True), {"type": "set_hp_percent", "power": percent}] + [
				{"type": "cure_status", "status": s} for s in ("poison", "paralysis", "sleep")]
		if code == 0x16:
			return [dict(revive, living_target=True), {"type": "set_hp_percent", "power": percent}]
		return [revive]
	if code == 0x19:
		return [{"type": "travel", "to": "town"}]
	if code == 0x1A:
		return [{"type": "travel", "to": "dungeon_exit"}]
	if code == 0x02:
		effect = {"type": "instant_defeat", "threshold": value}
		if element(row["element"]):
			effect["element"] = element(row["element"])
		return [effect]
	if code == 0x17:
		# Medic PW (BattleObj_MedicPw): every human ally, fallen or not, loses every status but seal and the fallen stand
		# up from 0 HP, then the heal of power 0 (measured: a fallen Chaz from 0 to 81, a poisoned Rika +79 and cured).
		return [{"type": "cure_status", "status": s} for s in ("poison", "paralysis", "sleep")] + [
			{"type": "revive", "hp": 0}, {"type": "heal", "power": 0}]
	if code == 0x0F and source == "skill":
		# Ataraxia: wakes every party member, then a heal of power 0.
		return [{"type": "cure_status", "status": "sleep"}, {"type": "heal", "power": 0}]
	if code == FEEVE_CODE and source == "technique":
		# AbilityEffect_ElementResistanceUp writes 1 at $2E + the value byte (11, $39): the low byte of the water
		# property word ($38), the member's own one, which it keeps for good (battles use Character_Stats) under its
		# armor's elements.
		return [{"type": "grant_affinity", "element": element((value - 2) // 2 + 1), "affinity": NEUTRAL_AFFINITY // 2,
			"permanent": True}]
	if code == STRIP_CODE:
		# AbilityEffect_RestoreStats copies every property's own byte over its battle byte: the armor's elements go too.
		return [{"type": "strip_modifiers", "equipment_affinities": True}]
	if source == "enemy" and code in BLACK_WAVE_CODES:
		return [{"type": "instant_defeat", ROLL_ALWAYS: True}]
	return []


def rolled(effect):
	return effect["type"] in ROLLED or effect["type"] == "modify_stat" and effect.get("direction") == "down"


def roll_keys(effects, row, source):
	"""The original's roll (loc_659E, loc_6652): (random 0-63 + the user's stat - the target's resistance stat) times
	the target's property for the row's element, against the hit chance; a row whose resistance stat is 0 always lands.
	The user's stat is a skill row's own, mental for a technique, the power byte for an item; a piece's use_power
	already is its stat."""
	for effect in effects:
		if not rolled(effect) or effect.get(ROLL_ALWAYS):
			continue
		if not row.get("resist"):
			effect.pop("threshold", None)
			effect.pop(ROLL_ELEMENT, None)
			effect[ROLL_ALWAYS] = True
			continue
		effect[ROLL_TARGET_STAT] = ATTACK_STATS[row["resist"]]
		if element(row["element"]):
			effect[ROLL_ELEMENT] = element(row["element"])
		if source in ("skill", "enemy", "vehicle") and row.get("stat") in ATTACK_STATS:
			effect[ROLL_USER_STAT] = ATTACK_STATS[row["stat"]]
		elif source == "technique":
			effect[ROLL_USER_STAT] = "mental"
		elif source == "item":
			effect[ROLL_USER_POWER] = row["item_power"]
	return effects


def with_kinds(effects, row):
	"""Human-only and android-only target codes restrict every effect to that creature kind."""
	kinds = TARGET_KINDS.get(row["target"] & 0x0F)
	if kinds:
		for effect in effects:
			effect.setdefault("kinds", kinds)
	return effects


def targeting(row, effects, source):
	kinds = {e["type"] for e in effects}
	if "travel" in kinds:
		return "all_allies"
	code = row["target"] & 0x0F
	target = TARGETS.get(code, "one_enemy")
	if source == "enemy" and code:
		target = FROM_ENEMY_SIDE.get(target, target)
	if "revive" in kinds and target != "all_allies":
		return "one_fallen_ally"
	return target


def field_use(row, effects, target, source):
	if target not in ("one_ally", "all_allies", "self", "one_fallen_ally"):
		return False
	if not all(e["type"] in FIELD_EFFECTS for e in effects):
		return False
	return source == "item" or row["target"] >> 4 in (2, 3)


def kept_from_discard(entry, item):
	"""Win_ItemActionDiscard refuses an item of type 9 or above (keys, the Eclipse Torch) or one that costs nothing."""
	if item["equip_type"] >= 9 or not item["price"]:
		entry["discardable"] = False
	return entry


def item_row(item):
	return {"effect": item["effect"], "target": item["target"], "value": item["hit_chance"], "item_power": item["power"],
		"resist": item["resist_stat"], "element": item["element"], "stat": 0}


def build_ability(ability_id, name, kind, row, source, cost=None, uses=None):
	effects = roll_keys(with_kinds(convert_effect(row, source), row), row, source)
	if not effects:
		return None
	target = targeting(row, effects, source)
	ability = {"id": ability_id, "name": name, "kind": kind}
	if kind == "technique":
		ability["cost"] = cost
	if kind == "skill":
		ability["uses"] = uses
	ability["target"] = target
	if source in ("technique", "skill") and field_use(row, effects, target, source):
		ability["field"] = True
	# Battle_FillTechList and Battle_FillSkillList skip a row without the in-battle bit ($10 of the target byte): the
	# battle menu never offers Hinas or Ryuka.
	if source in ("technique", "skill") and not row["target"] & 0x10:
		ability["battle"] = False
	# Effect_SetupSkillParams: a skill (the party's, an enemy's, a vehicle's) attacks, heals, rolls and raises with
	# the stat its row names; a technique always with mental. The strength byte (1) is no core stat.
	if source in ("skill", "enemy", "vehicle") and row.get("stat") in ATTACK_STATS and any(
		e["type"] in STAT_SCALED and "power" not in e or e["type"] in ("physical_damage", "elemental_damage", "heal")
		for e in effects):
		ability["attack_stat"] = ATTACK_STATS[row["stat"]]
	ability["effects"] = effects
	return ability


# Battle arithmetic as the ROM does it. Character_Defend runs on the defender's own turn. loc_266C floors every hit at 1,
# a property of 0 included. A critical adds the attack's low byte / 4 (an 8-bit read). Battle_CalculateDamage's
# muls/lsr.w keeps attack x spread in 16 bits. A first-round escape in a Party first opening always works. The enemy
# foe draw (one roll of 0 to 255) weighs the slots front first. AbilityEffect_AgilityUp and DexterityUp add to a byte,
# as AbilityEffect_IncreaseStats does to strength and mental.
# Battle_ProcessRUN runs from the main menu before Battle_OrderTurns: one roll for the party, a failure sets
# Battle_Priority for an enemy-only round, and an escape rating of $F0 or more fails (the menu never greys Run).
# loc_5FB4 rolls a combination's effect with the participants' summed stat. loc_27DE7C stops the combo scan at any
# enemy slot, alive or dead. AbilityEffect_WakeUp sets status bit 7, which the turn start ($EE) and combo scan ($CE)
# skip until Battle_OrderTurns clears it. The effect roll reads the property byte Defend set (loc_659E).
# Character_DamageEnemy takes the larger of the two hands' element properties and Battle_DoAttackEffect runs both
# hands' post-effects; empty hands leave the property 0, so the hit floors at 1.
ROM_ARITHMETIC = {
	"defend_timing": "turn", "immune_min_damage": True, "critical_bonus": "low_byte", "damage_wraparound": True,
	"escape_party_first_round": True,
	"target_weights": {"1": [256], "2": [172, 84], "3": [128, 84, 44], "4": [103, 76, 51, 26], "5": [84, 70, 51, 33, 18]},
	"stat_wraparound": ["strength", "mental", "agility", "dexterity"],
	"run_phase": "party", "escape_forbidden_rating": "fail",
	"combo_roll": "sum", "combo_fallen_enemy": "stops",
	"cured_loses_turn": True, "defend_rolls": True,
	# Character_Attack: a member with no weapon in either hand ($32 = -1) only waits 30 frames (loc_90C0) and ends the turn,
	# so loc_266C never sees a bare hand; Battle_AttackCommand never even takes the command (see convert_ui.py).
	"dual_wield": "both", "unarmed_attack": "none",
}
# DoCharStatsUpdate, per step since the map loaded ($ECE2, $ECE3): on a map whose header sets Field_Poison_Flag a
# poisoned member loses 1 HP every fourth step; a paralyzed one shakes it off on RNG & 7 == 0 from the sixth step and
# surely from the 25th, on every map (loc_57944 tests no flag).
FIELD_STEPS = {"field_poison_every": 4, "field_paralysis": {"from": 6, "chance": 8, "by": 25, "everywhere": True}}
# Win_ItemUseCharListMain clears the item's inventory slot before Win_ItemUsedMsg works out its effect, whoever was
# picked (an android, a fallen member for a Monomate), and Character_DoItem clears a disposable item's slot as the turn
# starts: an item that changes nothing is spent, on a member it cannot reach too.
ITEM_USE = {"consume_when_no_effect": True, "item_no_reach": "consume",
	# Win_TechTargetChar calls SubtractTP before loc_60B32 works out the result, with no reach test (skills: loc_620D2):
	# a field technique or skill on a member it cannot affect is spent with "But there is no effect."
	"field_ability_no_reach": "spend",
	# loc_60C7E: the field menu's Rever gives a member whose dead bit is clear no effect (still spent), while Regen falls
	# through to the heal and fills the member; in battle BattleObj_Rever sets any target's HP to a quarter.
	"field_living_target": "full",
	# Battle_FillItemList lists the member's four worn pieces, then the 40 inventory slots, and Battle_ItemWindow takes any
	# row; Character_DoItem clears a disposable item's slot whatever it does, and one without a battle effect ($24 of the
	# fighter 0) only waits 60 frames (loc_A7F4).
	"battle_any_item": True}
# A macro round only reorders the turns to the macro's sequence and skips a member who cannot act: it never stops on a
# step in trouble, so the auto macro goes on.
MACRO_TROUBLE = {"auto_macro_on_trouble": "continue"}


class Converter:
	def __init__(self, src):
		self.src = src
		self.notes = Counter()
		self.abilities = []
		self.ability_ids = set()
		self.dropped = []

	def add_ability(self, ability):
		if ability["id"] in self.ability_ids:
			return
		self.ability_ids.add(ability["id"])
		self.abilities.append(ability)

	def convert(self):
		src = self.src
		self.basic_attacks()
		self.tech_ids = dict(zip(range(1, TECH_COUNT + 1), unique_ids(src["tech_names"])))
		self.skill_ids = dict(zip(range(1, SKILL_COUNT + 1), unique_ids(src["skill_names"])))
		taken = set(self.tech_ids.values())
		for index, ability_id in self.skill_ids.items():
			if ability_id in taken:
				self.skill_ids[index] = ability_id + "_skill"
		skill_uses = self.skill_uses()
		self.party_abilities = {}
		for index, row in enumerate(src["techs"], 1):
			ability = build_ability(self.tech_ids[index], src["tech_names"][index - 1], "technique", row,
				"technique", cost=row["cost"])
			self.keep_party_ability(("tech", index), ability, src["tech_names"][index - 1])
		for index, row in enumerate(src["skills"], 1):
			name = src["skill_names"][index - 1]
			ability = build_ability(self.skill_ids[index], name, "skill", row, "skill",
				uses=max(1, min(99, skill_uses.get(index, 1))))
			self.keep_party_ability(("skill", index), ability, name)
		self.enemy_skill_ids = dict(zip(range(1, ENEMY_SKILL_COUNT + 1), unique_ids(src["enemy_skill_names"], "enemy_")))
		self.items = self.convert_items()
		self.equipment = self.convert_equipment()
		party = self.convert_party()
		enemies = self.convert_enemies()
		combos = self.convert_combos(party)
		return {
			# Battle_OrderTurns queues one side for one round; the inn's DoCharRecovery clears the death
			# bits; Battle_AndroidRecover stands a fallen android up with 1 HP after a win or an escape.
			# Battle_CalculateDamage multiplies by the property and divides by 4, so affinities at 50 x property
			# over 200; ability resistance stat 7 (every elemental damage row) is the target's magic defense.
			# loc_B62A sets the ambush bit on every enemy after an Enemy first opening. Character_Defend sets only the
			# physical property to 1, and every enemy physical hit carries that element: Defend reaches physical alone.
			"rules.json": {"ambush_opening": "enemy_first", "surprise_rounds": 1, "rest_revives": True, "machine_recover_hp": 1,
				"affinity_divisor": AFFINITY_DIVISOR, "neutral_affinity": NEUTRAL_AFFINITY, "defend_affinity": DEFEND_AFFINITY,
				"defend_elements": ["physical"], "magic_defense": True, "elements": PROPERTIES,
				# The ROM's normal property is 2 (100 over 200): an elemental hit reads weak or resisted against it.
				EFFECTIVENESS_BASELINE[0]: EFFECTIVENESS_BASELINE[1], **ROM_ARITHMETIC, **FIELD_STEPS, **ITEM_USE, **MACRO_TROUBLE},
			"statuses.json": {"statuses": STATUSES},
			"abilities.json": {"abilities": self.abilities},
			"items.json": {"items": self.items},
			"equipment.json": {"equipment": self.equipment},
			"party.json": party,
			"enemies.json": enemies,
			"combos.json": {"combos": combos},
			"difficulties.json": {"difficulties": [{"id": "original", "name": "Original"}]},
		}

	def keep_party_ability(self, key, ability, name):
		if ability is None:
			self.dropped.append(name)
			return
		self.party_abilities[key] = ability["id"]
		self.add_ability(ability)

	def basic_attacks(self):
		plain = [{"type": "physical_damage", "power": 0}]
		self.add_ability({"id": "attack", "name": "ATTACK", "kind": "attack", "target": "one_enemy", "effects": plain})
		# loc_280A: a vehicle's ATTAC takes the target's energy property as the factor.
		self.add_ability({"id": "vehicle_attack", "name": "ATTACK", "kind": "attack", "target": "one_enemy",
			"effects": [dict(plain[0], element="energy")]})
		self.add_ability({"id": "enemy_attack", "name": "ATTACK", "kind": "attack", "target": "one_enemy", "effects": plain})

	def attack_ability(self, prefix, target, post_effect=0, threshold=0, element_byte=0, roll=None, enemy=False):
		"""A basic attack with the weapon's or enemy's effect after the hit: a status, or death on a weapon. A weapon's
		roll is its own (roll: the piece's resistance, element and power bytes); an enemy's is loc_6640's: strength
		byte against strength byte, times the target's property AbilityEffect_* names in d3."""
		ability_id = prefix + ("_all" if target == "all_enemies" else "")
		effects = [{"type": "physical_damage", "power": 0}]
		status = STATUS_EFFECTS.get(post_effect)
		if status:
			ability_id += f"_{status}_{threshold}"
			effects.append({"type": "apply_status", "status": status, "threshold": threshold})
		elif post_effect == 0x02:
			death = convert_effect({"effect": 0x02, "value": threshold, "element": element_byte}, "item")[0]
			ability_id += f"_death_{threshold}" + (f"_{death['element']}" if "element" in death else "")
			effects.append(death)
		if roll is not None and len(effects) > 1:
			roll_keys(effects, dict(roll, effect=post_effect, stat=0), "item")
			ability_id += "_" + "_".join(str(roll[k]) for k in ("resist", "element", "item_power"))
		elif enemy and len(effects) > 1:
			effects[1].update({ROLL_USER_STAT: "strength", ROLL_TARGET_STAT: "strength", ROLL_ELEMENT: ENEMY_ATTACK_PROPERTY[status]})
		if ability_id not in self.ability_ids:
			self.add_ability({"id": ability_id, "name": "ATTACK", "kind": "attack", "target": target, "effects": effects})
		return ability_id

	def skill_uses(self):
		"""Uses of each skill when its earliest learner gets it; skill uses grow with level in the ROM."""
		uses = {}
		for name, character in zip(CHARACTERS, self.src["characters"]):
			slots = list(character["skills"])
			for i, skill in enumerate(slots):
				uses.setdefault(skill, []).append((character["level"], character["skill_uses"][i]))
			for level, record in sorted(self.src["levels"][name].items()):
				if record["skill"]:
					slots.append(record["skill"])
					uses.setdefault(record["skill"], []).append((level, record["skill_uses"][len(slots) - 1]))
		return {skill: min(entries)[1] for skill, entries in uses.items()}


	def convert_items(self):
		items = []
		self.item_ids = {}
		ids = unique_ids(self.src["item_names"])
		for item, name, item_id in zip(self.src["items"], self.src["item_names"], ids):
			key = item["equip_type"] in KEY_ITEM_TYPES
			if not (item["equip_type"] == 8 or key) or name == "NOTHING":
				continue
			row = item_row(item)
			effects = with_kinds(convert_effect(row, "item"), row)
			if key and effects:
				# A key item with a battle use (the Eclipse Torch): Character_DoItem disposes of type 8 alone.
				entry = {"id": item_id, "name": name, "target": targeting(row, effects, "item"), "consumed": False,
					"effects": effects}
				items.append(kept_from_discard(entry, item))
				self.item_ids[item["index"]] = item_id
				continue
			if not effects and (key or not item["effect"]):
				# Key items, souvenirs and items with no battle effect: core's key items, which have no effects.
				entry = {"id": item_id, "name": name, "target": "self"}
				items.append(kept_from_discard(entry, item))
				self.item_ids[item["index"]] = item_id
				self.notes["key items and items with no battle effect"] += 1
				continue
			if not effects:
				self.dropped.append(name)
				continue
			target = targeting(row, effects, "item")
			entry = {"id": item_id, "name": name, "target": target}
			if field_use(row, effects, target, "item"):
				entry["field"] = True
			entry["effects"] = effects
			items.append(kept_from_discard(entry, item))
			self.item_ids[item["index"]] = item_id
		return items

	def convert_equipment(self):
		equipment = []
		self.equipment_ids = {}
		self.categories = {}
		ids = unique_ids(self.src["item_names"])
		# EquipItemTypeJmpTbl: 1 and 2 one-handed weapons, 3 and 4 two-handed (the left hand is emptied), 5 shields.
		slots = {1: "weapon", 2: "weapon", 3: "weapon", 4: "weapon", 5: "shield", 6: "head", 7: "body"}
		for item, name, item_id in zip(self.src["items"], self.src["item_names"], ids):
			if item["equip_type"] not in slots or name == "NOTHING":
				continue
			users = item["used_by"]
			category = "_".join(users) if users else "nobody"
			for user in users:
				self.categories.setdefault(user, [])
				if category not in self.categories[user]:
					self.categories[user].append(category)
			entry = {"id": item_id, "name": name, "slot": slots[item["equip_type"]], "category": category}
			if item["equip_type"] in (3, 4):
				entry["hands"] = 2
			# ModStatsUpdate_*: attack is strength plus the strength and attack bonuses, defense agility plus the
			# agility and defense bonuses, magic defense mental plus the mental and magic-defense bonuses.
			# Core's attack stat is strength plus every worn piece's attack bonus (the Algo Ring's 2 too).
			bonus = {
				"strength": signed(item["str_bonus"]),
				WEAPON_ATTACK_BONUS: signed(item["attack_bonus"]),
				"mental": signed(item["men_bonus"]),
				"agility": signed(item["agi_bonus"]),
				"dexterity": signed(item["dex_bonus"]),
				"defense": signed(item["agi_bonus"]) + signed(item["defense_bonus"]),
				"magic_defense": signed(item["men_bonus"]) + signed(item["mdef_bonus"]),
			}
			stats = {k: v for k, v in bonus.items() if v}
			if stats:
				entry["stats"] = stats
			# A physical armor element is left out: Battle_RestoreStatsAtTurnEnd copies the innate physical property
			# back over the armor's 1 when the first round ends.
			if entry["slot"] in ARMOR_SLOTS and element(item["attack_element"]) and item["attack_element"] != PHYSICAL:
				# UpdateCharElems writes property 1 for the armor's element whatever the wearer's own is.
				entry["affinities"] = {element(item["attack_element"]): {"set": NEUTRAL_AFFINITY // 2}}
			if entry["slot"] == "weapon":
				if item["attack_element"]:
					entry["element"] = element(item["attack_element"])
				target = "all_enemies" if item["equip_type"] in (2, 4) else "one_enemy"
				post = item["post_effect"]
				if target != "one_enemy" or post in STATUS_EFFECTS or post == 0x02:
					# Effect_DoPhysicalAttack rolls a weapon's effect with its power byte against the stat its resistance
					# byte names, times the target's property for its element byte.
					entry["attack"] = self.attack_ability("attack", target, post, item["hit_chance"], item["element"],
						roll={"resist": item["resist_stat"], "element": item["element"], "item_power": item["power"]})
			if item["effect"]:
				# Character_DoItem casts the piece's row through the Item command, without using it up.
				row = item_row(item)
				use = build_ability("use_" + item_id, name, "skill", row, "equipment", uses=ENEMY_SKILL_USES)
				if use and item_id == PSYCO_WAND:
					use["effects"].append({"type": "transform"})
				if use:
					self.add_ability(use)
					entry["use"] = use["id"]
					# Any member uses a piece, worn or from the bag (Character_DoItem looks in the user's equipment,
					# then the inventory), and Effect_DoItem attacks, heals and rolls with the piece's power byte as
					# the user's stat and its value byte as the bonus.
					entry["use_from_bag"] = True
					entry["use_power"] = min(999, item["power"])
				else:
					self.notes["equipment use effects with no remake effect"] += 1
			equipment.append(kept_from_discard(entry, item))
			self.equipment_ids[item["index"]] = item_id
		return equipment

	def skill_use_tables(self, name, character):
		"""Each skill slot's maximum uses by level (the eight bytes after a level row's skill byte, which the level-up
		writes into max_skill_uses), keyed by the skill in the slot: the starting skills, then the ones the rows teach,
		then the ones events write into the next slots (Event_Hijammer skills+4, Event_Burstroc +5, Event_PosiBolt +6,
		Event_Phonon +5). A row's 0 for a held skill (Seth's misaligned level 99 row) keeps the uses before it."""
		slots = list(character["skills"])
		slots += [r["skill"] for _, r in sorted(self.src["levels"][name].items()) if r["skill"]]
		slots += [index for kind, index in TAUGHT.get(name, []) if kind == "skill"]
		rows = [(character["level"], character["skill_uses"])]
		rows += [(level, r["skill_uses"]) for level, r in sorted(self.src["levels"][name].items())]
		tables = {}
		for slot, skill in enumerate(slots[:8]):
			ability = self.party_abilities.get(("skill", skill))
			if not ability:
				continue
			table = []
			for level, uses in rows:
				if uses[slot] and (not table or table[-1][1] != uses[slot]):
					table.append([level, min(99, uses[slot])])
			if table:
				tables[ability] = table
		return tables

	def level_tables(self, name, character):
		"""The ROM's per-level rows (CharLevelTablePtrs: the total experience a level needs, then the stats at it),
		as level_stats from level 1 and experience_table totals from level 2. Below the join level, which the
		character never is, the rows repeat the join stats and the totals rise evenly to the character's starting
		experience (InitialCharStats), so a member joins with the ROM's cost to its next level."""
		join, rows = character["level"], self.src["levels"][name]
		stats = []
		for level in range(1, 100):
			r = character if level <= join else rows[level]
			stats.append({"hp": max(1, r["hp"]), "tp": r["tp"], "strength": r["str"], "mental": r["men"],
				"agility": r["agi"], "dexterity": r["dex"], "defense": r["agi"], "magic_defense": r["men"]})
		# BattleResults_LevelUpStats (loc_420C) ends the window after the HP line when a row teaches nothing and its TP is
		# 0, so maximum TP keeps its value when HP changed: the rows must not tell the two apart from the join level.
		hp, tp = character["hp"], character["tp"]
		for level in range(join + 1, 100):
			r = rows[level]
			if r["tech"] or r["skill"] or r["tp"] or r["hp"] == hp:
				tp = r["tp"]
			hp = r["hp"]
			if tp != r["tp"]:
				sys.exit(f"{name}: level {level} keeps maximum TP {tp}, not the row's {r['tp']}")
		totals = [character["exp"] * (level - 1) // max(1, join - 1) for level in range(2, join + 1)]
		totals += [rows[level]["exp"] for level in range(join + 1, 100)]
		if any(t <= 0 for t in totals) or any(a >= b for a, b in zip(totals, totals[1:])):
			sys.exit(f"{name}: the experience totals do not rise")
		return stats, totals

	def convert_party(self):
		characters = []
		for name, character in zip(CHARACTERS, self.src["characters"]):
			level_stats, experience = self.level_tables(name, character)
			known = [self.party_abilities[("tech", t)] for t in character["techs"] if ("tech", t) in self.party_abilities]
			known += [self.party_abilities[("skill", s)] for s in character["skills"] if ("skill", s) in self.party_abilities]
			known = list(dict.fromkeys(known))
			learns = []
			for level, record in sorted(self.src["levels"][name].items()):
				for key in (("tech", record["tech"]), ("skill", record["skill"])):
					ability = self.party_abilities.get(key)
					if not key[1] or not ability or ability in known or any(l["ability"] == ability for l in learns):
						continue
					if level > 50:
						self.notes["learned after level 50"] += 1
						continue
					learns.append({"level": level, "ability": ability})
			entry = {"id": name, "name": name.capitalize(), "level_stats": level_stats, "experience_table": experience,
				"basic_attack": "attack", "abilities": known}
			skill_uses = self.skill_use_tables(name, character)
			if skill_uses:
				entry[SKILL_USES] = skill_uses
			if learns:
				entry["learns"] = learns
			taught = [self.party_abilities[k] for k in TAUGHT.get(name, []) if k in self.party_abilities]
			taught = [a for a in taught if a not in known and all(l["ability"] != a for l in learns)]
			if taught:
				entry["teachable"] = taught
			if character["profession"] == PROFESSION_ANDROID:
				entry["kind"] = "machine"
			age = self.src["ages"][CHARACTERS.index(name)]
			entry["profile"] = [{"key": "ui.status.profile.profession", "value": f"ui.profession.{character['profession']}"},
				{"key": "ui.status.profile.age", "value": age or "ui.status.profile.age_none"}]
			props = character["props"]
			if any(props[p - 1] for p in DEATH_PROPERTIES):
				entry["vulnerable"] = True
			if affinities(props):
				entry["affinities"] = affinities(props)
			entry["equip"] = self.categories.get(name, [])
			# Right hand, left hand, head, body.
			start, used, hands = [], set(), 0
			for item in character["equipment"]:
				piece = next((e for e in self.equipment if e["id"] == self.equipment_ids.get(item)), None)
				if not piece or piece["category"] not in entry["equip"]:
					continue
				if piece["slot"] in ("weapon", "shield"):
					if hands + piece.get("hands", 1) > 2:
						continue
					hands += piece.get("hands", 1)
				elif piece["slot"] in used:
					continue
				start.append(piece["id"])
				used.add(piece["slot"])
			if start:
				entry["equipment"] = start
			characters.append(entry)
		self.name_byte_raises(characters)
		vehicles = []
		for item, vehicle in zip(VEHICLE_ITEMS, self.src["vehicles"]):
			abilities = []
			for bit, (skill_name, row) in enumerate(zip(VEHICLE_SKILLS, self.src["vehicle_skills"])):
				if not vehicle["skills"] >> bit & 1:
					continue
				uses = vehicle["uses"][len([b for b in range(bit) if vehicle["skills"] >> b & 1])]
				ability = build_ability("vehicle_" + slug(skill_name), skill_name, "skill", row, "vehicle",
					uses=max(1, min(99, uses)))
				if ability is None:
					self.dropped.append(skill_name)
					continue
				self.add_ability(ability)
				abilities.append(ability["id"])
			entry = {"id": unique_ids(self.src["item_names"])[item - 1], "name": self.src["item_names"][item - 1], "stats": {
				"hp": vehicle["hp"], "tp": 0, "strength": vehicle["str"], ENEMY_ATTACK: vehicle["attack"], "mental": vehicle["men"],
				"agility": vehicle["agi"], "dexterity": vehicle["dex"], "defense": vehicle["defense"],
				"magic_defense": vehicle["magic_defense"]}, "basic_attack": "vehicle_attack", "abilities": abilities}
			if affinities(vehicle["props"]):
				entry["affinities"] = affinities(vehicle["props"])
			vehicles.append(entry)
		# The new game's Macro_Data (loc_44592): macro A holds Chaz's ATTACK, and Event_AddMacro adds Alys's when she joins
		# in the opening, before the first battle; the lineup starts with both here, so A holds both.
		lineup = ["chaz", "alys"]
		return {"characters": characters, "vehicles": vehicles, "lineup": lineup, "inventory": {},
			"macros": [{"name": "A", "steps": [{"member": m, "command": "attack"} for m in lineup]}]}

	def name_byte_raises(self, characters):
		"""A party skill whose row names stat code 0 reads offset 0 of the user's stat block (AbilityStatsOffs), the
		first letter of the character's name in window codes (A is 1): Hahn's Vision raises dexterity by 8. Names do
		not change, so a skill with one learner raises by a fixed amount."""
		for index, row in enumerate(self.src["skills"], 1):
			ability_id = self.party_abilities.get(("skill", index))
			if row["stat"] != 0 or not ability_id:
				continue
			learners = [c["id"] for c in characters if ability_id in c["abilities"] or any(l["ability"] == ability_id for l in c.get("learns", []))]
			ability = self.ability(ability_id)
			raises = [e for e in ability["effects"] if e["type"] == "modify_stat" and e.get("direction") == "up" and "power" not in e]
			if len(learners) != 1 or not raises:
				continue
			for effect in raises:
				effect["power"] = ord(learners[0][0].upper()) - ord("A") + 1
			ability.pop("attack_stat", None)

	def enemy_skill(self, skill, index):
		"""The ability id an enemy slot names. A summon the enemy has nothing to call up for is a wait."""
		code = self.src["enemy_skills"][skill - 1]["effect"]
		if code in SUMMON_CODES and index not in self.summons:
			skill = WAITING
		ability_id = self.enemy_skill_ids[skill]
		if ability_id not in self.ability_ids:
			row = self.src["enemy_skills"][skill - 1]
			name = self.src["enemy_skill_names"][skill - 1]
			own = {"id": ability_id, "name": name, "kind": "skill", "uses": ENEMY_SKILL_USES, "target": "self"}
			if row["effect"] in SUMMON_CODES:
				ability = dict(own, effects=[{"type": "summon"}])
			elif row["effect"] == SPLIT_CODE:
				ability = dict(own, effects=[{"type": "split", "count": max(2, min(8, row["value"]))}])
			elif row["effect"] == MERGE_CODE:
				ability = dict(own, effects=[{"type": "merge" if row["target"] else "transform"}])
			else:
				ability = build_ability(ability_id, name, "skill", row, "enemy", uses=ENEMY_SKILL_USES)
				if ability and skill in SELF_DESTRUCT_SKILLS:
					ability["effects"].append({"type": "self_destruct", "rewards": False})
				if ability and name in REMOVE_BESIDE_SKILLS:
					ability["effects"].append({"type": "remove_beside", "rewards": False})
			if ability is None:
				# The turn is still spent, so the slot keeps its share of the enemy's turns.
				ability = {"id": ability_id, "name": name, "kind": "skill", "uses": ENEMY_SKILL_USES, "target": "self",
					"effects": [dict(NO_EFFECT)]}
				self.notes["enemy skills that do nothing (Waiting, Mag.Barrir, Casting)"] += 1
			self.add_ability(ability)
		return ability_id

	def hidden_flanks(self, formation):
		"""The side enemies EnemyInit_Igglanova and EnemyInit_Tower hide at the start, or None."""
		enemies = formation["enemies"]
		if len(enemies) != 3 or enemies[1] not in FLANK_SUMMONERS or enemies[0] != enemies[2]:
			return None
		if enemies[1] in (39, 45) and enemies[2] == VISIBLE_FLANK:
			return None
		return enemies[0]

	def convert_enemies(self):
		src = self.src
		enemies = []
		ids = unique_ids(src["enemy_names"])
		self.enemy_ids = {i: enemy_id for i, (enemy_id, name) in enumerate(zip(ids, src["enemy_names"])) if name != "NOTHING"}
		self.summons = {}
		for formation in src["formations"] + src["boss_formations"]:
			flank = self.hidden_flanks(formation)
			if flank is not None:
				self.summons.setdefault(formation["enemies"][1], flank)
		for index, (enemy, name) in enumerate(zip(src["enemies"], src["enemy_names"])):
			if index not in self.enemy_ids:
				continue
			enemy_id = self.enemy_ids[index]
			attack = "enemy_attack"
			if enemy["attack_status"] in STATUS_EFFECTS:
				attack = self.attack_ability("enemy_attack", "one_enemy", enemy["attack_status"], ENEMY_ATTACK_THRESHOLD,
					enemy=True)

			def slot(skill):
				return attack if skill == 0 else self.enemy_skill(skill, index)

			slots = [slot(s) for s in enemy["slots"]]
			overrides = []
			if enemy_id in SCRIPTED_TURNS:
				# The first turn's skill fills the slots; each later turn is an after_turns override, latest first.
				turns = [slot(s) for s in SCRIPTED_TURNS[enemy_id]]
				slots = [turns[0]] * 8
				# A turn that repeats the one before it needs no override of its own.
				overrides = [{"when": "after_turns", "turns": n, "ability": turns[n]} for n in range(len(turns) - 1, 0, -1)
					if turns[n] != turns[n - 1]]
				enemy = dict(enemy, conditions=[0] * 4)
			fusion = {}
			for condition, skill in zip(enemy["conditions"], enemy["condition_abilities"]):
				if condition == 0:
					break
				if condition in AI_NEVER:
					self.notes["AI conditions that never hold in the original"] += 1
					continue
				row = src["enemy_skills"][skill - 1] if skill else None
				if row and row["effect"] == MERGE_CODE:
					fusion = {"partner": row["target"], "result": row["value"]}
				override = {"when": AI_CONDITIONS.get(condition)}
				if condition in AI_PARTNERS and index in AI_PARTNERS[condition]:
					partner = {"when": "ally_present", "enemy": self.enemy_ids[AI_PARTNERS[condition][index]]}
					partner_count, own_count = AI_PARTNER_COUNTS.get(condition, (None, None))
					if partner_count is not None:
						partner.update(count=partner_count, compare="exactly")
					override = partner
					if own_count is not None:
						override = {"all": [partner, {"when": "ally_present", "enemy": enemy_id, "count": own_count, "compare": "exactly"}]}
				if "all" not in override and override["when"] is None:
					self.notes["AI conditions with no remake condition"] += 1
					continue
				override["ability"] = slot(skill)
				# A repeat of an earlier entry never fires: the earlier one is checked first.
				if override not in overrides:
					overrides.append(override)
			if index in OPENING_WAITS:
				overrides.insert(0, {"when": FIRST_TURN, "ability": slot(WAITING)})
			abilities = list(dict.fromkeys(a for a in slots + [o["ability"] for o in overrides] if a != attack))
			entry = {"id": enemy_id, "name": name, "stats": {
				"hp": max(1, enemy["hp"]), "tp": 0, "strength": enemy["str"], ENEMY_ATTACK: min(999, enemy["attack"]), "mental": enemy["men"],
				"agility": enemy["agi"], "dexterity": enemy["dex"], "defense": enemy["defense"]},
				"basic_attack": attack}
			if enemy["magic_defense"]:
				entry["stats"]["magic_defense"] = enemy["magic_defense"]
			if element(enemy["attack_element"]):
				# Record byte 2: the basic attack reads the target's property for it (physical, energy, electric).
				entry["attack_element"] = element(enemy["attack_element"])
			if abilities:
				entry["abilities"] = abilities
			if affinities(enemy["props"]):
				entry["affinities"] = affinities(enemy["props"])
			entry["slots"] = slots
			if overrides:
				entry["overrides"] = overrides
			entry["experience"] = 0 if index in UNPAID else enemy["exp"]
			entry["currency"] = 0 if index in UNPAID else enemy["meseta"]
			kind = creature_kind(enemy["props"])
			if kind != "living":
				entry["kind"] = kind
			if any(enemy["props"][p - 1] for p in DEATH_PROPERTIES):
				entry["vulnerable"] = True
			effects = {e["type"]: e for a in abilities if a in self.ability_ids for e in self.ability(a)["effects"]}
			if "summon" in effects:
				entry["summons"] = self.enemy_ids[self.summons[index]]
			if "split" in effects:
				row = next(src["enemy_skills"][s - 1] for s in enemy["slots"] + enemy["condition_abilities"]
					if s and src["enemy_skills"][s - 1]["effect"] == SPLIT_CODE)
				entry["splits_into"] = self.enemy_ids[row["target"]]
			if fusion and not fusion["partner"]:
				entry["transforms_into"] = self.enemy_ids[fusion["result"]]
			elif fusion:
				entry["merges_into"] = self.enemy_ids[fusion["result"]]
				if fusion["partner"] != index:
					entry["merges_with"] = self.enemy_ids[fusion["partner"]]
			# A Profound Darkness form that falls before its turn ends the battle (Enemy_Dead gives PD1 and PD2 Dark
			# Force's death object, loc_2D954; measured), so no form has a next_form: the next form comes from NOTHING.
			if index in KEEP_AMBUSH:
				entry[KEEPS_AMBUSH] = True
			if index in PSYCO_WAND_FORMS:
				entry["transforms_into"] = self.enemy_ids[PSYCO_WAND_FORMS[index]]
			enemies.append(entry)
		encounters = []
		for prefix, width, formations in (("formation_", 3, src["formations"]), ("boss_", 2, src["boss_formations"])):
			for number, formation in enumerate(formations):
				listed = formation["enemies"]
				members = [self.enemy_ids.get(e) for e in listed]
				if not members or None in members:
					self.notes["formations naming an unused enemy slot"] += 1
					continue
				if self.hidden_flanks(formation) is not None:
					# The flanks start free (null places), so the summoner fills either side.
					members = [None, members[1], None]
				entry = {"id": f"{prefix}{number:0{width}d}", "enemies": members,
					"awareness": formation["awareness"], "escape_rating": formation["escape_rating"]}
				if REVIVES & set(listed):
					entry["replace_fallen"] = True
				# The drop roll compares signed bytes, so a rate of 128 or more never drops.
				if 0 < formation["drop_rate"] < 128:
					if formation["drop_item"] in self.item_ids:
						entry["drop"] = {"item": self.item_ids[formation["drop_item"]], "rate": formation["drop_rate"]}
					elif formation["drop_item"] in self.equipment_ids:
						entry["drop"] = {"equipment": self.equipment_ids[formation["drop_item"]], "rate": formation["drop_rate"]}
						self.notes["drops of equipment"] += 1
				encounters.append(entry)
		return {"enemies": enemies, "encounters": encounters}

	def ability(self, ability_id):
		return next(a for a in self.abilities if a["id"] == ability_id)

	def convert_combos(self, party):
		known = {}
		for character in party["characters"]:
			known[character["id"]] = set(character["abilities"]) | {l["ability"] for l in character.get("learns", [])} \
				| set(character.get("teachable", []))

		def castable(components, used=frozenset()):
			if not components:
				return True
			return any(components[0] in abilities and castable(components[1:], used | {c})
				for c, abilities in known.items() if c not in used)

		combos, sets = [], set()
		for row, name, setup in zip(self.src["combos"], self.src["combo_names"], self.src["combo_setups"]):
			# loc_5FB4: the combo row's resistance stat and element, as other rows roll.
			effects = roll_keys(convert_effect(row, "combo"), row, "combo")
			if not effects:
				self.dropped.append(name)
				continue
			result = {"id": "combo_" + slug(name), "name": name, "kind": "combo", "target": TARGETS[row["target"]],
				"effects": effects}
			recipes = []
			for sequence in setup["sequences"]:
				components = [self.party_abilities.get(("skill", c - 128) if c >= 128 else ("tech", c)) for c in sequence]
				key = tuple(sorted(str(c) for c in components))
				# A further order of a recipe already written (Destruct: Deban first, the other three in any order).
				same = next((r for r in recipes if tuple(sorted(r["abilities"])) == key), None)
				if same and setup["ordered"] and components != same["abilities"]:
					order = [same["abilities"].index(c) for c in components]
					if order not in same.setdefault(COMBO_ORDERS, []):
						same[COMBO_ORDERS].append(order)
					continue
				if None in components or key in sets:
					continue
				if not castable(components):
					self.notes["combo recipes no character set can cast"] += 1
					continue
				sets.add(key)
				recipe = {"id": slug(name) + (f"_{len(recipes) + 1}" if recipes else ""), "abilities": components}
				if setup["ordered"] and len(components) < 4:
					recipe["ordered"] = True
				recipe["result"] = result["id"]
				recipes.append(recipe)
			if recipes:
				self.add_ability(result)
				combos += recipes
		# Longer recipes first: the remake takes the first recipe whose components match.
		combos.sort(key=lambda r: -len(r["abilities"]))
		return combos


# The field menu's technique and skill refusals and outcome in the cartridge's words: the member's name, then the
# label's string (loc_5FF98's messages, Win_TechMessage / Win_SkillMessage), its lines kept. WinTiles_NoEffectString
# is at $2AA9AC. The HP and TP letters ($78 $79, $7A $79) print between runs of window characters.
FIELD_TEXT = {
	"field.user_paralyzed": ("loc_2AA866", "{0}"),
	"field.user_down": ("loc_2AA876", "{0}"),
	"field.not_enough_tp": ("loc_2AA8D2", ""),
	"field.no_uses_left": ("loc_2AAA26", ""),
	"field.no_effect": ("loc_2AA9AC", ""),
	# A technique or skill on Demi or Wren that heals the living (loc_60B32: WinTiles_NoEffectAndroidStr).
	"field.no_effect.machine": ("loc_2AA9C6", ""),
	# A battle-only item used from the menu: loc_5C1E0's default, the name, ` is used!`, `But nothing happened.`.
	"field.not_usable_here": ("loc_2AA0FC", "{0}"),
}


# loc_5C1E0's table (loc_5C2EA): USE on one of these items in the field prints the item's own line in place of
# "<name> is used! But nothing happened.", and none of them is used up. By ROM item id.
USE_LINES = {0x39: "loc_2AA17E", 0x8A: "loc_2AA1A8", 0x8B: "loc_2AA1D2", 0x8C: "loc_2AA8BC", 0x8D: "loc_2AA200", 0x8E: "loc_2AA22E",
	0x8F: "loc_2AA25C", 0x94: "loc_2AA28C", 0x95: "loc_2AA2AA", 0x96: "loc_2AA2C8", 0x97: "loc_2AA2C8", 0x98: "loc_2AA2C8"}


def use_lines(rom, ids):
	"""The sample's ui.items.use_line.ID for the items of USE_LINES the import keeps."""
	sys.path.insert(0, str(Path(__file__).resolve().parent))
	from convert_text import rom_label_strings  # noqa: PLC0415

	return {f"ui.items.use_line.{ids[index - 1]}": "\n".join(p.strip() for p in rom_label_strings(rom, label))
		for index, label in USE_LINES.items() if index - 1 < len(ids)}


def field_words(rom):
	sys.path.insert(0, str(Path(__file__).resolve().parent))
	from convert_text import rom_label_strings  # noqa: PLC0415

	words = {}
	for key, (label, name) in FIELD_TEXT.items():
		parts = rom_label_strings(rom, label)
		if label == "loc_2AA8D2":
			parts = [parts[0] + "TP" + parts[1]]
		words[key] = name + parts[0] + "".join("\n" + p for p in parts[1:])
	return words


def text_table(statuses, field=None):
	placeholder = json.loads((REPO / "core/data/text_en.json").read_text())["text"]
	text = {k: v for k, v in placeholder.items() if not k.startswith("status.")}
	text.update(field or {})
	kinds = ("applied", "immune", "removed", "resisted", "unchanged")
	for status in statuses:
		if status["id"] in STATUS_TEXT:
			for kind, template in zip(kinds, STATUS_TEXT[status["id"]]):
				if kind != "unchanged" or status.get("stacking") == "keep":
					text[f"status.{status['id']}.{kind}"] = template
	return {"text": text}


def write_json(path, value):
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(json.dumps(value, indent="\t", ensure_ascii=False) + "\n", encoding="utf-8")


QUOTED_ID = re.compile(r'"(' + "|".join(PLACEHOLDER_IDS) + r')"')


def replace_ids_in_json(text):
	"""Strings and keys that are exactly a placeholder id; the file keeps its layout."""
	return QUOTED_ID.sub(lambda m: f'"{PLACEHOLDER_IDS[m.group(1)]}"', text)


ID_TOKEN = re.compile(r"(?<![\w.@{:])(" + "|".join(sorted(PLACEHOLDER_IDS, key=len, reverse=True)) + r")(?![\w.])")


def replace_ids_in_script(text):
	"""Event scripts and routes: whole ids outside comments, string IDs and dotted flags."""
	lines = []
	for line in text.split("\n"):
		code, hash_, comment = line.partition("#")
		lines.append(ID_TOKEN.sub(lambda m: PLACEHOLDER_IDS[m.group(1)], code) + hash_ + comment)
	return "\n".join(lines)


def write_game(core, out, placeholder, join_levels, prices, descriptions):
	"""The placeholder game data with its core references pointed at the imported data, and the cartridge's
	item and equipment descriptions in the English table."""
	if out.exists():
		shutil.rmtree(out)
	shutil.copytree(placeholder, out)
	for path in sorted(out.rglob("*")):
		if path.suffix == ".json" and path.parent.name != "text":
			path.write_text(replace_ids_in_json(path.read_text(encoding="utf-8")), encoding="utf-8")
		elif path.suffix in (".ev", ".route", ".txt") and path.parent.name != "text":
			path.write_text(replace_ids_in_script(path.read_text(encoding="utf-8")), encoding="utf-8")
	# Descriptions and names name placeholder ids, and their text is placeholder content.
	for path in (out / "text").glob("*.json"):
		table = json.loads(path.read_text(encoding="utf-8"))
		table["text"] = {k: v for k, v in table["text"].items() if not k.startswith(("desc.", "name."))}
		table["text"].update({f"name.element.{k}": v for k, v in {**BUILT_IN_ELEMENTS, **PROPERTY_NAMES}.items()})
		if path.stem == "en":
			table["text"].update(descriptions)
		write_json(path, table)
	game = json.loads((out / "game.json").read_text(encoding="utf-8"))
	game["core_data"] = "../core"
	items = {i["id"] for i in core["items.json"]["items"]}
	game["start"]["lineup"] = START_LINEUP
	game["start"]["level"] = 1
	game["start"]["items"] = {k: v for k, v in game["start"]["items"].items() if k in items}
	game["join_levels"] = {name: level for name, level in join_levels.items() if name not in START_LINEUP}
	game["prices"] = prices
	write_json(out / "game.json", game)


def main():
	parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
	parser.add_argument("--dump", required=True, help="psiv-dump handoff directory (out/handoff)")
	parser.add_argument("--rom", default=str(REPO / "source-material/usa/psiv-usa.md"), help="Phantasy Star IV (USA) ROM")
	parser.add_argument("--out", default=str(REPO / "source-material/import"), help="output directory")
	parser.add_argument("--placeholder-game", default=str(REPO / "game/data"), help="game data to copy around the import")
	args = parser.parse_args()
	src = load_source(args.dump, args.rom)
	converter = Converter(src)
	core = converter.convert()
	core["text_en.json"] = text_table(STATUSES, field_words(Path(args.rom).read_bytes()))
	out = Path(args.out)
	for name, value in core.items():
		write_json(out / "core" / name, value)
	join_levels = {name: character["level"] for name, character in zip(CHARACTERS, src["characters"])}
	priced = {i["id"] for i in core["items.json"]["items"]} | {e["id"] for e in core["equipment.json"]["equipment"]}
	prices = {item_id: item["price"] for item, item_id in zip(src["items"], unique_ids(src["item_names"]))
		if item_id in priced and item["price"]}
	kinds = {i["id"]: "item" for i in core["items.json"]["items"]}
	kinds.update({e["id"]: "equipment" for e in core["equipment.json"]["equipment"]})
	descriptions = {f"desc.{kinds[item_id]}.{item_id}": text
		for text, item_id in zip(src["item_descriptions"], unique_ids(src["item_names"])) if item_id in kinds and text.strip()}
	lines = {key: text for key, text in use_lines(Path(args.rom).read_bytes(), unique_ids(src["item_names"])).items()
		if key.rsplit(".", 1)[1] in kinds}
	write_game(core, out / "game", Path(args.placeholder_game), join_levels, prices, {**descriptions, **lines})
	print(f"descriptions: {len(descriptions)} items and equipment")
	print(f"wrote {out / 'core'} and {out / 'game'}")
	print(f"no remake effect, left out: {', '.join(converter.dropped)}")
	for note, count in sorted(converter.notes.items()):
		print(f"{note}: {count}")


if __name__ == "__main__":
	main()
