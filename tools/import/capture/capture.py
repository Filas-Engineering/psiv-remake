"""Play a capture recipe on Genesis Plus GX and write reference frames.

    ~/tools/venv/bin/python -I tools/import/capture/capture.py [RECIPE] \
        [--rom ROM] [--out DIR] [--resume CHECKPOINT] [--stop CHECKPOINT] \
        [-e "COMMANDS"] [--scale N]

The recipe is played from power-on, or from a checkpoint state a previous
run saved (`--resume`). The run is deterministic: the same recipe from the
same start gives the same frames. `-e` runs extra commands after the recipe
(or after `--stop`), separated by ";", to explore from there.

Recipe commands, one per line (# starts a comment):

    hold KEYS N         hold pad keys (U D L R A B C S) for N frames
    wait N              N frames with no keys
    tap KEYS [COUNT]    press 4 frames, release 12, COUNT times
    goto X Y            walk the leader to cell (X, Y) (nav.py; the import's cells, as in opening.txt);
                        random battles on the way are fought with `fight`
    settle [MAX]        wait until the field has run for 40 frames in a row (after a door), fighting
                        any battle that starts meanwhile
    autofight on|off    whether goto fights the battles it runs into (default on)
    fight [COND]        tap C through a battle (everyone attacks) until the field returns, or COND holds;
                        logs every HP change with the damage list
    encounter [KEYS]    walk back and forth (default LR, 24 frames each) until a battle starts
    face DIR            press DIR for 2 frames (turns toward a blocking NPC or counter)
    talk [MAX [QUIET]]  tap C, then clear
    step DIR N          hold DIR until the camera has moved N 16-pixel steps (or 600 frames)
    clear [MAX [QUIET]] while a field text window is open, tap C; stops after MAX frames,
                        or once no window has been open for QUIET frames (default 60)
    until COND [max N] [keys K] [every N]
                        run until COND holds, holding K or tapping K every N frames
                        COND: r8|r16|r32 ADDR OP VALUE, hex ADDR/VALUE, OP in == != < > <= >= &
    shot NAME           write OUT/NAME.png (native) and OUT/NAME@Nx.png
    shot2 NAME [N]      shot NAME, N frames (default 16), shot NAME_b (cursors blink)
    checkpoint NAME     save OUT/states/NAME.state (resume point)
    load NAME           go back to a checkpoint of this run (each menu page from the same field)
    ram NAME            write OUT/ram/NAME.bin (68K RAM $FF0000-$FFFFFF)
    sram NAME           write OUT/states/NAME.srm (battery RAM)
    poke ADDR VAL       write a byte to 68K RAM (only for probing; never in the main recipe)
    party               print the party's level, HP and TP from Character_Stats
    battle              print every fighter's HP and the last damage list
    log TEXT            print TEXT with the frame number
"""
import argparse
import operator
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gpgx import Emu  # noqa: E402
import nav  # noqa: E402
import psivram  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
OPS = {"==": operator.eq, "!=": operator.ne, "<": operator.lt, ">": operator.gt, "<=": operator.le,
	">=": operator.ge, "&": lambda a, b: (a & b) != 0}


def parse(text: str):
	cmds = []
	for n, line in enumerate(text.splitlines(), 1):
		line = line.split("#")[0].strip()
		if line:
			cmds.append((n, line.split()))
	return cmds


def cond(emu: Emu, words):
	size, addr, op, val = words[:4]
	read = {"r8": emu.r8, "r16": emu.r16, "r32": emu.r32}[size]
	return OPS[op](read(int(addr, 16)), int(val, 16))


