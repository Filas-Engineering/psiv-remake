# Battle verification against the original

These scripts play many battles of Phantasy Star IV (USA) on the headless Genesis Plus GX harness
(`tools/import/capture`), log every action with the RAM the game read, and compare each logged number with what the
remake's rules core computes from the converted data. Logs and results stay in `source-material/import/verify/`, which
git ignores; never commit them.

## Run

Needs the capture harness and its checkpoint states (`tools/import/capture/README.md`, run `capture.py` once), the
converted data (`source-material/import/core`, from `build_all.py`) and `core/build/librules.a` (`make -C core`).

```bash
clang++ -std=c++17 -O1 -Icore/include tools/import/verify/remake_probe.cpp core/build/librules.a \
	-o source-material/import/verify/remake_probe
for s in basement motavia_attack members_a members_b defend items escape groups bosses levelup levelup_b boss_igglanova; do
	~/tools/venv/bin/python -I tools/import/verify/battlelog.py $s
done
~/tools/venv/bin/python -I tools/import/verify/analyze.py
```

The battles take about 20 minutes, the analysis seconds. `battlelog.py --list` prints the scenarios; `--battles N`
overrides a scenario's count. The same scenario and `--seed` give the same log on this core.

* `battlelog.py`: the scenarios (start state, setup, walking, command policy) and the logger. It enters commands
  through the battle menus as a player would. Its only RAM writes are setup, each logged as a `setup` line: the party
  members, experience one short of the next level, hit and technique points between battles, an item kit, and which
  formation group or event battle the next encounter draws. None writes a stat, a damage value, a roll or the RNG.
* `romdata.py`: the ROM's battle tables read the way the battle code reads them (offsets from the disassembly).
* `remake_probe.cpp`: the rules core's own numbers (member stats at a level with equipment, enemy stats, the damage
  and heal formulas) for the converted data, one query per line.
* `analyze.py`: the comparison. Writes `events.jsonl` (every checked event, both sides' inputs, the verdict and the
  term at fault), `summary.json` (counts and observed against expected rates) and `mismatches.md` (the table), and
  copies the data it read to `core_snapshot/`.
