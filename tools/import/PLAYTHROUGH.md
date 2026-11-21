# Playthroughs of the imported game

Scripted runs of `game_full` (built by `build_all.py`), chapter by chapter in the original's order, from the new game to the staff roll. Each script continues the one before it, so the story is played by concatenating the scripts:

```bash
cat tools/import/opening.txt tools/import/zio_fort.txt tools/import/ladea_nurvus.txt tools/import/zelan_dezolis.txt \
	tools/import/dezolis_kyra.txt tools/import/kyra_df2.txt tools/import/df2_df3.txt tools/import/df3_elsydeon.txt \
	tools/import/reunion_anger.txt tools/import/edge_ending.txt > RUN.txt
~/Code/psiv-scaffold-runner/game/build/game_cli --data source-material/import/game_full --seed 9 --auto-battle \
	--script RUN.txt --saves EMPTY_DIR
```

`origin/main`'s own `game_cli` (ae44b48 and later) runs the first four scripts. From `dezolis_kyra.txt` on, the scripts carry scaffold lines for three engine commands that have not landed, so they need the scaffold runner (below). Random battles are auto-battle (core's policy, or an auto macro where a script sets one). The bosses are fought with macros the scripts build in the field menu, like a player of the original: a first-round macro for buffs (Barrier, Deban, War Cry, the Psyco-Wand), then `fight` rounds. A step that cannot be paid for, has no target or would be refused takes core's automatic choice for that member, so a step such as `rune ability rever` revives whoever falls and attacks otherwise. Between walks the scripts heal with items and techniques the field menu refuses on a member at full health or keeps unused (Dimates, Monomates, Gisar, Rever, Wren's Recover); those refusals make the run's exit code 3 and are not failures. No script uses a developer command except the scaffolds.

