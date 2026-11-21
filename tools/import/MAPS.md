# Field maps

`convert_maps.py` turns the Phantasy Star IV (USA) field maps into area files ([`game/README.md`, "Areas"](../../game/README.md#areas)), one per map, written straight to the area format (the Tiled route is not needed; `tools/maps/area_to_tiled.py` opens any of them in Tiled). It also places the talk points of the original's objects and interaction areas as hooks, and writes the few events the map loader itself runs.

Python 3.10 or later, standard library only. The output stays in `source-material/import/areas/`, which git ignores.

## Run

```bash
python3 -I tools/import/convert_maps.py \
	--dump ~/opencode/psiv-dump --disasm PATH/ps4disasm \
	[--core source-material/import/core] [--text source-material/import/text] [--rom ROM] [-o source-material/import/areas] \
	[--scratch DIR [--game-data source-material/import/game]]
make -C game && game/build/game_cli --check DIR
```

* `--dump`: a psiv-dump checkout. Its `out/handoff/maps/*.json` (doors, edge exits, objects, chests, interaction areas, footer flags), `out/handoff/shops.json` and `out/handoff/dialogue/catalogue.json` are read, and its decoders (`map_parse`, `map_chunks`, `lzvar`, `ps4_paths`) are imported.
* `--rom`: the USA ROM (SHA1 `bc7ff6d6…`). Default: the dump's own lookup (`PSIV_ROM`, then PSIV Recomp's `rom/psiv.bin`). The dump's `layouts/` JSON reads each layout byte pair as a nametable word and drops bit 15, and its maps' `tile_chunks` keep the first 32 bytes of each chunk stream, so the walk layer, the world maps, the encounter tables, the shop table and the item names are read from the ROM.
* `--disasm`: the community disassembly. `ps4.constants.asm` gives the `MapID_*`, `ItemID_*`, `MusicID_*`, `EventFlag_*` and `TempEveFlag_*` names; `ps4.asm` the script warps, the spaceship's landing table and the run-event rows (below). psiv-dump's `constants.json` reads `$10` as 10, so it is not used.
* `--core`: the converted battle data. Items and equipment take the id of the entry whose `name` matches the in-game name (case and punctuation ignored).
* `--text`: the text import. Its `keymap.json` says which objects and interaction areas have a message, so only those get a hook (the ones `convert_events.py` writes a talk event for). Without it every object gets one.
* `--scratch DIR`: also writes DIR, a copy of `--game-data` (default `game/data`) with the areas added to `areas` (an area `--game-data` already lists is replaced), their names in every text table, `start` set to the original's start, `core_data` pointing at `--core` (or the copied directory's own), the map events and the flags the areas use, and the hooks of `meta/hooks.json` whose events the scripts listed there define. Neither source directory changes.

Output, besides one `<area>.json` per map:

| File | Holds |
| --- | --- |
| `meta/game_areas.json` | `areas` (for `game.json`, start area first), `start` (`piata_academy`, marker `spawn_31_19`, facing north), `events` (the map events file) and `flags` (every flag a port or hook uses) |
| `meta/area_names.json` | `area.<id>` display names for the text tables, from the map labels (`Piata Academy F1`) |
| `meta/hooks.json` | per area, the hooks: one interact hook per object with a message (`npc_<n>`, event `npc.<area>.<n>`) and per interaction area that does something (`spot_<n>`, event `spot.<area>.<n>`, with its flag as `block_flag`), the names and numbering `convert_events.py` uses; and the map variants' load hooks |
| `import_maps/maps.ev` | the map variants' events (`map.variant.<area>`); `game.json` lists it as `events/import_maps/maps.ev` |
| `meta/extras.json` | per listed area what the area format has no place for: ROM offset, music, footer flags, objects (cell, object, routine, dialogue id, facing), interaction areas (dialogue, events, battles), and `opened_doors` (below) |
| `meta/report.json` | counts, skipped and unlisted maps, and every dropped or approximated entry, every hook not placed, every warp marker `convert_events.py` will not find |
| `unlisted/<area>.json` | the maps left out of the game (below) |

The hooks are kept out of the area files so that an area file loads without the scripts: `--scratch` puts them in.

### The whole game

The events converter reads the areas (markers, objects), so run it after this converter, then this converter again over its scratch, which gives one directory with everything:

```bash
python3 -I tools/import/convert_maps.py   --dump ~/opencode/psiv-dump --disasm $D --rom ROM --core CORE
python3 -I tools/import/convert_events.py --dump ~/opencode/psiv-dump --disasm $D --rom ROM --core CORE --out SP/events --force --scratch SP/game_ev
python3 -I tools/import/convert_maps.py   --dump ~/opencode/psiv-dump --disasm $D --rom ROM --core CORE --game-data SP/game_ev --scratch SP/full
game/build/game_cli --check SP/full
```

