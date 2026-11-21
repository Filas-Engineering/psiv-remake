# Event script import

`convert_events.py` turns the logic of Phantasy Star IV (USA) into the remake's event scripts (`events/FORMAT.md`). It converts two things:

* The dialogue's own logic, which `convert_text.py` left in its key map: flag branches, yes/no questions, flag sets and event calls.
* The event, cutscene and run-event handlers of the disassembly. These are 68000 code, not a table. The script reads them one instruction at a time and keeps what a script can say.

It writes scripts, the flags and actors for `game.json`, and proposed hooks for the converted areas. Everything goes to `source-material/import/events/`, which git ignores. The script refuses an output folder that git tracks.

Python 3.10 or later, standard library only.

## How to run

```bash
D=PATH/TO/ps4disasm
python3 -I tools/import/convert_events.py \
	--dump ~/opencode/psiv-dump --disasm $D \
	--rom ~/ps4-sega/psivrecomp/rom/psiv.bin \
	--force
```

`--dump` (the psiv-dump checkout) and `--disasm` are required. Run `convert_text.py`, `convert_maps.py` and `convert_battle.py` first. Their default output folders are the defaults of `--text`, `--areas` and `--core`. Without `--rom`, the script does not know which maps poll which run-event. The handlers' dialogue trees then come only from messages and interaction areas. `--areas` pointing at a missing folder gives scripts with no area references: no warps, no NPC or interaction events.

| Output | What |
|---|---|
| `events/*.ev` | The scripts: `msg_tNN.ev` and `talk_tNN.ev` (one per dialogue tree), `handlers.ev`, `cutscenes.ev`, `run_events.ev`, `fragments.ev`, `npcs.ev`, `spots.ev`, `party_talk.ev` |
| `game_events.json` | `events` (paths for `game.json`, as `events/import/<file>.ev`), `flags`, `actors`, `audio` (for `presentation.audio`) |
| `hooks.json` | `hooks`: interact hooks per area that start the NPC and interaction events. `not_placed`: the ones with no valid cell. `markers_needed`: markers the warps need. `run_events`: for each run-event trigger, the events it starts and the areas that poll it |
| `entries.txt` | Events that no event calls, for `event_cli lint --entries` |
| `report.txt` | Counts, and every `NOTE` kind with its count |

### Validate

