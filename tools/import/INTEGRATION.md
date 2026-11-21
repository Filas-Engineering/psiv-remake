# The whole imported game

`build_all.py` runs the four converters and merges their output into one game directory, `source-material/import/game_full/`, with the battle data beside it in `source-material/import/core/`. Nothing of the placeholder adventure is left in it. Then it runs `game_cli --check` on it. Converted data stays in `source-material/`, which git ignores; never commit it.

```bash
R=PATH/TO/retranslation   # holds ps4disasm/ and work/dialogue_full.json
python3 -I tools/import/build_all.py --disasm $R/ps4disasm --rom PATH/psiv-usa.md \
	[--dump ~/opencode/psiv-dump] [--retranslation $R/work/dialogue_full.json] \
	[--names PATH/names-usa.tsv] [--merge-only] [--no-check]
```

`--rom` defaults to `PSIV_ROM`, then `source-material/usa/psiv-usa.md`. `--merge-only` skips the text and battle converters and the first maps run, and merges what is already in `source-material/import/`. The exit code is the check's. Logs go to `source-material/import/build/logs/`.

## Steps

1. `convert_text.py`, `convert_battle.py` and `convert_maps.py`, into their default folders (`text/`, `core/` and `game/`, `areas/`).
2. A base directory (`build/base/`): the battle import's `game.json` with no areas, scripts, actors, flags, journal entries, cameras, portraits, animations or music; the generic panel layouts and durations, and the `game.*` and `ui.*` text keys (without the placeholder's track titles) stay. An empty journal and an empty glossary.
3. `convert_events.py --scratch build/game_ev --game-data build/base`: the converted areas, the text tables, the scripts, flags, actors, audio ids and vehicles.
4. `convert_maps.py --game-data build/game_ev --scratch game_full`: the map variants' events and the maps import's talk points (the same hook ids as the scripts' `npc.*` and `spot.*` events).
5. The events import's `run_hooks` (run-event triggers and the new game's opening) go into the areas, and the `game.json` fields only the whole game knows: `core_data` (`../core`), `clear_flag` and `outside_experience_until`, and a `ui.track.*` title per audio id for the sample's sound test.
6. A test that no actor, flag, area or script of the placeholder is left, then `game/build/game_cli --check game_full`.

`game.json` choices:

