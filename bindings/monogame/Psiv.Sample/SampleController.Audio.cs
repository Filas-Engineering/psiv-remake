using Psiv.Session;

namespace Psiv.Sample;

// What plays: a script's music and ambient loop while its event runs, otherwise the battle's or the area's track,
// and named cues for the sample's own actions and the battle's events. Tracks come from the data first (an area's
// music, an encounter's, game.json's title, victory and defeat tracks); where the data names none they are derived
// from what the session reports: `<kind>_<area>` (town_tidewater), `battle_<kind>` for visible and random battles,
// `battle_scripted` for an event's battle, `title`, and nothing on a battle's result screen.
public sealed partial class SampleController
{
	// A track's cross-fade into the next, 0 cutting: game.json's `presentation.music.fade_ms` when it gives one, else the
	// layout's `music_fade_ms`.
	private int CrossfadeMs => (_gameInfo ??= _s.GameInfo()).MusicFadeMs is >= 0 and int data ? data : Timing("music_fade_ms");
	// The music's fade when it stops: the layout's `music_stop_ms`. An ambient loop stops over 150 ms.
	private int StopFadeMs => Timing("music_stop_ms");
	private const int AmbientStopMs = 150;
	// Rate limits: one reveal tick per this much frame time, and one footstep per this much.
	private const int StepCueMs = 200;

	private readonly IAudioOut _audio;
	// What a script set while its event runs: null when it set nothing (the area's music plays), "" when it stopped it.
	private string? _scriptMusic;
	// Under `scene_end_music` "keep": the script's music outlived its event, and the area's own track the field last played.
	private bool _sceneMusicKept;
	private string _underTrack = "";

	private bool SceneMusicKeeps => Ui.ParamText("field", "scene_end_music", UiData(), "area") == "keep";
	private string? _scriptAmbient;
	private bool _refused;
	// A press the screen took with no sound at all (the battle's blank attack row under `attack_unarmed` "none", a shop step's
	// press held off by the layout's `welcome_ms`, `mode_ms`, `question_press` or `confirm_wait_ms`).
	private bool _silentPress;
	private int _lastTextTickMs = int.MinValue / 2;
	private int _lastStepMs = int.MinValue / 2;
	private (string Area, int X, int Y) _leaderCell;
	// The area the exit sound was last checked in.
	private string _soundArea = "";
	// The ridden vehicle's move sound, one per step the session took aboard: a path walk takes several steps in one update,
	// so each waits until `move_ms` (or, at 0, the step's time aboard) has passed since the one before.
	private readonly Queue<(string Cue, int SpacingMs, bool Restart)> _moveCues = new();
	private int _moveCueWaitMs;
	// The shop's or the inn's flow step before the update, for their `silent_steps`.
	private string _flowStepBefore = "";
	// Under the vehicle's `move_restart`: the move sound on its own voice, each one cutting the one before, and the time
	// since it last started; it stops once a step's spacing and a half pass with no step (the vehicle stands), off the
	// field or off the vehicle.
	private string _moveVoice = "";
	private int _moveVoiceSpacingMs;
	private int _moveVoiceMs;

	public IAudioOut Audio => _audio;

	private static readonly Screen[] MenuScreens =
		[Screen.Menu, Screen.Shop, Screen.Inn, Screen.SavePrompt, Screen.NameEntry, Screen.QuestLog, Screen.TextLog, Screen.Options, Screen.Enhancements, Screen.Pause, Screen.LoadGame, Screen.SoundTest, Screen.Extras, Screen.Find];

	// The cue for a battle event, played as its line shows.
	private static string? BattleCue(BattleEvent e, int partyCount) => e.Type switch
	{
		BattleEventType.DamageDealt => "hit",
		BattleEventType.Missed => "miss",
		BattleEventType.Critical => "critical",
		BattleEventType.Healed or BattleEventType.Revived => "heal",
		BattleEventType.StatusApplied or BattleEventType.StatModified => "status",
		BattleEventType.CombatantDefeated when e.Target >= partyCount => "enemy_down",
		BattleEventType.BattleEnded when e.GameOver => "game_over",
		BattleEventType.BattleEnded when e.Outcome == Outcome.Victory => "victory",
		_ => null,
	};

