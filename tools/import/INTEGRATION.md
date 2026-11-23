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
68. ~~(Game) **Field music aboard a vehicle.**~~ landed (R193) and used: each vehicle's `presentation.music.vehicles` entry is `{"battle", "field"}`, the field track the one the original plays while any vehicle is out.
69. ~~(Game) **Field steps under a status.**~~ landed (R141, R163) and used: `field_poison` on the maps whose header sets it, `field_paralysis` on every map.
70. ~~(Game) **Arrival names by the map the party came from.**~~ landed (R162) and used: areas' `arrive_notice` lists by previous area and towns' `arrival_from`.
71. ~~(Game) **Follower placement per exit.**~~ landed (R185) and used: each exit's `followers` from its record (436 `down`, 8 `up`, 4 `right`), `followers_arrive` and `followers_arrive_other` `stacked`.
72. ~~(Game) **Followers on the door cell.**~~ landed (R189) and used: `followers_on_exits` true.
73. ~~(Game) **Towns on the return list from the new game.**~~ landed (R190) and used: `start_towns` from the new game's town flags; the opening no longer visits the start town, which keeps its `arrival_from`.
74. ~~(Game) **A return to a town that lands outside it.**~~ landed (R192) and used: each town on the original's per-world town-place tables has a `return` on its world map (21 towns).
75. ~~(Game) **A scripted actor shown again despite its talk point's flags.**~~ landed (R194) and used: an actor a script clears and whose talk point a flag hides for good carries the talk point's flags as a `game.json` actor (6 actors) and is removed `until reload`, no longer for good.
76. ~~(Sample) **The field menu as a list.**~~ landed in 164fe251 (`navigation` "list") and used: Up and Down choose, Confirm opens, STATE's STATUS / ORDER on its confirm.
77. ~~(Sample) **Item rows one per copy.**~~ landed in 164fe251 and used: `stack_rows` "single" with `count_format_one` "" on the Items page (`Menu.$7` at the original's 112), `name` on the shop's rows, a battle item's count only above one.
78. ~~(Sample) **Travel items as the original uses them.**~~ landed in 164fe251 and used: `one_destination` "go", `cancel_row` 0, `leave_key` `ui.travel.leaving` (Win_ItemTeleportMsg's first message), no arrival message, `message_ms` 0.
79. ~~(Sample) **The shop's conversation.**~~ landed in 164fe251 and used: `flow` welcome, mode, list, confirm, result, farewell; the keepers' goodbye lines as `farewell`.
80. ~~(Sample) **The inn's welcome first.**~~ landed in 164fe251 and used: `flow` welcome, choice, result (see 85 for the farewell).
81. ~~(Sample) **A lost battle back to the title's intro.**~~ landed in 164fe251 and used: `intro` steps at Title_FadingTextData's counts and `after_defeat` "intro" (see 87 for the planet).
82. ~~(Sample) **A vehicle battle's own windows.**~~ landed in 164fe251 and used: `battle_front_vehicle.json` and `battle_side_vehicle.json` in the vehicles' green, opening on the vehicle's rows (see 84). `command_open_delay` and `result_sequence` are used too (see 86).
83. ~~(Tools) **The area format without `return`.**~~ landed (R195): the maps import writes `return` through the area format again.
84. ~~(Sample) **A vehicle's options row.**~~ landed in da180cfb and used: `command_rows.vehicle` attack, `options` (the cartridge's OPTIN), escape, the weapons in the technique list's place with the first menu kept (`command_items`).
85. ~~(Sample) **The inn's farewell when the party declines.**~~ landed in da180cfb and used: `decline` after `result` (the keeper's declined line, `VOICE.decline`); no farewell after a stay, as the original's thanks closes the inn.
86. ~~(Sample) **Level-ups two lines a page.**~~ landed in da180cfb and used: `level_page_lines` 2 in the results window's own size, the page arrow on `level_more`.
87. ~~(Sample) **Part of a picture for the title's intro.**~~ landed in da180cfb and used: the title background's planet column (x 48, 64 wide) under the intro's lines, scrolling up to rest 2048 frames after the reset.
88. ~~(Sample) **The load screen's slot blocks.**~~ landed in da180cfb and 706469b5 and used: three blocks side by side (`navigation` "row", `show_empty`), the members' field figures, Chaz's LV, the party's money (`money`), NO DATA; no direction hint (the original has none).
89. ~~(Sample) **The shop's question before its YES / NO.**~~ landed in da180cfb and used: `question` before `confirm`.
90. ~~(Sample) **Travel by the thing used, over the menu.**~~ landed in da180cfb and used: `one_destination_for` town list, dungeon_exit go (the Telepipe and Ryuka list, the Escapipe and Hinas go), `over_menu` 1.
91. ~~(Sample) **A confirm while a page is revealing.**~~ landed (0.20 sample: dialogue params `reveal_confirm`, `reveal_hold_cps`). For the layout: `reveal_confirm` `hold` and `reveal_hold_cps` 60 (one character a frame while a button is held, `RunText`), with `cps` the original's 20 at the default text speed.
92. (Sample, parity) **The text pace measured on the same terms.** The original's default text speed is `Message_Speed` 2, three frames a character (20 a second; settings 0 to 4 are 1 to 5 frames), which the layout's `normal` already is; the capture's 24 a second mixes in the one-frame characters of held presses. The remake's measure counts frames where the shown count did not grow (`remake.py`, `0 <= shown - prev`), so pauses and held frames lower it to 10 to 15. Counting only frames where characters were added, as the original's measure does, would compare like with like.
101. ~~(Sample) **The system menu's save as the original's.**~~ landed in 97f71f81 and used: `save_slots` `flow` slots, confirm, saved with `over_page`; the question, the overwrite YES / NO and the cartridge's `{0}-File has been saved.` with the slot's number in the message window.
102. ~~(Sample) **No notice for a travel item, its refusal in the item page.**~~ landed in 97f71f81 and used: `used_toast` 0, `refusal` "page" (Items' and the abilities pages' message window).
103. ~~(Sample) **The guild board stays up.**~~ landed (0.21: `choice ... keep`, option `state`, `choice clear`) and used: the intro is said in the message box, the board's eight rows are a kept choice under the job's description and its YES / NO, cleared when the party takes a job or leaves the board. For the layout (`option_states`): `done` for a paid job's row (`loc_71A96`'s `$A000` palette) and `pending` for a job not listed yet (`$E000`, the yellow of the captures; the original also gives it to a withdrawn job, which keeps `done` or nothing here, one state a row).
104. ~~(Sample) **Followers after travel from the town list.**~~ fixed in 97f71f81 (stacked followers in the draw list from the arrival).
105. ~~(Game) **The talk point that follows a wanderer, in the check's walk.**~~ landed (0.21) and used: `WANDERER_HOMES_FREE` on; the academy's first-floor townspeople stand on their own cells, (22,8) in front of a bookshelf and (16,8).
106. ~~(Layout, assets) **Event cues under the battle animations.**~~ done in anim/to_schema.py: scripts turn off only the cues their own sounds stand for (`sfx_slasher` the critical's), `miss` and `enemy_down` stay with the events. All 547 battle animation scripts set their event cues off with `true` (`event_cues_off`), so `enemy_down` (`SFXID_EnemyKilled`) never plays (s07, s20, s21, s22: 0 against 2 to 4), while 66 scripts play `sfx_slasher` themselves on every release (s07: 6 against 2; the original plays it on a critical hit only, the manifest's `critical`). Listing only the cues each script plays itself (`hit`, `critical`, `miss` where it has its own sound) and leaving `enemy_down` on, and dropping `sfx_slasher` from scripts whose hit is not a critical, would match; anim/to_schema.py writes these.
107. (Sample) **The music through a map's load hold.** With `map_load_hold_ms` the sample silences the music during the hold and starts the new area's track after it, even when that track is the one playing; the original keeps a track that is already playing across the load (the area track is written only when it differs from `Saved_Sound_Index`), so going from the principal's office to the academy floor the town music never stops (s30 `e19_office_to_f1`: the original's town music against none at the mark). Keeping the music when the new area's track is the current one would match.
108. ~~(Sample) **The system menu's selectors and BUTTONS.**~~ landed in 3e92e63e (0.22) and used: `settings` picker, `picker_confirm` close, `row_value` hide, the `controls` row as BUTTONS, the selector in `System.$2`'s place (`FST`, the five levels over their slot boxes, `SLW`) and its question (`ui.options.<id>_prompt`) in the message window; the five levels for `game.json` are in UI.md.
109. ~~(Game, sample) **A chest's opening line.**~~ landed in 3e92e63e (0.22) and used: the text import writes `game.chest_opened` and `game.chest_opened.chest`/`.box` from the cartridge (`presentation.chest_opened_notice` and the chests' `kind` are the event data's).
110. ~~(Game, sample) **The battle's eight macros.**~~ landed in 3e92e63e (0.22) and used: `macro_slots` A to H in `Battle_OpenMacroLetters`' window, an empty slot's letter in battle line 2's ink and a set one in the text's (`option_states`), the highlighted macro's `macro_lines` in `Battle_OpenMacroChar`'s.
111. ~~(Events, game) **A choice the Back button answers.**~~ landed (0.22, `option back`) and used: the guild board is its eight rows, Cancel leaving it with the keeper's farewell.
112. ~~(Sample) **A prompt's pages before its options.**~~ landed (0.22: a prompt's earlier pages show as lines, the options come with its last page) and used as is: the job offer's pages, then the fee question with YES / NO.
113. (Parity) **The guild's keeper and the board's rows.** The person behind the guild's counter (`obj.hunters_guild.8`, (29,24)) is in the original too: the capture's object list has it (routine 8108, the fixed people of request 95) and the screenshots show it at every checkpoint; the harness counts only the five townspeople routines on the original's side. The original's board has eight rows at this point of the story, the ranch job and seven `Listing Pending` rows in yellow (`loc_71A96`), as the screenshots show; the text read from the capture leaves out the yellow rows, so the board reads as one job.
114. ~~(Layout) **The guild's intro: one message of two pages.**~~ done in convert_ui.py: the board stands from the choice's start (any page of its prompt: `option_rows` are given while the earlier pages show), its cursor coming with the last page.
115. ~~(Game) **A marker on a gate's talk point.**~~ landed (0.23) and used: the guards' talk points stand on the gate's row again, over the arrival from the field, so the leader stops on the row before it as in the original.
116. ~~(Events, game) **The leader placed on an actor's cell.**~~ landed (0.23, `place leader at`) and used: Alys becomes the leader on her own cell facing west, after stepping to the row the leader walked in on (`LEADER_ON_OBJECT`).
117. ~~(Game) **Start levels per member.**~~ landed (0.23) and used: the new game starts with Chaz and Alys, each at the initial stats table's level; the opening no longer adds Alys.
118. ~~(Sample) **The title waits in silence after a skip.**~~ landed in 2509ae36 (0.23) and used: title `intro_end_music` "stop".
119. ~~(Sample) **What the map load hold holds back.**~~ landed in 2509ae36 (0.23) and used: field `map_hold_events` "wait".
120. ~~(Sample, parity) **A vehicle's engine sound a step.**~~ fixed in the engine (0.23: step sounds no longer bunch).
121. ~~(Layout, text) **The chest window's line.**~~ done in convert_text.py: `game.chest_opened.chest` and `.box` (and `game.chest_opened`, the chest's) are the cartridge's `Chest` / `Box` before ` has been opened!`; the levels' labels `ui.text_speed.1`-`5` and `ui.battle_speed.1`-`5` are the selector's digits (`loc_2AA53E`).
122. ~~(Sample) **Save from the system page under `settings` picker.**~~ fixed in 2509ae36 (0.23).
123. (Events, game) **The old leader stays where it stood.** When Alys becomes the leader on her own cell (`Event_AlysFound`) the original copies Chaz into the second slot on his own cell, one behind her (s02 `alys_joined`: Chaz 16 pixels east of the leader); `place leader at` stacks the followers on the new leader (s02 now: none drawn behind). A form that leaves the followers on the cells they stand on, or puts the old leader on its own cell as the next member, would match.
125. (Sample) **The save list's level is the hero's.** The original's save slots (`System.$1`) show Chaz's level whoever leads (s09, s31 `saved`: `LV 1` with Alys leading at 7), as CONTINUE's blocks do; the `save_slots` rows have only the leader's `level`. The rows' `members` (as `load_game`'s: `id`, `level`) would let the layout show Chaz's.
126. (Sample) **The title's music after a crawl that ends by itself.** With `intro_end_music` "stop" the title goes silent whether the crawl was skipped or ran out; the original's music plays on after a crawl that ends by itself (s14 `later`, `much_later`: the crawl after a defeat, the original's title track against none) and stops only on Start (s01 `title_menu`). In s01 the first Start (frame 300) skips the original's opening logo, not the crawl, so its `title` mark is mid-crawl with music where the remake's first press ends the intro and silences it. A value for a skip apart from a natural end (`intro_end_music` for the skip, say `intro_done_music` "keep" for the end) would match s14; the logo before the crawl as its own skippable step would match s01.
93. ~~(Game) **Sounds the field plays.**~~ landed (0.20, `presentation.sounds`) and used: `chest` `sfx_chest_opened`; `travel` `sfx_telepipe` for both items (`Win_ItemTeleportMsg`), `travel_things` `sfx_teleport` for Ryuka and Hinas (`Win_TechTeleportMsg`); each vehicle's `move` per step (`loc_579FA`: `sfx_hydrofoil` aboard the Hydrofoil, `sfx_land_rover` aboard the others); boarding and leaving play none in the original.
94. (Sample, layout) **Battle sounds by the original's rules.** The engine side landed (0.20: one event cue per frame, every `enemy_down`). Left for the battle animation data (see 106).
95. (Parity) **People compared by the same kinds.** The original's people are counted only for routines 803C, 8040, 804C, 8038 and 8068 (`PEOPLE` in compare.py), while every remake actor counts, so a person both sides draw on the same cell reads as one the original lacks: the fixed keepers (8108: the Piata inn's and the Hunters' Guild's), the Aiedo walker on its row (8088), the Aiedo store's shopper (813C) and Hahn before the basement (806C), 20 of the 31 people findings. The others are wanderers near the edge of the compared screen while the leaders stand on other cells, or a scenario that has not reached its place (s08: the remake's leader is still in the academy). Counting the remake's actors only for the same object kinds, through `extras.json`'s object types, would compare like with like.
96. (Game) **A wanderer's home in the data check.** Partly landed (0.20): a wandering actor's home no longer counts as solid, but the check's walk (`Area::walkable`) still treats the cell of the interact hook that follows it (`talk_at` `actor`) as a wall unless the hook is switchable; see 105.
97. ~~(Sample) **The time a map takes to load.**~~ landed (0.20) and used: `presentation.map_load_hold_ms` 750 (45 frames) and `map_load_hold_on_load` true.
98. ~~(Sample) **The selection sound as a dialogue opens.**~~ landed (0.20 sample: dialogue param `dialogue_open_sound`). For the layout: `dialogue_open_sound` `sfx_selection` (`SFXID_Selection`, which `Event_GetAndRunDialogue` plays before `Window_Create`); a page advance stays silent.
99. (Sample) ~~**Travel over the open page too.**~~ landed in 706469b5 and used.
100. (Sample, game) ~~**The defeat's message by the last member.**~~ landed in 706469b5 and used.

