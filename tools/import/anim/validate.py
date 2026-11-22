"""Play recorded battle animations in the sample's previewer and compare them frame by frame with the recordings.

    ~/tools/venv/bin/python -I tools/import/anim/validate.py --assets DIR --sample PSIV.SAMPLE.DLL [--only PREFIX,...]
        [--step N] [--out source-material/import/previews/anim]

For each recording a select key previews (party actions: abilities, combinations, weapons, items), the sample plays the
key with `preview anim KEY enemy ID layout front`, and `anim seek F` + `shot` takes every Nth script frame. The
previewer's dummies stand at formation places 0, 1 and 2 of three; each recording gets a copy of the animation file whose
`placements` put the dummies where its targets stood, so effects anchored to a target land where they did.

The sample must draw no developer overlays over the stage (its previewer's frame ruler and track list cover most of a
320x224 frame): the run swaps in a copy of the layouts' styles with `dev_draw` 0, the sample's switch for them.

Writes to --out: SEQ.png (rows of recorded | sample | difference), scores.json and scores.md. The score of a frame
compares the pixels that changed since the sequence's first frame in either picture (the backdrop and windows that
stand still fall out): `overlap` is the share of those that changed in both, `match` the share whose colours agree
(each channel within 40 of the other).
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

from PIL import Image, ImageChops

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from sheetlib import converted  # noqa: E402

ROOT = HERE.parents[2]
ANIM = ROOT / "source-material/import/anim"
STAGE_BOTTOM = 144      # the name window and the status panel: below it the layouts differ, not the animation
MEMBERS_TOP = 112       # the members' band: the previewer's two members stand in other slots than the recording's five
COMMON = ["attack.", "tech.01_foi", "tech.02_gifoi", "tech.03_nafoi", "tech.0d_gra", "tech.0e_gigra", "tech.0f_nagra", "tech.0a_zan", "tech.0b_gizan",
	"tech.0c_nazan", "tech.17_rimit", "tech.18_res", "tech.19_gires", "tech.04_wat", "tech.07_tsu", "skill.", "combo."]


def load_key_index(doc):
	keys = defaultdict(list)
	for k, sid in doc["select"].items():
		keys[sid].append(k)
	return keys


def preview_key(keys):
	"""The key the previewer can play a recording's script with, and the shape of turn it builds for it."""
	for prefix in ("combo:", "ability:", "weapon:", "item:"):
		for k in sorted(keys, key=len, reverse=prefix == "weapon:"):
			if k.startswith(prefix):
				return k
	return None


def plan_sequences(anims, doc, only, report):
	keys = load_key_index(doc)
	target_fighters = report.get("target_fighters", {})
	out = []
	for aid, a in anims.items():
		if only and not any(aid.lower().startswith(p.lower()) for p in only):
			continue
		sid = aid.lower()
		if sid not in doc["scripts"] or not keys.get(sid):
			continue
		key = preview_key(keys[sid])
		if not key:
			continue
		phases = doc["scripts"][sid]["phases"]
		total = sum(v for v in phases.values() if isinstance(v, int))
		enemies = [f for f in a["figures"] if f["side"] == "enemy" and f.get("x") and any(x is not None and 0 <= x <= 320 for _, x in f["x"])]
		if not enemies:
			continue
		targets = sorted([f for f in enemies if (f.get("role") or "").startswith("target:")], key=lambda f: int(f["role"].split(":")[1]))
		# The emitter may have put another target first: its order of the recording's fighters.
		if sid in target_fighters:
			by_fighter = {f["fighter"]: f for f in enemies}
			targets = [by_fighter[x] for x in target_fighters[sid] if x in by_fighter]
		others = [f for f in enemies if f not in targets]
		x0 = lambda f: next(x for _, x in f["x"] if x is not None and 0 <= x <= 320)  # noqa: E731
		order = targets + others
		places = [[x0(f), 120] for f in order[:3]]
		while len(places) < 3:
			places.append([-200, 120])
		enemy_id = (targets or enemies)[0]["id"]
		starts = [sp["start"] for sp in a["sprites"]] + [t for t, rects in a["windows"] if rects and t > 0]
		quiet = max(1, min([12] + starts))
		xs = sorted(x0(f) for f in enemies)
		shifts = sorted({b - c for b in xs for c in xs if b != c})
		# The previewer's turn hits dummy A (a weapon) or all three (anything else); where that differs from the
		# recording, that dummy's flash and number are left out of the score.
		hit = 1 if key.startswith("weapon:") else 3
		masks = []
		for k, (px, _) in enumerate(places):
			if px > 0 and (k < hit) != (k < len(targets)):
				masks += [(px - 34, 50, px + 34, 122), (px - 28, 30, px + 28, 64)]
		out.append({"id": aid, "script": sid, "key": key, "enemy": enemy_id, "places": places, "total": total, "length": a["length"], "source": a["source"]["name"], "quiet": quiet, "shifts": shifts, "masks": masks})
	return out