`--scratch DIR` also builds a game folder for `game_cli --check`. It copies `--game-data` (default: the battle import's `source-material/import/game`), then adds:

* The converted areas, with the original's start.
* The text tables: `en.strings` from the text import, plus the placeholder lines it lacks. `en.json` with the text import's keys and the area names. Only `en` stays in `languages`.
* These scripts, flags, actors and audio ids.

`--scratch-hooks` also writes `hooks.json`'s hooks into the scratch copies of the areas. Two things are changed in the scratch only:

* The text import's `speaker.<character>` strings are dropped. With the battle import's characters, no actor has those IDs, so the strict check would report them as unused.
* Chest items and shop stock that the battle import lacks (key items) are dropped, so the data loads.

```bash
SP=SCRATCH; S=$SP/game; E=source-material/import/events
python3 -I tools/import/convert_events.py --dump ~/opencode/psiv-dump --disasm $D --rom ROM --force --scratch $S --scratch-hooks
events/build/event_cli check $E/events/*.ev
game/build/game_cli --data $S --registry > $SP/reg.txt
game/build/game_cli --data $S --used > $SP/used.txt
events/build/event_cli check --strict --registry $SP/reg.txt --used $SP/used.txt --table $S/text/en.strings $S/events/*.ev $S/events/import/*.ev
events/build/event_cli strings check --used $SP/used.txt --table $S/text/en.strings $S/events/*.ev $S/events/import/*.ev
events/build/event_cli lint --entries $E/entries.txt $E/events/*.ev
game/build/game_cli --check $S
# The scripts without the converted areas:
python3 -I tools/import/convert_events.py --dump ~/opencode/psiv-dump --disasm $D --rom ROM --areas $SP/none --out $SP/events --force --scratch $SP/game_noareas
game/build/game_cli --check $SP/game_noareas
```

Results:

* `event_cli check`: ok, 50 files, 3,528 events.
* Strict check, with the registry `game_cli` builds from the scratch (converted areas and their markers included), the game's string IDs and the string table: ok.
* `strings check`: 0 findings.
* `lint`: 49 warnings, all flag questions. 26 flags are read and never set by a script; the game or a chest sets them, or the setting code was not converted. 23 flags are set and never read by a script.
* `game_cli --check` with the converted areas and hooks: 58 problems, all in the area data. 49 areas cannot be reached through exits from the start, because travel between planets is an event in the original. 6 areas have no way in. 3 chests have no reachable floor beside them. None of the problems is in the scripts, flags, actors or text. The scripts are compiled and checked in this run.
* `game_cli --check` without the converted areas: `OK: no problems`.
* `event_cli run` on every one of the 1,760 non-message events: each finishes, with no runtime error.

## Names

| Original | Script name |
|---|---|
| Message *MMM* of tree *NN*, part *P* (split at `$F7`/`$FE`) | `msg.tNN.MMM`, then `msg.tNN.MMM.pP` for P ≥ 2. Talk trees 31 and 32: `talk.tNN.MMM` |
| `EventPtrs` entry `Event_X` | `evt.x` (snake case) |
| `CutscenePtrs` entry `Cutscene_X` (Event_Index with bit 15) | `cut.x` |
| `RunEventsJmpTbl` entry `RunEvent_X` | `run.x` |
| Code that handlers call or jump into (`loc_XXXXX`) | `frag.loc_xxxxx` |
| Map object *n* of an area (talk to an NPC) | `npc.<area>.<n>` |
| Interaction area *n* of an area | `spot.<area>.<n>` |
| The Talk command | `party_talk` |
| `EventFlag_X` | `story.x`; an unnamed one is `story.flag_NN` |
| `TempEveFlag_X` | `temp.x` |
| Chest flag *n* | `chest.NN` (hex), as `convert_maps.py` names chest flags |
| `MusicID_X`, `SFXID_X` | `music.x`, `sfx.x` |
| Item | The battle import's id, matched by name (`ItemID_LthrShield` is `lthrshield`) |
| Character | `chaz` … `seth` (CharID order) |
| Boss battle *n* (`Event_Battle_Index`) | `boss_NN` |
| Speaker portrait | The text import's speaker ID. Characters are not listed as actors |

Message and Talk events and cutscenes are `skippable`; the others are `unskippable`.

Two flags are the converter's own. `ui.answered_yes` records every yes/no answer (`ask … into`), because handlers test the answer after the dialogue (`Yes_No_Option`). `import.unknown_condition` is never set. It stands in for a condition that scripts cannot test (see below).

## Dialogue logic (key map ops)

| Key map op | Original | Script |
|---|---|---|
| `say` | Text | `say <speaker> @key`, or `narrate @key` without a portrait |
| `if_flag_goto` | `$FA f r` | `if story.x` / `call msg.…` / `return` / `end`. The original jumps and never comes back; a call followed by a return does the same |
| `ask` | `$F5 y n` | `ask @key into ui.answered_yes`, with `yes` and `no` sections that call the other message and return. `continue` is the code after `end`. The question is the segment just before the `$F5`, which turns from a `say` into the `ask` prompt, so its speaker is not named |
| `set_flag` | `$F2 B f` | `set story.x` |
| `event` | `$F6 w` | `call evt.…` or `call cut.…` |
| `close_window` | `$F7`, `$FE` | Starts the next part event. Talking to someone shows only part 1, as in the original. A handler shows the later parts with `Event_RunDialogue` |
| `keep_facing` | `$F3` | `NOTE(presentation)` |
| `tags` | Staging codes after the last text | `NOTE(presentation)` |

Staging codes inside a text (`{panel:…}`, `{sound:…}` and the others) stay in the string as control tags, as `convert_text.py` wrote them.

`party_talk` is the Talk command: an `if` / `else if` chain over `talk_gates`, in table order, calling the first message whose flag is set. `journal.json`'s `party_talk` sets are the remake's place for this. The event keeps the strings used and the logic in one place until someone writes those sets.

## Handlers (disassembly)

A handler is the code from its label to the next handler label, or to the next named label that is not a `loc_`. The script follows it line by line. It tracks the immediate values in the data registers, the condition the last test left, the current dialogue tree and the dialogue cursor.

| Construct | Script |
|---|---|
| `moveq/move #flag, d0` + `jsr/jmp EventFlags_Set`, `EventFlags_Clear`, `ChestFlags_Set`, `TempEveFlags_Set/Clear` | `set` / `clear` |
| `jsr EventFlags_Test` (also chest and temp flags), then `bne` / `beq` | `if flag` / `if not flag` with `goto` (local label) or `call` + `return` (another handler) |
| `TempEveFlags_Toggle` | `if f` / `clear f` / `else` / `set f` / `end` |
| `tst.b (Yes_No_Option)`, then `beq` / `bne` | `if ui.answered_yes` / `if not ui.answered_yes` |
| `Event_GetAndRunDialogue[2-5]` with `d0` = *n* | `call msg.tTT.nnn`, where TT is the current tree |
| `Event_RunDialogue[2-5]`, `RunText[2,3]` | `call` the next part of the cursor's message. If that message has no such part, but exactly one message its branches reach does, that message is used, with a NOTE |
| `GetDialogueByID` | Moves the cursor without showing anything |
| `move.l #DialogueTreeN, d0` + `DialogueTreesToRAM` | Current tree = N |
| `move.b #MusicID_X, (Sound_Index)` | `music play music.x` |
| `move.b #SFXID_X, (Sound_Index)` | `sound sfx.x nowait` |
| `move.b #Sound_Stop…, (Sound_Index)` | `music stop` |
| `move.b #n, (Event_Battle_Index)` + `bset #3, (Routine_Exit_Flags)` | `battle boss_NN` / `win` / `end`. No `lose` or `flee` section: a lost boss battle is a game over, as in the original |
| `move.w #n, (Event_Index)` | `call` that handler (bit 15: a cutscene) |
| `Event_AddMacro` with a CharID; `move.b #CharID_X, (Current_Party_Slot_N)` | `party add x`, once per event |
| `loc_5A6E8` with `d0` = character, `d1` = -1 / a character | `party remove x` / `party remove x` + `party add y` |
| `GetFreeInventorySlot` + `move.b #ItemID_X, (a0)` | `give x` |
| `GetItem` + `clr.b (a0)` | `take x` |
| `move.w #MapID_X, (Field_Map_Index)` + `Map_Start_X_Pos` / `Map_Start_Y_Pos` | `warp <area> <marker>`. The cell is (x / 2, y / 2 + 1), as `convert_maps.py` computes cells. The marker is the area's marker on that cell or a cell next to it |
| `RecoverStats` | `rest` (a free heal) |
| `Pal_FadeIn` / `PalFadeOut_ClrSpriteTbl` | `fade in` / `fade out` |
| `DoMainUpdatesLoop`, `DoMapUpdateLoop`, `VInt_PrepareLoop` and the other frame loops with `d0` = *n* | `wait` (*n* + 1) / 60 s |
| `rts` | `return` |
| `jsr`, `bsr` to a `loc_` label in the event code | `call frag.loc_…`; the fragment is converted too |
| `jmp`, `bra` to a forward local label | `goto` |
| `jmp`, `bra` to another handler | `call` + `return` |
| Branch back (`bra -`, `dbf`) | Dropped with `NOTE(loop)`. These loops wait for an animation or count frames |
| Conditional branch on anything else (positions, RNG, money, objects, party, items) | `NOTE(branch)` naming the test, then `if import.unknown_condition` / `goto`. The flag is never set, so the branch is not taken, but the code it leads to stays in the script |
| Drawing, VRAM, decompression, sprite, camera-scroll and object-update routines (`VInt_Prepare`, `NemDecomp`, `Field_*`, `FieldObj_*`, …) | Nothing (counted as `engine calls dropped`) |
| `Event_UpdateObjFacing`, `Event_MoveCharacter`, `Event_MoveObject`, `Event_MoveCamera`, `Panel_Create`, `Panel_Destroy*`, `RefreshMap`, palette effects, object removal | `NOTE(face|move|camera|panel|map|palette|hide)`. The original's objects are RAM slots with no actor ids, and no cameras or panel layouts exist for them |
| `addi/subi … (Current_Money)` | `NOTE(money)`. No script command changes money |
| Writes of `ItemID_X` to a character's equipment | `NOTE(equipment)` |
| `move.b #…, (Saved_Sound_Index)` | `NOTE(audio)`: the area's music changes |
| A call to an event that has no script command left | `NOTE(empty)`; a conditional call to one becomes `if … return` |
| A call that would call back into its caller | `NOTE(cycle)` |
| Anything else called | `NOTE(call)` |

Which tree a handler reads its messages from: the trees of the messages whose `$F6` starts it, of the maps whose interaction areas start it, and of the maps that poll the run-event that starts it. The most common one wins. `report.txt` lists the 15 handlers that more than one tree starts.

## NPCs and interaction areas

`convert_maps.py` keeps the original's map objects and interaction areas in `areas/meta/extras.json`, and its areas have no hooks. This script writes one event per object whose dialogue byte (`dialogue_id`, the object record's fourth byte) names a non-empty message in the area's tree, and one per interaction area:

