# Dialogue and text import

`convert_text.py` turns the dialogue of Phantasy Star IV (USA) into the remake's text tables (`docs/data-import.md`, "Text tables"). The dialogue is the English text as shipped (TXT-002). The script reads the decompressed dialogue banks of a psiv-dump handoff. It writes a dialogue string table, a text table, a key map for the event-script converter, and the same text as a `tools/text` delivery. Everything it writes is game text. It goes to `source-material/import/text/`, which git ignores, and the script refuses an output folder that git tracks.

Python 3.10 or later, standard library only.

## How to run

```bash
R=PATH/TO/retranslation          # the project with ps4disasm/ and work/dialogue_full.json
python3 -I tools/import/convert_text.py \
	--dump ~/opencode/psiv-dump/out/handoff \
	--disasm $R/ps4disasm \
	--retranslation $R/work/dialogue_full.json \
	--names ~/Code/psiv-remake/source-material/extracted/names-usa.tsv \
	--force
```

Only `--dump` is required. Without `--disasm`, flags have numbers and no names, and `talk_gates` is empty. Without `--retranslation`, there is no Japanese reference. Without `--names`, there is no glossary. `--base-text` (default `game/data/text/en.json`) is the table whose `game.*` keys `en.json` keeps. `--out` defaults to `source-material/import/text`.

The script exits 1 on a glyph or control code it does not know. It prints `report.txt`: counts, every change it made to the text at segment edges, and branches that lead nowhere.

### Validate

```bash
T=source-material/import/text; C=$T/check
TT="python3 -I tools/text/cli.py"
$TT import --delivery $T/delivery --db $C/script.db --codes $T/codes.json \
	--reference $T/delivery_ja --reference-lang ja --portraits $T/portraits.txt
$TT export-strings --db $C/script.db --out $C/export_en.strings   # same lines as en.strings
$TT stats --db $C/script.db --out $C/stats.txt
$TT glyphs --glyphs game/data/text/glyphs_en.txt --strings $T/en.strings --text $T/en.json --db $C/script.db --lang en
$TT glossary validate --glossary $T/glossary_shipped.csv --out $C/glossary_validate.txt
$TT glossary mentions --glossary $T/glossary_shipped.csv --db $C/script.db --out $C/mentions.csv
$TT rename --db $C/script.db --glossary $T/glossary_shipped.csv --out $C/renames.csv
$TT typos --db $C/script.db --glossary $T/glossary_shipped.csv --out $C/typos.csv
$TT verify --db $C/script.db --glossary $T/glossary_shipped.csv --delivery $T/delivery --portraits $T/portraits.txt
```

To load the text in the game (`make -C game`), the check needs a whole game folder:

1. Copy `game/data` to a scratch folder.
2. Merge `en.json` with the placeholder's `area.*` and `desc.*` keys. Those keys point at the placeholder areas and battle data.
3. Put `en.strings` first and append the placeholder's strings that it lacks, because the placeholder scripts, actors and journal still use them.
4. Keep only `en` in `languages`.
5. Add every speaker ID to `actors`.
6. Add a check-only script that has one `say <speaker> @key` line for each `say` op in the key map, or `narrate @key` when the line has no speaker. Without this script, all 1,876 converted IDs are reported as unused. Those warnings stop the load before the scripts are compiled.
7. Run `game/build/game_cli --check SCRATCH --core core/data`.

## Where the text comes from

| Input | Used for |
|---|---|
| `dialogue/decompressed/DialogueTree1..43.bin` | The US dialogue, byte for byte |
| `charset.json` | Glyph codes to characters (`$00` space, `$01-$1A` A-Z, `$1B-$34` a-z, punctuation, `$40-$49` digits) |
| `assets_manifest.json` `portraits` | Portrait index to portrait ID |
| `dialogue/catalogue.json`, `maps/*.json` | Which map loads which tree, for `candidate_refs` |
| `ps4disasm/ps4.constants.asm` | `EventFlag_*` names |
| `ps4disasm/ps4.asm` `TalkOption_DialogueIDs` | Which flag picks which Talk message |
| `ps4disasm/script/dialogue N.asm` + `work/dialogue_full.json` | The Japanese reference |
| `names-usa.tsv` | Shipped names for the glossary |
| `ps4disasm/ps4.asm` `Win_TalkDialogue`, `HuntersGuildData` | The Talk command's own map and default; the guild's requests |
| The US ROM (`--rom`) | The keepers' lines, the guild's job titles and the battle words of `ROM_WORDS` |

