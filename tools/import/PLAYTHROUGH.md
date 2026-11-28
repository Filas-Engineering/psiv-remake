# Playthroughs of the imported game

Scripted runs of `game_full` (built by `build_all.py`), chapter by chapter in the original's order, from the new game to the staff roll. Each script continues the one before it, so the story is played by concatenating the scripts:

```bash
cat tools/import/opening.txt tools/import/zio_fort.txt tools/import/ladea_nurvus.txt tools/import/zelan_dezolis.txt \
	tools/import/dezolis_kyra.txt tools/import/kyra_df2.txt tools/import/df2_df3.txt tools/import/df3_elsydeon.txt \
	tools/import/reunion_anger.txt tools/import/edge_ending.txt > RUN.txt
game/build/game_cli --data source-material/import/game_full --seed 9 --auto-battle --script RUN.txt --saves EMPTY_DIR
```

A `game_cli` built from `origin/main` (library 0.18.0) runs every script on the normal build (walking townspeople); the only developer commands are the balance scaffolds listed below (`# SCAFFOLD: balance`). Random battles and the drives aboard the Ice Digger and the Hydrofoil are auto-battle (core's choice, or a macro named on `autobattle on|random NAME`), and every `autobattle` call and macro names the `expected` policy (the converters ship `power`). A townsperson the story needs is talked to where it stands (`talk ACTOR`: the Meese clinic's doctor); a door a wanderer can stand in front of gets a second try after a wait. The bosses are fought with macros the scripts build in the field menu, like a player of the original: a first-round macro for buffs (Barrier, Deban, War Cry, the Psyco-Wand), then `macro NAME automatic` rounds in turns or `fight` rounds. A step that cannot be paid for, has no target or would be refused takes core's automatic choice for that member. Between walks the scripts heal with items and techniques on whoever may be hurt; as in the original, an item or a technique on a member it cannot help is spent (the item leaves the bag, the technique points go), and the field menu's "no effect" lines make the run's exit code 3 without being failures. The scripts therefore leave out heals where nobody can be hurt (right before a boss's `dev rest`) and field Rever where every member is likely standing. The bag holds forty items, one slot each (`bag_stacking` `single`), so bulk purchases go in fives and only what fits is bought. The party is saved and restored around the Elsydeon cave and the Anger Tower's top by the converted events (`party save`, `party restore`).

A chapter counts as reached when its closing `status` shows the field in the area the chapter ends in.

## On feat/integrate 88e14d3b1 (heals that cost, chain16)

Seeds 1 to 16 reach the staff roll: 11 before, 16 after; seeds 17 to 48 as a steadier rate: 13 of 32 before, 28 after (`/private/tmp/claude-501/eng/tools/chain.py`).

The original removes the item from the bag before it looks at the target (`Win_ItemActionSingleTarget`, `loc_5B7C6`) and takes the technique points when the target is chosen (`SubtractTP` from `loc_609A4`), and the converted rules do the same (`consume_when_no_effect`). So the scripts' heals between walks on members at full health spent the Dimates the bosses needed and Rune's Rever on standing members spent his technique points (over two hundred casts in a run). Changes, by loss:

