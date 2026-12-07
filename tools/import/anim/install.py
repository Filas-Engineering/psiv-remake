"""Install the recorded battle animations into an asset directory.

    ~/tools/venv/bin/python -I tools/import/anim/install.py [--dir source-material/import/assets] [--dir ...]

Reads what to_schema.py wrote beside the recordings (battle_animation.json, battle_animation.assets.json) and, for
each directory, builds a new copy (files hard-linked) with:

    battle_animation.json     the scripts
    effects/anim/NAME.png     each recorded sheet the scripts play, in the art import's colour levels
    figures/anim/*.png        figures with the recorded pictures their poses need appended
    figures/anim/base.json    the art import's figure entries those replace, so to_schema.py reads the originals
    assets.json               `battle_animation`, the sheets as `effects` entries, the figures' new sheets and poses

then swaps it in with two renames (the old one stays as DIR.prev-anim until the next install). convert_assets.py calls
`merge` on its output so a new art import keeps the animations.
"""
import argparse
import json
import os
import shutil
import sys
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from sheetlib import SheetCache, converted, draw_figure, refit  # noqa: E402

ROOT = HERE.parents[2]
ANIM = ROOT / "source-material/import/anim"
BASE = "figures/anim/base.json"
# The Enemy first opening (Battle_Priority $FF) shows no window: loc_52D6's bmi path passes Battle_ShowTransientWindow,
# which only the party's "Surprise Attack!" opens.
OPENING_SELECT = {"step:opening.enemy_first": "psiv.none_step"}
# The Enemy first turn ($EE87) of EnemyAttack_DarkForce2 and EnemyAttack_ProfoundDarkness1 (convert_battle.py
# OPENING_WAITS: the turn's `enemy_waiting`): an intro object with no name window, no ability and no target, which
# ends the turn (Battle_Routine $16) after its frames. loc_3161C (Dark Force 2's, $83C): the backdrop's camera from $79
# down to 0 a frame, 8 frames, then 7 steps of 8 frames; loc_30376 (Profound Darkness's, $864): 8 steps of 8 frames,
# then $7F frames.
OPENING_INTROS = {"dark_force_2": 0x79 + 8 + 7 * 8, "profound_darkness": 8 * 8 + 0x7F}
# loc_30376's wave (loc_303CA, then loc_304AA): every frame $10 goes up 2 and line k of a 64-line table takes
# cos8($10 + 4 * k) (loc_423B0: sin8 of d0 + $40, $7F at most) as its shift; the table goes to plane A's lines 64-119 and
# plane B's lines 120-191 (the figure's 56 rows above its ground line at 120 and the body's rows under it, each part
# counted from its first line; plane B's last 8 lines take Chunk_Table words the routine never writes, left unshifted).
# Full for the first 8 steps of 8 frames, then loc_304AA takes $6 (one more a frame, to $7F) off each shift's size.
OPENING_WAVES = {"profound_darkness": {"type": "wave", "on": "actor", "at": 0, "length": 8 * 8 + 0x7F, "amplitude": 0x7F,
	"wavelength": 256 // 4, "period": 256 // 2, "phase": (0x40 + 2) / 256, "band": 1, "decay": "linear", "hold": 8 * 8,
	"rows": [[-(120 - 64), 0], [0, 64]]}}


def installed(entry: dict) -> bool:
	"""An entry a previous install changed: its sheet is ours, or it has the poses ours add (`a_...`)."""
	return entry.get("image", "").startswith("figures/anim/") or any(n.startswith("a_") for n in entry.get("animations", {}))


def figure_key(entry: dict) -> str:
	return f"{entry['side']}:{entry.get('view', 'side')}:{entry['id']}"