The dump's `dialogue_decoded/` and `dialogue_plain/` are not used. They stop at the first `$FF` of each bank, so most trees hold only their first message. Its `constants.json` is not used either, because its ID tables overwrite each other.

The retranslation's English and its `script_translated.json` are not used for any English text. The scope keeps the shipped English, and the retranslation renames characters and techniques from the Japanese (for example "Rudy" and "Lyla" for Chaz and Alys). Its `ps4disasm` is a fork of the US disassembly. The script reads only its flag constants and the Talk table from it, plus its dialogue asm, which keeps the US message layout, to pair messages with the Japanese.

## Message model

A tree is one bank. A message is what the game's `GetDialogueByID` finds: it counts `$FF` bytes from the start of the bank, so message *n* follows the *n*-th `$FF`. A message index is a byte. Every bank ends with `$FF`, sometimes followed by a zero byte of padding, which is not a message.

A message becomes one or more **segments**. Each segment is one string, which a script shows with one `say`. A segment ends where the original gives control back to the script or takes a branch:

* `$F7` / `$FE` (close the window; the event resumes the text later)
* `$F5` (yes/no question)
* `$FA` after the first text (flag test in the middle of the text)

Trees 31 and 32 are the Talk command, which is party talk in the remake (FLD-072, `journal.json` `party_talk`). Their messages are cut into one **line** per portrait code instead, and each line has its speaker.

## Keys

| Key | What |
|---|---|
| `dlg.tNN.MMM.S` | Dialogue: tree NN, message MMM (decimal), segment S (from 1) |
| `talk.tNN.MMM.L` | Party talk: tree 31 or 32, Talk message MMM, line L |
| `job.<id>` | A Hunters' Guild request's title (`build_all.py` makes the jobs); `job.listing_pending` the row the board draws for a request not listed yet (GuildText_ListingPending, after the titles) |
| `speaker.<portrait id>` | Speaker name |
| `choice.yes`, `choice.no` | The yes/no answers the game needs, the cartridge's YES and NO (`loc_2AA126`, the menus' `ui.confirm.*`) |

The delivery's message ID is the key with its last dot replaced by a colon, for example `dlg.t05.014:2`. The delivery tree is `dlg.t05.014` and the index is the segment. `tools/text export-strings` with no prefix therefore writes exactly the dialogue and talk lines of `en.strings` (checked: 0 differing lines of 1,843).

## Control codes