* The Nurvus Zio: no field Rever except in the menu before a boss; after Kadary Rune wears the Psyco-Wand, attacks on the way down and uses the wand on Zio himself; Kadary's Dimates take the slots of seven Telepipes (bought back at Jut). From saves at Kadary, Zio's wins went from 105 to 111 of 112.
* Lashiec and the Air Castle: Rika's thunder claws from the first Meese visit, twenty rounds on the snowfield outside the Dezolis spaceport, Rika's Gisar between every walk of the route to F1 Part9 and a heal stop halfway round the hall whose walk met four battles in a row (from saves at Meese, losses on the route and to Lashiec went from 9 in 80 to 3 in 144).
* Le-Faw-Gan on the Rykros towers: its record's AI condition is 0x08 (hit by an ability, `$08080808`), so Rune's Gigra in the climb macro drew a Tandil from every Le-Faw-Gan it hit; Rune defends on the climbs now (from saves before the tower, losses on the climb and to Sa-Lews went from 4 in 70 to 3 in 126).
* The second Dark Force: twelve rounds in Garuberk Tower's first hall (from eight).
* The third Dark Force: thirty-six rounds in the island cave (from twenty-four), Rune's Efess every round, and Wren carries Moon Dews in two of the three rounds so a fallen Rika no longer leaves nobody to revive; the pre-boss heals that wasted three Moon Dews and the cures are gone.
* The Profound Darkness: in the last form Wren's Barrier every damage round (Canceling takes it), her Recover every third round (Nasar never reaches the android), Rika's Nasar once a cycle so her technique points last, Chaz's Crosscut where Megid is not needed; macros kept to eight. From saves at the Mota spaceport, wins went from 44 of 55 to 327 of 336.
* The bag: cures, spare claws, canes and dynamite sold where they piled up, so the Aero Prism and the tower rings fit; the Genocyclaw goes on Rika when it dropped.

Where seeds 17 to 48 still stop: the Air Castle's route (2), a Bloodsaber group's Vol at the Courage Tower's door (1) and Flyscreamers on Ladea's climb (1). The Profound Darkness's last form wins about 97 in 100 from the same saves; the last change there (Crosscut in the first two forms) was even on the bench and moved seed 4 to a win.

## On feat/integrate a9a1bcfe3 (lift doors, vehicle squares)

