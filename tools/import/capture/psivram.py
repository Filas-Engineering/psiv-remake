"""Phantasy Star IV (USA) 68K RAM map, from the ps4disasm constants (ps4.constants.asm)."""

GAME_MODE = 0xEF00          # Game_Mode_Index: 0 Sega, 4 title, 8 load map, $C field, $10 load battle, $14 battle
FIELD_MAP = 0xEC28          # Field_Map_Index
WINDOW_INDEX = 0xEC90       # Window_Index
WIN_PLANE_END = 0xEC98      # Win_Saved_Plane_Maps_End: past $6040 while a field window is open
WINDOWS_OPEN = 0xEC9A       # Windows_Opened_Num (byte): Win_Saved_Plane_Maps_End is set back to $6040 only when a window
                            # opens with none open, so a battle that closes its windows leaves it past $6040 in the field
CAMERA_Y, CAMERA_X = 0xEF90, 0xEF94   # Camera_Y_Pos_FG, Camera_X_Pos_FG (high word = pixels)
WORLD = 0xF400              # World_Index: 0 Motavia, 1 Dezolis, ...
PARTY_SLOTS = 0xF40A        # Current_Party_Slots: 5 bytes, character ids, $FF empty
MONEY = 0xF438              # Current_Money (longword)
CHAR_STATS = 0xF500         # Character_Stats: $80 bytes per character, by id
ENEMY_STATS = 0x4200         # Enemy_Stats: $80 bytes per enemy slot ($4200, $4280, $4300, $4380)
COMMAND_DATA = 0x410A       # Battle_Command_Data: 4 bytes per fighter (command, id, target word)
HIT_FLAGS = 0x4150          # Fighters_Hit_Flags: 0 normal, 1 critical, $FF miss/untargeted
HEAL_DAMAGE = 0x415A        # Battle_Heal_Damage_List: one word per fighter
ACTOR, TARGET = 0x4142, 0x4144  # Current_Actor_Index, Current_Target_Index (during a turn)

# character stat offsets (ps4.constants.asm)
LEVEL, EXP, CURR_HP, MAX_HP, CURR_TP, MAX_TP, STATUS = 0x08, 0x0A, 0x0E, 0x10, 0x12, 0x14, 0x16
STR, MENTAL, AGI, DEX = 0x18, 0x1B, 0x1E, 0x21     # base, then _mod (+1), _battle (+2)
ATK, ATK_BATTLE, DFS, DFS_BATTLE = 0x24, 0x26, 0x28, 0x2A

NAMES = ["Chaz", "Alys", "Hahn", "Rune", "Gryz", "Rika", "Demi", "Wren", "Raja", "Kyra", "Seth"]


def camera(e):
	return e.r16(CAMERA_X), e.r16(CAMERA_Y)


def text_open(e):
	return e.r16(GAME_MODE) == 0x0C and e.r16(WIN_PLANE_END) > 0x6040


def window_up(e):
	"""text_open with a window counted open: a walk's check (nav.goto), which a stale Win_Saved_Plane_Maps_End after a
	battle would have press C in the field, talking to whatever the leader faces (\"nothing here\")."""
	return text_open(e) and e.r8(WINDOWS_OPEN) > 0


def party(e):
	return [c for c in (e.r8(PARTY_SLOTS + i) for i in range(5)) if c < len(NAMES)]


def char_line(e, cid):
	b = CHAR_STATS + 0x80 * cid
	return (f"{NAMES[cid]} L{e.r16(b + LEVEL)} HP {e.r16(b + CURR_HP)}/{e.r16(b + MAX_HP)} "
		f"TP {e.r16(b + CURR_TP)}/{e.r16(b + MAX_TP)} STR {e.r8(b + STR + 2)} MEN {e.r8(b + MENTAL + 2)} "
		f"AGI {e.r8(b + AGI + 2)} DEX {e.r8(b + DEX + 2)} ATK {e.r16(b + ATK_BATTLE)} DFS {e.r16(b + DFS_BATTLE)} "
		f"status {e.r8(b + STATUS):02X}")


def party_line(e):
	return f"meseta {e.r32(MONEY)}; " + "; ".join(char_line(e, c) for c in party(e))


def battle_report(e):
	lines = [f"    {char_line(e, c)}" for c in party(e)]
	for i in range(4):
		b = ENEMY_STATS + 0x80 * i
		if e.r16(b + MAX_HP):
			lines.append(f"    enemy {i}: HP {e.r16(b + CURR_HP)}/{e.r16(b + MAX_HP)} ATK {e.r16(b + ATK_BATTLE)} "
				f"DFS {e.r16(b + DFS_BATTLE)} AGI {e.r8(b + AGI + 2)} DEX {e.r8(b + DEX + 2)}")
	dmg = [e.r16(HEAL_DAMAGE + 2 * i) for i in range(10)]
	hits = [e.r8(HIT_FLAGS + i) for i in range(10)]
	lines.append(f"    heal/damage list {dmg} hit flags {[f'{h:02X}' for h in hits]} actor {e.r16(ACTOR)} target {e.r16(TARGET)}")
	return "\n".join(lines)


def s16(v):
	return v - 0x10000 if v & 0x8000 else v


def hp_snapshot(e):
	"""Party HP by character id, then enemy slot HP."""
	chars = {c: e.r16(CHAR_STATS + 0x80 * c + CURR_HP) for c in party(e)}
	enemies = [s16(e.r16(ENEMY_STATS + 0x80 * i + CURR_HP)) for i in range(4)]
	return chars, enemies


def hp_change(e, before, after):
	out = []
	for c, v in after[0].items():
		if before[0].get(c) != v:
			out.append(f"{NAMES[c]} {before[0].get(c)}->{v} ({v - before[0].get(c, v):+d})")
	for i, (b, v) in enumerate(zip(before[1], after[1])):
		if b != v:
			out.append(f"enemy{i} {b}->{v} ({v - b:+d})")
	dmg = [s16(e.r16(HEAL_DAMAGE + 2 * i)) for i in range(10)]
	hits = "".join(f"{e.r8(HIT_FLAGS + i):02X}" for i in range(10))
	cmd = [f"{e.r8(COMMAND_DATA + 4 * i):X}/{e.r8(COMMAND_DATA + 4 * i + 1):X}" for i in range(5)]
	return "; ".join(out) + f" | actor {e.r16(ACTOR)} target {s16(e.r16(TARGET))} dmg {dmg} hits {hits} cmds {cmd}"