| Original | Meaning | In the text | In the key map |
|---|---|---|---|
| `$FC` | Newline | `{br}` in the delivery, `\n` in `.strings` | |
| `$FD` | Arrow, wait for the player, clear the box | `{page}` | |
| `$F4 p` | Portrait p above the box | `{portrait:<id>}`; `p = 0` is `{portrait_off}`; a numbered portrait of a speaker who has an unnumbered one (`ArtNem_XeAThoulDialPortrait2`) is that speaker's expression, `{portrait:xe_a_thoul:2}` | The speaker of each `say` |
| `$F4 p pos` (trees 31, 32) | Portrait p at a position | Dropped: it starts a new line | `speaker`, `position` (left, center, right) |
| `$F9 n` | Pause n frames | `{wait:n}`, in frames at 60 Hz | |
| `$F2 0 w` | Show panel w | `{panel:w}` | |
| `$F2 1` / `$F2 2` | Hide the last panel / all panels | `{panel_hide:w}`, w the last panel up / `{panel_clear}` | |
| `$F2 3 n` / `$F2 4 n` | Sound n (two loaders) | `{sound:n}` / `{sound_alt:n}` | |
| `$F2 6` | Update palettes | `{palette}` | |
| `$F2 7`, `$F2 A`, `$F2 C` | Zio's eyes, the sabotage alarm, Elsydeon breaking | `{fx:zio_eyes_red}`, `{fx:sabotage_alarm}`, `{fx:elsydeon_breaks}` | |
| `$F2 8` / `$F2 9` | Pause / resume music | `{music_pause}` / `{music_resume}` | |
| `$F2 B f` | Set event flag f | Dropped | `set_flag` |
| `$F3` | The NPC keeps its facing | Dropped | `keep_facing` |
| `$F6 w` | Run event w | Dropped (always a message of its own) | `event` |
| `$FA f r` | If flag f is set, go to message +r | Dropped | `if_flag_goto`; after text it also cuts the segment, and `else: continue` means that the rest of the message follows |
| `$F5 y n` | Yes/no; 0 stays in this message | Dropped; cuts the segment | `ask` with `yes`/`no` as a message or `continue` (the next segment) |
| `$F7`, `$FE` | Close the window | Dropped; cuts the segment | `close_window` |
| `$FF` | End of message | | |

