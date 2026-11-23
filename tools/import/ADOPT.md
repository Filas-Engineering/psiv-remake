# Engine names the converters write

Every name the converters take from the engine's rules push (`origin/main` 0620e2b and f83e4d4) is a constant or a
one-line switch, listed here by converter. When the engine renames a key or a command, change the constant; when it
adds one the list names as waiting, flip the switch and run `game/build/game_cli --check` on the rebuilt
`game_full`. Unknown keys are load errors, so the check catches a name that does not match.

## convert_battle.py

| Constant | Value | Where it goes |
| --- | --- | --- |
| `ATTACK_STATS` | 1 `strength`, 2 `mental`, 3 `agility`, 4 `dexterity`, 5 `attack`, 6 `defense`, 7 `magic_defense` | a row's user stat (`attack_stat`, `user_stat`) and resistance stat (`target_stat`) |
| `ROLL_USER_STAT`, `ROLL_TARGET_STAT`, `ROLL_USER_POWER`, `ROLL_ELEMENT`, `ROLL_ALWAYS` | `user_stat`, `target_stat`, `user_power`, `element`, `always_lands` | `apply_status`, a lowering `modify_stat`, `instant_defeat` (`roll_keys`) |
| `WEAPON_ATTACK_BONUS` | `attack` | a weapon's `stats` key for its attack bonus |
| `EFFECTIVENESS_BASELINE` | (`effectiveness_baseline`, 100) | `rules.json` |
| `FIRST_TURN` | `first_turn` | the override Profound Darkness 1 waits with (`OPENING_WAITS`) |
| `KEEPS_AMBUSH` | `keeps_ambush` | Profound Darkness 1 and 2 (`KEEP_AMBUSH`) |
| `ENEMY_ATTACK_PROPERTY` | poison, paralysis `efess`; sleep, seal `psychic` | an enemy basic attack's status roll element |

Powers and stats of 0 are written as stored (no `max(1, ...)` left on heals, item damage, `use_power`, level stats,
enemy and vehicle stats). `status_resist` is no longer written: every roll names its element.

## convert_events.py

