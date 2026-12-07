#!/usr/bin/env python3
"""Render Phantasy Star IV (USA)'s music and sound effects into the MonoGame sample's audio assets.

Usage:
	python3 -I tools/import/convert_audio.py --disasm PS4DISASM [--rom ROM] [--game DIR] [--out DIR]
		[--rate HZ] [--mono] [--jobs N] [--only NAME ...] [--force] [--check-driver]

Builds psiv_sound (psiv_sound.c, with clang) and runs the game's own sound driver on emulated chips for
every song ($81-$B4), sound effect ($B5-$F7) and special sound effect ($F8-$FA). Each sound becomes one
WAV file under OUT/audio/ (music/ and cue/); OUT/assets.json is an asset manifest with the audio entries
for every id the game data in --game asks for, so OUT works as an asset directory on its own and its
"audio" array merges into a fuller one. OUT/catalog.json lists every rendered sound, OUT/report.txt what
was rendered and what is missing. Everything stays inside source-material/, which git ignores.
tools/import/AUDIO.md documents the emulation, the loop points and the id mapping.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TOOLS = REPO / "tools" / "import"
ROM_SHA1 = "bc7ff6d6a8408f38562bc610f24645cad6c42629"
# psivrecomp's check of its port against BizHawk (tools/soundcheck.py --bizhawk): the 68000's YM2612 and
# PSG writes for every song, 1800 driver ticks each.
BIZHAWK_WRITES = 788683

# The sample's own ids, by the original sound that plays in the same place (AUDIO.md, "Sample ids").
# None: the original makes no sound there, so the cue is a short silence.
SAMPLE_MUSIC = {
	"title": "MusicID_EndOfTheMillennium",       # GameMode_Sega
	"battle_field": "MusicID_MeetThemHeadOn",    # FieldRoutine_Battle
	"battle_town": "MusicID_MeetThemHeadOn",
	"battle_dungeon": "MusicID_MeetThemHeadOn",
	"battle_scripted": "MusicID_DefeatAtABlow",  # most entries of EventBattleMusicData
}
SAMPLE_CUES = {
	"cursor": "SFXID_MovingCursor",
	"confirm": "SFXID_Selection",
	"back": None,
	"refuse": None,
	"menu_open": "SFXID_Selection",              # FieldControls_GetInput: the menu and the system menu
	"menu_close": None,
	"text": None,
	"line": None,
	"save": None,
	"step": None,
	"battle_start": None,
	"hit": "SFXID_Sword",                        # CloseRangeWpns_SoundIndexes: most weapons
	"miss": "SFXID_AttackMiss",
	"critical": None,                            # BattleObj_ClsRngAttackTrail repeats the weapon's own sound (anim)
	"heal": "SFXID_Recovery",
	"status": "SFXID_BuffCast",
	"enemy_down": "SFXID_EnemyKilled",
	"victory": None,                             # the fanfare is presentation.music.victory (build_all.py), a track
	"game_over": None,                           # Battle_DefeatedMsg goes back to the title in silence
	"level_up": None,
	"ice_broken": "SFXID_IceBroken",             # TileColl_IceBlock, the field layout's notice_cues
}
SILENCE = "silence"
# A sound that loops in the driver, played as a cue: its loop repeated up to this long.
CUE_LOOP_SECONDS = 3.0
# A song that ends: this much silence after it, which the loop points hold, so it plays once.
END_PAD_SECONDS = 1.0
# A loop's seam: the chips' free-running phases (held notes, LFO, PSG counters) differ between the loop's start
# and its end, so both points move this much later and the audio before the new end fades into what follows
# the loop's start.
SEAM_SECONDS = 0.025


def fail(message):
	sys.exit(f"convert_audio: {message}")


def snake(name):
	name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", name)
	return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def sound_ids(disasm):
	"""{constant: id} for MusicID_, SFXID_ and SpcSFXID_, checked against the constants' comments."""
	path = disasm / "ps4.constants.asm"
	if not path.exists():
		fail(f"{path} not found (--disasm is the ps4disasm checkout)")
	out = {}
	for line in path.read_text(errors="replace").splitlines():
		m = re.match(r"^((?:MusicID|SFXID|SpcSFXID)_\w+)\s*=\s*id\(\w+\)\s*;\s*\$([0-9A-Fa-f]+)", line)
		if m:
			out[m.group(1)] = int(m.group(2), 16)
	if len([k for k in out if k.startswith("MusicID_")]) != 52 or len([k for k in out if k.startswith("SFXID_")]) != 67:
		fail(f"{path}: expected 52 MusicID_ and 67 SFXID_ constants")
	return out