`convert_events.py` runs without `--scratch-hooks`: its own `hooks.json` placement is replaced by `meta/hooks.json`, and both use the same hook ids, so adding both gives every hook twice.

## Mapping

| Original | Area file |
| --- | --- |
| `MapID_PiataAcademy_F1` | id `piata_academy_f1` (snake_case of the label) |
| Walk layer (BG when the map's walk flag is set, else FG; the world maps' uncompressed bands at `$10BE02` and `$1175C4`) | `map`: one cell per 16 px. A cell's collision code is bit 14 of its four nametable words (`GetChunkAndCollision`). Codes 8, $A (sand), $B, $C (counters and other "shop" tiles) are `#`, 9 is `~`, every other code is `.` |
| Doors (`Map_Transition_Data_2`) | `exits` on the code-1 cells inside the trigger's `XYRangeJmpTbl` box |
| Edge exits (`Map_Transition_Data_1`, often half-planes) | `exits` on the floor cells of the trigger the party can walk to from a way in |
| Spawn of a door or edge exit | marker `spawn_<x>_<y>` in the destination |
| Script warps: every `move.w #MapID_X, (Field_Map_Index)` in `ps4.asm` with constant `Map_Start_X_Pos` and `Map_Start_Y_Pos` near it (events, cutscenes, the map loader) | a marker `spawn_<x>_<y>` on the cell (x / 2, y / 2 + 1), or on the free neighbour `convert_events.py` looks at (below, above, right, left), so every converted `warp` finds one |
| The spaceship (`Cutscene_InsideSpaceship`): Mota and Dezo Spaceport, Le Roof Room (Rykros), Zelan, Kuran, the Air Castle | a port on each, on the boarding row its run-event watches (`RunEvent_EnterSpaceship`, `RunEvent_KuranEnterSpaceship`, `RunEvent_AirCstlEnterSpaceship`, `RunEvent_SilenceTmEnterSpaceship`) in the landing column, landing at marker `ship` on `loc_64B5A`'s cell. Its `flag` is the earliest flag of the destination menu (`loc_63EF2`) whose mask lists the place: `story.mota_spaceport` (the spaceport rises on Motavia with it), `story.dezo_spaceport` (Dezolis, Kuran), `story.alys_found` (Zelan), `story.air_castle_found`, `story.dark_force3_defeated` (Rykros) |
| Map variants the loader swaps in: Reshel 1 as Reshel 3 after `DarkForce3Defeated`, else as Reshel 2 after `DarkForce2` (`AdjustReshelMap`); Mile as Mile Dead after `Reunion` (`AdjustMileMap`) | load hooks in the base map, in the loader's order, with `require_flag`, running `map.variant.<variant>`: a warp to the variant's marker on the cell the world map's door leads to |
| Objects (NPCs) with a message in the map's dialogue tree | interact hook `npc_<n>` on the object's cell, else on a counter cell beside it (collision $B, $C: talking across a counter) |
| Interaction areas that show a message, run an event, start a battle or set a flag | interact hook `spot_<n>` on a cell of the trigger's box, walls first (signs), with the area's flag as `block_flag` (story, temp or chest flag, named as `convert_events.py` names them) |
| Map type | `kind`: Motavia, Dezolis and Rykros `field`; random battles on `dungeon`; else `town` |
| World map a map is reached from | `region` (`motavia` or `dezolis`) |
| Door of a world map into a town | the town's `arrival` |
| Treasure chests | `chests`: item (by `--core` name, else the snake_case `ItemID` name; ids $7D and up are items, below equipment), or money `item_id × 100`; flag `chest.<hex>` |
| Shop table at `$68394` (map, keeper position, type, index) | the counter in front of the keeper becomes floor and holds the `shops` entry (type 1 and 2, stock from `ShopInventories`) or the `rests` entry (type 0, `cost` = the price per party member at `$68112`) |
| Interaction areas of type 5 (market stalls) | `shops` on the counter the party faces |
| `Battle_EnemyFormationIndexes`, `Battle_FormationIndexes`, the Motavia and Dezolis group grids | `zones`: one zone over the map, or on the world maps one zone per rectangle of equal 64 px squares; `table` weights are the number of the group's 32 slots each formation fills; encounter ids `formation_<nnn>` (bank × 128 + slot), the battle converter's names |