| Interaction type | Script |
|---|---|
| Dialogue (0) | `call msg.…` from the world's shared tree, as `Interaction_DisplayDialogue` picks it: tree 28 on Motavia (29 for message `$7F` and up), tree 30 elsewhere |
| Event (2) | `call` the handler that `Interaction_EventIndexes` names |
| Battle (6) | `battle boss_NN` |
| Item, money | NOTE: the maps import places found items |

An interaction area with a flag sets it first and gets that flag as its hook's `block_flag`, as `InteractionAreas_InRange` does (test and set).

`hooks.json` puts each hook on a cell the data check accepts. An NPC uses its own cell. An interaction area uses a cell of its range box (`XYRangeJmpTbl`), walls first. A floor cell is taken only if every exit and object that could be reached before can still be reached. Stepping on an exit leaves the area, so a path never runs through an exit. 1,213 hooks are placed and 259 have no such cell. The hooks are a proposal for the maps import, which owns the area files.

## Coverage

| | Converted | Left |
|---|---|---|
| Message slots | 1,638 with text or logic, as 1,768 part events (1,843 lines; 522 flag branches, 27 questions, 69 event calls, 1 flag set) | 1,098 empty slots. 1 branch past the end of its tree (`t27:053`) |
| `EventPtrs` handlers | 153 of 161 | 8 do nothing |
| Cutscenes | 33 of 33 | |
| Run-event triggers | 97 of 106 | 9 null entries |
| Fragments | 4 with commands | 34 others hold only drawing |
| NPC talk events | 833 | 116 objects name an empty message (doors, decorations and the like) |
| Interaction area events | 639 | |
| Handler instructions read | 14,870 | |
| Dialogue shown by handlers | 327 calls | 27 NOTEs: 9 messages an object names at run time, 3 in handlers with no known tree, 3 continuations of those, 12 parts missing from the assumed tree |
| Battles | 28 | |
| Party changes | 11 joins, 8 leaves | 10 NOTEs (slot reorders, slots emptied) |
| Items | 3 taken | 12 key items (no battle import id), 23 equipment changes |
| Warps | 18 to an existing marker | 26 need a marker (`markers_needed`) |
| Flags | 194, plus 10 chest flags the areas declare | |
| Actors | 22 speakers that are not characters | |

