"""Walk the leader to a cell on the original, using the imported maps' collision.

Cells are the import's (tools/import/MAPS.md): one per 16 px, the leader's
feet, so the RAM position (x, y) in 16 px units is the cell [x, y + 1]. The
same coordinates as the `walk X Y` lines of tools/import/opening.txt.

The collision grids come from the converted areas (source-material/import/
game_full/areas/<id>.json, `map`: "." floor, "#" wall, "~" water, ...). The
area id is the snake_case MapID label for Field_Map_Index, read from the
disassembly's ps4.constants.asm. NPCs are not in the grid: a step that does
not move within a while marks that cell blocked and the path is planned again.
"""
import json
import re
from collections import deque
from pathlib import Path

import psivram

LEADER = 0xC000             # Character_1; curr_x_pos $30, curr_y_pos $34 (high word = pixels)
DIRS = {"U": (0, -1), "D": (0, 1), "L": (-1, 0), "R": (1, 0)}


def snake(name: str) -> str:
	return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower().replace("__", "_")


class Maps:
	def __init__(self, areas: Path, constants: Path, fallback: Path | None = None):
		self.areas = areas
		self.fallback = fallback      # the areas of a newer conversion, for a map this tree's conversion lacks
		names = re.findall(r"^MapID_(\w+)\s*=", constants.read_text(), re.M)
		self.ids = [snake(n) for n in names]
		self.cache = {}

	def grid(self, index: int):
		aid = self.ids[index]
		if aid not in self.cache:
			p = self.areas / f"{aid}.json"
			if not p.exists() and self.fallback is not None:
				p = self.fallback / f"{aid}.json"
			self.cache[aid] = json.loads(p.read_text())["map"] if p.exists() else None
		return aid, self.cache[aid]


def leader_cell(e):
	x, y = e.r16(LEADER + 0x30), e.r16(LEADER + 0x34)
	return (x // 16, y // 16 + 1), (x % 16 == 0 and y % 16 == 0)


def plan(grid, start, goal, blocked):
	h, w = len(grid), len(grid[0])

	def free(c):
		x, y = c
		return 0 <= x < w and 0 <= y < h and (grid[y][x] == "." or c == goal) and c not in blocked

	prev = {start: None}
	q = deque([start])
	while q:
		c = q.popleft()
		if c == goal:
			break
		for k, (dx, dy) in DIRS.items():
			n = (c[0] + dx, c[1] + dy)
			if n not in prev and free(n):
				prev[n] = (c, k)
				q.append(n)
	if goal not in prev:
		return None
	steps, c = [], goal
	while prev[c]:
		c, k = prev[c]
		steps.append(k)
	return steps[::-1]


def goto(e, maps: Maps, goal, log=print, max_frames=4000):
	"""Walk to goal (cell); returns True when the leader stands on it."""
	goal = tuple(goal)
	blocked, used = set(), 0
	map0 = e.r16(psivram.FIELD_MAP)
	aid, grid = maps.grid(map0)
	if grid is None:
		raise SystemExit(f"no imported area for map {map0:#x} ({aid})")
	while used < max_frames:
		cell, aligned = leader_cell(e)
		if e.r16(psivram.FIELD_MAP) != map0:
			return False          # a door or event took the party elsewhere
		if cell == goal and aligned:
			return True
		if e.r16(psivram.GAME_MODE) != 0x0C:
			return False          # a battle: the recipe handles it
		if psivram.window_up(e):
			# a scene on the way: read it through, as a player would
			e.tap("C", 4, 16)
			used += 20
			continue
		steps = plan(grid, cell, goal, blocked)
		if steps is None:
			log(f"  goto {goal}: no path from {cell} on {aid}")
			return False
		k = steps[0]
		n = 1
		while n < len(steps) and steps[n] == k:
			n += 1
		dx, dy = DIRS[k]
		target = (cell[0] + dx * n, cell[1] + dy * n)
		last, still = cell, 0
		while used < max_frames:
			e.run(1, k)
			used += 1
			c, al = leader_cell(e)
			if c == target and al:
				break
			if c != last:
				last, still = c, 0
			else:
				still += 1
			if still > 40 or e.r16(psivram.FIELD_MAP) != map0 or psivram.window_up(e) \
					or e.r16(psivram.GAME_MODE) != 0x0C:
				break
		e.run(1, "")
		used += 1
		c, al = leader_cell(e)
		if still > 40:
			nxt = (c[0] + dx, c[1] + dy)
			blocked.add(nxt)
			e.run(30, "")
			used += 30
	return False
