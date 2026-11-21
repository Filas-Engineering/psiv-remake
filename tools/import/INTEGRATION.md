# The whole imported game

`build_all.py` runs the converters and merges their output into one game directory, `source-material/import/game_full/`, with the battle data beside it in `source-material/import/core/` and one asset directory for the sample in `source-material/import/assets_full/`. Nothing of the placeholder adventure is left in it. Then it runs `game_cli --check` on it. Converted data stays in `source-material/`, which git ignores; never commit it.

```bash
R=PATH/TO/retranslation   # holds ps4disasm/ and work/dialogue_full.json
python3 -I tools/import/build_all.py --disasm $R/ps4disasm --rom PATH/psiv-usa.md \
	[--dump ~/opencode/psiv-dump] [--retranslation $R/work/dialogue_full.json] \
	[--names PATH/names-usa.tsv] [--merge-only] [--no-audio] [--no-check]
cd bindings && dotnet run --project monogame/Psiv.Sample -- --data ../source-material/import/game_full \
	--assets ../source-material/import/assets_full
```

`--rom` defaults to `PSIV_ROM`, then `source-material/usa/psiv-usa.md`. `--merge-only` skips the text and battle converters and the first maps run, and merges what is already in `source-material/import/`. `--no-audio` skips `convert_audio.py` and merges the audio already rendered. The exit code is the check's. Logs go to `source-material/import/build/logs/`.

## Steps

1. `convert_text.py`, `convert_battle.py` and `convert_maps.py`, into their default folders (`text/`, `core/` and `game/`, `areas/`).
2. A base directory (`build/base/`): the battle import's `game.json` with no areas, scripts, actors, flags, journal entries, cameras, portraits, animations or music; the generic panel layouts and durations, and the `game.*` and `ui.*` text keys (without the placeholder's track titles) stay, taken from `game/data/text/en.json` and the battle import's table, so a battle import older than the game code still has every key the game and the sample read. An empty journal and an empty glossary.
3. `convert_events.py --scratch build/game_ev --game-data build/base`: the converted areas, the text tables, the scripts, flags, actors, audio ids and vehicles.
4. `convert_maps.py --game-data build/game_ev --scratch game_full`: the map variants' events and the maps import's talk points (the same hook ids as the scripts' `npc.*` and `spot.*` events).
5. The events import's `run_hooks` (run-event triggers and the new game's opening) go into the areas, and the `game.json` fields only the whole game knows: `core_data` (`../core`), `clear_flag` and `outside_experience_until`, and a `ui.track.*` title per audio id for the sample's sound test.
6. A test that no actor, flag, area or script of the placeholder is left.
7. `convert_audio.py --game game_full` ([AUDIO.md](AUDIO.md)), whose manifest covers the audio ids `game_full` uses, so it runs after it.
8. `assets_full/`: the art import's `source-material/import/assets/` (when there is one) and the audio import's `audio/`, files hard-linked, manifests merged (lists joined, a later entry of the same kind and id replacing an earlier one, objects merged).
9. `game/build/game_cli --check game_full`.

`game.json` choices:

