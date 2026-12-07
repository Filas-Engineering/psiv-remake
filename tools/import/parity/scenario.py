"""Parity scenarios: one list of steps both games play.

A scenario file (tools/import/parity/scenarios/NAME.txt):

    # comment
    title: The opening, from power-on to the Academy
    resume: academy            the capture state the original starts from (source-material/import/capture/states);
                               without it the original starts at power-on
    ignore: CHECK ...          checks not reported for this scenario (say why in a comment: a start the two runs do not share)
    dev: on                    the remake runs with the developer tools, for `dev` lines in its setup (a warp, encounters off);
                               such a game is marked and shows the DEV badge, which the screenshot check masks
    input: classic             the remake's scripted keys take the sample's classic field input (a step starts some 14 frames after
                               the press); without it they go the way a key pressed in the window does (`fieldinput realtime`)
    setup:                     sample script lines that bring the remake to the same point, to `end` (not compared)
        press Enter
    end
    STEP ...                   a step both games play
    o: STEP ...                the original only (the capture harness's commands, tools/import/capture/capture.py)
    r: LINE                    the remake only: a line of the sample's script language, as it is

Steps (frames are the original's, 59.92 a second; the remake's 16 ms frames are scaled):

    tap KEYS [COUNT]           press and release: U D L R, A (menu), B (back), C (confirm), S (start)
    hold KEYS N                hold for N frames
    wait N                     N frames with no input
    goto X Y [held]            walk the leader to a cell of the import's grids; with `held`, the remake does not
                               click-walk but holds the original's direction keys of the step for as long (a cell
                               people block, which the original's walk pushes on toward)
    face DIR                   turn toward U D L R
    talk [MAX [QUIET]]         confirm, then read every line through
    clear [MAX [QUIET]]        read every line through until the field has control again
    settle                     wait for the field after a door
    untilmap [MAX]             read lines through until the area changes
    fight                      confirm through a battle until the field returns
    mark NAME                  a checkpoint: state snapshot and screenshot on both sides, compared
    watch NAME N [KEYS]        N frames, everyone's position recorded (KEYS held meanwhile)
    note TEXT                  kept in the event log
"""
import re
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent


def snake(name: str) -> str:
	name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", name)
	return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def extensions() -> tuple[dict, dict]:
	"""Steps that modules beside this one add: every ext_*.py may define ORIG = {step: f(runner, args)}, played on the
	original (runner.emu is the observed Emu: r8, r16, w8, run, tap, emit; a RAM write must go through `runner.setup`,
	which logs it), and REMAKE = {step: f(build, step)}, which appends sample script lines to build.lines."""
	import importlib
	import sys
	orig, remake = {}, {}
	sys.path.insert(0, str(HERE))
	for path in sorted(HERE.glob("ext_*.py")):
		module = importlib.import_module(path.stem)
		for table, mine in ((orig, getattr(module, "ORIG", {})), (remake, getattr(module, "REMAKE", {}))):
			twice = sorted(set(table) & set(mine))
			if twice:
				raise SystemExit(f"{path.name}: step {', '.join(twice)} is already defined by another ext module")
			table.update(mine)
	return orig, remake


@dataclass
class Step:
	index: int
	side: str               # both, orig, remake
	words: list[str]
	text: str
	line: int


@dataclass
class Scenario:
	name: str
	title: str = ""
	resume: str | None = None
	setup: list[str] = field(default_factory=list)
	steps: list[Step] = field(default_factory=list)
	seed: int = 7
	ignore: list[str] = field(default_factory=list)
	dev: bool = False
	classic: bool = False


def load(name: str) -> Scenario:
	path = Path(name) if name.endswith(".txt") else HERE / "scenarios" / f"{name}.txt"
	if not path.exists():
		path = HERE / "scenarios/wip" / f"{name}.txt"       # being written: played by name, not by the gate's full run
	sc = Scenario(path.stem)
	in_setup = False
	for n, raw in enumerate(path.read_text().splitlines(), 1):
		line = raw.split("#")[0].strip()
		if not line:
			continue
		if in_setup:
			if line == "end":
				in_setup = False
			else:
				sc.setup.append(line)
			continue
		if line == "setup:":
			in_setup = True
		elif line.startswith("title:"):
			sc.title = line[6:].strip()
		elif line.startswith("resume:"):
			sc.resume = line[7:].strip()
		elif line.startswith("ignore:"):
			sc.ignore += line[7:].split()
		elif line.startswith("input:"):
			sc.classic = line[6:].strip() == "classic"
		elif line.startswith("dev:"):
			sc.dev = line[4:].strip() == "on"
		elif line.startswith("seed:"):
			sc.seed = int(line[5:])
		elif line.startswith("o:"):
			sc.steps.append(Step(len(sc.steps), "orig", line[2:].split(), line[2:].strip(), n))
		elif line.startswith("r:"):
			sc.steps.append(Step(len(sc.steps), "remake", line[2:].split(), line[2:].strip(), n))
		else:
			sc.steps.append(Step(len(sc.steps), "both", line.split(), line, n))
	return sc