`{panel_hide:w}` names the panel it takes away: the last `{panel:w}` of the message still up, or past those the last panel the cutscene showing the message drew before it (`CODE_PANELS_UP`: Cutscene_PsycoWand's 86 and 87 before `t06:046`'s second part, Cutscene_MeetingRika's 51 and 52 before `t34:001`'s second part, Cutscene_DarkForce1Defeated's 146 and 147 before `t35:008`). A hide the converter cannot name stays `{panel_hide}` and is counted in `report.txt`; there is none.

The opening's prologue (`Event_GameStart`) is two screens of four messages, `$3A` to `$3D` and `$3E` to `$41` of tree 17, each one line that `RunText2` writes straight into plane A over a landscape, all four up together. Each screen is its first message's one four-line string (`dlg.t17.058.1`, `dlg.t17.062.1`, `PROLOGUE`), starting with `{narration}` (the sample's boxless narration window takes lines that start with it) and `{picture:prologue_bg}`, the landscape `convert_assets.py` draws as a picture; the other six messages are empty in the key map (`empty`, `joined_into` the first). The opening's script has no command to take the landscape down, so the next line shown, `dlg.t01.109.1` at Piata Academy (Event_PiataChazAlone), starts with `{pictures_clear}` (`AFTER_PROLOGUE`). `Cutscene_Ending`'s last four messages (`$12` to `$15` of tree 42, one line each that `RunText2` writes on the cleared planes before the staff roll, shown together) are joined the same way into `dlg.t42.018.1`, starting with `{narration:nowait}{panels_clear}` (`JOINED`).

Staging codes stay inline as control tags at their place, because when they happen depends on the page they are on. The event format passes unknown tags to the host as written. The event-script converter can lift `{panel:…}` and the sound tags into script commands by splitting a line at the tag. `codes.json` registers every tag for `tools/text import --codes`.

At the two ends of a segment, `{page}`, `{br}` and spaces are dropped, because a string table cannot hold them and a line ends after its last page anyway. That is 142 page codes and 13 trailing or leading spaces, listed in `report.txt`. Nothing else in the text changes: the spaces before line breaks, the doubled spaces and the typos are all kept.

Glyphs `$38`, `$3D` and `$3E` (a middle dot and the two curly double quotes in `charset.asm`) are unreadable in the dump's charset. The US dialogue uses none of them, and the script stops if one appears.

## keymap.json

```json
{
	"portraits": {"1": "chaz", ...},
	"talk_gates": [{"flag": 223, "flag_name": "EventFlag_KyraPicked", "talk_id": 49, "message": "t32:049"}, ...],
	"talk_default": "t31:000",
	"talk_area": {"map": "AngerTower_F2", "until": "EventFlag_AngerTowerEnd", "talk_id": 50, "message": "t32:050"},
	"guild_jobs": [{"id": "ranch_owner", "title": "job.ranch_owner", "available": "EventFlag_AlysFound",
		"accepted": "EventFlag_TheRanchOwner", "done": "EventFlag_MileSandWorm", "completed": "EventFlag_RanchOwnerFee",
		"missed": "EventFlag_Elsydeon"}, ...],
	"messages": {
		"t07:024": {"tree": 7, "index": 24, "hex_index": "$18",
			"keys": ["dlg.t07.024.1", "dlg.t07.024.2"],
			"ops": [{"op": "say", "key": "dlg.t07.024.1", "speaker": "dorin"},
				{"op": "ask", "yes": "continue", "no": "t07:025"},
				{"op": "say", "key": "dlg.t07.024.2", "speaker": "dorin"}]}
	}
}
```

Every message slot of every tree is listed, including empty ones (`"empty": true`) and messages with only logic (`keys` empty). `ops` lists what the message does, in order: `say`, `if_flag_goto` (`goto` is a message ref, or `self` when the offset is 0), `ask`, `close_window`, `event`, `keep_facing`, `set_flag`, and `tags` for codes left after the last text. Message refs are `tNN:MMM`. `hex_index` is the number the disassembly and the event code use. `talk_id` marks Talk messages. In `talk_gates`, the first listed flag that is set picks the Talk message; `talk_default` plays when none is (`Win_TalkDialogue`), and on the `talk_area` map, until its flag is set, its message beats the table. `guild_jobs` is `HuntersGuildData` per request: the flag that lists it, the accepted, done and fee flags, and the flag that closes it unaccepted (none for `EventFlag_GuildPlaceholder`, which is never set); the titles are read from the cartridge (`GUILD_TITLES`, the offset table after it).

A message with text or logic also has `turns` and `own_turn`: whether the talked-to object turns toward the leader before the message (`Interaction_ProcessDialogueTree`): the `$FA` flag tests that open a message are followed to the messages they lead to, and the first other byte decides (an event `$F6` or `$F3` does not turn, anything else does). `own_turn` is that decision for the message's own start, `turns` is `always`, `never` or `by_flag` over every message the flag tests can reach.

`tile_messages` holds the messages of examined map blocks (`Interaction_ChkTiles`), read from the cartridge: `table` maps a `Map_General_Var` to `[block id, message address]` rows and `messages` maps an address (six hex digits) to its `keys` and `ops`. Their text keys are `tile.<address>.<k>` in `en.strings`; the delivery has no records for them.

`candidate_refs` lists map objects (`sub_id`) and interaction areas (`interaction_index`) whose number falls inside the tree that the map loads. **This list is not verified.** About half of these refs point at empty messages, so these fields are not always message indices. The list is only a lead for the map and event converters, and the delivery's `map` and `trigger` stay `null`.

## Speakers

The original shows a portrait and no name. The speaker IDs come from the portrait labels (`ArtNem_<Name>DialPortrait`). Two labels repeat (Esper, Esper Chief), and both indices of a repeated label share one ID. The display names in `SPEAKER_NAMES` are the remake's. They are spelled as the US script and the US enemy name table spell them (D-Elm-Lars, Xe-A-Thoul, Re-Faze). Names for minor characters are plain role names ("Receptionist", "Student", "Boy", "Priest", "Bishop"). These names need a review; they are not shipped text.

A segment's speaker is the portrait shown when its text starts. A portrait carries over a `$F5` or a mid-text `$FA` but not a `$F7`. 971 of 1,843 lines have no portrait. Those are field NPCs and signs, and the key map gives them `speaker: null`. The original does not record who they are; the map object that talks is the only lead.

## en.json

The menu, title, system and keeper words (`ui.json`, the `game.*` words above, the staff roll) are read from the USA cartridge's bytes at the labels' addresses (`LABEL_ROM`, `TITLE_TEXT`, `CREDIT_NAMES`, `CREDIT_HEADERS`, the keepers' and battle words' addresses) in the window, dialogue and credits charsets, so they are the cartridge's whatever disassembly `--disasm` names; the retranslation's rewrites thirteen of them (the title's intro lines, Discard's three, STATE's label, the travel message). `en.json` keeps the `game.*` keys of `--base-text`, the remake's own engine messages, and gives the cartridge's words to those it has (`GAME_WORDS`, `GAME_KEEPER_WORDS`): a chest's money (`{0} meseta procured!`, the chest window's line), a chest's item (`{1} is procured!`, the name without the count, `loc_2AA73A`) and a chest opened again (`It is already open.`, `loc_2AA70A`), the inn's price question and its refusal. `ui.json` also gives the travel refusals (`game.refuse.not_dungeon`, `no_way_out`, `no_town`) Win_ItemTeleportMsg's refusal (`loc_2AA8BC`), as the original refuses a travel item or technique, and `ui.travel.leaving` its first message (`loc_2AA896`) before the trip; the title's intro lines are `ui.title.intro.0`-`7` (TitleText); the speed selectors' questions are `ui.options.text_speed_prompt` and `ui.options.battle_speed_prompt` (`loc_2AA55E`, `loc_2AA574`), their line's ends `ui.system.speed_fast` and `ui.system.speed_slow` and its digits the five levels' names (`ui.text_speed.1`-`5`, `ui.battle_speed.1`-`5`; `loc_2AA53E`), BUTTONS `ui.system.row.controls`; an item used up to no effect says the cartridge's `{0} is used!` and `But nothing happened.` (`game.no_effect_used`; the battle log's `ui.battle.log.no_effect_used` the second line alone; `loc_2AA0FC`); a chest's opening line is `game.chest_opened.chest` and `.box` (the container's word, `loc_2AA71E`, `loc_2AA724`, before `loc_2AA728`), `game.chest_opened` the chest's; a keeper's goodbye is its voice's `farewell`, an inn's price question its `confirm` and its too-little-money line its `cannot_afford`. `build_all.py` lays them over the placeholder's table. Area names come from `convert_maps.py` (its `area_names.json`). The item and equipment descriptions are `desc.*` keys of the battle import (`convert_battle.py`, `InventoryDescriptions`), since they need its ids.

## Japanese reference

`delivery_ja/` holds the Japanese original for the same message IDs, for `tools/text import --reference` (TXT-032). The retranslation's dialogue asm keeps the US message layout, and its `dialogue_full.json` pairs that English with the Japanese. The script matches the asm text of each US message to an entry (1,634 at the same stream and index, 4 by unique text, 133 unmatched). It then cuts the Japanese with the same rules. It keeps the Japanese only when it has as many segments as the English (it differs in 3 messages). Result: 1,683 of 1,843 strings. In the Talk trees, the character after each Japanese portrait code is the portrait position byte read as a glyph, and the script drops it.

The decode was cross-checked against the retranslation's own US column. 1,007 of 1,026 messages match word for word. The 19 that differ are mispaired in that column: the Japanese and the asm English agree with the decoded US message, and the column holds another message's text.

The Japanese original pages differently from the US text. As a `ja.strings` beside the English, `event_cli strings check` reports 872 lines whose `{page}` or `{portrait}` tags differ. So the reference can feed the database (TXT-032) but cannot ship as the Japanese table unless someone reflows it.

## Glossary

`glossary_shipped.csv` lists 469 shipped names from `names-usa.tsv`: enemies, skills and combination attacks, items, and places. Duplicates and `NOTHING` are left out. Every entry is **kept** (restored equals shipped). Restored names belong to the battle and names import and need sign-off. The file is there so the review tools can run: it validates with no errors (229 warnings, mostly names exactly at the 10-character cap). `mentions` finds 636 mentions in the dialogue, mostly place names and Zio. With every name kept, `rename` proposes nothing. Techniques are missing because `names-usa.tsv` has no technique table.

The dialogue already spells some names in full where the name tables cut them (for example "Eclipse Torch" in the dialogue, `ECLPSTORCH` in the item table). A full name typed out in the dialogue is no mention of the shipped name, so the rename pass leaves it as literal text. The event check for typed-out glossary names will flag those lines once that name is restored. The rename review has to handle them by hand.

## Counts

| | |
|---|---|
| Trees | 43 |
| Message slots | 2,736 (1,098 empty) |
| Messages with text | 1,565, plus 73 with logic only |
| Dialogue strings | 1,664: 1,670 lines, the prologue's eight joined into two |
| Party talk lines | 173 (trees 31 and 32) |
| Strings in all | 1,837 (1,843 before the prologue's join): 9,902 display lines, 40,824 words, 214,819 characters |
| Speakers | 33 used of 36 portrait IDs |
| Codes in the text | `page` 4,268, `br` 3,798, `portrait` 2,002, `portrait_off` 58, `panel` 165, `panel_hide` 35, `panel_clear` 7, `picture` 2, `pictures_clear` 1, `sound` 35, `sound_alt` 14, `wait` 73, `palette` 4, `fx` 3, `music_pause` 1, `music_resume` 1 |
| Logic in the key map | `if_flag_goto` 522, `close_window` 130, `event` 69, `keep_facing` 33, `ask` 27, `set_flag` 1 |
| Longest display line | 32 characters (33 in the data, `REFLOW`) |

TXT-006 estimates about 2,170 dialogue messages. The retranslation's `dialogue_full.json` also has 2,170 entries, but 498 of them are uncompressed strings outside the banks, such as copies of the name tables. The US banks hold 1,638 non-empty messages.

## Validation results

* `tools/text import` with the codes, the Japanese reference and the portrait list: valid. 160 IDs have no Japanese.
* `export-strings`: the same 1,843 lines as `en.strings`.
* `glyphs` against `game/data/text/glyphs_en.txt`: no character is missing. The US script uses 70 characters, all ASCII.
* `glossary validate`: 0 errors. `rename`: 0 rows. `typos`: 35 candidates (16 doubled words, 13 doubled spaces, 5 missing spaces after punctuation, 1 space before punctuation), not applied. `verify`: PASS.
* `game_cli --check` with the scratch folder above: `OK: no problems`, 1,991 dialogue strings loaded.

## Gaps

* **Japanese**: 160 strings have none, and the Japanese pagination does not match the English.
* **Map and event links**: `candidate_refs` is unverified. Event numbers (`$F6`) are numbers only. They reach 147 while `run_events.json` lists 128 handlers, so they index another table, and no name is given.
* **Talk gates**: they come from the retranslation's disassembly fork. Checked on the cartridge with the capture harness (flags poked in `Event_Flags`, then the Talk command): no flag set plays `t31:000`, the flags after the principal's meeting play `t31:002`, and `EventFlag_Reunion` with `EventFlag_DemiPicked` plays `t32:047` (the pick beats the reunion, as the table's order says). The cartridge shows every line of a message whoever is in the party; the remake leaves out the lines of members not in it.
* **Speaker names** for portrait-less lines: unknown. The display names are proposals.
* **Branch past the end**: `t27:053` tests `EventFlag_Elsydeon` and jumps to message 59 of a 59-message tree. The original would read past the bank there.
* **Not imported**: menus, battle messages, location names, item and technique names (the battle and maps converters own those), the title and ending text, and the credits. These live outside the dialogue banks.
* **Line layout**: line breaks are as in the data, except `REFLOW`: `dlg.t15.038.1` is the one line wider than the 32-cell box (33 characters), and "sense" moves to the next box.

## Menu words

`ui.json` (with `--disasm`) gives the sample's `ui.*` keys the words the cartridge's windows print: the field menu's ITEM, EQUIP, STATUS, ORDER and MACRO, YES and NO (also the inn's rest and leave), the title's CONTINUE, START and ERASE DATA, the field menu's TECH, SKILL, STATE and TALK (`ui.menu.tab.techniques`, `.skills`, `.state`, `.party_talk`), money as `{0} MST`, `EX {0}`, the status screen's STRNGTH, MENTAL, AGILITY, DEXTRTY and DFS POW, and the battle's ATTACK, TECH, SKILL and ITEM (`UI_WORDS`: label, string, template, read from the labels' `dc.b` text with the `vwf_menu*` options off). With `--rom` it also reads the battle words the retranslation's disassembly rewrote outside any option straight from the cartridge at the address their `loc_` label names (`ROM_WORDS`, `ROM_PAIRS`): the main options COMD, MACR and RUN each round opens on (`ui.battle.top.fight`, `.macro`, `.run`; MACR and RUN are also the macro and escape commands), DEFENSE, `Each got {0} EXP` and `{0} meseta!`. The shop's lowercase buy and sell come from the window's tile map and the title's PRESS START BUTTON (`ui.title.press_start`) from its art, not a string (`TILE_WORDS`). `build_all.py` lays them over the placeholder's table. The terminal's log lines (`ui.battle.log.*`, such as a member's defeat, " defeated...!" on the cartridge) are left alone, since `game_cli` prints them and the playthroughs read them. The sample keys the original has a word for get it in its uppercase (`UPPER_WORDS`: SAVE for the save tab and prompt, CONTINUE for the load list, DEFENSE for the defend command, which is an icon in the original); the ones it has none for are written in that style (`STYLE_WORDS`: COMBOS, AUTO, LOAD).

## Shop and inn keepers

With `--rom`, `ui.json` also holds the keepers' lines `Win_ShopMessage` prints, read from the cartridge in the dialogue charset (`KEEPER_FIRST`; `$FC` and `$FD` become new lines, but a welcome of two boxes splits at its `$FD`). The code prints a value between two strings in some lines; the key holds both parts around a parameter. Keys, for the sample's shop and inn screens:

| Prefix | Who |
|---|---|
| `ui.inn.*`, `ui.inn.alt.*` | The two inn voices (`loc_68112`'s first byte per inn): `welcome`, `offer` (`{0}` the price), `no_money`, `rested`, `thanks`, `declined`. `ui.inn.cost` is `offer` too |
| `ui.shop.*`, `ui.shop.alt.*` | The two shop voices (`loc_68136`'s first byte per shop): `welcome` (`{0}` the store word), `confirm` (`{1}` the item), `bought`, `buy_declined`, `anything_else`, `bag_full`, `no_money`, `buy_more`, `sell_what`, `sell_offer` (`{1}` the item, `{3}` the price), `sold`, `sell_declined`, `nothing_to_sell`, `cannot_sell`, `goodbye`, numbered as the sample's keeper lines (`{0}` the store word, `{1}` the item, `{3}` the total); `confirm_buy` is `confirm`, `confirm_sell` `sell_offer`, `thanks_buy` `bought`, `thanks_sell` `sold`, `cannot_afford` `no_money`, `list_sell` `sell_what` (the sell list's line) and `declined_sell` `sell_declined` too, and `ui.shop_kind.weapon`, `.armor`, `.tool` are the store words |
| `ui.shop.special.*` | The Bayamare gift store's lines (the tables' fourth entries): the same lines but `welcome`, and the two special shops' own welcomes, `welcome_cake` and `welcome_gift` (its first box; `welcome_gift_mode` the box after the `$FD`) |
| `ui.shop.cake.*`, `ui.shop.gift.*` | The two special shops' prefixes (`Win_ShopMessage`'s `loc_65F4A`): the cake shop's lines are `ui.shop.alt`'s (the tables' third entries point at the alt keeper's), the gift store's `ui.shop.special`'s, each with its own `welcome`; the gift store's welcome is two boxes, the second its `mode` line over BUY / SELL, as the alt shop's |
| `ui.shop.store.weapon`, `.armor`, `.tool` | The store words the welcome names (`loc_68198`) |

Which voice and store word each shop and inn uses is in the maps import's `meta/extras.json` (`keepers`: the rest point or shop id, `lines` the key prefix, `store` or `welcome`); the area format has no field for it. The cartridge's item descriptions (the shop's box under the stock list) are the battle import's `desc.*` keys.