| Field | Value | Source |
|---|---|---|
| `title` | Phantasy Star IV | |
| `start` | `piata_academy`, `spawn_31_19`, north; lineup Chaz at level 1; 500 meseta; no items | The maps import's start; `loc_44414` (the new game: 500 meseta, empty inventory). Chaz starts alone so that `Event_GameStart` adds Alys at her join level (7) |
| `outside_experience_until` | `story.reunion` | `Battle_VictoryMessage`: members outside the party share experience until `EventFlag_Reunion` |
| `clear_flag` | `story.profound_darkness` | `Cutscene_Ending` runs once it is set |
| `vehicles` | Land Rover and Ice Digger cross floor, the Hydrofoil water; speed 200; no encounter table | The events import (the vehicle battles' formation groups are not converted) |
| `glossary` | empty | The text import's `glossary_shipped.csv` is a `tools/text` list, and the converted text has typed names, not name tokens |
| `presentation.music` | none | No converter writes title, victory, defeat or area music ids |

## Result

`game_cli --check source-material/import/game_full`: `OK: no problems.`

| | |
|---|---|
| Core | 5 statuses, 231 abilities, 23 items, 130 equipment pieces, 11 characters, 3 vehicles, 153 enemies, 531 encounters, 53 combos |
| Game | 356 areas, 883 markers, 3,188 exit cells, 1,477 hooks (1,237 talk points, 3 map variant hooks, 237 run-event and opening hooks), 50 shops, 18 rest points, 144 chests, 848 encounter zones, 51 script files, 3,527 events, 338 flags (194 plus 144 chest flags), 22 actors, 141 prices |
| Text (en) | 1,136 game text keys, 1,867 dialogue strings |

The strict script check against the registry `game_cli` builds, the string check and `event_cli run` on every non-message event are in [EVENTS.md](EVENTS.md).

Two problems the merge showed were fixed in `convert_maps.py` (separate commits; [MAPS.md](MAPS.md)): talk points are placed with the original's order (interaction areas before objects, so the academy basement's Igglanova battle has its cell) and never cut a way in off from the rest of an area (Hahn's blocks walled off the basement for good); and the ten chests a new game already marks as opened are left out.

## Playthrough

`tools/import/opening.txt` plays the opening on `game_full`:

```bash
game/build/game_cli --data source-material/import/game_full --seed 2 --auto-battle \
	--script tools/import/opening.txt --saves EMPTY_DIR
```

With seed 2 it runs to its end in 17 minutes of play time and 39 battles: the intro (Chaz's house, Aiedo, Motavia, the scrolling text), Chaz alone at the academy, Alys found, the principal, the Piata inn, Hahn joining at the basement stairs, the basement's chests and the Igglanova, the principal's confession, Zema and Professor Holt turned to stone in Birth Valley, Rune at Molcum, the valley maze to Tonoe and the Alshline four floors down, the Alshline used at Zema, the Zema Igglanova, and the Bio-plant, where Rika joins and the party is sent to Zio's Fort. The opening's events start from the hooks the events import adds: the new game's load hook, flag hooks (Chaz alone, the principal's suspicion, the basement containers, after the Igglanova, the Alshline found and used), step hooks (Alys found, Rika) and talk points.

`game_cli --bot --encounters random --route tools/import/opening.txt --goal story.bio_plant_escape --seed 2` finishes too: 39 battles, 1,019 s.

Where it stops, and why:

* **Zio's Fort cannot be reached.** On the converted Motavia, the part with Kadary, Zio's Fort, the Mota spaceport and Aiedo is cut from the Piata side by mountains (collision 8), water and sand ($A, solid on foot in `TileCollNormalPtrs`). The data check passes, because the opening's script warp to Aiedo and the ports count as ways in. Which path the original opens there (a flag-gated patch of the world map, or a misread band of the walk layer) was not found; it is the maps import's to find.
* **The party wipes on 9 of the first 10 seeds**: two on Motavia before Zema, seven between Tonoe's basement and the Bio-plant (all of those after the Alshline). Remake hits land about twice as hard as the original's (core change 1 below), and auto-battle uses no items.
* **The Mile sand worm** (`boss_02`, 1,489 HP) beats a party of this level for the same reason, so the script does not enter Mile. Its flag only changes what Mile's people say.
* Along the way: Hahn's fee (100), the 300 and 1,000 meseta deals are not paid (no money command); Hahn says "Long time no see" in the principal's office before he has met the party, because objects the original shows only later stand there from the start; the Alshline's message has Gryz speak although the script skipped Tonoe's Gryz scenes; enemies that a summoner brings in mid-battle print as `?` in the terminal (`Runner::battleName` keeps the names from the battle's start).

## What cannot be reproduced yet

Each needs a change in core or the game; the converters already have the data for it.

### Core

1. **Damage scale.** `formulas::damage` multiplies by `affinity / 200` instead of `/ 100`, and a physical hit without a weapon element uses affinity 100 (Defend 50). With affinities at 50 × property this is the ROM's property / 4. Bump `kRulesVersion`.
2. **Magic defense.** A `magic_defense` stat (enemy record byte 11, the armor's magic-defense bonus) that elemental damage subtracts instead of the target's mental, and that magic-defense-up effects raise.
3. **Instant death on the party.** `vulnerable` for characters, or better the ROM's rule: an effect field naming the element whose affinity scales the roll, affinity 0 being immunity.
4. **`ambushed`** set on an Enemy first opening (`loc_B62A`), kept until an ambush, hit-by-attack, hit-by-ability or hit-by-technique override reads it.
5. **`merge` with another enemy:** an enemy field `merges_with`, and a transform with no partner (Infant Worm).
6. **`next_form_at`** (percent of maximum HP) so Profound Darkness changes form at half HP; the converter would then write the ROM HP.
7. **Encounter gaps:** `null` entries in an encounter's `enemies` as free positions, so a summoner stands in the middle with both sides free.
8. **`split`** (the user leaves without rewards and N of its `summons` take free positions) for Fract Ooze, and a `self_destruct` ability flag for Explosion and Cyanicbomb.
9. **A fixed `power` on a `modify_stat` raise:** Reinforce (+20 to all), the equipment raises (+32, +48, +64).
10. **Items that are not used up** (`consumed: false`) for the Eclipse Torch, and equipment `use` with the piece's own power, usable by any member from the bag.
11. **The combo loader's castability check** counting abilities a character gains outside the level table, for Silent Wave, Shootinstr, Destruct and Circuitbrk.
12. **Elemental affinities on armor.**
13. **Equipment drops** (59 formation drops).

### Game

14. **Encounter rate (ENC-005).** A zone's `random` gets `grace_steps` (10, counted from every map load and battle) and `chance_per_step` (32: a battle when a roll of 1 in N comes up), and the counter skips a step when any of the 8 cells around the leader is an exit (`RunRandomBattles`); `game.json` vehicles get their own `chance_per_step` (128). The maps import writes `min_steps` 10 and `max_steps` 72 now, the same mean.
15. **Exits with `require_flag`:** a wall cell until the flag is set. The 120 doors the maps import opens from the start (the tech dungeons' doors, Zema's locked houses) and the world maps' flag-gated patches (the spaceports appearing, Mile destroyed) would then follow the story.
16. **Ports that close:** a port `until` flag, so the Air Castle drops out of the ship's menu after `story.lashiec`.
17. **Objects that come and go.** An interact hook whose `require_flag` or `block_flag` gates it off is not solid (`Area::walkable`, `area.cpp`, and the same in `crossCheck`'s reachability). The maps import would then put the `MapDataMan_*` flags (127 routines) on the objects' talk points and drop its rule that a talk point never cuts a way in off: Hahn would block the basement stairs until he joins, the Igglanova until it is beaten.
18. **Money in scripts:** `money add N`, `money take N` and a condition `money >= N`. 7 NOTEs: Hahn's 100, the 300, 500 and 1,000 meseta deals, the 50,000 meseta bail, the 500 meseta penguin, a reward computed at run time.
19. **An item condition:** `has <item> [count]`. 6 branches: the Short Cake, Wood Carving, Perolymate, Pennant and Pengu-Feed.
20. **`equip <member> <piece>`**, replacing what the slot held. 21 pieces are given to the bag instead: Rune's gear at Ladea Tower, Elsydeon, the Reunion's Laconian and Mahlay sets.
21. **Vehicles.** A terrain for sand (collision $A, solid on foot, crossed by the Land Rover: `TileCollLandRoverPtrs` passes only codes 0 and $A) in the area map, and `crosses: ["sand"]`; the Ice Digger's and Hydrofoil's tables likewise. In the original a vehicle is an item used anywhere on its world, so a summon (an item effect that places the vehicle at the leader) would replace the fixed markers. The vehicle encounter groups are not converted yet.
22. **Area music from a script:** a command that changes the area's track for good (`Saved_Sound_Index`, 32 NOTEs), and area music ids (`music`, which needs the converted music in `presentation.audio`).
23. **A flag hook that fires once when its flag becomes set,** with no blocking flag (`once: true`). Nine run-event triggers are load hooks now and wait for the next entry: the ending after Profound Darkness falls, Lashiec's and D-Elm-Lars's aftermath, the Climate Center's forced battle, and others.
24. **Run-events that test the tile under the leader** (elevators, moving platforms, conveyor belts, recovery spots, Garuberk Tower's doors) need the runtime layout: a script command or hook that changes map cells, and a hook on a tile kind. 9 triggers are unhooked for this.
25. **Actors for the original's objects:** their sprite, movement routine, facing and whether they can be talked to (`bset/bclr #3, $2(a4)` in each `FieldObj_*`): about 1,250 anonymous townspeople would need ids and `speaker.<id>` names.

### Converters

* Maps: the Kadary side of Motavia (above); 231 talk points with no cell; the 120 opened doors until change 15.
* Events: conditions on map ids, music and object state stay NOTEs; 12 run-event triggers are unhooked (9 for change 24, 3 whose cells are walls in the static layout).
* Text: name tokens and a game glossary, so the restored names can be shown.
