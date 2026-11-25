# Audio import

`convert_audio.py` renders the music and sound effects of Phantasy Star IV (USA) into audio assets for the MonoGame sample ([docs/assets.md](../../docs/assets.md), "audio"). It runs the game's own sound driver on emulated sound chips, so tempo, instruments, vibrato, PSG noise and drum samples come from the ROM. Python 3 standard library and clang only. The output stays in `source-material/`, which git ignores. Never commit audio rendered from the ROM.

```bash
python3 -I tools/import/convert_audio.py --disasm PS4DISASM [--rom ROM] [--game source-material/import/game_full] \
	[--out source-material/import/audio] [--rate 44100] [--mono] [--jobs N] [--only NAME ...] [--force] [--check-driver]
cd bindings && dotnet run --project monogame/Psiv.Sample -- --data ../source-material/import/game_full \
	--check-assets --assets ../source-material/import/audio
```

`--rom` is the USA cartridge dump (SHA1 `bc7ff6d6…`). The script refuses any other dump. `--disasm` gives the sound names (`MusicID_`, `SFXID_` and `SpcSFXID_` in `ps4.constants.asm`). `--game` is the data directory whose audio ids the manifest covers. `--check-driver` also runs the driver check described below. A sound is rendered again only when `psiv_sound.c`, the settings or `--force` changes. A full render takes about 45 seconds on 8 cores.

Output in `OUT/`:

* `audio/music/NAME.wav`: the 52 songs ($81-$B4). `audio/cue/NAME.wav`: the sound effects ($B5-$F7) and the vehicle loops ($F8-$FA). Each sound is rendered once and is 16-bit stereo WAV at `--rate`. NAME is the constant's name in snake case (`MusicID_MotabiaTown` gives `motabia_town`).
* `assets.json`: an asset manifest with only `audio`, so `OUT` is an asset directory by itself. To merge it into a fuller directory, copy `OUT/audio/` beside that directory's `assets.json` and append the `audio` array. The `file` paths do not change.
* `catalog.json`: every rendered sound with its ROM id, length, loop points and how the loop was found.
* `report.txt`: coverage, each sound's loop, the cues left silent, the gaps, and the rendered sounds that no id asks for.

## How a sound is rendered

`psiv_sound.c` is built into `OUT/build/psiv_sound`. It holds:

* a 68000 interpreter. It calls the driver's entry at $D0000 once per frame, as the vertical blank handler does. The game writes its sound requests to `Sound_Index` ($FF500A), and the helper does the same.
* a Z80 interpreter with cycle counts. It runs the DAC driver that the 68000 driver copies to Z80 RAM. The DAC driver's sample rate comes from its own delay loops: from about 2000 Hz at note $81 to about 10300 Hz at $9D. Each read from the 68000 bus costs 3 more cycles.
* a YM2612 model with the same phase, envelope, LFO and operator algorithm as ymfm (the core psivrecomp uses): log-sine and exponent tables, detune, key scaling, channel 3 special mode, the DAC on channel 6, and the 9-bit output with the ladder offset. SSG-EG is not modeled. The driver never enables it, and the helper reports an error if it does.
* an SN76489 model with Sega's 16-bit noise register (taps 0 and 3).

Clocks are NTSC: 53,693,175 Hz master clock, 896,040 master clocks per frame (59.92 Hz). The YM2612 runs at its native 53,267 Hz, and the PSG is averaged into each YM2612 sample. When the 68000 releases the Z80 bus, the Z80 runs for 32 cycles, as during the driver's `StopZ80` retries on hardware. A 5 Hz high-pass filter removes the DC offset of the YM2612 output. A windowed-sinc filter then resamples the result to the output rate. The mix uses psivrecomp's mix: the YM2612 channel sum times 21, plus the PSG at full volume (124 YM2612 units per channel, in 2 dB steps). The overall gain is 1.8 instead of psivrecomp's 2.25. With 1.8, the loudest song (Behind the Circuit, peak 0.88) does not clip. Songs and effects use the same gain, so they keep the game's balance. `psiv_sound --lowpass HZ` adds a first-order low-pass for a console's output stage. By default there is none.

## Loop points

The driver is deterministic. After each frame the helper compares the driver's RAM ($FF5000-$FF539F) with the RAM after each earlier frame. The first repeat is the loop:

* exact: the whole state repeats.
* loose: the state repeats except the tempo divider's countdown and the vibrato counters. Some songs have a loop that is not a multiple of their tempo divider ($10 frames for the title theme). These songs never repeat exactly, and at the seam the tempo divider's phase is up to one divider period different. Repeats one frame apart do not count, because the tracks wait on the frame the divider reloads.
* without a track: a track drifts against the rest, so the state never repeats. In Organic Beat, FM3 gets 1 step quieter each pass. In Dezolis Town 1, the three PSG tracks loop at 6005 frames and the FM tracks at 5918. The loop is the repeat of the other tracks. The fewest tracks are left out: 1, then 2, then the three PSG tracks.

Next, the loop start moves earlier while the frame before it makes the same 68000 writes (YM2612 data, PSG, Z80 RAM) as the frame before the loop's end. A first pass can differ from later passes only in data that the driver no longer reads, for example old return addresses on a track's stack. Both points then move 25 ms later. The last 25 ms before the new end fade into the audio after the loop's start. This hides the chip phases that do not repeat (held notes, LFO, PSG counters). The file ends at `loop_end`.

