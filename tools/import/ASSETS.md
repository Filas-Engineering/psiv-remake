# Art

`convert_assets.py` turns the Phantasy Star IV (USA) art into an asset directory for the MonoGame sample ([`docs/assets.md`](../../docs/assets.md)): `assets.json` and PNG sheets, read with `--assets`. `assets_enemies.py` (enemy battle figures) and `assets_people.py` (party, actors, map objects, portraits, vehicles) are the decoders it imports; each also writes preview sheets on its own.

Python 3.10 or later, standard library only. The output stays in `source-material/import/assets/`, which git ignores: it is drawn from the ROM and is never committed.

## Run

```bash
python3 -I tools/import/convert_assets.py \
	--dump ~/opencode/psiv-dump --disasm PATH/ps4disasm --rom ROM \
	[--data source-material/import/game_full] [--areas source-material/import/areas] [--ui source-material/import/ui] \
	[-o source-material/import/assets] [--jobs N] [--only maps,people,figures,backdrops,ui]
cd bindings
dotnet run --project monogame/Psiv.Sample -- --data ../source-material/import/game_full --check-assets --assets ../source-material/import/assets_full
```

* `--dump`: a psiv-dump checkout. Its map decoders (`map_parse`, `map_chunks`, `map_render`, `map_vram`, `layout_export`, `lzvar`) are imported; its `nemesis.py` and `enigma.py` are not (below).
* `--disasm`: the community disassembly, lory90's layout or the retranslation's (binary includes are found in the ROM by their content). `ps4.asm` gives the backdrop tables, the window art label and the world maps' band patches; `ps4.constants.asm` the flag names.
* `--data`: the game data the manifest is for (areas, characters, actors, enemies, encounters). `--areas`: `convert_maps.py`'s output, for `meta/extras.json` (each area's map id). `--ui`: `extract_ui.py`'s output, for the fonts' addresses and charsets.
* The layout files that place the sample's windows as the original's come from `convert_ui.py`, run after this ([UI.md](UI.md), "Layouts for the sample").
* `--only`: rebuilds those sections and keeps the rest of the existing `assets.json`. A full run takes about 30 s on 8 cores. Write a full run to a new directory and swap it in, so `build_all.py` never merges a half-written one.

`build_all.py` merges this directory with the audio import's into `assets_full/`, which the sample takes. Besides `assets.json` and the files it names, the run writes `report.json` (anything left out, per-enemy notes).

## Coverage

| Manifest section | Source | State |
| --- | --- | --- |
| `maps` (356 areas, 335 with an above layer, 3 flag pictures) | The area's map drawn whole from the ROM | Real, cell for cell; Motavia's three story changes as `motavia@FLAG.png` |
| `field` | | No wall shadows, foam or step-trigger marks, as the original |
| `objects`: chests (144 on 32 sheets) | `LoadTreasureChests` | Real closed and open chest, 16x24 open chest whole |
| `objects`: animated tiles (236 cells, 7 areas) | `TileAnimJmpTbl`, `loc_5175E` | Real: the flames of Kadary and Jut churches and Gumbious, frame for frame |
| `characters` (33: 11 party, 22 actors) | Field sprite art and mappings | Real; walk cycle per facing |
| `characters`, object actors (`obj.AREA.N`) | Each map object's art, routine mappings and map palette | Real (738 map objects with a picture, 105 sheets), party members on the party's sheets, the 52 elevators drawn as nothing (below) |
| `portraits` (33) | Dialogue portrait art | Real, 48x48, field palette |
| `figures`, party (11, back and side) | Battle plane maps and art | Real, at the ROM's resolution, natural size |
| `figures`, enemies (153) | Enemy graphics table, piece animations, palette table | Real, idle animation and palette cycling, natural size |
| `figures`, vehicles (3) | | Clear: the original shows the cockpit instead |
| `battle_figures` | | `reference_height` 224 (3x), no shadows |
| `vehicles` (3) | Vehicle field art | Real, per facing |
| `vehicle_overlays` (3) | `loc_740E` cockpits | Real |
| `backdrops` (184: 3 kinds, 2 terrains, 152 areas, 27 bosses) | `BattleBGArtPtrs` | Real, cut to the stage's shape at 3x |
| `ui.frame`, `ui.panel_frames`, `ui.cursor` | `Window_Draw` tiles, `FieldObj_RedCursor` | Real |
| `ui/` pictures for `convert_ui.py`'s layouts | Battle window frame, option slot, can-equip mark, panel divider, title background, battle command icons, panel marks and command cursor | Real |
| `ui.bar_track`, `ui.bar_fill` | | Clear: the original shows numbers only |
| `bitmap_fonts` (dialogue, menu, battle numbers) | `Art_DialogueFont`, `ArtNem_Font` | Real; 11 menu and 1 dialogue glyphs the original lacks drawn in its style |
| `sprites` | | Shadow and bubble clear (the original has neither); pointer the scroll arrow |
| `field_enemies`, `effects`, `status_icons` | | Generated (the original has no field enemies; effects need an interpreter, below) |