	private string? NoticeCue(Notice n)
	{
		// The field layout's `notice_cues`, `key=cue` pairs split by spaces, takes the place of the built-in table.
		string table = Ui.ParamText("field", "notice_cues", UiData(), "");
		if (table.Length > 0)
		{
			foreach (string pair in table.Split(' ', StringSplitOptions.RemoveEmptyEntries))
			{
				if (pair.Split('=') is [string key, string cue] && key == n.Key)
				{
					return cue;
				}
			}
			return null;
		}
		return n.Key switch
		{
			"game.saved" => "save",
			"game.level_up" => "level_up",
			// Field statuses (rules.json field_poison_every, field_paralysis) and a machine member standing up after a battle.
			"game.poison_fell" => "hit",
			"game.paralysis_worn_off" => "status",
			"game.machine_stood_up" => "heal",
			_ => null,
		};
	}

	// A script's audio action: music and ambient switch at once when instant (the rebuild after a skip or a load) and
	// otherwise fade; a cue that is instant was skipped, so nothing plays. Returns how long the event waits.
	private int PresentAudio(PresentationAction a)
	{
		int fade = a.Instant ? 0 : CrossfadeMs;
		switch (a.Type)
		{
		case ActionType.MusicPlay:
			// The script's own `fade <ms>` or `cut` (FadeMs), else the game's fade.
			_scriptMusic = a.Subject;
			_audio.PlayMusic(a.Subject, a.Instant ? 0 : a.FadeMs >= 0 ? a.FadeMs : fade);
			return 0;
		case ActionType.MusicStop:
			_scriptMusic = "";
			_audio.StopMusic(a.Instant || a.FadeMs == 0 ? 0 : StopFadeMs);
			return 0;
		case ActionType.MusicFade:
			_scriptMusic = "";
			int ms = a.Instant ? 0 : Math.Max(1, (int)(a.Seconds * 1000));
			_audio.StopMusic(ms);
			return ms;
		case ActionType.AmbientPlay:
			_scriptAmbient = a.Subject;
			_audio.PlayAmbient(a.Subject, fade);
			return 0;
		case ActionType.AmbientStop:
			_scriptAmbient = "";
			_audio.StopAmbient(a.Instant ? 0 : AmbientStopMs);
			return 0;
		default:
			if (!a.Instant && _s.FieldInfo() is { Aboard.Length: > 0 } aboard && _data.VehicleMoveSounds.TryGetValue(aboard.Aboard, out var move) && move.Move == a.Subject)
			{
				_moveCues.Enqueue((a.Subject, move.MoveMs > 0 ? move.MoveMs : Math.Max(1, aboard.LeaderStepMs), move.Restart));
			}
			else if (!a.Instant)
			{
				_audio.PlayCue(a.Subject);
			}
			return 0;
		}
	}

	private GameInfo? _gameInfo;