def run_sample(args, seqs, shots: Path):
	assets = args.assets.resolve()
	vdir = assets / "validate"
	if vdir.exists():
		shutil.rmtree(vdir)
	vdir.mkdir()
	original = json.loads((assets / "battle_animation.json").read_text())
	shutil.copyfile(assets / "battle_animation.json", vdir / "original.json")
	# `assets swap` copies over the file in place: the styles get their own file first, so a hard-linked copy of a
	# directory stays untouched.
	styles = assets / "ui" / "styles.json"
	data = styles.read_bytes()
	styles.unlink()
	styles.write_bytes(data)
	(vdir / "styles_original.json").write_bytes(data)
	clean = json.loads(data)
	clean["params"] = dict(clean.get("params", {}), dev_draw=0)
	(vdir / "styles_clean.json").write_text(json.dumps(clean))
	variants = {}
	lines = ["assets swap ui/styles.json validate/styles_clean.json", "wait 5"]
	for s in sorted(seqs, key=lambda s: json.dumps(s["places"])):
		v = json.dumps(s["places"])
		if v not in variants:
			variants[v] = f"validate/places_{len(variants)}.json"
			doc = dict(original)
			doc["placements"] = dict(original.get("placements", {}), **{"count:3": s["places"]})
			(assets / variants[v]).write_text(json.dumps(doc, separators=(",", ":")))
			lines.append(f"assets swap battle_animation.json {variants[v]}")
		lines.append(f"dev preview anim {s['key']} enemy {s['enemy']} layout front")
		(shots / s["id"]).mkdir(parents=True, exist_ok=True)
		for f in range(0, s["total"], args.step):
			lines += [f"dev anim seek {f}", f"shot {shots / s['id'] / f'{f:04d}.png'}"]
	lines += ["assets swap battle_animation.json validate/original.json", "assets swap ui/styles.json validate/styles_original.json"]
	script = shots / "validate.txt"
	script.write_text("\n".join(lines) + "\n")
	dotnet = Path.home() / ".dotnet"
	env = dict(os.environ, DOTNET_ROOT=str(dotnet), PATH=f"{dotnet}:{os.environ.get('PATH', '')}")
	cmd = [shutil.which("dotnet", path=env["PATH"]) or "dotnet", str(args.sample), "--window", "--window-size", "320x224", "--mute", "--dev", "--assets", str(assets),
		"--data", str(args.data), "--saves", str(shots / "saves"), "--script", str(script)]
	log = shots / "sample.log"
	with log.open("w") as fh:
		subprocess.run(cmd, cwd=ROOT / "bindings", env=env, stdout=fh, stderr=subprocess.STDOUT, check=False)
	return log


def changed(im, refs, threshold=24):
	"""Pixels of `im` that differ (some channel by more than `threshold`) from every reference picture."""
	out = None
	for ref in refs:
		r, g, b = ImageChops.difference(im, ref).split()
		m = ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 if v > threshold else 0)
		out = m if out is None else ImageChops.darker(out, m)
	return out


def count(mask):
	return mask.histogram()[255]


def score_frame(rec, rec_refs, smp, smp_refs, masks=()):
	"""Scores of the enemies' part of the stage (above the members) and of the members' band."""
	out = {}
	for name, box in (("stage", (0, 0, 320, MEMBERS_TOP)), ("members", (0, MEMBERS_TOP, 320, STAGE_BOTTOM))):
		r, sm = rec.crop(box), smp.crop(box)
		ch_r = changed(r, [x.crop(box) for x in rec_refs])
		ch_s = changed(sm, [x.crop(box) for x in smp_refs])
		roi = ImageChops.lighter(ch_r, ch_s)
		for x0, y0, x1, y1 in masks:
			roi.paste(0, (x0 - box[0], y0 - box[1], x1 - box[0], y1 - box[1]))
		n_roi = count(roi)
		if n_roi == 0:
			continue
		n_both = count(ImageChops.darker(ImageChops.darker(ch_r, ch_s), roi))
		bad = ImageChops.darker(changed(r, [sm], 40), roi)
		out[name] = {"roi": n_roi, "overlap": n_both / n_roi, "match": 1 - count(bad) / n_roi}
	return out


def idle_refs(rec_dir, length, quiet, load, shifts):
	"""The recording's pictures of the enemies idling: its first frames before anything happens, and the enemies'
	rows of its last frames over the first frame, also moved by the distances between enemies of one kind (so an
	enemy the command window covers at the end takes its neighbours' wing beats)."""
	refs = [load(f) for f in range(0, max(1, quiet))]
	first = refs[0]
	for f in range(max(quiet, length - 30), length, 2):
		if (rec_dir / f"{f:04d}.png").exists():
			row = load(f).crop((0, 0, 320, 120))
			for dx in [0] + shifts:
				im = first.copy()
				im.paste(row, (dx, 0))
				refs.append(im)
	return refs


