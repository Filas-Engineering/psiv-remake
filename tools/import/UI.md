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