Songs that end (Winners, Enemy Appearance, Mystery, Explosion, Staff Roll, The Promising Future 1 and 2, Dezoris de Don) get 1 second of silence, and their loop points hold that silence. Thus they play once, as in the game, and the sample does not loop them from the start. Effects that end are trimmed after their release. An effect that loops in the driver (the conveyor belt and the three vehicle sounds) is a cue. A cue cannot have loop points, so the file repeats the loop up to 3 seconds. `catalog.json` keeps the driver's loop as `driver_loop` for an ambient entry.

A loop that repeats only at the least common multiple of its tracks' lengths is kept whole: Defeat at a Blow (389 s) and Ooze (314 s). This is why the 52 songs take about 820 MB at 44100 Hz stereo. `--rate 22050` halves that.

## Verification

* The driver: psivrecomp checked its port against BizHawk (`tools/soundcheck.py --bizhawk`). Its count is 788,683 68000 writes to the YM2612 and PSG over 52 songs and 1800 driver ticks each. `--check-driver` plays the same sequence (stop all, the song 2 frames later, 1800 frames) and counts the same way. The count is identical: 788,683. A wrong instruction or flag in the 68000 interpreter changes the writes. `psiv_sound ROM music ID /dev/null --juke 1800 --write-log FILE` writes the per-tick log in the format of psivrecomp's `jukebox.lua`.
* All 52 songs and 68 of the 70 effects render with no unknown instruction or address. $F6 (Nothing) and $F7 (Unused 2) have no tracks.
* There is no machine check for the synthesis, the DAC stream or the mix (psivrecomp does not check these either). psivrecomp's build needs `third_party/ymfm` and `third_party/chips`, which are not on this machine, so the output could not be compared sample by sample. Spectrograms show the expected structure (pitched FM voices with harmonics, PSG noise drums, DAC kicks). For the loop seams, the sample before `loop_end` matches the sample before `loop_start`.

## Ids

The manifest covers every id that the sample accepts for `--game`, with the same rules as `GameData.Load`:

* `<kind>_<area>` for each area: the area's song in the original (`convert_maps.py`'s `meta/extras.json`). The 356 areas use 22 songs.
* `music.<name>` in `presentation.audio`: the song with that name.
* `sfx_<name>` for each effect the text plays (`{sound:N}` and `{sound_alt:N}` with N an effect's number, $B5 and up), as a cue: `convert_ui.py` gives the tag values the cue ids the manifest has.
* `sfx_<name>` in `presentation.audio`, which the scripts play with `sound`: the effect with that name, as a cue. The events converter writes effects without a dot because the script pattern in `GameData.Load` (`[A-Za-z0-9_]+`) stops at one; an id with a dot used with `sound` would count as a track, so the script leaves any such id out of the manifest and lists it in `report.txt`.
* the cues of the battle animation scripts' sound tracks (`--anim`, default `source-material/import/anim/battle_animation.json`, which `anim/to_schema.py` writes): the effect with that name, as a cue. Without an entry the sample plays its synthesized placeholder. Run the script again after `to_schema.py` names new cues.
* the sample's own tracks: `title` is The End of the Millennium (`GameMode_Sega`). `battle_field`, `battle_town` and `battle_dungeon` are Meet Them Head-On (`FieldRoutine_Battle`). `battle_scripted` is Defeat at a Blow, the song of most entries in `EventBattleMusicData`. A boss battle that names its own song (Laughter, The King of Terrors, Abyss and others) needs that id in the data.
* the sample's cues: `cursor` (Moving Cursor), `confirm` and `menu_open` (Selection; the field plays it as A/C open the menu or Start the system menu, FieldControls_GetInput), `hit` (Sword, the sound of most weapons), `miss` (Attack Miss), `heal` (Recovery), `status` (Buff Cast), `enemy_down` (Enemy Killed). The Winners jingle after a won battle is `game.json` `presentation.music.victory` (the original writes it as music), so the `victory` cue is silent. The original makes no sound for `back`, `refuse`, `menu_close`, `text`, `line`, `save`, `step`, `battle_start`, `game_over` (the game returns to the title in silence) `level_up`, and nothing for `critical` (a close-range weapon plays its own sound three more times, which the attack scripts carry, see anim/to_schema.py). These cues get `audio/cue/silence.wav`, a 10 ms silence, so the sample's placeholder does not play. To change a mapping, edit `SAMPLE_MUSIC` or `SAMPLE_CUES`.

## Gaps

* An area that no map of the original has (the events import's blank area, when its black scenes use one) gets `audio/cue/silence.wav` as its track.
* No id asks for Ooze (played from battle code, `loc_2EC80`), the vehicles' engines, the Telepipe or a few field effects. Cybernetic Carnival (vehicle battles) and Dungeon Arrange 2 (Ladea Tower, the Air Castle) come from the events import's music rules. Battle effects come from the recorded animations' cues; two of them (`sound_7_c`, `sound_fb`) name no rendered sound. Every sound is rendered and listed in `catalog.json`.
* An area whose song changes with the story (`Saved_Sound_Index`) gets its song from `extras.json` only.