	private string MusicFor()
	{
		GameInfo game = _gameInfo ??= _s.GameInfo();
		if (_s.Mode == Mode.Title && !_battle.Active)
		{
			if (_soundTestTrack.Length > 0)
			{
				return _soundTestTrack;
			}
			// The title's track starts `intro_music_ms` into the intro; the intro is silent before.
			if (_introPlaying && _introMs < Ui.Param("title", "intro_music_ms", UiData(), 0))
			{
				return "";
			}
			// After the intro: the title's track goes on (`keep`), stops, or gives way to the named track.
			// Once Start has opened the menu, `start_music` ("keep", "stop" or a track id) says what plays.
			string menuMusic = _titleStarted ? Ui.ParamText("title", "start_music", UiData(), "keep") : "keep";
			if (menuMusic != "keep")
			{
				return menuMusic == "stop" ? "" : menuMusic;
			}
			// A skipped intro reads `intro_skip_music`, falling back to `intro_end_music`; one that played out reads `intro_end_music`.
			string endMusic = Ui.ParamText("title", "intro_end_music", UiData(), "keep");
			string afterIntro = !_introLeft ? "keep" : _introSkipped ? Ui.ParamText("title", "intro_skip_music", UiData(), endMusic) : endMusic;
			if (afterIntro != "keep")
			{
				return afterIntro == "stop" ? "" : afterIntro;
			}
			return game.TitleMusic.Length > 0 ? game.TitleMusic : "title";
		}
		// The credits' own track, while they play, over the scene's.
		if (_s.Mode == Mode.Menu && _s.MenuKind == MenuKind.Credits && _s.Credits() is { Music.Length: > 0 } credits)
		{
			return credits.Music;
		}
		if (_scriptMusic is not null)
		{
			return _scriptMusic;
		}
		FieldInfo? f = _s.FieldInfo();
		if (_battle.Active)
		{
			BattleInfo? battle = _s.BattleInfo();
			// The timings `victory_field_music_ms` and `escape_field_music_ms` (above 0) bring the area's track back that
			// long into a won or fled battle's result screen; else it waits until the screen closes.
			int back = battle?.Outcome switch
			{
				Outcome.Victory => Timing("victory_field_music_ms"),
				Outcome.Escaped => Timing("escape_field_music_ms"),
				_ => 0,
			};
			// The battle layout's `scripted_end_music` "battle": a battle the script ends goes on with its own music to the end.
			bool goesOn = battle is { Outcome: Outcome.ScriptedEnd, GameOver: false } && Ui.ParamText(BattleScreen, "scripted_end_music", UiData(), "victory") == "battle";
			if (_battle.Phase == BattlePhase.Ended && !goesOn && !(back > 0 && battle?.GameOver != true && _battle.EndedMs >= back))
			{
				return battle?.GameOver == true ? game.DefeatMusic : battle?.Outcome is Outcome.Victory or Outcome.ScriptedEnd ? game.VictoryMusic : "";
			}
			if (_battle.Phase == BattlePhase.Ended && !goesOn)
			{
				return FieldTrack(f);
			}
			if (battle?.Music.Length > 0)
			{
				return battle.Music;
			}
			string kind = FieldRenderer.KindName(f?.AreaKind ?? AreaKind.Field).ToLowerInvariant();
			return battle?.Source == BattleSource.Event ? "battle_scripted" : "battle_" + kind;
		}
		string area = FieldTrack(f);
		// The hold after an area change stops the music, unless the new area plays the track already playing, which goes on.
		return _mapHoldMs > MapFadeInMs && area != _audio.Music ? "" : area;
	}

	// The menu layout's `screen_cues` "press": a screen change plays the cue of the press that made it (see UpdateAudio);
	// "screens" (the default) plays `menu_open` and `menu_close` whenever a menu screen opens or closes.
	private bool PressCues => Ui.ParamText("menu", "screen_cues", UiData(), "screens") == "press";

	private string KeeperParam(Screen screen, string param) => Ui.ParamText(screen == Screen.Shop ? "shop" : "inn", param, UiData(), "");

	// A script's `music area none` ("-") plays nothing.
	private static string AreaTrack(FieldInfo? f) => f is null || f.Music == "-" ? "" : f.Music.Length > 0 ? f.Music : $"{FieldRenderer.KindName(f.AreaKind).ToLowerInvariant()}_{f.AreaId}";

	// The field layout's `music_loops` ("track=loop" pairs): after a battle or a load the area's track comes back as its
	// loop, and the loop playing counts as the track playing, so an area that plays the track keeps the loop going.
	private bool _loopNext;

	// The field layout's `music_kept` ("track=kept" pairs): an area whose track is the pair's first lets the second go on
	// when it plays already (not after a battle or a load), so walking on from an area that plays a song with its opening
	// into one that plays the song's continuation as a track of its own keeps the song going.
	private string FieldTrack(FieldInfo? f)
	{
		string area = AreaTrack(f);
		string loop = MusicLoop(area);
		if (loop.Length > 0 && (_loopNext || _audio.Music == loop))
		{
			return loop;
		}
		string kept = MusicLoop(area, "music_kept");
		return kept.Length > 0 && !_loopNext && _audio.Music == kept ? kept : area;
	}