def merge(manifest: dict, out: Path, anim: Path = ANIM) -> dict:
	"""Writes the sheets, figures and scripts into `out` and adds their entries to `manifest` (edited in place)."""
	plan = json.loads((anim / "battle_animation.assets.json").read_text())
	sheets = json.loads((anim / "sheets.json").read_text())["sheets"]
	base_path = out / BASE
	base = json.loads(base_path.read_text()) if base_path.exists() else {}
	figures = manifest.setdefault("figures", [])
	# Entries a previous install changed go back to the art import's first (a new art import's own entries win).
	for i, e in enumerate(figures):
		if installed(e) and figure_key(e) in base:
			figures[i] = json.loads(json.dumps(base[figure_key(e)]))
	cache = SheetCache(anim, sheets, out)

	effects_dir = out / "effects/anim"
	effects_dir.mkdir(parents=True, exist_ok=True)
	ids = set()
	for fx in plan["effects"]:
		converted(Image.open(anim / fx["source"])).save(effects_dir / f"{fx['id']}.png")
		ids.add(fx["id"])
	# Sheets a previous install added and this plan no longer has go too.
	manifest["effects"] = [e for e in manifest.get("effects", []) if e.get("id") not in ids and not e.get("image", "").startswith("effects/anim/")] + \
		[{k: v for k, v in fx.items() if k != "source"} for fx in plan["effects"]]

	by_key = {figure_key(e): e for e in figures}
	changed, skipped = 0, []
	for fp in plan["figures"]:
		key = f"{fp['side']}:{fp['view']}:{fp['id']}"
		entry = by_key.get(key)
		if entry is None:
			skipped.append(f"{key}: not in the manifest")
			continue
		base[key] = json.loads(json.dumps(entry))
		if fp["plan"]:
			fw, fh = entry["frame"]
			img = cache.asset(entry["image"])
			frames = (img.width // fw) * (img.height // fh)
			if frames != fp["plan"]["asset_frames"]:
				skipped.append(f"{key}: the art import's sheet has {frames} frames, the plan {fp['plan']['asset_frames']}: run to_schema.py again")
				continue
			name = f"figures/anim/{fp['side']}_{fp['view']}_{fp['id']}.png"
			fitted = refit(cache, entry, fp["plan"])
			# A body the art import draws under the ground line (convert_assets.py's `foot`: The Profound Darkness's plane
			# B rows 15-23) stays under its poses' recorded pictures, which end at the ground line; its fall goes without.
			under = set()
			if "foot" in entry:
				under = {f for pose, a in fp["animations"].items() if pose != "defeat" for f in a["frames"]}
			draw_figure(cache, entry, fitted, out / name, under)
			entry["image"] = name
			entry["frame"] = fitted["frame"]
			entry["foot"] = fitted["foot"]
		entry.setdefault("animations", {}).update(fp["animations"])
		changed += 1
	base_path.parent.mkdir(parents=True, exist_ok=True)
	base_path.write_text(json.dumps(base, indent="\t") + "\n")
	# Battle_Speed sets $FFFFEE66 = 12 * (speed + 1) frames once (GameMode_LoadBattle), which only the action's name
	# window (loc_4A94), the damage window's hold (Fighter_OpenDamageWindow) and the transient windows (the surprise,
	# Battle_ShowTransientWindow) count: the `banner`, `result` and `opening` steps follow the speed, the motion does not.
	doc = json.loads((anim / "battle_animation.json").read_text())
	doc["settings"]["speed_steps"] = ["banner", "opening", "result"]
	# GameMode_LoadBattle makes the Enemy_Sprites objects and calls Battle_UpdateEnemySprites once; GameMode_Battle calls
	# it every frame after the fade-in, the same 15 calls before Battle_Routine waits on the main options (measured in
	# s21, s48, s54 and s57: 16 calls by the wait, 36 by 20 frames later). Every enemy's run starts on that first call
	# (assets_enemies.py), so the enemies keep in step and read 15 frames as the first command menu opens.
	doc["settings"]["enemy_idle_menu_ms"] = round(15 * 1000 / 60)
	if "psiv.none_step" in doc["scripts"]:
		for key, sid in OPENING_SELECT.items():
			doc["select"].setdefault(key, sid)
	for enemy, frames in OPENING_INTROS.items():
		sid = f"psiv.opening_intro.{enemy}"
		doc["scripts"][sid] = {"phases": {"forward": 0, "banner": 0, "animate": frames, "effect": 0, "result": 0, "back": 0},
			"tracks": [OPENING_WAVES[enemy]] if enemy in OPENING_WAVES else []}
		doc["select"].setdefault(f"enemy:{enemy}/enemy_waiting", sid)
	# Backdrop loops the art import writes beside the pictures they animate (convert_assets.py: the Profound Darkness's).
	for loop_file in sorted((out / "backdrops").glob("*.loop.json")):
		loop = json.loads(loop_file.read_text())
		doc["scripts"].update(loop["scripts"])
		doc["select"].update(loop["select"])
	(out / "battle_animation.json").write_text(json.dumps(doc, separators=(",", ":")))
	manifest["battle_animation"] = "battle_animation.json"
	return {"effects": len(plan["effects"]), "figures": changed, "skipped": skipped}


def link_tree(src: Path, dst: Path):
	def link(a, b):
		try:
			os.link(a, b)
		except OSError:
			shutil.copy2(a, b)
	shutil.copytree(src, dst, copy_function=link, symlinks=True)


def install(directory: Path, anim: Path = ANIM):
	directory = directory.resolve()
	new = directory.with_name(directory.name + ".anim-new")
	prev = directory.with_name(directory.name + ".prev-anim")
	if new.exists():
		shutil.rmtree(new)
	link_tree(directory, new)
	# Files merge() rewrites must not be links into the live directory.
	for rel in ("assets.json", "battle_animation.json", BASE):
		p = new / rel
		if p.exists():
			data = p.read_bytes()
			p.unlink()
			p.write_bytes(data)
	for sub in ("effects/anim", "figures/anim"):
		if (new / sub).exists():
			for p in (new / sub).glob("*.png"):
				p.unlink()
	manifest = json.loads((new / "assets.json").read_text())
	summary = merge(manifest, new, anim)
	(new / "assets.json").write_text(json.dumps(manifest, indent="\t", ensure_ascii=False) + "\n")
	if prev.exists():
		shutil.rmtree(prev)
	os.rename(directory, prev)
	os.rename(new, directory)
	print(f"installed into {directory}: {summary['effects']} effect sheets, {summary['figures']} figures")
	for line in summary["skipped"]:
		print("  skipped", line)


def main():
	ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
	ap.add_argument("--dir", type=Path, action="append", help="an asset directory (repeatable); default source-material/import/assets")
	ap.add_argument("--anim", type=Path, default=ANIM)
	args = ap.parse_args()
	for d in args.dir or [ROOT / "source-material/import/assets"]:
		install(d, args.anim)


if __name__ == "__main__":
	main()