def game_ids(game_dir):
	"""The audio ids the sample accepts for this data, by kind, as GameData.Load collects them."""
	game = json.loads((game_dir / "game.json").read_text(encoding="utf-8"))
	music, cues, ambient, areas = set(SAMPLE_MUSIC), set(SAMPLE_CUES), set(), {}
	for rel in game["areas"]:
		area = json.loads((game_dir / rel).read_text(encoding="utf-8"))
		areas[area["id"]] = area["kind"].lower()
		music.add(f"{area['kind'].lower()}_{area['id']}")
	# GameData's pattern stops at a dot, so an id with a dot used with `sound` counts as a track there;
	# `misfiled` keeps those, which the manifest cannot give a cue entry
	scripted, used = {}, {}
	pattern = re.compile(r"^\s*(music play|ambient play|sound)\s+([A-Za-z0-9_]+)", re.M)
	full = re.compile(r"^\s*(music play|ambient play|sound)\s+([A-Za-z0-9_.]+)", re.M)
	for rel in game["events"]:
		text = (game_dir / rel).read_text(encoding="utf-8")
		for m in pattern.finditer(text):
			scripted.setdefault(m.group(2), m.group(1))
		for m in full.finditer(text):
			used.setdefault(m.group(2), m.group(1))
	misfiled = set()
	for audio in game.get("presentation", {}).get("audio", []):
		kind = scripted.get(audio)
		if kind is None and used.get(audio) in ("sound", "ambient play"):
			misfiled.add(audio)
			continue
		{"ambient play": ambient, "sound": cues}.get(kind, music).add(audio)
	# The text's `{sound:N}` and `{sound_alt:N}` tags play the ROM's sound N (convert_ui.py's tag values)
	text_sounds = set()
	for lang in game.get("languages", []):
		text = (game_dir / lang["strings"]).read_text(encoding="utf-8")
		text_sounds |= {int(n) for n in re.findall(r"\{sound(?:_alt)?:(\d+)\}", text)}
	return music, cues, ambient, areas, misfiled, text_sounds


def anim_cues(path):
	"""The cues of the battle animation scripts' sound tracks (anim/to_schema.py); the sample plays a cue the
	manifest lacks as a synthesized beep."""
	if not path.exists():
		return set()
	cues = set()
	stack = [json.loads(path.read_text(encoding="utf-8"))]
	while stack:
		node = stack.pop()
		if isinstance(node, dict):
			if node.get("type") == "sound" and "cue" in node:
				cues.add(node["cue"])
			stack += node.values()
		elif isinstance(node, list):
			stack += node
	return cues


def build_helper(out):
	exe = out / "build" / "psiv_sound"
	src = TOOLS / "psiv_sound.c"
	if exe.exists() and exe.stat().st_mtime >= src.stat().st_mtime:
		return exe
	exe.parent.mkdir(parents=True, exist_ok=True)
	cc = shutil.which("clang") or shutil.which("cc")
	if not cc:
		fail("clang not found (psiv_sound.c needs a C compiler)")
	res = subprocess.run([cc, "-O2", "-std=c11", "-Wall", "-Wextra", "-o", str(exe), str(src), "-lm"], capture_output=True, text=True)
	if res.returncode != 0:
		fail(f"building psiv_sound failed:\n{res.stderr}")
	return exe


