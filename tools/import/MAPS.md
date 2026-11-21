# Field maps

`convert_maps.py` turns the Phantasy Star IV (USA) field maps into area files ([`game/README.md`, "Areas"](../../game/README.md#areas)), one per map, written straight to the area format (the Tiled route is not needed; `tools/maps/area_to_tiled.py` opens any of them in Tiled).

Python 3.10 or later, standard library only. The output stays in `source-material/import/areas/`, which git ignores.

## Run

```bash
python3 -I tools/import/convert_maps.py \
	--dump ~/opencode/psiv-dump --disasm PATH/ps4disasm \
	[--core source-material/import/core] [--rom ROM] [-o source-material/import/areas] \
	[--scratch DIR [--game-data source-material/import/game]]
make -C game && game/build/game_cli --check DIR
```

* `--dump`: a psiv-dump checkout. Its `out/handoff/maps/*.json` (doors, edge exits, objects, chests, interaction areas, footer flags) and `out/handoff/shops.json` are read, and its decoders (`map_parse`, `map_chunks`, `lzvar`, `ps4_paths`) are imported.
* `--rom`: the USA ROM (SHA1 `bc7ff6d6…`). Default: the dump's own lookup (`PSIV_ROM`, then PSIV Recomp's `rom/psiv.bin`). The dump's `layouts/` JSON reads each layout byte pair as a nametable word and drops bit 15, and its maps' `tile_chunks` keep the first 32 bytes of each chunk stream, so the walk layer, the world maps, the encounter tables, the shop table and the item names are read from the ROM.
* `--disasm`: the community disassembly. `ps4.constants.asm` gives the `MapID_*`, `ItemID_*` and `MusicID_*` names. psiv-dump's `constants.json` reads `$10` as 10, so it is not used.
* `--core`: the converted battle data. Items and equipment take the id of the entry whose `name` matches the in-game name (case and punctuation ignored).
* `--scratch DIR`: also writes DIR, a copy of `--game-data` (default `game/data`) with the areas added to `areas`, their names in every text table, `start` set to the original's start, and `core_data` pointing at `--core` (or the copied directory's own). This is the directory the check runs on; neither source directory changes.

Output, besides one `<area>.json` per map:

| File | Holds |
| --- | --- |
| `meta/game_areas.json` | `areas` (for `game.json`, start area first) and `start`: `piata_academy`, marker `spawn_31_19`, facing north |
| `meta/area_names.json` | `area.<id>` display names for the text tables, from the map labels (`Piata Academy F1`) |
| `meta/extras.json` | per area what the area format has no place for: ROM offset, music, footer flags, NPC objects (cell, object, routine, dialogue id, facing), interaction areas (dialogue, events, battles) |
| `meta/report.json` | counts, skipped maps, and every dropped or approximated entry |

## Mapping

| Original | Area file |
| --- | --- |
| `MapID_PiataAcademy_F1` | id `piata_academy_f1` (snake_case of the label) |
| Walk layer (BG when the map's walk flag is set, else FG; the world maps' uncompressed bands at `$10BE02` and `$1175C4`) | `map`: one cell per 16 px. A cell's collision code is bit 14 of its four nametable words (`GetChunkAndCollision`). Codes 8, $A (sand), $B, $C (counters and other "shop" tiles) are `#`, 9 is `~`, every other code is `.` |
| Doors (`Map_Transition_Data_2`) | `exits` on the code-1 cells inside the trigger's `XYRangeJmpTbl` box |
| Edge exits (`Map_Transition_Data_1`, often half-planes) | `exits` on the floor cells of the trigger the party can walk to from a way in |
| Spawn of a door or edge exit | marker `spawn_<x>_<y>` in the destination |
| Map type | `kind`: Motavia, Dezolis and Rykros `field`; random battles on `dungeon`; else `town` |
| World map a map is reached from | `region` (`motavia` or `dezolis`) |
| Door of a world map into a town | the town's `arrival` |
| Treasure chests | `chests`: item (by `--core` name, else the snake_case `ItemID` name; ids $7D and up are items, below equipment), or money `item_id × 100`; flag `chest.<hex>` |
| Shop table at `$68394` (map, keeper position, type, index) | the counter in front of the keeper becomes floor and holds the `shops` entry (type 1 and 2, stock from `ShopInventories`) or the `rests` entry (type 0, `cost` = the price per party member at `$68112`) |
| Interaction areas of type 5 (market stalls) | `shops` on the counter the party faces |
| `Battle_EnemyFormationIndexes`, `Battle_FormationIndexes`, the Motavia and Dezolis group grids | `zones`: one zone over the map, or on the world maps one zone per rectangle of equal 64 px squares; `table` weights are the number of the group's 32 slots each formation fills; encounter ids `formation_<nnn>` (bank × 128 + slot), the battle converter's names |

