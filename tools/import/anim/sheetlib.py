"""Pictures of the recorded sheets in the asset directory's colours, and the figure sheets the animations need.

The recordings keep the emulator's colours (each channel a multiple of 36); the art import writes the hardware's
levels. Both tools that touch pictures (to_schema.py plans the figure sheets, install.py draws them) go through here so
they agree on every index.
"""
from pathlib import Path

from PIL import Image

# The Genesis's eight levels per channel: the emulator's multiples of 36, the art import's values.
LEVELS = [0, 52, 87, 116, 144, 172, 206, 255]


def level(v: int) -> int:
	return LEVELS[v // 36] if v % 36 == 0 and v <= 252 else v


def hex_level(color: str) -> str:
	return "#" + "".join(f"{level(int(color[i:i + 2], 16)):02x}" for i in (1, 3, 5))


def converted(image: Image.Image) -> Image.Image:
	"""The picture in the art import's levels, every transparent pixel (0, 0, 0, 0)."""
	image = image.convert("RGBA")
	table = [level(v) for v in range(256)]
	r, g, b, a = image.split()
	out = Image.merge("RGBA", (r.point(table), g.point(table), b.point(table), a))
	mask = a.point(lambda v: 255 if v else 0)
	clear = Image.new("RGBA", image.size, (0, 0, 0, 0))
	return Image.composite(out, clear, mask)


def cleared(image: Image.Image) -> Image.Image:
	image = image.convert("RGBA")
	a = image.getchannel("A").point(lambda v: 255 if v else 0)
	return Image.composite(image, Image.new("RGBA", image.size, (0, 0, 0, 0)), a)


class SheetCache:
	"""Recorded sheets (converted) and asset images, loaded once."""

	def __init__(self, anim_dir: Path, sheets: dict, assets_dir: Path):
		self.anim_dir, self.sheets, self.assets_dir = anim_dir, sheets, assets_dir
		self._images: dict[str, Image.Image] = {}

	def sheet(self, name: str) -> Image.Image:
		key = "sheet:" + name
		if key not in self._images:
			self._images[key] = converted(Image.open(self.anim_dir / self.sheets[name]["image"]))
		return self._images[key]

	def cell(self, name: str, index: int) -> Image.Image:
		sh = self.sheets[name]
		cw, ch = sh["cell"]
		x, y = index % sh["columns"] * cw, index // sh["columns"] * ch
		return self.sheet(name).crop((x, y, x + cw, y + ch))

	def asset(self, path: str) -> Image.Image:
		key = "asset:" + path
		if key not in self._images:
			self._images[key] = cleared(Image.open(self.assets_dir / path))
		return self._images[key]


class FigureSheet:
	"""One battle figure of the manifest with the recorded pictures it needs appended: frames 0..n-1 are the art
	import's, then the recorded pictures that are none of them, then a blank frame. Pictures line up on the figure's
	anchor (the middle of its foot row); an enemy's recorded rows under its ground line (its shadow, which the art
	import's frames leave out) are cut."""

	def __init__(self, cache: SheetCache, entry: dict, cut_below: bool):
		self.cache, self.entry, self.cut_below = cache, entry, cut_below
		fw, fh = entry["frame"]
		img = cache.asset(entry["image"])
		cols = img.width // fw
		count = cols * (img.height // fh)
		self.frames = [img.crop((i % cols * fw, i // cols * fh, i % cols * fw + fw, i // cols * fh + fh)) for i in range(count)]
		self.size = (fw, fh)
		self.foot = entry.get("foot", fh)
		# Extents round the anchor: half the width, rows above the foot, rows below it.
		self.half, self.above, self.below = (fw + 1) // 2, self.foot, fh - self.foot
		self.exact = {f.tobytes(): i for i, f in enumerate(self.frames)}
		self.appended: list[tuple[str, int]] = []
		self.index_of: dict[tuple[str, int], int] = {}
		self.blank_index: int | None = None

	def _aligned(self, sheet: str, picture: int) -> Image.Image:
		"""The recorded picture cut to the art import's frame round the same anchor."""
		sh = self.cache.sheets[sheet]
		ox, oy = sh["origin"]
		fw, fh = self.size
		cell = self.cache.cell(sheet, picture)
		x0, y0 = ox - fw // 2, oy - self.foot
		out = Image.new("RGBA", (fw, fh), (0, 0, 0, 0))
		out.paste(cell, (-x0, -y0))
		return out

	def _extents(self, sheet: str, picture: int) -> tuple[int, int, int]:
		sh = self.cache.sheets[sheet]
		ox, oy = sh["origin"]
		cell = self.cache.cell(sheet, picture)
		if self.cut_below:
			cell = cell.crop((0, 0, cell.width, oy))
		box = cell.getchannel("A").getbbox()
		if not box:
			return 0, 0, 0
		half = max(ox - box[0], box[2] - ox)
		return half, oy - box[1], max(0, box[3] - oy)

	def subset_of(self, aligned: Image.Image) -> int | None:
		"""The art import's frame this picture is part of (the same pixels where it has any): a figure partly covered by
		a window, or drawn row by row."""
		a = aligned.getchannel("A")
		if not a.getbbox():
			return None
		for i, f in enumerate(self.frames):
			fa = f.getchannel("A")
			# Every opaque pixel of the picture is opaque in the frame with the same colour.
			masked = Image.composite(f, Image.new("RGBA", f.size, (0, 0, 0, 0)), a)
			if masked.tobytes() == aligned.tobytes() and fa.getbbox():
				return i
		return None

	def index(self, sheet: str, picture: int, standard_only: bool = False) -> int:
		"""The frame showing a recorded picture: the art import's frame it is (or is part of), else an appended one."""
		key = (sheet, picture)
		if key in self.index_of:
			return self.index_of[key]
		aligned = self._aligned(sheet, picture)
		half, above, below = self._extents(sheet, picture)
		fits = half <= self.half and above <= self.above and below <= self.below
		found = self.exact.get(aligned.tobytes()) if fits else None
		if found is None and fits:
			found = self.subset_of(aligned)
		if found is None and not standard_only:
			self.half, self.above, self.below = max(self.half, half), max(self.above, above), max(self.below, below)
			found = len(self.frames) + len(self.appended)
			self.appended.append(key)
		if found is not None:
			self.index_of[key] = found
		return found if found is not None else -1

	def blank(self) -> int:
		if self.blank_index is None:
			self.blank_index = -2   # placed after the appended pictures when the plan is written
		return self.blank_index

	def plan(self) -> dict | None:
		"""What install.py draws: the new frame size and foot, where the art import's frames go, the appended pictures."""
		if not self.appended and self.blank_index is None:
			return None
		fw, fh = self.size
		width, height = 2 * self.half, self.above + self.below
		return {"frame": [width, height], "foot": self.above, "asset_at": [self.half - fw // 2, self.above - self.foot],
			"asset_frames": len(self.frames), "append": [list(k) for k in self.appended], "blank": self.blank_index is not None,
			"cut_below": self.cut_below}

	def final_blank(self) -> int:
		return len(self.frames) + len(self.appended)


def refit(cache: SheetCache, entry: dict, plan: dict) -> dict:
	"""The plan fitted round the entry's own foot row and frame: to_schema.py fitted it to the entry it read, which may
	since have taken a `foot` (rows the art import draws under the ground line). The same plan when nothing changed."""
	fs = FigureSheet(cache, entry, plan["cut_below"])
	for sheet, picture in plan["append"]:
		half, above, below = fs._extents(sheet, picture)
		fs.half, fs.above, fs.below = max(fs.half, half), max(fs.above, above), max(fs.below, below)
	fw, _ = fs.size
	return {**plan, "frame": [2 * fs.half, fs.above + fs.below], "foot": fs.above, "asset_at": [fs.half - fw // 2, fs.above - fs.foot]}


def draw_figure(cache: SheetCache, entry: dict, plan: dict, out_path: Path, under: set[int] = frozenset()):
	"""The figure sheet a plan describes, one row of frames per 16. The appended pictures numbered in `under` stand on
	the rows the art import's first frame draws under the ground line (a body the recordings cut below their origin)."""
	fw, fh = entry["frame"]
	img = cache.asset(entry["image"])
	cols = img.width // fw
	width, height = plan["frame"]
	ax, ay = plan["asset_at"]
	pictures: list[Image.Image] = []
	for i in range(plan["asset_frames"]):
		frame = Image.new("RGBA", (width, height), (0, 0, 0, 0))
		frame.paste(img.crop((i % cols * fw, i // cols * fh, i % cols * fw + fw, i // cols * fh + fh)), (ax, ay))
		pictures.append(frame)
	half, foot = width // 2, plan["foot"]
	below = Image.new("RGBA", (width, height), (0, 0, 0, 0))
	if pictures and foot < height:
		below.paste(pictures[0].crop((0, foot, width, height)), (0, foot))
	for k, (sheet, picture) in enumerate(plan["append"]):
		sh = cache.sheets[sheet]
		ox, oy = sh["origin"]
		cell = cache.cell(sheet, picture)
		if plan["cut_below"]:
			cell = cell.crop((0, 0, cell.width, oy))
		frame = below.copy() if plan["asset_frames"] + k in under else Image.new("RGBA", (width, height), (0, 0, 0, 0))
		frame.paste(cell, (half - ox, foot - oy), cell)
		pictures.append(frame)
	if plan["blank"]:
		pictures.append(Image.new("RGBA", (width, height), (0, 0, 0, 0)))
	per_row = 16
	rows = (len(pictures) + per_row - 1) // per_row
	sheet_img = Image.new("RGBA", (width * min(per_row, len(pictures)), height * rows), (0, 0, 0, 0))
	for i, p in enumerate(pictures):
		sheet_img.paste(p, (i % per_row * width, i // per_row * height))
	out_path.parent.mkdir(parents=True, exist_ok=True)
	sheet_img.save(out_path)
	return len(pictures)