def read_wav(path):
	with wave.open(str(path)) as w:
		return w.getnchannels(), w.getframerate(), w.readframes(w.getnframes())


def write_wav(path, channels, rate, frames):
	with wave.open(str(path), "wb") as w:
		w.setnchannels(channels)
		w.setsampwidth(2)
		w.setframerate(rate)
		w.writeframes(frames)


def render(exe, rom, job, args):
	"""Runs psiv_sound for one sound; returns its JSON result with the job's fields."""
	kind = "music" if job["rom_id"] <= 0xB4 else "sfx" if job["rom_id"] <= 0xF7 else "spcsfx"
	cmd = [str(exe), str(rom), kind, f"0x{job['rom_id']:02X}", str(job["path"]), "--rate", str(args.rate), "--loop-tail", str(2 * SEAM_SECONDS)]
	if args.mono:
		cmd.append("--mono")
	if kind != "music":
		cmd += ["--max-seconds", "120"]
	res = subprocess.run(cmd, capture_output=True, text=True)
	if res.returncode not in (0, 3) or not res.stdout.strip():
		return dict(job, error=(res.stderr or res.stdout).strip() or f"exit {res.returncode}")
	info = json.loads(res.stdout.strip().splitlines()[-1])
	if res.returncode == 3:
		info["error"] = res.stderr.strip()
	return dict(job, **info)


def finish(job, args):
	"""Post-processing on the rendered file: a song that ends gets silence its loop holds; a looping sound
	played as a cue repeats its loop up to CUE_LOOP_SECONDS and loses its loop points."""
	path = job["path"]
	if job.get("error") or job["samples"] == 0:
		return job
	channels, rate, data = read_wav(path)
	frame = 2 * channels
	if job["group"] == "music" and job["ended"]:
		pad = int(END_PAD_SECONDS * rate)
		n = len(data) // frame
		write_wav(path, channels, rate, data + b"\0" * pad * frame)
		job["loop_start"], job["loop_end"], job["samples"] = n, n + pad, n + pad
		job["plays_once"] = True
	elif job["group"] == "music" and job["loop_end"] is not None:
		ls, le = job["loop_start"], job["loop_end"]
		w = int(SEAM_SECONDS * rate)
		if len(data) // frame >= le + w and le - ls > 4 * w:
			samples = struct.unpack(f"<{len(data) // 2}h", data)
			out = list(samples[: (le + w) * channels])
			for k in range(w):
				t = (k + 1) / w
				for c in range(channels):
					a, b = samples[(le + k) * channels + c], samples[(ls + k) * channels + c]
					out[(le + k) * channels + c] = int(round((1 - t) * a + t * b))
			write_wav(path, channels, rate, struct.pack(f"<{len(out)}h", *out))
			job["loop_start"], job["loop_end"], job["samples"] = ls + w, le + w, le + w
		else:
			write_wav(path, channels, rate, data[: le * frame])
			job["samples"] = le
	elif job["group"] == "cue" and job["loop_end"] is not None:
		ls, le = job["loop_start"], job["loop_end"]
		out = bytearray(data[: le * frame])
		loop = data[ls * frame : le * frame]
		while len(out) // frame < CUE_LOOP_SECONDS * rate and loop:
			out += loop
		write_wav(path, channels, rate, bytes(out))
		job["driver_loop"] = [ls, le]
		job["loop_start"] = job["loop_end"] = None
		job["samples"] = len(out) // frame
	return job


