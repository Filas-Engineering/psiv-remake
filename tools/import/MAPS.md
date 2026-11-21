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
| `meta/keepers.json` | (with `--scratch`) the 57 visible objects whose talk point stands beside them: area, object number, `object_at` (the object's own cell), the talk point's hook id and `hook_at`, the object type and routine, its facing, and `counter` (the shop or rest point next to the object, for the 34 keepers behind a counter), so the asset import draws them on their own cells until the engine has an actor home cell |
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
| Walk layer (BG when the map's walk flag is set, else FG; the world maps' uncompressed bands at `$10BE02` and `$1175C4`) | `map`: one cell per 16 px. A cell's collision code is bit 14 of its four nametable words (`GetChunkAndCollision`). 9 (water) is `~`; 8 is `#`; $A (sand) and $B (ice block) are `:` and `%` on Motavia, Dezolis and Rykros (below, "Vehicles") and `#` elsewhere, like $C (counters and other "shop" tiles); every other code is `.` |
| The world maps' chunk patches by flag (the band routines `loc_53CAE` jumps to through `loc_53CD4` and `loc_53CF4`: `GetMapLayoutChunkBG`, then bytes written around the chunk) | `changes`: per flag and tile, the cells whose class the patched chunk changes. Writes to the decoration plane (offsets of -$1000 and beyond) have no collision and are skipped |
| Doors (`Map_Transition_Data_2`) | `exits` on the code-1 cells inside the trigger's `XYRangeJmpTbl` box |
| Edge exits (`Map_Transition_Data_1`, often half-planes) | `exits` on the floor cells of the trigger the party can walk to from a way in |
| Spawn of a door or edge exit | marker `spawn_<x>_<y>` in the destination |
| Script warps: every `move.w #MapID_X, (Field_Map_Index)` in `ps4.asm` with constant `Map_Start_X_Pos` and `Map_Start_Y_Pos` near it (events, cutscenes, the map loader) | a marker `spawn_<x>_<y>` on the cell (x / 2, y / 2 + 1), or on the free neighbour `convert_events.py` looks at (below, above, right, left), so every converted `warp` finds one |
| The spaceship (`Cutscene_InsideSpaceship`): Mota and Dezo Spaceport, Le Roof Room (Rykros), Zelan, Kuran, the Air Castle | a port on each, on the boarding row its run-event watches (`RunEvent_EnterSpaceship`, `RunEvent_KuranEnterSpaceship`, `RunEvent_AirCstlEnterSpaceship`, `RunEvent_SilenceTmEnterSpaceship`) in the landing column, landing at marker `ship` on `loc_64B5A`'s cell. Its `flag` is the earliest flag of the destination menu (`loc_63EF2`) whose mask lists the place: `story.mota_spaceport` (the spaceport rises on Motavia with it), `story.dezo_spaceport` (Dezolis, Kuran), `story.alys_found` (Zelan), `story.air_castle_found`, `story.dark_force3_defeated` (Rykros) |
| Layouts a map data manager decompresses over the map's while a flag holds (`MapDataMan_GaruberkTowerPart2` and `Part6`: the eyeballs' walls) | `changes` by that flag on the layer the party walks on: every cell whose terrain differs (96 cells in Part2, 3,885 in Part6) |
| Map variants the loader swaps in: Reshel 1 as Reshel 3 after `DarkForce3Defeated`, else as Reshel 2 after `DarkForce2` (`AdjustReshelMap`); Mile as Mile Dead after `Reunion` (`AdjustMileMap`) | load hooks in the base map, in the loader's order, with `require_flag`, running `map.variant.<variant>`: a warp to the variant's marker on the cell the world map's door leads to |
| Objects (NPCs) with a message in the map's dialogue tree | interact hook `npc_<n>` on the object's cell, else on a counter cell beside it (collision $B, $C: talking across a counter) |
| Interaction areas that show a message, run an event, start a battle or set a flag | interact hook `spot_<n>` on a cell of the trigger's box, walls first (signs), with the area's flag as `block_flag` (story, temp or chest flag, named as `convert_events.py` names them) |
| Map type | `kind`: Motavia, Dezolis and Rykros `field`; random battles or an Escapipe exit in the header (`Dungeon_Teleport_Index`) `dungeon`; else `town` |
| World map a map is reached from | `region` (`motavia` or `dezolis`) |
| Door of a world map into a town | the town's `arrival` |
| Treasure chests | `chests`: item (by `--core` name, else the snake_case `ItemID` name; ids $7D and up are items, below equipment), or money `item_id × 100`; flag `chest.<hex>` |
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

