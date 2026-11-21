# The whole imported game

`build_all.py` runs the converters and merges their output into one game directory, `source-material/import/game_full/`, with the battle data beside it in `source-material/import/core/` and one asset directory for the sample in `source-material/import/assets_full/`. Nothing of the placeholder adventure is left in it. Then it runs `game_cli --check` on it. Converted data stays in `source-material/`, which git ignores; never commit it.

```bash
R=PATH/TO/retranslation   # holds ps4disasm/ and work/dialogue_full.json
python3 -I tools/import/build_all.py --disasm $R/ps4disasm --rom PATH/psiv-usa.md \
	[--dump ~/opencode/psiv-dump] [--retranslation $R/work/dialogue_full.json] \
	[--names PATH/names-usa.tsv] [--merge-only] [--no-audio] [--no-check]
cd bindings && dotnet run --project monogame/Psiv.Sample -- --data ../source-material/import/game_full \
	--assets ../source-material/import/assets_full
```

`--rom` defaults to `PSIV_ROM`, then `source-material/usa/psiv-usa.md`. `--merge-only` skips the text and battle converters and the first maps run, and merges what is already in `source-material/import/`. `--no-audio` skips `convert_audio.py` and merges the audio already rendered. The exit code is the check's. Logs go to `source-material/import/build/logs/`.

## Steps

1. `convert_text.py`, `convert_battle.py` and `convert_maps.py`, into their default folders (`text/`, `core/` and `game/`, `areas/`).
2. A base directory (`build/base/`): the battle import's `game.json` with no areas, scripts, actors, flags, journal entries, cameras, portraits, animations or music; the generic panel layouts and durations, and the `game.*` and `ui.*` text keys (without the placeholder's track titles) stay, taken from `game/data/text/en.json` and the battle import's table, so a battle import older than the game code still has every key the game and the sample read. An empty journal and an empty glossary.
3. `convert_events.py --scratch build/game_ev --game-data build/base`: the converted areas, the text tables, the scripts, flags, actors, audio ids and vehicles.
4. `convert_maps.py --game-data build/game_ev --scratch game_full`: the map variants' events and the maps import's talk points (the same hook ids as the scripts' `npc.*` and `spot.*` events).
5. The events import's `run_hooks` (run-event triggers and the new game's opening) go into the areas, and the `game.json` fields only the whole game knows: `core_data` (`../core`), `clear_flag` and `outside_experience_until`, and a `ui.track.*` title per audio id for the sample's sound test.
6. A test that no actor, flag, area or script of the placeholder is left.
7. `convert_audio.py --game game_full` ([AUDIO.md](AUDIO.md)), whose manifest covers the audio ids `game_full` uses, so it runs after it.
8. `assets_full/`: the art import's `source-material/import/assets/` (when there is one) and the audio import's `audio/`, files hard-linked, manifests merged (lists joined, a later entry of the same kind and id replacing an earlier one, objects merged).
9. `game/build/game_cli --check game_full`.

`game.json` choices:

