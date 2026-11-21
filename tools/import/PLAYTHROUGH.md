# Playthroughs of the imported game

Scripted runs of `game_full` (built by `build_all.py`), chapter by chapter in the original's order. Each script continues the one before it, so the story is played by concatenating the scripts:

```bash
cat tools/import/opening.txt tools/import/zio_fort.txt tools/import/ladea_nurvus.txt tools/import/zelan_dezolis.txt \
	tools/import/dezolis_kyra.txt tools/import/kyra_df2.txt tools/import/df2_df3.txt tools/import/df3_elsydeon.txt > RUN.txt
game/build/game_cli --data source-material/import/game_full --seed 2 --auto-battle --script RUN.txt --saves EMPTY_DIR
```

`origin/main`'s own `game_cli` (ae44b48 and later) runs them: the macro editor, `autobattle random`, `fight NAME` and macro steps with bag pieces landed there (INTEGRATION.md, 44 to 49), so no patched build is needed. Random battles are auto-battle (core's policy, or an auto macro where a script sets one). The bosses are fought with macros the scripts build in the field menu, like a player of the original: a first-round macro for buffs (Barrier, Deban, War Cry, the Psyco-Wand), then `fight` rounds. A step that cannot be paid for, has no target or would be refused takes core's automatic choice for that member, so a step such as `rune ability rever` revives whoever falls and attacks otherwise. Between walks the scripts heal with items and techniques the field menu refuses on a member at full health or keeps unused (Dimates, Monomates, Gisar, Rever, Wren's Recover); those refusals make the run's exit code 3 and are not failures. No script has a developer command.

Results below are for `origin/main` 787881e (rules version 14; its engine is ae44b48's) with the converters at this branch's head, Alys leading from the new game and after `Event_AlysFound` as in the original (EVENTS.md).

## Chapters

| Script | From, to | Seeds 1 to 16 that reach its end | Seeds 1 to 48 |
|---|---|---|---|
| `opening.txt` | New game to Rika at the Bio-plant (Monomates in Tonoe's basement and the Bio-plant) | 16 | 48 |
| `zio_fort.txt` | Zema's inn, Aiedo, Kadary (Dimates from its item shop, Monomates once they run out), Zio's Fort and Juza (macro), Krup, the Machine Center, the Land Rover to Ladea Tower | 16 | 47 |
| `ladea_nurvus.txt` | Ladea Tower (Gy-Laguiah with macros, the Psyco-Wand), Alys's death, rounds in Nurvus with nights at Krup and the last at Kadary, the Nurvus Zio (the wand as a piece step) | 16 | 44 |
| `zelan_dezolis.txt` | Zelan, the Chaos Sorcerer, Ryuon, Tyler, five rounds outside the Dezolis spaceport, silver shields and mail from Tyler, Kuran's Dark Force | 16 | 43 |
| `dezolis_kyra.txt` | Reshel, Jut, the Climate Center (Gy-Laguiah, D-Elm-Lars), Raja's fever, the carnivorous forest, Kyra | 5 | 12 |
| `kyra_df2.txt` | The Esper Mansion and Lutz, Gumbious (the torch stolen), the Air Castle (rounds on its recovery floor, the Xe-A-Thouls, Spector, Lashiec), the Eclipse Torch, Garuberk Tower's eyeballs, the second Dark Force; Kyra leaves | 1 | 3 |
| `df2_df3.txt` | The Gumbious crater, the bishop's Hydrofoil, Seth, rounds in the island cave with nights at Zema, the Soldiers' Temple's Aero Prism, the third Dark Force | 0 | 0 |
| `df3_elsydeon.txt` | Moon Dews from Meese, Rykros and Le Roof, rounds outside the Silence Temple, the Courage Tower (Sa-Lews) and the Strength Tower (De-Vars) with their rings, Le Roof's story, the Elsydeon | 0 | 0 |

These numbers are with the vehicles meeting battles at 1 in 32 per step, the rate the game runs at (the battle verification measured it on 6,000 steps each on foot and aboard). With the 1-in-128 rate the import wrote before, the same scripts brought 29 seeds of 48 to Kyra, 17 past the second Dark Force, 12 past the third and 6 to the Elsydeon (seeds 7 and 8 of 1 to 16). The difference is the Ice Digger's battles against three LW-Addmers: in the original the player casts N-Spher and wins in one round, but auto-battle never picks an instant-defeat skill and the scripts cannot give the vehicle a command (INTEGRATION.md, 56).

**Furthest point:** the Elsydeon (`story.elsydeon`), with no developer command from the new game on: on 1 of seeds 1 to 48 at the game's encounter rate with Chaz leading, none with Alys leading (seed 24 falls to the third Dark Force, seed 21 to LW-Addmers aboard the Ice Digger after the second), and on 6 of 48 (seeds 7 and 8 of 1 to 16) at the old rate. The story cannot go on from there in the import: the original saves the party before the cave and puts it back after (`Cutscene_BeforeElsydeonCave`, `Cutscene_Elsydeon`), and the reunion swaps the fifth member for the companion talked to (`Event_PickingFifthCharacter`); the events format has neither (INTEGRATION.md, 53 and 54), so Chaz stays alone. The reunion at the Dezolis spaceport, the Anger Tower (Alys's spirit, Re-Faze), Profound Darkness and the credits wait for those two commands. The Vahal Fort is the Hunters' Guild's job for Zema's old man ("Ah, you've come from the guild", `EventFlag_SilverSoldierFee`) and at the Weapon Plant Wren finds the Positron Bolt unit (dialogue tree 43); the chain plays neither, since Rykros opens without them (`loc_64C1E` tests `EventFlag_DarkForce3Defeated` alone).

Per seed, where the chain stops (1 to 16): seeds 1, 3 to 8, 10 to 12 and 16 in `dezolis_kyra.txt` and seeds 2 and 13 to 15 in `kyra_df2.txt`, all to LW-Addmers against the Ice Digger (Lv 28, 29); seed 9 in `df2_df3.txt` to a Leviathan against the Hydrofoil (Lv 40). Of the 48 seeds of 1 to 48, 40 fall to LW-Addmers aboard the Ice Digger; the rest to Tech Users and Speards outside Kadary (seed 32: members who fall stay down until the night at the inn), Gy-Laguiah (23, 38), the Nurvus Zio (48), Kuran's Dark Force (37), the Air Castle's floors (17), the Hydrofoil (9) and the third Dark Force (24).

Levels reached: 17 to 18 at Gy-Laguiah, 20 to 21 at the Nurvus Zio, 27 to 28 at Kuran's Dark Force, 32 to 39 at Lashiec, 36 to 40 at the second Dark Force, 42 to 44 at the third, 47 to 50 at the Rykros towers.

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

## Converter fixes the playthroughs found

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

* 56: a way to give the vehicle its command (or an automatic choice that weighs instant defeat); the Ice Digger's battles stop most seeds on Dezolis without it.
* 53, 54: party save and restore, and replacing the fifth member; the story stops at the Elsydeon without them.
* 50: auto macros that fall back per member in random battles.
* 51: macro revive steps that pick an android.
* 52: a heal power of 0 and stats of 0.
* 55: doors that shrink on the world map.
