# Battle verification against the original

These scripts play many battles of Phantasy Star IV (USA) on the headless Genesis Plus GX harness
(`tools/import/capture`), log every action with the RAM the game read, and compare each logged number with what the
remake's rules core computes from the converted data. Logs and results stay in `source-material/import/verify/`, which
git ignores; never commit them.

## Run

Needs the capture harness and its checkpoint states (`tools/import/capture/README.md`, run `capture.py` once), the
converted data (`source-material/import/core`, from `build_all.py`) and `core/build/librules.a` (`make -C core`).

```bash
make -C core
clang++ -std=c++17 -O1 -Icore/include tools/import/verify/remake_probe.cpp core/build/librules.a \
	-o source-material/import/verify/remake_probe
clang++ -std=c++17 -O1 -Icore/include tools/import/verify/vehicle_sim.cpp core/build/librules.a \
	-o source-material/import/verify/vehicle_sim
for s in basement motavia_attack members_a members_b defend items escape groups bosses levelup levelup_b boss_igglanova \
		vehicle_ice_digger vehicle_ice_digger_nspher vehicle_land_rover vehicle_hydrofoil vehicle_escape \
		levelup_high levelup_high_b boss_tree boss_refaze; do
	~/tools/venv/bin/python -I tools/import/verify/battlelog.py $s
done
~/tools/venv/bin/python -I tools/import/verify/analyze.py
~/tools/venv/bin/python -I tools/import/verify/encounters.py
source-material/import/verify/vehicle_sim source-material/import/verify/core_snapshot ice_digger formation_132 vehicle_n_spher 400
```

The battles take about 25 minutes (scenarios can run as separate processes at once), the analysis and the encounter
measurement under a minute each. `battlelog.py --list` prints the scenarios; `--battles N`
overrides a scenario's count. The same scenario and `--seed` give the same log on this core.

* `battlelog.py`: the scenarios (start state, setup, walking, command policy) and the logger. It enters commands
  through the battle menus as a player would. Its only RAM writes are setup, each logged as a `setup` line: the party
  members, experience one short of the next level, hit and technique points between battles, an item kit, and which
  formation group or event battle the next encounter draws. None writes a stat, a damage value, a roll or the RNG.
  Vehicle scenarios also set Vehicle_Index while the battle loads and runs and the world map whose vehicle formation
  group it draws (one battle per state load); `levelup_high` sets the level word, so only the level-up is compared.
* `encounters.py`: the encounter rate per finished step on foot and with Vehicle_Index set on the field (each battle
  cancelled the frame it is flagged, a logged setup write), and real battles escaped by RUN for the counter at $ECE4
  and the steps to the next battle. Writes `encounters.json`.
* `vehicle_sim.cpp`: the rules core playing a vehicle battle many times with one command per round (wins, rounds,
  damage per hit), to compare with the logged vehicle battles and to try a data fix on a copy of the data.
* `romdata.py`: the ROM's battle tables read the way the battle code reads them (offsets from the disassembly).
* `remake_probe.cpp`: the rules core's own numbers (member stats at a level with equipment, enemy stats, the damage
  and heal formulas) for the converted data, one query per line.
* `analyze.py`: the comparison, with rules.json's options (Defend from the defender's turn, the floor of 1 at
  property 0, the critical bonus's low byte, the 16-bit spread product, the first-round escape, the foe weights, byte
  stat raises), `stat_permille` and items' `stat_value`. Writes `events.jsonl` (every checked event, both sides' inputs, the verdict and the
  term at fault), `summary.json` (counts and observed against expected rates) and `mismatches.md` (the table), and
  copies the data it read to `core_snapshot/`.

## Join points

```bash
~/tools/venv/bin/python -I tools/import/verify/joins.py   # a few seconds
```

* `joins.py`: every character's stat block in the `newgame` state (InitializeCharStats fills all eleven from
  InitialCharStats, and nothing changes a character's level, experience, stats or abilities before it joins) against
  the converted data at its join level: level against `join_levels`, total experience against the `experience_table`
  total of that level, maximum HP and TP and the four stats against the `level_stats` row, equipment and abilities.
  Core keeps the experience carried within a level, so a member joining with 0 there has the original's total and
  the original's cost to its next level.

## Late-game event battles with a late-game party

```bash
~/tools/venv/bin/python -I tools/import/verify/finalboss.py pd_remake_party pd_player pd_player_plus5   # about 2 minutes each
~/tools/venv/bin/python -I tools/import/verify/finalfight.py > source-material/import/verify/final/finalfight.txt
~/tools/venv/bin/python -I tools/import/verify/analyze.py --logs source-material/import/verify/final/logs \
	--out source-material/import/verify/final
```

* `finalboss.py`: an event battle (The Profound Darkness, event battle 26) against a party set up from the Motavia
  checkpoint the way the game's level-up leaves one (the ROM's level row and the techniques and skills the rows
  teach), with equipment written and then applied by the game's own EQUIP and STATE windows (UpdatePartyElemProps,
  UpdateCharModStats). Commands follow a setup's macro (the playthrough's) or `player_steps` (Barrier and Deban again
  after Canceling, heals for the hurt). The ally cursor follows Battle_PickTargetChar's order (4 2 1 3 5). Logs go to
  `source-material/import/verify/final/logs` in battlelog.py's format; `--list` prints the setups.
* The `late_NN` setups fight the other late event battles NN (D-Elm-Lars 12, the Zombies 13, Xe-A-Thoul 14, Spector
  15, Lashiec 16, Dark Force 1 to 3 9, 17 and 18, the Servants 20, the Dominators 21, De-Vars 22, Sa-Lews 23, Ryre 24)
  with the same party and `player_steps`, three battles each (a minute or two per setup; four processes with their
  own `--out` at once, then their logs in one directory for `analyze.py --logs` and `finalfight.py --logs`).
* `pd_kill_first_form` and `pd_kill_second_form` set a Profound Darkness form's HP to 1 at a command phase (`enemy_hp`,
  a logged setup; the second after the first form took its next form at half HP while the party defended), so the
  first party hit kills it before its turn: the battle ends and the party is back on the field, in every battle.
* `medic_pw_check` fights D-Elm-Lars with a fallen Chaz, a poisoned Rika, a paralyzed Hahn and a fallen Wren
  (`statuses`, logged setups after the equipment refresh; the walk to the battle wears the paralysis off and gives the
  fallen android 1 HP a step) and Demi's Medic PW in round 1.
* `finalfight.py`: per battle the outcome, the rounds and each form's turns; the HP on each form change; each form's
  actions and first action against its converted slots and overrides; every enemy hit on a member with the
  original's inputs against the remake's (its member stats, its own Barrier and Deban amounts, and the acting enemy's
  own raises such as Lashiec's Reinforce); what Canceling did.

## Full story without developer commands

After building `game/build/game_cli` and importing `game_full`, run:

```bash
python3 -I tools/import/verify/full_story.py --seed 9 --out ~/Documents/Mojo/psiv-remake/story-seed-9
```

Use a fresh output directory. The runner joins the ten chapter scripts, removes developer commands and blind revival casts, preserves Rika's healing points through the inner Air Castle, and spends normal healing items before Lashiec. It requires the final battle's victory followed by the staff-roll music, with no defeat or event error beforehand. Seed 9 reaches credits on the current engine.

The transcript retains refused commands, including surplus battle commands after the ending; exit code 3 alone is not evidence of failure or completion. This is a headless progression check, not a visual, original-parity, or multiplayer check.
