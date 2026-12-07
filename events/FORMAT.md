# Event script format

Event scripts are plain text files, by convention with the `.ev` extension. One file can hold any number of events. All the files you check together form one program, so an event can `call` an event in another file.

Check your scripts with:

```
build/event_cli check samples/*.ev
build/event_cli check --strict --registry sample_text/registry.txt --glossary sample_text/glossary.txt --table sample_text/en.strings --table sample_text/ja.strings samples/*.ev
build/event_cli lint --entries sample_text/entries.txt samples/*.ev
```

`check` reports errors that stop a script from compiling. With `--registry` it also rejects names the game does not have (see [Registry](#registry)). `--table` adds the string table checks and `--glossary` the name checks. `--strict` is the gate for shipped scripts (see [Strict check](#strict-check)). `lint` reports likely mistakes in scripts that do compile (see [Lint](#lint)).

## The basics

- One command per line. Indentation does not matter to the parser, but use tabs to show nesting.
- Blocks (`if`, `while`, `choice`, `ask`, `battle`, `together`, `sequence` and `event` itself) close with `end`.
- `#` starts a comment that runs to the end of the line. A `#` inside a quoted string is text.
- Text is either a quoted string, `"Like this."`, or a string ID, `@harbor.greeting`. A string ID is looked up in the game's string tables (see [String tables](#string-tables)), so the same script works in every language. Inside quotes, `\"` is a quote, `\\` a backslash and `\n` a line break.
- A renamed name in text is written as a name token, `{name:tide_lamp}`, never typed out. `{name_upper:tide_lamp}` shows it in capitals and `{name_lower:tide_lamp}` in lowercase. The game shows the shipped or the restored name depending on the "show shipped names" setting (see [Name glossary](#name-glossary)).
- Other `{...}` codes in text are control tags for the game, for example `{page}` to wait for the player before the next page of a line. They are written `{word}` or `{word:value}`. A translation must keep the same control tags in the same order (see [String tables](#string-tables) and [Control tags](#control-tags)).
- Names (actors, flags, markers, cameras and so on) are letters, digits, `_` and `.`, and do not start with a digit. Use dots to group names: `harbor.met_guide`.
- Numbers are written `3`, `-2` or `1.5`.

## Events

```
event harbor_arrival skippable
	say guide @harbor.welcome
	set harbor.met_guide
end
```

Every event is marked `skippable`, `unskippable` or `background` (see [Background events](#background-events)).

### Skipping

When the player skips a skippable event, the rest of the scene plays at once:

- Every command that changes the game applies, in order, exactly as when the scene is watched: flags, variables, items, party (snapshots and swaps included), story pictures, player control, warps and rests.
- Lines are not shown. The game's text log still gets them, marked as skipped.
- Waits take no time.
- Moves, places, animations, camera (`camera to` and `camera reset` included), panels, fades, music and ambient sound complete at once: the game puts everything at its end state without playing it (an actor a standard animation hides is hidden). Shakes and one-shot sounds are dropped, because they leave nothing behind.
- The skip stops at the next `choice`, `ask`, `battle`, `shop`, `save prompt`, `name entry` or `credits`. The player answers or fights as usual and can skip again afterwards.

So the game after a skip is the same as after watching the same choices and battles, whenever the player skips. Write the scene once; there is nothing to add for skipping.

Older scripts end skippable events with an `on skip` block that repeats the scene's effects. The checker still accepts one, warns that it is ignored, and never runs it. Delete it.

A loop that only waits for the game to change a flag never ends while skipping, because its waits take no time. The event then stops with a runtime error.

### Skipping inside other events

A skippable event can be called from an unskippable one. If the player skips while it runs, only that event is skipped, then the calling event carries on normally from the line after the `call`. When several skippable events call each other, the skip covers all of them, up to the outermost one in that chain. Unskippable events they call are skipped with them.

## Dialogue

| Command | Example |
| --- | --- |
| `say <speaker> <text> [as <portrait>] [auto]` | `say guide "Mind the gap." as smiling` |
| `narrate <text> [auto]` | `narrate "The tide is coming in."` |

```
say traveler @harbor.traveler_thanks
narrate @harbor.fog_rolls_in
```

Each line waits until the player confirms it. With `auto` the line goes on by itself: the host reveals and holds it for its own timed lengths, with no press, page arrow or open cue (`Line::auto_advance`), as a credits or ending sequence does. Scripts without it keep their fingerprint.

## Choices

A multi-option choice. The prompt is optional. Each `option` starts a branch, and the choice needs at least two options:

```
choice @harbor.first_stop_prompt into harbor.first_stop
option @harbor.option_market
	say guide @harbor.market_hint
option @harbor.option_rest
	say guide @harbor.inn_hint
end
```

A yes/no question. Both branches are optional:

```
ask @harbor.satchel_question into harbor.satchel_carried
yes
	say guide @harbor.satchel_light
no
	say guide @harbor.satchel_refused
end
```

A choice may carry a `header` after its prompt, text the game shows with the options (inside the list window, say), where the prompt is the question before them: `choice @harbor.first_stop_prompt header @harbor.first_stop_header into harbor.first_stop`. `ask` has none.

`into` is optional and records the answer before its branch runs: a `choice` sets the variable to the option's number, 1 for the first; an `ask` sets the flag for yes and clears it for no.

A choice may say `keep` after its header (before `into`): once answered it stays on screen with its cursor on the picked option, while the lines and choices that follow in the same event show over it, until `choice clear` or the end of the running event (the event that started the run, through every `call`). A later `keep` choice takes its place. A skip applies `choice clear`; the kept choice is saved with the event's state.

An option may carry a state word, `state <word>`, alone or with a condition, `state <word> if <condition>` (the conditions of "Conditions"): the game is told the word for each option as the choice comes up, "" when the condition does not hold, and a layout gives each word its own look. The word is free; the script gives it no meaning.

```
choice @harbor.topics_prompt keep
option @harbor.topic_bell state new if not harbor.bell_heard
	set harbor.bell_heard
	say guide @harbor.bell_story
	ask @harbor.go_on
	yes
		say guide @harbor.bell_more
	no
	end
option @harbor.topic_leave state plain
end
choice clear
say guide @harbor.farewell
```

A choice may end with `option back`, a branch with no text that the game draws as no row and runs when the player backs out (Back or Cancel); without it, backing out of a choice does nothing, as before. It must be the last option, and a choice has at most one; it counts toward the two options a choice needs. `into` records 0 for it (no option was picked). The host answers it with the result after the last option (`ChoiceRequest::back` says the choice has one); a kept choice answered by it keeps that result as its pick, so no row is marked. Scripts without it keep their fingerprint, and the compiled layout and the save text are unchanged.

```
choice @harbor.topics_prompt keep
option @harbor.topic_bell
	say guide @harbor.bell_story
option @harbor.topic_ferry
	say guide @harbor.ferry_story
option back
	say guide @harbor.farewell
end
```

A prompt may hold `{page}` breaks like any line; how the game pages it is the host's (the MonoGame sample shows the earlier pages as lines and the options with the last).

## Flags and variables

Flags are true or false and start false. Variables are whole numbers and start at 0. A registry can declare other starting values, and flags and variables that belong to one event (see [Registry](#registry)).

| Command | Example |
| --- | --- |
| `set <flag>` | `set harbor.met_guide` |
| `clear <flag>` | `clear lighthouse.cleared` |
| `var <name> = <integer>` | `var market.offer = 30` |
| `var <name> += <integer>` | `var market.rounds += 1` |
| `var <name> -= <integer>` | `var market.offer -= 5` |

## Conditions

```
if harbor.met_guide and not market.bought_lantern
	call market_buy_lantern
else if market.offer < 25
	say vendor "Final price."
else
	say vendor "Prices are prices."
end
```

A condition is one or more tests:

- `flag` is true when the flag is set
- `not flag` is true when it is not
- `variable <op> <integer>`, where `<op>` is `==`, `!=`, `<`, `<=`, `>` or `>=`. `not` works here too.
- `vehicle <vehicle>` is true when the party has that vehicle, and `aboard <vehicle>` when it rides it.
- `party <member>` is true when the member is in the active party, and `item <item>` when the party holds at least one of the item or equipment piece.
- `money <op> <integer>` compares the party's money, with the operators of a variable test: `if money >= 20`.
- `leader <member>` is true when that member leads the party, `music <track>` when that track plays (the last `music play` of a script until the party enters an area or `music stop`, else the area's track), `area <map>` when the party is in that area, and `tile floor|water|soft|barrier|counter` when the leader stands on that terrain (the host's `game_state`; the default host says no).

`not` works on each of these. A flag may still be named `vehicle`, `aboard`, `party`, `item`, `leader`, `music`, `area` or `tile`: the word starts one of these tests only when a name follows it. `money` followed by a comparison is always the party's money, so a variable named `money` cannot be compared.

Join tests with `and` or with `or`, but not with both in one condition. Nest ifs instead.

The checker rejects any branch that can never run: an `else` or `else if` after an `else`, or an `else if` that repeats a condition already tested in the same chain.

## Loops and jumps

| Command | Example |
| --- | --- |
| `while <condition>` ... `end` | `while market.offer > 18` |
| `label <name>` | `label farewell` |
| `goto <name>` | `goto farewell` |

Labels belong to their event. A loop that never waits is stopped with a runtime error, so a loop should always contain a line, a wait or an action.

## Actors

| Command | Example |
| --- | --- |
| `move <actor> [via <marker>...] to <marker or actor> [speed <n>] [pathfind] [nowait]` | `move traveler to pier_end speed 1.5`, `move traveler to guide` |
| `move <actor> [via <marker>...] to <x> <y> <z> [speed <n>] [pathfind] [nowait]` | `move vendor via stall_counter to 4 0 -2.5 nowait` |
| `move <actor> [via <marker>...] to <marker or actor> by <x> <y> <z> [speed <n>] [pathfind] [nowait]` | `move traveler to guide by 1 0 0` |
| `move <actor> by <x> <y> <z> [speed <n>] [pathfind] [nowait]` | `move guide by 0 0 -2` |
| `move <actor> [via <marker>...] to <marker or actor> [by <x> <y> <z>] with x\|z <n> [with x\|z <n>] [speed <n>] [pathfind] [nowait]` | `move gull to traveler with z 4` |
| `move <actor> ahead <n> [speed <n>] [pathfind] [nowait]` | `move guide ahead -1` |
| `place <actor> <marker or actor> [facing <direction>] [nowait]` | `place keeper stall_counter facing south` |
| `place <actor> <x> <y> <z> [facing <direction>] [nowait]` | `place vendor 4 0 -2.5` |
| `place leader at <actor> [facing <direction>\|facing same] [followers stay\|stacked]` | `place leader at drifter facing same followers stay` |
| `face <actor> <actor, marker or direction> [nowait]` | `face guide traveler`, `face guide west` |
| `anim <actor> <animation> [loop] [nowait]` | `anim keeper bow loop`, `anim vendor dissolve` |
| `show <actor> [with <animation>] [nowait]` | `show traveler`, `show traveler with fade_in` |
| `hide <actor> [with <animation>] [nowait]` | `hide vendor`, `hide vendor with dissolve` |
| `remove <actor> [until reload]` | `remove vendor`, `remove keeper until reload` |
| `look <actor> enemy <enemy>` | `look keeper enemy reef_crab` |
| `look <actor> <look>` | `look keeper lantern_bearer` |
| `look <actor> default` | `look keeper default` |

- `move` walks to each `via` marker in turn, then to the target. `pathfind` asks the game to find its own way around what stands in the way; without it each leg is straight, as the game defines it.
- The target of `move` and `place` may name an actor instead of a marker (a marker of that name wins): the actor goes to the cell that actor stands on when the action starts, a party member's being the game's business (`../game` takes the leader's, as for `face`). With a registry the name is a listed `marker` or `actor`. Scripts without the form keep their fingerprint.
- `by <x> <y> <z>` shifts where the move ends, as a position would be read (`../game` takes x and z, rounded, as cells; under its game.json `sub_cell_moves` it keeps the fractions of a shift): `to <marker or actor> by` ends that far from the marker or from the actor's cell when the move starts, and `move <actor> by` that far from where the actor itself stands when it starts. What a party member's own place is, is the game's business. A skip or a restore puts the actor where its moves end, once: after a target, the target and every shift since; with none, after a skip the shifts skipped, after a restore nothing more (the game has its place). Scripts without the form keep their fingerprint.
- `with x <n>` and `with z <n>` put a move's goal on that x or z, the target (and its `by` shift) giving the other: `move gull to traveler with z 4` ends on the traveler's x on z 4, wherever the traveler stands when the move starts. `move <actor> ahead <n>` goes n cells along the way the actor faces when the move starts, back for a negative n (`../game` takes a party member's as the leader's). The game works both out as the move starts; a skip or a restore does not rebuild them, so the actor keeps the place the game has for it. Scripts without the forms keep their fingerprint.
- `place` puts the actor there at once, with no walk, facing `facing` if given (`north`, `east`, `south` or `west`), otherwise as it faced.
- `place leader at` puts the party leader on the cell the named actor stands on now, for good (`followers stay` leaves the followers where they stand, the old leader's cell becoming the first follower's; `stacked` or nothing stacks them on the leader): game state, like `warp`, so it applies while skipping and is not allowed inside `together` or `race` or in a background event. `facing` turns the leader that way, `facing same` the way the actor faces; left out, the leader keeps its facing. It is how a member who joins and leads takes the place of the actor that stood for it (`party add drifter`, `party order drifter`, `hide drifter`, `place leader at drifter facing same`); the actor stays where it is, so hide or remove it. What the game does when the actor is not in the area, or the party rides a vehicle, is its own business (`../game` warns and changes nothing). With a registry the actor is a listed `actor`. A line `place leader at <name>` always reads this way; an actor named `leader` is still placed on a marker named `at` when nothing, `facing` or `nowait` follows it. Scripts without the form keep their fingerprint.
- A direction (`north`, `east`, `south`, `west`) after `face` always means the direction, so an actor or marker with such a name cannot be faced by name.
- `remove` takes the actor out of the game: gone for good, or `until reload`, until the party next enters an area. It changes the game at once, like `give`, applies while skipping and is not allowed inside `together` or `race`. It is also the way to despawn an actor; there is no other command for it.
- `move ... via` is the multi-point path: the actor walks to each `via` marker in turn, then to the target.
- `show ... with` and `hide ... with` play the animation as the transition: the action lasts as long as an `anim` of it would, and a standard animation must leave the actor the same way (`show ... with fade_in`; `hide ... with fade_out`, `dissolve` or `blink_out`; `hop` and `shake` fit either). A hide with one of the hiding standard animations is rebuilt after a skip or a restore as that animation, as an `anim` of it is. With a registry, a name that is not standard must be on an `animation` line.
- `look` changes how the game draws the actor: with an enemy's field figure (with a registry, a listed `enemy`), with a look the game names (not listed), or with its own figure again (`default`). It is game state, like `give`: it applies at once, applies while skipping, is saved with the game, and is not allowed inside `together` or `race`. A look cannot be named `enemy` or `default`.
- A game may reserve actor names for things that are not actors; `../game` addresses a visible field enemy as `enemy.<zone>.<n>` and a party member by place as `party.<n>` (`../game/README.md`, "Actors").

### Standard animations

Every game knows these animation names; a registry need not list them, and the game's data may give them other lengths. Any other name goes to the game as written and must be in the registry.

| Animation | Seconds | Leaves the actor |
| --- | --- | --- |
| `fade_in` | 0.5 | shown |
| `fade_out` | 0.5 | hidden |
| `dissolve` | 0.8 | hidden |
| `blink_out` | 0.6 | hidden |
| `hop` | 0.3 | as it was |
| `shake` | 0.4 | as it was |

An `anim` of one waits for that long by default (the `seconds` of its action, see [Timing a scene](#timing-a-scene)). One that shows or hides counts as a `show` or `hide` for what a save rebuilds, and a skip puts it at its end state: the actor shown or hidden, nothing playing.

## Camera, panels and the screen

Live panels are comic-style frames, each showing what a named camera sees in the live scene.

| Command | Example |
| --- | --- |
| `panel show <id> camera <camera> layout <slot> [nowait]` | `panel show p1 camera ferry_ramp layout top_left` |
| `panel hide <id> [nowait]` | `panel hide p1` |
| `panel clear [nowait]` | `panel clear` |
| `camera cut <camera> [nowait]` | `camera cut pier_wide` |
| `camera move <camera> <seconds> [nowait]` | `camera move pier_follow 2.0` |
| `camera to <marker> [seconds] [nowait]` | `camera to pier_end 1.5` |
| `camera to <x> <y> [seconds] [nowait]` | `camera to 4 7` |
| `camera to <x> <y> speed <cells a second> [nowait]` | `camera to 4 7 speed 3.75` |
| `camera to leader <y> [seconds \| speed <cells a second>] [nowait]` | `camera to leader 22 speed 3.75` |
| `camera reset [seconds] [nowait]` | `camera reset 0.5` |
| `camera reset speed <cells a second> [nowait]` | `camera reset speed 7.5` |
| `fade out [seconds] [white \| tint <r> <g> <b> [to <amount>] [map]] [nowait]` | `fade out 1.0` (default 0.5; `white`: to white instead of black), `fade out 0.25 tint 255 255 0 to 0.5` |
| `fade in [seconds] [white \| tint <r> <g> <b> [to <amount>] [map]] [nowait]` | `fade in 1.5`, `fade in 0.1 white` (`white`: from white), `fade in 0.25 tint 255 255 0 to 0.5` |
| `shake <seconds> [strength <n>] [nowait]` | `shake 0.8 strength 0.4` (default strength 1) |

- `fade ... tint <r> <g> <b>` adds the color (red, green and blue, 0 to 255 each) to the scene instead of covering it: each channel rises by the color's times the fade's progress, up to full, so `tint 255 255 0` turns the screen toward yellow and leaves its blue as it was. A tint stands on its own: it goes over whatever black or white the other fades left (a white tint over a black screen flashes it white and back to black) and neither changes nor ends them; the next black or white fade takes a tint left standing away over its time (a white tint and then `fade in` go from white to the scene). A tint hides nothing, so a skip or a restore does not rebuild it, and a save keeps the screen of the fades before it. `to <amount>` (above 0, at most 1; default 1) is how far a tint goes: `fade out` from none to that amount, `fade in` from that amount to none. `map` (after the amount) puts the tint over the map's own pictures only (the ground and what is drawn over the people as part of the map): the people, objects and vehicles standing on it keep their colors; the action's subject is then `tint R G B map`.
- `camera to` moves the scene camera, the view of the live scene outside panels, to a marker of the map the party is on or to a cell (two numbers of 0 or more, column then row; a fraction, `camera to 4.5 7`, is a place between cells, which `../game` rounds to a cell, halves up, or keeps under its game.json `sub_cell_moves`) over `seconds`, or at once without them; it stays there after the event until a `camera reset`, which takes it back to the party leader over `seconds`, or until the party enters an area. A `camera cut` or `camera move` to a named camera and a `camera to` or `camera reset` replace one another: the last one is what a skip or a restore rebuilds. With `speed` in place of `seconds` (a marker works too), the move takes as long as the game measures: the cells between where the camera stands (the cell it holds, else the party leader) and its goal, columns and rows added, at that many cells a second; this tool times such a move as no time. `camera to leader <y>` aims at the column the party leader stands on when the move starts (the cell `camera reset` goes back to) and row `y`.

## Story pictures

| Command | Example |
| --- | --- |
| `picture show <picture>` | `picture show harbor_dawn` (puts the picture on top of the ones up) |
| `picture hide [<picture>]` | `picture hide storm` (takes that picture down; without a name, the top one) |
| `picture clear` | `picture clear` (takes every picture down) |

Pictures are still images over the scene, such as the story stills of a prologue. The game keeps them as an ordered stack, bottom first, which stays through lines, the end of the event and area changes, and is saved with the game. The commands are game state, like `give`: they change the game at once, apply while skipping, and are not allowed inside `together` or `race` or in a background event. What the game does with a hide of a picture that is not up is its own business (`../game` warns and changes nothing). With a registry that lists `picture` names, every name must be listed; a registry that lists none accepts any name.

## Audio

| Command | Example |
| --- | --- |
| `music play <track> [fade <ms>\|cut] [nowait]` | `music play tide_theme`, `music play tide_theme fade 1200`, `music play storm cut` (`fade`: the change of track fades over that many milliseconds, 1 to 60000; `cut`: it changes at once; neither: the game's rule) |
| `music stop [cut] [nowait]` | `music stop`, `music stop cut` (`cut`: the music stops at once; without it, the game's stop rule) |
| `music fade <seconds> [nowait]` | `music fade 1.0` (fades out, then stops) |
| `music area <track>` | `music area harbor_storm` (the area the party is in plays this track from now on, saved with the game, until the party leaves or a script changes it) |
| `music area default` | goes back to the area's track (the game's: `game.json` `music.areas` by flag, else the area's own) |
| `music area none` | the area plays no music from now on, as `music area <track>` does with a track (after a battle, for one) |
| `ambient play <sound> [nowait]` | `ambient play harbor_gulls` (a background loop such as wind or surf) |
| `ambient stop [nowait]` | `ambient stop` |
| `sound <cue> [nowait]` | `sound bell_chime` |

Music and ambient sound are part of what a save rebuilds; a one-shot `sound` is not. `music area` is game state, not presentation: it changes the game at once, applies while skipping, and is not allowed inside `together` or `race`.

## Waiting and running things in parallel

By default every actor, camera, panel, screen and audio command waits until the game reports it is done. For `music play` and `sound`, the game reports done as soon as playback starts. A looping `anim` never waits.

- `nowait` starts a command and goes straight to the next line.
- `sync` waits for every `nowait` command still running.
- An event does not end until its `nowait` commands have finished.
- `wait <seconds>` pauses the script: `wait 0.5`.

`together` runs each command inside it at the same time, and continues once all of them are done. `race` runs them the same way but continues as soon as the first one is done; the others stop where they are and do nothing more. To chain several steps in one parallel branch, wrap them in `sequence`:

```
together
	move traveler to pier_end
	sequence
		anim guide wave
		face guide traveler
	end
	camera move pier_follow 2.0
end
```

```
race
	camera move ferry_departing 4.0
	wait 2.5
end
```

Inside `together` and `race` you can use only actor, camera, panel, screen and audio commands (not `remove` or `look`), `wait` and `sequence`. You cannot use `nowait` there, because every branch already runs in parallel. A `sequence` cannot contain another `sequence`.

## Background events

An event marked `background` runs beside the field without taking control: the player keeps walking while its actors move, animate and disappear. It cannot be skipped, since nobody watches it as a scene.

```
event hen_round background
	while not yard.hen_home
		move hen via coop to gate pathfind
		anim hen peck
		wait 2
	end
	hide hen with dissolve
end
```

- `spawn <event>` starts a background event and goes straight on to the next line. It works in any event, applies while skipping and is not allowed inside `together` or `race`. The event it names must be marked `background`.
- A game may also start one itself, as it starts any event; `../game` runs a hook's event in the background when that event is marked `background`.
- Only these commands compile in a background event: `move`, `place`, `face`, `anim`, `show`, `hide`, `remove`, `look`, `wait`, `sync`, `sound`, `set`, `clear`, `var`, `if`, `while`, `label`, `goto`, `call`, `return`, `spawn`, `together`, `race` and `sequence` (with the parallel rules above). Dialogue, choices, battles, menus, rests, credits, `end game`, warps, party, items, money, vehicles, camera, panels, pictures, fades, shakes, music and ambient sound are errors at their line. `call` may name only another background event.
- `nowait`, `sync` and timing work as in any event: a move waits until the game reports it done unless it is `nowait`.
- Each background event runs in its own interpreter over the same program (`Interpreter`), and is saved with the same save state. When it runs, what pauses it, what stops it and how many may run at once are the game's rules; `../game/README.md` ("Background events") gives them for that library.

## Flow

| Command | Example |
| --- | --- |
| `call <event>` | `call market_counter_offer` |
| `return` | ends the current event early and goes back to its caller |
| `spawn <event>` | `spawn hen_round` (starts a background event and carries on; see [Background events](#background-events)) |
| `end game` | the story is over: the event ends here, its callers and parallel branches with it, and the game decides what comes next (`../game` writes the clear-data record and goes back to the title) |

`end game` is a command, not the end of a block: a line whose first two words are `end game` never closes an `if`, a loop or the event. It applies while skipping, like any command that changes the game.

## Game state

| Command | Example |
| --- | --- |
| `give <item> [count]` | `give lantern_oil 2` |
| `take <item> [count]` | `take coin_pouch` |
| `party add <member> [silent] [macro]` | `party add guide` (`silent`: no notice that the member joined; `macro`: the game gives the member its steps in the macros, [`../game`](../game/README.md) an attack step at the end of each macro with steps and none of its own; scripts without it keep their fingerprint) |
| `party remove <member> [silent]` | `party remove guide` (`silent`: no notice that the member left) |
| `party order <member> <member> ...` | `party order warden guide` (the named lineup members lead the lineup in that order; the others follow in their own order; no notice) |
| `party save [<name>]` | `party save before_split` (a snapshot of who is in the lineup and the reserve, each in order; without a name, `default`) |
| `party restore [<name>]` | `party restore before_split` (puts that lineup and reserve back; without a name, `default`) |
| `party swap <slot\|member> <member> [equipment keep\|bag] [silent]` | `party swap 2 drifter` or `party swap guide drifter equipment bag silent` (the member in lineup slot 2, 1 being the leader, or the named lineup member goes to the reserve and `drifter` takes that slot; `silent`: no notice) |
| `warp <map> <marker> [followers <placement>] [quiet]` | `warp lighthouse_base door_inside` (`followers stacked`, `behind`, `up`, `down`, `left` or `right`: where the game stands the followers on arrival; left out, the game's own rule; `quiet`: the arrival names nothing, whatever the map's own rule for announcing an arrival) |
| `vehicle give <vehicle> <map> <marker>` | `vehicle give skiff harbor pier_end` (the party now has it, standing there) |
| `vehicle place <vehicle> <map> <marker>` | `vehicle place skiff harbor pier_end` (moves a vehicle the party has) |
| `vehicle remove <vehicle>` | `vehicle remove skiff` (the party no longer has it) |
| `vehicle off` | `vehicle off` (the party gets off the vehicle it rides, which stays where it stands; on foot, nothing happens) |
| `learn <member> <ability>` | `learn guide ward_song` (the member learns a technique or skill for good) |
| `follower <actor>` | `follower peddler` (walks with the party without joining it); `follower none` ends it |
| `money give <amount> [silent]` | `money give 30` (at least 1; `silent`: no notice) |
| `money take <amount> [silent]` | `money take 20` (the game keeps money at 0 or more) |
| `equip <member> <piece> [replace] [silent]` | `equip guide brass_dagger` (puts the piece on from the bag, by the game's equipment rules); `equip guide oak_staff replace` (puts the piece on from nowhere, and what was worn where it goes is gone, not bagged); `silent`: no notice |
| `heal <member>` | `heal guide` (the member's hit points and technique points refilled, nothing else) |
| `unequip <member> <piece>` | `unequip guide brass_dagger` (takes the worn piece off, back to the bag) |
| `register town <map>` | `register town saltgrass` (the town joins the places the party may return to, as if visited) |
| `unregister town <map>` | `unregister town saltgrass` (the town leaves that list until the party enters it again) |
| `lock player` | stops player input during the scene |
| `unlock player` | gives control back |

The `party` commands keep membership and order only: members keep their own levels, equipment and state. `party save` replaces an earlier snapshot of the same name, and a snapshot stays (in the save) after it is restored, so it can be restored again. `party restore` of a name nobody saved stops the event with a runtime error at that line, like any other runtime error, also while skipping. The game decides what a restore does with members who joined or left since the snapshot, and what a swap it cannot make does (`../game/README.md`, "Party snapshots and swaps"); in `../game` a member who joined since stays in the reserve, a member who left since comes back, and an impossible swap warns and changes nothing. `party swap` without `equipment` follows the game's rule for a member who leaves (`leave_equipment` in `../game`); `equipment keep` keeps the replaced member's pieces on it and `equipment bag` puts them in the bag. `party order` names each member once (`script.party_order_twice`); a name that is not in the lineup when it runs (a reserve member, or one who never joined) stops the event with a runtime error at that line, as `party restore` of an unknown snapshot does, also while skipping, and the lineup stays as it was. `silent` only drops the game's notice; the change itself is the same. With a registry the swap's and the order's members are listed `member` names; snapshot names are not listed.

The `vehicle`, `learn`, `follower`, `money`, `equip`, `unequip`, `register town` and `unregister town` commands (and `remove`, under [Actors](#actors)) change the game at once, like `give`, and apply while skipping. With a registry, `learn` names a listed `member` and `ability`, `follower` a listed `actor`, `equip` and `unequip` a listed `member` and `item`, `music area` a listed `audio` track, and `register town` and `unregister town` a listed `map`. A piece that does not fit, or is not held or worn, is the game's to refuse (`../game` warns and carries on). With a registry the vehicle must be listed on a `vehicle` line and the marker must be on the map, as for `warp`; they do not change the map the party is on. Where a vehicle may stand, and what happens to a party riding one that a script moves or removes, is the game's business (`../game/README.md`).

## Menus and rests

Each of these waits until the game is done with it.

| Command | Example |
| --- | --- |
| `shop <shop>` | `shop vendor_stall` (until the player leaves the shop) |
| `rest [<rest point>]` | `rest harbor_inn` (an inn's rules, such as its price, apply); `rest` alone heals the party for free |
| `save prompt` | lets the player save; the save is an ordinary one, so loading it does not come back into this event |
| `name entry <member>` | `name entry traveler` (until the player confirms a name) |
| `credits <credits>` | `credits wren_end` (plays the credits the game's data names, until the game says they finished; `../game` lists them in `game.json` `credits`) |

A skip stops at `shop`, `save prompt`, `name entry` and `credits`, because the player decides something there or watches it. A `rest` happens while skipping, without its usual presentation.

## Battles

```
battle lamp_room_moths opening enemy_first
win
	give brass_key
lose
	warp harbor pier_end
flee
	say guide @lighthouse.more_oil
end
```

`aboard <vehicle>` is optional and comes right after the encounter: the party fights riding that vehicle, which takes the commands while the members ride along (`battle reef_crabs aboard skiff`). With a registry, the vehicle must be listed on a `vehicle` line.

`opening` is optional: `normal` (the default), `party_first` or `enemy_first`.

`until` is optional and gives the battle a scripted end, after `opening` if both are written:

```
battle tide_wyrm until survive 3
battle tide_wyrm opening enemy_first until defeat wyrm_head
```

- `until survive <rounds>`: the battle also ends once the party has lasted that many rounds (1 to 999).
- `until defeat <enemy>`: the battle also ends when that enemy of the group falls. With a registry, the enemy must be listed on an `enemy` line.

A scripted end runs the `win` section. A victory or a defeat that happens at the same moment takes precedence.

The sections decide how the battle is set up:

- `win` is required. It may be empty.
- `lose` is optional. Without it, a defeat goes to the game-over screen and the script never sees it. With it, the script carries on in that section after a defeat.
- `flee` is optional. Without it, the player cannot escape this battle. To allow escape and simply carry on after `end`, write an empty `flee` section.

After the section that ran, the script carries on after `end`.

## String tables

A string table holds the text for one language. Keep one file per language, for example `en.strings` and `ja.strings`.

```
# Comments start with '#' at the start of a line.
language en

harbor.option_rest = The inn, I need a rest
market.closing_narration = The shutters rattle down.\nThe square empties.
```

- The first line that is not blank or a comment is `language <code>`.
- Every other line is `<id> = <text>`. IDs follow the rules for names. Each ID appears once per file.
- Spaces around the `=` and at the end of the line are dropped. In the text, `\n` is a line break and `\\` a backslash. A `#` inside the text is text.

Check the tables against the scripts:

```
build/event_cli strings check --table sample_text/en.strings --table sample_text/ja.strings samples/*.ev
```

It reports, as errors, an ID a script uses that a table lacks, and a translation that drops, adds or changes a name token or a control tag. Name tokens may come in any order, since word order differs between languages, and may change their case form (`{name_upper:moth_swarm}` in English, `{name:moth_swarm}` in Japanese), since capitalization differs too; the IDs must match. Control tags must come in the same order, each written the same: `{wait:30}` and `{wait:15}` are different tags. As warnings it reports an ID no script uses and an ID one language has and another lacks. Without script files it only compares the tables with each other. The command fails when there are errors, and with `--strict` on warnings too.

Some IDs are shown by the game itself, not by a script: speaker names, quest log and menu text. List them in a file and pass it with `--used`, so they are not reported as unused:

```
# One string ID per line, or a prefix ending in '*'.
speaker.guide
codex.*
```

An ID listed in full must be in every table, as if a script used it; an ID missing from one is an error at its line in the list. A prefix only marks the IDs that start with it as used. `check` takes `--used` too.

To move a scene from quoted text to IDs, print a proposed table:

```
build/event_cli strings extract samples/harbor.ev > harbor_proposed.strings
```

It lists every quoted text in the scripts with an ID of the form `<event>.<n>`, and the file and line it came from. It changes no file. Rename the IDs you want, add the lines to your tables, and replace each quoted text in the script with its `@id`.

## Name glossary

The glossary lists every renamed name: what the shipped release called it and its restored name.

```
# id | shipped name | restored name | reason
tide_lamp | Tidlamp | Tide Lantern | cut by the item name length limit
moth_swarm | MothSwm | Moth Swarm | cut by the enemy name length limit
```

One entry per line, fields separated by `|`. The reason is optional. In text, write a name token instead of the name. The game shows the restored name, or the shipped name when the player turns on "show shipped names". That setting only applies to English text; other languages always show the restored name.

A name token has three forms, the same ones `tools/text` writes:

| Token | Shows |
| --- | --- |
| `{name:tide_lamp}` | the name as the glossary writes it: `Tide Lantern`, or `Tidlamp` |
| `{name_upper:tide_lamp}` | in capitals: `TIDE LANTERN`, or `TIDLAMP` |
| `{name_lower:tide_lamp}` | in lowercase: `tide lantern`, or `tidlamp` |

Only the letters A to Z change case; other characters show as the glossary writes them.

List every line that mentions a glossary name:

```
build/event_cli names sample_text/glossary.txt --table sample_text/en.strings samples/*.ev
```

It reports each token, in any of the three forms, with the name it shows (add `--show-shipped` to see the shipped set), each name typed out instead of using a token, and each token that is broken or not in the glossary. Lines that use a string ID are checked in every table given. Typed-out names, broken tokens and unknown tokens make the command fail.

## Control tags

The interpreter does not interpret any control tag or name token. It gives the host each line (`Host::show_line`, or `Host::log_skipped_line` while skipping) with its text as written: the quoted text, or the string ID for the host to look up. The host resolves the ID, renders name tokens, and acts on the tags. These come from `tools/text` string table exports:

| Tag | What the host does |
| --- | --- |
| `{page}` | Ends a page of the line: the host waits for the player to confirm, clears the box and shows the rest. The line is done after its last page. |
| `{wait:N}` | Pauses the text reveal at that point. `N` is a whole number; this format does not fix its unit. Shows nothing. |
| `{portrait:ID}` | Switches the speaker's portrait to `ID` from that point. The `as <portrait>` of `say` is the portrait the line starts with. Shows nothing. |
| `{var:ID}` | Shows a value the game holds at runtime, such as a party member's name. `ID` is the game's name for it, not a script variable. |

Any other `{word}` or `{word:value}` is a control tag too, and also goes to the host as written. The checks never reject a tag by its name: `strings check` and the strict check compare tags between languages, and the registry does not list them. `time` measures the text as written, so tags and name tokens count as characters.

## Timing a scene

`time` plays one event without rendering and reports how long it takes, once for every combination of choice options and allowed battle results:

```
build/event_cli time --config sample_text/timing.cfg --table sample_text/en.strings samples/harbor.ev harbor_arrival
```

For each path it prints the choices taken and the total time, split into dialogue (a line or choice is on screen), action (an action or battle is running and no line is shown) and wait (only `wait` is running). The parts add up to the total. Each run starts with every flag false and every variable 0; set others with `--set flag,flag` and `--var name=3`. A line's time is its character count divided by the text speed, plus the line pause. Pass `--table` so lines that use string IDs have text to measure.

### Timing configuration

```
# Comments start with '#'.
text_speed 30          # characters per second; 0 means instant
line_pause 0.25        # added to every line
choice_time 0          # how long each choice stays up
battle_time 0          # how long each battle lasts
duration move 1.5      # every move
duration move traveler 2.5   # moves of one actor
```

`duration` takes an action name, an optional subject (actor, camera, panel or track) and seconds. The action names are `move`, `face`, `anim`, `show`, `hide`, `panel_show`, `panel_hide`, `panel_clear`, `camera_cut`, `camera_move`, `camera_to`, `camera_reset`, `fade_in`, `fade_out`, `shake`, `music_play`, `music_stop`, `music_fade`, `ambient_play`, `ambient_stop`, `sound`, `warp` and `place`. Menus and rests take no time. An action with no `duration` lasts the seconds written in the script (fades, camera moves, `camera to` and `camera reset`, shakes, music fades; a `music play` fade is the game's to play and takes no script time) or a standard animation's own (see [Actors](#actors)), or no time at all. The game's data carries the same table (`presentation.durations` in `game.json`, see `../game/README.md`), and the game reports each action's seconds by this rule (`events::action_seconds`), so an engine and this tool time a scene alike.

## Lint

`lint` looks for likely mistakes in scripts that compile. Every finding is a warning; `--strict` makes the command fail when there are any.

- A flag set or cleared but never tested, or tested but never set or cleared, by any script. The same for variables. The game may read or write some of these itself, so treat them as questions.
- An event that no other event calls and that is not an entry event. Entry events are the ones the game starts itself; list them with `--entry harbor_arrival,market_haggle` or in a file with one name per line, given with `--entries`.
- Two options of a `choice` with identical branches, or an `ask` whose `yes` and `no` do the same thing, unless it records the answer with `into`.
- A command right after `return` or `goto` in the same block, which nothing can reach unless a `label` comes first.

## Registry

The registry lists the game's content, so `check --registry` can reject a name the game does not have, such as a misspelled actor or a flag nobody declared. Without a registry any name compiles.

```
# Comments start with '#'.
actor guide innkeeper keeper traveler vendor
marker door_inside pier_end stall_counter
camera pier_wide stall_front
layout full top_left top_right
audio tide_theme harbor_gulls bell_chime
animation bow shrug wave
portrait cheerful strained
item brass_key harbor_map
member guide traveler
encounter lamp_room_moths
map harbor lighthouse_base
map_markers harbor pier_end stall_counter
map_markers lighthouse_base door_inside
event_map harbor harbor_arrival
enemy lamp_moth
vehicle skiff
shop vendor_stall
rest harbor_inn
picture harbor_dawn storm

flag harbor.met_guide
flag scene.door_open local default true
var harbor.first_stop
var market.offer local default 30
```

- A kind and one or more names per line. The kinds are `actor` (also every `say` speaker and every `show`, `move`, `place`, `face`, `anim`, `remove` and `look` subject), `marker` (`move`, `place`, `face`, `camera to` and `warp` targets and `via` markers), `camera`, `layout` (the `layout` of `panel show`), `audio` (music, ambient sounds and sound cues), `animation` (`anim` and the `with` of `show` and `hide`; the standard animations need no line), `portrait` (the `as` of `say`), `item` (also the `item` test), `member` (`party add`, `party remove`, both members of `party swap`, every member of `party order`, `name entry` and the `party` test), `encounter`, `enemy` (`until defeat` and `look ... enemy`), `vehicle` (`battle ... aboard`, the `vehicle` commands and the `vehicle` and `aboard` tests), `ability` (`learn`), `map`, `shop`, `rest`, `credits` (the `credits` command) and `picture` (`picture show` and a named `picture hide`; checked only when the registry lists at least one). Panel IDs are not listed; each scene names its own.
- `map_markers <map> <marker>...` lists the markers on one map; they count as listed markers. A marker on several maps is listed for each. `warp <map> <marker>` to a marker that is not on that map is an error. The checker also follows the map the party is on through each event, from its last `warp` (and from the start, see `event_map`), so a `move` to a marker on another map is an error too. Where the map cannot be known (after a branch that warps on one side only, a `call`, a `label`, or in a loop that warps), nothing more is checked until the next `warp`.
- `event_map <map> <event>...` says the game starts those events on that map, for example from a hook in that area. An event listed for one map starts the move check on it; one listed for several, or none, starts with the map unknown.
- `enemy <name>...` lists the enemies a `battle ... until defeat` may name.
- Every map named on a `map_markers` or `event_map` line must be on a `map` line.
- `flag <name>` and `var <name>` declare one flag or variable each, with `global` (the default) or `local`, and `default <value>` (`true` or `false` for a flag, an integer for a variable). Using a flag as a variable, or the other way round, is an error.
- A `local` flag or variable belongs to one run of an event: it starts at its default each time the game starts an event, is shared with the events that event calls, is kept in mid-event saves, and is never part of the game's own state.
- A global default is for the game to apply when it starts a new game; the scripts do not apply it.

## Strict check

`check --strict` is the gate for shipped scripts. On top of the normal checks it fails on:

- quoted text anywhere a player sees it (`say`, `narrate`, prompts and options): every such text must be a string ID, so it can be translated;
- any warning, including an ignored `on skip` block.

Give `--glossary` to fail on glossary names typed out instead of written as name tokens, and on broken or unknown tokens in any of the three forms, in the scripts and in every table given. Give `--table` to run the string table checks; their errors fail the check, and with `--strict` their warnings do too. Give `--used` with the IDs the game shows itself (see [String tables](#string-tables)).

## Error messages

The checker reports every problem it finds as `file:line: error: message`. Each diagnostic also carries a text key and its parameters (`Diagnostic::key` and `params`), so a tool can show it in another language; `diagnostic_text()` has the English template of every key. It catches:

- unknown commands, and missing, extra or wrong-type arguments
- blocks without an `end`, and an `end`, `else`, `option`, `yes`, `no`, `win`, `lose` or `flee` in the wrong place
- unknown or duplicate labels, unknown or duplicate events
- branches that can never run
- commands that are not allowed inside `together` or `race`, or in a background event, a background event calling one that is not, and a `spawn` of an event that is not a background one
- a choice with fewer than two options, and duplicate `yes`, `no`, `win`, `lose` or `flee` sections
- a battle without a `win` section
- with a registry: names it does not list, and flags and variables that are undeclared or used as the other type