	private string MusicLoop(string track, string param = "music_loops")
	{
		foreach (string pair in Ui.ParamText("field", param, UiData(), "").Split(' ', StringSplitOptions.RemoveEmptyEntries))
		{
			if (pair.IndexOf('=') is int eq and > 0 && pair[..eq] == track)
			{
				return pair[(eq + 1)..];
			}
		}
		return "";
	}

	// After each update: the music and ambient loop for where play stands, the profile's volumes, the cues for what
	// the input did on the screen it reached, and footsteps.
	private void UpdateAudio(int dtMs, Screen before, Screen after, BattlePhase phaseBefore, ActionInput input)
	{
		Profile p = _s.Profile();
		_audio.SetVolumes(p.MusicVolume, p.AmbientVolume, p.EffectsVolume);
		// The battle layout's `event_battle_music` "encounter": an event's battle whose encounter names its own track plays
		// it over the script's music, and the script's music does not come back after the battle (the area's track plays
		// until the script plays another).
		if (_scriptMusic is not null && _battle.Active && Ui.ParamText(BattleScreen, "event_battle_music", UiData(), "scene") == "encounter"
			&& _s.BattleInfo() is { Source: BattleSource.Event, Music.Length: > 0 })
		{
			_scriptMusic = null;
		}
		if (_battle.Active)
		{
			_loopNext = true;
		}
		// The field layout's `scene_end_music` "keep": the track an event left playing (not a stop, which gives the area's
		// track back) goes on after it until an area whose own track is not the one the field played last, a battle, or a
		// load; another event takes it on as its own.
		if (_sceneMusicKept && (_s.Mode is Mode.Event or Mode.Battle or Mode.Title || AreaTrack(_s.FieldInfo()) != _underTrack))
		{
			_sceneMusicKept = false;
			if (_s.Mode != Mode.Event)
			{
				_scriptMusic = null;
			}
		}
		string music = MusicFor();
		if (_scriptMusic is null && !_battle.Active && music.Length > 0 && _s.Mode is Mode.Field or Mode.Event)
		{
			_underTrack = AreaTrack(_s.FieldInfo());
		}
		if (music.Length == 0)
		{
			_audio.StopMusic(StopFadeMs);
		}
		else
		{
			_audio.PlayMusic(music, CrossfadeMs);
			// The first track the field plays after the battle or the load ends the comeback.
			if (!_battle.Active && _s.Mode != Mode.Title)
			{
				_loopNext = false;
			}
		}
		if (string.IsNullOrEmpty(_scriptAmbient))
		{
			_audio.StopAmbient(AmbientStopMs);
		}
		else
		{
			_audio.PlayAmbient(_scriptAmbient, CrossfadeMs);
		}

		bool menuBefore = Array.IndexOf(MenuScreens, before) >= 0, menuAfter = Array.IndexOf(MenuScreens, after) >= 0;
		// The shop's and the inn's `open_sound` as the keeper's screen opens, and their `silent_steps`: a Confirm at one of
		// those flow steps plays no cue.
		if (after is Screen.Shop or Screen.Inn && before is not (Screen.Shop or Screen.Inn) && KeeperParam(after, "open_sound") is { Length: > 0 } open)
		{
			_audio.PlayCue(open);
		}
		bool silentStep = before is Screen.Shop or Screen.Inn && input.Confirm && !_refused
			&& KeeperParam(before, "silent_steps").Split(' ', StringSplitOptions.RemoveEmptyEntries).Contains(_flowStepBefore);
		if (menuBefore != menuAfter && PressCues)
		{
			// The press decides: a confirm that leaves the menu, the pause page, the load list, the title or a travel list
			// plays `confirm` (a shop's or an inn's last press turns the keeper's farewell, which plays nothing), Back out
			// of a menu `menu_close`, and only the field's own menus open with `menu_open`.
			string? cue = (before is Screen.Menu or Screen.Pause or Screen.LoadGame or Screen.Title or Screen.Travel) && input.Confirm ? "confirm"
				: menuBefore && input.Back ? "menu_close"
				: before == Screen.Field && after is Screen.Menu or Screen.Pause ? "menu_open" : null;
			if (cue is not null)
			{
				_audio.PlayCue(cue);
			}
			if (_refused)
			{
				_audio.PlayCue("refuse");
			}
		}
		else if (menuBefore != menuAfter)
		{
			_audio.PlayCue(menuAfter ? "menu_open" : "menu_close");
		}
		else if (PressCues && before == Screen.Travel && after != Screen.Travel && input.Confirm)
		{
			_audio.PlayCue("confirm");
		}
		// The dialogue plays its own cues as it takes each press (UpdateDialogue). The battle's choosing is as it stood
		// before the update, so the press that ends it plays its cue too.
		else if (_silentPress || silentStep)
		{
		}
		else if (menuBefore || before == Screen.Title || (before == Screen.Battle && Choosing(phaseBefore)))
		{
			// Under `screen_cues` press a refused confirm plays `confirm` before `refuse`.
			if (_refused && PressCues && input.Confirm)
			{
				_audio.PlayCue("confirm");
			}
			if (_refused)
			{
				_audio.PlayCue("refuse");
			}
			else if (input.Confirm)
			{
				_audio.PlayCue("confirm");
			}
			else if (input.Back)
			{
				_audio.PlayCue("back");
			}
			else if (input.Pressed(GameAction.Up) || input.Pressed(GameAction.Down) || input.Pressed(GameAction.Left) || input.Pressed(GameAction.Right))
			{
				_audio.PlayCue("cursor");
			}
		}
		else if (_refused)
		{
			_audio.PlayCue("refuse");
		}
		_refused = false;
		_silentPress = false;

		// The move sounds waiting, off the field (a battle, an event's warp, the title) dropped. The wait keeps what a frame
		// overshot, so a steady walk plays them at its own pace.
		_moveCueWaitMs = Math.Max(_moveCueWaitMs - dtMs, -dtMs);
		if (_s.Mode != Mode.Field)
		{
			_moveCues.Clear();
		}
		if (_moveCues.Count > 0 && _moveCueWaitMs <= 0)
		{
			(string cue, int spacing, bool restart) = _moveCues.Dequeue();
			if (restart)
			{
				if (_moveVoice.Length > 0 && _moveVoice != cue)
				{
					_audio.StopCue(_moveVoice);
				}
				_audio.RestartCue(cue);
				(_moveVoice, _moveVoiceSpacingMs, _moveVoiceMs) = (cue, spacing, 0);
			}
			else
			{
				_audio.PlayCue(cue);
			}
			_moveCueWaitMs += spacing;
		}
		else if (_moveVoice.Length > 0)
		{
			_moveVoiceMs += dtMs;
			if (_s.Mode != Mode.Field || _s.FieldInfo() is not { Aboard.Length: > 0 } || _moveVoiceMs > _moveVoiceSpacingMs * 3 / 2)
			{
				_audio.StopCue(_moveVoice);
				_moveVoice = "";
			}
		}

		// The exit's `sound` as the party arrives through it.
		if (_s.FieldInfo() is { } arrived && arrived.AreaId != _soundArea)
		{
			if (_soundArea.Length > 0 && arrived.ExitSound.Length > 0)
			{
				_audio.PlayCue(arrived.ExitSound);
			}
			_soundArea = arrived.AreaId;
		}
		if (after == Screen.Field && _s.FieldInfo() is { } field)
		{
			(string, int, int) cell = (field.AreaId, field.LeaderX, field.LeaderY);
			if (cell != _leaderCell && cell.Item1 == _leaderCell.Area && _clockMs - _lastStepMs >= StepCueMs)
			{
				_audio.PlayCue("step");
				_lastStepMs = _clockMs;
			}
			_leaderCell = cell;
		}
		_audio.Update(dtMs);
	}
}