## How each section is built

### Field maps

Each area's map (its id from `extras.json`) is drawn whole: Plane B, then Plane A, each 32 px chunk from the map's chunk table, tiles from its Kosinski pattern regions and Nemesis uploads, palette lines 0, 1 and 3 from the map and line 2 from the shared `$296300` (`loc_53F14`), the colors through the Mega Drive DAC ladder (0, 52, 87, 116, 144, 172, 206, 255). Motavia and Dezolis read their walk layer from the uncompressed 128x128 chunk bands at `$10BE02` and `$1175C4`, as `convert_maps.py` does. Cells are 16 px, so `maps/AREA.png` lines up with the area's grid. Tiles with the priority bit also go to `maps/AREA_above.png`, which the sample draws over the people (treetops, roofs).

* Flag pictures: for each flag of an area's `changes`, the world map's band routine patches (`convert_maps.world_patches`) are written into the walk layer and the map drawn again as `maps/AREA@FLAG.png`.
* Tile animations: a map's list (`anim_id` into `TileAnimJmpTbl`) copies frames of RAM art (the map's Kosinski list `loc_51A5C`, or its `$FFFE` Nemesis uploads) over VRAM tiles every 7 or 9 ticks (`loc_45430`). The map is drawn once per frame; every cell that changes becomes an `at` object running that cell's frames. Zema's waterfall tiles are not in its static layout (a map update draws them), so it has none.
* Tilesets stay as the fallback for cells a change without a picture or a broken barrier turns: one picture per kind of cell, so nothing is picked at random. Doors, counters and beds are left clear (the picture has them); chests keep a 16x16 fallback.

### Objects and object actors

The map import stands each visible map object on its talk point as the nameless actor `obj.AREA.N` (object N of the map). `assets_people.map_object_sprites` draws each one as the game does: the art its sprite upload list puts at the object's VRAM tile, the mappings of its routine (`FieldObjectsJmpTbl` inits), palette line 3 of the map (line 2 for party art). The pieces start at the left edge of the object's cell (x 0) and end at its bottom (y 32, the position being 16 px above the feet cell), as the party's do: each frame is widened around x 8 and y 32 is its ground row (`foot` when pieces hang lower), so the sample stands every person on its talk cell. Walkers get their walk cycle; other objects stand on their first frame. Actors rest facing south and nothing turns a nameless one, so the sheet's south shows the facing the map places the object with. Party members standing in towns (`FieldObj_NPCHahn`, `FieldObj_RajaSpaceportWaiting`) use the party's sheet. `FieldObj_NPCType27`/`28` and the Aiedo supermarket's shoppers (`loc_490B8`, `loc_49128`) point `art_ptr` at RAM and animate in DMA mode (`loc_44C5E`): each frame's tiles come from the RAM art the map's upload list decodes there (its `$FFFE` Nemesis entries, `NemDecomp_ToRAM`), a piece's tile being a tile of that art. The 52 elevators have no art in the uploads and are drawn as nothing.

### People, portraits and vehicles (`assets_people.py`)