| Field | Value | Source |
|---|---|---|
| `title` | Phantasy Star IV | |
| `start` | `piata_academy`, `spawn_31_19`, north; lineup Chaz at level 1; 500 meseta; no items | The maps import's start; `loc_44414` (the new game: 500 meseta, empty inventory). Chaz starts alone so that `Event_GameStart` adds Alys at her join level (7) |
| `outside_experience_until` | `story.reunion` | `Battle_VictoryMessage`: members outside the party share experience until `EventFlag_Reunion` |
| `clear_flag` | `story.profound_darkness` | `Cutscene_Ending` runs once it is set |
| `vehicles` | Every vehicle crosses floor and soft ground, the Hydrofoil also water; the Ice Digger breaks barriers until the party leaves the area; each is called by its key item; speed 200; no encounter table | The events import (`TileColl*Ptrs`; the vehicle battles' formation groups are not converted) |
| `glossary` | empty | The text import's `glossary_shipped.csv` is a `tools/text` list, and the converted text has typed names, not name tokens |
| `presentation.music` | none | No converter writes title, victory, defeat or area music ids |

## Result

`game_cli --check source-material/import/game_full`: `OK: no problems.`

| | |
|---|---|
| Core | 5 statuses, 269 abilities (38 of them enemy skill copies, [README.md](README.md)), 26 items, 130 equipment pieces, 11 characters, 3 vehicles, 153 enemies, 531 encounters, 53 combos |
| Game | 356 areas, 883 markers, 3,188 exit cells, 1,552 hooks (1,312 talk points, 3 map variant hooks, 237 run-event and opening hooks), 50 shops, 18 rest points, 144 chests, 848 encounter zones, 51 script files, 3,527 events, 338 flags (194 plus 144 chest flags), 22 actors, 141 prices |
| Text (en) | 1,163 game text keys, 1,867 dialogue strings |
| Assets | 447 sounds (394 music, 53 cues) in `assets_full`; the sample's `--check-assets` on it: `OK: no problems.` |

The strict script check against the registry `game_cli` builds, the string check and `event_cli run` on every non-message event are in [EVENTS.md](EVENTS.md).

Two problems the merge showed were fixed in `convert_maps.py` (separate commits; [MAPS.md](MAPS.md)): talk points are placed with the original's order (interaction areas before objects, so the academy basement's Igglanova battle has its cell) and never cut a way in off from the rest of an area (Hahn's blocks walled off the basement for good); and the ten chests a new game already marks as opened are left out.

## Playthrough

`tools/import/opening.txt` plays the opening on `game_full`:

```bash
game/build/game_cli --data source-material/import/game_full --seed 2 --auto-battle \
	--script tools/import/opening.txt --saves EMPTY_DIR
```

It runs through the intro (Chaz's house, Aiedo, Motavia, the scrolling text), Chaz alone at the academy, Alys found, the principal, the Piata inn, Hahn joining at the basement stairs, the basement's chests and the Igglanova, the principal's confession, Zema and Professor Holt turned to stone in Birth Valley, Rune at Molcum, the valley maze to Tonoe and the Alshline four floors down, the Alshline used at Zema, the Zema Igglanova, and the Bio-plant, where Rika joins and the party is sent to Zio's Fort: about 17 minutes of play time and 40 battles. The opening's events start from the hooks the events import adds: the new game's load hook, flag hooks (Chaz alone, the principal's suspicion, the basement containers, after the Igglanova, the Alshline found and used), step hooks (Alys found, Rika) and talk points.

With the battle rules of rules version 12 (`affinity_divisor` 200, `magic_defense`, party instant defeat, [README.md](README.md)), **17 of seeds 1 to 20 clear the opening** (before: 1 of 10). The three that do not:

* Seed 12: four Sensor Bits on Bio-plant B3 hit Alys and Hahn for 29 to 37 with their basic attack (attack 52 against defense 20 to 25 at levels 6 to 9).
* Seeds 16 and 17: Chaz, Alys and Hahn fall in Tonoe's basement one battle after another (Abe Frogs, Toadstools, Blobs) and nothing stands them up, so Rune meets the next group alone.

Sampled hits match the ROM's formula (`Battle_CalculateDamage`, the ROM's stats) to the unit at the same spread: an Abe Frog's attack on Chaz at level 5 (13, 34 and 55 at spreads 8, 64 and 120, both ways), Rune's Giwat on Juza (90 to 125, mean 108; the remake log shows 104 to 116), the Shadowsabr's Air Slash at half HP (about 60 on Alys), and the Ripper's Fire Breath (mean 72 before magic defense). The losses come from the route: it moves on at the levels the story first allows (Chaz 5 to 6 in Tonoe's basement, about 9 at Zio's Fort), auto-battle uses no items, and the script visits no inn or church between the Piata inn and Aiedo.

`tools/import/zio_fort.txt` continues the opening (the maps import's; run `opening.txt` and it as one script). Without its `dev level` lines, every seed of 1 to 20 falls: 3 in the opening, 10 to the random battles of Zio's Fort (Rippers, Shadowsabrs, Speards with a Tech User, Infant Worms) and 7 to Juza (1,523 HP; seed 6's party took him to about 350 HP with Rune alone standing). The party reaches Zio's Fort at levels 6 to 10 with 3,000 to 4,000 meseta unspent beyond the script's purchases. With the `dev level` lines (everyone at 20), seeds 4 and 6 beat Juza, play the first Zio battle (two rounds of Waiting, then the scripted end, [README.md](README.md)), Alys wounded at Krup, the Machine Center and its Control Key, and stop at the Land Rover: `evt.getting_land_rover` seats Chaz, Gryz, Rika and Demi and ends when anyone else is in the party (`loc_6E0D2`; now a `party` test), and the route still has Rune, because it skips `cut.dorin` (Rune leaves, Gryz comes back). Seed 2 falls in Zio's Fort even at level 20.

`game_cli --bot --encounters random --route tools/import/opening.txt --goal story.bio_plant_escape` plays the same route.

Along the way: Hahn's fee (100), the 300 and 1,000 meseta deals are not paid (no money command); Hahn says "Long time no see" in the principal's office before he has met the party, because objects the original shows only later stand there from the start; the Alshline's message has Gryz speak although the script skipped Tonoe's Gryz scenes; enemies that a summoner brings in mid-battle print as `?` in the terminal (`Runner::battleName` keeps the names from the battle's start).

## What cannot be reproduced yet

Each needs a change in core or the game; the converters already have the data for it.

### Core

Covered now and used: the damage scale (`affinity_divisor`), magic defense, instant defeat on the party (`vulnerable`, `element`), `next_form_at`, two hands (`shield`, `hands: 2`), key items without effects. Still needed (the same list as [README.md](README.md), "Core changes these need"):

1. **`ambushed`** set on an Enemy first opening (`loc_B62A`), kept until an ambush, hit-by-attack, hit-by-ability or hit-by-technique override reads it.
2. **`merge` with another enemy:** an enemy field `merges_with`, and a transform with no partner (Infant Worm).
3. **Encounter gaps:** `null` entries in an encounter's `enemies` as free positions, so a summoner stands in the middle with both sides free.
4. **`split`** (the user leaves without rewards and N of its `summons` take free positions) for Fract Ooze, and a `self_destruct` ability flag for Explosion and Cyanicbomb.
5. **A fixed `power` on a `modify_stat` raise:** Reinforce (+20 to all), the equipment raises (+32, +48, +64).
6. **Items that are not used up** (`consumed: false`) for the Eclipse Torch, and equipment `use` with the piece's own power, usable by any member from the bag.
7. **The combo loader's castability check** counting abilities a character gains outside the level table, for Silent Wave, Shootinstr, Destruct and Circuitbrk.
8. **Elemental affinities on armor.**
9. **Equipment drops** (59 formation drops).
10. **`modify_stat` on `magic_defense`**, so magic-defense-up effects lower elemental damage again (they raise mental now).
11. **An enemy `attack_element`**, so the 28 energy and electric attackers read the target's affinity and Defend leaves them alone.
12. **Death properties for `instant_defeat`'s `element`** (holyword, brose, biological, mechanical, destroy as their own affinity table), so the party's death abilities roll with each enemy's factor instead of 4.
13. **`effectivenessOf` against the normal affinity (100)**, not the divisor: with `affinity_divisor` 200 every ordinary hit is labeled resisted.
14. **Per-ability attack stat** (an effect field naming the user's stat: strength, mental or the attack value), so enemy skills need no per-enemy copies and party skills that read strength stop reading the attack value.

### Game


15. **Encounter rate (ENC-005).** A zone's `random` gets `grace_steps` (10, counted from every map load and battle) and `chance_per_step` (32: a battle when a roll of 1 in N comes up), and the counter skips a step when any of the 8 cells around the leader is an exit (`RunRandomBattles`); `game.json` vehicles get their own `chance_per_step` (128). The maps import writes `min_steps` 10 and `max_steps` 72 now, the same mean.
16. **Exits with `require_flag`** (or a `changes` entry that holds until its flag is set, [MAPS.md](MAPS.md)): a wall cell until the flag is set. `changes` (a cell another tile while a flag is set) and pits are in, but a door cannot stay shut until a flag. The 120 doors the maps import opens from the start (the tech dungeons' doors, Zema's locked houses) and the world maps' flag-gated patches (the spaceports appearing, Mile destroyed) would then follow the story.
17. **Ports that close:** a port `until` flag, so the Air Castle drops out of the ship's menu after `story.lashiec`.
18. **Objects that come and go.** An interact hook whose `require_flag` or `block_flag` gates it off is not solid (`Area::walkable`, `area.cpp`, and the same in `crossCheck`'s reachability). The maps import would then put the `MapDataMan_*` flags (127 routines) on the objects' talk points and drop its rule that a talk point never cuts a way in off: Hahn would block the basement stairs until he joins, the Igglanova until it is beaten.
19. **Money in scripts** (not in yet): `money add N`, `money take N` and a condition `money >= N`. 7 NOTEs: Hahn's 100, the 300, 500 and 1,000 meseta deals, the 50,000 meseta bail, the 500 meseta penguin, a reward computed at run time.
20. **`equip <member> <piece>`**, replacing what the slot held. 21 pieces are given to the bag instead: Rune's gear at Ladea Tower, Elsydeon, the Reunion's Laconian and Mahlay sets.
21. **Vehicles.** Soft ground, barriers and `call_item` are in and used (the maps import writes sand as `:` and ice blocks as `%`; the events import gives each vehicle its item). Left: the original's vehicles cross only collision 0 and sand among the cells walkable on foot (codes 2 to 7 stop them), which needs a floor kind vehicles cannot cross; the vehicle encounter groups are not converted.
22. **Area music from a script:** a command that changes the area's track for good (`Saved_Sound_Index`, 32 NOTEs), and area music ids (`music`, which needs the converted music in `presentation.audio`).
23. **A flag hook that fires once when its flag becomes set,** with no blocking flag (`once: true`). Nine run-event triggers are load hooks now and wait for the next entry: the ending after Profound Darkness falls, Lashiec's and D-Elm-Lars's aftermath, the Climate Center's forced battle, and others.
24. **Run-events that test the tile under the leader** (elevators, moving platforms, conveyor belts, recovery spots, Garuberk Tower's doors) need the runtime layout: a script command or hook that changes map cells, and a hook on a tile kind. 9 triggers are unhooked for this.
25. **Actors for the original's objects:** their sprite, movement routine, facing and whether they can be talked to (`bset/bclr #3, $2(a4)` in each `FieldObj_*`): about 1,250 anonymous townspeople would need ids and `speaker.<id>` names.

### Found by the playthroughs ([PLAYTHROUGH.md](PLAYTHROUGH.md))

26. (Core) **Experience and stats per level from the character tables.** `CharLevelTablePtrs` gives each character a 22-byte row per level: the first long is the total experience for that level (`BattleResults_PartyExp`), then HP, TP, the four stats and the skill uses. Core uses `15 * level^2 + 10` and `base + growth * (level - 1)`: Chaz needs 2,170 experience for level 8 where the ROM asks 2,933, and 37,240 for level 20 where it asks 51,871, so the remake's party levels faster than the original's. A character field `levels` (experience, hp, tp, strength, mental, agility, dexterity per level) would let the battle import write the ROM's rows.
27. (Core) **Opening moves.** An enemy field naming the abilities of its first turns, in order, before its slots: the fortress Zio of Nurvus (`EnemyAttack_Zio`: Mag.Barrir, then Nightmare, then Black Wave every turn), Zio 2 (Mag.Barrir first), and the other routines that count turns. Without it the Nurvus Zio's Black Wave (instant defeat, no roll) fells one member a turn from the first round.
28. (Core) **Transform on use.** The Psyco-Wand used on the fortress Zio turns him into Zio 2 (`BattleObj_PsycoWand`, `loc_3CF60` swaps the enemy id; `loc_7F22` refills his stats from Zio 2's record): an effect `transform` with `from` and `into` enemy ids on the piece's `use`, so boss_06 can be won. Today the battle import writes the wand's use as `strip_modifiers`, and boss_06 cannot be won (the Nurvus playthrough skips it, PLAYTHROUGH.md).
29. (Game) **A chest's flag starts flag hooks at once.** `Session::openChest` sets the chest flag but nothing settles the field, so a flag hook gated on it (the Alshline found, the Canceller's map update) waits for the next menu close or step; `wait` does not settle either. The original's run-events and map updates poll every frame. `openChest` (or `interact` after a chest) should call `settleField()`.
30. (Game) **The data check's standing cells.** `crossCheck` accepted a talk point whose only reached neighbour was an exit cell (the rusted door of Tonoe's storage room), where the party cannot stand: stepping on an exit leaves the area. The beside-floor test should skip exit cells, as the maps import now does.

### Converters

* Maps: 156 talk points with no cell; the 120 opened doors until change 16.
* Routes: `zio_fort.txt` needs `cut.dorin` before the Machine Center, and both scripts would hold up without `dev level` only with a party nearer the original's levels (more battles before Tonoe and Zio's Fort, gear bought with the money the route carries, items used between battles).
* Events: the 7 item tests and the Land Rover's seat check are `item` and `party` tests; no event tests party membership otherwise. Conditions on money, the leader, a free fifth slot, map ids, music and object state stay NOTEs; 12 run-event triggers are unhooked (9 for change 24, 3 whose cells are walls in the static layout).
* Text: name tokens and a game glossary, so the restored names can be shown.