Coordinates: the original keeps the leader's position 16 px above the feet, and collision, doors and spawns all go through that offset, so a position `(x, y)` in 16 px units is the cell `[x, y + 1]`.

## Lost or approximated

* Tile art, palettes, animations, priority and the decoration plane: out of scope. Only collision is kept.
* NPCs, signs, story interactions, `RunEvent` polls and map update scripts are events; they are listed in `extras.json` for the event conversion, not placed as hooks.
* Runtime layout changes (`MapDataManager`, map updates, story variants such as `mile_dead` or `reshel2`): the static layout is converted. A door whose trigger has no walkable cell in the static layout (a sliding door, a building that appears later) is opened: the floor of its box is the exit, else its solid cells become floor (120 exits). Variant maps no exit leads to keep their exits and are reported by the check.
* Spawning: the original lands the party on the door it came through. A spawn on an exit cell moves one step along the spawn facing (516 spawns), any other spawn off floor to the nearest free floor.
* Sand blocks walking (it is `#`); vehicles and their terrain are not converted.
* The encounter rate: 10 grace steps then 1 in 32 per step on foot (1 in 128 in a vehicle). Zones use `min_steps` 10, `max_steps` 72, a uniform draw with the same mean of 41 steps. Vehicle encounter groups are not converted.
* Dezolis's group grid covers rows 0 to 128 only; the rest of that map is wall.
* Inn prices are per party member in the original; `cost` is the price for one.
* Spaceship travel is an event in the original; each spaceport has an always open port on the ship's boarding cell (`[30, 19]`), landing at marker `ship`.
* Music ids are in `extras.json`; `music` needs ids from `presentation.audio`, which no converter writes yet.

## Counts

361 maps converted (213 towns, 145 dungeons, 3 fields); 56 pointer table slots are `ErrorTrap` and skipped. 3203 exit cells, 844 markers, 155 chests (138 items, 17 money), 50 shops, 18 inns, 2 ports, 849 encounter zones (664 Motavia, 40 Dezolis, 145 one per map). 12 entries dropped (`report.json`): three exits from `piata_academy_f1` (to Dezolis and The Edge, whose cells cannot be walked to, and to Rykros, whose spawn has no floor near it), a group `$FF` on the unused valley maze, and edge triggers none of whose floor cells can be reached.

## Validation

With the battle converter's `core` and `game` (`--core source-material/import/core --game-data source-material/import/game`), `game_cli --check` on the scratch directory loads everything and reports 83 problems, none of them a load error:

* 65 `area_not_reached`: areas the original reaches by events (spaceship landings, story warps, map variants), not exits. Rykros, Kuran, Zelan and the Air Castle (40 areas); the Strength, Courage and Anger towers, Silence Temple and Le Roof room (15); the Reshel 2 and 3 story variants (10).
* 6 `area_no_entrance`: `mile_dead`, `valley_maze_unused`, `monsen_cave`, `zelan_space`, `kuran_space`, `air_castle_space`, which only story code or warps lead to.
* 6 chests with key items and 3 shop stock entries (`pennant`, `wood_carvin`, `pengu_feed`) that the battle data does not have yet; they take the battle data's ids once it lists them by their in-game names.
* 3 chests no floor beside them can be reached in the static layout (`tonoe_basement_b2` 1 and 2, `hangar` 3); the way to them opens at run time.

Against the placeholder `game/data` and `core/data`, every encounter, item and price is unknown as well (about 12,500 problems), as expected.

Every area round-trips through `tools/maps/area_to_tiled.py` and `tiled_to_area.py --check` unchanged.