* Party field sprites: `Art_<Name>Field` (uncompressed, 9 frames of 2x4 tiles), `CharSpriteMappingsPtrs` (`$47E44`, four facings), palette line 2 (`$296300`). East is the west art flipped, as in the game.
* Actors: the map object that speaks with the actor's portrait (or the event that spawns it). Bed, counter and appearance animations (alys_wounded, dying_boy, missing_student, hunters_guild_receptionist, gyuna, gumbious_bishop, esper_chief, pana, lashiec, re_faze, xe_a_thoul, d_elm_lars) have no walk frames in the original.
* Portraits: `DialoguePortraitArtPtrs` (`$6A4B0`), 6x6 tiles at VRAM `$55C`, palette line 2 of the field.
* Party battle figures: `CharBattleLongRangePLCOffs` PLCs, uncompressed art and Enigma maps, palette line 3 `$76A4`. `idle`, `cast` (also `item`), `attack` from the close-range battle objects, Alys's and Kyra's slasher throw, Demi's and Wren's gun. The original has no defend or fallen pose (idle) and a white flash when hurt.
* Vehicles: Nemesis art at `$296320`, `$296A54`, `$2971A4`, palettes `$29754E`, `$29756E`, `$29758E`. The cockpit (`loc_740E`, a 320-wide plane A picture from row 120) stands on the bottom of a 427x193 overlay (the 1280x580 stage at 3x); its outer 8 columns repeat to the stage's edges.

### Enemy figures (`assets_enemies.py`)

* The enemy graphics table at `$27F3AE`, the piece list `EnemySpriteMappingsOffs` (`$10FCE`) and the palette table `$27FFA2`. Tile animations and palette cycling are merged into one idle loop at 60 ticks a second; ZoranBult, Dark Force 1 and 2 and Profound Darkness 1 and 2 are cut at 60 s or 64 frames.
* Special cases from the code: Dark Force 2's palette from its reveal, Profound Darkness 2 and 3 from raw 40x15 maps, Zio's body on the party's palette line, Profound Darkness 1 with its Plane B lower body. Carnivorous Tree is the small loader figure; Dimension Worm and Outer Beast start as the closed rift.
* Sheets are at the ROM's resolution, drawn at their natural size (`battle_figures.reference_height` 224: 3x in the 720-line frame).

### Battle backdrops

`Battle_SetupBackground`: the row of `BattleBGArtPtrs` chosen by `Battle_BackgroundIndexes` (by map), `EventBattleBGIndexes` (the `boss_NN` encounters) and, on Motavia, `GetMotaBattleBGIndex` (the chunk under the leader). Each picture is cut to 427x160, the front stage's 1280x480 at 3x: the outdoor rows show more of their 64-column plane, the indoor ones repeat their 40 columns, and the flat ground under row 160 is left out (the sample draws the ground's lower part again below the stage). On Motavia the sea is under every water cell and the desert under the sand (`terrain` entries; only Motavia has sand and only a vehicle stands on water); its plain ground is desert, grass or beach by chunk (50, 30 and 20 %), which no key can say, so the desert stands. Dezolis's row 4 turns into row 5 after `EventFlag_DarkForce2`; only row 4 is used.

### Window frame, cursor and fonts

