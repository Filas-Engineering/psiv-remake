# Art

`convert_assets.py` turns the Phantasy Star IV (USA) art into an asset directory for the MonoGame sample ([`docs/assets.md`](../../docs/assets.md)): `assets.json` and PNG sheets, read with `--assets`. `assets_enemies.py` (enemy battle figures) and `assets_people.py` (party, actors, townspeople, portraits, vehicles) are the decoders it imports; each also writes preview sheets on its own.

Python 3.10 or later, standard library only. The output stays in `source-material/import/assets/`, which git ignores: it is drawn from the ROM and is never committed.

## Run

```bash
python3 -I tools/import/convert_assets.py \
	--dump ~/opencode/psiv-dump --disasm PATH/ps4disasm --rom ROM \
	[--data source-material/import/game_full] [--areas source-material/import/areas] [-o source-material/import/assets] \
	[--jobs N] [--only maps,people,figures,backdrops,ui]
cd bindings
dotnet run --project monogame/Psiv.Sample -- --data ../source-material/import/game_full --check-assets --assets ../source-material/import/assets
dotnet run --project monogame/Psiv.Sample -- --data ../source-material/import/game_full --assets ../source-material/import/assets
```

* `--dump`: a psiv-dump checkout. Its map decoders (`map_parse`, `map_chunks`, `map_render`, `map_vram`, `layout_export`, `lzvar`) are imported; its `nemesis.py` and `enigma.py` are not (below).
* `--disasm`: the community disassembly. Binary includes are found in the ROM by their content, so the retranslation's patched copy works too; `ps4.asm` gives the backdrop tables and the window art label.
* `--data`: the game data the manifest is for (ids of areas, characters, actors, enemies, encounters). `--areas`: `convert_maps.py`'s output, for `meta/extras.json` (each area's map id).
* `--only`: rebuilds those sections and keeps the rest of the existing `assets.json`. A full run takes about 30 s on 8 cores.