NOTE counts from `report.txt`: branch 521, panel 239, face 200, move 137, loop 99, call 81, palette 62, map 54, camera 52, presentation 36, hide 35, audio 32, dialogue 28, warp 26, equipment 23, item 12, party 10, money 7, flag 6.

## What is lost

* **Presentation.** Moves, turns, camera moves, panels and palette effects are NOTE comments. The original's actors are RAM object slots, and its panels are art indices. Neither has an id the registry can list.
* **Conditions on anything but flags and the yes/no answer.** These are positions (run-event triggers check the leader's cell), the RNG (the Mile sand worm), money, items held, party members and object state. Each is a `NOTE(branch)` behind `import.unknown_condition`, so it reads as not taken. A run-event trigger therefore fires anywhere in its area. `hooks.json`'s `run_events` lists the areas that poll each trigger. The cell ranges are in the NOTEs.
* **Money.** The format has no money command: 7 NOTEs, including the 50,000-meseta bail and the 500-meseta penguin.
* **Key items.** The battle import has no key items (Alshline, Eclipse Torch, Land Rover and the others), so giving and taking them are NOTEs.
* **Equipment set by events** (Rune's starting gear): NOTEs.
* **Map music changes** (`Saved_Sound_Index`): NOTEs.
* **Messages an object names at run time** (`dialogue_id(a4)` of a scripted NPC): NOTEs.
* **Branch targets in a dialogue that a handler continues.** The cursor follows the message the handler started. If that message branched, the later parts come from the one message its branches reach with that part, or a NOTE is written.
* **Loops** in handlers: dropped. All of them wait for an animation or count frames.
* **Speakers of questions.** An `ask` has no speaker.
* **Boss battle results.** A `win` section is empty. The original runs its after-battle code as a separate run-event on the next field frame (`run.*_defeated`), and that is converted on its own.

## Gaps for the other imports

* **Maps:** add the markers in `hooks.json` `markers_needed` (named `spawn_<x>_<y>`, the maps import's own scheme), and the converter turns those warps into real ones. Merge or adapt `hooks.json` `hooks`. Hook the run-event triggers (`run_events`) with step or flag hooks once their cell ranges are decoded. The area graph problems of the full check belong here too.
* **Battle:** key items, so `give` / `take` and the key-item chests work.
* **Text:** with the battle import's characters, `speaker.<character>` strings are never used. The scratch drops them. The text import should leave them out once the battle import ships.
