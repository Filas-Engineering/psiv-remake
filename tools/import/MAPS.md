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
| `meta/keepers.json` | (with `--scratch`) the 56 visible objects that are no actor: area, object number, `object_at` (the object's own cell), the talk point's hook id and `hook_at` (`null` for the 34 keepers reached only across their own counter, which get no hook), the object type and routine, its facing, and `counter` (the shop or rest point next to the object), so the asset import draws them on their own cells until the engine has an actor home cell |
| `import_maps/maps.ev` | the map variants' events (`map.variant.<area>`); `game.json` lists it as `events/import_maps/maps.ev` |
| `meta/extras.json` | per listed area what the area format has no place for: ROM offset, music, footer flags, objects (cell, object, routine, dialogue id, facing), interaction areas (dialogue, events, battles), `opened_doors` (below) and `counter_cells` (the collision $C cells, below, "Talking") |
| `meta/report.json` | counts, skipped and unlisted maps, and every dropped or approximated entry, every hook not placed, every warp marker `convert_events.py` will not find, and `talk_reach` (below, "Talking") |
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
| Walk layer (BG when the map's walk flag is set, else FG; the world maps' uncompressed bands at `$10BE02` and `$1175C4`) | `map`: one cell per 16 px. A cell's collision code is bit 14 of its four nametable words (`GetChunkAndCollision`). 9 (water) is `~`; 8 is `#`; $A (sand) and $B (ice block) are `:` and `%` on Motavia, Dezolis and Rykros (below, "Vehicles") and `#` elsewhere, like $C (counters and other "shop" tiles); every other code is `.` |
| The world maps' chunk patches by flag (the band routines `loc_53CAE` jumps to through `loc_53CD4` and `loc_53CF4`: `GetMapLayoutChunkBG`, then bytes written around the chunk) | `changes`: per flag and tile, the cells whose class the patched chunk changes. Writes to the decoration plane (offsets of -$1000 and beyond) have no collision and are skipped |
| Doors (`Map_Transition_Data_2`) | `exits` on the code-1 cells inside the trigger's `XYRangeJmpTbl` box |
| Edge exits (`Map_Transition_Data_1`, often half-planes) | `exits` on the floor cells of the trigger the party can walk to from a way in |
| Spawn of a door or edge exit | marker `spawn_<x>_<y>` in the destination |
| Script warps: every `move.w #MapID_X, (Field_Map_Index)` in `ps4.asm` with constant `Map_Start_X_Pos` and `Map_Start_Y_Pos` near it (events, cutscenes, the map loader) | a marker `spawn_<x>_<y>` on the cell (x / 2, y / 2 + 1), or on the free neighbour `convert_events.py` looks at (below, above, right, left), so every converted `warp` finds one |
| The spaceship (`Cutscene_InsideSpaceship`): Mota and Dezo Spaceport, Le Roof Room (Rykros), Zelan, Kuran, the Air Castle | a port on each, on the boarding row its run-event watches (`RunEvent_EnterSpaceship`, `RunEvent_KuranEnterSpaceship`, `RunEvent_AirCstlEnterSpaceship`, `RunEvent_SilenceTmEnterSpaceship`) in the landing column, landing at marker `ship` on `loc_64B5A`'s cell. Its `flag` is the earliest flag of the destination menu (`loc_63EF2`) whose mask lists the place: `story.mota_spaceport` (the spaceport rises on Motavia with it), `story.dezo_spaceport` (Dezolis, Kuran), `story.alys_found` (Zelan), `story.air_castle_found`, `story.dark_force3_defeated` (Rykros) |
| Layouts a map data manager decompresses over the map's while a flag holds (`MapDataMan_GaruberkTowerPart2` and `Part6`: the eyeballs' walls) | `changes` by that flag on the layer the party walks on: every cell whose terrain differs (96 cells in Part2, 3,885 in Part6) |
| Map variants the loader swaps in: Reshel 1 as Reshel 3 after `DarkForce3Defeated`, else as Reshel 2 after `DarkForce2` (`AdjustReshelMap`); Mile as Mile Dead after `Reunion` (`AdjustMileMap`) | load hooks in the base map, in the loader's order, with `require_flag`, running `map.variant.<variant>`: a warp to the variant's marker on the cell the world map's door leads to |
| Objects (NPCs) with a message in the map's dialogue tree | interact hook `npc_<n>` on the object's cell, else on the other cell it stands between, else on a counter (collision $C) in front of it; a copy `npc_<n>_<k>` on each other cell the original talks to it at (below, "Talking") |
| Interaction areas that show a message, run an event, start a battle or set a flag | interact hook `spot_<n>` on a cell of the trigger's box, walls first (signs), with the area's flag as `block_flag` (story, temp or chest flag, named as `convert_events.py` names them); a copy `spot_<n>_<k>` on each other wall cell of the box the party can face |
| Map type | `kind`: Motavia, Dezolis and Rykros `field`; random battles or an Escapipe exit in the header (`Dungeon_Teleport_Index`) `dungeon`; else `town` |
| World map a map is reached from | `region` (`motavia` or `dezolis`) |
| Door of a world map into a town | the town's `arrival` |
| Treasure chests | `chests`: item (by `--core` name, else the snake_case `ItemID` name; ids $7D and up are items, below equipment), or money `item_id × 100`; flag `chest.<hex>`; `kind` `box` for a white chest (one in plants, the record's first byte), else `chest`, the word the chest window says (0.22) |
| Shop table at `$68394` (map, keeper position, type, index) | the counter in front of the keeper becomes floor and holds the `shops` entry (type 1 and 2, stock from `ShopInventories`) or the `rests` entry (type 0, `cost` = the price per party member at `$68112`) |
| Interaction areas of type 5 (market stalls) | `shops` on the counter the party faces |
| `Battle_EnemyFormationIndexes`, `Battle_FormationIndexes`, the Motavia and Dezolis group grids | `zones`: one zone over the map, or on the world maps one zone per rectangle of equal 64 px squares; `table` weights are the number of the group's 32 slots each formation fills; encounter ids `formation_<nnn>` (bank × 128 + slot), the battle converter's names |

Coordinates: the original keeps the leader's position 16 px above the feet, and collision, doors and spawns all go through that offset, so a position `(x, y)` in 16 px units is the cell `[x, y + 1]`.

### The world maps' story patches

When a band of a world map's walk layer is copied in, its routine patches chunks by story flag. Three change collision, and are `changes`:

| Flag | Cells | Change |
| --- | --- | --- |
| `story.rika_joined` | Motavia `[84..85, 66..67]` | Water to floor: the bridge across the strait north of Zema. It is the only way on foot from the Piata side to Aiedo, and through the Passageway to Kadary, Zio's Fort and the Mota spaceport |
| `story.bio_plant_escape` | Motavia `[98..99, 81]` | Floor to wall: two map-change cells above Zema's door, outside every door's trigger, become wall |
| `story.reunion` | Motavia, six cells around The Edge's door | Wall to floor |

The others only make a door appear (the Mota spaceport with `story.mota_spaceport`, the Machine Center with `story.machine_center`, Dezolis's spaceport with `story.dezo_spaceport`, The Edge with `story.reunion`) or go (Garuberk Tower and part of Gumbious's entrance with `story.dark_force2`), or redraw the decoration plane (Zio's fort with `story.zio_nurvus`). The door cells take `require_flag` (appearing) or `block_flag` (going) with `closed_tile` `normal`, so a shut door is drawn as the floor the patch leaves; Gumbious's entrance stays open whole: after `story.dark_force2` the original's door shrinks to its middle cells and its outer ring turns to plain floor, which a closed exit cannot be (closing the ring walled the crater off), so the ring keeps its exits and the entrance's load hook sends the party to B2, where the middle cells lead. A shut world door blocks walking, where the original's floor there is walked over.

This was why the converted Motavia cut Kadary, Zio's Fort, the Mota spaceport and Aiedo off from the Piata side: the static layout has the strait as water, and the bridge is a patch. Sand ($A) does block walking in the original (`TileCollNormalPtrs`); the Land Rover is needed later, for Monsen, the Plate System, Termi and Ladea Tower.

### Vehicles

`FieldObj_DoTileCollision` reads `TileCollNormalPtrs` on foot; `loc_45C46` picks the vehicle's table by `Vehicle_Index`:

| Code | On foot | Land Rover | Hydrofoil | Ice Digger | Area tile |
| --- | --- | --- | --- | --- | --- |
| 0, 1 | passes | passes | passes | passes | `.` |
| 2 to 7, $D to $F | passes | blocked | blocked | blocked | `.` (none on the world maps) |
| 8 | blocked | blocked | blocked | blocked | `#` |
| 9 (water) | blocked | blocked | passes | blocked | `~` |
| $A (sand) | blocked | passes | passes | passes | `:` |
| $B (ice block) | blocked | blocked | blocked | breaks it | `%` |

The Ice Digger enters an ice block through `TileColl_IceBlock`, and standing on a whole block (chunk $4C) turns it to floor (chunk $4D, `MapTransTile_IceBlock`) in RAM only, so the block is back when its band is loaded again. Motavia has water and sand, Dezolis ice blocks and no water.

On foot the converted world maps then split like the original's: on Motavia the Piata side (with Aiedo once the bridge is down), the Kadary side, Monsen and the Plate System, Termi and Ladea Tower, Torinco, Uzo, Vahal Fort, the island cave, and Tonoe (reached through the valley maze); the Land Rover joins the first four; the Hydrofoil joins all but Tonoe. Dezolis is seven parts on foot and one with the Ice Digger.

`game.json`'s `vehicles` come from `convert_events.py` (`VEHICLE_TERRAIN`), which still writes the Land Rover and the Ice Digger as `floor` and the Hydrofoil as `water` only. The tables above are, in the area format:

```json
{"id": "land_rover", "crosses": ["floor", "soft"]},
{"id": "hydrofoil", "crosses": ["floor", "water", "soft"]},
{"id": "ice_digger", "crosses": ["floor", "soft"], "breaks": ["barrier"], "breaks_for_good": false}
```

A vehicle is an item in the original (`ItemID_LandRover` $96, `ItemID_IceDigger` $97, `ItemID_HydroFoil` $98), used from the item menu on its world: `call_item` would name it, once the battle import lists the three as key items.

Interaction areas are placed before objects, as `Interaction_DoChecks` tries the areas first: an area takes its cells walls first and an object's cell last, and an object whose cell an area took is left out (the area answers there in the original too). A hook goes on the first of its cells that is inside the map, free (no exit, marker or other solid thing), and beside floor the party reaches from the area's ways in. A floor cell is taken only if every exit, marker and solid thing reached before is still reached, from each way in on its own: a talk point is solid for good, so it must not cut one way in off from the rest. A talk point that comes and goes with a flag (`solid: "while_active"` with `require_flag` or `block_flag`, below) stands aside for the data check, so it takes its first free cell even in a corridor (Hahn's invisible blocks at the academy basement, `MapDataMan_PiataNearBasement`) and walls nothing off for the talk points after it. An object standing in a doorway may take the exit cells next to it that only it reached, as long as the rest of the door stays (5 objects, in `report.json` `approximated`). The party talks from floor it reaches, never from an exit cell, since stepping there leaves the area. An object none of whose cells passes (a door standing in its doorway, like the rusted door in Tonoe's storage room, an extra walled in) takes a wall next to it instead, the four beside it before the corners, and is talked to from the floor beside that wall. An object standing on an exit cell (Tyler's grave over the stairs to the hangar, the rusted door of Tonoe's storage room, the rock that seals Birth Valley from Zema) takes that cell instead, when the rest of its door stays reached and nothing else is cut off; the exit cell is left out (`report.json` `approximated`).

Examined blocks (`Interaction_ChkTiles`, between the interaction areas and the objects in `Interaction_DoChecks`): the table at `TILE_TABLE` in the cartridge lists, per `Map_General_Var`, block ids with a message address. `convert_text.py` writes the table and the messages into `keymap.json` `tile_messages` (text keys `tile.<address>.<k>`), `convert_events.py` an event `tile.<address>` for each, and a map with listed blocks gets one hook `tile_<block>` per block, with `cells` on its non-floor cells (a walkable cell stays out, since a talk point is solid). These hooks are placed after the interaction areas and before the objects.

## Doors that open

`shut_doors` closes 119 of the 120 opened doors (`report.json` `doors`):

* 7 story doors (`STORY_DOORS`, from the map data managers that draw them open): Zema's four locked doors until `story.igglanova_zema` (`MapDataMan_ChkZemaNormal`), the Bio-plant's door while `temp.bio_plant_door` (`MapDataMan_BioPlantDoor`; `Event_BioPlantDoorOpening` sets it), Meese's closed shop until `story.dark_force2` (its notice says so) and the Elsydeon cave's door from `story.elsydeon_cave` until `story.elsydeon` (`MapDataMan_InnerSanctuaryB1Chars`).
* 112 sliding doors (`Event_ElevatorDoorOpening`, `Event_GaruberkTwDoorOpening1` and `2`): they open in the loaded layout when the party talks to them, until the map loads again. Talking runs `map.door.<area>.<n>` (the interaction area's event, then `import.door.<area>.<k>`); each area's load hook `doors_shut` clears its doors' flags. With `AREA_RESET_FLAGS` on they are `game.json` `flags` entries with `reset` `area` instead (R146), written by `build_all.py` from `game_areas.json` `reset_flags`; it stays off while the sample's `GameData` reads every flag entry as a name and stops on the objects.
* Lift doors (`RunEvent_RidingElevator` in a map's run-event list; 92 exits): the exit lands on the door it rides to (`Event_RidingElevator` loads the map with the party on that door, drawn open), its `arrival_step` `south` walks the leader a cell down (dest_y = curr_y_pos + $10) and then the members onto it (`Event_OverlapCharacters`), its `arrival_event` `map.elevator_arrival` plays the door shutting (`SFXID_ElevatorOpen`) and its `sound` is the ride's (`SFXID_RidingElevator`). The landing door's talk point is solid only while the door is shut (`solid` `while_active` with the door's flag as `block_flag`), so the marker may stand on it. `RIDING_ELEVATOR = False` lands beside the door, as before.
* The exits stay on the door's cells, closed (`closed_tile` `normal`) until the door's flags hold, and the door's talk point stands on the same cells (one hook per cell), answering while the exit is shut; once open the exit takes the cell (R145). 118 doors have their talk point on the door; the Elsydeon cave's has none.
* Piata Academy F1's door to The Edge, walled in on every side and opened by nothing, stays as it was.

`PSIV_IMPORT_OPEN_DOORS=1` leaves every door open from the start, as before: the chapter scripts walk through the Bio-plant's and the tech dungeons' doors without talking to them, and Zema's inn before the cure (the original keeps it locked).

Piata's gate guards (`FieldObj_NPCType6`, `loc_49C18`: until `EventFlag_PrincipalConfession` they step in front of the leader) are talk points `guard_<x>_<y>` on the gate's row between them (over the arrival from the field, a cell solid only until the flag, 0.23), each answering as the nearer guard and standing aside once the flag is set; the town no longer sends the party to Motavia and back (`run.reenter_piata` stays as it was).

Conveyor belts (`RunEvent_VahFortConveyorBelt`, `RunEvent_WpnPlntConveyorBelt`): each range box of the run-event starts a belt event (`Event_ConveyorBeltDown`, `Up`, `Right`, `Left`) that carries the party while the chunk under the leader is a belt chunk of that axis ($A8 to $AB, $AC to $AF); each box's belt is a `conveyors` entry over the connected belt cells (Vahal Fort F2: 6, Weapon Plant F3: 6), at the walk's pace (133 ms, a whole number for the sample). A terminal's flag turns a belt the other way in the original; that needs a second conveyor on the same cells, which the sample cannot load yet, so with `REVERSIBLE_BELTS` off such a belt stops while its flag holds.

The four skills the party finds (Phonon, Hijammer, Burstroc, Posibolt: interaction areas with a chest flag over a chest holding a Dagger) answer on the chest's cell: the chest is dropped (`report.json` `chests_under_events`), since the interaction area answers first and its event plays the chest's sound and sets its flag.

## Talking

The original (`Interaction_DoChecks`) tries, in order: the interaction areas (`Interaction_ChkMapAreas`: the point 16 px ahead of the leader inside an area's box), then, when the cell ahead is a counter (collision $C, `TileColl_Shop`), the object 32 px ahead (`Interaction_ChkObjsSpecial`; if `loc_65D12` finds that object's position in the shop table, the shop or inn opens, else its message shows), then the object within 8 px of the point 16 px ahead (`Interaction_ChkObjects`). Objects block the leader only on an exact position match (`FieldObj_DoObjCollision`), and 456 of the 1,509 objects stand 8 px off the grid, between two cells (or four). So the original talks to an object from its own cell's sides, from both cells it stands between, and across a counter in front of it; to an interaction area from any cell of its box. Collision $B is a plain wall on foot in towns, not a counter. In the emulator (`tools/import/capture`, from the `principal` and `shop_counter` checkpoints) Chaz talks to the principal from the cell in front of his desk, and gets Alys's "nothing here" beside the Piata item shop's counter.

The session talks to the faced cell only (the sample's real-time input also tries the leader's other neighbours), and does not cross a counter yet. So `place_hooks` gives each talk point its first cell as before (the object's own cell, then the other cell it stands between, then a counter in front of it, then a wall next to it) and then puts a copy of the hook (same event and flags, id `<hook>_<k>`) on each other cell the original talks at, when the party can stand facing it there: the counter in front of an object behind it (the principal's desk, Piata's and Mile's counters, the Hunters' Guild), the other cell an object stands between, and the other wall cells of an interaction area's box (shelves, signs, machines). A copy on floor (the other cell of an object between two) is taken only if it cuts nothing off, like a first cell; an interaction area's floor cells stay walkable. Copies are plain talk points, never actors, and no event moves or hides an object's actor (one `obj.*` reference in all the scripts), so a copy never answers for an object that is gone. A keeper the original reaches only across its own shop's counter gets no hook: there the counter opens the shop (34 keepers; before, each had a talk point on the wall beside the counter, where the original says "nothing here"); `keepers.json` still lists them, with `hook` `null`.

`report.json` `talk_reach` compares the two: per talk point, the original's ways (faced cell, leader's cell) from floor the party reaches, and which the hooks serve, with `copies`, `missed` (the cells left out and why), `off_reach` (a first cell the original does not talk at), `unreached_in_original` and `keepers`. The run of this round:

| | Objects | Interaction areas |
| --- | --- | --- |
| Talk points placed | 772 | 512 |
| Original ways | 2,607 (31 across a counter) | 1,476 |
| Served by the first cell | 2,212 | 674 |
| Served by copies | 53 | 707 |
| Fully served | 666 | 451 |
| Partly served | 102 | 61 |
| First cell off the original's reach | 33 | 0 |
| Not reached in the original from reached floor | 4 | 0 |

551 copies: 10 across a counter, 22 on an object's other cell, 519 on interaction areas' walls. Before them an object's talk point stood on a counter only when its own cell had no floor beside it, so the 10 counters now holding copies had no hook (the principal was talked to only from beside or behind his desk, the Hunters' Guild's keeper only from behind the bar), an object's other cell and an area's other walls never answered, and the 34 keepers had a talk point on the wall beside their counter. What stays partly served, in cells left out: held by another talk point (68 for objects, 65 for areas: a crowd, a sign over an object, which the original also answers first), floor an object stands half on that would cut a way off (82 cells of 49 objects), a shop or inn (13: the original opens it there too), an exit (3), a marker (3), a port (1), an area's floor (5). The 33 first cells off reach are the walls next to objects whose own cells are taken or would wall a way off (doors in doorways, extras in corridors); the 4 unreached (Chaz's house's objects 1 and 2, Culver's house's object 3, Krup's object 7) have no cell the original talks at beside floor the party reaches here, and keep the wall placement.

`extras.json` `counter_cells` lists the $C cells per area. The area format has no mark for a counter, so they stay there. Once the session crosses a counter (below, "Change requests"), the copies on counters keep working (the faced cell answers first) and can be dropped.

Checked: `game_cli --check` on `game_full` with these hooks (2,166 in all) reports no problems; the sample's `--check-assets` reports the same problems as before; a headless and a window run of the sample (`--dev`, real-time input, `dev warp`) talk to the principal from in front of his desk (before: "There is nothing there.") and from beside it, open the Piata item shop and inn at their counters, answer nothing beside the item shop's counter (before: the keeper's message), and talk to the Aiedo pub's bartender and the Hunters' Guild's keeper across their bars (the guild's before: nothing).

## Unlisted maps

Four maps are converted to `unlisted/` and left out of `game_areas.json` and `extras.json`; exits into them are dropped:

* `valley_maze_unused`: nothing in the original names it.
* `zelan_space`, `kuran_space`, `air_castle_space`: the spaceship's flight backdrops (`loc_64B34`). Only the flight cutscene (`loc_64568`) shows them; the ports replace the flight.

`monsen_cave` was unlisted too, as if nothing opened Monsen's fenced yard, whose two edge triggers lead in. `MapDataMan_MonsenSign` does: once Tallas' mother has asked for help (`EventFlag_TallasMother`) and until the Fract Ooze is beaten, it writes chunk 1 over the danger sign in the fence (`GetMapLayoutOffset` at chunk $15, $12). `layout_writes` reads such chunk writes and their flag tests; for the routines in `LAYOUT_WRITES` they become changes by flag (the chunk's tiles from the flag the write needs, the map's own again from each flag that stops it), the exit pass counts the opened cells as floor, and an interaction area whose box is all opened cells (the sign's) stands aside from the write's flag. The cave is listed, and its run triggers (`RunEvent_InsideMonsenCave`, `RunEvent_SavingTallas`, which starts `Event_TallasRescued` after the battle) are polled there (EVENTS.md).

## Lost or approximated

* Tile art, palettes, animations, priority and the decoration plane: out of scope. Only collision is kept.
* `RunEvent` polls and map update scripts are events; `convert_events.py` converts them, but nothing hooks a run-event trigger yet (its `hooks.json` lists the areas that poll each one). The spaceship's run-events are the ports.
* Objects as actors: in the `--scratch` build each visible object's talk point takes the id `obj.<area>.<n>` of a nameless actor (`game.json` `actors` and `nameless_actors`, which need no `speaker.<id>`), so a front end draws it on its cell and hides it while its flags do not hold: 667 actors. A talk point the placement puts beside its object (a counter in front of it, a wall or a free cell next to its own: 22 objects) stays a plain `npc_<n>` talk point, and so does every copy (`npc_<n>_<k>`, below), so no actor is drawn off the object's cell; the asset manifest's `objects` entries can draw those objects on their own cells. Invisible blocks (`FieldObj_InvisibleBlock`, $74) stay plain talk points. The format has no place for an object's sprite, movement routine or starting facing (actors face south); those stay in `extras.json`.
* `extras.json` `collision_cells`: per area, the cells of collision codes 2 to 7 and $D to $F (floor in the area), which the run-event triggers that test the code under the leader read (the recovery spots, code 2).
* Objects a flag shows or hides: `MapDataManager` runs the map's routines at load (the `$FFFF`-ended list after the map's palette pointer and flag bytes; the dump keeps only the first), and the `MapDataMan_*` routines that clear field object slots (`Field_Obj_Secondary` + $40 per object, in the map's object order; `clr.w`, or `move.w d0` after `moveq #0, d0`, relative to `a0` or at an absolute address) give those objects' talk points a `require_flag` and a `block_flag` that show them exactly when the routine leaves them. Routines that clear through `a4` and never use `a0` (`lea (Field_Obj_Secondary).w, a4` / `clr.w (a4)`: Wren at Zelan, Raja, Juza, the Ladea barrier, Meese's kid before the Hydrofoil, Jut's townspeople by the second Dark Force) are read the same way, and a loop may count in any data register (`MapDataMan_AirCastleXeAThoul` clears six objects with `dbf d7`): the three Xe-A-Thoul illusions and their invisible blocks in the Air Castle's hall and in F1 Part10 wall the doors to F1 Part9 and the inner castle until `story.xe_a_thoul`, as the original's barrier does; F1 Part9 is reached before them from the castle's other wing. The converter plays each routine for every setting of the flags it tests, so compound tests read right: the reunion's five companions at the Mota spaceport (`MapDataMan_MotaSpaceport`) stand there once `story.reunion` is set and until each one is picked, and the five who greet the party there only between the Elsydeon and the reunion. Alys at the academy, Hahn and his invisible blocks before the basement, Rune at Molcum, the petrified Zema and the Mile ranch are single tests. A routine with a branch on anything but a flag (positions, map ids) falls back to reading its single flag tests in order. The talk points also get `solid: "while_active"`. The objects a routine moves rather than clears (Zema's petrified pair) keep their place. They take their first free cell (above).
* Runtime layout changes in towns and dungeons (`MapDataManager`, map updates): the static layout is converted. The world maps' chunk patches are `changes` (above). A door whose trigger has no walkable cell in the static layout (a sliding door, a building that appears later, a door locked until a story point) is opened: the floor of its box is the exit, else its solid cells become floor (120 doors, `extras.json` `opened_doors`), and then shut again until what opens it (below, "Doors that open").
* `AdjustGumbiousMap`'s way in: after `DarkForce2` the world map's patch shrinks the Gumbious door to its middle cells, so the door keeps its exits (no gate), and the entrance has a load hook (`map.redirect.gumbious_entrance`, `require_flag` `story.dark_force2`) that warps to B2 at the loader's start. The way back (B1 to Dezolis when entered from B2) and `AdjustZioFortNurvusMaps` (after `ZioNurvus`, Zio's fort leads from Motavia to Nurvus and back) are not modelled: a load hook cannot tell which way the party came in; the plain maps stay reachable through their exits.
* Spawning: the original lands the party on the door it came through, and so do 400 arrivals here (`report.json` `spawn_on_door`): the engine's arrival does not fire the exit it lands on, and the data check walks out from such a way in (R150). The rest move as before (116): a spawn on a shut door's cell (its talk point stands there) or on an exit cell that is no floor moves to the free floor next to it, across exit cells only, in the largest walkable region (the side the door leads into), then along the spawn facing; any other spawn off floor moves along the spawn facing, then to the nearest free floor. `PSIV_IMPORT_SPAWN_OFF_DOOR=1` moves all of them off, as before. Each exit's `followers` comes from its record's `Map_Start_Char_Align` (byte 9: 4 below the leader `down`, 8 `up`, $C `left`, $10 `right`; 0 on the leader is `game.json`'s `followers_arrive` `stacked`): 436 `down`, 8 `up`, 4 `right` (R185); other entries stand the members on the leader (`followers_arrive_other`). A talk point is never placed where the party could only stand on an exit cell to use it. The original's door check (`MapTransTile_MapChange`) fires only when the leader steps onto a map-change cell from a cell that is not one (`Saved_Tile_Collision_Standing` 1 skips it), so the party walks off a 2x2 stairs block across its other cells: `game.json` `exit_fires` `from_floor` (R161) does the same, and the edge exits (`Map_Transition_Data_1`, `MapTransTile_Normal`, which fire on any step) carry `fires` `always` (2,270 exit cells). Every arrival keeps the original's cell.
* Script warps whose cell has no free floor on or beside it: the crash landing's camera shot over Dezolis's mountains (`[16, 94]`, the cutscene then warps to the Raja temple) gets no marker, and the Gumbious exit to Dezolis (`[125, 70]`, map loader only) gets one two cells away.
* Vehicles: sand is soft ground and ice blocks are barriers; what each vehicle crosses is `game.json` data the events import writes (above). With `breaks_for_good: false` a broken ice block is whole again once the party leaves Dezolis; the original's comes back whenever its band is loaded again, which also happens 16 chunk rows away. The Ice Digger only crosses the half-ice chunks ($4E to $51) in the original; a barrier cell is broken whatever its chunk.
* The encounter rate: zones carry the rates measured on the cartridge (`verify/encounters.py`: `step_chance` 37 on foot, `vehicle_step_chance` 33), no step count at which a battle must come, `safe_near_exits`, `grace_steps` 9 and `grace_after_battle`.
* Counters: every collision $C cell is the counter tile `=`, so interaction passes over it to the cell behind; a talk point's other faced cells are its hook's `cells` (541, from the 551 copies; 10 are covered by the counter rule). Keepers behind their counters are homed actors on their own cells (not solid) that their shop or inn names as `keeper`; shops and inns carry `voice`, inns `per_member`.
* Arrival names and the town register: `FieldRoutine_PlaceName`'s table names 58 maps, each on arrival from the maps it pairs it with: `arrive_notice` `[{"from": [...], "notice": true}, {"notice": false}]` (a flight backdrop as its previous map stands for every port's area), `false` on the other maps, and `game.json` `arrive_notice` `always` so a script's warp is named by the same pairs (R162). A town's pairs with a town index (byte 5 under $80, `TownFlags_Set`) are its `arrival_from`, so it joins the Telepipe and Ryuka list only on those arrivals (21 towns; the towns with an `arrival` and no pair register on every entry). The new game's Town_Flags put the first town (Piata) on the list before the party enters it: `game_areas.json` `start_towns`, which `build_all.py` writes as `game.json` `start_towns` (R190).
* Returns to a town: the Telepipe and Ryuka (`ProcessTownTeleportData`) land on the world map beside the chosen town, facing south with the members on the leader, the town counting as the map the party came from. Each world's table (`MotaTeleportPlaces`, `DezoTeleportPlaces`, `RykrosTeleportPlaces`: a name byte, $00, the town's map, x and y in 8 px units) gives each town's `return` `{"area", "at", "facing"}` on its world map, the cell under the leader's feet (R192): 21 towns. The Telepipe, the Ryuka, the Escapipe's table and the spaceship's landings all set `Map_Start_Char_Align` 0 (the members on the leader), `game.json` `followers_arrive_other` `stacked`, so no `return.followers`, port `followers` or `arrival_followers` is written (R195). `TOWN_RETURNS = False` keeps the landing at the arrival marker.
* The Escapipe: each dungeon area's `dungeon_exit` is its header's place in `DungeonTeleportPlaces`, on the floor beside the door; a dungeon whose header names none keeps the index `FieldRoutine_PlaceName` set at its way in (its own table entry, else that of the headerless dungeon maps it is reached through: the Valley Maze's parts and the Passageway, whose Kadary side the original sends to place 8). 130 areas.
* Arrival names and the town and Escapipe registers: `FieldRoutine_PlaceName`'s table has 62 (map, previous map) pairs over 58 converted maps; it shows the name for 120 frames, registers a town for the Telepipe and Ryuka (`TownFlags_Set`) and sets the Escapipe index only on those arrivals. `arrive_notice: walked` names those maps on every walked arrival: 44 of them are also entered from their houses, floors or the other side, where the original shows nothing (request 70). The engine names no area from a script, so hooks cannot stand in. A town is a Telepipe destination once visited in the remake, also after a script's warp.
* Walking townspeople: an object whose type `motion.json` (`--motion`, the field motion decode) gives a random walk is a `game.json` actor with a home and `wander`: its box in steps from the placed cell, `speed_percent` from the frames a step takes (32 against the leader's 8: 25), `pause_ms` from the pause's frames (0 to 63: 0 to 1,051 ms; 0 to 127; none), `stand_percent` 50 (half the draws stand, R126) and `axis` `x` for the ducks' east-west walk; 316 walkers (types the decode lacks keep the disassembly's box and the old pauses), talked to on the cell they stand on now (their talk point's `talk_at` `actor`, R186), turning to the leader (`turns`) unless their message holds $F3; a walk into one starts nothing, as in the original. The looping courses (NPC types 5, 17, 35, 36, Rocky) are `patrol`s of `walk`/`count` steps at their step speed (R127), 4 of them; a course whose decoded round does not come back to its start (the Aiedo supermarket shopper) stays still. 25 whose talk point has flags stay still. `PSIV_IMPORT_STILL_TOWNSPEOPLE=1` leaves them all still.
* Garuberk Tower's streamed tiles stop while either of two temporary flags holds (`MapUpdate_GaruberkTowerPart4`); the loaders of parts 4 and 5 clear their flag and set it when the leader arrives inside fixed bounds (`MapDataMan_GaruberkTowerPart4`, `Part5`: the Moon Slasher's room, the second eyeball's door). A script knows no position, so each part has a load hook that clears the flag and step hooks on the cells beside the arrival there (`STREAM_STOPS`; `report.json` `stream_stops`) that set it on the first step; the motion import's `unless_flag` list reads them.
* Regions: the areas reached only by ship are grouped by their links, each group a region named by its field map or its port's area (`rykros`, `zelan`, `kuran`, `air_castle`), so every area has a region and a town's interior offers its town for a return (R188).
* Static objects that are actors turn to the leader as their talk starts (`turns`) only when the message starts with dialogue (`Interaction_ProcessDialogueTree` runs a `$F6` event, or a message that opens with `$F3` (`keep_facing`), before it turns the object). `convert_text.py` gives each message `turns` (`always`, `never` or `by_flag`, over the messages its leading flag tests lead to) and `own_turn`. A `by_flag` message sets no `turns`; its `npc.*` event faces the actor toward a character (the leader) inside the flag branches that start with dialogue.
* Moving platforms (`Event_VahFortMovingPlatform1` and `2`, `Event_WpnPlntMovingPlatform1` to `4`, from `motion.json`): `platforms` entries (R129), `triggered`, along the platform's column from its rest at the flag's clear state to its ride's end, 133 ms a cell (2 px a frame) and a 1,000 ms pause (60 frames); the docks and the shaft between are `~`, which no foot crosses. The original keeps each platform at the end its temporary flag says; here a platform is at `from` on entering the area.
* Field poison: the 172 maps whose header sets `Field_Poison_Flag` have `field_poison`, and every map `field_paralysis` (R163): the original wears paralysis off by steps on every map and costs poisoned members HP only on these; `rules.json`'s numbers are the battle import's.
* Dezolis's group grid covers rows 0 to 128 only; the rest of that map is wall.
* Inn prices are per party member in the original (`Win_ShopMessage` multiplies `loc_68112`'s price by `Win_Char_Num`, the party's size: 10 meseta for Chaz and Alys at Piata's 5); a rest point's `cost` is one price for the party, so it holds the price for one member (INTEGRATION.md, "What cannot be reproduced yet", 60).
* Area names (`area_names.json`): the original shows none. Where the remake does, a map shows the place it belongs to (`place_name`): its label without the floor, part, wing and numbered-room words (Air Castle F1 Part11 is Air Castle, Esp Mansion North East Room is Esp Mansion, Reshel2 Weapon Shop is Reshel Weapon Shop), spelled as the original's place names (`PlaceNames`) where those differ (Zio's Fort, Bio-Plant, Silence Temple, Spaceport for both spaceports, Mile for the ruined Mile).
* Keepers: `extras.json` `keepers` gives each shop and rest point the keeper lines `Win_ShopMessage` picks (the text import's `ui.inn`, `ui.inn.alt`, `ui.shop`, `ui.shop.alt` or `ui.shop.special` keys, TEXT.md) and the store word or own welcome of a shop.
* The air castle's port stays open after `Lashiec`, when the original's menu drops it; a port opens on one flag and never closes. Rykros's port opens with `DarkForce3Defeated`, so a party the story puts on Rykros earlier cannot leave by ship from there, which the original allows.
* Music ids are in `extras.json`; `music` needs ids from `presentation.audio`, which no converter writes yet. Kadary's church and the hangar play In the Cave: both map headers name `MusicID_InTheCave` (in the US disassembly and the retranslation's) and `AdjustMusicIDs` changes neither.
* The hangar's chest-table entry for `ChestFlag_HangarOpen` (item 1 as filler, in a pocket of the mountains walled in on every side, never set or tested) is no chest and is dropped.
* A new game sets 11 chest flags (the table `loc_44414` copies to `Chest_Flags`), so those chests are open and empty from the start: the 10 that are in the maps (eight hold item 1, a Dagger, as filler; Kadary's storage room 100 meseta and the Weapon Plant a Repair-Kit) are dropped, the 11th is the hangar's.

## Counts

361 maps converted, 356 listed (210 towns, 143 dungeons, 3 fields) and 5 unlisted; 56 pointer table slots are `ErrorTrap` and skipped. 3,182 exit cells, 883 markers, 140 chests, 50 shops, 18 inns, 6 ports, 848 encounter zones, 12 conveyors. 3 changes by flag on Motavia (12 cells); the 6 world-map doors that appear, go or shrink with a flag follow it. 28 talk points have no cell the check accepts (`report.json` `hooks_not_placed`; 151 before the doors closed):

* 5 interaction areas: the ruined Mile's three notices and Meese's item shop's two (behind its counter). The four skills' events and Kuran's are placed now.
* 23 objects with no free cell or wall next to them: extras of a scene stacked on one cell (Tyler, Gryz's house), keepers whose walls are counters, shops or other talk points (their shop opens across the counter), objects on cells an interaction area takes. `cells`, `across` and `actor_at` do not help them: each needs a cell of its own beside floor the party reaches.

117 objects and interaction areas have nothing to say or do and get no hook.

## Validation

`game/build/game_cli --check source-material/import/game_full` after `build_all.py --merge-only` reports 12 problems, none from the maps: core's rebase added the message key `equip.wrong_position`, which the battle import's `core/text_en.json` lacks, and that stops the load before the scripts compile, so the script warps into the map variants (Mile Dead, Reshel 2 and 3 and their houses) are not counted and those 11 areas read as unreached. With `core/data`'s missing keys added to a scratch copy, the check then asks for the game's 11 new text keys (`game.barrier_broken`, `game.fell`, `game.vehicle_called` and the rest), which the base the battle import's `game` gives `build_all.py` lacks; with `game/data`'s added too it reports `OK: no problems.` Both are for the battle import or `build_all.py`.

With the converted areas, `convert_events.py` turns 43 of its 44 warps into real ones (the one left is the crash landing's camera shot, above).

Every listed area, hooks included, round-trips through `tools/maps/area_to_tiled.py` and `tiled_to_area.py --check` unchanged.

## Playthrough

`tools/import/zio_fort.txt` continues `opening.txt` (run the two as one script, as its header says). On the scratch copy above, with seed 2, it runs in 30 minutes of play time: over the bridge to Aiedo (inn, gear), through the Passageway to Kadary (inn), into the Mota spaceport (its port closed), through Zio's Fort to Juza, Juza beaten, Demi and the first Zio battle, Alys wounded at Krup, the Machine Center's door and its Control Key, the Land Rover, and the Land Rover over the sand to Ladea Tower. Before the bridge's flag the strait stops a walk; once `story.rika_joined` is set the same walk crosses it.

It needs, besides the two text patches:

* `dev level` to 20 before Juza (1,523 HP), who beats the party at level 8 at the remake's damage scale (`INTEGRATION.md`, core change 1).
* The first Zio battle (`cut.demi_rescue`, `battle boss_04`) with an empty `lose` section: the original goes on to Alys wounded after it, the import ends at the game-over screen. Zio's Black Wave is an instant death the party is immune to and Zio takes no damage, so the battle runs past `playBattle`'s 60 rounds (the one failed command, exit 3) before the party falls.
* `evt.getting_land_rover` to go on past its first message: both branches after it test a condition scripts cannot (`move.b (a1)+, d0` and `cmp.w (a0), d0`), so it returns before the Land Rover.
* The `vehicles` above; with the events import's, the Land Rover crosses floor only and stops at the sand.

`vehicle give` puts the Land Rover on the party's own cell, so the script steps off and boards it; the original seats the party in it.

## Change requests for core and game

* **Talking across a counter.** The original's rule (`Interaction_ChkObjsSpecial`): when the faced cell is a counter and holds no talk point, the session tries the cell behind it in the same direction (an interact hook, shop, rest point, chest or port there), and a hook found there runs as if faced. That needs a counter mark in the area format: a map character for a counter (a wall on foot that passes interaction through, for example `=`), or an area field `"counters": [[x, y], ...]`. The data check would then count a talk point as reached from floor two cells away across a counter. With it, the counter copies (10) and the shops on counters could stand on the keeper's own cell, and the 34 keepers would be actors with their shops on their cells. Until then the converter keeps the copies; `extras.json` `counter_cells` is the mark.
* **An object between two cells.** A hook (or an actor's talk point) covering two cells, for example `"at": [[x, y], [x + 1, y]]` or `"size": [2, 1]`, would replace the 22 copies on objects' other cells and serve the 82 cells the placement cannot take, and let the sample draw the object over both.

* **A closed exit walked over as floor.** The world maps' doors before they appear, and the cells Gumbious's entrance stops being a door on, are floor in the original; a closed exit blocks.
* **Sample: belts.** Two conveyors on one cell and a fractional `step_ms` (R149 in the engine) still stop the sample's `GameData` load, so `REVERSIBLE_BELTS` stays off.
* **Boarding from a script.** `vehicle give <vehicle> <map> <marker> aboard` (or a `board` command) would seat the party in a vehicle an event hands over, as `Vehicle_Index` does in the original; now the party stands on the vehicle's cell and has to step off to board it.
* **Ports that close.** A port `until` flag would close the air castle after `Lashiec`, as the ship's menu does.
