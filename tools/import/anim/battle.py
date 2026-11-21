"""Battle driver and frame recorder.

`Battle.start` brings the game from a field checkpoint into a battle against a chosen formation with a chosen
party; `Battle.act` enters a round through the menus (every member attacks), then, the frame the game is about
to run the first turn, replaces the turn order and the commands with the ones asked for, and records every
frame until the round is over.

Setup RAM writes (all listed in each sequence's `meta.json` under `setup`):

* the party slots and each member's HP, TP, status, equipment and skill list, before the battle loads;
* the formation: the 16 bytes of Enemy_Formation_Data are held at the chosen formation's bytes while the game
  copies the one it drew, or Event_Battle_Index is set for an event battle;
* an enemy's HP, or its eight ability slots and AI bytes (so that it uses one ability);
* the round's turn order and command data (who acts, with what, on whom).

Nothing else is written: animation, timing, damage and messages are the game's own.
"""
import gzip
import hashlib
import json
import os
import zlib
from pathlib import Path

import numpy as np
from PIL import Image

import psiv
from rec import OUT, BUILD, Rec

ROUTINE_NAMES = {1: "init", 2: "draw", 3: "setup_commands", 4: "idle", 5: "damage_animation", 6: "attack",
	7: "dead", 8: "targeted", 9: "erase", 0xA: "technique", 0xB: "skill", 0xC: "take_damage", 0xD: "show_damage",
	0xE: "open_damage_window", 0xF: "defend", 0x10: "item", 0x11: "combo", 0x12: "routine_12", 0x13: "routine_13"}


def s8(v):
	return v - 256 if v & 0x80 else v


class Sheets:
	"""Every distinct picture a battle object showed, by object label."""

	def __init__(self, root: Path, tag: str = "main"):
		# one index per recording process (`tag`), so that several can run at once; build.py merges them
		self.root = root
		self.index_path = root / f"frames_{tag}.json"
		self.index = json.loads(self.index_path.read_text()) if self.index_path.exists() else {}

	def add(self, label, pixels, palette, origin):
		"""pixels: h x w array of colour indices (line * 16 + colour, 0 in the low nibble transparent)."""
		used = sorted(set(int(v) for v in np.unique(pixels) if v & 15))
		colours = [palette[v] for v in used]
		key = hashlib.sha1(pixels.tobytes() + str(pixels.shape).encode() + json.dumps(colours).encode()).hexdigest()[:12]
		entry = self.index.setdefault(label, {})
		if key not in entry:
			h, w = pixels.shape
			rgba = np.zeros((h, w, 4), np.uint8)
			for v in used:
				c = palette[v]
				rgba[pixels == v] = ((c >> 1 & 7) * 36, (c >> 5 & 7) * 36, (c >> 9 & 7) * 36, 255)
			d = self.root / "frames" / label
			d.mkdir(parents=True, exist_ok=True)
			Image.fromarray(rgba, "RGBA").save(d / f"{key}.png")
			entry[key] = {"n": len(entry), "w": w, "h": h, "ox": origin[0], "oy": origin[1],
				"lines": sorted({v >> 4 for v in used})}
		return key

	def save(self):
		self.root.mkdir(parents=True, exist_ok=True)
		self.index_path.write_text(json.dumps(self.index, indent="\t", sort_keys=True))


