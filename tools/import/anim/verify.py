"""Check animations.json against the recorded frames: draw every sprite track from its sheet at its recorded
place and time, and count how many of its opaque pixels the frame's picture holds at that frame and at the
frames beside it.

    ~/tools/venv/bin/python -I tools/import/anim/verify.py [--every N] [--only PREFIX]

Appends the result to source-material/import/anim/RECONCILE.md. A pixel can differ where a window or another
sprite covers the effect; the frame offset with the most equal pixels must be 0.
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rec import OUT  # noqa: E402


def main():
	ap = argparse.ArgumentParser()
	ap.add_argument("--every", type=int, default=4, help="check one sequence in N")
	ap.add_argument("--only", default="")
	args = ap.parse_args()
	doc = json.loads((OUT / "animations.json").read_text())["animations"]
	sheets = json.loads((OUT / "sheets.json").read_text())["sheets"]
	images = {}

	def cell(sheet, n):
		sh = sheets[sheet]
		if sheet not in images:
			images[sheet] = np.asarray(Image.open(OUT / sh["image"]).convert("RGBA"))
		cw, ch = sh["cell"]
		x, y = (n % sh["columns"]) * cw, (n // sh["columns"]) * ch
		return images[sheet][y:y + ch, x:x + cw]

	def position(path, t):
		for (t0, x0, y0), (t1, x1, y1) in zip(path, path[1:]):
			if t0 <= t <= t1:
				k = (t - t0) / (t1 - t0) if t1 > t0 else 0
				return round(x0 + (x1 - x0) * k), round(y0 + (y1 - y0) * k)
		return path[-1][1], path[-1][2]

	totals = Counter()
	worst = []
	names = [k for k in sorted(doc) if k.startswith(args.only)][::args.every]
	for name in names:
		a = doc[name]
		d = OUT / "frames" / a["source"]["name"]
		seq = Counter()
		step = max(1, a["length"] // 60)
		for s in a["sprites"]:
			if not s["sheet"]:
				continue
			ox, oy = sheets[s["sheet"]]["origin"]
			t = s["start"]
			for frame, dur in s["frames"]:
				for k in range(dur):
					tt = t + k
					if frame >= 0 and tt % step == 0 and 1 <= tt < a["length"] - 1:
						pic = cell(s["sheet"], frame)
						x, y = position(s["path"], tt)
						x0, y0 = x - ox, y - oy
						ys, xs = np.nonzero(pic[:, :, 3])
						px, py = xs + x0, ys + y0
						ok = (px >= 0) & (px < 320) & (py >= 0) & (py < 224)
						if not ok.any():
							continue
						for off in (-1, 0, 1):
							im = np.asarray(Image.open(d / f"{tt + off:04d}.png").convert("RGB"))
							same = (im[py[ok], px[ok]] == pic[ys[ok], xs[ok], :3]).all(axis=1).sum()
							seq[off] += int(same)
						seq["pixels"] += int(ok.sum())
				t += dur
		totals.update(seq)
		if seq["pixels"]:
			worst.append((seq[0] / seq["pixels"], name))
	n = totals["pixels"] or 1
	lines = ["", "## Timelines against the frames", "",
		f"Sprite tracks of {len(names)} sequences (one in {args.every}) drawn from their sheets at their recorded places:",
		f"{totals['pixels']} opaque pixels checked. Equal to the frame's picture at the same frame: {100 * totals[0] / n:.1f}%;",
		f"one frame earlier: {100 * totals[-1] / n:.1f}%; one frame later: {100 * totals[1] / n:.1f}%.", "",
		"Sequences with the fewest equal pixels (an effect behind a window or under another sprite, or a sprite that",
		"only some scan lines show because the sprite limit of a line is passed):", ""]
	lines += [f"* `{name}`: {100 * r:.1f}%" for r, name in sorted(worst)[:12]]
	path = OUT / "RECONCILE.md"
	text = path.read_text().split("\n## Timelines against the frames")[0].rstrip("\n")
	path.write_text(text + "\n" + "\n".join(lines) + "\n")
	print("\n".join(lines[2:6]))


if __name__ == "__main__":
	main()