def compare(seqs, shots: Path, out: Path, step: int):
	results = []
	for s in seqs:
		rec_dir = ANIM / "frames" / s["source"]
		frames = sorted(p for p in (shots / s["id"]).glob("*.png"))
		if not frames:
			results.append({**s, "error": "no shots"})
			continue
		load_rec = lambda f: converted(Image.open(rec_dir / f"{f:04d}.png")).convert("RGB")  # noqa: E731
		rec_refs = idle_refs(rec_dir, s["length"], s["quiet"], load_rec, s["shifts"])
		smp_refs = [Image.open(frames[0]).convert("RGB")]
		per, rows = [], []
		for p in frames:
			f = int(p.stem)
			if not (rec_dir / f"{f:04d}.png").exists():
				continue
			rec, smp = load_rec(f), Image.open(p).convert("RGB")
			sc = score_frame(rec, rec_refs, smp, smp_refs, s["masks"])
			if sc:
				per.append((f, sc))
			if f % (step * 2) == 0:
				rows.append((f, rec, smp))
		def total(part, field):
			items = [sc[part] for _, sc in per if part in sc]
			roi = sum(x["roi"] for x in items)
			return round(sum(x[field] * x["roi"] for x in items) / roi, 3) if roi else None
		worst = sorted(((f, sc["stage"]["match"]) for f, sc in per if "stage" in sc), key=lambda x: x[1])[:3]
		results.append({**s, "frames": len(per), "overlap": total("stage", "overlap"), "match": total("stage", "match"),
			"members_overlap": total("members", "overlap"), "members_match": total("members", "match"),
			"worst_frames": [[f, round(m, 3)] for f, m in worst]})
		if rows:
			sheet = Image.new("RGB", (960, 224 * len(rows)))
			for i, (f, rec, smp) in enumerate(rows):
				sheet.paste(rec, (0, 224 * i))
				sheet.paste(smp, (320, 224 * i))
				sheet.paste(ImageChops.difference(rec, smp), (640, 224 * i))
			sheet.save(out / f"{s['id']}.png")
	results.sort(key=lambda r: r.get("match") if r.get("match") is not None else -1)
	(out / "scores.json").write_text(json.dumps(results, indent="\t"))
	fmt = lambda v: "-" if v is None else f"{v:.3f}"  # noqa: E731
	lines = ["# Battle animations against the recordings", "",
		"Stage: y 0 to 111 (enemies, their effects, numbers). Members: y 112 to 143 (the previewer's two members stand in other slots than the recording's five).",
		"Overlap: share of the pixels that changed since the first frame (in either picture) that changed in both. Match: share of them whose colours agree.",
		"Left out: each enemy's own idle loop, and the flash and number of a dummy the previewer hits and the recording does not (or the reverse).", "",
		"| Recording | Key | Frames | Stage overlap | Stage match | Members overlap | Members match | Worst stage frames |", "| --- | --- | --- | --- | --- | --- | --- | --- |"]
	for r in results:
		if "error" in r:
			lines.append(f"| {r['id']} | {r['key']} | - | - | - | - | - | {r['error']} |")
		else:
			lines.append(f"| {r['id']} | {r['key']} | {r['frames']} | {fmt(r['overlap'])} | {fmt(r['match'])} | {fmt(r['members_overlap'])} | {fmt(r['members_match'])} | "
				f"{', '.join(f'{f} ({m})' for f, m in r['worst_frames'])} |")
	(out / "scores.md").write_text("\n".join(lines) + "\n")
	return results


def main():
	ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
	ap.add_argument("--assets", type=Path, required=True, help="an asset directory with the animations installed (validate/ is written into it)")
	ap.add_argument("--sample", type=Path, required=True, help="Psiv.Sample.dll (an absolute path: it runs from bindings/)")
	ap.add_argument("--data", type=Path, default=ROOT / "source-material/import/game_full")
	ap.add_argument("--only", default="", help="comma list of recording id prefixes; default the common sequences")
	ap.add_argument("--step", type=int, default=4)
	ap.add_argument("--shots", type=Path, default=ROOT / "source-material/import/previews/anim/shots")
	ap.add_argument("--out", type=Path, default=ROOT / "source-material/import/previews/anim")
	ap.add_argument("--compare-only", action="store_true")
	args = ap.parse_args()
	anims = json.loads((ANIM / "animations.json").read_text())["animations"]
	doc = json.loads((args.assets / "battle_animation.json").read_text())
	only = [p for p in args.only.split(",") if p] or COMMON
	report = json.loads((ANIM / "battle_animation.report.json").read_text())
	seqs = plan_sequences(anims, doc, only, report)
	args.out.mkdir(parents=True, exist_ok=True)
	if not args.compare_only:
		if args.shots.exists():
			shutil.rmtree(args.shots)
		args.shots.mkdir(parents=True)
		log = run_sample(args, seqs, args.shots)
		print(f"sample log: {log}")
	results = compare(seqs, args.shots, args.out, args.step)
	ok = [r for r in results if r.get("match") is not None]
	if ok:
		print(f"{len(ok)} sequences; mean overlap {sum(r['overlap'] for r in ok) / len(ok):.3f}, mean match {sum(r['match'] for r in ok) / len(ok):.3f}")
	for r in results[:12]:
		print(f"  {r.get('match', '-')}  {r.get('overlap', '-')}  {r['id']}  ({r['key']})")


if __name__ == "__main__":
	main()