class Runner:
	def __init__(self, emu: Emu, out: Path, scale: int, maps):
		self.emu, self.out, self.scale, self.maps = emu, out, scale, maps
		self.autofight = True

	def do(self, words):
		e, op, a = self.emu, words[0], words[1:]
		if op == "hold":
			e.run(int(a[1]), a[0])
			e.set_pad("")
		elif op == "wait":
			e.run(int(a[0]), "")
		elif op == "tap":
			for _ in range(int(a[1]) if len(a) > 1 else 1):
				e.tap(a[0], 4, 12)
		elif op == "goto":
			map0 = e.r16(0xEC28)
			for _ in range(20):
				ok = nav.goto(e, self.maps, (int(a[0]), int(a[1])))
				if ok or not self.autofight or e.r16(0xEF00) not in (0x10, 0x14):
					break
				self.do(["fight"])
				self.do(["settle"])
			cell, _ = nav.leader_cell(e)
			if not ok and e.r16(0xEC28) == map0:
				print(f"  goto {a[0]} {a[1]}: stopped at {cell} map={e.r16(0xEC28):04X} mode={e.r16(0xEF00):02X}"
					f" text={psivram.text_open(e)} @ {e.frames}")
		elif op == "autofight":
			self.autofight = a[0] == "on"
		elif op == "fight":
			# every command C: COMD, then each member's first command (attack); HP changes are logged
			t, hp = 0, psivram.hp_snapshot(e)
			while e.r16(0xEF00) in (0x10, 0x14) and t < 20000 and not (a and cond(e, a)):
				e.run(1, "C" if t % 20 < 4 else "")
				t += 1
				now = psivram.hp_snapshot(e)
				if now != hp and e.r16(0xEF00) == 0x14:
					print(f"  @{e.frames} " + psivram.hp_change(e, hp, now))
				hp = now
			e.set_pad("")
			print(f"  fight over @ {e.frames}: {psivram.party_line(e)}")
		elif op == "encounter":
			# walk back and forth until a random battle starts
			keys = a[0] if a else "LR"
			for t in range(6000):
				if e.r16(0xEF00) in (0x10, 0x14):
					break
				if psivram.text_open(e):
					e.tap("C", 4, 16)
					continue
				e.run(1, keys[(t // 24) % len(keys)])
			e.set_pad("")
		elif op == "settle":
			steady = 0
			for _ in range(int(a[0]) if a else 900):
				if e.r16(0xEF00) == 0x14:
					self.do(["fight"])
				steady = steady + 1 if e.r16(0xEF00) == 0x0C else 0
				if steady >= 40:
					break
				e.run(1, "")
		elif op == "face":
			e.run(2, a[0])
			e.run(10, "")
		elif op == "talk":
			e.tap("C", 4, 20)
			self.do(["clear"] + a)
		elif op == "step":
			steps, start, moved = int(a[1]), psivram.camera(e), 0
			for _ in range(600):
				e.run(1, a[0])
				cam = psivram.camera(e)
				moved = max(abs(cam[0] - start[0]), abs(cam[1] - start[1])) // 16
				if moved >= steps:
					break
			e.set_pad("")
			e.run(2)
		elif op == "clear":
			limit, patience = int(a[0]) if a else 3000, int(a[1]) if len(a) > 1 else 60
			quiet = t = 0
			while t < limit and quiet < patience:
				if psivram.text_open(e):
					quiet = 0
					e.tap("C", 4, 16)
					t += 20
				else:
					e.run(1)
					quiet, t = quiet + 1, t + 1
		elif op == "until":
			c = a[:4]
			opts = dict(zip(a[4::2], a[5::2]))
			limit, keys, every = int(opts.get("max", "3000")), opts.get("keys", ""), int(opts.get("every", "0"))
			for t in range(limit):
				if cond(e, c):
					break
				if every and keys:
					e.run(1, keys if t % every < 4 else "")
				else:
					e.run(1, keys)
			else:
				print(f"  until {' '.join(c)}: not met after {limit} frames", file=sys.stderr)
			e.set_pad("")
		elif op == "shot":
			e.screenshot(self.out / f"{a[0]}.png", self.scale)
			print(f"  shot {a[0]} @ frame {e.frames}")
		elif op == "shot2":
			# the menu cursors blink: a second frame half a blink later
			self.do(["shot", a[0]])
			e.run(int(a[1]) if len(a) > 1 else 16, "")
			self.do(["shot", a[0] + "_b"])
		elif op == "checkpoint":
			e.save_state(self.out / "states" / f"{a[0]}.state")
		elif op == "load":
			e.load_state(self.out / "states" / f"{a[0]}.state")
		elif op == "ram":
			p = self.out / "ram" / f"{a[0]}.bin"
			p.parent.mkdir(parents=True, exist_ok=True)
			p.write_bytes(e.ram())
		elif op == "sram":
			p = self.out / "states" / f"{a[0]}.srm"
			p.parent.mkdir(parents=True, exist_ok=True)
			p.write_bytes(e.sram())
		elif op == "poke":
			e.w8(int(a[0], 16), int(a[1], 16))
		elif op == "party":
			print(f"  frame {e.frames}: " + psivram.party_line(e))
		elif op == "battle":
			print(f"  frame {e.frames}:\n" + psivram.battle_report(e))
		elif op == "log":
			print(f"  frame {e.frames}: {' '.join(a)} | mode={e.r16(0xEF00):02X} map={e.r16(0xEC28):04X}")
		else:
			raise SystemExit(f"unknown command {op}")


def main():
	ap = argparse.ArgumentParser()
	ap.add_argument("recipe", nargs="?", default=str(Path(__file__).with_name("recipe.txt")))
	ap.add_argument("--rom", default=str(ROOT / "source-material/import/rom/psiv-usa.bin"))
	ap.add_argument("--out", default=str(ROOT / "source-material/import/capture"))
	ap.add_argument("--areas", default=str(ROOT / "source-material/import/game_full/areas"))
	ap.add_argument("--disasm", default=str(Path.home() / "ps4-sega/psivrecomp/disasm/ps4disasm"))
	ap.add_argument("--resume")
	ap.add_argument("--stop")
	ap.add_argument("-e", "--extra", default="")
	ap.add_argument("--scale", type=int, default=3)
	args = ap.parse_args()
	out = Path(args.out)
	emu = Emu(Path(args.rom), workdir=out / ".work")
	maps = nav.Maps(Path(args.areas), Path(args.disasm) / "ps4.constants.asm")
	run = Runner(emu, out, args.scale, maps)
	cmds = parse(Path(args.recipe).read_text()) if args.recipe != "-" else []
	start = 0
	if args.resume:
		emu.load_state(out / "states" / f"{args.resume}.state")
		start = next(i for i, (_, w) in enumerate(cmds) if w == ["checkpoint", args.resume]) + 1
	for n, words in ([] if args.stop and args.stop == args.resume else cmds[start:]):
		run.do(words)
		if args.stop and words == ["checkpoint", args.stop]:
			break
	for chunk in filter(None, (c.strip() for c in args.extra.split(";"))):
		run.do(chunk.split())
	print(f"done at frame {emu.frames}: mode={emu.r16(0xEF00):02X} map={emu.r16(0xEC28):04X} "
		f"window_end={emu.r16(0xEC98):04X} cam={psivram.camera(emu)}")


if __name__ == "__main__":
	main()