Results below are for `origin/main` 787881e (rules version 14; its engine is ae44b48's) with the converters at this branch's head, Alys leading from the new game and after `Event_AlysFound` as in the original (EVENTS.md), and the scaffold runner.

## Scaffolds

Each scaffold line ends in `# SCAFFOLD: request NN` and stands in for an engine command that has not landed (INTEGRATION.md). When the command ships, only those lines change; the converted data has no workaround for them.

The scaffold runner is `origin/main` with `tools/import/scaffold_runner.patch` applied, outside the repository (a detached worktree, so this checkout's `game/` stays as it is):

```bash
git worktree add --detach ~/Code/psiv-scaffold-runner HEAD
cd ~/Code/psiv-scaffold-runner && git apply ../psiv-remake-import/tools/import/scaffold_runner.patch && make -C game
```

It adds developer commands to `game_cli` (each marks the game, so a run writes no clear-data record): `dev party add|remove MEMBER` (the lineup without the join and leave notices), `dev vehicle_wins on|off` (while on, a battle the field starts aboard a vehicle ends at once in victory with its rewards, through `Session::devEndBattle`), and `dev encounters on|off`, `dev event ID` and `dev win`, which no script uses.

| Script | Lines | Request | Stands for |
|---|---|---|---|
| `dezolis_kyra.txt` | 6 pairs of `dev vehicle_wins on` / `off` around each Ice Digger drive | 56 | The player's N-Spher: the battle verification saw it fell 87 of 87 targets and win against three LW-Addmers in one round 4 of 4 times |
| `kyra_df2.txt` | 5 pairs, the same | 56 | The same |
| `df2_df3.txt` | 26 pairs around the Ice Digger and Hydrofoil drives | 56 | The vehicle's best command (N-Spher, X-Burst) |
| `df3_elsydeon.txt` | 4 pairs, the same | 56 | The same |
| `reunion_anger.txt` | `dev party add rika`, `rune`, `wren` after the Elsydeon | 53 | `Cutscene_Elsydeon` putting back the party `Cutscene_BeforeElsydeonCave` saved |
| `reunion_anger.txt` | `dev party add rika`, `rune`, `wren`, `hahn` at the tower's stairs | 53 | `Event_AngerTowerExitTop` putting back the party `Event_AngerTowerTop` saved |
| `edge_ending.txt` | none | | |

Request 54 (the fifth member) needed no scaffold: the events import now converts `Event_PickingFifthCharacter` itself (EVENTS.md).

## Chapters

| Script | From, to | Seeds 1 to 16 that reach its end | Seeds 1 to 48 |
|---|---|---|---|
| `opening.txt` | New game to Rika at the Bio-plant (Monomates in Tonoe's basement and the Bio-plant) | 16 | 48 |
| `zio_fort.txt` | Zema's inn, Aiedo, Kadary (Dimates from its item shop, Monomates once they run out), Zio's Fort and Juza (macro), Krup, the Machine Center, the Land Rover to Ladea Tower | 16 | 47 |
| `ladea_nurvus.txt` | Ladea Tower (Gy-Laguiah with macros, the Psyco-Wand), Alys's death, rounds in Nurvus with nights at Krup and the last at Kadary, the Nurvus Zio (the wand as a piece step) | 16 | 44 |
| `zelan_dezolis.txt` | Zelan, the Chaos Sorcerer, Ryuon, Tyler, five rounds outside the Dezolis spaceport, silver shields and mail from Tyler, Kuran's Dark Force | 16 | 43 |
| `dezolis_kyra.txt` | Reshel, Jut (a Laconian sword), the Climate Center (Gy-Laguiah, D-Elm-Lars), Raja's fever, the carnivorous forest, Kyra | 16 | 42 |
| `kyra_df2.txt` | The Esper Mansion and Lutz, Gumbious (the torch stolen), the Air Castle (rounds on its recovery floor, the Xe-A-Thouls, Spector, Lashiec), the Eclipse Torch, Garuberk Tower's eyeballs, the second Dark Force; Kyra leaves | 14 | 31 |
| `df2_df3.txt` | The Gumbious crater, the bishop's Hydrofoil, Seth, rounds in the island cave with nights at Zema, the Soldiers' Temple's Aero Prism, Monomates and Recover, the third Dark Force | 10 | 24 |
| `df3_elsydeon.txt` | Moon Dews from Meese, Rykros and Le Roof, rounds outside the Silence Temple, the Courage Tower (Sa-Lews) and the Strength Tower (De-Vars; Monomates between its floors so Rika keeps her Gisar) with their rings, Le Roof's story, the Elsydeon | 8 | 22 |
| `reunion_anger.txt` | The party back (scaffold), the five rings on, the reunion at the Dezolis and Mota spaceports, Hahn as the fifth member, the Anger Tower: Chaz alone against Alys's illusion (Ryre), Re-Faze's offer refused (Megid), the party back (scaffold) | 8 | 22 |
| `edge_ending.txt` | A hundred rounds on Rykros with nights on Le Roof's recovery floor, the Landale and the Land Rover to the hole north of Piata, The Edge with heals between its parts, The Profound Darkness (three forms), the ending and the staff roll | 5 | 9 |

**Furthest point:** the staff roll after The Profound Darkness, on 9 of seeds 1 to 48 (7, 9, 10, 14, 16, 30, 35, 44 and 45), with the scaffolds above and no other developer command. 22 seeds reach the last room of The Edge and 9 of them win. The final boss verification (`source-material/import/verify/converter_fixes.md`, section 8) found the converted fight matches the original's; the earlier macros lost it in the original too (12 of 12), and a player's choices win 5 of 10 at the party's levels, 9 of 10 five levels higher. So the script fights like a player as far as a fixed macro can: attacks and Nawat while the first two forms only need to reach half health, Megid every round on the third form, Barrier and Deban again every fourth round (Canceling strips them, and a macro step cannot test for that), heals between, and Moon Dews and Rever only in the last macro, which `fight` replaces with core's automatic choice when nobody is down. A hundred rounds on Rykros bring the party from levels 50 to 54 to 58 to 63 first (fifty rounds won 1 of 22). The game has no command that rolls the credits or ends the game (INTEGRATION.md, 59), so after the staff roll's music the party stands in The Edge's last room. The Vahal Fort is the Hunters' Guild's job for Zema's old man ("Ah, you've come from the guild", `EventFlag_SilverSoldierFee`) and at the Weapon Plant Wren finds the Positron Bolt unit (dialogue tree 43); the chain plays neither, since Rykros opens without them (`loc_64C1E` tests `EventFlag_DarkForce3Defeated` alone).

Per seed, where the chain stops (1 to 48): seeds 7, 9, 10, 14, 16, 30, 35, 44 and 45 at the staff roll; 2, 4, 11, 18 to 20, 22, 24, 25, 34, 40, 42 and 43 to The Profound Darkness; 3 and 5 in `df3_elsydeon.txt` (Cula-Bellrs on Rykros, De-Vars); 1, 6, 12, 15, 31, 33 and 36 to the third Dark Force; 8, 13, 17, 21, 26 to 28, 39, 41, 46 and 47 in `kyra_df2.txt` (Spectors, Frostsabers and Bladerights in the Air Castle, Radhins in Garuberk Tower); 29 to the carnivorous trees; 37 to Kuran's Dark Force; 23, 38 to Gy-Laguiah and 48 to the Nurvus Zio; 32 to Tech Users and Speards outside Kadary.

Without the scaffolds (the official `game_cli`, at the game's vehicle encounter rate) the chain stopped on Dezolis: 12 of 48 seeds past the Ice Digger, 3 past the second Dark Force, 40 falls to LW-Addmers aboard the Ice Digger (INTEGRATION.md, 56).

Levels reached: 17 to 18 at Gy-Laguiah, 20 to 21 at the Nurvus Zio, 27 to 28 at Kuran's Dark Force, 32 to 39 at Lashiec, 36 to 40 at the second Dark Force, 42 to 44 at the third, 47 to 50 at the Rykros towers, 58 to 63 at The Profound Darkness.

## Boss tactics

* Juza: Gires from Rika and Hahn on whoever is hurt most, Gifoi, attacks; Dimates in the fort.
* Gy-Laguiah (2,580 HP, weak to water and anti-evil): ceramic mail sets fire to 50 against his Firebreath; Deban and War Cry first; Tsu, Giwat, Gires, attacks, Demi's Dimates; Rune's Rever before the room on whoever the floors left down.
* Nurvus Zio: Rika swings the Psyco-Wand from the bag in the first macro (a piece step) while Demi casts Barrier; then Githu, Gifoi, Gires; paralysis and poison cured before the room.
* Kuran's Dark Force (4,540 HP): Wren's Barrier and Rika's Deban, then Githu, Flare, Sar from Rika and Raja, and Rune's Rever on whoever falls; silver shields and mail from Tyler.
* The Xe-A-Thouls (three of 1,520 HP): a group hit makes all three cast Thndrblast (`hit_by_group`), so single-target techniques only: Barrier and Deban first, then Githu, Nafoi, Flare, Gisar and Kyra's Medice.
* Lashiec (6,383 HP): Barrier and Deban first, then Flare, Nathu, Efess, Kyra's Nafoi and Gisar; the inner castle is crossed with attacks and Rune's Gigra (an auto macro) so the techniques are left for him.
* The second Dark Force (7,524 HP): Barrier, Ray Blade, Githu, Efess, Gisar and Dimates.
* The third Dark Force (8,240 HP): Barrier and Deban, then Flare, Gisar, Nathu and Efess; the island cave with attacks so Chaz keeps his technique points.
* Sa-Lews answers attacks with Legeon and De-Vars answers techniques with Disrupt Arm: Barrier or Deban first, then Nathu, Nawat, Gisar and Moon Dews.
* The carnivorous trees grow back for good: the party runs, as in the original.
* Ryre (Alys's illusion at the top of the Anger Tower, 420 HP): Chaz alone, auto-battle; Re-Faze's offer refused, so he teaches Chaz Megid without a fight (`Event_ReFaze`).
* The Profound Darkness (8,240, 9,240 and 12,999 HP; each form changes at half health, on its own turn): Barrier, Deban, Efess and Nawat in round 1; attacks and Nawat for eight rounds; then four-round cycles of Megid with attacks and Nawat, Gisar and Gires, and Barrier and Deban again; last, `fight` with Megid, Flare and Nawat, a Moon Dew and Rever for whoever is down. Trimates before the room; The Edge crossed with attacks (an auto macro) so Chaz keeps his technique points; a hundred rounds on Rykros first.

## Converter fixes the playthroughs found

Late chapters:

* Maps: map data managers are played for every setting of the flags they test, so compound tests, `move.w d0` clears and absolute clears gate objects. The reunion's five companions at the Mota spaceport stand there only after `story.reunion`, each until picked; the five greeters only between the Elsydeon and the reunion; 57 talk points changed gates (Kadary's inn while the student is ill, Zema's rocks before Rika joins, the Vahal Fort robots, the Tonoe door). The old reading also ran past `rts` into the next routine (Uzo's house took the rappy cave's `story.sekreas_reason`).
* Events: `Event_PickingFifthCharacter` converted per companion (greeting, question, the leaving member's goodbye, the swap, the picked flags), so the reunion works without an engine command (was request 54).
* Events: a technique written to a numbered slot is learned (`move.b #TechID_Megid, $61(a0)`): Chaz learns Megid when he refuses Re-Faze.
* Scripts: the five rings from the tower chests worn; Monomates instead of Gisar on the Strength Tower's floors (11 of 12 seeds then beat De-Vars, from none); heals before the third Dark Force and between The Edge's parts; a hundred rounds on Rykros and a fight plan for The Profound Darkness after the final boss verification (9 of 22 wins, from 1); the bosses' macros deleted after their fights so the last chapter has room for six; Jut's purchases cut to what the money allows, so the night at the inn is never refused.

Earlier rounds:

This round:

* Battle: vehicle skills read the vehicle's strength byte (every vehicle skill row names stat code 1), N-Spher's death roll included, and vehicles carry the record's magic defense (`loc_77AE`); before, Napalm attacked with mental 1. Th.Grid's power is 0, a vehicle's attack reads the energy property, the first Zio has his Black Wave (the battle verification).
* Maps: vehicles roll for battles at 1 in 32 per step, as the game runs (`tst.b` on the word `Vehicle_Index` skips the 1-in-128 branch).
* Battle: the rules options of ae44b48 ([README.md](README.md), "Measured rules"), the strength-byte copies in thousandths, items that roll the spread; Vision's raise by Hahn's name byte, the first Zio's counted turns, Siren's Barrier by its strength byte (the battle verification's findings).
* Maps: Garuberk Tower's eyeballs swap the walls in (`MapDataMan_GaruberkTowerPart2` and `Part6` decompress other layouts while a temporary flag holds), as changes by flag; without them the tower could not be crossed.
* Maps: the Gumbious entrance leads to B2 after the second Dark Force (`AdjustGumbiousMap`), as a load hook; before, the world map's patch closed the door for good.
* Maps: maps with an Escapipe exit in their header are dungeons (the Air Castle's hub and boss rooms), so the Escapipe works there and leads back to the spaceport.
* Maps: talk points beside their object stay plain talk points instead of actors drawn off the object's cell.
* Events: the first flight to Rykros plays `Cutscene_Rykros` at the landing (`loc_64C1E`); the academy basement's Xanafalgue runs off (`FieldObj_Xanafalgue`).
* Scripts: inns where the original's party would rest (Zema after the Bio-plant), items and techniques between walks, Wren's Recover, longer rounds of battles where the original's levels are higher (outside Tonoe, the Dezolis spaceport, the Air Castle, the island cave, Rykros), boss macros deleted after use (eight macros at most).

Earlier rounds: the vehicles' battles and their physical property; the ROM's normal property and Defend; the grace after battles; the run-event triggers that set `Event_Index` twice; event battles the party may run from; talk points beside floor reached only through an exit cell; doors objects stand on; the world maps' appearing doors; chest map updates; the English cartridge's conditional assembly; Grandfather Dorin before Tonoe's basement.

## Blockers and requests (INTEGRATION.md change list)

* 53: party save and restore; scaffolded after the Elsydeon and at the Anger Tower's stairs.
* 56: a way to give the vehicle its command (or an automatic choice that weighs instant defeat); scaffolded around every Ice Digger and Hydrofoil drive.
* 57: setting the party order without join and leave notices.
* 58: the Escapipe's destination from the area (the Anger Tower's leads back to its top floor).
* 59: a credits roll and an end of game after the ending.
* 50: auto macros that fall back per member in random battles.
* 51: macro revive steps that pick an android.
* 52: a heal power of 0 and stats of 0.
* 55: doors that shrink on the world map.