Besides `assets.json` and the sheets it names, the run writes `report.json` (anything left out, per-enemy notes), `maps/AREA.png` and `maps/AREA_above.png` (below, [Changes the manifest needs](#changes-the-manifest-needs)) and `original/figures/` (the battle figures at the ROM's resolution).

## Coverage

| Manifest section | Source | State |
| --- | --- | --- |
| `tilesets` (356, one per area) | The area's map drawn from the ROM with its own palette | Real tiles and palette per map, but placed by the sample's hash, not as the map places them |
| `characters` (33: 11 party, 22 actors) | Field sprite art and mappings | Real; walk cycle per facing, 16x32 |
| `portraits` (33) | Dialogue portrait art | Real, 48x48, field palette |
| `figures`, party (11 seen from behind, the same frames for the side layout) | Battle plane maps and art | Real idle, cast, close-range attack, slasher and gun frames; resampled (below) |
| `figures`, enemies (153) | Enemy graphics table, piece animations, palette table | Real, with the idle animation and palette cycling; resampled (below) |
| `vehicles` (3) | Vehicle field art | Real, per facing |
| `backdrops` (29 pictures; 3 kinds, 152 areas, 27 boss encounters) | `BattleBGArtPtrs` | Real |
| `ui.frame`, `ui.panel_frames` | `Window_Draw`'s border tiles | Real |
| `sprites.shadow` | None: the original casts no shadows | Transparent |
| `field_enemies`, `effects`, `status_icons`, `ui.cursor`, bars, fonts, `sprites` other than the shadow, `audio` | | Generated placeholders |

The original has no visible field enemies (every battle is random), no status icons, no HP bars and no shadows, so those placeholders stand for nothing the original shows.

## How each section is built

### Field maps and tilesets

Each area's map (its id from `extras.json`) is drawn whole: Plane B, then Plane A, each 32 px chunk from the map's chunk table, tiles from its Kosinski pattern regions and Nemesis uploads, palette lines 0, 1 and 3 from the map and line 2 from the shared `$296300` (`loc_53F14`), the colors through the Mega Drive DAC ladder (0, 52, 87, 116, 144, 172, 206, 255). Motavia and Dezolis read their walk layer from the uncompressed 128x128 chunk bands at `$10BE02` and `$1175C4`, as `convert_maps.py` does. Cells are 16 px, so `maps/AREA.png` lines up with the area's grid cell for cell. Tiles with the priority bit go to `maps/AREA_above.png` too.

The tileset of an area takes, from that picture:

* `floor`: the few 16 px blocks that cover most of the floor cells (up to 4, at least 60 % of them), each repeated by its share so the hash picks it as often as the map shows it; `decor`: the next blocks, `decor_one_in` from their share. Buildings, furniture and paths are single blocks that only make sense in their place, so they are left out.
* `wall_face` (a wall with open ground below) and `wall_top`: the four most common blocks of each, the alt rates from their shares. `water`: the four most common water blocks (the original's water is still, apart from tile animation, below).
* `door`: the block on the area's doorways (exits inside the map to another town or dungeon map); `stall` and `bed`: the block on the shop and inn counters.
* `chest_closed` and `chest_open`: the chest sprites (`LoadTreasureChests`: Nemesis art `$2975AE`, or `$2976FA` in the plants, mappings `loc_51462` and `loc_5146A`, palette line 0 of the map). The open chest is 16x24; its bottom 16 rows fill the cell.
* `sign`: the map's most common townsperson (below) at half size, standing in the cell. The sample draws `sign` on every talk point that is not an actor, which on the converted maps is mostly the original's townspeople.
* `rune` and the four exit arrows: a clear picture (the original marks none of them). `edge` and `bank` are clear.

### People, portraits and vehicles (`assets_people.py`)

* Party field sprites: `Art_<Name>Field` (uncompressed, 9 frames of 2x4 tiles from `$290000`), `CharSpriteMappingsPtrs` (`$47E44`, four facings), palette line 2 (`$296300`). East is the west art flipped, as in the game.
* Actors: the map object that speaks with the actor's portrait (or the event that spawns it), its routine's mappings and palette from `FieldObjectsJmpTbl` (`$4AA6C`), its art from the map's sprite uploads. Bed, counter and appearance animations (alys_wounded, dying_boy, missing_student, hunters_guild_receptionist, gyuna, gumbious_bishop, esper_chief, pana, lashiec, re_faze, xe_a_thoul, d_elm_lars) have no walk frames in the original; their walk repeats the first frame. gyuna, dying_boy and missing_student are identified from event dialogue in their map and are the least certain.
* Townspeople: the 39 arts walking NPC routines use (`loc_4A504` adults, `loc_4A514` children), each with its most common map palette; `npc_kind_for_object` gives the kind of 513 map objects (by position in `map_parse.parse_map(...).objects`).
* Portraits: `DialoguePortraitArtPtrs` (`$6A4B0`), 6x6 tiles at VRAM `$55C`, palette line 2 of the field (`$296300`; the title's `Pal_TitleCharPortraits` is not the dialogue's).
* Party battle figures: `CharBattleLongRangePLCOffs` PLCs (`$8274` Chaz to `$835C` Seth), uncompressed art and Enigma maps, palette line 3 `$76A4`. `idle`, `cast` (also `item`, as `Character_DoItem` does), `attack` from the close-range battle objects (`AttackMappings_<Name>`), Alys's and Kyra's slasher throw, Demi's and Wren's gun. The original has no defend pose (idle), no fallen pose (`Character_Dead` blinks the figure out) and a white flash when hurt; those are what `defend`, `defeat` and `hurt` play. The close-range attack frames are drawn above the target in the original; here they stand above the figure.
* Vehicles: Nemesis art at `$296320`, `$296A54`, `$2971A4`, mappings after the party's, palettes `$29754E`, `$29756E`, `$29758E`. The Land Rover and Ice Digger have an idle and a moving frame per facing, the Hydrofoil one.

### Enemy figures (`assets_enemies.py`)

* The enemy graphics table at `$27F3AE` (20 bytes per enemy: action art, frame bank, base art, Enigma map, size), the piece list `EnemySpriteMappingsOffs` (`$10FCE`) and the palette table `$27FFA2` (11 colors per enemy after `$EEE`, `$000`; colors 14 and 15 the battle's `$600`, `$CC4`).
* Enemies are Plane A pictures; the "enemy sprites" are tile animations that copy frame bank tiles over pieces of the figure, and some enemies cycle palette colors (`EnemyInit_*`). Both are merged into one idle loop at 60 ticks a second. ZoranBult, Dark Force 1 and 2 and Profound Darkness 1 and 2 never line up again; their loop is cut at 60 s or 64 frames.
* Special cases from the code: Dark Force 2's table row is black (it uses the palette its reveal fades to), Profound Darkness 2 and 3 use a raw 40x15 map and their transformation palettes, Zio's body uses the party's palette line, Profound Darkness 1 gets its Plane B lower body under it. Carnivorous Tree is the small figure the loader draws before the battle background takes over; Dimension Worm and Outer Beast start as the closed rift.
* Attack animations (battle objects with their own art and sprites), hit flashes and boss fade-ins are not extracted.

### Battle backdrops

`Battle_SetupBackground`: the row of `BattleBGArtPtrs` (Nemesis art at tile 0, Enigma map into Plane B, 13 colors into palette line 0 from color 1) chosen by `Battle_BackgroundIndexes` (by map; every area of a map gets it), `EventBattleBGIndexes` (by event battle, the `boss_NN` encounters) and, on Motavia, `Mota_Battle_BG_Index` (the ground under the party; the desert is used for the whole map). The screen shows the plane's first 40 columns, 320x192. The kinds fall back to the Motavian desert (`field`), the academy basement (`town`) and the Tonoe basement (`dungeon`). Dezolis's row 4 turns into row 5 after `EventFlag_DarkForce2`; only row 4 is used.

### Window frame

`Window_Draw`: corner tile `$6E9`, top `$6EA`, side `$6F3`, fill `$680` (the Window Tiles art loaded at `$680`), the right and bottom the same tiles flipped, palette line 2 (`$296300`): a dark blue window with a grey border, a 24x24 nine-slice with an 8 px border drawn at 3x.

### Decoders

psiv-dump's `nemesis.py` fails on blocks whose longest code is under 6 bits (it never sees the inline escape; 15 enemy blocks), and its `enigma.py` reads the inline flag bits in the wrong order (maps that use both flips come out scrambled). `assets_enemies.py` has fixed copies of both, which the other sections use.

## Battle figure scale

The sample draws a figure's file pixel at its slot size / 16 screen pixels (`Art.Stand`): 9x for members seen from behind, 11x for up to three enemies. The original's 320 px screen fills the 1280 px window at 4x, so the figures in `figures/` are reduced to draw at about 4x (members by 4/9, enemies by 4/11), each output pixel taking the color covering most of its area so no blended colors appear. They keep their sizes relative to each other, but the smallest enemies lose detail. `original/figures/` holds the same sheets at the ROM's resolution, with the same frame numbering, for when the manifest can give a scale.

## Changes the manifest needs

Each item says what the original has that the manifest cannot express and the smallest change that would carry it. The converter already writes the files for the first three.

1. **Whole-map pictures (the field).** The tileset model picks a block per cell from a hash, so buildings, paths and furniture cannot appear where the map has them; this is the largest difference left. Add `"maps": [{"area": ID, "image": "maps/ID.png", "above": "maps/ID_above.png"}]`: the image drawn under everything at 16 px per cell (3x, its top left on cell 0, 0), in place of the tileset's floor, wall, water, edge, bank and wall shadow drawing; `above` drawn over the people (the tiles with the priority bit). The objects (chests, doors) keep drawing on top. Every area's pair is already in `maps/`.
2. **A figure scale.** `"scale": N` on a `figures` entry (screen pixels per file pixel in the 1280x720 frame, default the slot size / 16), so `original/figures/` can be used unreduced; the converter would write 4.
3. **Townspeople on talk points.** The original's 1,250 townspeople have sprites, facings and walk routines; the sample draws one `sign` per tileset for all of them. Either a per-hook picture in the tileset entry (`"talk_points": {"npc_3": {"character": "npc_man_red_coat", "facing": "west"}}`, the character sheets the converter already builds for 39 kinds) or actors for map objects in the data. `assets_people.npc_kind_for_object` gives each object's kind.
4. **Objects of any size.** A tileset object always fills its cell; the open chest is 16x24 and is cropped. Objects could stand on the cell's bottom middle like characters.
5. **Tile and palette animation in maps.** The original animates some map tiles (water, machinery, lava) by DMA and cycles map palettes; neither is in the tileset model nor in item 1. A list of animated tile regions per area (`frames`, `ms`) would carry them.
6. **No wall shadows, foam or edge bands.** The tileset can make `edge` and `bank` clear, but the sample still darkens the floor below and right of walls and draws foam on water edges. A `"shadows": false` / `"foam": false` per tileset (or item 1, which replaces that drawing).
7. **Backdrops by terrain.** On Motavia the backdrop follows the ground under the party (desert, beach, grass, sea: `Mota_Battle_BG_Index`). A backdrop keyed by encounter zone (`"zone": ID`) would carry it; the converter writes the desert for the whole map.
8. **The vehicle battle cockpit.** In a vehicle battle the original shows a cockpit dashboard across the bottom of the screen (`loc_740E`, a 320x104 Plane A picture per vehicle), not a vehicle seen from behind. A `vehicle_overlay` picture per vehicle drawn over the stage would carry it; `assets_people.vehicles()` returns it as `back`.
9. **Enemy attack animations and battle effects.** Enemy attacks and techniques are battle objects with their own art and sprite layouts; extracting them needs an interpreter of those objects. Until then `effects` stay generated.
10. **The font.** `ui.fonts` takes TrueType or OpenType files only. A bitmap font entry (an image of glyph cells and the characters they hold) would let the original's 8x8 window font (`ArtNem_Font`) and dialogue font be used.
11. **Party extra field poses and portraits by expression.** The original has a few extra field poses (Dorin's chair, Holt petrified) and a second Xe-A-Thoul portrait; they need `poses` entries tied to the script animations that play them.

## Validation

`--check-assets` on the output against `game_full`: `OK: no problems.` (356 tilesets, 33 characters, 33 portraits, 175 figures, 3 vehicles, 182 backdrops, 1 sprite, the UI skin). The window run on `game_full` shows the real sprites, portraits, window frame, enemies and backdrops; the field shows each map's own ground and wall tiles in the hash layout, which item 1 replaces. No screenshots of the original exist under `~/ps4-sega` to compare with; `maps/` and the backdrop pictures are the reference for what the original shows.