The others only make a door appear (the Mota spaceport with `story.mota_spaceport`, the Machine Center with `story.machine_center`, Dezolis's spaceport with `story.dezo_spaceport`, The Edge with `story.reunion`) or go (Garuberk Tower and part of Gumbious's entrance with `story.dark_force2`), or redraw the decoration plane (Zio's fort with `story.zio_nurvus`). An exit cannot follow a flag, so the static door stays: the appearing doors are open from the start, the vanishing ones never close (`report.json` `approximated`).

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

Interaction areas are placed before objects, as `Interaction_DoChecks` tries the areas first: an area takes its cells walls first and an object's cell last, and an object whose cell an area took is left out (the area answers there in the original too). A hook goes on the first of its cells that is inside the map, free (no exit, marker or other solid thing), and beside floor the party reaches from the area's ways in. A floor cell is taken only if every exit, marker and solid thing reached before is still reached, from each way in on its own: a talk point is solid for good, so it must not cut one way in off from the rest. A talk point that comes and goes with a flag (`solid: "while_active"` with `require_flag` or `block_flag`, below) stands aside for the data check, so it takes its first free cell even in a corridor (Hahn's invisible blocks at the academy basement, `MapDataMan_PiataNearBasement`) and walls nothing off for the talk points after it. An object standing in a doorway may take the exit cells next to it that only it reached, as long as the rest of the door stays (5 objects, in `report.json` `approximated`). The party talks from floor it reaches, never from an exit cell, since stepping there leaves the area. An object none of whose cells passes (a door standing in its doorway, like the rusted door in Tonoe's storage room, a keeper behind a counter that holds the shop, an extra walled in) takes a wall next to it instead, the four beside it before the corners, and is talked to from the floor beside that wall. An object standing on an exit cell (Tyler's grave over the stairs to the hangar, the rusted door of Tonoe's storage room, the rock that seals Birth Valley from Zema) takes that cell instead, when the rest of its door stays reached and nothing else is cut off; the exit cell is left out (`report.json` `approximated`).

## Unlisted maps

Five maps are converted to `unlisted/` and left out of `game_areas.json` and `extras.json`; exits into them are dropped:

* `valley_maze_unused`: nothing in the original names it.
* `monsen_cave`: its only way in is two edge triggers inside Monsen's fenced yard, whose sign reads "Danger: Cracks in the Ground No Trespassing"; no map update or event opens the fence, and no warp names the cave.
* `zelan_space`, `kuran_space`, `air_castle_space`: the spaceship's flight backdrops (`loc_64B34`). Only the flight cutscene (`loc_64568`) shows them; the ports replace the flight.

## Lost or approximated

* Tile art, palettes, animations, priority and the decoration plane: out of scope. Only collision is kept.
* `RunEvent` polls and map update scripts are events; `convert_events.py` converts them, but nothing hooks a run-event trigger yet (its `hooks.json` lists the areas that poll each one). The spaceship's run-events are the ports.
* Objects as actors: in the `--scratch` build each visible object's talk point takes the id `obj.<area>.<n>` of a nameless actor (`game.json` `actors` and `nameless_actors`, which need no `speaker.<id>`), so a front end draws it on its cell and hides it while its flags do not hold: 667 actors. A talk point the placement puts beside its object (34 keepers on the counter in front of them, 23 objects at a wall or a free cell next to theirs) stays a plain `npc_<n>` talk point, so no actor is drawn off the object's cell; the asset manifest's `objects` entries can draw those objects on their own cells. Invisible blocks (`FieldObj_InvisibleBlock`, $74) stay plain talk points. The format has no place for an object's sprite, movement routine or starting facing (actors face south); those stay in `extras.json`.
* `extras.json` `collision_cells`: per area, the cells of collision codes 2 to 7 and $D to $F (floor in the area), which the run-event triggers that test the code under the leader read (the recovery spots, code 2).
* Objects a flag shows or hides: `MapDataManager` runs the map's routines at load (the `$FFFF`-ended list after the map's palette pointer and flag bytes; the dump keeps only the first), and the `MapDataMan_*` routines that clear field object slots (`Field_Obj_Secondary` + $40 per object, in the map's object order; `clr.w`, or `move.w d0` after `moveq #0, d0`, relative to `a0` or at an absolute address) give those objects' talk points a `require_flag` and a `block_flag` that show them exactly when the routine leaves them. The converter plays each routine for every setting of the flags it tests, so compound tests read right: the reunion's five companions at the Mota spaceport (`MapDataMan_MotaSpaceport`) stand there once `story.reunion` is set and until each one is picked, and the five who greet the party there only between the Elsydeon and the reunion. Alys at the academy, Hahn and his invisible blocks before the basement, Rune at Molcum, the petrified Zema and the Mile ranch are single tests. A routine with a branch on anything but a flag (positions, map ids) falls back to reading its single flag tests in order. The talk points also get `solid: "while_active"`. The objects a routine moves rather than clears (Zema's petrified pair) keep their place. They take their first free cell (above).
* Runtime layout changes in towns and dungeons (`MapDataManager`, map updates): the static layout is converted. The world maps' chunk patches are `changes` (above). A door whose trigger has no walkable cell in the static layout (a sliding door, a building that appears later, a door locked until a story point) is opened: the floor of its box is the exit, else its solid cells become floor (120 doors). Exits cannot depend on a flag, so these doors are open from the start. `extras.json` lists them per area as `opened_doors` (cells, destination, and the interaction areas on them: 118 of the 120 have one, the door-opening event of the tech dungeons or a "locked" message such as Zema's four houses).
* `AdjustGumbiousMap`'s way in: after `DarkForce2` the world map's patch shrinks the Gumbious door to its middle cells, so the door keeps its exits (no gate), and the entrance has a load hook (`map.redirect.gumbious_entrance`, `require_flag` `story.dark_force2`) that warps to B2 at the loader's start. The way back (B1 to Dezolis when entered from B2) and `AdjustZioFortNurvusMaps` (after `ZioNurvus`, Zio's fort leads from Motavia to Nurvus and back) are not modelled: a load hook cannot tell which way the party came in; the plain maps stay reachable through their exits.
* Spawning: the original lands the party on the door it came through. A spawn on an exit cell moves to the free floor next to it, across exit cells only, in the largest walkable region (the side the door leads into), then along the spawn facing (516 spawns). Any other spawn off floor moves along the spawn facing, then to the nearest free floor.
* Script warps whose cell has no free floor on or beside it: the crash landing's camera shot over Dezolis's mountains (`[16, 94]`, the cutscene then warps to the Raja temple) gets no marker, and the Gumbious exit to Dezolis (`[125, 70]`, map loader only) gets one two cells away.
* Vehicles: sand is soft ground and ice blocks are barriers; what each vehicle crosses is `game.json` data the events import writes (above). With `breaks_for_good: false` a broken ice block is whole again once the party leaves Dezolis; the original's comes back whenever its band is loaded again, which also happens 16 chunk rows away. The Ice Digger only crosses the half-ice chunks ($4E to $51) in the original; a barrier cell is broken whatever its chunk.
* The encounter rate: zones carry the rates the game runs at (`step_chance` 32, `vehicle_step_chance` 32, `safe_near_exits`; `RunRandomBattles` tests `tst.b (Vehicle_Index).w`, the high byte of a word, so its 1-in-128 branch for vehicles never runs, and 6,000 logged steps on foot and aboard each vehicle roll about 1 in 32), with `min_steps` 10 and `max_steps` 72 kept for the counter, and `grace_steps` 9: the timer at $FFFFECE4 is set to 10 on entering a map and rolls when it counts down to 0, so the first roll is on the 10th step. The original also sets the timer again as each battle starts (`loc_585C8`): `grace_after_battle`. Aboard a vehicle on a world map `Battle_SetupEnemyData` draws from formation group $D on Dezolis and on Motavia from 9 or $A by the battle background under the vehicle (grass, water) or 8 (sand); a vehicle has one table in the remake (`game.json` `vehicles` `encounters`), so the Land Rover takes group 8, the Hydrofoil $A and the Ice Digger $D (the Land Rover on grass draws from 8, not 9).
* Dezolis's group grid covers rows 0 to 128 only; the rest of that map is wall.
* Inn prices are per party member in the original; `cost` is the price for one.
* The air castle's port stays open after `Lashiec`, when the original's menu drops it; a port opens on one flag and never closes. Rykros's port opens with `DarkForce3Defeated`, so a party the story puts on Rykros earlier cannot leave by ship from there, which the original allows.
* Music ids are in `extras.json`; `music` needs ids from `presentation.audio`, which no converter writes yet.
* The hangar's chest-table entry for `ChestFlag_HangarOpen` (item 1 as filler, in a pocket of the mountains walled in on every side, never set or tested) is no chest and is dropped.
* A new game sets 11 chest flags (the table `loc_44414` copies to `Chest_Flags`), so those chests are open and empty from the start: the 10 that are in the maps (eight hold item 1, a Dagger, as filler; Kadary's storage room 100 meseta and the Weapon Plant a Repair-Kit) are dropped, the 11th is the hangar's.

## Counts

361 maps converted, 356 listed (210 towns, 143 dungeons, 3 fields) and 5 unlisted; 56 pointer table slots are `ErrorTrap` and skipped. 3,181 exit cells, 883 markers, 144 chests, 50 shops, 18 inns, 6 ports, 848 encounter zones. 1,323 hooks: 1,320 talk points and 3 variant load hooks. 3 changes by flag on Motavia (12 cells); 6 world-map doors that appear or go with a flag keep their static state. 151 talk points have no cell the check accepts (`report.json` `hooks_not_placed`):

* 127 interaction areas: 113 on doors that are opened here (the tech dungeons' door-opening events, the Bio-plant's door), where the door is an exit instead, and 14 on cells that are exits or walled in: the "locked" and "closed" notices on doors (Zema, Meese, the ruined Mile), books and cabinets behind counters, and four weapon events (Phonon, Burstroc, Posi Bolt, Hijammer) in boxes the static layout walls in. Placed before the objects, the Igglanova battle of the academy basement and two notices at Piata Academy now find a cell.
* 29 objects with no free cell or wall next to them: extras of a scene stacked on one cell (Tyler, Gryz's house), keepers whose walls are counters, shops or other talk points, objects on cells an interaction area takes (the Igglanova of the academy basement, whose battle is the area's).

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

* **Doors that open or close on a flag** (partly covered: exits take `require_flag` and `block_flag`, and the world maps' appearing and vanishing doors and the doors an object stood on now use them; the doors the tech dungeons' events open stay open from the start). `changes` hold while their flag is set, and an exit stands on floor in the map as written, so a door can be sealed by a flag but not kept shut until one. Either a change that holds until its flag is set (`"until": "story.mota_spaceport", "tile": "#"` over the exit cells), or `require_flag` and `block_flag` on an exit (gated off, the cell is plain floor), would let the 120 opened doors stay shut until the story opens them, with the original's "locked" interaction on them meanwhile, make the world maps' appearing doors (the Mota and Dezo spaceports, the Machine Center, The Edge) appear with their flags, and close Garuberk Tower and part of Gumbious's entrance after `story.dark_force2`.
* **Boarding from a script.** `vehicle give <vehicle> <map> <marker> aboard` (or a `board` command) would seat the party in a vehicle an event hands over, as `Vehicle_Index` does in the original; now the party stands on the vehicle's cell and has to step off to board it.
* **Ports that close.** A port `until` flag would close the air castle after `Lashiec`, as the ship's menu does.
