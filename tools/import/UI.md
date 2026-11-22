# Original user-interface layout

`extract_ui.py` writes the user interface of Phantasy Star IV (USA) as one engine-neutral JSON file, so the sample's data-driven UI layout can be filled with the original's real windows, text anchors, fonts, frames, cursors and timings. Python 3 standard library only. The output stays in `source-material/`, which git ignores; never commit it.

```bash
python3 -I tools/import/extract_ui.py --disasm PS4DISASM [--rom ROM] [--out source-material/import/ui] [--reference]
```

* `--disasm` is the community disassembly (`ps4disasm`) configured for the USA game: `ps4.options.asm` must say `revision = 1`. The script refuses any other revision, since the window tables differ between revisions.
* `--rom` is the USA cartridge dump (SHA1 `bc7ff6d6…`; the script refuses any other). It defaults to `source-material/usa/psiv-usa.md` of the checkout.
* `--reference` also writes reconstructed screens (see [Reference frames](#reference-frames)).

Output in `OUT`:

* `original-ui.json`, the layout.
* `art/window_tiles.png` (the 128 window tiles), `art/menu_font.png` (the 8x8 menu font) and `art/dialogue_font.png` (the 8x16 dialogue font), drawn with the field window palette.
* `reference/*_reconstructed.png` with `--reference`.

The script prints the number of window groups, windows, screens and resolved citations. It stops if a window table in the ROM differs from the disassembly, or if a handler pointer differs from its `loc_` label.

## Sources

Tables are read from the ROM on every run:

* the 11 `Window_Create` groups (`WinGroupOffsets`, found through the two `lea` instructions of `LoadWindowGroup`): every entry's 4 bytes and handler pointer, compared byte for byte with the disassembly's entries (with the `if revision` blocks resolved), and paired with the handler labels;
* the palettes: the field window line (`loc_296300`), the battle window line (`loc_76A4`) and the title palette (`Pal_TitleScreen`);
* the art: `ArtNem_WindowTiles`, `ArtNem_Font` (Nemesis) and `Art_DialogueFont` (1 bit per pixel), located in the ROM by the disassembly's `binclude` files, then composed as `Title_ArtPtrs` leaves them in VRAM (window tiles at `$680`, the font at `$7C0` and again at `$681`);
* UI strings: option labels and captions are decoded from the ROM with the window charset (`general/tables/wincharset.asm`) by the rules of `LoadWindowTiles`. The script stores only their addresses;
* the battle tables indexed by party slot (command, technique, skill, item and action-name window columns; command and ally cursor x) and the sprite mappings of the cursors;
* every enemy formation (Kosinski banks `Battle_FormationData1`-`4`, `Battle_BossFormationData`), reduced to the enemy x layouts that occur.

Behavior that lives in code (text origins, column offsets, cursor coordinates, line spacing, page rules, number formats, timings, open and close animations) is the knowledge base at the end of the script: `FACTS` (battle, dialogue, chrome) and `MENUS` (field menus, system, shop, inn, chest, title load). It was read from the disassembly routine by routine. Each entry names its source as `Label:line@$ROM`: the label in `ps4.asm`, the line of the instruction or data in that file, and the ROM address (of the table entry, or of the routine that holds the instruction). On every run the script checks that each cited label exists in the disassembly and starts at or before the cited line, and writes the result to `verification`.

The disassembly used for the knowledge base is lory90's `ps4disasm` with `revision = 1`, `bugfixes = 0`. Line numbers refer to that file. A disassembly with other edits (the retranslation project's copy adds variable-width text code) moves the lines and changes several window sizes, so do not cite it.

## Schema

`original-ui.json`, top level:

* `format` (`psiv-original-ui`), `version` (1), `source` (ROM SHA1, disassembly, citation format).
* `logical_resolution` (320x224), `cell` (8x8), `grid` (40x28).
* `conventions`: how to read rectangles, sprites, camera offsets, time and `basis`, and the menu text conventions (`conventions.menu_text`: column offsets, row steps, cursor formulas, digit routines, control codes).
* `palettes`: `window_field`, `window_battle` (16 colours each), `title` (4 lines). Each colour has the CRAM word, the 3-bit channels, 8-bit RGB (level x 36) and hex. `roles` names the indices windows use.
* `fonts.menu` and `fonts.dialogue`: glyph size, advance, line step, ink and paper indices, tile formula, art address, byte-to-character map, control codes.
* `frames`: how a window frame is composed (corner, edges, fill, flips), the plane words, the palette line for field and battle windows, and the pixels of each frame tile and of the other UI tiles (option box, red box, page arrow, dividers, the small H, P and T, scroll arrow).
* `cursors`: the red cursor, the scroll ("more") arrow and the battle command cursor: tiles, size, palette, blink timing, position formula, raw mapping bytes.
* `animations`: window open and close (field and battle), the render-mode bits and which windows open instantly.
* `window_groups`: every window table. Each group has its label, ROM address and when the game selects it. Each entry has `index`, `id` (`Group.$index`), `table_bytes` as stored, `rect` and `handler`.
* `screens`: one object per screen (see [Coverage](#coverage)). A screen has `windows` and, where the research produced them, `facts`, `sprites`, `flow`, `scroll` and `timing`.
* `chrome_facts`: art, frame, palette and glyph facts.
* `coverage`, `open_questions` (per area), `verification`, `files`.

A window object:

* `id` (the window table id, or `battle.*` for battle windows, which do not use the window tables);
* `role`;
* `rect.tiles` `{x, y, w, h}`: the frame in cells, w and h including the frame. `rect.px` is the same in pixels;
* `variants`: the other sizes or positions the game picks (by list length, page, party size or party slot), as `{id or slot, rect}`;
* `text_origin_tiles` (absolute cell of the first character), `row_step_tiles`, `columns`, `options` (decoded lines and their ROM address), `cursor` (screen pixels, raw code values, step, axis, wrap), `numbers` (field, cell, digits, alignment, padding), `paging`, `bottom_border_label`, `notes`;
* `cites` or `src` (citations) and `basis`.

A fact is `{value, unit, basis, src, note}`, keyed by a dotted path such as `party_status.member.hp_value` or `dialogue.text_origin`.

`basis` says how a number was obtained: `rom_table` (read from a ROM table), `code` (an immediate or a computation in the cited routine) or `inferred` (an interpretation; the note says of what).

### Conventions to apply when drawing

* Field windows live on plane A, which scrolls with the camera. On screen a field window sits at `cell x 8 - (camera & 7)` on both axes. The cursor and the scroll arrow subtract the same offset, so they stay aligned. On the title the camera is 0. Battle windows do not move.
* Sprite coordinates in the game are VDP coordinates (128,128 is the top-left of the screen). Values ending in `_px` are screen pixels; the raw values are kept next to them.
* Field windows use palette line 2 and battle windows palette line 3. Both use the same frame tiles; only the fill colour differs slightly.
* Times are frames at 60 Hz.

## Coverage

| Screen | Content | Basis |
|---|---|---|
| Window tables | All 11 groups, 452 windows, rectangles and handlers | ROM, checked against the disassembly |
| Frames, palettes, fonts | Frame tile composition and pixels, window colours, menu font (8x8) and dialogue font (8x16), charsets | ROM |
| `dialogue` | Text box, text origin, characters per line, lines per page, line step, page wait and arrow, close; text speed per setting and button fast-forward; field, cutscene and talk-menu portraits; yes/no prompt and cursor; open and close animation | code, window tables |
| `battle` | Plane use and intro slide; party panel, sections, name, HP and TP anchors and number formats, status colours and icons; main options; command window, icons and cursor per party slot; technique, skill and item windows, paging; enemy and ally target cursors; enemy x layouts; damage box (position, digits, open, hold, close); message, action-name and results windows; battle speed timer, hit blinks and flashes; victory, level-up and defeat messages | code, ROM tables |
| `field_menu.*` | Main menu, meseta box, party panel; items, equip, status (three pages), techniques, skills, order, talk, macro: window variants, option labels, text origins, columns, cursors, numbers, page rules, menu tree | code, window tables, ROM strings |
| `system.*` | System menu, save slots and overwrite prompt, message and battle speed selectors, button settings, title load screen | code, window tables, ROM strings |
| `shop.*`, `inn.rest`, `chest` | Meseta, buy and sell lists, confirmations, shop message; inn prompt; treasure chest swap screens | code, window tables, ROM strings |
| `title`, `sega`, `game_over` | Title routines and timings, logo and PRESS START placement, attract sequence, title menu, save slots, erase prompt, sound test; Sega logo timing; game over message and return to the Sega screen | code, window tables |
| `place_name`, `narration` | Place-name window and duration; the opening narration layout | code |
| `name_entry` | Not in the game: no naming mode exists, and new games copy fixed names | code |

The game has no church or clinic service: the inn heals and revives (`inn.rest`). Level-up and reward screens are messages in the battle results window (`screens.battle.facts`, paths `end.*`).

## Measured and inferred

* Measured from the ROM on every run: the window tables, palettes, tile and glyph pixels, charsets, decoded labels, battle position tables, cursor mappings and the enemy layouts.
* Read from code (`basis: code`, about 300 facts): every text origin, column, cursor coordinate, row step, number format, page rule and timing. Each names the routine and the line. These are hand readings of the disassembly, not measurements of a running game.
* Inferred (`basis: inferred`, six facts): no per-page delay in dialogue text, no "X attacks" battle message, Message Speed unused in battle, the shape of the title background wipe, the camera fine-scroll formula for window positions, and that the window tiles loaded on the title stay in VRAM for field and battle. Each has a note.
* Glyph meanings that the research inferred from use and the decoded art now confirms: text bytes `$78`-`$7A` (tiles `$6F8`-`$6FA`) are a small H, P and T, `$77` is a slash, `$66` is the page arrow, `$67` the empty option box and `$68` the red box. Battle tile `$7F3` is font glyph `$33`, the colon.
* `open_questions` lists what is not resolved, by area: the battle skill-uses mark (tile `$6FF` is blank in the composed VRAM, so battle may load something else there), technique-specific flashes, vehicle battle layouts, which of the three digit glyph sets some callers pick, the hold-to-repeat rate of page turns, and whether colour 14 is transparent in the intro text.

One correction to the research is applied: the red cursor and the scroll arrow show for 26 frames first (the timer starts at `$19` and counts down while non-negative), then hide for 26 and show for 16.

## Reference frames

No Mega Drive emulator is installed on this machine, and the retranslation project's BlastEm harness needs BlastEm. PSIV Recomp's headless renderer would need its listing, the `asl` assembler and third-party sources that are not present. So no frame of the running game was captured, and the layout rests on code reading.

`--reference` composes four screens from the extracted data instead: the field menu (options, meseta box, party panel for five), the dialogue box with the field portrait box, the text area outline, the page arrow and the yes/no window, the battle screen (party panel with its dividers and HP/TP labels, main options, the slot 0 command window, and outlines at the four-enemy x positions), and the title menu. They draw the real frame tiles, font and palettes at the extracted rectangles. Use them to check rectangles and text anchors against the original; they are not captures, and they show no field or battle art. To validate against the real game, capture the same screens in an emulator and compare.

## Layouts for the sample (`convert_ui.py`)

`convert_ui.py` writes the sample's layout files ([`docs/ui-layout.md`](../../docs/ui-layout.md)) from `original-ui.json` into an asset directory's `ui/`, next to what `convert_assets.py` puts there (the field and battle frames, the option slot, the can-equip mark, the battle panel's divider and icons, the title art, the story panels and their value map `pictures/panel_values.json`) and the fonts' scales it sets.

```bash
cd bindings && dotnet run --project monogame/Psiv.Sample -- --export-placeholders /tmp/builtin
python3 -I tools/import/convert_ui.py --builtin /tmp/builtin [--ui source-material/import/ui] [--audio source-material/import/audio] [-o source-material/import/assets] [--scale 1]
```

* The logical screen is the original's 320x224 (times `--scale`, 1 by default), integer scaling, point filter: the sample shows it at any whole multiple of the window (3x at 960x672). The styles' `params` set the field's cell to the original's 16 pixels and its shake to 3; every coordinate is the original's pixel.
* Every text is size 8 in the dialogue (8x16) or menu (8x8) font, which `convert_assets.py`'s scales (2 and 1) draw one file pixel a pixel; HP and TP use the font's bold digits (the battle numbers role). Colors are the window palette on the DAC ladder; frames are `ui/frame.png` (field) and `ui/frame_battle.png` (battle) as nine-slices; options are the empty slot with the label two cells right and the red box over the chosen one, blinking with the cursor's 26-frame period.
* Windows open and close as `Window_Draw` and `Battle_CreateWindow` do: from the middle, full height, two cells wider a frame (`grow_x`, 16-pixel steps); the place name shows at once. No screen dims the field (`backdrop_dim` 0) and no screen shows the sample's notices: the original has neither.
* Title: the title art's background in the `scene` slot, the three-row menu window (`Other.$3`) paging with the cursor. The logo belongs to the start screen ("PRESS START BUTTON"), which the sample has not, so no window draws it.
* Dialogue: the box at the bottom always (`box_h` 48, `box_margin` 16, `box_top` 160), the portrait window above it, the story panels as whole-screen pictures under the windows. Tags: `{sound:N}` and `{sound_alt:N}` play the cue the audio import gives that ROM sound (`values` from `catalog.json` and the audio manifest's cues); `{panel:N}` shows `convert_assets.py`'s picture of the panels up at that point (`values` from `panel_values.json`); `{panel_hide}`, `{panel_clear}` and `{panels_clear}` take the picture away; `{portrait_off}`, `{music}` and `{music_stop}` act; `{palette}`, `{fx:...}`, `{music_pause}` and `{music_resume}` are logged.
* Field menu: the options and the meseta box (the money as the original's seven-digit number), and the party panel (`Menu.$2`: name, LV, HP and TP current/maximum per member, five rows each, the window as tall as the party). The status and order pages keep STATE's STATUS / ORDER window (`Menu.$C4`, the text keys `ui.menu.tab.status` and `ui.menu.tab.order`) open, as the original does; the status header puts the name and " LV  :" at the original's cells; the order page draws `Menu.$D6` (the members placed so far) empty beside the lineup. Shop and inn: the meseta box, the keeper's portrait (`Shop.$1`, from the assets' `keepers`).
* Battle: plane B over the whole screen (`backdrop_h` 232 from 8 above), the enemy groups' name windows (`enemy_group_name.0` and `.1`) in place of the code's labels and with no HP bars, the figures at their party slot's body x (`party_slot_N_x` 160, 112, 208, 64, 256, `layering.party_bodies`; feet at the panel's top), the action name window by the acting member's party slot (x 40, 136, 88, 88, 136 on row 18; none for a plain attack) and an enemy's ability name in the first enemy group window's place, the party panel there at once (the original copies its map whole; it does not open as a window), the party panel with each member's chosen command as its icon (the assets' `command_icons`), "?" before, the paralyzed, asleep and fallen marks, and the status inks of `loc_7634` on name, labels and numbers (the `statuses` table, no status icons); the command window's five icons and cursor; the technique, skill and item windows by the chooser's slot, each its own width (96, 120, 112), four rows with their empty slots, the TP cost or the uses at the right; the results window's two lines (the outcome and the first line).
* `--builtin` gives the five field menu pages the original has no screen for (`menu_macros`, `menu_combos`, `menu_quests`, `menu_codex`, `menu_log`): their built-in files go into one framed window. `options`, `controls` and `panels` are not written: the built-in files stand in, drawn with these styles at 1280x720 sizes.
* Not in the files: the fine scroll of field windows (`cell x 8 - (camera & 7)`), and what the sample's screens give no field for (below).

### What the sample cannot draw yet

Measured against the captures (`capture/`, recipe states) with the window at 960x672, in Mega Drive levels (`source-material/import/previews/ui/`, `report.json`; `tools/diffui.py` makes them). Share of differing pixels, frame (the state's own field or battle behind) and windows, last round's 3x layouts then these:

| Screen | Capture | Frame | Windows |
| --- | --- | --- | --- |
| Title menu | `title_menu_continue_b` | 6.4 to 0.8 % | menu 16.1 to 9.3 % (the sample's words) |
| Battle command | `battle_command_bar_alys` | 47.1 to 4.9 % | group name 100 to 0 %, command 0 %, party panel 4.5 % |
| Battle COMD/MACR/RUN | `battle_comd_macr_run_b` | 49.4 to 6.9 % | group name 100 to 0 %, options 4.0 % |
| Battle technique list | `battle_tech_list_chaz` | 57.6 to 22.5 % | the list window stands by the chooser, who is another member in the sample's save |
| Field menu, items | `menu_item` | 74.7 to 4.8 % | party panel 100 to 6.2 %, meseta 0.4 % |
| Field menu, status | `menu_status` | 50.6 to 14.9 to 14.3 % | header 7.2 to 6.2 % |
| Field menu, order | `menu_order` | 75.7 to 10.4 to 4.8 % | STATE 57.8 to 0 %, the placed list 73.5 to 0 % |
| Shop | `shop_stock`, `shop_buy_sell` | 61.6 to 4.0 %, 66.1 to 8.6 % | BUY/SELL 0 %, meseta 0.4 % |
| Inn | `inn_yes_no` | 6.5 to 3.3 % | meseta 0 %, YES/NO 6.7 % (the sample's words) |
| Town (Piata, at the capture's cell) | `piata_academy_exterior` | 4.9 to 0.3 % | |
| World map (outside Piata) | `motavia_piata_outside` | 7.3 to 2.6 % | |
| Battle result | `game_over_defeated` (a defeat) | 73.8 to 70.2 % | results 15.1 to 9.0 % |

Battle animations (`anim/validate.py` shots of the previewer against the recorded frames, 148 party actions, share of pixels with a channel more than 40 apart): the whole frame 24 to 31 % before, 10 to 14 % with the panel there at once (attack 10.1, skill 10.2, technique 11.9, combination 14.1); the panel band 72 to 9 %; the name window band (y 136 to 167) for techniques 27.4 to 7.1 %, skills 29.3 to 18.4 %, combinations 32.0 to 22.1 %. Attacks' band rose 7.2 to 18.1 %: the previewer's dummies choose no command, so `command != 'attack'` does not hide their name window as a battle's does.

The dialogue box (24,160 272x48) and the meseta box are identical. What is left needs these sample, text or data changes:

1. The front layout's step aside (`FrontMemberCenters`) lines the members up in marching order; with `party_slot_N_x` not rising with the place (the original's 160, 112, 208, 64, 256) the members right of the chooser are pushed further right while a command is chosen, so every command-phase shot draws them at the same places whatever the params say. It should order them by their place's x (or take a param that turns the step aside off). The original also draws only the member choosing or acting (`loc_8684` writes one body; rows 15 to 20 are cleared after each action): a param that hides the other members would match it.
2. A tag value that names an action as well as an id: `{sound:N}` is a music track for N from $81 to $B4 and a stop for $FB to $FE (the cue action plays neither); `{music_pause}`, `{music_resume}`, `{palette}` and the three `{fx:...}` (Zio's red eyes, the sabotage alarm, Elsydeon breaking: palette effects) have no action.
3. Pictures as a stack: the original shows several panels at once and `{panel_hide}` uncovers the one before; the sample shows one picture, so the converter draws each `{panel:N}` with the panels up then, and a hide clears it.
4. A start screen on the title (the logo, "PRESS START BUTTON" and the copyright before the menu), as a field a layout can read.
5. The results window's pages: the original shows two lines a page, waiting for a button; the sample gives every line at once.
6. The enemies' status icons from the `statuses` table: the original shows none.
7. The chosen command's index while its list is open (the original keeps the command window under it, the cursor on the command). The action name window follows the acting member's `acting` flag; no field says an enemy acts, so the enemy's plate (in the first group window's place) draws under every name and an acting member's plate draws the group names over it again. A field naming the acting side would drop the redraw.
8. The save page: the original's System menu (SAVE, MESSAGE, BTL SPD, BUTTONS) and three numbered slots; the sample's page lists eight named slots. The equip page opens on the member list, the original's on the stats and pieces; on the places view the original shows `Menu.$97` (ATK POW, DFS POW, AGILITY, MTL POW with the preview after the arrow) and four places, the sample `compare_rows` only with a preview and six places.
9. The text tables' `ui.` words in the original's (CONTINUE, START, ERASE DATA; YES, NO): the text import owns them. The title's third option with saves present is ERASE DATA (`Other.$3`); the sample's third is Load, which only the engine can change: once it offers an erase option the layout lists it like the others.
10. The status header's profession (row 5) and age (row 9, `??` for Alys and Rune): `menu_status` has no field for either. Its stat rows start with the sample's heading and carry the bonus in the value ("18 (+10)"), wider than the original's three digits, with the sample's labels (ST, not STRNGTH:); the original's six rows need a field per stat or the text import's labels.
11. The order page's rows carry their place ("1. Chaz"), so `Menu.$D2` is two cells wider than the original's and `Menu.$D6` stands 16 pixels right of its place; rows without the number would fit the original's 72 pixels.
12. Cues only the dialogue tags play (`{sound:N}` for 237, 244, 248: `sfx_another_gate`, `sfx_surprise`, `sfx_spaceship_radar`): the tags table maps them, but the sample counts a cue as played only when game.json's `presentation.audio` lists it and an event script plays it with `sound` (and refuses to play any other at a tag), so `--check-assets` reports the three audio entries. The sample should count the cues the dialogue layout's tags name, or the events import should list them.