On a9a1bcfe3's data no seed of 1 to 16 left Aiedo: a vehicle is not called onto a chunk that holds a door (`vehicle_call_off_exits`, VehicleBoardingFlags), and a town's exit lands the party on its door ring. The scripts now step off the ring first (Aiedo, Krup, Zema, the Mota spaceport). The lift landings (Event_RidingElevator lands the party on the shut door's talk point) had also cut every way into the lift maps off from the converters' reach, so Wren, the Climate Center's, Vahal Fort's and the Weapon Plant's objects and Kuran's Dark Force triggers were left out; the reach starts from such a landing again.

Script changes in the same pass: the drops sold before the bag fills (Krup before the Control Key, Aiedo's item shop, Meese before the Air Castle's Dimates), a wait out of the Gumbious crater's name window before AdjustGumbiousMap moves the party to B2, eight Moon Dews from Meese and twenty-four rounds (from sixteen) in the island cave for the third Dark Force, the leftover Moon Dews sold at Meese so the towers' rings fit, and no reflect shield for Chaz (the Elsydeon is two-handed, and the shield took it off before Ryre and The Profound Darkness).

Seeds 1 to 16 reach the staff roll: 0 before, 11 after (`/private/tmp/claude-501/eng/tools/chain.py`). Where the other five stop: the Nurvus Zio (Rune comes with no technique points after his Gigra through Nurvus), Lashiec, three Le-Faw-Gans on Rykros, the third Dark Force (about 9 in 10 win from the same saves with other random streams) and The Profound Darkness (about 5 in 6, from 1 in 2 while Chaz was unarmed).

## On engine 0.19 (feat/integrate fae62eb0)

A return to a town now lands on the world map beside it, as the original's Telepipe and Ryuka do: each `travel town X telepipe` is followed by a walk in at the town's door (Krup (108,153), Zema (99,83), Meese (147,52), Jut (121,77), Kadary (49,83); the Dezolis spaceport has no return and still lands inside). The field menu's Confirm to open a page changes nothing for `game_cli`'s menu commands.

The Air Castle (feat/integrate c3c1200a): the hall's door to F1 Part9 (47..48,39) stays walled until the Xe-A-Thouls, as in the original (their illusions and blocks share `story.xe_a_thoul`), so the chain's old way into F1 Part9 was never legal. `kyra_df2.txt` now goes through the castle's rooms (Part2, Part3, Part5, Part6, Part7, F1, F1 Part2, the landing hall, F1 Part5, F1 Part4, Part8) to Part6's door at (63,93) into F1 Part9, with Kyra's Gires, Rika's Gisar and Wren's Recover every third room; after the fight the hall's door is open and the later return through it stands.

Seeds 1 to 16 on c3c1200a's data:

| Script | Seeds 1 to 16 |
|---|---|
| `opening.txt` | 16 |
| `zio_fort.txt` | 15 |
| `ladea_nurvus.txt` | 15 |
| `zelan_dezolis.txt` | 14 |
| `dezolis_kyra.txt` | 14 |
| `kyra_df2.txt` | 11 |
| `df2_df3.txt` | 6 |
| `df3_elsydeon.txt` | 3 |
| `reunion_anger.txt` | 3 |
| `edge_ending.txt` | 1 (seed 4) |

Structure test: 12 of the 14 seeds that leave `dezolis_kyra.txt` reach the staff roll; the other two lose Hydrofoil battles on Motavia, which levels do not reach. Where seeds stop: the Hydrofoil (2), the third Dark Force (3), Garuberk Tower (2), the Air Castle's rooms (1), the Rykros towers (3), The Profound Darkness (2), the Passageway (1), and Ryuon's pub door in seed 12, where the townsperson below it stays through three tries.

## Chapters on engine 0.18 (normal build, natural levels)

Seeds 1 to 16, and 1 to 48 for a steadier rate, through the chain on feat/integrate 074178bb's data; a chapter counts when its closing `status` shows the field where it ends (`edge_ending`: the staff roll plays). The only scaffolds are `dev rest` before the Xe-A-Thouls, Lashiec, the second and third Dark Force, Kuran's Dark Force and The Profound Darkness; no level is set.

| Script | Ends at | Seeds 1 to 16 | Seeds 1 to 48 |
|---|---|---|---|
| `opening.txt` | Motavia (99,83) | 16 | 47 |
| `zio_fort.txt` | Ladea Tower (47,81) | 15 | 46 |
| `ladea_nurvus.txt` | Motavia (54,93) | 15 | 43 |
| `zelan_dezolis.txt` | Zelan (31,17) | 15 | 42 |
| `dezolis_kyra.txt` | Dezolis (186,20) | 14 | 40 |
| `kyra_df2.txt` | Dezolis (186,8) | 11 | 32 |
| `df2_df3.txt` | Soldiers Temple (25,17) | 8 | 25 |
| `df3_elsydeon.txt` | Inner Sanctuary (30,26) | 5 | 16 |
| `reunion_anger.txt` | Anger Tower (28,37) | 5 | 16 |
| `edge_ending.txt` | the staff roll | 2 | 11 |

Structure test (every member at level 99 from `kyra_df2.txt` on, a regression for the scripts' own steps): 13 of the 14 seeds of 1 to 16 that leave `dezolis_kyra.txt` reach the staff roll; the fourteenth loses a Hydrofoil battle, which levels do not reach.

Where seeds 1 to 48 stop: the Rykros towers (8: Le-Faw-Gan groups on the Strength Tower's floors, Sa-Lews, De-Vars), the third Dark Force (5) and the island cave and the Hydrofoil (3), Lashiec and the Air Castle (5), The Profound Darkness (5, about 11 of 17 saves before him win), Garuberk Tower (2), the Nurvus Zio (3), the Dezolis walks (2) and one each in Tonoe's basement, the Passageway and Zelan.

What this pass changed, in the order of the losses it went after:

* The Ice Digger: the Dezolis drives go on foot wherever the snow allows and call the digger only to cross each ice wall (`disembark` after it), so the LW-Addmer groups come only on those few cells. `dezolis_kyra.txt` went from 12 to 15 of 16. Napalm has eight uses and N-Spher four, both restored by a rest (an inn or a recovery floor); the formation's escape rating (40, the byte the converter reads) and the flee formula are those the battle verification's `vehicle_escape` scenario checked, so "No escape!" is the original's own outcome.
* Chaz kept no weapon from Kuran's Dark Force to the Elsydeon: silver and reflect shields put on his left hand took his two-handed ceramic and Laconian swords off. He wears no shield now; Rika gets thunder claws from Meese with the money that was idle.
* The Air Castle and Garuberk Tower: Kyra's Gires on each member and Rika's Gisar between walks (a `dev rest` stands before each boss there, so the technique points are free); no Telepipes at the first Meese visit and a second try at the item shop's door at the second, so the bag's slots go to Dimates.
* The third Dark Force: Rune's Nawat and Rika's Gisar in turns, a Moon Dew for whoever is down (25 of 30 saves win, from 19).
* The Rykros towers: Telepipes sold at Zema for Monomates, Trimates and Gisar between the Strength Tower's walks; Sa-Lews with Chaz's Rayblade (Nathu once its uses run out) and `macro NAME automatic`, so a step that cannot be played takes core's choice (17 of 21 saves win, from 14).
* The Nurvus Zio: Demi's Medic Pw before him (it stands Gryz up at 1 HP; its heal adds nothing in the field, where the ability's `attack_stat` is not read: an engine finding).

Tried and dropped: Arows in every round of the third Dark Force (Rune's turn lost when nobody sleeps; once in three rounds is no better than Nawat), Chaz's attacks instead of Nathu there (10 of 30), N-Spher or fleeing on the drives, Monomates and Trimates in the Courage Tower's climb, other Lashiec and Profound Darkness plans (no gain on the saves).

Remaining blockers: the Rykros towers' climbs (Le-Faw-Gan's Tandil on a party the bag leaves short of healing), The Profound Darkness's third form (Megid and Evil Eye faster than a static plan revives), the third Dark Force's Mind Blast, Lashiec, and the losses spread over the earlier chapters; together they hold the rate near a quarter of the seeds to the staff roll.

## Chapters (earlier builds)

| Script | From, to | Seeds 1 to 16 that reach its end: before | rules push | retuned | shut doors | named macros | scaffolds | scaffolds, rules 15 | trouble modes |
|---|---|---|---|---|---|---|---|---|---|
| `opening.txt` | New game to Rika at the Bio-plant | 16 | 15 | 15 | 15 | 15 | 15 | 15 | 15 |
| `zio_fort.txt` | Zema to the Land Rover at Ladea Tower | 15 | 15 | 15 | 15 | 15 | 15 | 15 | 15 |
| `ladea_nurvus.txt` | Ladea Tower (Gy-Laguiah), Alys's death, Nurvus and its Zio | 12 | 3 | 14 | 15 | 14 | 14 | 11 | 14 |
| `zelan_dezolis.txt` | Zelan to Kuran's Dark Force | 10 | 1 | 11 | 14 | 14 | 14 | 10 | 14 |
| `dezolis_kyra.txt` | Reshel to Kyra | 10 | 1 | 11 | 14 | 14 | 14 | 10 | 13 |
| `kyra_df2.txt` | The Esper Mansion to the second Dark Force | 6 | 0 | 4 | 3 | 1 | 12 | 9 | 10 |
| `df2_df3.txt` | The Gumbious crater to the third Dark Force | 2 | 0 | 2 | 0 | 0 | 11 | 8 | 8 |
| `df3_elsydeon.txt` | Meese, Rykros, the towers, the Elsydeon | 0 | 0 | 0 | 0 | 0 | 10 | 6 | 0 (7 stuck in the cave) |
| `reunion_anger.txt` | The reunion and the Anger Tower | 0 | 0 | 0 | 0 | 0 | 10 | 6 | 0 |
| `edge_ending.txt` | Rykros, The Edge, The Profound Darkness, the staff roll | 0 | 0 | 0 | 0 | 0 | 4 | 2 | 0 |

Scaffolds, rules 15: the same scripts after `origin/main` 92d233f (rules version 15: enemy attack stat, skill uses by level, revive options) and the rules 15 battle data (6e68c4a), the still-townspeople build of that tree. More seeds stop early: the Nurvus Zio (2), Nurvus's Balduel and Blauzen (2), Kuran's Dark Force (1); then the Air Castle (1), the third Dark Force (1), Le-Faw-Gans in the Courage Tower (2) and The Profound Darkness (4); seeds 5 and 11 reach the staff roll. The scaffold levels below were set on the rules 14 data and are not yet retuned.

## Arrivals on door cells (6c3a847)

The scripts walk onto the door cells again and talk at every shut door first (Zema's and Meese's story doors too), and leave Zema for Birth Valley by (30,11) (its (31,11) exit cell is gone). Every seed now stops in Tonoe's basement: arriving on B2 lands the party on the 2x2 stairs block (28..29, 52..53) whose only floor neighbours are a dead-end corridor, and `walk` will not step across the block's other exit cells (an exit cell is passable only as the goal), so the walk to the B3 stairs has no path, and a single step north is itself an exit back to B1. Request (engine or maps): a party standing on a door crosses that door's own cells without being sent through it (or the arrival cell is the door's inner edge), as the original lets it walk off. Chapter numbers are not re-measured on this build yet.

## Performance

`opening.txt` (771 lines, seed 1, `--auto-battle` on), timed per line by driving `game_cli` one line at a time, on `origin/main` ae16e8b (actors and area cells indexed, grid path search) with the current data:

| Build | Total | plain `walk` (count, s) | `walk` with battles | `walk` into another area | everything else |
|---|---|---|---|---|---|
| still townspeople | 1.2 s | 394, 0.65 | 79, 0.29 | 57, 0.09 | under 0.3 s |
| wandering townspeople (the normal build) | 1.3 s | 389, 0.71 | 85, 0.30 | 56, 0.10 | under 0.3 s |

Before ae16e8b the same pass took 29 s still and did not finish with wanderers (line 76 after 120 s): `Session::tickField` looked every actor up by name on every tick. Saves (201 autosaves, one per first entry of an area since the last) and `step_timing` (`exact` or `ticks`) cost nothing measurable; the whole chain of seeds 1 to 16 now runs in about 20 s. The chapter runs stay on the still build: a script cannot talk to a wandering townsperson at a fixed cell, and the story needs some of them (the Meese clinic's doctor, `obj.meese_clinic_f1.2`, wanders over five cells, so Raja's fever never plays and Kyra never joins). The normal build reaches the same chapters until then.

## Balance scaffolds

The scripts cover the converted content to the credits; battle fidelity is verified apart against the real game. Where a static script cannot play a climb as a player would, the climbs use named macros with the engine's trouble mode (`macro option NAME on_trouble recover`, `recover_who all`, `unnamed attack`, `autobattle on|random NAME recover`): the party attacks to keep its technique points and skill uses, and a round where a member falls or a step cannot be paid goes to core's automatic choice, then the macro resumes (the Ladea and Nurvus climbs, Kuran, the Air Castle's route and inner castle, Garuberk Tower, the island cave, the Courage and Strength towers, The Edge). Where that is not enough, a marked scaffold stands in before the boss: `dev level MEMBER N  # SCAFFOLD: balance` sets the level and rests the member. The boss fights keep their macros; no data is changed. The levels are the pacing model's medians for a thorough player (`source-material/import/pacing/REPORT.md`: the main route modelled 1,000 times under the original's rules plus 200 battles, checked on the real game), and 52/55/47/47/50 at The Profound Darkness, where the real game wins 5 of 10 with a player's commands. `dev level` sets the level, so a seed whose grinding went past it is set down to it: these are the levels the fights are tuned at. At them Kuran's Dark Force lost 7 of 13 with St. Fire and Raja's Rever (Res otherwise); Raja's Blessing in the first round and his Gires on whoever is hurt most win 13 of 13. With `grace_ms` 0 (emulated on the scripts' data copy until the build writes it) more battles come on the Ice Digger's drives. The Ice Digger's hit points are reloaded at every battle, as in the original (a transcript: 468 damage in one battle, then exactly 960 in the next before it falls); N-Spher's 4 uses carry until the party's own recovery, also as in the original, so on drives of three to seven battles the `aboard` macro spends them on the first groups and the next group of three LW-Addmers (420 hit points each, two Napalms do not fell them) wins: 8 of seeds 1 to 16 (15, 15, 13, 13, 7, 0 by chapter). Measured alternatives: Napalm first and N-Spher after, 2 through `dezolis_kyra.txt`; core's choice with `auto_policy` `expected`, 11. So the chapter runs set `auto_policy: "expected"` in their own data copy's `rules.json` (a post-build step of the harness, after `build_all.py` with `PSIV_IMPORT_STILL_TOWNSPEOPLE=1`; the converters keep shipping `power`): the policy only steers automatic play, a remake-only feature the original does not have, never manual commands. The drives now take core's choice (plain `autobattle on`), and the `aboard` macro is gone. With it the chain gives 16, 14, 12, 12, 11 and 0 by chapter; the next losses are Lashiec (5) and the Xe-A-Thouls (3) at the pacing levels, and three LW-Addmer groups.

| Script | Before | Lines | Levels | Without it (with the trouble modes) |
|---|---|---|---|---|
| `zelan_dezolis.txt` | Kuran's Dark Force | 5 | Chaz 24, Rika 26, Rune 25, Wren 23, Raja 26 | 7 through `zelan_dezolis.txt` (14 with it) |
| `kyra_df2.txt` | the Xe-A-Thouls | 5 | Chaz 31, Rika 33, Rune 30, Wren 29, Kyra 29 | 7 through `kyra_df2.txt` (9) |
| `kyra_df2.txt` | Lashiec | 5 | Chaz 33, Rika 36, Rune 32, Wren 31, Kyra 31 | 0 through `kyra_df2.txt` |
| `kyra_df2.txt` | the second Dark Force | 5 | Chaz 37, Rika 40, Rune 35, Wren 35, Kyra 34 | 0 through `kyra_df2.txt` |
| `df2_df3.txt` | the third Dark Force | 4 | Chaz 39, Rika 42, Rune 36, Wren 36 | 1 through `df2_df3.txt` (7) |
| `edge_ending.txt` | The Profound Darkness | 5 | Chaz 52, Rika 55, Rune 47, Wren 47, Hahn 50 | not reached on this build |

29 lines. Removed with the trouble modes: the Nurvus Zio's (14 through `ladea_nurvus.txt` without it, as with it), Sa-Lews's (7 of 7 win without it) and De-Vars's.

Where seeds stop (trouble modes, seeds 1 to 16): the Elsydeon cave (7, below), Kuran's Dark Force (2), the Nurvus Zio (1), the Air Castle's and Garuberk Tower's halls (4), an Ice Digger battle (1) and the Bio-plant (1). Two converter findings stop the late chapters on this build: in the Elsydeon cave's B1 the party arrives on (32,45), whose only neighbours are the door's own exit cells (32,44) and (33,45), so `walk` cannot leave it without going back through the door and the Elsydeon is never taken (the arrival fix of 313eb35 does not cover a door whose cells surround the arrival); and at the Meese clinic Raja's fever plays and Kyra joins only through the clinic doctor, who is a walker in the normal build (the still build, which the chapter runs use, has him on his cell).

Current, on e001157 (`grace_ms` 0 and the Elsydeon cave arrival fixed in the build; `auto_policy` `expected` on the data copy; pacing levels): 16, 14, 13, 13, 12, 1, 0, 0, 0, 0 by chapter. Where seeds stop: the Xe-A-Thouls (3), LW-Addmers on the Ice Digger (3), Garuberk Tower's halls (3), Lashiec (2), the Air Castle's halls (1), the third Dark Force (1), the Nurvus Zio (1), Zio's Fort (1) and Tonoe's basement (1). `dev level` sets the level outright, so Lashiec's scaffold sets seeds that ground past 33 to 36 back down for the rest of the chapter; eight rounds in Garuberk Tower's first hall (four before) win some of it back. Without the Xe-A-Thouls' and Lashiec's scaffolds the climbs leave too little for them (10 seeds lose to the Xe-A-Thouls). A scaffold that rests without changing the level (a `dev rest`) would keep the levels the grinding earned.

## Boss tactics

* Juza: Gires from Rika and Hahn on whoever is hurt most, Gifoi, attacks; Dimates in the fort.
* Gy-Laguiah (2,580 HP, weak to water and anti-evil): ceramic mail (paid for by the sold drops) sets fire to 50 against his Firebreath; Barrier, Deban and War Cry first; Githu (Tsu before Chaz learns it), Giwat, Gires, attacks; Demi's Medic Pw before the room. The macros are made at the top, after the climb's level-ups. At the Climate Center: Barrier and Deban, then Flare, Nawat, Githu, Sar and Raja's Rever.
* Nurvus Zio: Rika swings the Psyco-Wand from the bag in the first macro (a piece step) while Demi casts Barrier and Gryz cries; then Githu, Gifoi, Gires and Demi's Dimates on whoever is hurt most; paralysis and poison cured before the room; Nurvus crossed with attacks so the techniques are left for him.
* Kuran's Dark Force (4,540 HP, weak to anti-evil and efess): Wren's Barrier, Rika's Deban and Raja's St. Fire, then Githu, Flare, Nawat, Rika's Sar and Raja's Rever on whoever falls (Res otherwise); silver shields and mail from Tyler, the ceramic pieces sold.
* The Xe-A-Thouls (three of 1,520 HP): a group hit makes all three cast Thndrblast (`hit_by_group`), so single-target techniques only: Barrier and Deban first, then Githu, Nafoi, Flare, Gisar and Kyra's Medice.
* Lashiec (6,383 HP, weak to fire): Barrier, Deban, Efess, Nathu and Kyra's Telele first, then Flare, Nathu, Rune's Nafoi, Gisar and Kyra's Medice (4 of 5 at the pacing levels, where Kyra's Nafoi, not yet learned at 31, had cost Chaz his step too); the inner castle is crossed with attacks and Rune's Gigra (an auto macro); heals between the walks to the Xe-A-Thouls.
* The second Dark Force (7,524 HP): Barrier, Deban, Kyra's Telele (his strength, which Lightshowr reads, down), Nawat and Nathu, then Flare, Nawat, Nathu, Gisar and Kyra's Medice (it heals Wren too); Garuberk Tower levelled in its first hall and climbed with attacks, Rever, Dimates and cures between walks (Meese's shop with Moon Dews opens only after him).
* The third Dark Force (8,240 HP): Barrier, Deban, Nathu and Efess, then Flare, Gisar, Nathu and Nawat; Moon Dews, Rever, cures and Dimates before; the island cave with attacks so Chaz keeps his technique points.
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
* ~~Found with the shut doors~~ (fixed in c63c8f4): the Gumbious entrance on Dezolis is a ring of eight exit cells around floor, and with `story.dark_force2` every one of them closes (`block_flag`), so after the second Dark Force the crater, and `AdjustGumbiousMap`'s way to B2, cannot be reached; the middle cells the shrunken door keeps need exits (or the ring's inner cells stay open).
* ~~Found by the retune (engine): a save holding a macro with a vehicle step does not load~~: fixed in 7d5abd3.
* Found by the retune (engine): a named auto macro now keeps every step every round (7d5abd3). The plan a player of the original follows on a climb is attacks until the battle turns, then techniques and heals; a named macro with a switch to core's choice once a member falls (the save's auto macro's own stop rule, kept on the named path) or core's choice for members the macro does not name would let the climbs keep both the boss's resources and the party alive.
* Found by the retune (to check against the original): Demi's Medic Pw has a `revive` effect on `all_allies`, which reaches only living members, so it never revives; a Rever whose default target is a fallen android turns to a living member and is lost ("has no target").
