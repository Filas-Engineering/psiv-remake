# Art

`convert_assets.py` turns the Phantasy Star IV (USA) art into an asset directory for the MonoGame sample ([`docs/assets.md`](../../docs/assets.md)): `assets.json` and PNG sheets, read with `--assets`. `assets_enemies.py` (enemy battle figures) and `assets_people.py` (party, actors, map objects, portraits, vehicles) are the decoders it imports; each also writes preview sheets on its own.

Python 3.10 or later, standard library only. The output stays in `source-material/import/assets/`, which git ignores: it is drawn from the ROM and is never committed.

## Run

```bash
python3 -I tools/import/convert_assets.py \
	--dump ~/opencode/psiv-dump --disasm PATH/ps4disasm --rom ROM \
	[--data source-material/import/game_full] [--areas source-material/import/areas] [--ui source-material/import/ui] \
	[-o source-material/import/assets] [--jobs N] [--only maps,people,figures,backdrops,ui,pictures]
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
| `maps.areas` motion (175 areas) | motion/build.py's `motion.json`: `MapUpdateJmpTbl`, `MapDataManagerJmpTbl`, `FieldObjectsJmpTbl` | Real, checked on the emulator: palette tracks in 130 areas (166 cycling, 298 under a flag, 27 by index on people in 3), plane B as a scrolling layer in all 50 scrolling maps (39 aligned to the ground, 11 to the origin; 3 with a layer of its high-priority tiles over the people), 76 idle loops in 41, 102 belt and 34 streamed-tile frame runs (below, "Field motion") |
| `field` | | No wall shadows, foam or step-trigger marks, as the original |
| `objects`: chests (144 on 32 sheets) | `LoadTreasureChests` | Real closed and open chest, 16x24 open chest whole; on every run (`--only` too) an object whose point the area data no longer has is left out |
| `objects`: animated tiles (236 cells, 7 areas) | `TileAnimJmpTbl`, `loc_5175E` | Real: the flames of Kadary and Jut churches and Gumbious, frame for frame |
| `characters` (33: 11 party, 22 actors) | Field sprite art and mappings | Real; walk cycle per facing |
| `characters`, object actors (`obj.AREA.N`) | Each map object's art, routine mappings and map palette | Real (738 map objects with a picture), every facing as drawn and `facing.start` the one the map places it with; party members on the party's sheets, the 52 elevators drawn as nothing (below) |
| `portraits` (33, and 8 keepers) | Dialogue portrait art, the shop window's keepers | Real, 48x48, field palette; Xe-A-Thoul's second portrait as his expression `2` |
| `keepers` (68), `objects`: keepers (52) | `ShopPortraitGroupsPtrs`, `areas/meta/keepers.json` | Real: each shop's and inn's portrait; the keepers that are no actor stand behind their counter as objects |
| `figures`, party (11, back and side) | Battle plane maps and art | Real, at the ROM's resolution, natural size |
| `figures`, enemies (153) | Enemy graphics table, piece animations, palette table | Real, idle animation and palette cycling, natural size |
| `figures`, vehicles (3) | | Clear: the original shows the cockpit instead |
| `battle_figures` | | `reference_height` 224 (1x at 320x224), no generated shadows: an enemy's shadow is part of its plane map, so its figure (ROM-drawn or recorded) carries it; 25 enemies (the worms, moles, ghosts, trees, Leviathan, De Vars, Zio) have none in the original either |
| `vehicles` (3) | Vehicle field art | Real, per facing |
| `vehicle_overlays` (3) | `loc_740E` cockpits | Real, 320x224, a frame per step of the lights' palette cycle (palette object $27 + vehicle, 4 frames a step) |
| `backdrops` (188: 3 kinds, 2 terrains, 4 named, 151 areas, 1 flag, 27 bosses), `backdrop_maps` (1) | `BattleBGArtPtrs`, `MotaBattleBGIndexes` | Real, the screen's plane B with the shake's margin (336x232); Motavia's ground per cell, Dezolis's after Dark Force 2 |
| `ui.frame`, `ui.battle_frame`, `ui.panel_frames`, `ui.cursor`, `ui.page_arrow` | `Window_Draw` tiles, `FieldObj_RedCursor`, the scroll arrow (`$7F6`, `$7F7`) | Real, at 1x |
| `title_art` | Title planes B and A, `Pal_TitleScreen` | Real: background and logo (the PS title with "The end of the millennium"); traveler and creature clear (the title has none) |
| `command_icons` (7) | `loc_771C` icons | Real: the command window's five; a combination the technique's, escape the "?" |
| `pictures` (311) | `PanelPtrs`, the text's `{panel:N}`, the panels only code draws; `GameStartMotaBG` | Real: each story panel whole-screen, clear but for its own cells, to stack as the original's planes do (310); the prologue's landscape (`prologue_bg`) |
| `ui/` pictures for `convert_ui.py`'s layouts | Battle window frame, option slot, can-equip mark, panel divider, title background, battle command icons, panel marks and command cursor | Real |
| `ui.bar_track`, `ui.bar_fill` | | Clear: the original shows numbers only |
| `bitmap_fonts` (dialogue, menu, battle numbers) | `Art_DialogueFont`, `ArtNem_Font` | Real, 1x for text of size 8; 11 menu and 1 dialogue glyphs the original lacks drawn in its style |
| `sprites` | | Shadow and bubble clear (the original has neither); pointer the scroll arrow |
| `field_enemies`, `effects`, `status_icons` | | Generated (the original has no field enemies; effects need an interpreter, below) |

## How each section is built

### Field maps

Each area's map (its id from `extras.json`) is drawn whole: Plane B, then Plane A, each 32 px chunk from the map's chunk table, tiles from its Kosinski pattern regions and Nemesis uploads (only those with a tile number: its `$FFFE` entries go to RAM, so they never cover the patterns, which drew six maps' floors from object art, Aiedo's supermarket among them), palette lines 0, 1 and 3 from the map and line 2 from the shared `$296300` (`loc_53F14`), the colors through the Mega Drive DAC ladder (0, 52, 87, 116, 144, 172, 206, 255). Motavia and Dezolis read their walk layer (plane B) from the uncompressed 128x128 chunk bands at `$10BE02` and `$1175C4`, as `convert_maps.py` does, and plane A (the trees, palms and rocks over it) from the bands at `$107DC2` and `$115584` (`loc_53B0A`). Cells are 16 px, so `maps/AREA.png` lines up with the area's grid. Tiles with the priority bit also go to `maps/AREA_above.png`, which the sample draws over the people (treetops, roofs).

* Flag pictures: for each flag of an area's `changes`, the world map's band routine patches are written into the walk layer (`convert_maps.world_patches`) and plane A (plane A's routines `loc_53BDC` and `loc_53BFC`, and the walk layer routines' writes `$1000` below their chunk) and the map drawn again as `maps/AREA@FLAG.png`.
* Tile animations: a map's list (`anim_id` into `TileAnimJmpTbl`) copies frames of RAM art (the map's Kosinski list `loc_51A5C`, or its `$FFFE` Nemesis uploads) over VRAM tiles every 7 or 9 ticks (`loc_45430`). The map is drawn once per frame; every cell that changes becomes an `at` object running that cell's frames. Zema's waterfall tiles are not in its static layout (a map update draws them), so it has none.
* Plane B of `MapDataMan_UseAlternateColors` maps is drawn at low priority, as the manager reloads it, so it never goes into the above picture.
* Tilesets stay as the fallback for cells a change without a picture or a broken barrier turns: one picture per kind of cell, so nothing is picked at random. Doors, counters and beds are left clear (the picture has them); chests keep a 16x16 fallback.

### Field motion

`motion/build.py` decodes the field's motion into `source-material/import/motion/motion.json` ([motion/README.md](motion/README.md)); `build_all.py` runs it after the first maps run, and this converter reads it (`--motion`; without it the maps stay still) through `motion/assets_motion.py`. Each area with motion gets an explicit `maps.areas` entry naming its pictures:

* Palette tracks: every map update palette routine (water, quicksand, the snowstorm, lights, consoles, the crystals' flash, the final tower's colors), one track per routine for each case of the flags it tests, written as a first-match list of tracks with one `flag` and one `unless_flag` each (a case the routine writes nothing in is a one-step `{}` track that stops later ones). Routines that write the same slots are played together and split into one track per group of slots repeating together. Steps are in 60 Hz `ticks` as the original counts frames; `clock` is global where the routine reads Main_Frame_Count, entry where the loader clears its counter, with a `delay` until its first write: 0 to 7 frames (`{"min", "max"}`) where it waits for a frame count multiple of 8, a fixed one where it comes frames after arrival; the crystals' random hold (1 to 256 frames) is a `{"min", "max"}` step. A data manager's palette write at every load is drawn into the pictures; one under a flag is a one-step track with that flag. The pictures of such an area are drawn with each cycled slot in a color no other slot (nor the backdrop) has, one level off where two shared one, since a track recolors by exact color; every step names its colors, so the level never shows while a track does.
* People: the map objects' people are drawn with palette line 3 as the loader leaves it (`assets_people.map_object_sprites`), so each track that writes line 3, and each data manager write to it, has a copy by palette index (`indexes`, line x 16 + color) with `targets: ["actors"]` and `people` the area's object actors (the petrified villagers before their flag). Their sheets are written as indexed PNGs, whose 64 entries are the four lines the object is drawn with, so two entries of one color change apart; a person standing on a party member's sheet is left out of `people`.
* Alternate colors (`MapDataMan_UseAlternateColors`, data manager 8, 15 maps): plane A's tiles in the next palette line (Map_LoadChunks sets bit 13 of its chunk words), plane B on line 0 at low priority.
* Plane B as a layer: a map whose update routine scrolls plane B apart (by rate, in bands, as a wave) is drawn as plane A alone, transparent where plane B shows, over a `back` layer of plane B (`motion/AREA_back.png`) with the routine's `scroll`, `bands` (screen `lines`, as the original's cell-row scroll) or `wave`; the area's tracks name `layers` in `targets`, so plane B cycles as well. The loader sets both cameras 152 and 88 pixels up and left of the leader within their planes, then a data manager may move the BG camera (`MapDataMan_ScrollValues` pulls it 1/16 of the way to 600, the Zio fort tunnels snap it to 0 or 128, Zelan and Kuran set 352). For each of the game data's exits into the area the converter works out plane B's offset both as `align: ground` (against the ground on arrival) and as `align: origin` (against the camera at the area's top left) and keeps the alignment whose offset is the same at the most ways in, with its commonest offset as `at`: `ground` for 39 maps, `origin` for the two whose data manager pulls the camera toward 600 at a 15/16 scroll (the offset then follows the camera) and the waves, which hold plane B to the screen sideways. The two tunnels and the waves of the final tower and Garuberk Tower still differ between ways in. Plane B's high-priority tiles are a second layer (`motion/AREA_back_above.png`, `above: true`) over the people and under the above picture (three of Garuberk Tower's maps).
* Idle loops: a map object whose routine animates it in place (motion.json's static_animated types: fires, fireplaces, torches, the air castle's figure) plays its placed facing's animation as an `idle` loop of its actor, on the entry clock, with the routine's ticks a frame.
* Belts: each belt chunk of `MapUpdate_VahFortConveyorBelts` and `MapUpdate_WpnPlntConveyorBelts` is a 2x2-cell frame run of the chunks it cycles through ($A8 to $AB, 2 frames each), reversed under the terminal flag that reverses the belt, and `field.areas` turns the generated belt marks off there.
* Streamed tiles: Garuberk Tower's parts 4 to 7 copy one of three frames of RAM art over tiles $203 on (`MapUpdate_GaruberkTowerPart4`): each group of cells that changes is a frame run, 0 1 2 2 1 0 at 8 ticks, which an `unless_flag` list of the two temporary flags that stop it would gate once the game data has them.
* Left out, with the reason in `report.json`'s notes (`motion AREA: ...`): the stream's two flags, and an offset that depends on the way in (above). `motion/capabilities.json` asks the engine by shape for what is still missing.

`motion/verify_assets.py ASSETS_DIR` plays the manifest's tracks against the emulator's recordings frame by frame (`motion/record.py`, with `motion/targets_assets.json` for walks and flag cases): 56 recordings, every color of every track, the people's against palette line 3, on every recorded field frame matching at one phase per clock (the crystals' random hold is not played), where each layer stands on arrival matching the cameras the loader and the data managers left at the recording's way in (all but the Zio fort tunnel's, whose offset depends on it), its rate matching the BG camera over three walks, the tunnel bands' rates and the waves of Garuberk Tower and the final tower matching the recorded line scroll.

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

`Battle_SetupBackground`: the row of `BattleBGArtPtrs` chosen by `Battle_BackgroundIndexes` (by map), `EventBattleBGIndexes` (the `boss_NN` encounters) and, on Motavia, `GetMotaBattleBGIndex`. Each picture is the battle's plane B as the screen shows it, unscrolled, with the front stage's margin: 336x232, the screen's 320x224 from (8, 8). The margin repeats the plane's columns (all 64 where the art fills them, the outdoor rows; else the 40 shown); under the plane's 24 rows plane B is clear, the backdrop color. Bosses that draw their own plane B: Zio, Dark Force 3, and The Profound Darkness (`EnemyInit_ProfoundDarkness1`'s rows 0-14), whose battle plays a `battle:backdrop/encounter:` loop (`backdrops/profound_darkness.loop.json`, merged by `anim/install.py`): its intro's nine palette objects $2C on line 0 as a 36-step palette cycle of 6 frames a step, and object $868's 64-line, 16-pixel wave of the plane's lines 0-119 every 256 frames.

* Motavia: `GetMotaBattleBGIndex` reads `MotaBattleBGIndexes` (a byte per chunk id, past its 42 entries too) at the chunk under the leader. `backdrop_maps/motavia.png` gives every cell (two a chunk of the static layout) its row among the four named backdrops `mota_desert`, `mota_beach`, `mota_grass`, `mota_sea`; the terrain entries stand for the rest.
* Row 4 (Dezolis) is drawn as row 5 once `EventFlag_DarkForce2` is set: a `flag` entry (`story.dark_force2`) per area of row 4. An event battle on row 4 keeps it (encounters come first in the lookup).

### Window frame, cursor and fonts

* `Window_Draw`: corner tile `$6E9`, top `$6EA`, side `$6F3`, fill `$680`, palette line 2: a 24x24 nine-slice with an 8 px border drawn at 3x, untinted. The cursor is window tile `$6E8` (the red box), the pointer the scroll arrow (`$7F6`, `$7F7`).
* Dialogue font: `Art_DialogueFont`, 1 bit a pixel, 8x16, glyph n for text byte n (`script/charset.asm`), monospaced at 8, drawn at 1x for text of size 8 (scale 2 over its size 16).
* Menu font: `ArtNem_Font`, 8x8, text byte n is window tile `$680 + n` (the font at `$681`, the slash `$677` in the window tiles), monospaced at 8 as the original. `%()*+;>[\]_` and the dialogue's `\` are not in the original's fonts and are drawn in their style. The windows' HP and TP (text bytes `$78`-`$7A`, window tiles `$6F8`-`$6FA`: H, P, T a row shorter than the font's letters) are the private-use characters U+E000-U+E002, which `convert_ui.py`'s labels write; the battle skill list's uses mark (tile `$6FF`, `loc_27D760`, which the battle loads over the window tiles' blank one) is U+E003. HP and TP numbers use the font's bold digits (text bytes `$25`-`$2E`), money and experience the charset's thin ones (`$1B`-`$24`): `fonts/menu_numbers.png` is the menu font with the bold digits, the battle numbers' font, which `convert_ui.py`'s layouts switch to for HP and TP. Every font draws at 1x for text of size 8 (scales 1, 2 and 1), the size every text of `convert_ui.py`'s layouts uses at 320x224.
* For `convert_ui.py`'s layouts: `ui/frame_battle.png` (the frame on the battle's palette line 3, `loc_76A4`), `ui/slot.png` and `ui/slot_battle.png` (the empty option slot `$6E7` with its paper), `ui/mark.png` (`$6E6` flipped, the can-equip and comparison arrow), `ui/divider_battle.png` (the party panel's divider, `$6F4` and `$6F5`, in the middle of a 24x24 nine-slice) `ui/battle_NAME.png` (loc_771C's 16x16 icons on the battle's palette line 3, art `loc_27D860` at tile `$15E`: `none`, the panel's "?", the command window's `attack`, `technique`, `skill`, `item`, `defend`, the panel's `paralyzed`, `asleep`, `fallen` and `empty`; and `cursor`, `Mappings_ComdCursor`'s first frame from `loc_27DA70` at `$17C`) and `ui/title.png` (the title's plane B once its side wipe has run, `loc_426E0`: `MapEni_TitleBGLeftPart`, `MapEni_TitleBarBGBottomPart` and `MapEni_TitleBGRightPart` from tile `$60E3` over `ArtNem_TitleBackground`, palette `Pal_TitleScreen`).

### Title art

`title_art.background` is `ui/title.png` (plane B, above). `logo` is plane A once the title has faded in (`loc_427DA`): `MapEni_TitlePSTitle` at cell (11, 3), 17x13, on `ArtNem_TitlePSTitle` from tile `$10`, and `MapEni_TitleTheEndOfTheMillennium` at (5, 17), 29x3, on its art from tile `$92`, palette `Pal_TitleScreen`, and the start screen's PRESS START BUTTON (`MapEni_PressStartButton` at (11, 22), 18x1, tiles from `$D8` on line 2) and copyright line (`MapEni_TitleCopyrightText` at (12, 25), 17x1, tiles from `$CA` on line 1, `loc_4295C`), cut to (40, 24) 232x184; the logo matches the capture's start screen pixel for pixel. The original's title has no traveler or creature: both are a clear frame. `reference_height` 224 draws them at 1x.

`title/sega.png` is GameMode_Sega's screen: `MapEni_SegaLogo` (17x5 from tile `$10`) at cell (12, 11) on `ArtNem_SegaLogo`, one 320x224 frame under another for each palette the 231 frames from the reset to the title show (`sega_strip()`: Pal_FadeIn to the all-blue table, DoSegaPaletteCycling's 21 steps, loc_410E2, PalFadeOut_ClrSpriteTbl). The title layout's intro picks the frame (UI.md).

### Story panels (`pictures`)

`Panel_Create` (the text's `{panel:N}`, `TextAction_LoadPanel`, and the cutscenes' own calls) loads the panel's Nemesis art at its VRAM tile (unless `$FFFF`), copies each layer's 16 colors into its base word's palette line and draws its Enigma map at its screen cell, layer 1 into plane A and layer 2 into plane B, over what is there; `Panel_Destroy` (`{panel_hide}`) puts back what the last panel covered, `Panel_DestroyAll` (`{panel_clear}`) every panel (`PanelPtrs`, 30-byte entries, part `N >> 6`, entry `N & $3F`). The converter draws each panel once as `pictures/panel_N.png`: 320x224, its own cells (plane B under plane A) at their place, clear elsewhere. The panels come in the text's order (`text/en.strings`), then the 147 only code draws (`convert_events.py`'s `hooks.json`, `pictures_needed`, by number), VRAM and palette lines carrying on as the art loads in the game; every panel loads its own art and palettes, so each picture is the same whatever came before. Shown as a stack, bottom first, they make the screen the original's planes make: the principal's meeting (panels 0, 1, then 2) and, with its message's panel words poked to 26, 27 and 28 (Cutscene_Alshline's first three) in the cartridge's RAM, the capture harness's frames match the stacked pictures in every pixel the pictures draw. `pictures/panel_values.json` maps each `N` to its picture for `convert_ui.py`'s tag table; the cutscenes' panels go by the names the events import gives them (`panel_N`). A panel's own pixels of color 0 in both layers stay clear: the original shows the backdrop color there (line 0's first color), or for a panel with one layer the plane under it (panels 68, 124, 293 to 295 and 399 have more than 2% of them).

`prologue_bg` is `Event_GameStart`'s prologue screen under the narration: planes cleared, `Pal_TitleScrollingText` in all four lines, `ArtNem_GameStartMotaBG` at tile `$10` and `MapEni_GameStartMotaBG` (base word `$2010`) in plane B at row 5, 40x16 cells, the rest the backdrop color. It matches the capture of the narration everywhere but the text's pixels (color for color, in the harness's levels).

### Keepers

`Win_ShopMain` loads the keeper's portrait from `ShopPortrGroup_Innkeepers` (inns) or `ShopPortrGroup_Shopkeepers` (shops, both types) by the shop's index, the number in the map import's point id (`AREA_inn_N`, `AREA_shop_N`): one of `Shopkeeper 1`-`7` and the baker. `keepers` must name a portrait the game data knows and the data has no `presentation.portraits`, so each of the 8 portraits goes under a nameless actor's id (no line names one as a speaker). The keepers that are not actors (`areas/meta/keepers.json`, the playthrough's: the object behind each counter) stand on their cell as `objects`, their placed facing's first frame on whole cells.

### Decoders

psiv-dump's `nemesis.py` fails on blocks whose longest code is under 6 bits, and its `enigma.py` reads the inline flag bits in the wrong order. `assets_enemies.py` has fixed copies of both, which the other sections use.

## Changes the manifest or the sample needs

Covered by the manifest now (the converter writes them): whole-area maps and their above layer, figure scale and natural size, per-object pictures and objects of any size, tile animation, no wall shadows or foam, backdrops by terrain, by Motavia's cell and by flag, the vehicle cockpit, bitmap fonts, an actor's resting facing, portrait expressions, title art, story panels (the text's and the cutscenes'), the prologue's background and keepers. Battle effects, the figures' battle poses, enemies' dissolves and `battle_animation` come from the recorded battles ([`anim/README.md`](anim/README.md)): when `anim/to_schema.py` has written them, this converter merges them in as `anim/install.py` does. Still open:

1. **Party extra field poses.** Dorin's chair and Holt petrified need `poses` entries tied to the script animations that play them.
2. **Keeper portraits by their own id.** `presentation.portraits` ids for the 7 shopkeepers and the baker in the game data would let `keepers` name them instead of borrowing nameless actors' ids.
3. **The text's portrait id `xe_a_thoul_2`** should be `{portrait:xe_a_thoul:2}` (the expression the manifest gives).

## Validation

`--check-assets` on `assets_full` against `game_full` (175 areas with motion): 356 tilesets, 701 characters, 42 portraits, 181 figures, 3 vehicles, 188 backdrops, 530 effects, 457 sounds, 557 battle animation scripts, 356 area pictures, 432 objects, 3 vehicle overlays, 3 bitmap fonts, 1 backdrop map, title art, 7 command icons, 311 pictures, 68 keepers and 35 layout files (320x224), no problems (the music ids the dialogue's sound tags name count as played). Comparisons with the original's captures are in `source-material/import/previews/ui/` ([UI.md](UI.md)).