* `Window_Draw`: corner tile `$6E9`, top `$6EA`, side `$6F3`, fill `$680`, palette line 2: a 24x24 nine-slice with an 8 px border drawn at 3x, untinted. The cursor is window tile `$6E8` (the red box), the pointer the scroll arrow (`$7F6`, `$7F7`).
* Dialogue font: `Art_DialogueFont`, 1 bit a pixel, 8x16, glyph n for text byte n (`script/charset.asm`), monospaced at 8, drawn at 3x (48 pixels a line, as the original's 224-line screen).
* Menu font: `ArtNem_Font`, 8x8, text byte n is window tile `$680 + n` (the font at `$681`, the slash `$677` in the window tiles), monospaced at 8 as the original. `%()*+;>[\]_` and the dialogue's `\` are not in the original's fonts and are drawn in their style. HP and TP numbers use the font's bold digits (text bytes `$25`-`$2E`), money and experience the charset's thin ones (`$1B`-`$24`): `fonts/menu_numbers.png` is the menu font with the bold digits, the battle numbers' font, which `convert_ui.py`'s layouts switch to for HP and TP (at size 30, 3x with its scale of 0.8). Both fonts draw at 3x for text of size 20 (scales 1.2 and 2.4), the size every text of `convert_ui.py`'s layouts uses; the sample's own 16-pixel text snaps to 2x, battle numbers to 3x and 4x.
* For `convert_ui.py`'s layouts: `ui/frame_battle.png` (the frame on the battle's palette line 3, `loc_76A4`), `ui/slot.png` and `ui/slot_battle.png` (the empty option slot `$6E7` with its paper), `ui/mark.png` (`$6E6` flipped, the can-equip and comparison arrow), `ui/divider_battle.png` (the party panel's divider, `$6F4` and `$6F5`, in the middle of a 24x24 nine-slice) `ui/battle_NAME.png` (loc_771C's 16x16 icons on the battle's palette line 3, art `loc_27D860` at tile `$15E`: `none`, the panel's "?", the command window's `attack`, `technique`, `skill`, `item`, `defend`, the panel's `paralyzed`, `asleep`, `fallen` and `empty`; and `cursor`, `Mappings_ComdCursor`'s first frame from `loc_27DA70` at `$17C`) and `ui/title.png` (the title's plane B once its side wipe has run, `loc_426E0`: `MapEni_TitleBGLeftPart`, `MapEni_TitleBarBGBottomPart` and `MapEni_TitleBGRightPart` from tile `$60E3` over `ArtNem_TitleBackground`, palette `Pal_TitleScreen`).

### Decoders

psiv-dump's `nemesis.py` fails on blocks whose longest code is under 6 bits, and its `enigma.py` reads the inline flag bits in the wrong order. `assets_enemies.py` has fixed copies of both, which the other sections use.

## Changes the manifest or the sample needs

Covered by the manifest now (the converter writes them): whole-area maps and their above layer, figure scale and natural size, per-object pictures and objects of any size, tile animation, no wall shadows or foam, backdrops by terrain, the vehicle cockpit and bitmap fonts. Still open:

1. **Backdrops by cell.** Motavia's backdrop follows the chunk under the party (desert, grass, beach, sea). A backdrop keyed by area and a cell picture (`{"area": "motavia", "cells": "backdrops/motavia_cells.png", "colors": {"#rrggbb": "backdrops/00_MotaDesert.png", ...}}`), or by area and terrain, would carry it. Dezolis's backdrop after `story.dark_force_2` needs an `area` entry that takes a flag.
2. **An actor's resting facing.** A `facing` on a `characters` entry (the facing an actor rests in until a script turns it) would let object actors keep honest sheets; the converter now puts the placed facing's frames under south.
3. **Enemy attack animations and battle effects.** Enemy attacks and techniques are battle objects with their own art and sprite layouts; extracting them needs an interpreter of those objects. Until then `effects` and the presentation table stay generated; enemies have no `defeat` frames in the original (they flash out), so none is written.
4. **Status icons.** The original marks statuses by recoloring the member's name (poison, paralysis or sleep, death) and by icons 6 to 8 in the command slot. The icons are in `ui/` (`battle_paralyzed.png`, `battle_asleep.png`, `battle_fallen.png`); the layouts show the fallen one, and the others need the battle screen to say a member is paralyzed or asleep.
5. **Party extra field poses and portraits by expression.** Dorin's chair, Holt petrified and a second Xe-A-Thoul portrait need `poses` entries tied to the script animations that play them.

## Validation

`--check-assets` on this directory against `game_full`: `OK: no problems.` (356 tilesets, 700 characters, 33 portraits, 181 figures, 3 vehicles, 184 backdrops, 356 area pictures, 380 objects, 3 vehicle overlays, 3 bitmap fonts, 29 layout files); on `assets_full` (merged with the audio import's) only the audio manifest's music ids are reported. The field probes read `fieldpicture piata above patched 0 tiled 0` and `fieldlook shadows off foam off`, and Jut church's animated cells in `objects`. Window screenshots are in `source-material/import/previews/assets/`. No capture of the running original exists on this machine; `ui/reference/` (reconstructed from the extracted layout) and the map pictures are what the screens are compared with.