def check_driver(exe, rom, out):
	"""The 68000 writes of every song over 1800 ticks, counted as psivrecomp's soundcheck.py counts them."""
	logs = out / "build" / "juke"
	logs.mkdir(parents=True, exist_ok=True)
	total = 0
	for sid in range(0x81, 0xB5):
		log = logs / f"{sid:02X}.log"
		subprocess.run([str(exe), str(rom), "music", f"0x{sid:02X}", os.devnull, "--juke", "1800", "--write-log", str(log)], check=True)
		ticks = {}
		for line in log.read_text().splitlines():
			p = line.split()
			if p[1] == "z80ram":
				continue
			ticks.setdefault(int(p[0]), []).append(("psg", None, int(p[2], 16)) if p[1] == "psg" else (p[1], int(p[2], 16), int(p[3], 16)))
		order = sorted(ticks)
		first = next((t for t in order if any(c != "psg" and 0xB0 <= r <= 0xB6 for c, r, _ in ticks[t])), None)
		if first is None:
			idle = [("ym0", 0x27, 0), ("ym0", 0x27, 0)]
			first = next((t for t in order[1:] if ticks[t] and ticks[t][:2] != idle), None)
		total += sum(len(ticks.get(t, [])) for t in range(first, 1803))
	print(f"driver check: {total} 68000 sound writes over 52 songs x 1800 ticks; psivrecomp's BizHawk reference {BIZHAWK_WRITES}"
		+ (" (identical)" if total == BIZHAWK_WRITES else " (DIFFERENT)"))
	return total == BIZHAWK_WRITES