#### Evidence for 31 and 33

`Battle_CalculateDamage` computes `((attack * spread >> 6) + attack + 2 * bonus) * factor >> 2 - defense`, with spread 8 plus 16 rolls of 0 to 7 (mean 64), and the factor is the target's battle property byte for the hit's element (`Effect_DoPhysicalAttack`: `$2E(a4, element * 2)`; `loc_659E` for ability rows). The property bytes in the data: every character's physical property is 2 (`InitialCharStats`), as are 113 of the 153 enemies' (29 have 1, 11 have 0); no record holds 4. `Character_Defend` writes 1 to the defender's battle physical property and nothing else; `Battle_RestoreStatsAtTurnEnd` copies the innate byte back. So the normal hit is half the spread term, not the whole, and Defend is a quarter for the physical element only. The research notes' "normal 4, the divisor" reads the formula's shape without the data; the stored bytes decide.

A computed check (rules version 14 data, `battle_cli --encounter formation_000 --level 1`, 60 seeds): a Monster Fly (attack 14) hitting Chaz (defense 10) deals 3.51 on average over 41 hits, damage 2 to 6. The ROM formula over the exact spread distribution gives 3.52 at property 2 (damage 1 to 7) and 17.5 at property 4 (11 to 24). Against a defending Chaz the formula gives 1.0 at property 1, which `defend_affinity` 50 reproduces; an attack of 60 against defense 20 gives 39.5 normally and 9.5 defended, in the formula and in core alike.

### Converters

* Maps: 151 talk points with no cell; the doors the tech dungeons' events open stay open (16); the `MapDataMan_*` flags are not on the talk points yet (18).
* Events: conditions on the leader, a free fifth slot, map ids and object state stay NOTEs.
* Maps: the conveyor belts, elevators, moving platforms and Garuberk Tower's doors (24).
* Text: name tokens and a game glossary, so the restored names can be shown.