Coordinates: the original keeps the leader's position 16 px above the feet, and collision, doors and spawns all go through that offset, so a position `(x, y)` in 16 px units is the cell `[x, y + 1]`.

Interaction areas are placed before objects, as `Interaction_DoChecks` tries the areas first: an area takes its cells walls first and an object's cell last, and an object whose cell an area took is left out (the area answers there in the original too). A hook goes on the first of its cells that is inside the map, free (no exit, marker or other solid thing), and beside floor the party reaches from the area's ways in. A floor cell is taken only if every exit, marker and solid thing reached before is still reached, from each way in on its own: a talk point is solid for good, so a guard the original removes later (Hahn's invisible blocks at the academy basement, `MapDataMan_PiataNearBasement`) must not cut one way in off from the rest. An object standing in a doorway may take the exit cells next to it that only it reached, as long as the rest of the door stays (5 objects, in `report.json` `approximated`).

## Unlisted maps

Five maps are converted to `unlisted/` and left out of `game_areas.json` and `extras.json`; exits into them are dropped:

* `valley_maze_unused`: nothing in the original names it.
* `monsen_cave`: its only way in is two edge triggers inside Monsen's fenced yard, whose sign reads "Danger: Cracks in the Ground No Trespassing"; no map update or event opens the fence, and no warp names the cave.
* `zelan_space`, `kuran_space`, `air_castle_space`: the spaceship's flight backdrops (`loc_64B34`). Only the flight cutscene (`loc_64568`) shows them; the ports replace the flight.

## Lost or approximated

* Tile art, palettes, animations, priority and the decoration plane: out of scope. Only collision is kept.
* `RunEvent` polls and map update scripts are events; `convert_events.py` converts them, but nothing hooks a run-event trigger yet (its `hooks.json` lists the areas that poll each one). The spaceship's run-events are the ports.
* Objects as actors: the format draws an actor on the interact hook named after it, but an actor needs a `game.json` entry and a `speaker.<id>` name, and its id is global, so the original's anonymous townspeople would need around 1,250 invented names. The hooks are plain talk points. The format has no place for an object's sprite, movement routine, starting facing (actors face south), or the map data managers that show and hide objects by story flag (`MapDataMan_*`); those stay in `extras.json`.
* Runtime layout changes (`MapDataManager`, map updates, the world maps' flag-gated chunk patches): the static layout is converted. A door whose trigger has no walkable cell in the static layout (a sliding door, a building that appears later, a door locked until a story point) is opened: the floor of its box is the exit, else its solid cells become floor (120 doors). Exits cannot depend on a flag, so these doors are open from the start. `extras.json` lists them per area as `opened_doors` (cells, destination, and the interaction areas on them: 118 of the 120 have one, the door-opening event of the tech dungeons or a "locked" message such as Zema's four houses).
* Map variants that depend on where the party comes from are not modelled: `AdjustGumbiousMap` (after `DarkForce2`, the Gumbious entrance leads to B2, and B1 back to Dezolis) and `AdjustZioFortNurvusMaps` (after `ZioNurvus`, Zio's fort leads from Motavia to Nurvus and back). A load hook cannot tell which way the party came in; the plain maps stay reachable through their exits.
* Spawning: the original lands the party on the door it came through. A spawn on an exit cell moves to the free floor next to it, across exit cells only, in the largest walkable region (the side the door leads into), then along the spawn facing (516 spawns). Any other spawn off floor moves along the spawn facing, then to the nearest free floor.
* Script warps whose cell has no free floor on or beside it: the crash landing's camera shot over Dezolis's mountains (`[16, 94]`, the cutscene then warps to the Raja temple) gets no marker, and the Gumbious exit to Dezolis (`[125, 70]`, map loader only) gets one two cells away.
* Sand blocks walking (it is `#`); vehicles and their terrain are not converted.
* The encounter rate: 10 grace steps then 1 in 32 per step on foot (1 in 128 in a vehicle). Zones use `min_steps` 10, `max_steps` 72, a uniform draw with the same mean of 41 steps. Vehicle encounter groups are not converted.
* Dezolis's group grid covers rows 0 to 128 only; the rest of that map is wall.
* Inn prices are per party member in the original; `cost` is the price for one.
* The air castle's port stays open after `Lashiec`, when the original's menu drops it; a port opens on one flag and never closes. Rykros's port opens with `DarkForce3Defeated`, so a party the story puts on Rykros earlier cannot leave by ship from there, which the original allows.
* Music ids are in `extras.json`; `music` needs ids from `presentation.audio`, which no converter writes yet.
* The hangar's chest-table entry for `ChestFlag_HangarOpen` (item 1 as filler, in a pocket of the mountains walled in on every side, never set or tested) is no chest and is dropped.
* A new game sets 11 chest flags (the table `loc_44414` copies to `Chest_Flags`), so those chests are open and empty from the start: the 10 that are in the maps (eight hold item 1, a Dagger, as filler; Kadary's storage room 100 meseta and the Weapon Plant a Repair-Kit) are dropped, the 11th is the hangar's.

## Counts

361 maps converted, 356 listed (210 towns, 143 dungeons, 3 fields) and 5 unlisted; 56 pointer table slots are `ErrorTrap` and skipped. 3,188 exit cells, 883 markers, 144 chests, 50 shops, 18 inns, 6 ports, 848 encounter zones. 1,240 hooks: 1,237 talk points and 3 variant load hooks. 231 talk points have no cell the check accepts (`report.json` `hooks_not_placed`):

* 113 interaction areas on doors that are opened here (the tech dungeons' door-opening events, the Bio-plant's door): the door is an exit instead.
* 34 shopkeepers and innkeepers behind a counter that holds their shop or inn.
* 54 objects whose cell and counters are walled in or taken: prisoners behind bars, extras of a scene standing on one cell (Tyler, Gryz's house), keepers whose counter is not next to them.
* 9 objects that would cut a way in off from the rest of their area: the blocks beside Hahn at the academy basement stairs and beside the Igglanova in B2, and guards and blocks in the Air Castle (2), Gumbious, the Inner Sanctuary, the Plate System, Vahal Fort and Zio's Fort.
* 7 objects on cells an interaction area takes: the Igglanova of the academy basement (its battle is the area's), and townspeople in Aiedo, the Climate Center, Meese, Piata Academy (2) and Tyler.
* 14 interaction areas on cells that are exits or walled in: the "locked" and "closed" notices on doors (Zema, Meese, the ruined Mile), books and cabinets behind counters, and four weapon events (Phonon, Burstroc, Posi Bolt, Hijammer) in boxes the static layout walls in. Placed before the objects, the Igglanova battle of the academy basement and two notices at Piata Academy now find a cell.

117 objects and interaction areas have nothing to say or do and get no hook.

## Validation

`game/build/game_cli --check` on the whole game (above), with the battle converter's current `core` and `game`, loads everything and reports 13 problems, none in the area graph, the hooks or the scripts:

* 6 chests with key items (`eclps_torch`, `rykr_ring`, `control_key`, `aero_prism`, `alshline`, `canceller`) and 3 shop stock entries (`pennant`, `wood_carvin`, `pengu_feed`) that the battle data does not have yet; they take the battle data's ids once it lists them by their in-game names.
* 4 unknown encounters in the placeholder `ember_steps` area, which the battle converter's `game` copies from `game/data`.

The check on this converter's scratch alone (no scripts, so only the variant hooks are added) reports the same 13. Every area reaches every other: `area_not_reached` and `area_no_entrance` are gone, through the ports, the variant warps and the warp markers.

The battle converter's directories, as they stand while it works, need two scratch-only patches to load: `core/rules.json` lacks `machine_recover_hp` (required by core since the rebase; 1, as `core/data`), and `game/events/steps.ev` names the placeholder's `hallow`, `gear_salve`, `cogwright` and `sentinel`, which the imported core does not have.

With the converted areas, `convert_events.py` turns 43 of its 44 warps into real ones (the one left is the crash landing's camera shot, above).

Every listed area, hooks included, round-trips through `tools/maps/area_to_tiled.py` and `tiled_to_area.py --check` unchanged.

## Change requests for core and game

* **Encounter rate (ENC-005).** `RunRandomBattles` counts down 10 steps after every map load and battle, then rolls on each step: a battle when `RNG & $1F` is 0 on foot (1 in 32), `RNG & $7F` in a vehicle (1 in 128). It does not roll while any of the 8 cells around the leader is a map-change cell. The remake draws a threshold uniformly between `min_steps` and `max_steps`. To be faithful, zones' `random` needs `grace_steps` (10) and `chance_per_step` (1 in N, 32), the vehicle rules in `game.json` a `chance_per_step` (128), and the counter a rule to skip steps next to an exit.
* **Doors that open on a flag.** An exit with `require_flag` (a wall cell until the flag is set) would let the 120 opened doors stay shut until the story opens them, with the original's "locked" interaction on them meanwhile, and would let the world maps' flag-gated chunk patches (the spaceports appearing, Mile destroyed) be data.
* **Ports that close.** A port `until` flag would close the air castle after `Lashiec`, as the ship's menu does.
