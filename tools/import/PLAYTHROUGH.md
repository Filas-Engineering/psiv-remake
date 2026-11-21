# Playthroughs of the imported game

Scripted runs of `game_full` (built by `build_all.py`), chapter by chapter in the original's order. Each script continues the one before it, so a chapter is played by concatenating the scripts:

```bash
cat tools/import/opening.txt tools/import/zio_fort.txt tools/import/ladea_nurvus.txt tools/import/zelan_dezolis.txt \
	tools/import/dezolis_kyra.txt > RUN.txt
game/build/game_cli --data source-material/import/game_full --seed 2 --auto-battle --script RUN.txt --saves EMPTY_DIR
```

Random battles are auto-battle (core's policy, or an auto macro where a script sets one). The bosses are fought with macros the scripts build in the field menu, like a player of the original: a first-round macro for buffs (Barrier, Deban, War Cry, the Psyco-Wand), then `fight MACRO` rounds with Gires on whoever is hurt most and Rever where someone falls. These commands are INTEGRATION.md's requests 44 (`macro new`, `macro step`), 45 (`autobattle random`) and 46 (`fight`, and auto macros that fall back per member); `origin/main`'s `game_cli` does not have them yet, so there it prints them as unknown commands and auto-battle plays the bosses. The results below are on a `game_cli` built with them (`runner.cpp` patched outside the repo). No script has a developer command. Refused commands (a Gires or Dimate on a member at full health, a Rever with nobody down) make the run's exit code 3; they are the scripts' way of healing whoever needs it and are not failures. Results are for `origin/main` f20d7ea (rules version 14).

## Chapters

| Script | From, to | Seeds of 1 to 16 that reach its end | Developer commands |
|---|---|---|---|
| `opening.txt` | New game to Rika at the Bio-plant | all 16 | none |
| `zio_fort.txt` | Aiedo, Kadary, Zio's Fort and Juza, Alys wounded at Krup, the Machine Center, the Land Rover to Ladea Tower | 11 (seeds 3, 9, 12 and 16 fall on Motavia, seed 4 to Juza) | none |
| `ladea_nurvus.txt` | Ceramic armor at Aiedo, Ladea Tower (Rune, Gy-Laguiah with macros, the Psyco-Wand), Alys's death, Zio's Fort, Nurvus (rounds of battles in its first hall with nights at Krup), the Nurvus Zio with the Psyco-Wand, Zio's defeat | 6 (seed 13 falls to Gy-Laguiah, seeds 6, 7, 11 and 15 in Nurvus) | none (the Ladea levels and the Zio flag are gone) |
| `zelan_dezolis.txt` | The Mota spaceport, Zelan, the Chaos Sorcerer, the crash landing, Ryuon, Tyler, the Landale, rounds outside the Dezolis spaceport, Kuran, the first Dark Force with macros | 4 win Dark Force (seeds 1, 2, 10, 14); seed 5 loses to him, seed 8 falls on Kuran F2 | none |
| `dezolis_kyra.txt` | Zelan's ship back to Dezolis, the Ice Digger, Reshel's zombies, Laconian and reflect gear at Jut, the Climate Center (Gy-Laguiah, D-Elm-Lars), Raja's fever at Meese, the carnivorous forest, Kyra | 2 (seeds 1 and 10); seed 2 falls on Dezolis, seed 14 in the Climate Center | none |

**Furthest point:** Kyra met at the carnivorous forest (`story.carnivorous_trees`), on seeds 1 and 10, with no developer command from the new game on. The next steps in the original's order (EventFlag list): the Esper Mansion (`story.inner_sanctuary`, `story.lutz_revelation`), Gumbious and the stolen Eclipse Torch, the Air Castle, Dark Force 2, the Hydrofoil, Zelan's Vahal Fort and Seth, Dark Force 3, the Weapon Plant, Rykros, the three towers, Elsydeon, the reunion, the Anger Tower and Profound Darkness. They have no script yet.

On `origin/main`'s `game_cli` (no requests 44 to 46) the chain stops at Ladea Tower or Nurvus: auto-battle wins Gy-Laguiah on 5 seeds and never uses the Psyco-Wand on the Nurvus Zio.

Levels reached: 16 to 17 at Gy-Laguiah (Rune 20), 19 to 21 at the Nurvus Zio, 26 to 28 at Kuran's Dark Force, 28 to 30 at D-Elm-Lars.

## Boss tactics

* Gy-Laguiah (2,580 HP, weak to water and anti-evil): ceramic mail sets fire to 50 against his Firebreath; first round Deban and War Cry; then Tsu, Giwat, Gires and attacks. His critical hits (dexterity 227) are what fell members.
* Nurvus Zio: the Psyco-Wand from the bag (Rune's command over the first macro round, change 47) turns him into Zio 2 while Demi's Barrier raises the magic defense his Hewn and Corrsion meet; then Githu, Gifoi, Gires. Nurvus's floors with Chaz and Rika attacking keep their techniques for him.
* Kuran's Dark Force (4,540 HP, anti-evil 200): Wren's Barrier cuts Burstroc from about 130 to under 30; Deban, Githu, Gifoi, Flare, Gires, Rever. Kuran's floors are played with an auto macro (Chaz, Rika and Wren attack, Raja and Rune revive) so that Chaz's and Rika's techniques are left for him.
* The carnivorous trees grow back for good: the party runs, as in the original.

## Converter fixes the playthroughs found

This round:

* Maps: the vehicles' battles. Aboard a vehicle `Battle_SetupEnemyData` draws from formation groups 8, 9, $A (Motavia, by the ground) and $D (Dezolis); the converted vehicles had no table, so driving gave no battles (MAPS.md).
* Battle: enemy physical hits keep the physical element, so a vehicle's property 1 halves them (the Desert Leech's Sand Storm felled the Land Rover in three rounds); the vehicles' status properties (0, immune) were left out, so a Grasshound's paralysis ended a Land Rover battle at once.
* Battle and maps: the landed options of f20d7ea: the Psyco-Wand's transform, exact fusion counts, Detonation, equipment use at the piece's power from the bag, armor that sets its element, the strength byte as a stat percent, physical skills on the weapon's element, Defend for the physical element alone, grace after every battle, and talk points that come and go placed on their first free cell.
* Events: a run-event trigger that sets `Event_Index` twice started both events, the first of which ended the script, so `RunEvent_CarnivorousTrees` always fought the trees and Kyra's rescue never came; only the last value starts now. Its position tests branched to a second trigger and were not hooked at all; the forest strip is a step hook and Kyra's meeting a flag hook.
* Events: event battles the party may run from (the carnivorous trees, escape rating 0) had no `flee` section, so the never-ending battle could only be lost.

Earlier rounds:

* Maps: talk points beside floor reached only through an exit cell; doors objects stand on opening with their objects' flags; the world maps' appearing doors; objects the map data managers clear by flag.
* Events: chest map updates as flag hooks; the crash landing's backdrop triggers; run-events on exit rows; aftermaths as once-only flag hooks; money and equipment commands; the English cartridge's conditional assembly.
* Battle: the fourteen properties as elements; attack stats per row; equipment drops; Zio's opening turns; ambushes; fusions, splits, self-destruction, Reinforce.
* Routes: Grandfather Dorin before Tonoe's basement.

## Blockers and requests (INTEGRATION.md change list)

* 44, 45, 46: the terminal's macro editor, event battles left to the script under auto-battle, and macro rounds that fall back per member. Every boss script uses them.
* 47: a macro step cannot name a piece in the bag (the Psyco-Wand).
* 48: the terminal shows no transform.
* 49: auto-battle heals machines with techniques that do not reach them.
* 13: effectiveness labels.
