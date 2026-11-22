# The whole imported game

`build_all.py` runs the converters and merges their output into one game directory, `source-material/import/game_full/`, with the battle data beside it in `source-material/import/core/` and one asset directory for the sample in `source-material/import/assets_full/`. Nothing of the placeholder adventure is left in it. Then it runs `game_cli --check` on it. Converted data stays in `source-material/`, which git ignores; never commit it.

```bash
R=PATH/TO/retranslation   # holds ps4disasm/ and work/dialogue_full.json
python3 -I tools/import/build_all.py --disasm $R/ps4disasm --rom PATH/psiv-usa.md \
	[--dump ~/opencode/psiv-dump] [--retranslation $R/work/dialogue_full.json] \
	[--names PATH/names-usa.tsv] [--merge-only] [--no-audio] [--no-art] [--builtin DIR] [--no-check]
cd bindings && dotnet run --project monogame/Psiv.Sample -- --data ../source-material/import/game_full \
	--assets ../source-material/import/assets_full
```

`--rom` defaults to `PSIV_ROM`, then `source-material/usa/psiv-usa.md`. `--merge-only` skips the text and battle converters and the first maps run, and merges what is already in `source-material/import/`. `--no-audio` skips `convert_audio.py` and merges the audio already rendered. `--no-art` skips `convert_assets.py` and `convert_ui.py` and merges the art already drawn; `--builtin` names the sample's `--export-placeholders` directory, which `convert_ui.py` needs (without it the layout files are not rewritten). The exit code is the check's. Logs go to `source-material/import/build/logs/`.

## Steps

1. `convert_text.py`, `convert_battle.py` and `convert_maps.py`, into their default folders (`text/`, `core/` and `game/`, `areas/`).
2. A base directory (`build/base/`): the battle import's `game.json` with no areas, scripts, actors, flags, journal entries, cameras, portraits, animations or music; the generic panel layouts and durations, and the `game.*` and `ui.*` text keys (without the placeholder's track titles) stay, taken from `game/data/text/en.json` and the battle import's table, so a battle import older than the game code still has every key the game and the sample read, with the text import's cartridge words over them (`ui.json`, and the `game.*` keys of its `en.json`); the battle import's `desc.*` keys. An empty journal and an empty glossary.
3. `convert_events.py --scratch build/game_ev --game-data build/base`: the converted areas, the text tables, the scripts, flags, actors, audio ids and vehicles.
4. `convert_maps.py --game-data build/game_ev --scratch game_full`: the map variants' events and the maps import's talk points (the same hook ids as the scripts' `npc.*` and `spot.*` events).
5. The events import's `run_hooks` (run-event triggers and the new game's opening) go into the areas, and the step time into every area, the `game.json` fields only the whole game knows: `core_data` (`../core`), `clear_flag`, `outside_experience_until` and `tick_ms`, and a `ui.track.*` title per audio id for the sample's sound test.
6. `journal.json` from the text import's key map: one party talk set per Talk message (`talk_gates`: each set holds from its flag with one bound, so among those that hold the first listed wins, as `TalkOption_DialogueIDs`' order does; message 0 with no bound when no flag is set; the Anger Tower's top floor an area set until `story.anger_tower_end`), and one job per Hunters' Guild request (`guild_jobs`). The original has no quest log, objectives or encyclopedia, so those lists stay empty. Flags only the journal names are declared (`story.student_fee` and `story.man_with_twist_fee`: the guild's own event, `evt.hunters_guild`, is code the events import leaves as NOTEs, so nothing sets the jobs' flags yet).
7. A test that no actor, flag, area or script of the placeholder is left.
8. `convert_audio.py --game game_full` ([AUDIO.md](AUDIO.md)), whose manifest covers the audio ids `game_full` uses, so it runs after it.
9. `convert_assets.py --data game_full -o assets` ([ASSETS.md](ASSETS.md)), then `convert_ui.py --builtin DIR -o assets` ([UI.md](UI.md)), which writes the sample's layout files into the same folder.
10. `assets_full/`: the art import's `source-material/import/assets/` (when there is one) and the audio import's `audio/`, files hard-linked, manifests merged (lists joined, a later entry of the same kind and id replacing an earlier one, objects merged).
11. `game/build/game_cli --check game_full`.

`game.json` choices:

