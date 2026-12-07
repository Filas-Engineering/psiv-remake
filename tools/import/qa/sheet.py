"""Contact sheets of QA screenshots.

    ~/tools/venv/bin/python -I tools/import/qa/sheet.py OUT.png SHOT.png [SHOT.png ...] [--cols N] [--scale N]

The sample's shots are 1280x720 with the 320x224 frame at 3x, so each is reduced by 3 (nearest) without
losing a pixel; the original's captures (320x224) are pasted as they are. Each cell carries its file name.
"""
import sys
from PIL import Image, ImageDraw


def load(path, scale):
	im = Image.open(path).convert("RGB")
	if im.size == (1280, 720):
		im = im.crop((160, 24, 1120, 696)).resize((320, 224), Image.NEAREST)
	if scale != 1:
		im = im.resize((im.width * scale, im.height * scale), Image.NEAREST)
	return im


def main():
	args = sys.argv[1:]
	cols, scale = 4, 1
	for flag in ("--cols", "--scale"):
		if flag in args:
			i = args.index(flag)
			value = int(args[i + 1])
			del args[i:i + 2]
			if flag == "--cols":
				cols = value
			else:
				scale = value
	out, shots = args[0], args[1:]
	cells = [(p, load(p, scale)) for p in shots]
	w = max(im.width for _, im in cells)
	h = max(im.height for _, im in cells) + 12
	rows = (len(cells) + cols - 1) // cols
	sheet = Image.new("RGB", (cols * (w + 4), rows * (h + 4)), (40, 40, 40))
	draw = ImageDraw.Draw(sheet)
	for n, (path, im) in enumerate(cells):
		x, y = (n % cols) * (w + 4), (n // cols) * (h + 4)
		sheet.paste(im, (x, y + 12))
		draw.text((x + 2, y), path.split("/")[-1].replace(".png", ""), fill=(255, 255, 0))
	sheet.save(out)
	print(out, sheet.size)


main()