| Constant | Value | Where it goes |
| --- | --- | --- |
| `PARTY_SAVE`, `PARTY_RESTORE` | `party save`, `party restore` | the copies to and from `Saved_Char_ID_Mem` |
| `PARTY_ORDER` | `party order {members}` | a lineup write that names the leader first |
| `PARTY_REMOVE_SILENT` | `party remove {member} silent` | everyone a whole-lineup write leaves out |
| `ENGINE_NEXT["face_direction"]`, `["place"]` | `face {actor} {direction}`, `place {actor} {x} 0 {y}` | turns and placements of a known actor |
| `BATTLE_OPENING_ENEMY_FIRST` | `opening enemy_first` | `ENEMY_FIRST_BATTLES` (event battle 26) |
| `ENDINGS`, `END_GAME` | `Cutscene_Ending` -> `credits staff_roll`, `end game` | the last story event |
| `WARP_FOLLOWERS` | 4 `down`, 8 `up`, $C `left`, $10 `right` | a handler's warp with its `Map_Start_Char_Align`: `warp ... followers <placement>` (R195) |
| `MUSIC_VEHICLES`, `MUSIC_AREAS` | `vehicles`, `areas` | `presentation.music` (battle and field tracks by vehicle, `VEHICLE_BATTLE_MUSIC` and `VEHICLE_FIELD_MUSIC` as `{"battle", "field"}`, R193; area track by flag) |
| `GUILD_STATES` | paid `done`, not listed `pending` | the guild board's rows as a kept choice (`choice keep`, option `state`, `choice clear`; 0.21), the layout's `option_states` words |
| `ACTOR_FLAGS` | `True` | `game_events.json` `actor_flags`: a cleared actor whose talk point a flag hides for good gets those flags in `game.json` (R194) and a `remove ... until reload`; `False` removes it for good |
| `NEXT_PUSH` | `True` (f5ec424) | turns on `NEXT_PUSH_COMMANDS` (`picture show {name}`, `picture hide`, `picture clear`, `camera to {x} {y}`, then `camera reset` at the event's end) and `presentation.pictures` (`PRESENTATION_PICTURES`: every `panel_N` the scripts and the text name, with `PROLOGUE_PICTURE`) |
| `LEADER_ON_OBJECT` | `Event_AlysFound`: Alys's object, facing west | `place leader at` after the lineup's order, the object stepping to the trigger's row first (0.23) |
| `PARTY_SIZE_VAR`, `TILE_TERRAIN` | `import.party_size`; codes 0, 1 `floor`, 9 `water`, $A `soft`, $B `barrier`, $C `counter` | the party's size counted for a slot test; the `tile` condition by the collision code (R147: `leader`, `music`, `area` and `tile` tests) |
| `MAP_CONVEYORS` | the two belt run-events | left to convert_maps.py's conveyors |

Follower walks (`follow_leader`) write `together` blocks with `sequence`; a cleared object slot (`loc_5B0C0`) writes
`remove <actor> until reload` or `hide <character>`. The opening no longer visits the start town (`game.json` `start_towns`, R190).

## convert_maps.py

| Constant | Value | Where it goes |
| --- | --- | --- |
| `COUNTER_TILE` | `=` | every collision $C cell in the map rows |
| `WANDERER_HOMES_FREE` | `True` | a walking townsperson's talk point may take its own cell whatever it would cut off (0.21) |
| `TOWN_RETURNS`, `TELEPORT_TABLES` | `True`; the three worlds' town-place tables | each town's `return` (R192): its Telepipe landing on its world map |
| `HOOK_CELLS`, `HOOK_ACTOR_AT` | `cells`, `actor_at` | a talk point's other faced cells; a keeper's own cell behind its counter only with `KEEPERS_BY_ACTOR_AT` (off: keepers are homed actors with `solid` false, since any solid actor slows `game_cli`'s walks, INTEGRATION.md 66) |
| `POINT_KEEPER`, `POINT_VOICE`, `REST_PER_MEMBER` | `keeper`, `voice`, `per_member` | shops and rest points |
| `DUNGEON_EXIT` | `dungeon_exit` | each dungeon area's Escapipe place |
| `STEP_CHANCE_FOOT`, `STEP_CHANCE_VEHICLE` | 37, 33 | random zones' `step_chance`, `vehicle_step_chance` (no `min_steps`/`max_steps`) |
| `ACTOR_WANDER`, `TOUCH_TRIGGER` | `wander`, `touch` | walking townspeople (`object_walkers`, `WALK_PAUSE_MS`, `WALK_SPEED_PERCENT`); `PSIV_IMPORT_STILL_TOWNSPEOPLE=1` in the environment leaves them on their talk points (`WANDERING_TOWNSPEOPLE`), which the chapter scripts need while `game_cli`'s `walk` spins on a wanderer in its way |
| `AREA_ARRIVE_NOTICE` | `arrive_notice` (false) | areas `FieldRoutine_PlaceName`'s table does not name |
| `EXIT_CLOSED_TILE` | `closed_tile` (`normal`) | shut doors and the world maps' doors while their flags do not hold |
| `OPEN_DOORS`, `STORY_DOORS`, `SLIDING_DOOR_EVENTS`, `DOOR_FLAG` | `PSIV_IMPORT_OPEN_DOORS=1`; table; `$13`, 3, 4; `import.door.{area}.{k}` | the doors the static layout keeps shut: exits closed on the door's cells with the talk point on them (R145); with `AREA_RESET_FLAGS` (off until the sample reads flag objects) the sliding doors' flags in `game_areas.json` `reset_flags`, which `build_all.py` writes as `flags` entries with `FLAG_RESET` (`reset` `area`, R146); off, a load hook `doors_shut` per area clears them |
| `SPAWN_ON_DOOR` | on (`PSIV_IMPORT_SPAWN_OFF_DOOR=1` turns it off) | arrivals on the door cell they came through (R150), walked off across the door's other cells (`exit_fires` `from_floor`) |
| `FIELD_POISON`, `FIELD_PARALYSIS` | `field_poison`, `field_paralysis` | poison on the maps whose header sets `Field_Poison_Flag`, paralysis wearing off on every map (R163) |
| `EXIT_FIRES`, `ARRIVAL_FROM`, `POINT_NAME` | `fires` `always` on edge exits; `arrival_from`; shop and rest point `name` | the original's two exit checks (R161), the town register by previous map (R162), display names (`ui.shop_kind.*`, `ui.inn.title`, R165) |
| `PLATFORMS`, `PLATFORM_STEP_MS`, `PLATFORM_PAUSE_MS` | `platforms`, 133, 1000 | the six moving platforms, `triggered` (R129) |
| `WANDER_STAND`, `WANDER_AXIS`, `ACTOR_PATROL`, `--motion` | `stand_percent`, `axis`, `patrol`; `source-material/import/motion/motion.json` | walkers and courses from the field motion decode (R126, R127) |
| `GATE_GUARDS` | Piata: object `$4C`, `EventFlag_PrincipalConfession` | talk points on the gate cells between the two guards |
| `CONVEYORS`, `CONVEYOR_STEP_MS`, `REVERSIBLE_BELTS` | `conveyors`, 133, `False` | the belts; the reversed belt (a second conveyor on the same cells) waits for the sample, which loads one per cell and whole-number step times |

## build_all.py

| Constant | Value | Where it goes |
| --- | --- | --- |
| `STEP_MS` | 133.5 | every area's `step_ms` |
| `GAME_RULES` | `interact` `faced`, `interact_across` false, `arrive_notice` `walked`, `step_timing` `exact`, `party_talk_ambient` false, `random_encounters_everywhere` true, `leave_equipment` `keep` | `game.json` |
| `GAME_RULES` `followers_on_exits` | true | the member behind the leader stands on the door's own cell after a building's door (R189) |
| `start_towns`, actor flags | from `game_areas.json` `start_towns`, `game_events.json` `actor_flags` | `game.json` `start_towns` (R190), flags on those `game.json` actors (R194) |
| `OPTION_LEVELS` | text speed 60, 30, 20, 15, 12 characters a second; battle speed 300, 150, 100, 75, 60 percent; default `3` | `game.json` `presentation.options` (0.22) |
| `CHEST_OPENED_NOTICE` | `True` | `presentation.chest_opened_notice`, on once `game.chest_opened.<kind>` texts exist for every chest kind |
| `FIELD_SOUNDS` | `chest` `sfx_chest_opened`, `travel` `sfx_telepipe`, `travel_things` Ryuka and Hinas `sfx_teleport`, vehicles' `move` (`sfx_hydrofoil`, `sfx_land_rover`) | `game.json` `presentation.sounds` (0.20), the ids added to `presentation.audio` |
| `PRESENTATION_RULES` `map_load_hold_ms`, `map_load_hold_on_load` | 750, true | `game.json` `presentation`: RefreshMap's black while a map loads (0.20) |
| `PRESENTATION_RULES` | `flash_default` `original` | `game.json` `presentation` (`flashing.json` is gone) |
| `GAME_RULES` `grace_ms` | 0 | no grace besides the zones' 9 steps after a load or a battle; `bag_slots` 40 and `bag_stacking` `single` (the original's 40 slots of one item each; `item_cap` 40), `manual_slots` 3 and `autosave` false (3 files, no autosave), `exit_fires` `from_floor`, `followers_arrive` `stacked` (each exit's own `followers` from the maps import, R185), `arrive_notice` `always` (the areas decide), `machine_step_heal` 1 and `machine_step_heal_fallen` `off` (`loc_5797E`: Demi and Wren regain 1 HP a step); kept from the template: `round_ms` 4000 (headless play time only), `autosave_slots` 3 (unused with autosave off), `money_cap` 999999 |
| engine keys | every `game.*` and `ui.*` key of `game/data/text/en.json` | the merged table; the build fails when one is missing |
| `STAFF_ROLL_MUSIC` | `music.staff_roll` | `game.json` `credits.staff_roll.music` |
| `NEXT_PUSH` | `True` (f5ec424) | turns on each exit's `EXIT_SOUND` (`sound`, from the events import's stairs exits) and `presentation.music.fade_ms` 0 (`MUSIC_FADE_MS`) |

## convert_text.py

| Constant | Value | Where it goes |
| --- | --- | --- |
| `CREDITS_ID`, `CREDITS_PREFIX` | `staff_roll`, `credits.staff_roll` | the staff roll's text keys (`.hNN`, `.hNN.lM`) and `keymap.json` `credits`, which `build_all.py` writes to `game.json` `credits` |

## Scripts

The chapter scripts use `autobattle on aboard` around every Ice Digger and Hydrofoil drive (the `aboard` macro of
`dezolis_kyra.txt`: `macro step aboard 0 ice_digger ability vehicle_n_spher` and `1 hydrofoil ability
vehicle_x_burst`) and `autobattle on` after it. No `dev` command is left in them.
