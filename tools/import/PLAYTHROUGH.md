# Playthroughs of the imported game

Scripted runs of `game_full` (built by `build_all.py`), chapter by chapter in the original's order, from the new game to the staff roll. Each script continues the one before it, so the story is played by concatenating the scripts:

```bash
cat tools/import/opening.txt tools/import/zio_fort.txt tools/import/ladea_nurvus.txt tools/import/zelan_dezolis.txt \
	tools/import/dezolis_kyra.txt tools/import/kyra_df2.txt tools/import/df2_df3.txt tools/import/df3_elsydeon.txt \
	tools/import/reunion_anger.txt tools/import/edge_ending.txt > RUN.txt
game/build/game_cli --data source-material/import/game_full --seed 9 --auto-battle --script RUN.txt --saves EMPTY_DIR
```

`origin/main`'s own `game_cli` (f83e4d4 and later) runs every script; no developer command is left. Build `game_full` with `PSIV_IMPORT_STILL_TOWNSPEOPLE=1` for these runs: with the walking townspeople, `game_cli`'s `walk X Y` takes minutes or spins (INTEGRATION.md, 66). Random battles are auto-battle (core's policy, or an auto macro where a script sets one); battles aboard the Ice Digger and the Hydrofoil play the `aboard` macro (N-Spher, X-Burst; `autobattle on aboard` around each drive). The bosses are fought with macros the scripts build in the field menu, like a player of the original: a first-round macro for buffs (Barrier, Deban, War Cry, the Psyco-Wand), then `fight` rounds. A step that cannot be paid for, has no target or would be refused takes core's automatic choice for that member. Between walks the scripts heal with items and techniques the field menu refuses on a member at full health or keeps unused; those refusals make the run's exit code 3 and are not failures. The party is saved and restored around the Elsydeon cave and the Anger Tower's top by the converted events (`party save`, `party restore`).

A chapter counts as reached when its closing `status` shows the field in the area the chapter ends in.

## Chapters

| Script | From, to | Seeds 1 to 16 that reach its end: before | after |
|---|---|---|---|
| `opening.txt` | New game to Rika at the Bio-plant | 16 | 15 |
| `zio_fort.txt` | Zema to the Land Rover at Ladea Tower | 15 | 15 |
| `ladea_nurvus.txt` | Ladea Tower (Gy-Laguiah), Alys's death, Nurvus and its Zio | 12 | 3 |
| `zelan_dezolis.txt` | Zelan to Kuran's Dark Force | 10 | 1 |
| `dezolis_kyra.txt` | Reshel to Kyra | 10 | 1 |
| `kyra_df2.txt` | The Esper Mansion to the second Dark Force | 6 | 0 |
| `df2_df3.txt` | The Gumbious crater to the third Dark Force | 2 | 0 |
| `df3_elsydeon.txt` | Meese, Rykros, the towers, the Elsydeon | 0 | 0 |
| `reunion_anger.txt` | The reunion and the Anger Tower | 0 | 0 |
| `edge_ending.txt` | Rykros, The Edge, The Profound Darkness, the staff roll | 0 | 0 |

Before: the branch's converters before the rules push, on the scaffold runner (`dev vehicle_wins`, `dev party add`), seeds 1 to 16 (the older table, on an earlier build, had 16, 16, 16, 16, 16, 14, 10, 8, 8 and 5). After: the converters on the rules push and `origin/main`'s `game_cli`. The bosses got harder where the conversion got closer to the original: Barrier and War Cry raise by the caster's strength byte (Demi's Barrier at the Nurvus Zio raises magic defense by her strength, 28 at level 12, where it raised by her attack word, so his Corrsion hits for about 48 where it hit for 15), the battle rates are the measured 1 in 37 on foot (fewer battles, less money and experience on the way) and inns cost per member. Most seeds now stop at Gy-Laguiah (7) and the Nurvus Zio (6); the boss macros and the grinding rounds were tuned to the easier numbers and need tuning again. `auto_policy` `expected` gave the same counts (4, 2, 1 for the next chapters), so `power` stays.

**Furthest point, before the rules push:** the staff roll after The Profound Darkness, on 9 of seeds 1 to 48 (7, 9, 10, 14, 16, 30, 35, 44 and 45), on an earlier build with the scaffolds; after it, no seed of 1 to 16 passes Kuran's Dark Force but seed 8 (stopped in `kyra_df2.txt`). The final boss's converted fight was checked apart from the chain: its third form opens with MEGID on every seed (a copy of the data with the first two forms at 900 HP, `battle_cli --encounter boss_26 --opening enemy_first`, 8 of 8), as the original's 78 of 78.

Levels reached before the rules push: 17 to 18 at Gy-Laguiah, 20 to 21 at the Nurvus Zio, 27 to 28 at Kuran's Dark Force, 32 to 39 at Lashiec, 36 to 40 at the second Dark Force, 42 to 44 at the third, 47 to 50 at the Rykros towers, 58 to 63 at The Profound Darkness.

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

* 66: `walk X Y` around wanderers and with solid actors (the walking townspeople are off for the chapter runs).
* 65: an enemy's strength byte apart from its attack word.
* 55: doors that shrink on the world map (`closed_tile` not adopted yet).