def main():
	ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
	ap.add_argument("--disasm", type=Path, required=True, help="community disassembly (ps4disasm), for the sound names")
	ap.add_argument("--rom", type=Path, default=Path(os.environ["PSIV_ROM"]) if os.environ.get("PSIV_ROM") else REPO / "source-material" / "usa" / "psiv-usa.md")
	ap.add_argument("--game", type=Path, default=REPO / "source-material" / "import" / "game_full", help="game data whose audio ids the manifest covers")
	ap.add_argument("--anim", type=Path, default=REPO / "source-material" / "import" / "anim" / "battle_animation.json", help="anim/to_schema.py's battle animation scripts, whose sound cues the manifest also covers")
	ap.add_argument("--extras", type=Path, default=REPO / "source-material" / "import" / "areas" / "meta" / "extras.json", help="convert_maps.py's per-area music")
	ap.add_argument("--out", type=Path, default=REPO / "source-material" / "import" / "audio")
	ap.add_argument("--rate", type=int, default=44100)
	ap.add_argument("--mono", action="store_true", help="mix down to mono (the original is stereo)")
	ap.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
	ap.add_argument("--only", nargs="*", help="render only these names (motabia_town, selection, ...)")
	ap.add_argument("--force", action="store_true", help="render again even when a file with the same settings exists")
	ap.add_argument("--check-driver", action="store_true", help="also compare the driver's writes with psivrecomp's BizHawk count")
	args = ap.parse_args()

	if not args.rom.exists():
		fail(f"{args.rom}: no ROM (pass --rom or set PSIV_ROM)")
	if hashlib.sha1(args.rom.read_bytes()).hexdigest() != ROM_SHA1:
		fail(f"{args.rom}: not the Phantasy Star IV (USA) ROM (SHA1 {ROM_SHA1})")
	consts = sound_ids(args.disasm)
	out = args.out
	(out / "audio" / "music").mkdir(parents=True, exist_ok=True)
	(out / "audio" / "cue").mkdir(parents=True, exist_ok=True)
	exe = build_helper(out)
	if args.check_driver and not check_driver(exe, args.rom, out):
		fail("the driver's writes differ from the reference")

	# every sound in the ROM, once
	jobs = {}
	for const, rom_id in sorted(consts.items(), key=lambda kv: kv[1]):
		name = snake(const.split("_", 1)[1])
		group = "music" if const.startswith("MusicID_") else "cue"
		jobs[const] = {"const": const, "rom_id": rom_id, "name": name, "group": group,
			"id": f"music.{name}" if group == "music" else f"sfx_{name}",
			"file": f"audio/{group}/{name}.wav", "path": out / "audio" / group / f"{name}.wav"}
	settings = {"rate": args.rate, "mono": args.mono, "source": hashlib.sha1((TOOLS / "psiv_sound.c").read_bytes()).hexdigest(),
		"post": [CUE_LOOP_SECONDS, END_PAD_SECONDS, SEAM_SECONDS]}
	catalog_path = out / "catalog.json"
	old = json.loads(catalog_path.read_text()) if catalog_path.exists() else {}
	done = {}
	todo = []
	for const, job in jobs.items():
		prev = old.get("sounds", {}).get(const)
		if args.only is not None and job["name"] not in args.only:
			if prev and job["path"].exists():
				done[const] = dict(job, **{k: v for k, v in prev.items() if k not in job})
			continue
		if not args.force and prev and old.get("settings") == settings and job["path"].exists():
			done[const] = dict(job, **{k: v for k, v in prev.items() if k not in job})
		else:
			todo.append(job)
	if todo:
		print(f"rendering {len(todo)} sounds with {args.jobs} jobs...", flush=True)
		with ThreadPoolExecutor(max_workers=args.jobs) as pool:
			for r in pool.map(lambda j: render(exe, args.rom, j, args), todo):
				r = finish(r, args)
				done[r["const"]] = r
				state = r.get("error") or ("plays once" if r.get("plays_once") else "loops" if r.get("loop_end") is not None
					else "loops in the driver, repeated as a cue" if r.get("driver_loop") else "ends")
				print(f"  ${r['rom_id']:02X} {r['name']}: {r.get('samples', 0) / args.rate:.1f} s, {state}", flush=True)

	# a short silence for the sample cues the original has no sound for
	silence = out / "audio" / "cue" / f"{SILENCE}.wav"
	write_wav(silence, 1 if args.mono else 2, args.rate, b"\0" * (2 if args.mono else 4) * (args.rate // 100))

	by_const = done
	playable = lambda c: c in by_const and not by_const[c].get("error") and by_const[c].get("samples", 0) > 0
	music_ids, cue_ids, ambient_ids, areas, misfiled, text_sounds = game_ids(args.game)
	cue_ids |= {j["id"] for j in by_const.values() if j["rom_id"] in text_sounds and j["group"] == "cue"}
	cue_ids |= anim_cues(args.anim)
	extras = json.loads(args.extras.read_text()) if args.extras.exists() else {}
	by_id = {j["id"]: c for c, j in by_const.items()}

	entries, gaps, mapping = [], [], {}

	def music_entry(aid, const):
		j = by_const[const]
		e = {"kind": "music", "id": aid, "file": j["file"]}
		if j.get("loop_end") is not None:
			e["loop_start"], e["loop_end"] = j["loop_start"], j["loop_end"]
		entries.append(e)
		mapping[aid] = const

	for aid in sorted(music_ids):
		const = None
		if aid in SAMPLE_MUSIC:
			const = SAMPLE_MUSIC[aid]
		elif aid in by_id:
			const = by_id[aid]
		else:
			kind, _, area = aid.partition("_")
			if area in areas and areas[area] == kind and area in extras:
				const = "MusicID_" + extras[area]["music"]
			elif area in areas and areas[area] == kind:
				# An area no map of the original has (the events import's black scene area): silence.
				entries.append({"kind": "music", "id": aid, "file": f"audio/cue/{SILENCE}.wav"})
				mapping[aid] = None
				continue
		if const and playable(const):
			music_entry(aid, const)
		else:
			gaps.append(f"music {aid}: no original track" + (f" ({const} did not render)" if const else ""))
	for aid in sorted(cue_ids):
		if aid in SAMPLE_CUES and SAMPLE_CUES[aid] is None:
			entries.append({"kind": "cue", "id": aid, "file": f"audio/cue/{SILENCE}.wav"})
			mapping[aid] = None
			continue
		const = SAMPLE_CUES.get(aid) or by_id.get(aid)
		if const and playable(const):
			entries.append({"kind": "cue", "id": aid, "file": by_const[const]["file"]})
			mapping[aid] = const
		else:
			gaps.append(f"cue {aid}: no original sound" + (f" ({const} is empty in the ROM)" if const else ""))
	for aid in sorted(ambient_ids):
		const = by_id.get(aid)
		if const and playable(const):
			e = {"kind": "ambient", "id": aid, "file": by_const[const]["file"]}
			if by_const[const].get("loop_end") is not None:
				e["loop_start"], e["loop_end"] = by_const[const]["loop_start"], by_const[const]["loop_end"]
			elif by_const[const].get("driver_loop"):
				# A looping effect rendered as a cue (the special effects): its driver loop is still the file's start.
				e["loop_start"], e["loop_end"] = by_const[const]["driver_loop"]
			entries.append(e)
			mapping[aid] = const
		else:
			gaps.append(f"ambient {aid}: no original loop")
	entries.sort(key=lambda e: (e["kind"], e["id"]))
	for aid in sorted(misfiled):
		gaps.append(f"cue {aid}: the scripts play it with `sound`, but the sample's GameData reads ids only up to a dot and takes it for a track; "
			f"{by_const[by_id[aid]]['file'] if aid in by_id else 'no file'} is ready for it")

	manifest = {"version": 1, "audio": entries}
	(out / "assets.json").write_text(json.dumps(manifest, indent="\t") + "\n")
	keep = ("rom_id", "name", "id", "file", "samples", "rate", "channels", "loop_start", "loop_end", "loop_frames", "loop_exact",
		"loop_left_out", "driver_loop", "ended", "plays_once", "peak", "clipped", "errors", "error")
	catalog = {"settings": settings, "sounds": {c: {k: j[k] for k in keep if k in j} for c, j in sorted(by_const.items(), key=lambda kv: kv[1]["rom_id"])}}
	catalog_path.write_text(json.dumps(catalog, indent="\t") + "\n")

	# report
	lines = []
	songs = [j for j in by_const.values() if j["group"] == "music"]
	effects = [j for j in by_const.values() if j["group"] == "cue"]
	ok = lambda js: [j for j in js if not j.get("error") and j.get("samples", 0) > 0]
	lines.append(f"songs: {len(ok(songs))}/{len(songs)} rendered; sound effects: {len(ok(effects))}/{len(effects)} rendered")
	for j in sorted(by_const.values(), key=lambda j: j["rom_id"]):
		if j.get("error"):
			state = "ERROR " + j["error"]
		elif j.get("samples", 0) == 0:
			state = "empty in the ROM (no tracks)"
		elif j.get("plays_once"):
			state = "plays once"
		elif j.get("loop_end") is not None:
			ls, le = j["loop_start"], j["loop_end"]
			how = "exact" if j.get("loop_exact") else "loose (the tempo divider's phase differs at the seam)"
			if j.get("loop_left_out"):
				how = f"without track(s) {', '.join(j['loop_left_out'])}, which drift against the rest"
			state = f"intro {ls / args.rate:.1f} s, loop {(le - ls) / args.rate:.1f} s, {how}"
		elif j.get("driver_loop"):
			state = f"loops in the driver; as a cue its loop repeats to {j['samples'] / args.rate:.1f} s"
		else:
			state = f"ends, {j['samples'] / args.rate:.2f} s"
		lines.append(f"  ${j['rom_id']:02X} {j['id']}: {state}; peak {j.get('peak', 0):.2f}")
	lines.append(f"manifest: {len(entries)} entries for {args.game} "
		f"({sum(e['kind'] == 'music' for e in entries)} music, {sum(e['kind'] == 'cue' for e in entries)} cue, {sum(e['kind'] == 'ambient' for e in entries)} ambient)")
	silent = sorted(k for k, v in mapping.items() if v is None)
	if silent:
		lines.append(f"  silent cues (the original makes no sound there): {', '.join(silent)}")
	lines.append(f"  gaps: {len(gaps)}")
	lines += ["    " + g for g in gaps]
	used = set(v for v in mapping.values() if v)
	unused = [by_const[c]["id"] for c in by_const if c not in used and playable(c)]
	lines.append(f"  rendered but asked for by no id of this game data ({len(unused)}): {', '.join(sorted(unused))}")
	(out / "report.txt").write_text("\n".join(lines) + "\n")
	print("\n".join(lines[:1] + lines[-4:]))


if __name__ == "__main__":
	main()