| Field | Value | Source |
|---|---|---|
| `title` | Phantasy Star IV | |
| `start` | `piata_academy`, `spawn_31_19`, north; lineup Chaz at level 1; 500 meseta; no items | The maps import's start; `loc_44414` (the new game: 500 meseta, empty inventory). Chaz starts alone so that `Event_GameStart` adds Alys at her join level (7) |
| `outside_experience_until` | `story.reunion` | `Battle_VictoryMessage`: members outside the party share experience until `EventFlag_Reunion` |
| `clear_flag` | `story.profound_darkness` | `Cutscene_Ending` runs once it is set |
| `vehicles` | Every vehicle crosses floor and soft ground, the Hydrofoil also water; the Ice Digger breaks barriers until the party leaves the area; each is called by its key item; speed 200; no encounter table | The events import (`TileColl*Ptrs`; the vehicle battles' formation groups are not converted) |
| `glossary` | empty | The text import's `glossary_shipped.csv` is a `tools/text` list, and the converted text has typed names, not name tokens |
| `presentation.music` | none | No converter writes title, victory, defeat or area music ids |

## Result

`game_cli --check source-material/import/game_full`: `OK: no problems.`

| | |
|---|---|
| Core | 5 statuses, 269 abilities (38 of them enemy skill copies, [README.md](README.md)), 26 items, 130 equipment pieces, 11 characters, 3 vehicles, 153 enemies, 531 encounters, 53 combos |
| Game | 356 areas, 883 markers, 3,188 exit cells, 1,552 hooks (1,312 talk points, 3 map variant hooks, 237 run-event and opening hooks), 50 shops, 18 rest points, 144 chests, 848 encounter zones, 51 script files, 3,527 events, 338 flags (194 plus 144 chest flags), 22 actors, 141 prices |
| Text (en) | 1,163 game text keys, 1,867 dialogue strings |
| Assets | 447 sounds (394 music, 53 cues) in `assets_full`; the sample's `--check-assets` on it: `OK: no problems.` |

The strict script check against the registry `game_cli` builds, the string check and `event_cli run` on every non-message event are in [EVENTS.md](EVENTS.md).

Two problems the merge showed were fixed in `convert_maps.py` (separate commits; [MAPS.md](MAPS.md)): talk points are placed with the original's order (interaction areas before objects, so the academy basement's Igglanova battle has its cell) and never cut a way in off from the rest of an area (Hahn's blocks walled off the basement for good); and the ten chests a new game already marks as opened are left out.

## Playthrough

`tools/import/opening.txt` plays the opening on `game_full`:

```bash
game/build/game_cli --data source-material/import/game_full --seed 2 --auto-battle \
	--script tools/import/opening.txt --saves EMPTY_DIR
```

It runs through the intro (Chaz's house, Aiedo, Motavia, the scrolling text), Chaz alone at the academy, Alys found, the principal, the Piata inn, Hahn joining at the basement stairs, the basement's chests and the Igglanova, the principal's confession, Zema and Professor Holt turned to stone in Birth Valley, Rune at Molcum, the valley maze to Tonoe and the Alshline four floors down, the Alshline used at Zema, the Zema Igglanova, and the Bio-plant, where Rika joins and the party is sent to Zio's Fort: about 17 minutes of play time and 40 battles. The opening's events start from the hooks the events import adds: the new game's load hook, flag hooks (Chaz alone, the principal's suspicion, the basement containers, after the Igglanova, the Alshline found and used), step hooks (Alys found, Rika) and talk points.

With the battle rules of rules version 12 (`affinity_divisor` 200, `magic_defense`, party instant defeat, [README.md](README.md)), **17 of seeds 1 to 20 clear the opening** (before: 1 of 10). The three that do not:

* Seed 12: four Sensor Bits on Bio-plant B3 hit Alys and Hahn for 29 to 37 with their basic attack (attack 52 against defense 20 to 25 at levels 6 to 9).
* Seeds 16 and 17: Chaz, Alys and Hahn fall in Tonoe's basement one battle after another (Abe Frogs, Toadstools, Blobs) and nothing stands them up, so Rune meets the next group alone.

Sampled hits match the ROM's formula (`Battle_CalculateDamage`, the ROM's stats) to the unit at the same spread: an Abe Frog's attack on Chaz at level 5 (13, 34 and 55 at spreads 8, 64 and 120, both ways), Rune's Giwat on Juza (90 to 125, mean 108; the remake log shows 104 to 116), the Shadowsabr's Air Slash at half HP (about 60 on Alys), and the Ripper's Fire Breath (mean 72 before magic defense). The losses come from the route: it moves on at the levels the story first allows (Chaz 5 to 6 in Tonoe's basement, about 9 at Zio's Fort), auto-battle uses no items, and the script visits no inn or church between the Piata inn and Aiedo.

`tools/import/zio_fort.txt` continues the opening (the maps import's; run `opening.txt` and it as one script). Without its `dev level` lines, every seed of 1 to 20 falls: 3 in the opening, 10 to the random battles of Zio's Fort (Rippers, Shadowsabrs, Speards with a Tech User, Infant Worms) and 7 to Juza (1,523 HP; seed 6's party took him to about 350 HP with Rune alone standing). The party reaches Zio's Fort at levels 6 to 10 with 3,000 to 4,000 meseta unspent beyond the script's purchases. With the `dev level` lines (everyone at 20), seeds 4 and 6 beat Juza, play the first Zio battle (two rounds of Waiting, then the scripted end, [README.md](README.md)), Alys wounded at Krup, the Machine Center and its Control Key, and stop at the Land Rover: `evt.getting_land_rover` seats Chaz, Gryz, Rika and Demi and ends when anyone else is in the party (`loc_6E0D2`; now a `party` test), and the route still has Rune, because it skips `cut.dorin` (Rune leaves, Gryz comes back). Seed 2 falls in Zio's Fort even at level 20.

`game_cli --bot --encounters random --route tools/import/opening.txt --goal story.bio_plant_escape` plays the same route.

Along the way: Hahn's fee (100), the 300 and 1,000 meseta deals are not paid (no money command); Hahn says "Long time no see" in the principal's office before he has met the party, because objects the original shows only later stand there from the start; the Alshline's message has Gryz speak although the script skipped Tonoe's Gryz scenes; enemies that a summoner brings in mid-battle print as `?` in the terminal (`Runner::battleName` keeps the names from the battle's start).

## What cannot be reproduced yet

The change list for core and the game. Rules version 13 (`origin/main` 6f4feb7) landed most of the first 25; each line says whether the converters use it yet.

### Core

1. ~~`ambushed` on an Enemy first opening~~: landed and used (`ambush_opening` `enemy_first`).
2. ~~`merge` with another enemy, transform with no partner~~: landed (`merges_with`, `transform`, `transforms_into`, `after_turns`). Not used yet: the fusions' partner and result tables (Arthropod and Wiredine into Life Deleter, Blade Right and Haken Left into Twin Arms, Infant Worm into a Sand Worm) are not traced; 28 overrides stay left out.
3. ~~Encounter gaps~~: landed (`null` places). Not used yet: summoners still stand at position 0.
4. ~~`split` and `self_destruct`~~: landed. Not used yet for Fract Ooze, Explosion, Cyanicbomb and Detonation.
5. ~~A fixed `power` on a raise~~: landed. Not used yet for Reinforce and the equipment raises.
6. ~~Items not used up, equipment use from the bag~~: landed (`consumed`, `use_from_bag`). Not used yet for the Eclipse Torch and the equipment uses.
7. ~~Abilities learned outside the level table~~: landed (`teachable`). Not used yet: which character each event teaches is not read.
8. ~~Elemental affinities on armor~~: landed. Not used yet: the armor element bytes are not traced.
9. ~~Equipment drops~~: landed and used.
10. ~~`modify_stat` on `magic_defense`~~: landed and used.
11. ~~An enemy `attack_element`~~: landed and used (see 33 for Defend).
12. ~~Death properties for `instant_defeat`~~: landed (`rules.json` `elements`) and used: the fourteen properties are elements.
13. Effectiveness labels: superseded by 31 (with the ROM's normal property written as 100 over 200, every ordinary hit reads resisted).
14. ~~Per-ability attack stat~~: landed and used; the 36 skills that read the enemies' strength byte (no core stat) keep per-enemy copies.

### Game

15. ~~Encounter rate~~: landed and used (`step_chance` 32, `vehicle_step_chance` 128, `safe_near_exits`), except the grace (34).
16. ~~Exits with `require_flag`~~: landed; used for the world maps' appearing and vanishing doors (the spaceports, the Machine Center, The Edge, Garuberk Tower, Gumbious) and for the doors an object stands on (Tyler's grave, Tonoe's storage room). Not used yet for the doors the tech dungeons' events open, which stay open.
17. ~~Ports that close~~: landed and used (the Air Castle closes on `story.lashiec`).
18. ~~Objects that come and go~~: landed (`solid: "while_active"`). Not used yet: the `MapDataMan_*` flags are not put on the talk points.
19. ~~Money in scripts~~: landed and used (6 changes, 2 tests; the guild's computed fees stay a NOTE).
20. ~~`equip`~~: landed and used (21 pieces).
21. Vehicles: the vehicle encounter groups are not converted; codes 2 to 7 still let vehicles through.
22. ~~Area music from a script~~: landed (`music area`). Not used yet (32 NOTEs).
23. ~~Flag hooks that fire once~~: landed and used for the four aftermaths.
24. ~~Tile hooks and conveyors~~: landed. Not used yet (elevators, moving platforms, conveyor belts, recovery spots, Garuberk Tower's doors).
25. ~~Actors for the original's objects~~: landed in part (`nameless_actors`). Not used yet.

### Found by the playthroughs ([PLAYTHROUGH.md](PLAYTHROUGH.md))

26. (Core) **Experience and stats per level from the character tables.** `CharLevelTablePtrs` gives each character a 22-byte row per level: the first long is the total experience for that level (`BattleResults_PartyExp`), then HP, TP, the four stats and the skill uses. Core uses `15 * level^2 + 10` and `base + growth * (level - 1)`: Chaz needs 2,170 experience for level 8 where the ROM asks 2,933, and 37,240 for level 20 where it asks 51,871, so the remake's party levels faster than the original's. A character field `levels` (experience, hp, tp, strength, mental, agility, dexterity per level) would let the battle import write the ROM's rows.
27. ~~(Core) Opening moves~~: covered by `after_turns` and used for the fortress Zio (Mag.Barrir, Nightmare, then Black Wave). Zio 2's first-turn Mag.Barrir needs a first-turn condition that keeps the slot draw for later turns.
28. (Core) **Transform on use.** Still open: core's `transform` is the user's own. The Psyco-Wand used on the fortress Zio turns him into Zio 2 (`BattleObj_PsycoWand`, `loc_3CF60` swaps the enemy id; `loc_7F22` refills his stats from Zio 2's record): an effect `transform` with `from` and `into` enemy ids on the piece's `use`, so boss_06 can be won. Today the battle import writes the wand's use as `strip_modifiers`, and boss_06 cannot be won (the Nurvus playthrough skips it, PLAYTHROUGH.md).
29. (Game) **A chest's flag starts flag hooks at once.** `Session::openChest` sets the chest flag but nothing settles the field, so a flag hook gated on it (the Alshline found, the Canceller's map update) waits for the next menu close or step; `wait` does not settle either. The original's run-events and map updates poll every frame. `openChest` (or `interact` after a chest) should call `settleField()`.
30. (Game) **The data check's standing cells.** `crossCheck` accepted a talk point whose only reached neighbour was an exit cell (the rusted door of Tonoe's storage room), where the party cannot stand: stepping on an exit leaves the area. The beside-floor test should skip exit cells, as the maps import now does.
31. (Core) **The ROM's normal property is 2, not 4.** Rules version 13 takes an element a combatant leaves out, and a physical hit without an element, at the divisor. In the original every party member and nearly every enemy has property 2 (`InitialCharStats`, the enemy records), and `Battle_CalculateDamage` multiplies by the property and shifts right by 2, so an ordinary hit is half the spread term, and Defend (property 1) halves it again. The battle import writes all fourteen properties at 50 x property over 200, which is exact for every hit that names an element, but a hit without one now deals twice the ROM's damage. A `rules.json` `neutral_affinity` (100 here) for elements left out and physical hits without an element, with Defend at half of it, would make it exact; so would 32 and 33 together.
32. (Core) **An `element` on `physical_damage` effects.** 54 physical skills (Crosscut, Vortex, Air Slash, the Acid Breaths, Supersonic, Earthquake...) read the target's property in the ROM: an enemy skill's element byte below $10 (`loc_26DA`), a party skill's weapon element at $10 and up. Without it they take the neutral affinity and deal twice the ROM's damage (Vortex on the academy Igglanova: 59 before, 118 now).
33. (Core) **Defend as an affinity.** Defend sets the defender's physical property to 1 for the round (`Battle_CalculateDamage` reads it), so it halves every physical-element hit, the enemies' basic attacks with `attack_element` physical included, and leaves energy and electric attacks alone. Core quarters only hits without an element. A `defend` setting naming the element and its affinity (`physical`, 50) would match.
34. (Game) **The encounter grace never ends.** `Session::arrive` counts `areaSteps` up to the longest `grace_steps` and stops there, and `stepRolls` treats `areaSteps <= grace_steps` as grace, so with `grace_steps` set no random battle ever starts (1 battle in the opening instead of 17). The maps import leaves `grace_steps` out until it is fixed (count one past it, or test `<`).

### Converters

* Maps: 156 talk points with no cell; the 120 opened doors until change 16.
* Routes: `zio_fort.txt` needs `cut.dorin` before the Machine Center, and both scripts would hold up without `dev level` only with a party nearer the original's levels (more battles before Tonoe and Zio's Fort, gear bought with the money the route carries, items used between battles).
* Events: the 7 item tests and the Land Rover's seat check are `item` and `party` tests; no event tests party membership otherwise. Conditions on money, the leader, a free fifth slot, map ids, music and object state stay NOTEs; 12 run-event triggers are unhooked (9 for change 24, 3 whose cells are walls in the static layout).
* Text: name tokens and a game glossary, so the restored names can be shown.
