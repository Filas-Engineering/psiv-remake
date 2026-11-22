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
* Every text is size 8 in the dialogue (8x16) or menu (8x8) font, which `convert_assets.py`'s scales (2 and 1) draw one file pixel a pixel; HP and TP use the font's bold digits (the battle numbers role). Colors are the window palette on the DAC ladder; frames are `ui/frame.png` (field) and `ui/frame_battle.png` (battle) as nine-slices; options are the empty slot with the label two cells right and the red box over the chosen one, blinking with the cursor's 26-frame period. Text reveals at the original's speeds (RunText waits Message_Speed + 1 frames a character, settings 0 to 4: 59.9, 30.0, 20.0, 15.0 and 12.0 characters a second; Fast, Normal and Slow are FST, the default 2 and SLW: 60, 20 and 12), and music starts at once (`music_fade_ms` 0), as the sound driver does.
* Windows open and close as `Window_Draw` and `Battle_CreateWindow` do: from the middle, full height, two cells wider a frame (`grow_x`, 16-pixel steps); the place name shows at once. No screen dims the field (`backdrop_dim` 0). Notices (a chest's find, a save, a purchase) show where the original speaks them, the 26x5 message window at the bottom (`TreasureChest.$0`, `System.$6`): the field's `toasts` window holds the newest over its two rows; the menus', Load screen's, options', shop's (in `Shop.$2`'s place) and travel screen's `toasts` slots draw the code's boxes one row high (`toast_h` 24) at that window's right edge. The field has no arrival notice (`arrive_toast` 0) and puts the followers in line behind the leader after an exit, warp, travel or load (`followers_arrive` "behind"); the real-time input's interaction prompt is a one-row window over the message window. The developer tools draw at half their size (`dev_scale` 50).
* Title: the start state (`"start": true`): the title art's background, the logo at cell (11, 3) and the start prompt (`start_hint`) at cell (11, 22); then the menu window, which grows two cells up per entry from `Other.$4` (START alone) to `Other.$3` (three), entries `continue`, `new_game`, `load`, `sound_test`, `erase`, CONTINUE, LOAD and ERASE only with a save (`when: has_save`), so START stands alone without one, as the original's; the sound test after a finished story.
* Dialogue: the box at the bottom always (`box_h` 48, `box_margin` 16, `box_top` 160), the portrait window above it, the story panels as a stack of whole-screen pictures under the windows (`picture_stack` 1, a `repeater` over `pictures`, bottom first). Tags: `{sound:N}` and `{sound_alt:N}` play the music track of a music number ($81 to $B4, `cases` by range), stop the music for Sound_StopMusic and Sound_StopAll ($FB, $FE), log the effect stops ($FC, $FD), and play the cue the audio import gives an effect (`values` from `catalog.json` and the audio manifest); `{panel:N}` puts `convert_assets.py`'s picture of panel N on top of the stack and `{panel_hide:N}` takes it off (`values` from `panel_values.json`); `{panel_clear}` and `{panels_clear}` take them all; the prologue's `{picture:prologue_bg}` uses the built-in `picture` tag; `{portrait_off}`, `{music}` and `{music_stop}` act; `{palette}`, `{fx:...}`, `{music_pause}` and `{music_resume}` are logged. The next-page arrow is the UI skin's `page_arrow` (`convert_assets.py`: the font's two arrow tiles), blinking by `shown_ms` from the moment the box is all shown: 26 frames shown, then 26 hidden and 16 shown. Narration (`narration_when` "tagged"): the lines the text import starts with `{narration}`, the prologue's two screens and the ending's last four lines (joined into one, `{narration:nowait}`), go to the boxless `narration` window: four rows three cells apart from row 8, 32 characters, white in the dialogue font, from column 5 over the prologue's landscape (`picture_top`) and column 3 otherwise (the ending's black), each line whole (RunText2) a second after it comes up (`narration_delay_ms` 1000), held 900 frames (`narration_hold_ms` 15020, Event_GameStart's VInt_PrepareLoop $383) and going on without a button (`narration_wait` "auto"; `narration_lines` 5, so a four-line screen does not fill the window, which would wait for a press), fading in and out over 16 frames. Every other line without a speaker stays in the box. The prologue matches the original's frame (`previews/sample_batch/`, 0.0 % of pixels apart).
* Field menu (`entries`): the original's `Menu.$0` entries in its order, ITEM, TECH (`techniques`), SKILL (`skills`), EQUIP, STATE (`status`), TALK (`party_talk`), MACRO, with STATE's ORDER after STATE (the sample has no STATUS / ORDER choice under one entry) and the system menu last (the original opens it with Start), the window as tall as the nine; TECH and SKILL read the battle commands' words. The text tables have no STATE or TALK word (`ui.menu.tab.status` reads STATUS, `party_talk` the sample's Talk). The meseta box (the money as the original's seven-digit number), and the party panel (`Menu.$2`: name, LV, HP and TP current/maximum per member, five rows each, the window as tall as the party). Status (`menu_status`): the original's five windows in place (`Menu.$C9` portrait, `$CA` name, LV, HP, TP, `$CB` six stat rows without the equipment bonus (`stat_bonus` 0), `$CC` four rows of equipment, `$CD` experience), STATE's window and the WHOSE? names under them; a row whose label and value do not fit on one line puts the label over the value, longer headings and bonus lines wrap over two 8-pixel lines. Its abilities open in `Menu.$D0`'s place, four cells wider: the name and the TP cost or uses left. Items (`menu_items`): `Menu.$7` four cells wider for the counts. Equip (`menu_equip`): the first member's places at once (`members_first` 0), the original's four (head, right hand, left hand, body) as the pieces worn, the pieces' list three cells wider, `Menu.$97`'s stat rows only while a piece is browsed (`stats_preview_only` 1), the refusal and description in `Menu.$C1`. TECH and SKILL (`menu_abilities`): WHO? in `Menu.$4D`, then the list in `Menu.$51` (four cells wider for the sample's `12 TP`) or `Menu.$80` with the cost or the uses at the right, the abilities not usable here dim (the original lists only those), TO? in `Menu.$61`, and the sample's no-abilities line in the message window, where the original says the member cannot use one. System (`menu_system`): `System.$0`'s SAVE, MESSAGE and BTL SPD as the sample's save, text speed and battle speed rows, then quit, the value on the row (the original sets a speed in `System.$2`'s selector), the window running to the screen's right side for the sample's words; BUTTONS is the Extras menu's Controls. Its slots (`save_slots`): in `System.$1`'s place as `1 [] LV 3` (`number`, `level`), three rows that scroll; the Load screen's rows add the leader, area and play time. Order (`menu_order`): the lineup's names (`lineup`) in `Menu.$D2`, `Menu.$D6` beside it. Lists run 8 pixels under their window's right frame edge, so the scroll bar stands clear of the rows. The status and order pages keep STATE's STATUS / ORDER window (`Menu.$C4`). Shop (`steps` 1): BUY / SELL (`Shop.$3`, `choices`), the stock (`Shop.$7`) or the bag (`Shop.$D`), the quantity and its total in YES / NO's place (`Shop.$5`; the original trades one at a time and asks YES or NO), then the outcome; the message window (`Shop.$2`) has the keeper's line (`voice_line`: `ui.shop.welcome`, `confirm`, `thanks`, `cannot_afford`, the text import's words), the browsed item's description while the list is up, and the trade's outcome (`result_text`, red when refused), where the shop's notices go instead of the notices. Inn: the meseta box, the keeper's portrait (`Shop.$1`, from the assets' `keepers`); the inn's question is `ui.inn.offer`.
* Battle: the floating numbers without the weak, resisted, critical and miss words (`effectiveness_marks`, `critical_marks`, `miss_marks` 0), as the original's number windows; plane B over the whole screen (`backdrop_h` 232 from 8 above), the enemy groups' name windows (`enemy_group_name.0` and `.1`) in place of the code's labels and with no HP bars, the figures at their party slot's body x (`party_slot_N_x` 160, 112, 208, 64, 256, `layering.party_bodies`; feet at the panel's top), the action name window by the acting member's party slot (x 40, 136, 88, 88, 136 on row 18; none for a plain attack) and an enemy's ability name in the first enemy group window's place, the party panel there at once (the original copies its map whole; it does not open as a window), the party panel with each member's chosen command as its icon (the assets' `command_icons`), "?" before, the paralyzed, asleep and fallen marks, and the status inks of `loc_7634` on name, labels and numbers (the `statuses` table, no status icons); the command window's five icons and cursor; the technique, skill and item windows by the chooser's slot, each its own width (96, 120, 112), four rows with their empty slots, the TP cost or the uses at the right; the results window's two lines (the outcome and the first line). Each round opens on the main options (`command_top` 1: COMD / MACR / RUN in `battle.main_options`), Left and Right walk the command window's icons (`command_axis` "row", the icons from the menu rows' `icon`) placed by `actor_slot`; the members' rows are those five only (`command_rows`: top `fight`, `macro`, `run`; member `attack`, `technique`, `skill`, `item`, `defend`), escape and macros being RUN and MACR and the original having no auto. The technique, skill and item lists take their own widths by `list_kind`, the macro list stands in the main options' place. The action name window shows for a member's chosen command (`action_chosen`, by `actor_slot`) and an enemy's name in the first group window (`actor_slot` -1). A one-line message window is as wide as its words (144 to 304). The results go two lines a page (`result_page_lines` 2), the outcome over the first page, two cells wider than `loc_4624`'s window. The enemies' status icons follow the statuses table (`enemy_statuses` 1: none).
* The pages the original has no screen for are written here at 320x224, each in a window of its own over the menu: the Extras menu (`extras`: its rows in the options' window with the title, a settings row's help in the message window, the photosensitivity notice in the same window), macros (the list, then what the macro does, rows wrapping over two lines), combos, quests, codex, text log (12-pixel lines), options (label, value, three lines of help), controls (inside the options window), the name entry (portrait and question; the code draws the letter grid), the quest and text log overlays (the page frames its window on the overlay's slot) and the pause window at the middle of the screen. `--builtin` gives the comic panels' windows (`panels`, kept, with a cell's margins).
* Original pages: title, dialogue, field, inn, shop, field menu (ITEM, TECH, SKILL, EQUIP, STATE with ORDER, TALK, MACRO), the system menu (SAVE, MESSAGE, BTL SPD; BUTTONS as Controls), battle with COMD / MACR / RUN and the five commands. Extras (the Extras menu, C, from the title, the field and a battle's command menus; `entries`): flashing, auto-advance and text size, Options, Controls (listing the Extras action), the photosensitivity notice, the developer console, and Combos, Quests, Codex and Log, which the sample shows in Extras only when the field menu has them too, so they do not show (item 4). Elsewhere: the quest and text log overlays (Q, L), pause, sound test, name entry.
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

1. The original draws only the member choosing or acting (`loc_8684` writes one body; rows 15 to 20 are cleared after each action): a param that hides the other members would match it. The step aside goes by the slots' x (`step_aside` 1); with `step_gap` and `step_margin` 0 it moves no member in the command-phase captures.
2. Boxless text: the hold is one value, so the ending's four lines stay the prologue's 900 frames (the original shows them about 470 frames: a 56-frame fade, two 180-frame waits, a 56-frame fade); the gray-to-white fade is the window's fade in. The original's other boxless text is not dialogue in the import: the space travel place names, the title's intro crawl and the staff roll. The landscape stays up after the second screen through the opening's last waits and its warp to the Academy (about a second under the area banner, where the original is black), until the first line there clears it (`{pictures_clear}`, TEXT.md); a script command from the events import would take it down with the original's fade.
3. The field menu has no entry with choices under it: the original's STATE asks STATUS or ORDER (`Menu.$C4`), here ORDER is an entry of its own after STATE.
4. The Extras menu shows a field menu page (combos, quests, codex, log) only when the field menu has it, so with the original's entries those four are listed in `extras.json` but do not show (quests and the log still open with Q and L). The system menu is a field menu entry: the original opens it with Start, alone over the field.
5. The developer badge sits in the bottom left corner (`dev_badge_x` 4, `dev_badge_y` 430, its text at half size with `dev_scale_bitmap`), over the meseta box's corner in the field menu; in battle the battle layouts' place.
6. The status header's profession (row 5) and age (row 9, `??` for Alys and Rune): no member detail gives them (`profile`'s `kind` is the creature kind, `living`). The stat rows' labels are the text tables' (STRNGTH, not STRNGTH:); the original's six rows need the attribute rows first, which the sample's stat rows have.
7. The equip page's pieces read `CRMC-SWORD x1  (both hands)  (cannot wear)`; the list shows the name and count, the marks are cut (the cannot-wear one shows as dim). `Menu.$97`'s rows show only the stats that change, at most four.
8. The save list shows `System.$1`'s three rows and scrolls through the sample's eight slots (the original has three); the overwrite question names the slot's file (`ui.saves.overwrite` with `manual_0`).
9. The keeper's lines take the sample's values (`{0}` the store word, `ui.shop_kind.*` from the cartridge's Weapons, Armor and Tool; `{1}` the item; `{3}` the total) and its buying and selling moments (`confirm_buy` the original's confirm, `confirm_sell` its sell offer, `thanks_buy`, `thanks_sell`); the sell offer is three lines, one more than the message window shows, where the original scrolls the box. A shop's voice (`ui.shop.alt`, `ui.shop.special`) needs the area data's field (INTEGRATION.md item 61).
10. The name pad (name entry, macro name) at the menu's 8x8 letters (`pad_*`: a 24-pixel box, 16-pixel rows, cells the slot's width over 13); the import has no name entry (the original names no one), so only the macro name shows it.
11. The members at a victory: the animation import hides them from the last action through the outcome and its notices (the recording draws none, `step:notice`), and the battle-in slide hides the panel and the group names (`transition_playing`), as the original writes them after it. On the result screen and during the slide the battle param `party_figures` (`result_step || transition_playing ? 0 : 1`) leaves them out, the backdrop staying, as the original's result screen shows none. A lost battle's message returns by itself after 120 frames (`game_over_return_ms` 2003, `game_over_confirm` 0). In a vehicle battle COMD is the vehicle's attack and weapons (`command_rows.vehicle`: `attack`, `skills`); MACR and RUN stay the main options', and the original has no auto. The result's page arrow is `page_arrow` (`result_more`).