class Battle:
	def __init__(self, rec: Rec | None = None, tag: str = "main"):
		self.rec = rec or Rec()
		self.sheets = Sheets(OUT / "sheets", tag)
		self.setup_log = []
		self.objnames = psiv.object_names()
		self._vram = None

	# --- setup writes --------------------------------------------------
	def setup(self, what, addr, value, size=1):
		r = self.rec
		{1: r.w8, 2: r.w16, 4: r.w32}[size](addr, value)
		self.setup_log.append({"what": what, "address": f"${addr:04X}", "value": value, "size": size, "frame": r.frames})

	def party_setup(self, party, equip=None, skills=None):
		"""party: character ids for the slots; equip: {char: (right, left)} item ids; skills: {char: [ids]}."""
		for i in range(5):
			self.setup(f"party slot {i}", psiv.PARTY_SLOTS + i, party[i] if i < len(party) else 0xFF)
		for c in party:
			b = psiv.CHAR_STATS + 0x80 * c
			name = psiv.CHARS[c]
			for off, what in ((0x0E, "HP"), (0x10, "max HP"), (0x12, "TP"), (0x14, "max TP")):
				self.setup(f"{name} {what}", b + off, 999, 2)
			self.setup(f"{name} status", b + 0x16, 0)
			if equip and c in equip:
				self.setup(f"{name} right hand", b + 0x4C, equip[c][0])
				self.setup(f"{name} left hand", b + 0x4D, equip[c][1])
			if skills and c in skills:
				for k in range(4):
					sk = skills[c][k] if k < len(skills[c]) else 0
					self.setup(f"{name} skill slot {k}", b + 0x62 + k, sk)
					self.setup(f"{name} skill {k} uses", b + 0x6A + 2 * k, 9 if sk else 0)
					self.setup(f"{name} skill {k} max uses", b + 0x6B + 2 * k, 9 if sk else 0)

	# --- reaching a battle ---------------------------------------------
	def encounter_state(self) -> Path:
		"""A checkpoint on Motavia the frame a random encounter starts its transition (built once)."""
		p = BUILD / "encounter.state"
		if not p.exists():
			r = self.rec
			r.load("motavia_trees")
			for t in range(8000):
				if r.r16(psiv.FIELD_ROUTINE) == 0x14 or r.r16(psiv.GAME_MODE) in (0x10, 0x14):
					break
				r.run(1, "LR"[(t // 24) % 2])
			else:
				raise SystemExit("no encounter")
			r.save(p)
		return p

	def start(self, party, formation=None, event=None, equip=None, skills=None, vehicle=0, priority=0, record=None):
		"""Load the encounter checkpoint, set the party up and run until the command menu waits.

		formation: 16 bytes for Enemy_Formation_Data; event: an Event_Battle_Index. `record` names a sequence
		to record the transition and the battle's opening into. Battle_Priority is held at `priority` while the
		battle loads (0 a normal encounter, 1 the party's surprise attack, $FF an ambush; None leaves the roll).
		"""
		r = self.rec
		r.load(self.encounter_state())
		self.setup_log = []
		self.party_setup(party, equip, skills)
		if priority is not None:
			r.force(psiv.BATTLE_PRIORITY, priority)
			self.setup_log.append({"what": "Battle_Priority held while the battle loads", "address": "$EE45",
				"value": priority, "size": 1, "frame": r.frames})
		if vehicle:
			self.setup("vehicle", psiv.VEHICLE, vehicle, 2)
		if event is not None:
			self.setup("event battle", psiv.EVENT_BATTLE, event)
		if formation is not None:
			for i, b in enumerate(formation):
				r.force(psiv.FORMATION + i, b)
			self.setup_log.append({"what": "formation held while the game copies it", "address": "$41F0",
				"value": bytes(formation).hex(), "size": 16, "frame": r.frames})
		# the command menu waits at Battle_Routine_2 = 2 (COMD MACR RUN), $34 in a vehicle battle
		def done():
			if r.r16(psiv.GAME_MODE) != 0x14:
				return False
			if r.r16(psiv.BATTLE_ROUTINE) == 4:
				# loaded: the game clears the priority itself when it has ordered the first round
				r.release(psiv.BATTLE_PRIORITY)
				for i in range(16):
					r.release(psiv.FORMATION + i)
			return r.r16(psiv.BATTLE_ROUTINE) == 0 and r.r16(psiv.BATTLE_ROUTINE_2) in (2, 0x34)
		if record:
			self.record(record, done, limit=2500, tail=30, meta={"kind": "intro"})
		else:
			for _ in range(2500):
				if done():
					break
				r.run(1, "")
		for i in range(16):
			r.release(psiv.FORMATION + i)
		r.release(psiv.BATTLE_PRIORITY)
		if event is not None:
			self.setup("event battle cleared", psiv.EVENT_BATTLE, 0xFF)
		if not done():
			raise RuntimeError("battle did not reach the command menu")
		return r.r8(psiv.BATTLE_PRIORITY)

	def to_turns(self, limit=3000):
		"""Enter a round through the menus (C on everything) until the first turn is about to run."""
		r = self.rec
		for t in range(limit):
			if r.r16(psiv.BATTLE_ROUTINE) == 0x10:
				return True
			if r.r16(psiv.GAME_MODE) != 0x14:
				return False
			r.run(1, "C" if t % 20 < 4 else "")
		return False

	def order(self, actions):
		"""Replace the turn order and commands. actions: dicts with actor (1-9) and, for a member, cmd, id and
		target (fighter index, 0 or $FFFF for every target); for an enemy, ability and target."""
		r = self.rec
		for i in range(36):
			r.w8(psiv.TURN_ORDER + i, 0)
		for n, a in enumerate(actions):
			actor = a["actor"]
			r.w16(psiv.TURN_ORDER + 4 * n, actor)
			r.w16(psiv.TURN_ORDER + 4 * n + 2, 0x80 - n)
			c = psiv.COMMAND_DATA + 4 * (actor - 1)
			if actor <= 5:
				r.w8(c, a["cmd"])
				r.w8(c + 1, a.get("id", 0))
				r.w16(c + 2, a.get("target", 0) & 0xFFFF)
			else:
				r.w16(c, 0x100)
				r.w16(c + 2, a.get("target", 1))
				st = psiv.ENEMY_STATS + 0x80 * (actor - 6)
				if "ability" in a:
					for k in range(8):
						r.w8(st + 0x58 + k, a["ability"])
					for k in range(4):
						r.w8(st + 0x50 + k, 0)
		self.setup_log.append({"what": "turn order and commands", "address": "$EFB0/$410A", "value": actions,
			"size": 0, "frame": r.frames})

	# --- recording -----------------------------------------------------
	def _tile_rows(self):
		if self._vram is None:
			v = self.rec.vram.reshape(-1, 2)[:, ::-1].reshape(-1, 32)   # 2048 tiles x 32 bytes, VDP order
			px = np.empty((2048, 8, 8), np.uint8)
			b = v.reshape(2048, 8, 4)
			px[:, :, 0::2] = b >> 4
			px[:, :, 1::2] = b & 15
			self._vram = px
		return self._vram

	def object_picture(self, blk):
		"""(pixels, origin) of a battle object's current mapping frame, or None when it draws nothing."""
		r = self.rec
		if blk[2] & 2:
			return None
		maps = int.from_bytes(blk[0xC:0x10], "big") & 0xFFFFFF
		if maps == 0:
			return None
		if maps >= 0xFF0000:
			data = r.sblock(maps & 0xFFFE, 6 * 32 + 2)[maps & 1:]
		elif maps < len(r.rom):
			data = r.rom[maps:maps + 6 * 80 + 1]
		else:
			return None
		n = data[0] + 1
		if n > 80:
			return None
		props1, props2 = blk[0x13], int.from_bytes(blk[0x1E:0x20], "big")
		mirror, pri = blk[2] & 0x80, blk[2] & 0x10
		tiles = self._tile_rows()
		pieces = []
		for i in range(n):
			yo, size, th, tl, xo, xm = data[1 + 6 * i:7 + 6 * i]
			hi = ((props2 >> 5) >> 8) + props1 + th & 0xFF
			lo = ((props2 >> 5) & 0xFF) + tl
			attr = (hi << 8 | lo & 0xFF) + (0x100 if lo > 0xFF else 0) & 0xFFFF
			if mirror:
				attr ^= 0x800
				xo = xm
			w, h = (size >> 2 & 3) + 1, (size & 3) + 1
			pieces.append((s8(xo), s8(yo), w, h, attr))
		x0 = min(p[0] for p in pieces)
		y0 = min(p[1] for p in pieces)
		x1 = max(p[0] + 8 * p[2] for p in pieces)
		y1 = max(p[1] + 8 * p[3] for p in pieces)
		img = np.zeros((y1 - y0, x1 - x0), np.uint8)
		for x, y, w, h, attr in reversed(pieces):
			tile, pal, hf, vf = attr & 0x7FF, attr >> 13 & 3, attr & 0x800, attr & 0x1000
			cell = np.zeros((8 * h, 8 * w), np.uint8)
			for cx in range(w):
				for cy in range(h):
					cell[8 * cy:8 * cy + 8, 8 * cx:8 * cx + 8] = tiles[(tile + cx * h + cy) & 0x7FF]
			if hf:
				cell = cell[:, ::-1]
			if vf:
				cell = cell[::-1, :]
			dst = img[y - y0:y - y0 + 8 * h, x - x0:x - x0 + 8 * w]
			mask = cell > 0
			dst[mask] = cell[mask] + pal * 16
		if not img.any():
			return None
		ox, oy = int.from_bytes(blk[0x2C:0x2E], "big"), int.from_bytes(blk[0x2E:0x30], "big")
		sprites = [((ox + x - 128) & 0x1FF, (oy + y - 128) & 0x3FF, w, h, attr & 0x7FF) for x, y, w, h, attr in pieces]
		return img, (-x0, -y0), bool(pri), sprites

	def plane_a(self):
		"""Plane A's name table, 28 rows of 40 cells (the battle never scrolls it but for shakes)."""
		v = np.frombuffer(self.rec.vram_bytes(), dtype=">u2")
		base = (int(self.rec.reg[2]) & 0x38) << 10
		return v[base // 2: base // 2 + 64 * 32].reshape(32, 64)[:28, :40]

	def cells_picture(self, nt, mask, r0, r1, c0, c1):
		"""The cells of a name table rectangle where `mask` holds, as colour indices (line * 16 + colour)."""
		tiles = self._tile_rows()
		sub, m = nt[r0:r1, c0:c1], mask[r0:r1, c0:c1]
		px = tiles[sub & 0x7FF].copy()                       # rows, cols, 8, 8
		hf, vf = (sub & 0x800) != 0, (sub & 0x1000) != 0
		px[hf] = px[hf][:, :, ::-1]
		px[vf] = px[vf][:, ::-1, :]
		px = np.where(px > 0, px + ((sub >> 13 & 3) * 16).astype(np.uint8)[:, :, None, None], 0).astype(np.uint8)
		px[~m] = 0
		return px.transpose(0, 2, 1, 3).reshape((r1 - r0) * 8, (c1 - c0) * 8)

	def figures(self, pal, scene_sprites):
		"""Pictures of the members and enemies on screen this frame, and the windows' cell rectangles.

		Plane A holds everything but the backdrop: the enemies (cells without priority, plus sprites for some),
		the members (6 by 6 priority cells around their column, rows 15 to 20) and the windows (priority cells).
		"""
		r = self.rec
		nt = self.plane_a()
		used = (nt & 0x7FF) != 0
		pri = (nt >> 15).astype(bool) & used
		out, taken = {}, np.zeros_like(used)
		# a member's cells are the ones holding its own tiles (36 from its vdp_dest_addr): the damage window
		# opens over the same cells, and the acting member stands in the middle slot whoever it is
		tile = nt & 0x7FF
		bases = {i: r.sr16(psiv.FIGHTERS + 0x40 * i + 0x0E) >> 5 for i in range(5) if r.sr16(psiv.FIGHTERS + 0x40 * i)}
		members = np.zeros_like(used)
		if not r.sr16(psiv.VEHICLE):
			for i, base in bases.items():
				char = r.sr8(psiv.PARTY_SLOTS + i)
				# with or without priority: a member an enemy attacks stands under it, drawn like the enemies
				mine = used & (tile >= base) & (tile < base + 36)
				mine[:12] = False
				mine[21:] = False
				members |= mine
				if not mine.any() or char >= 11:
					continue
				cols = np.nonzero(mine.any(axis=0))[0]
				c0 = int(min(cols.min(), 34))
				taken |= mine
				px = self.cells_picture(nt, mine, 15, 21, c0, c0 + 6)
				if px.any():
					out[str(i)] = self.sheets.add(f"party_{psiv.CHARS[char]}", px, pal, (24, 48))
					out[str(i) + "x"] = c0 * 8 + 24
		centres = {i: (r.ss16(psiv.FIGHTERS + 0x40 * i + 0x0C) - 128) // 8 for i in range(5, 9) if r.sr16(psiv.FIGHTERS + 0x40 * i)}
		centres = {i: c for i, c in centres.items() if 0 <= c < 40}
		order = sorted(centres, key=centres.get)
		body = used & ~pri & ~members
		body[21:, :] = False
		tiles = self._tile_rows()
		for n, i in enumerate(order):
			c0 = 0 if n == 0 else (centres[order[n - 1]] + centres[i] + 1) // 2
			c1 = 40 if n == len(order) - 1 else (centres[i] + centres[order[n + 1]] + 1) // 2
			if c1 <= c0:
				continue
			px = self.cells_picture(nt, body, 0, 21, c0, c1)
			for x, y, w, h, tile, line, _, hf, vf in reversed(scene_sprites):
				cx = x + 4 * w
				if not (c0 * 8 <= cx < c1 * 8) or y < 0 or y + 8 * h > 168:
					continue
				cell = np.zeros((8 * h, 8 * w), np.uint8)
				for a in range(w):
					for bb in range(h):
						cell[8 * bb:8 * bb + 8, 8 * a:8 * a + 8] = tiles[(tile + a * h + bb) & 0x7FF]
				if hf:
					cell = cell[:, ::-1]
				if vf:
					cell = cell[::-1, :]
				x0, x1 = max(x, c0 * 8), min(x + 8 * w, c1 * 8)
				dst = px[y:y + 8 * h, x0 - c0 * 8:x1 - c0 * 8]
				src = cell[:, x0 - x:x1 - x]
				dst[src > 0] = src[src > 0] + line * 16
			ys, xs = np.nonzero(px)
			if len(ys):
				y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
				eid = r.sr16(psiv.ENEMY_STATS + 0x80 * (i - 5) + 0x68)
				name = psiv.ids("EnemyID").get(eid, "unknown").lower()
				out[str(i)] = self.sheets.add(f"enemy_{eid:02X}_{name}", px[y0:y1, x0:x1], pal,
					(int(centres[i] * 8 - c0 * 8 - x0), int(120 - y0)))
		# windows: runs of priority cells not in a member's box, as [col, row, col_end, row_end]
		wins = []
		free = pri & ~taken & ~members
		for r0, r1 in ((0, 15), (15, 21)):
			cols = free[r0:r1].any(axis=0)
			c = 0
			while c < 40:
				if cols[c]:
					e = c
					while e < 40 and cols[e]:
						e += 1
					rows = np.nonzero(free[r0:r1, c:e].any(axis=1))[0]
					wins.append([c, int(r0 + rows.min()), e, int(r0 + rows.max() + 1)])
					c = e
				else:
					c += 1
		return out, wins

	def snapshot(self, state):
		"""The record of the frame just run: the state of the game's pass its picture shows (`shown` RAM, hook.c)
		and the VDP memory that pass's vertical interrupt wrote. `state` carries the previous record's palette,
		for deltas."""
		r = self.rec
		self._vram = None
		f = {"snd": [v for a, v in r.shown_writes() if v]}
		pal = r.palette()
		if pal != state.get("pal"):
			prev = state.get("pal") or [None] * 64
			f["pal"] = {str(i): c for i, c in enumerate(pal) if c != prev[i]}
			state["pal"] = pal
		f["scroll"] = list(r.scroll())
		f["br"] = [r.sr16(psiv.BATTLE_ROUTINE), r.sr16(psiv.BATTLE_ROUTINE_2) & 0x7FFF]
		f["turn"] = [r.sr16(psiv.TURN), r.sr16(psiv.ACTOR), r.ss16(psiv.TARGET), r.sr16(psiv.CURRENT_COMMAND)]
		fighters = {}
		for i in range(12):
			b = psiv.FIGHTERS + 0x40 * i
			if r.sr16(b):
				fighters[str(i)] = r.sblock(b, 0x40).hex()
		f["fighters"] = fighters
		objs, owned = [], []
		for i in range(64):
			b = psiv.BATTLE_OBJECTS + 0x40 * i
			oid = r.sr16(b)
			if not oid:
				continue
			blk = r.sblock(b, 0x40)
			label = self.objnames.get(oid & 0x7FFC, f"obj_{oid & 0x7FFC:03X}")
			o = {"slot": i, "id": oid & 0x7FFC, "label": label, "x": r.ss16(b + 0x2C) - 128, "y": r.ss16(b + 0x2E) - 128,
				"raw": blk.hex()}
			pic = self.object_picture(blk)
			if pic:
				o["frame"] = self.sheets.add(label, pic[0], pal, pic[1])
				o["pri"] = pic[2]
				owned.extend(pic[3])
			objs.append(o)
		f["objs"] = objs
		sat = r.sat()
		f["sat"] = [list(s) for s in sat]
		# the sprites no battle object drew are the scene's (enemies made of sprites, cursors of the menus)
		scene = []
		for sp in sat:
			k = (sp[0] & 0x1FF, sp[1] & 0x3FF, sp[2], sp[3], sp[4])
			if k in owned:
				owned.remove(k)
			else:
				scene.append(sp)
		f["figs"], f["wins"] = self.figures(pal, scene)
		# the backdrop's name table, to tell when an effect redraws it
		v = r.vram_bytes()
		b0 = (int(r.reg[4]) & 7) << 13
		f["plane_b"] = zlib.crc32(v[b0:b0 + 0x1000])
		f["scene_sprites"] = len(scene)
		es = r.sblock(psiv.ENEMY_SPRITES, 0x200)
		f["enemy_sprites"] = {str(i): es[i * 0x20:(i + 1) * 0x20].hex() for i in range(16) if es[i * 0x20] or es[i * 0x20 + 1]}
		po = r.sblock(psiv.PALETTE_OBJECTS, 0x80)
		f["palette_objects"] = {str(i): po[i * 0x10:(i + 1) * 0x10].hex() for i in range(8) if po[i * 0x10] or po[i * 0x10 + 1]}
		f["damage"] = [r.ss16(psiv.HEAL_DAMAGE + 2 * i) for i in range(10)]
		f["hits"] = r.sblock(psiv.HIT_FLAGS, 10).hex()
		f["effects"] = r.sblock(psiv.ABILITY_EFFECTS, 18).hex()
		return f

	def record(self, name, done, limit=1500, tail=12, meta=None, keys=None):
		"""Record frames until done() (plus `tail`) into frames/NAME: PNGs, a strip, trace.json.gz, meta.json."""
		r = self.rec
		d = OUT / "frames" / name
		d.mkdir(parents=True, exist_ok=True)
		for old in d.glob("*.png"):
			old.unlink()
		state, frames, images = {}, [], []
		start = r.frames
		enemies = [r.r16(psiv.ENEMY_STATS + 0x80 * i + 0x68) if r.r16(psiv.FIGHTERS + 0x40 * (5 + i)) else None
			for i in range(4)] if r.r16(psiv.GAME_MODE) == 0x14 else None
		left = None
		r.drain()
		r.shown_writes()
		for t in range(limit):
			# the core's frame starts at the vertical blank: the interrupt sends the last finished pass to the
			# VDP, then the picture is drawn, so what is read after the frame is what its picture shows
			# (verify.py measures it: the sprites of a record are in the picture of the same frame)
			r.run(1, keys(t) if keys else "")
			frames.append(self.snapshot(state))
			images.append(r.frame())
			if left is None and done():
				left = tail
			elif left is not None:
				left -= 1
				if left <= 0:
					break
		# a frame equal to the one before it is a hard link to that file: every frame keeps its own name
		for i, im in enumerate(images):
			if i and np.array_equal(im, images[i - 1]):
				os.link(d / f"{i - 1:04d}.png", d / f"{i:04d}.png")
			else:
				Image.fromarray(im, "RGB").convert("P", palette=Image.ADAPTIVE, colors=256).save(d / f"{i:04d}.png")
		self.strip(images, d / "strip.png")
		with gzip.open(d / "trace.json.gz", "wt") as fh:
			json.dump(frames, fh, separators=(",", ":"))
		info = {"name": name, "start_frame": start, "frame_count": len(frames), "fps": r.emu.fps,
			"complete": left is not None, "setup": list(self.setup_log)}
		info.update(meta or {})
		info["party"] = [r.r8(psiv.PARTY_SLOTS + i) for i in range(5)]
		info["formation"] = r.block(psiv.FORMATION, 16).hex()
		# the enemies standing when the recording began (those left at its end, for a recording of the way in)
		info["enemies"] = enemies or [r.r16(psiv.ENEMY_STATS + 0x80 * i + 0x68) if r.r16(psiv.FIGHTERS + 0x40 * (5 + i))
			else None for i in range(4)]
		(d / "meta.json").write_text(json.dumps(info, indent="\t"))
		self.sheets.save()
		return frames

	@staticmethod
	def strip(images, path, cells=60, cols=10):
		step = max(1, -(-len(images) // cells))
		pick = images[::step]
		rows = -(-len(pick) // cols)
		sheet = Image.new("RGB", (cols * 160, rows * 112))
		for i, im in enumerate(pick):
			sheet.paste(Image.fromarray(im, "RGB").resize((160, 112), Image.NEAREST), ((i % cols) * 160, (i // cols) * 112))
		sheet.save(path)

	def enemies_left(self):
		r = self.rec
		return sum(1 for i in range(4) if r.r16(psiv.FIGHTERS + 0x40 * (5 + i)))

	def act(self, name, actions, meta=None, enemy_hp=None, member_hp=None, limit=1800, tail=10, keys=None,
			until=None):
		"""From the command menu: enter the round, replace the turns with `actions`, record until the round ends
		(the menu is back), the last enemy is gone, the battle is left, or `until()` holds."""
		r = self.rec
		if not self.to_turns():
			raise RuntimeError("the round did not start")
		for slot, hp in (enemy_hp or {}).items():
			self.setup(f"enemy {slot} HP", psiv.ENEMY_STATS + 0x80 * slot + 0x0E, hp, 2)
		for char, hp in (member_hp or {}).items():
			self.setup(f"{psiv.CHARS[char]} HP", psiv.CHAR_STATS + 0x80 * char + 0x0E, hp, 2)
		self.order(actions)
		started = [False]

		def done():
			if until:
				return until()
			if r.r16(psiv.GAME_MODE) != 0x14:
				return True
			br, br2 = r.r16(psiv.BATTLE_ROUTINE), r.r16(psiv.BATTLE_ROUTINE_2) & 0x7FFF
			if br != 0x10:
				started[0] = True
			return started[0] and (br == 0 and br2 in (2, 0x34) or self.enemies_left() == 0)
		info = {"kind": "action", "actions": actions}
		info.update(meta or {})
		return self.record(name, done, limit=limit, tail=tail, meta=info, keys=keys)