| Field | Value | Source |
|---|---|---|
| `title` | Phantasy Star IV | |
| `start` | `piata_academy`, `spawn_31_19`, north; lineup Chaz at level 1; 500 meseta; no items | The maps import's start; `loc_44414` (the new game: 500 meseta, empty inventory). Chaz starts alone so that `Event_GameStart` adds Alys at her join level (7) |
| `outside_experience_until` | `story.reunion` | `Battle_VictoryMessage`: members outside the party share experience until `EventFlag_Reunion` |
| `clear_flag` | `story.profound_darkness` | `Cutscene_Ending` runs once it is set |
| `tick_ms` | 11 | The session takes a step only on a tick: 11 divides the walk's 132 ms and the vehicles' 66 and 33 |
| areas' `step_ms` | 132 | `FieldObj_Move` walks 2 pixels a frame (`loc_47AA8`), a cell in 8 frames (133.5 ms), in every kind of area; party members' scripted walks take the same time |
| `vehicles` | Every vehicle crosses floor and soft ground, the Hydrofoil also water; the Ice Digger breaks barriers until the party leaves the area; each is called by its key item; speed 200, the Hydrofoil 400 (4 and 8 pixels a frame against the walk's 2, `loc_47C28`); the battles aboard draw from the vehicle's formation group | The events import (`TileColl*Ptrs`); the maps import writes `encounters` (formation groups 8, $A and $D, [MAPS.md](MAPS.md)) |
| `glossary` | empty | The text import's `glossary_shipped.csv` is a `tools/text` list, and the converted text has typed names, not name tokens |
| `presentation.music` | none | No converter writes title, victory, defeat or area music ids |

## Result

`game_cli --check source-material/import/game_full`: `OK: no problems.`

| | |
|---|---|
| Core | 5 statuses, 282 abilities (37 of them enemy skill copies, [README.md](README.md)), 26 items, 130 equipment pieces, 11 characters, 3 vehicles, 153 enemies, 531 encounters, 62 combos |
| Game | 356 areas, 883 markers, 3,182 exit cells, 1,649 hooks (1,318 talk points, 667 of them nameless actors', 331 step, flag and load hooks: run events, recovery spots, map variants and redirects, the opening, the Xanafalgue and the Rykros landing), 50 shops, 18 rest points, 144 chests, 848 encounter zones, 53 script files, 3,536 events, 344 flags (200 plus 144 chest flags), 689 actors (22 speakers, 667 nameless), 141 prices |
| Text (en) | 1,258 game text keys (the cartridge's menu words and keeper lines among them, [TEXT.md](TEXT.md)), 156 item and equipment descriptions, 1,875 dialogue strings |
| Journal | 50 party talk sets, 8 jobs; no objectives or encyclopedia entries (the original has none) |
| Assets | 447 sounds (394 music, 53 cues) in `assets_full`; the sample's `--check-assets` on it: `OK: no problems.` |

The strict script check against the registry `game_cli` builds, the string check and `event_cli run` on every non-message event are in [EVENTS.md](EVENTS.md).

Two problems the merge showed were fixed in `convert_maps.py` (separate commits; [MAPS.md](MAPS.md)): talk points are placed with the original's order (interaction areas before objects, so the academy basement's Igglanova battle has its cell) and never cut a way in off from the rest of an area (Hahn's blocks walled off the basement for good); and the ten chests a new game already marks as opened are left out.

## Checked against the cartridge

* Party members stand on the leader's cell after a door and trail out as the leader walks (the capture harness, out of Piata's inn: one figure in the doorway, two in a line after two steps down). Followers on the leader after a warp or a load are the original's; the data places only the party.
* The Talk command's messages follow `TalkOption_DialogueIDs`, checked at three points (TEXT.md, "Gaps").

## Playthrough

The chapter scripts (`opening.txt`, `zio_fort.txt`, `ladea_nurvus.txt`, `zelan_dezolis.txt`, `dezolis_kyra.txt`, `kyra_df2.txt`, `df2_df3.txt`, `df3_elsydeon.txt`, `reunion_anger.txt`, `edge_ending.txt`) play the story from the new game to the staff roll after The Profound Darkness on `origin/main`'s own `game_cli` (f83e4d4 and later), with no developer command. [PLAYTHROUGH.md](PLAYTHROUGH.md) has how to run them and the seeds that reach each chapter's end.

`game_cli --bot --encounters random --route tools/import/opening.txt --goal story.bio_plant_escape` plays the opening's route.

Along the way: the guild's fees (computed at run time) are not paid; enemies a summoner brings in mid-battle print as `?` in the terminal (`Runner::battleName` keeps the names from the battle's start).

## What cannot be reproduced yet

The change list for core and the game. Rules version 13 (`origin/main` 6f4feb7) landed most of the first 25, rules version 14 (6a96126) most of 26 to 34, f20d7ea (still rules version 14) 28 and 35 to 43, and ae44b48 44 to 49 with the rules options of the battle verification; each line says whether the converters use it.

### Core

1. ~~`ambushed` on an Enemy first opening~~: landed and used (`ambush_opening` `enemy_first`).
2. ~~`merge` with another enemy, transform with no partner~~: landed and used. The effect $1F rows name the partner (target byte) and the result (value byte): Zol Slugs, Arthropod and Wiredine, Blade Right and Haken Left fuse; Infant Worm and Profound Darkness 1 and 2 transform on their own turn. See 35 for the conditions.
3. ~~Encounter gaps~~: landed and used (the summoners stand between two free places).
4. ~~`split` and `self_destruct`~~: landed and used (Fract Ooze into four Jr. Oozes; Explosion and Cyanicbomb). Detonation removes the flanks, not the user (36).
5. ~~A fixed `power` on a raise~~: landed and used (Reinforce +20 to six stats, Swift-Helm 32, Pow-Shield 48, Mahlayshld 64).
6. ~~Items not used up, equipment use from the bag~~: landed and used (the Eclipse Torch; the raising pieces and the Psyco-Wand from the bag). See 37 for the other uses.
7. ~~Abilities learned outside the level table~~: landed and used (Megid, Phonon, Hijammer, Burstroc, Posibolt: the events import's `learn`; the four 14-sequence combos are recipes now).
8. ~~Elemental affinities on armor~~: landed and used (the armor element byte, `UpdateCharElems`). See 38.
9. ~~Equipment drops~~: landed and used.
10. ~~`modify_stat` on `magic_defense`~~: landed and used.
11. ~~An enemy `attack_element`~~: landed and used (see 33 for Defend).
12. ~~Death properties for `instant_defeat`~~: landed (`rules.json` `elements`) and used: the fourteen properties are elements.
13. Effectiveness labels: superseded by 31 (with the ROM's normal property written as 100 over 200, every ordinary hit reads resisted).
14. ~~Per-ability attack stat~~: landed and used, now on every skill row (party, enemy and vehicle skills heal, roll and raise with their row's stat too); the skills that read the enemies' strength byte (no core stat) keep per-enemy copies for 37 enemies (40).

### Game

15. ~~Encounter rate~~: landed and used (`step_chance` 32, `vehicle_step_chance` 128, `safe_near_exits`), except the grace (34).
16. ~~Exits with `require_flag`~~: landed; used for the world maps' appearing and vanishing doors (the spaceports, the Machine Center, The Edge, Garuberk Tower, Gumbious) and for the doors an object stands on (Tyler's grave, Tonoe's storage room). Not used yet for the doors the tech dungeons' events open, which stay open.
17. ~~Ports that close~~: landed and used (the Air Castle closes on `story.lashiec`).
18. ~~Objects that come and go~~: landed and used: 71 talk points carry the `MapDataMan_*` flags (39 for placement).
19. ~~Money in scripts~~: landed and used (6 changes, 2 tests; the guild's computed fees stay a NOTE).
20. ~~`equip`~~: landed and used (21 pieces).
21. Vehicles: the vehicle encounter groups are converted (one table per vehicle; the Land Rover on grass draws from the sand group); codes 2 to 7 still let vehicles through.
22. ~~Area music from a script~~: landed and used (24 changes; 8 to a computed value or silence stay NOTEs).
23. ~~Flag hooks that fire once~~: landed and used for the four aftermaths.
24. ~~Tile hooks and conveyors~~: landed. The recovery spots are step hooks on their collision code's cells (a `tile` hook needs a map character, and the area rows have only the five terrain classes). Not used yet: the conveyor belts (`RunEvent_VahFortConveyorBelt`, `RunEvent_WpnPlntConveyorBelt`: chunks $A8 to $AB carry the party in the direction of `Event_ConveyorBelt*`, reversed by the terminals' temp flags), the elevators (chunk $53, `Event_RidingElevator`), the moving platforms and Garuberk Tower's doors.
25. ~~Actors for the original's objects~~: landed and used: 667 visible objects are nameless actors on their own cells' talk points (MAPS.md).

### Found by the playthroughs ([PLAYTHROUGH.md](PLAYTHROUGH.md))

26. ~~(Core) Experience and stats per level from the character tables~~: landed in rules version 14 (`experience_table`, `level_stats`) and used: every character's 22-byte rows from `CharLevelTablePtrs`. The party now levels as slowly as the original's (Chaz needs 2,933 experience for level 8, not 2,170), and the chapter scripts grind longer for it.
27. ~~(Core) Opening moves~~: covered by `after_turns` and used for the fortress Zio (Mag.Barrir, Nightmare, then Black Wave). Zio 2's first-turn Mag.Barrir needs a first-turn condition that keeps the slot draw for later turns.
28. ~~(Core) Transform on use~~: landed and used (the Psyco-Wand's `use` transforms the fortress Zio into Zio 2; the Nurvus playthrough wins him). Was: Rules version 14 lets an item or a party ability transform its target, but not equipment `use`, and the Psyco-Wand is equipment (a two-handed rod): `BattleObj_PsycoWand` (`loc_3CF60`) swaps the fortress Zio ($8B) for Zio 2 ($8C) when he is the first enemy, and `loc_7F22` refills his stats from Zio 2's record. A `transform` effect accepted on an equipment `use` (with Zio's `transforms_into` `zio_2`) would let boss_06 be won; the Nurvus playthrough still skips it.
29. ~~(Game) A chest's flag starts flag hooks at once~~: fixed in rules version 14; the scripts' menu after the Alshline's chest is gone.
30. ~~(Game) The data check's standing cells~~: fixed in rules version 14.
31. ~~(Core) The ROM's normal property is 2, not 4~~: landed in rules version 14 (`neutral_affinity`) and used at 100, with the evidence below.
32. ~~(Core) An `element` on `physical_damage` effects~~: landed and used (the enemy and item rows' element bytes; a party skill's weapon element is 41).
33. ~~(Core) Defend as an affinity~~: landed (`defend_affinity`, `defend_elemental`) and used: `defend_affinity` 50 with `defend_elements` `["physical"]` (42); an enemy's physical-element hit keeps the physical element, so a vehicle's property 1 halves it.
34. ~~(Game) The encounter grace never ends~~: fixed in rules version 14; the maps import writes the original's grace: `RunRandomBattles` sets the timer at $FFFFECE4 to 10 on entering a map and rolls when it counts down to 0, so the first roll is on the 10th step (`grace_steps` 9). The ROM also sets the timer again as every battle starts (43).

35. ~~(Core) Compound and counted AI conditions~~: landed and used (`all`, `ally_present` `count` and `compare` `exactly` for the four fusions). Was: An override whose conditions must all hold (`"when": [...]`), and a `count` on `ally_present` (exactly N other living enemies of that id). The ROM's fusion tests are exact counts: `EnemyAI_ZolSlugs` exactly two Zol Slugs and nothing else, `EnemyAI_ArthroPodExists` (the Wiredine's) exactly one Arthropod on the flanks, `EnemyAI_HakenLeftExists` and `EnemyAI_BladeRightExists` no other of the user's kind and exactly one partner. Today the battle import fuses on `ally_present` (before the first kill in formations 211, 212, 442 and 443) and leaves the Wiredine's condition out; only the Arthropod's is exact (`group_intact` first, since its slots are all its basic attack).
36. ~~(Core) Removing the enemies beside the user~~: landed and used (`remove_beside` on Detonation). Was: Commnd Ball's Detonation (`loc_17B5E`) removes the fighters at its slot - 1 and + 1 without rewards after the damage: an effect such as `{"type": "remove_beside", "rewards": false}`.
37. ~~(Core) Equipment use at the piece's power~~: landed and used (`use_power` and `use_from_bag` on every piece with a use). Was: `Effect_DoItem` attacks, heals and rolls with the piece's power byte as the user's stat and its value byte as the bonus, worn or from the bag. Core casts a worn piece with the wearer's stats and a bagged one at flat power with no stat (no bonus, a status roll at mental 0), so the battle import gives `use_from_bag` only to the raising pieces and the Psyco-Wand. An equipment field naming the piece's power as the user's stat for its `use`, in both paths, would make Wood-Cane, Flamesword, Thundrclaw, Tornddaggr, Dream-Rod, Guard-Rod, Laco-Rod, Moonslashr and Mahlaydggr exact and usable by any member.
38. ~~(Core) Armor that sets an affinity~~: landed and used (`{"set": 50}`). Was: `UpdateCharElems` writes property 1 for the armor's element whatever the wearer's own; core scales the wearer's affinity, so Gryz's fire 1 and Seth's psychic 0 do not become 1, and two pieces of one element halve twice. An `affinities` mode that sets the value (`{"fire": {"set": 50}}` or a separate `set_affinities`) would match.
39. ~~(Game) The data check and talk points that come and go~~: landed and used (the maps import places such points on their first free cell). Was: `crossCheck` walks the area as if every interact hook stood, so a talk point with `solid: "while_active"` that blocks a corridor until its flag (Hahn and his invisible blocks before the academy basement, the Igglanova's blocks) fails the check; the maps import still leaves such a point where it cuts nothing off, or out. The walk should pass `while_active` hooks (they stand only while their flags hold).

40. ~~(Core) The strength byte as a stat~~: landed and used (`stat_percent` on the 37 enemy copies). Was: An enemy skill whose row names the strength byte (37 enemies) is copied per enemy; the copy now attacks with the enemy's core stat closest below the byte so the power difference stays positive, which keeps the ROM's average but not its spread (the stat's share of the spread is smaller). A `power` below 0, or an enemy stat beside `strength` for the strength byte, would make them exact.
41. ~~(Core) Physical skills that read the weapon's element~~: landed and used (`"element": "weapon"`). Was: A party skill row whose element byte is $10 or more takes the best target property among the user's weapons' elements (`loc_26DA`; in the English cartridge a shield's element counts too). Core's `physical_damage` reads the effect's `element` or none, so the 6 party physical skills (Crosscut, Dbl Slash, Vortex, Air Slash, Disrupt, Sweeping) take `neutral_affinity`: exact against property 2, wrong against the 40 enemies whose physical property is 0 or 1. A `"element": "weapon"` would match.
42. ~~(Core) Defend for one element~~: landed and used (`defend_elements` `["physical"]`). Was: `Character_Defend` sets only the battle physical property to 1, so the enemies' elemental skills whose element byte is physical (Zan, Gizan, Hewn, Burstroc, Another Gate) are also halved by Defend, and fire or energy ones are not. `defend_elemental` lowers every element; a `defend_elements` list (here `["physical"]`) would match.
43. ~~(Game) Grace after a battle~~: landed and used (`grace_after_battle` on every zone). Was: `RunRandomBattles`' timer is set to 10 again as every battle starts (`loc_585C8`, on the way to `GameMode_LoadBattle`) as well as on entering a map, so the original never starts two random battles within 10 steps; `grace_steps` counts from the area entry only. A zone option to restart the grace after each battle would match.

44. ~~(Game, `game_cli`) The macro editor in scripts~~: landed in ae44b48 (`macro create|rename|delete|move|step|removestep|movestep|combo`, `macros`) and used by every boss.
45. ~~(Game, `game_cli`) Event battles left to the script under `--auto-battle`~~: landed in ae44b48 (`autobattle on|off|random`) and used before every boss.
46. ~~(Game, `game_cli`) Macro rounds that fall back per member~~: landed in ae44b48 for `fight NAME` and used for every boss; auto-battle with an auto macro still turns to core's policy for the whole party at the first fallen member or unpaid step (50).

47. ~~(Core) A macro step that uses a piece from the bag~~: landed in ae44b48 (`piece ID`); the Nurvus Zio's first macro has Rika swing the Psyco-Wand from the bag.
48. ~~(Game, `game_cli`) Transforms in the terminal~~: landed in ae44b48 ("ZIO becomes ZIO.").
49. ~~(Core) Auto-battle's heals on machines~~: landed in ae44b48 for core's policy; macro steps still pick a machine (51).

The rules options of ae44b48 are used ([README.md](README.md), "Measured rules"): `defend_timing` `turn`, `immune_min_damage`, `critical_bonus` `low_byte`, `damage_wraparound`, `escape_party_first_round`, `target_weights`, `stat_wraparound` (agility, dexterity), `stat_permille` on the strength-byte copies and the vehicle skills, and `stat_value` on the items. `immune_min_damage` is what lets the Air Castle's Dimensworms (4 HP, every property but gravity, anti-evil, efess, holyword and psychic at 0) be killed with attacks, as in the original.

50. ~~(Game, `game_cli`) Auto macros that fall back per member~~: landed in 0620e2b (`autobattle on|random MACRO`, `Session::setAutoPlayMacro`); the chapter scripts use it for battles aboard (`autobattle on aboard`).
51. ~~(Core) Macro revive and heal steps that skip machines~~: landed in 0620e2b (R76: the revive and cure picks pass by members they would not change by default; `macro_ally_pick` `would_change` is left off, as the original's heal and raise picks are its own).
52. ~~(Core) A heal power of 0 and stats of 0~~: landed in 0620e2b and used (Sar, Medic PW, Ataraxia heal with power 0; Demi's and Wren's mental is 0; no `max(1, ...)` is left on powers or level, enemy and vehicle stats).
53. ~~(Events, game) Saving and restoring the party~~: landed in 0620e2b and used: the copies to `Saved_Char_ID_Mem` are `party save`, the copies back `party restore` (Cutscene_BeforeElsydeonCave and Cutscene_Elsydeon, Event_AngerTowerTop and Event_AngerTowerExitTop); everyone the whole-lineup write leaves out leaves `silent`. The scaffolds in `reunion_anger.txt` are gone.
54. ~~(Events, game) Replacing a party member~~: converted without an engine command. Each companion at the Mota spaceport gets its own talk event (`loc_72182` gives its cell, character, messages and flag): on yes the fifth member who leaves says goodbye and leaves (`if party X` / `party remove X`), the companion joins at the end, which is the fifth slot, and the `*_picked` flags are set as the original sets them (EVENTS.md).
55. (Game) **The data check and doors that shrink.** Exits now take `closed_tile` (0620e2b), which would allow the exact Gumbious shape; the import still keeps the whole door open with its load hook (not adopted yet).

56. ~~(Core, game) Choosing a vehicle's skill~~: landed in 0620e2b (macro steps for a vehicle, battle commands by vehicle id) and used: the `aboard` macro (`macro step aboard 0 ice_digger ability vehicle_n_spher`, `1 hydrofoil ability vehicle_x_burst`) plays every battle aboard the Ice Digger and the Hydrofoil (`autobattle on aboard`), core's automatic choice once the uses run out. `auto_policy` stays `power` (`expected` changed nothing measurable on seeds 1 to 16); N-Spher's roll adds the Ice Digger's strength byte (`user_power`). The `dev vehicle_wins` scaffolds and `scaffold_runner.patch` are gone.
57. ~~(Events, game) Setting the party order~~: landed in 0620e2b and used (`party order alys chaz` in Event_GameStart and Event_AlysFound, no notice).
58. ~~(Game) The Escapipe's destination from the area~~: landed in 0620e2b (`dungeon_exit`) and used: 122 dungeon areas name the place `DungeonTeleportPlaces` gives for their header's index (the floor beside the door; the Anger Tower leads to Rykros). The Air Castle's and Kuran's places are dungeons themselves, so those keep the engine's rule.
59. ~~(Events, game) The ending and the staff roll~~: landed in 0620e2b and used: `CreditTextHeaders` and `CreditTextNames` as text keys (`credits.staff_roll.hNN`, `.hNN.lM`, convert_text.py), `game.json` `credits.staff_roll` with `music.staff_roll`, and `credits staff_roll` and `end game` at the end of Cutscene_Ending.

60. ~~(Game) An inn price per member~~: landed in f83e4d4 (`per_member`) and used on every rest point.
61. ~~(Game, sample) The keeper's voice per shop and inn~~: landed in f83e4d4 (`voice`) and used: each shop and rest point names its keeper line prefix (`ui.inn`, `ui.inn.alt`, `ui.shop`, `ui.shop.alt`, `ui.shop.special`); the store word stays in `extras.json` `keepers`.
62. ~~(Game, sample) Party talk only from the Talk command~~: landed in f83e4d4 (`party_talk_ambient`) and used (false).
63. (Sample) **Cues the dialogue names.** The sample's `--check-assets` reports `sfx_another_gate`, `sfx_spaceship_radar` and `sfx_surprise` as unknown cues ("not an id the game or the sample plays as cue"): the dialogue's sound tags play them (the tag table in TEXT.md, `{sound:n}`), so they are cues. The check should count cues the dialogue tag table names as played.
64. ~~(Game) No cap on the encounter counter~~: per-step mode never had one; the zones drop `min_steps`/`max_steps` and roll the measured rates (`step_chance` 37 on foot, `vehicle_step_chance` 33; verify/encounters.py).

65. (Core) **An enemy's strength byte apart from its attack word.** Enemies and vehicles have one strength (their attack word), so rolls against an enemy's strength byte (Brose, Crash, Spark, Stasisbm; 40 logged events in the verification, the only `engine` mismatches left) read the attack word, and 37 enemy skills keep per-enemy copies. An `attack` bonus on enemies and vehicles (as weapons have) would let `strength` be the byte.
66. (Game, `game_cli`) **Walks around wanderers and with solid actors.** With any solid actor in the data (a wanderer, a keeper with `actor_at`), `Session::canEnter` calls `actorCells()`, which builds every actor's view, for each cell `walkStep`'s search visits, so a `walk X Y` on a world map takes minutes; and a wanderer standing in the path makes `walkStep` retry up to 4000 times. Computing the actor cells once per step (and giving up or waiting when a wanderer blocks) would let the chapter scripts run with the walking townspeople. Until then the keepers are non-solid homed actors, and the scripts are measured with `PSIV_IMPORT_STILL_TOWNSPEOPLE=1`.
67. (Game) **A touch hook that only answers interact.** The original talks to a walking townsperson only from the confirm button; a `touch` hook also fires when the leader walks into the actor or the actor into the leader, so a walk (a clicked path) through a wanderer starts its dialogue. An option on the hook (or a trigger) that answers interact only, where the actor stands, and does nothing on a bump would match; until then the converter keeps `touch`, since an interact hook cannot follow a walking actor.
68. (Game) **Field music aboard a vehicle.** The original plays its own field track while the party rides a vehicle in a field area; `presentation.music.vehicles` is the battle track only, and an area's music rules choose by flag, not by riding. A `presentation.music.aboard` (vehicle to track, for field areas) or an `aboard` entry in an area's music rules would match (3 parity findings).
69. ~~(Game) **Field steps under a status.**~~ landed (R141, R163) and used: `field_poison` on the maps whose header sets it, `field_paralysis` on every map.
70. ~~(Game) **Arrival names by the map the party came from.**~~ landed (R162) and used: areas' `arrive_notice` lists by previous area and towns' `arrival_from`.
71. ~~(Game) **Follower placement per exit.**~~ landed (R185) and used: each exit's `followers` from its record (436 `down`, 8 `up`, 4 `right`), `followers_arrive` and `followers_arrive_other` `stacked`.
72. (Game) **Followers on the door cell.** Arriving through a building's door, the original puts the member behind the leader on the cell below it, which is the door's own cell (the leader lands just inside, the door under it). An exit's `followers` line stops at a cell that is an exit, so the members stand on the leader there instead (13 of the exits walk's follower checks). Letting a follower stand on an exit cell (it takes no exit, as the leader landing on one does not) would match.
73. (Game) **Towns on the return list from the new game.** The original's new game marks its first town as visited (the return list offers it before the party has entered it); a town registers here only on an entry. A `start` list of towns registered at the new game (or a script command that registers one) would match; until then the start town registers on any entry, with no `arrival_from`, and the opening visits it at its arrival marker behind the black before its last warp, so it is on the list from the opening.
74. (Game) **A return to a town that lands outside it.** The original's return-to-town item and technique put the party on the world map at a place beside the chosen town (a per-town cell of the world map, with the town as the area it came from), not inside the town; walking in then goes through the town's own door. A town's `arrival` must be a marker of the town itself, so the return lands inside. A town field naming the return's destination in another area (`return: {"area", "marker"` or `"at"}`, the town still the destination listed), with the arrival treated as coming from the town (arrival names and registers by origin follow it), would match; the converter would write it from the original's per-world table of town places. Early in the story the party then lands back in the start town at once, since the start town's guard rule on the world map warps it in: that comes out of the data as it is.
75. (Game) **A scripted actor shown again despite its talk point's flags.** An actor that is a talk point whose `block_flag` hides it (`solid` `while_active`), and that a script turned or moved before setting that flag and removing it `until reload`, is drawn again at its spot when the party next enters the area: the actor state the script left (saved as touched, shown) wins over the talk point's flags. The flags should still hide it, whatever a script did to it before. The converter now removes such actors for good (the flag hides them for good anyway), which hides the case for the converted game.
76. (Sample) **The field menu as a list.** The original's field menu is a column of entries: Up and Down move the cursor, Confirm opens the entry's windows, Back in them returns to the column, and an entry with a submenu (STATE: STATUS, ORDER) shows it only on that confirm. The sample's entries are tabs that Left and Right turn and that open their page as they are highlighted. The layout now makes each entry its page's one child, which `menu_children` does not draw, so Confirm opens the page; Left and Right still move, and STATE's two children show as soon as it is highlighted. A menu param that turns the entries into such a list (Up and Down move between entries whose page is not open, children listed only after Confirm on their entry) would match, without the one-child entries (6 field menu marks and 7 item-use marks of the parity gate).
77. (Sample) **Item rows one per copy.** The original's item list holds one row per item (no counts) in `Menu.$7`, 112 wide; the sample stacks copies on one row with ` x3`, and a menu_items row is one string, so a layout cannot leave the count out. Rows as items with `name` and `count` (or a param that lists each copy as its own row) would let the window keep the original's width (the item list's window in 4 parity marks).
78. (Sample) **Travel items as the original uses them.** The original's Escapipe goes at once (its one place, no choice); its Telepipe lists the town names alone, with no region and no Cancel row, in `Menu.$36` (the TO? window), Back leaving; either shows the cartridge's travel message (Win_ItemTeleportMsg's first) in the message window until a press, then leaves. The sample asks for an Escapipe's one destination and lists `Town  (region)` with Cancel. A travel param that skips the choice when there is one destination, a destination name without its region, no Cancel row, and a text key shown before the trip (the converter would write the cartridge's) would match (8 parity marks). The refusal is the cartridge's already (`game.refuse.not_dungeon`, `no_way_out`, `no_town`).
79. (Sample) **The shop's conversation.** The original's shop opens on the keeper's welcome alone and shows BUY / SELL after a press; Confirm on an item asks whether that is what the party wants with YES / NO and trades one; leaving says the keeper's farewell. The sample opens on BUY / SELL with the welcome, trades a chosen quantity on Confirm and closes at once, so every press after the first is a step ahead of the original's. Shop params for a first step with the welcome alone, a YES / NO step in place of the quantity (one at a time), and a farewell moment of the keeper's voice (the converter has the lines) would match (5 parity marks).
80. (Sample) **The inn's welcome first.** The original's inn shows the keeper's welcome alone, then the price with YES / NO after a press; the sample's opens on the price and the choice. An inn param for the welcome step would match (2 parity marks).
81. (Sample) **A lost battle back to the title's intro.** After a defeat the original goes to the title's intro (the planet and the lines that come up before the logo), then the start screen; the sample goes to the start screen. A title entry state that plays the intro after a game over, or a script the title runs first, would match (3 game over marks); the title has no intro yet either way.
82. (Sample) **A vehicle battle's own windows.** In a vehicle battle the original opens on the vehicle's main options (attack, the vehicle's options, run) in windows of the vehicle's colours (green for the Land Rover), with no COMD / MACR step and no party panel. With `command_top` on, every battle opens on the `top` rows in the battle frame. A `command_rows` step for a vehicle battle's first menu (with a row that opens the vehicle's skills) and a frame that follows the vehicle (a frame name by expression, or a vehicle frame style) would match; the layout now leaves the party panel out aboard and shows the SP in the cockpit (1 parity mark).

#### Evidence for 31 and 33

`Battle_CalculateDamage` computes `((attack * spread >> 6) + attack + 2 * bonus) * factor >> 2 - defense`, with spread 8 plus 16 rolls of 0 to 7 (mean 64), and the factor is the target's battle property byte for the hit's element (`Effect_DoPhysicalAttack`: `$2E(a4, element * 2)`; `loc_659E` for ability rows). The property bytes in the data: every character's physical property is 2 (`InitialCharStats`), as are 113 of the 153 enemies' (29 have 1, 11 have 0); no record holds 4. `Character_Defend` writes 1 to the defender's battle physical property and nothing else; `Battle_RestoreStatsAtTurnEnd` copies the innate byte back. So the normal hit is half the spread term, not the whole, and Defend is a quarter for the physical element only. The research notes' "normal 4, the divisor" reads the formula's shape without the data; the stored bytes decide.

A computed check (rules version 14 data, `battle_cli --encounter formation_000 --level 1`, 60 seeds): a Monster Fly (attack 14) hitting Chaz (defense 10) deals 3.51 on average over 41 hits, damage 2 to 6. The ROM formula over the exact spread distribution gives 3.52 at property 2 (damage 1 to 7) and 17.5 at property 4 (11 to 24). Against a defending Chaz the formula gives 1.0 at property 1, which `defend_affinity` 50 reproduces; an attack of 60 against defense 20 gives 39.5 normally and 9.5 defended, in the formula and in core alike.

### Converters

* Maps: 151 talk points with no cell; the doors the tech dungeons' events open stay open (16); the `MapDataMan_*` flags are not on the talk points yet (18).
* Events: conditions on the leader, a free fifth slot, map ids and object state stay NOTEs.
* Maps: the conveyor belts, elevators, moving platforms and Garuberk Tower's doors (24).
* Text: name tokens and a game glossary, so the restored names can be shown.

