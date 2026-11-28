# Event script import

`convert_events.py` turns the logic of Phantasy Star IV (USA) into the remake's event scripts (`events/FORMAT.md`). It converts two things:

* The dialogue's own logic, which `convert_text.py` left in its key map: flag branches, yes/no questions, flag sets and event calls.
* The event, cutscene and run-event handlers of the disassembly. These are 68000 code, not a table. The script reads them one instruction at a time and keeps what a script can say.

It writes scripts, the flags, actors and vehicles for `game.json`, and hooks for the converted areas: the run-event triggers and the new game's opening (`run_hooks`), and a proposed placement of the talk points, which the maps import owns. Everything goes to `source-material/import/events/`, which git ignores. The script refuses an output folder that git tracks.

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
| `events/*.ev` | The scripts: `msg_tNN.ev` and `talk_tNN.ev` (one per dialogue tree), `handlers.ev`, `cutscenes.ev`, `run_events.ev`, `fragments.ev`, `npcs.ev`, `spots.ev`, `party_talk.ev`, the area music rules in `game.json` (see [Music rules](#music-rules)) |
| `game_events.json` | `events` (paths for `game.json`, as `events/import/<file>.ev`), `flags`, `actors`, `audio` (for `presentation.audio`), `portraits` (for `presentation.portraits`: the shop window's keepers, `ShopPortrGroup_Innkeepers` and `ShopPortrGroup_Shopkeepers`, which no line names), `music` (for `presentation.music`: each event battle's track from `EventBattleMusicData`, by `boss_NN`, and Cybernetic Carnival for every vehicle encounter), `vehicles` (field rules for the vehicles the scripts give), `blank_area` (the black scenes' area, see [Black scenes](#black-scenes)) |
| `hooks.json` | `run_hooks`: per area, the hooks that start the run-event triggers, the music rules and, in the start area, the new game's opening (see [Run-event triggers](#run-event-triggers)). `hooks`: interact hooks per area that start the NPC and interaction events, a proposal the maps import replaces with its own (same ids). `not_placed`: the ones with no valid cell. `markers_needed`: markers the warps need. `run_events`: for each run-event trigger, the events it starts and the areas that poll it. `exit_sounds`: per area, the exits that play the stairs sound (see [Exit sounds](#exit-sounds)). `pictures_needed`: the panels the handlers draw from code that no text tag names, so the asset import has no picture for them. `music_waiting`: the music rules that wait for the engine |
| `entries.txt` | Events that no event calls, for `event_cli lint --entries` |
| `report.txt` | Counts, every `NOTE` kind with its count, and the run-event triggers left without a hook |

### Validate

`build_all.py` builds and checks the whole game with these scripts in it ([INTEGRATION.md](INTEGRATION.md)). `--scratch DIR` also builds a game folder for `game_cli --check` on its own. It copies `--game-data` (default: the battle import's `source-material/import/game`), then adds:

* The converted areas, with the original's start.
* The text tables: `en.strings` from the text import, plus the placeholder lines it lacks. `en.json` with the text import's keys and the area names. Only `en` stays in `languages`.
* These scripts, flags, actors, audio ids and vehicles.

`--scratch-hooks` also writes `hooks.json`'s hooks and run hooks into the scratch copies of the areas (`build_all.py` does not use it: the maps import places the talk points). Two things are changed in the scratch only:

* The text import's `speaker.<character>` strings are dropped. With the battle import's characters, no actor has those IDs, so the strict check would report them as unused.
* Chest items and shop stock that the battle import lacks are dropped, so the data loads. The battle import now lists the key items, so none is dropped.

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

Results, on `build_all.py`'s `game_full` (the four imports merged, no placeholder content):

* `event_cli check`: ok, 53 files, 3,535 events.
* Strict check, with the registry and the string IDs `game_cli` builds from `game_full`, and its string table, over these scripts and the maps import's `maps.ev`: ok, 51 files, 3,527 events.
* `strings check`: 0 findings.
* `lint`: 49 warnings, all flag questions: flags read and never set by a script (the game, a chest or code that was not converted sets them) or set and never read.
* `game_cli --check game_full`: `OK: no problems`.
* `event_cli run` on every one of the 1,756 non-message events, battles won: each finishes, with no runtime error.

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
| `MusicID_X`, `SFXID_X` | `music.x`, `sfx_x` (no dot: the sample reads a script's audio id only up to one) |
| Item | The battle import's id, matched by name (`ItemID_LthrShield` is `lthrshield`) |
| Character | `chaz` … `seth` (CharID order) |
| Boss battle *n* (`Event_Battle_Index`) | `boss_NN` |
| Speaker portrait | The text import's speaker ID. Characters are not listed as actors |

Message and Talk events and cutscenes are `skippable`; the others are `unskippable`. The opening (`evt.game_start`) stays unskippable: the original gives the player no way past it (its waits run `VInt_PrepareLoop`, which clears the pad and reads no button; only its dialogue windows wait for a press). It starts with `music stop` (`Title_StartOption` stops the title's music) and `party add alys silent` (the new game has Chaz and Alys in the party before its first line; the start lineup is Chaz alone, so that Alys joins at her join level).

Two flags and one variable are the converter's own (`import.party_size`, below). `ui.answered_yes` records every yes/no answer (`ask … into`), because handlers test the answer after the dialogue (`Yes_No_Option`). `import.unknown_condition` is never set. It stands in for a condition that scripts cannot test (see below).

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

The disassembly is read as the English cartridge assembles: `if`/`elseif`/`else`/`endif` blocks follow `ps4.options.asm` (revision 1, no bug fixes), so the Japanese-only and bug-fix code is left out. A handler is the code from its label to the next handler label, or to the next named label that is not a `loc_`. The script follows it line by line. It tracks the immediate values in the data registers, the condition the last test left, the current dialogue tree and the dialogue cursor.

| Construct | Script |
|---|---|
| `moveq/move #flag, d0` + `jsr/jmp EventFlags_Set`, `EventFlags_Clear`, `ChestFlags_Set`, `TempEveFlags_Set/Clear` | `set` / `clear` |
| `jsr EventFlags_Test` (also chest and temp flags), then `bne` / `beq` | `if flag` / `if not flag` with `goto` (local label) or `call` + `return` (another handler) |
| `TempEveFlags_Toggle` | `if f` / `clear f` / `else` / `set f` / `end` |
| `tst.b (Yes_No_Option)`, then `beq` / `bne` | `if ui.answered_yes` / `if not ui.answered_yes` |
| `Event_GetAndRunDialogue[2-5]` with `d0` = *n* | `call msg.tTT.nnn`, where TT is the current tree |
| `Event_RunDialogue[2-5]`, `RunText[2,3]` | `call` the next part of the cursor's message. If that message has no such part, but exactly one message its branches reach does, that message is used, with a NOTE. The messages `Event_RunDialogue4` and `RunText3` show (Cutscene_Ending), and those their branches reach, have `auto` lines: no button, arrow or open sound, a character a frame, each page held 9 frames a character (the dialogue layout's `auto_cps` and `auto_hold_ms_per_char`) |
| `GetDialogueByID` | Moves the cursor without showing anything |
| `move.l #DialogueTreeN, d0` + `DialogueTreesToRAM` | Current tree = N |
| `move.b #MusicID_X, (Sound_Index)`, also through a data register (`Event_StrippersAppearing`) | `music play music.x` |
| `move.b #SFXID_X, (Sound_Index)` | `sound sfx_x nowait` |
| `move.b #Sound_Stop…, (Sound_Index)` | `music stop` for `Sound_StopMusic` (the driver's fade), `music stop cut` for `Sound_StopAll` |
| `move.b #MusicID_X, (Saved_Sound_Index)` (the track the map plays after battles and menus until the next map loads) | `music area music.x` |
| `move.b #n, (Event_Battle_Index)` + `bset #3, (Routine_Exit_Flags)` | `battle boss_NN` / `win` / `end`. No `lose` section: a lost boss battle is a game over, as in the original. A `flee` section when the party may run from the encounter (an escape rating under 240: the carnivorous trees, which grow back for good), so the event goes on after the escape. Zio's first battle (`boss_04`) ends on his third turn whatever happens (`EnemyAttack_Zio3`): `battle boss_04 until survive 2` with an empty `lose`, so the story goes on either way |
| `move.w #n, (Event_Index)` | `call` that handler (bit 15: a cutscene) |
| `Event_AddMacro` with a CharID; byte, word and long writes of the party slots (`Current_Party_Slots` is slot 1) | `party add` for each character, once per event, with `macro` where `Event_AddMacro` names it (the join's ATTACK in every macro with steps). Once an event has written all five slots, `party remove` for every other character (the opening leaves Chaz alone this way). A write that starts at slot 1 also sets the order: every later character is removed and added again, so it follows the leader as written (Alys before Chaz in `Event_GameStart` and `Event_AlysFound`; the game shows a leave and a join notice until request 57) |
| `loc_5A6E8` with `d0` = character, `d1` = -1 / a character | `party remove x` / `party remove x` + `party add y` |
| `Event_PickingFifthCharacter` (the reunion at the Mota spaceport): the companion on the cell the leader faces, from `loc_72182` (cell, character, first message, flag) | Each companion's talk event on its own: its greeting (`msg.t39.<n>`) and question (`<n> + 2`); on yes, `if party <other>` for the four others: that one's goodbye (`<its n> + 3`) and `party remove`; then `party add`, the five `*_picked` flags cleared and this one's set. The leaving member's slot is the fifth, so adding at the end keeps the original's order |
| `GetFreeInventorySlot` + `move.b #ItemID_X, (a0)`, or the inline scan `lea (Inventory), a0` / `tst.b (a0)+` / `bne` back / `move.b #ItemID_X, -$1(a0)` | `give x` |
| `lea (<Char>_Stats), a0` + `move.b #ItemID_X, <slot>(a0)` (equipment an event puts on a character) | `give x` and `equip <character> x` |
| `lea (<Char>_Stats), a0` (`Character_Stats` is Chaz's) + `move.b #TechID_X, techs+n(a0)`, `#SkillID_X, skills+n(a0)` or the same slots as a number (`$61(a0)`, Megid in `Event_ReFaze`) | `learn <character> x` (Megid for Chaz, Phonon for Demi, Hijammer, Burstroc and Posibolt for Wren; the battle import lists them as the characters' `teachable`) |
| A give of `ItemID_LandRover`, `ItemID_IceDigger` or `ItemID_HydroFoil` | `vehicle give <vehicle> <world> <marker>` and `give <vehicle>` (the vehicle's key item, its `call_item`): the marker the event warped the party to on the vehicle's world (Motavia for the Land Rover and the Hydrofoil, Dezolis for the Ice Digger), else the one its spaceport's door leads to; the Hydrofoil, which crosses water, at the marker beside water nearest to that one |
| `GetItem` + `beq` / `bne` (Z set when the inventory holds the item) | `if item x` / `if not item x` |
| `GetItem` + `clr.b (a0)` | `take x` |
| `move.w #MapID_X, (Field_Map_Index)` + `Map_Start_X_Pos` / `Map_Start_Y_Pos` | `warp <area> <marker>`. The cell is (x / 2, y / 2 + 1), as `convert_maps.py` computes cells. The marker is the area's marker on that cell or a cell next to it. A `Map_Start_Char_Align` write after it places the members (`WARP_FOLLOWERS`, loc_535D4's table: 4 `down`, 8 `up`, $C `left`, $10 `right`; 0, on the leader, is the default): `warp <area> <marker> followers <placement>` (R195), 18 warps, among them the Piata guards' warp back into town (`up`) |
| `RecoverStats` | `rest` (a free heal) |
| `Pal_FadeIn` / `PalFadeOut_ClrSpriteTbl` | `fade in 0.25` / `fade out 0.25` (one colour level a frame, 15 frames). After `InitVRAMAndCRAM` or `ClearPlanes_A_B_Buf` and before the next map load, the original fades in a black scene: the opening's first line, the narration after Aiedo and the comic cutscenes. See [Black scenes](#black-scenes) |
| `DoMainUpdatesLoop`, `DoMapUpdateLoop`, `VInt_PrepareLoop` and the other frame loops with `d0` = *n* | `wait` (*n* + 1) / 60 s. The wait after `GameStart_FadeToWhite` (the opening's prologue text, revealed by turning its colour white, then held 15 s whatever is pressed) is the narration window's hold (the layout's `narration_hold_ms`; `PROLOGUE_HOLDS` off). The landscape is a story picture: `picture show prologue_bg` and a fade in before the 60-frame wait ahead of the first screen, each screen's 20-frame text fade (`GameStart_PlaneAFadeOut`) a wait after it, and after the last screen's 120-frame wait a fade out and `picture clear` (`PalFadeOut_ClrSpriteTbl`) before the music stops, the 40-frame wait and the warp, so the Academy fades in from black |
| `lea (Character_n).w, a4` (also `$40(a4)` steps), `lea (Field_Obj_Secondary)` or an address from `$FFFFC300` | The object the next move or turn acts on: a party member when the event knows the lineup (the opening, from the new game's Chaz and Alys, `loc_44414`, and after a slot write), the game's `party.<n>` (the lineup's n-th member when the move starts) when it does not, else a map object `obj.<area>.<n>` (objects load into `$40`-byte slots in the map's order) when the event knows its area (its last warp, or the one area whose interaction areas, run-event polls or objects' messages start it) and that object is an actor there (a message, its talk point on its own cell) |
| `Event_MoveCharacter`, `Event_MoveObject`, `Event_MoveObjectStatic` with `d0`, `d1` = x, y | `move <actor> to <x / 16> 0 <y / 16 + 1>`; with `Char_Move_Flags` bit 1 (y first) and the start known, two moves, y then x. `d0` and `d1` read from an object's `curr_x_pos` and `curr_y_pos` (`$30`, `$34`) with whole cells added: that cell when the event knows it, else `move <actor> by <dx> 0 <dy>` from the mover's own or `move <actor> to <other> by <dx> 0 <dy>` from another's (Kyra in Cutscene_LutzRevelation, Rika in Cutscene_MeetingRika); x and y read from different objects stay a NOTE |
| `move.w #x, dest_x_pos(a4)` and `dest_y_pos` (`$38`, `$3A`) | `move <actor> to … nowait`: the object walks there on its own while the event goes on. Another object's cell copied into them (`move.w $30(a4), $38(a3)`, Event_TonoeBasementDoor's leader walking to Gryz's cell): `move <actor> to <other> nowait`; its own cell copied, nothing |
| `move.w #x, curr_x_pos(a4)` and `curr_y_pos` (`$30`, `$34`) | `place <actor> <x> 0 <y>` |
| `move.w #f, facing_dir(a4)` (`$6`) | `face <actor> <direction>` |
| `move.w #type, (a4)` (and its `$13` palette byte, `$16` art tile, each also from a register or as `$40(a4)` and later offsets for the following slots) in a slot the event's map leaves empty, then its `curr_x_pos` and `curr_y_pos` | An object the event makes: `obj.<area>.<n>`, a nameless actor at home on that first cell, hidden unless the flag `made.<area>_<n>` is set, which the event sets there and clears where it clears the slot (`clr.w (a4)`, `loc_5B0C0`, `trap #0`); the flag resets on every area entry, as the original's object is gone once the map loads again. It is solid when its routine's init sets `render_flags` bit 3, the bit `FieldObj_DoObjCollision` stops the leader at, unless its first cell is an exit (the game allows no solid actor there). `made_objects.json` gives the art import the type, art tile and palette byte the figure is drawn from, and the Nemesis art the event decompresses into VRAM before it (`lea (loc_X).l, a0`, `LoadVRAMAddressFromTileNumber`, `NemDecomp`: Zio, Lashiec, Xe-A-Thoul). Made again with another type, art or palette, it gets a look of its own (`look obj.<area>.<n> obj.<area>.<n>.look<k>`, back to `default`; each event that makes it sets its look first). A type read from memory (Event_FaintingPriest's `move.w ($74).w, (a4)`) takes the type of the `FieldObj_` routine the event then runs on the slot; a routine that hides the object for good (`FieldObj_InvisibleBlock`) draws nothing. One whose routine clears its own slot once its animation ends (Event_EclipseTorchUsed's flashes) is cleared after the event's next wait. A map object copied into the slot (`trap #1`, Cutscene_RajaSick) wears that object's figure. A party member copied into such a slot (`trap #1`, Event_MeetingSaya's Hahn) is that member until copied back |
| `bset`, `bclr`, `bchg #1, $2(aN)` (`render_flags` bit 1) | `hide <actor>`, `show <actor>`, for a party member (by name or `party.<n>`, `$42(a0)` and later offsets the following slots) as for an object actor; a flip of a known state turns it. A made object hidden before its first cell is hidden there; one whose routine shows it itself (FieldObj_Zio after a count, FieldObj_XeAThoulAppearing) is left to it. A member whose copy walks for it (`trap #1`) or whose cell an object the event cannot place takes (`move.w $30(a4), $30(a3)` next: Cutscene_RajaSick, Event_RuneFlaeli) stays drawn as the stand-in |
| `Event_UpdateObjFacing` with `d0` = 0, 4, 8, `$C` (south, north, east, west) | `face <actor> <target>`: the nearest marker, actor, or (for a party member) member that lies that way by the game's rule (the longer axis; a tie north or south). None that way: a NOTE until the engine faces by direction |
| `Event_UpdateObjFacing` with `d0` = the leader's `facing_dir` with bit 2 flipped (`move.w $6(a3), d0` / `bchg #2, d0`, a3 = `Character_1`) | `face <actor> party.1` (or the leader's name): the object turns to the leader who talks to it, 33 turns |
| `loc_5A97C` with `d0` = a facing | `face party.<n> <direction>` for each of the five character slots (an empty slot turns nobody) |
| `Event_OverlapCharacters` | `together` / `move party.<n> to party.1` for slots 2 to 5: the members walk onto the leader's cell (vehicles, elevators, moving platforms, conveyor belts) |
| A walk's goal from an object's cell on one axis and a constant on the other (`Event_PenguinFeedStolen`: the leader's column on the penguin's row; `Event_PsycoWandChest`: a fixed column a row above the leader) | `move <actor> to <object> [by <dx> 0 <dy>] with x\|z <n>` (`RUN_TIME_GOALS`) |
| `loc_5A99E` with `d0`, `d1` read from `loc_71572` by the mover's own facing (negated: back) | `move <actor> ahead <n> speed <s>`, n = (`d2` + 1) / 16 cells (`Event_AngerTowerAlys`: Alys half a cell forward twice, the leader a cell back; `RUN_TIME_GOALS`) |
| `loc_5A99E` with `d0`, `d1` = x, y steps (16.16 pixels a frame) and `d2` + 1 frames | `move <actor> to <x> 0 <y>` from the actor's known cell when the walk is whole cells, `move <actor> by <dx> 0 <dy>` from a cell known only at run time; a shift of less than a cell (a hop or a start) stays a NOTE |
| A counted loop around `Event_UpdateObjFacing` with `d0` = `d1` x 4 and `d1` stepping 0 to 3 (Gryz spinning in Event_MonsenEarthquake, the penguin in Event_PenguinFeedStolen) | Unrolled: `face <actor> south`, `north`, `east`, `west` in turn, each followed by a wait of the loop's frames |
| `rts` | `return` |
| `jsr`, `bsr` to a `loc_` label in the event code | `call frag.loc_…`; the fragment is converted too |
| `jmp`, `bra` to a forward local label | `goto` |
| `jmp`, `bra` to another handler | `call` + `return` |
| Branch back (`bra -`, `dbf`) | Dropped with `NOTE(loop)`. These loops wait for an animation or count frames |
| Conditional branch on anything else (positions, RNG, money, objects, party) | `NOTE(branch)` naming the test, then `if import.unknown_condition` / `goto`. The flag is never set, so the branch is not taken, but the code it leads to stays in the script |
| Drawing, VRAM, decompression, sprite, camera-scroll and object-update routines (`VInt_Prepare`, `NemDecomp`, `Field_*`, `FieldObj_*`, …) | Nothing (counted as `engine calls dropped`) |
| A move or turn of an object the event cannot name, `Event_MoveCamera` to a cell computed at run time, `RefreshMap`, palette effects, object removal | `NOTE(face|move|camera|map|palette|hide)`, with the reason (an area known only at run time, an object that is no actor, an object the event creates in a slot the map leaves empty, a target computed at run time) |
| `addi/subi #n, (Current_Money)` | `money give n` / `money take n` |
| `Event_HuntersGuild` (table-driven: `HuntersGuildData` and the fees after it, found from the routine, so both disassemblies work) | Written whole from its table (the board's eight rows follow the story: a job not listed yet reads `job.listing_pending`, `GuildText_ListingPending`, once the text import writes that key; until then its title): talking reports the first job taken (its reminder, or its report, the paid flag and the fee, thousands of meseta from the fee table); the ranch job taken and not done once the Elsydeon is found is withdrawn (its flags cleared); with all eight paid, "no jobs yet"; otherwise the welcome, the board's intro in the message box and the list as a kept `choice` (`choice keep`, 0.21: the board stays up under the job's description and its YES / NO until `choice clear` as the party takes a job or leaves), with the jobs' `job.*` titles and row states (`GUILD_STATES`: `done` for a paid job, `pending` for one not listed yet), then `No` for the original's Cancel: a job paid, not listed yet or withdrawn says so and goes back to the list, else its offer, and a yes sets its accepted flag. These are the flags `journal.json`'s jobs read |
| `cmpi.l #n, (Current_Money)`, or money moved to a register less `#n`, then a branch | `if money >= n` (or `<`, `>`, `<=`, `==`, `!=` by the branch) |
| `tst.b (Current_Party_Slot_N)`, then `bmi` / `bpl` (an empty slot holds $FF) | the party counted into `import.party_size` (one `if party` per character), then `if import.party_size < N` / `>= N` |
| `moveq #CharID_X, d0` + `jsr FindCharacterSlot`, then `bmi` / `bpl` | `if not party x` / `if party x` |
| `tst.w (Vehicle_Index)`, then `beq` / `bne` | `if not aboard … and not aboard …` / `if aboard … or aboard …` (the three vehicles) |
| `move.w (Field_Map_Index), dN` + `cmpi.w #MapID_X, dN`, then `beq` / `bne` | decided when the event runs in one known area; otherwise `if area <id>` / `if not area <id>` (R147) |
| `cmpi.b #CharID_X, (Current_Party_Slot_1)` (or the slot moved to a register first), then `beq` / `bne` | `if leader x` / `if not leader x` (R147) |
| `cmpi.b #MusicID_X, (Saved_Sound_Index)`, then `beq` / `bne` | `if music music.x` / `if not music music.x` (R147: the area's track after a load; a script's track is not saved) |
| `cmpi.b #code, (Saved_Tile_Collision_Standing)`, then `beq` / `bne` | `if tile floor|water|soft|barrier|counter` by the collision code (R147) |
| `move.b dialogue_id(a4), d0` of a map object the event names | that object's message (`Event_AlysFound`: Alys's own lines) |
| `clr.w (a3)` / `clr.w (a4)` of a map object's slot | `remove obj.<area>.<n> until reload` (Alys's object once she joins). When the object's talk point has a `block_flag` (the map data manager clears it for good), the actor also gets the talk point's flags in `game.json` (`game_events.json` `actor_flags`, R194), so a script's earlier turn or move of it does not show it again on the next entry: the joiners (6 actors) |
| `jsr Event_GetCharacter` with `d0` = a character | the next move or turn acts on that member |
| `Char_Move_Flags` bit 0 set | the members behind the leader do not trail its walk (`loc_47862` hands no destination on) |
| `Panel_Create`, `Panel_Destroy`, `Panel_DestroyAll` | `picture show panel_<n>`, `picture hide`, `picture clear` |
| `Event_MoveCamera` with `d0`, `d1` = x, y | `camera to <x / 16> <y / 16 + 1> speed <\|d2\| * 60 / 16>` (it scrolls \|d2\| pixels a frame), `camera reset speed ...` for one to Character_1's position, and `camera reset` where the event ends or returns unless its last move went back already (the field camera follows the leader again) |
| `loc_5B168`, `loc_5B1B8` after `move.b #N, ($FFFFED52).w` | `fade out <14 * (N + 1) frames>`, `fade in <15 * (N + 1) frames>` |
| `loc_78ECE` (Cutscene_ProfoundDarkness) | its 601 frames of lightning: Tandle and an 8-frame white flash each time the counter passes 7, the random gap at its mean |
| `move.w #n, (Event_Index)` in `Title_StartOption` | The new game's opening (`evt.game_start`): a load hook in the start area, blocked by the last flag the event sets |
| `move.b #…, (Saved_Sound_Index)` | `NOTE(audio)`: the area's music changes |
| A call to an event that has no script command left | `NOTE(empty)`; a conditional call to one becomes `if … return` |
| A call that would call back into its caller | `NOTE(cycle)` |
| Anything else called | `NOTE(call)` |

Which tree a handler reads its messages from: the trees of the messages whose `$F6` starts it, of the maps whose interaction areas start it, and of the maps that poll the run-event that starts it. The most common one wins. `report.txt` lists the 15 handlers that more than one tree starts.

## Black scenes

The original shows some lines over cleared planes: a black screen with the dialogue window and the comic panels (57 scenes: the opening's first line and its prologue, the comic cutscenes). The sample draws script fades above the field and panels and below the dialogue box, so such a scene is `fade out 0` (nothing when the scene is already out), the fade-outs over it are dropped, and the scene fades in at the next `RefreshMap` (unless a `Pal_FadeIn` follows it before any line), or before the `return` to the caller that reloads the map.

`DIALOGUE_OVER_FADE = False` is for a front end that draws the box under a fade. A black scene is then `warp blank center` when the handler warps before its next map reload or its return: an area of its own (`BLANK_AREA`, one floor cell walled in, a town), which the scratch adds to the data with an empty name and the audio manifest gives silence. Otherwise the lines show over the area the party is in. A warp to a map with no area (a flight backdrop) or to a cell with no marker does not count, so no scene leaves the party in the blank area.

## Music rules

`AdjustMusicIDs` picks a map's track by the story when the map loads. Each rule is an entry of `game.json` `presentation.music.areas` for the areas of its maps (a plain track, or `{flag, track}` entries in order; a rule that ends at a flag gives the area's own track back first):

| Maps | Flags | Track |
|---|---|---|
| Dezolis | `story.dark_force2` | Dezoris Field 2 |
| Zema and its houses (`ZemaHouse1`, `ZemaHouse2`, `ZemaHouse2_B1`) | `story.igglanova_zema` (the cure) | Motabia Town |
| Krup's inn | `story.zio`, until `story.after_alys_death2` | Pain |
| Ladea Tower, the Air Castle | always | Dungeon Arrange 2 |

A battle that starts aboard a vehicle plays Cybernetic Carnival (`FieldRoutine_Battle`), and the field plays Land Master while any vehicle is out (`AdjustMusicIDs` tests only `Vehicle_Index`): each vehicle's `presentation.music.vehicles` entry is `{"battle", "field"}` (R193).

## Exit sounds

`MapTrans_CheckStairs` plays `SFXID_Stairs` when the party leaves by an exit whose 32-pixel chunk under the leader is in `MapTransStairsTileTable`'s list for the map's `Map_General_Var`. No other exit makes a sound: the door sound (`SFXID_DoorOpened`) plays only in six events, which the scripts already play. `hooks.json` `exit_sounds` lists the 463 exits (91 areas) with the stairs sound, for an exit's sound field once the area format has one.

Music at an exit cuts (`MapTrans_ChangeMusic`: the new map's track starts at once when it differs from the old map's), and a script's music change cuts too (a write of `Sound_Index`). The scripts write no `music fade`; the sample's cross-fade is its own.

## Waiting for the engine

`ENGINE_NEXT` holds one template per command the engine has announced; all have shipped (f5ec424) and are on: a turn by direction (`face_direction`), a placement (`place`, for `curr_x_pos` writes), a story picture (`picture_show`, `picture_hide`, `picture_clear`) and a camera move to a cell (`camera_to`). `game.json` `presentation.pictures` lists the 310 `panel_<n>` the scripts and the text name and `prologue_bg`; the exits' stairs sound (`sound`) and `presentation.music.fade_ms` 0 (the original cuts) come from `build_all.py`.
## NPCs and interaction areas

`convert_maps.py` keeps the original's map objects and interaction areas in `areas/meta/extras.json`, and its areas have no hooks. This script writes one event per object whose dialogue byte (`dialogue_id`, the object record's fourth byte) names a non-empty message in the area's tree, and one per interaction area:

| Interaction type | Script |
|---|---|
| Dialogue (0) | `call msg.…` from the world's shared tree, as `Interaction_DisplayDialogue` picks it: tree 28 on Motavia (29 for message `$7F` and up), tree 30 elsewhere |
| Event (2) | `call` the handler that `Interaction_EventIndexes` names |
| Battle (6) | `battle boss_NN` |
| Item, money | NOTE: the maps import places found items |

An interaction area with a flag sets it first and gets that flag as its hook's `block_flag`, as `InteractionAreas_InRange` does (test and set).

`hooks.json` `hooks` puts each hook on a cell the data check accepts. An NPC uses its own cell. An interaction area uses a cell of its range box (`XYRangeJmpTbl`), walls first. A floor cell is taken only if every exit and object that could be reached before can still be reached. Stepping on an exit leaves the area, so a path never runs through an exit. 1,241 hooks are placed and 227 have no such cell. The maps import places the same talk points with the same ids (`areas/meta/hooks.json`, with the original's order: interaction areas first), and `build_all.py` uses those.

## Run-event triggers

Each map polls a list of run-event triggers every frame (`run_event_poll_ids`, read from the ROM). A trigger tests flags and the leader's position, then sets `Event_Index`. `run_hooks` turns the triggers whose code is only that into hooks in the areas that poll them; the hook runs `run.<name>`, which tests the flags again:

| Trigger | Hook |
|---|---|
| Flags only, one flag blocks it, at most one more is required, and the event it starts sets the blocking flag | `flag` (fires whenever the flags hold, so the event's own `set` stops it) |
| Flags only, otherwise (two required flags, or no blocking flag the event sets) | `load` with the first required and blocking flag, so it cannot fire again and again |
| Position tests (`cmpi #v, curr_x_pos(a4)` / `curr_y_pos(a4)` then a branch to `RunEvent_NoEvent`) | `step` hooks on the reachable floor cells that pass, on the region's edge and on markers inside it, with the first required and blocking flag. A cell (x, y) is the leader at x × 16 and (y − 1) × 16 px, or 8 px more. When every reachable cell passes, the flag or load hook above |
| A per-frame roll (`UpdateRNGSeed`, `RNG_Seed & $1F`: the Mile sand worm) | as position tests: at 60 rolls a second the original fires within a second of entering the region |
| Position tests whose cells are exits only (the Landale's launch row in the hangar, both Anger Tower tops) | `step` hooks on the reached floor beside those exit cells: the original's trigger wins over the transition there, here it fires one step before |
| Flags only, one flag required, its others blocking, and not a temporary flag (an aftermath: Lashiec's, D-Elm-Lars's, the Climate Center's, the ending) | `flag` with `once: true`: it fires once, right after its flag is set |
| Flags only, one flag required and none blocking it (the original leaves the polling map: a warp, or the battle's backdrop map) | `flag`, blocked by the first flag the event it starts sets, so it fires once: the crash landing after the Chaos Sorcerer (`story.raja_temple`) |
| `cut.inside_spaceship` (the spaceship's boarding rows) | none: the maps import's ports |
| Position tests that branch to code of their own (another trigger on the rest of the map) instead of `RunEvent_NoEvent`, and tests after `Event_Index` that set it again | `step` hooks for the region as above; the second trigger is a flag hook when listed in `RUN_EVENT_ELSE` (`RunEvent_CarnivorousTrees`: Kyra's meeting once the trees are beaten and until she joins) |

Cells that pass only behind talk points that stand aside with a flag (`solid: "while_active"` with `require_flag` or `block_flag`) get their step hooks where the party enters them once those have gone (`RUN_REGIONS_PAST_GATES`): the Mile sand worm's ranch, behind the guards that leave once the ranch owner has hired the party. Before, the trigger was reported as having no reachable cell and never fired.

`RunEvent_InsideMonsenCave` and `RunEvent_SavingTallas` are polled by Monsen's cave only, which the maps import used to leave unlisted (MAPS.md, "Unlisted maps"), so `Event_TallasRescued` never ran. With the cave listed, the first is a flag hook on entering and the second a flag hook once the Fract Ooze is beaten, until Tallas is saved; the rescue's walk moves the cave's object 2, the kid the event gives `FieldObj_Tallas`'s routine. `RunEvent_MeetingSayaUnused` is polled by no map.

A trigger may set `Event_Index` and set it again under more tests before it returns; only the last value starts (`later_index_wins`: the forest's battle, or Kyra's rescue once Raja is sick).

A spaceship flight backdrop (`ZelanSpace`, `KuranSpace`, `AirCastleSpace`) is no area: the ports replace the flight. Cutscene_SpaceshipSabotage puts the party on `ZelanSpace` (`loc_64B02`) for the Chaos Sorcerer, and that map polls `RunEvent_CrashLanding`, so a backdrop's triggers are polled by the map its flight leaves from (Zelan).

Map updates (`MapUpdateJmpTbl`, run every frame from each map's update list) that set a story flag once chest flags are set are flag hooks too, in the maps whose list names them (`map_updates.ev`, events `upd.*`): `MapUpdate_ZelanCanceller` (the Canceller's chest sets `story.canceller`, which the spaceship's sabotage needs), `MapUpdate_StrengthTwChests` and `MapUpdate_CourageTwChests` (the rings at the top of the towers on Rykros). With several chests, each chest's hook sets its own `import.<routine>_<n>` flag and the last one sets the story flag, so no hook fires twice.

The new game's opening is not a trigger: `Title_StartOption` sets `Event_Index` to `Event_GameStart`. It becomes the load hook `game_start` in the start area, blocked by the last flag the event sets (`story.piata_first_time`).

Results: 47 flag hooks (one blocked by its event's first flag), 6 map update hooks, 9 load hooks, 181 step hooks for 24 triggers, the opening's hook. The recovery spots (`RunEvent_Recovery`: collision code 2 under the leader, entered from another code) are step hooks on the reached floor cells of code 2 (the maps import's `collision_cells`) that run `evt.recovery`: 32 hooks; they are `enter_only`, so walking from one cell of a pad to the next does not rest again (the original rests once per entry: `UpdateCharacterStandCollision` saves the code under the leader every frame it stands on a cell), and `walk_on`, so a click-walk goes on across the pad after the rest as the original's held pad does. The two conveyor belt triggers are the maps import's `conveyors` (MAPS.md). The two moving platform triggers are the maps import's `platforms`. Not hooked: 3 triggers whose test is a chunk id under the leader or an item scan (the elevators, Garuberk Tower's doors, the Pengu-Feed thief; the sand worm has no reachable cell), `report.txt` lists them.

## Coverage

| | Converted | Left |
|---|---|---|
| Message slots | 1,638 with text or logic, as 1,768 part events (1,843 lines; 522 flag branches, 27 questions, 69 event calls, 1 flag set) | 1,098 empty slots. 1 branch past the end of its tree (`t27:053`) |
| `EventPtrs` handlers | 153 of 161 | 8 do nothing |
| Cutscenes | 33 of 33 | |
| Run-event triggers | 97 of 106 converted; 78 of the 93 that maps poll hooked, 4 left to the ports | 9 null entries; 11 not hooked |
| Fragments | 4 with commands | 34 others hold only drawing |
| NPC talk events | 829 | 116 objects name an empty message (doors, decorations and the like) |
| Interaction area events | 639 | |
| Handler instructions read | 14,844 (the English cartridge's) | |
| Dialogue shown by handlers | 324 calls | 31 NOTEs: messages an object names at run time, handlers with no known tree and their continuations, parts missing from the assumed tree |
| Battles | 28 | |
| Party changes | 16 joins, 38 leaves (the opening's lineup writes leave Chaz alone), 2 reorders | 2 NOTEs (a macro for a character known at run time) |
| Items | 11 taken, 2 given (Silver Tusk, Eclipse Torch), 21 equipment pieces given to the bag (Rune at Ladea Tower, Elsydeon, the Reunion's Laconian and Mahlay sets), 3 vehicles given with their call items, 7 item tests | |
| Abilities and music | 5 abilities taught (`learn`), 24 area music changes (`music area`) | |
| Warps | 43 to an existing marker | 1 needs a marker (the crash landing's camera shot) |
| Flags | 194, plus 10 chest flags the areas declare | |
| Actors | 22 speakers that are not characters | |

| Presentation | 28 moves and 37 turns (the opening's Alys and Chaz at Chaz's door, the walk through Aiedo and onto Motavia; objects in Krup, Zema, the Raja temple and others) | 112 moves, 163 turns, 52 camera moves and 239 panels as NOTEs |

NOTE counts from `report.txt` (retranslation disassembly): branch 467, loop 90, call 71, face 74, move 103, palette 62, map 54, camera 34, presentation 36, hide 34, dialogue 24, audio 8, flag 2, party 2, item 1, warp 1; panel 0. Tests converted: item 7, money 2, party 2, party size 1, vehicle 3, area 6, leader 1, music 9. The branches left test what a script cannot: an object's or the leader's position at run time (the scenes wait for walks), a button held, the chunk under the leader or a faced cell (chunk ids, not terrain), the camera, object state, and table scans over the party or the maps.

## What is lost

* **Map objects made actors.** A handler's move or turn (`Event_MoveObject`, `Event_MoveObjectStatic`, `Event_UpdateObjFacing`, `loc_5A99E`) of a map object the maps import made no actor (its talk point stands beside it, or it has none) makes it one from then on (`PROMOTE_MOVED_OBJECTS`): `game_events.json` `moved_actors` lists them, and build_all.py adds them to `game.json` as nameless actors at home on the object's cell, facing as the map places it, not solid, hidden by the flags its map data manager clears it by (`extras.json` `flags`; `PROMOTED_FLAGS` for King Rappy's second figure, which `MapDataMan_RappyCave` shows after the battle). The asset import draws them from the map object. King Rappy's walk-off, the Strength Tower's two figures, Tallas in Monsen's cave, and the turns in Aiedo, the Esper mansion and the academy basement are written so. Krup's object 7 is not: `Cutscene_AlysWounded`'s slot write makes a healing effect there (object $1A0 with its own art), not a move of the map's object. They take `flags_on_entry` (`PROMOTED_ON_ENTRY`): the map data manager reads their flags only as the map loads, so an object whose flag the event sets stays until the party enters the map again, as in the original.
* **Presentation.** Moves and turns of objects that are no actors, and turns with nothing to face that way are NOTE comments; so are camera moves (no camera has a target cell), panels drawn from code (the dialogue's picture window takes pictures only from a line's tags) and palette effects. `pictures_needed` lists the 147 panels the code draws that no text tag names.
* **Conditions the format cannot test**: object positions and state, held buttons, chunk ids under the leader or ahead, the camera, and scans of the party slots or a table of maps in a loop. Each is a `NOTE(branch)` behind `import.unknown_condition`, so it reads as not taken. Money, items, a member in the party, the party's size, a vehicle ridden, the area, the leader, the music and the collision code under the leader are tested (above).
* **Money.** Every money change and test is converted; the guild's fees come from its table. A game_cli run with developer flags (each job made available, accepted at the counter, its condition set, then reported) pays all eight: 5,000, 2,000, 3,000, 5,000, 50,000, 10,000, nothing for the man with the twist (his client does not pay, as in the original) and 80,000, each job then shows as completed, and with all eight paid the receptionist has no jobs.
* **Vehicles.** The original's vehicles are items used anywhere on their world: each vehicle has its key item as `call_item`. Field rules (`TileColl*Ptrs`): every vehicle crosses floor and soft ground (sand, collision $A), the Hydrofoil water, and the Ice Digger breaks barriers (ice blocks, $B; `breaks_for_good` false, since `TileColl_IceBlock` changes only the loaded layout). The converted maps have no soft ground or barriers until the maps import writes them ([INTEGRATION.md](INTEGRATION.md)); vehicles also cross collision 2 to 7, which the original's vehicles cannot. Their battle tables are not converted (`encounters` empty).
* **Map music changes** to a value computed at run time, or to silence (`Sound_StopAll`): NOTEs.
* **Messages an object names at run time** (`dialogue_id(a4)` of a scripted NPC): NOTEs.
* **Branch targets in a dialogue that a handler continues.** The cursor follows the message the handler started. If that message branched, the later parts come from the one message its branches reach with that part, or a NOTE is written.
* **Loops** in handlers: dropped. All of them wait for an animation or count frames.
* **Speakers of questions.** An `ask` has no speaker.
* **Boss battle results.** A `win` section is empty. The original runs its after-battle code as a separate run-event on the next field frame (`run.*_defeated`), and that is converted on its own.

## Gaps for the other imports

* **Maps:** the crash landing's camera shot (`dezolis spawn_16_94`) has no free cell. The 12 unhooked triggers need tile-id tests or the runtime layout. Vehicle terrain (sand) is in [INTEGRATION.md](INTEGRATION.md).
* **Text:** with the battle import's characters, `speaker.<character>` strings are never used. The scratch drops them. The text import should leave them out once the battle import ships.

## Hooks the converter adds

* `cut.rykros` (`Cutscene_Rykros`): the spaceship's flight code (`loc_64C1E`) plays it when the Landale heads for Rykros once `EventFlag_DarkForce3Defeated` is set and before `EventFlag_Rykros`. The flight is a port in the remake, so the landing area (`le_roof_room`) has a load hook with those flags.
* `obj.xanafalgue_flees` (`FieldObj_Xanafalgue`): step hooks on the academy basement's row 18 make the object run off and set `temp.xanafalgue`; `piata_academy_near_basement` clears the flag on entry until `story.igglanova` (`MapDataMan_NearPiataBasement`). The other `FieldObj_*` routines that read the leader's position (the barrier beams, the chest barrier) only blink a sprite.
