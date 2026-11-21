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
2. A base directory (`build/base/`): the battle import's `game.json` with no areas, scripts, actors, flags, journal entries, cameras, portraits, animations or music; the generic panel layouts and durations, and the `game.*` and `ui.*` text keys (without the placeholder's track titles) stay, taken from `game/data/text/en.json` and the battle import's table, so a battle import older than the game code still has every key the game and the sample read. An empty journal and an empty glossary.
3. `convert_events.py --scratch build/game_ev --game-data build/base`: the converted areas, the text tables, the scripts, flags, actors, audio ids and vehicles.
4. `convert_maps.py --game-data build/game_ev --scratch game_full`: the map variants' events and the maps import's talk points (the same hook ids as the scripts' `npc.*` and `spot.*` events).
5. The events import's `run_hooks` (run-event triggers and the new game's opening) go into the areas, and the `game.json` fields only the whole game knows: `core_data` (`../core`), `clear_flag` and `outside_experience_until`, and a `ui.track.*` title per audio id for the sample's sound test.
6. A test that no actor, flag, area or script of the placeholder is left.
7. `convert_audio.py --game game_full` ([AUDIO.md](AUDIO.md)), whose manifest covers the audio ids `game_full` uses, so it runs after it.
8. `convert_assets.py --data game_full -o assets` ([ASSETS.md](ASSETS.md)), then `convert_ui.py --builtin DIR -o assets` ([UI.md](UI.md)), which writes the sample's layout files into the same folder.
9. `assets_full/`: the art import's `source-material/import/assets/` (when there is one) and the audio import's `audio/`, files hard-linked, manifests merged (lists joined, a later entry of the same kind and id replacing an earlier one, objects merged).
10. `game/build/game_cli --check game_full`.

`game.json` choices:

| Field | Value | Source |
|---|---|---|
| `title` | Phantasy Star IV | |
| `start` | `piata_academy`, `spawn_31_19`, north; lineup Chaz at level 1; 500 meseta; no items | The maps import's start; `loc_44414` (the new game: 500 meseta, empty inventory). Chaz starts alone so that `Event_GameStart` adds Alys at her join level (7) |
| `outside_experience_until` | `story.reunion` | `Battle_VictoryMessage`: members outside the party share experience until `EventFlag_Reunion` |
| `clear_flag` | `story.profound_darkness` | `Cutscene_Ending` runs once it is set |
| `vehicles` | Every vehicle crosses floor and soft ground, the Hydrofoil also water; the Ice Digger breaks barriers until the party leaves the area; each is called by its key item; speed 200; the battles aboard draw from the vehicle's formation group | The events import (`TileColl*Ptrs`); the maps import writes `encounters` (formation groups 8, $A and $D, [MAPS.md](MAPS.md)) |
| `glossary` | empty | The text import's `glossary_shipped.csv` is a `tools/text` list, and the converted text has typed names, not name tokens |
| `presentation.music` | none | No converter writes title, victory, defeat or area music ids |

## Result

`game_cli --check source-material/import/game_full`: `OK: no problems.`

| | |
|---|---|
| Core | 5 statuses, 279 abilities (37 of them enemy skill copies, [README.md](README.md)), 26 items, 130 equipment pieces, 11 characters, 3 vehicles, 153 enemies, 531 encounters, 62 combos |
| Game | 356 areas, 883 markers, 3,181 exit cells, 1,612 hooks (1,317 talk points, 724 of them nameless actors', 3 map variant hooks, 292 run-event, recovery and opening hooks), 50 shops, 18 rest points, 144 chests, 848 encounter zones, 52 script files, 3,533 events, 344 flags (200 plus 144 chest flags), 746 actors (22 speakers, 724 nameless), 141 prices |
| Text (en) | 1,190 game text keys, 1,867 dialogue strings |
| Assets | 447 sounds (394 music, 53 cues) in `assets_full`; the sample's `--check-assets` on it: `OK: no problems.` |

The strict script check against the registry `game_cli` builds, the string check and `event_cli run` on every non-message event are in [EVENTS.md](EVENTS.md).

Two problems the merge showed were fixed in `convert_maps.py` (separate commits; [MAPS.md](MAPS.md)): talk points are placed with the original's order (interaction areas before objects, so the academy basement's Igglanova battle has its cell) and never cut a way in off from the rest of an area (Hahn's blocks walled off the basement for good); and the ten chests a new game already marks as opened are left out.

## Playthrough

The chapter scripts (`opening.txt`, `zio_fort.txt`, `ladea_nurvus.txt`, `zelan_dezolis.txt`, `dezolis_kyra.txt`) play the story from the new game to Kyra at the carnivorous forest on Dezolis, with no developer command; [PLAYTHROUGH.md](PLAYTHROUGH.md) has how to run them, the seeds that reach each chapter's end, the boss tactics, every converter fix they found and the blockers. The bosses need the terminal commands of changes 44 to 46: with them all 16 seeds clear the opening, 11 reach Ladea Tower, 6 beat the Nurvus Zio, 4 Kuran's Dark Force and 2 meet Kyra.

`game_cli --bot --encounters random --route tools/import/opening.txt --goal story.bio_plant_escape` plays the opening's route.

Along the way: the guild's fees (computed at run time) are not paid; objects the original shows only later stand there from the start (change 18 is not used yet); enemies a summoner brings in mid-battle print as `?` in the terminal (`Runner::battleName` keeps the names from the battle's start).

## What cannot be reproduced yet

The change list for core and the game. Rules version 13 (`origin/main` 6f4feb7) landed most of the first 25, rules version 14 (6a96126) most of 26 to 34, and f20d7ea (still rules version 14) 28 and 35 to 43; each line says whether the converters use it.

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
25. ~~Actors for the original's objects~~: landed and used: 724 visible objects are nameless actors on their talk points.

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

44. (Game, `game_cli`) **The macro editor in scripts.** The original's field menu edits eight macros (BAT-055), and `Session` has the editor (`createMacro`, `setMacroStep`, `deleteMacro`), but the terminal has no command for it, so a script can name a macro in `set auto` and in battle only when the battle data ships one. Field menu commands: `macro new NAME`, `macro delete NAME`, `macro step NAME MEMBER attack|defend|escape|ability ID|item ID [TARGET]` (replaces that member's step, else appends; TARGET `self`, `all`, `eN` for formation place N, or a member id), and `macros` (each macro with its steps). The chapter scripts build their boss macros this way.
45. (Game, `game_cli`) **Event battles left to the script under `--auto-battle`.** A boss battle starts from an event in the middle of the chapter scripts, which need auto-battle for the random battles around it. A command `autobattle on|off|random`: `random` plays random and visible-enemy battles as `--auto-battle` does and leaves a battle an event starts (`Session::battleSource()` `Event`) to the script's battle commands; `off` leaves every battle to the script. The chapter scripts set `random` before a boss and `on` after it.
46. (Game, `game_cli`; or core's auto-battle) **Macro rounds that fall back per member.** Core's auto-battle repeats the auto macro until a member falls or a step cannot be paid, then plays core's policy for the whole party; a boss fight therefore turns into the policy (Res on an android, basic attacks) after the first fallen member. A battle command `fight MACRO` that plays rounds with the macro until the battle ends (60 rounds at most), where a step whose cost cannot be paid or which has no target (`isCostIssue`, `MacroIssue::NoTarget`, a Rever with nobody down) takes the command core's policy gives that member for the round; and auto-battle with an auto macro playing random battles the same way (vehicle battles keep the policy). With it a macro step `raja ability rever` revives whoever falls and heals or attacks otherwise. The scripts use `fight` for the bosses after a first-round macro, and an auto macro in Kuran that keeps Chaz's and Rune's techniques for Dark Force.

47. (Core) **A macro step that uses a piece from the bag.** `applyMacro` takes an `item` step only for an item in the inventory, so a step naming a piece with `use` and `use_from_bag` (the Psyco-Wand, which nobody wears) falls back to a basic attack; `setCommand(actor, Command::item("psyco_wand", target))` works. The macro should accept such a piece as the battle command does. The Nurvus script sets the wand by hand over its first macro round.
48. (Game, `game_cli`) **Transforms in the terminal.** The battle printout shows nothing for `EnemyTransformed` (nor the strip of stat changes), so the Psyco-Wand's turning Zio into Zio 2 reads as no effect; a line such as "ZIO becomes ZIO." with the new form's name would show it.
49. (Core) **Auto-battle's heals on machines.** Core's policy picks a heal target among all hurt members, so it spends Res and Gires (`kinds: ["living"]`) on Demi and Wren, which they do not reach ("Res on Demi" every round at Gy-Laguiah). It should pick only members of a kind the heal reaches, as the macro rounds' heal pick does.

44 to 46 were tried on a build of `game_cli` with a patched `runner.cpp` (outside the repo, not committed): with them Gy-Laguiah is won at the levels the party reaches (16 to 17, Rune 20) on 11 of 13 seeds that reach him, against none for auto-battle at 24, the Nurvus Zio on 4 of 5, and Kuran's Dark Force at 26 to 28 on 4 of 5.

#### Evidence for 31 and 33

`Battle_CalculateDamage` computes `((attack * spread >> 6) + attack + 2 * bonus) * factor >> 2 - defense`, with spread 8 plus 16 rolls of 0 to 7 (mean 64), and the factor is the target's battle property byte for the hit's element (`Effect_DoPhysicalAttack`: `$2E(a4, element * 2)`; `loc_659E` for ability rows). The property bytes in the data: every character's physical property is 2 (`InitialCharStats`), as are 113 of the 153 enemies' (29 have 1, 11 have 0); no record holds 4. `Character_Defend` writes 1 to the defender's battle physical property and nothing else; `Battle_RestoreStatsAtTurnEnd` copies the innate byte back. So the normal hit is half the spread term, not the whole, and Defend is a quarter for the physical element only. The research notes' "normal 4, the divisor" reads the formula's shape without the data; the stored bytes decide.

A computed check (rules version 14 data, `battle_cli --encounter formation_000 --level 1`, 60 seeds): a Monster Fly (attack 14) hitting Chaz (defense 10) deals 3.51 on average over 41 hits, damage 2 to 6. The ROM formula over the exact spread distribution gives 3.52 at property 2 (damage 1 to 7) and 17.5 at property 4 (11 to 24). Against a defending Chaz the formula gives 1.0 at property 1, which `defend_affinity` 50 reproduces; an attack of 60 against defense 20 gives 39.5 normally and 9.5 defended, in the formula and in core alike.

### Converters

* Maps: 151 talk points with no cell; the doors the tech dungeons' events open stay open (16); the `MapDataMan_*` flags are not on the talk points yet (18).
* Events: conditions on the leader, a free fifth slot, map ids and object state stay NOTEs.
* Maps: the conveyor belts, elevators, moving platforms and Garuberk Tower's doors (24).
* Text: name tokens and a game glossary, so the restored names can be shown.

