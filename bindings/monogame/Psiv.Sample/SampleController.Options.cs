using Microsoft.Xna.Framework.Input;

using Psiv.Session;

namespace Psiv.Sample;

// Options, from the title, the pause overlay or the field menu: the profile's settings, the save's difficulty and
// reward multiplier, and a Controls page over the bindings. Left and Right (or Confirm) change the selected value.
public sealed partial class SampleController
{
	private string ControlsRow => T("ui.options.controls");

	private readonly ScrollList _optList = new();
	private readonly ScrollList _optSub = new();
	private bool _controlsPage;
	// The action picked on the Controls page, choosing between rebinding and clearing it.
	private GameAction? _optAction;

	// One setting: its label, its value as shown, what it changes, and how it steps (null: it cannot be changed here).
	// Settings rows also list their levels by name with the one in force and how to choose one, for the system page's
	// picker (menu_system `settings` "picker").
	private sealed record OptionRow(string Label, string Value, string Description, Func<int, PsivResult>? Change,
		IReadOnlyList<string>? Levels = null, int Current = -1, Func<int, PsivResult>? Pick = null);

	// A text or battle speed row with the game's own levels (presentation.options): the level's name, stepping and
	// choosing by index. Null without them, where the built-in enum's row stands.
	private OptionRow? LevelRow(OptionSetting setting, string label, string help)
	{
		OptionLevels levels = _s.OptionLevels(setting);
		if (!levels.Declared)
		{
			return null;
		}
		List<string> names = [.. levels.Levels.Select(LevelName)];
		int at = levels.Current, n = levels.Levels.Count;
		return new(label, names[at], help, by => _s.SetOptionLevel(setting, (at + by + n) % n), names, at, i => _s.SetOptionLevel(setting, i));
	}

	// The id of the game's own level in force, null without levels of its own.
	private string? LevelId(OptionSetting setting) => _s.OptionLevels(setting) is { Declared: true } l ? l.Levels[l.Current].Id : null;

	// A level's name: the session's text, or the sample's own words for a key the tables lack.
	private string LevelName(OptionLevel level) => level.Label == level.LabelKey ? T(level.LabelKey) : level.Label;

	private void OpenOptions()
	{
		_optionsOverlay = true;
		_controlsPage = false;
		_controlsOnly = false;
		_optAction = null;
		_optList.Reset();
	}

	// The options on their Controls page alone (`_controlsOnly`): leaving the page leaves them.
	private void OpenControls()
	{
		OpenOptions();
		_controlsPage = true;
		_controlsOnly = true;
		_optSub.Reset();
	}

	private static T Step<T>(T value, int by) where T : struct, Enum
	{
		T[] all = Enum.GetValues<T>();
		return all[(Array.IndexOf(all, value) + by + all.Length) % all.Length];
	}

	private string SpeedName(BattleSpeed speed) => T(speed switch
	{
		BattleSpeed.X1 => "ui.multiplier.x1",
		BattleSpeed.X1_5 => "ui.multiplier.x1_5",
		BattleSpeed.X2 => "ui.multiplier.x2",
		_ => "ui.multiplier.x3",
	});

	private string RewardName(RewardMultiplier reward) => T(reward switch
	{
		RewardMultiplier.X1 => "ui.multiplier.x1",
		RewardMultiplier.X1_5 => "ui.multiplier.x1_5",
		_ => "ui.multiplier.x2",
	});

	// The save's difficulty: stepped through the session's presets while a game is in progress outside battle, shown
	// only otherwise. Its description is the preset's own, which says what it changes (UI-014).
	private OptionRow DifficultyRow(Settings settings)
	{
		Difficulties d = _s.Difficulties();
		int at = Math.Max(0, d.Presets.ToList().FindIndex(x => x.Id == settings.Difficulty));
		Difficulty current = d.Presets[at];
		string kept = T(d.CanChange ? "ui.options.difficulty_kept" : "ui.options.difficulty_fixed");
		return new(T("ui.options.difficulty"), current.Name, $"{kept} {current.Description}".Trim(),
			d.CanChange ? by => _s.SetSettings(d.Presets[(at + by + d.Presets.Count) % d.Presets.Count].Id, settings.RewardMultiplier) : null);
	}

	private List<OptionRow> OptionRows()
	{
		Profile p = _s.Profile();
		Settings settings = _s.Settings();
		IReadOnlyList<string> languages = _s.GameInfo().Languages;
		static int Volume(int value, int by) => Math.Clamp(value + 10 * by, 0, 100);
		return
		[
			SettingRow("text_speed")!,
			SettingRow("auto_advance")!,
			SettingRow("text_size")!,
			SettingRow("battle_speed")!,
			SettingRow("flashing")!,
			.. (_s.GameInfo().PartyTalkAmbient ? new OptionRow[] { new(T("ui.options.ambient_talk"), OnOffText(p.AmbientTalk), T("ui.options.ambient_talk_help"),
				_ => _s.SetProfile(p with { AmbientTalk = !p.AmbientTalk })) } : []),
			new(T("ui.options.names"), T(p.ShowShippedNames ? "ui.options.names_shipped" : "ui.options.names_restored"), T("ui.options.names_help"),
				_ => _s.SetProfile(p with { ShowShippedNames = !p.ShowShippedNames })),
			new(T("ui.options.language"), p.TextLanguage, T("ui.options.language_help"),
				by => _s.SetProfile(p with { TextLanguage = languages[(Math.Max(0, languages.ToList().IndexOf(p.TextLanguage)) + by + languages.Count) % languages.Count] })),
			new(T("ui.options.music_volume"), $"{p.MusicVolume}", T("ui.options.music_volume_help"),
				by => _s.SetProfile(p with { MusicVolume = Volume(p.MusicVolume, by) })),
			new(T("ui.options.ambient_volume"), $"{p.AmbientVolume}", T("ui.options.ambient_volume_help"),
				by => _s.SetProfile(p with { AmbientVolume = Volume(p.AmbientVolume, by) })),
			new(T("ui.options.effects_volume"), $"{p.EffectsVolume}", T("ui.options.effects_volume_help"),
				by => _s.SetProfile(p with { EffectsVolume = Volume(p.EffectsVolume, by) })),
			WindowModeRow(),
			DisplayLookRow(),
			DisplayStrengthRow(),
			FillWindowRow(),
			FillZoomRow(),
			EdgeFillRow(),
			FieldLifeRow(),
			RumbleRow(),
			BattleWeatherRow(),
			BattleFogRow(),
			HitSparksRow(),
			DifficultyRow(settings),
			new(T("ui.options.reward"), RewardName(settings.RewardMultiplier), T("ui.options.reward_help"),
				_s.Difficulties().CanChange ? by => _s.SetSettings(settings.Difficulty, Step(settings.RewardMultiplier, by)) : null),
			.. RealtimeFieldRows(),
			new(ControlsRow, "", T("ui.options.controls_help"), null),
		];
	}

	// A setting the Options screen, the system page and the Extras menu share (UiFields.SettingRows).
	// A settings row by id (UiFields.SettingRows); null for any other id, a row that is no setting (save, quit, controls).
	private OptionRow? SettingRow(string id)
	{
		Profile p = _s.Profile();
		return id switch
		{
			"text_speed" => LevelRow(OptionSetting.TextSpeed, T("ui.options.text_speed"), T("ui.options.text_speed_help"))
				?? new(T("ui.options.text_speed"), T(NameKind.TextSpeed, (int)p.TextSpeed), T("ui.options.text_speed_help"),
				by => _s.SetProfile(p with { TextSpeed = Step(p.TextSpeed, by) }),
				[.. Enum.GetValues<TextSpeed>().Select(v => T(NameKind.TextSpeed, (int)v))], (int)p.TextSpeed, i => _s.SetProfile(p with { TextSpeed = (TextSpeed)i })),
			"auto_advance" => new(T("ui.options.auto_advance"), OnOffText(p.AutoAdvance), T("ui.options.auto_advance_help"),
				_ => _s.SetProfile(p with { AutoAdvance = !p.AutoAdvance }),
				[OnOffText(false), OnOffText(true)], p.AutoAdvance ? 1 : 0, i => _s.SetProfile(p with { AutoAdvance = i == 1 })),
			"text_size" => new(T("ui.options.text_size"), $"{p.TextSizePercent}%", T("ui.options.text_size_help"),
				by => _s.SetProfile(p with { TextSizePercent = Math.Clamp(p.TextSizePercent + 10 * by, 100, 150) }),
				[.. Enumerable.Range(0, 6).Select(i => $"{100 + 10 * i}%")], (p.TextSizePercent - 100) / 10, i => _s.SetProfile(p with { TextSizePercent = 100 + 10 * i })),
			"battle_speed" => LevelRow(OptionSetting.BattleSpeed, T("ui.options.battle_speed"), T("ui.options.battle_speed_help"))
				?? new(T("ui.options.battle_speed"), SpeedName(p.BattleSpeed), T("ui.options.battle_speed_help"),
				by => _s.SetProfile(p with { BattleSpeed = Step(p.BattleSpeed, by) }),
				[.. Enum.GetValues<BattleSpeed>().Select(SpeedName)], (int)p.BattleSpeed, i => _s.SetProfile(p with { BattleSpeed = (BattleSpeed)i })),
			// The sample's own, kept in controls.json beside the auto play macro.
			"auto_trouble" => new(T("ui.options.auto_trouble"), T(NameKind.MacroTrouble, (int)_bindings.AutoTrouble), T("ui.options.auto_trouble_help"),
				by => ChangeAutoMode(() => _bindings.AutoTrouble = Step(_bindings.AutoTrouble, by)),
				[.. Enum.GetValues<MacroTrouble>().Select(v => T(NameKind.MacroTrouble, (int)v))], (int)_bindings.AutoTrouble,
				i => ChangeAutoMode(() => _bindings.AutoTrouble = (MacroTrouble)i)),
			"auto_policy" => new(T("ui.options.auto_policy"), T(NameKind.MacroPolicy, (int)_bindings.AutoPolicy), T("ui.options.auto_policy_help"),
				by => ChangeAutoMode(() => _bindings.AutoPolicy = Step(_bindings.AutoPolicy, by)),
				[.. Enum.GetValues<MacroPolicy>().Select(v => T(NameKind.MacroPolicy, (int)v))], (int)_bindings.AutoPolicy,
				i => ChangeAutoMode(() => _bindings.AutoPolicy = (MacroPolicy)i)),
			"flashing" => FlashingRow(),
			_ => null,
		};
	}

	private PsivResult ChangeAutoMode(Action change)
	{
		change();
		SaveControls();
		// A battle's auto play takes the change from its next round.
		_autoPlaying = "";
		return PsivResult.Success;
	}

	// The flashing level (FlashLevel): `reduced` (the profile's reduced flash: replacements, damping and the flash limit),
	// `standard` (the flash limit only) and `original` (scripts as authored, no limit), which asks the photosensitivity
	// question unless the notice was seen, and which game.json's `presentation.flash_original` false or the options
	// layout's `flashing_original` 0 leaves out. A profile that never chose follows its reduced flash.
	public FlashLevel Flashing => _s.Profile() is var p && p.Flashing != FlashLevel.Unset ? p.Flashing : p.ReducedFlash ? FlashLevel.Reduced : FlashLevel.Standard;

	private bool OriginalOffered => _s.GameInfo().FlashOriginal && Ui.Param("options", "flashing_original", UiData(), 1) != 0;

	// A new profile's level in normal play: game.json's `presentation.flash_default`, reduced when it names original and
	// the data hides original.
	private void ApplyNewProfileFlashing()
	{
		GameInfo info = _s.GameInfo();
		FlashLevel level = info.FlashDefault == FlashLevel.Original && !info.FlashOriginal ? FlashLevel.Reduced : info.FlashDefault;
		Report(SetFlashing(level, confirmed: true));
	}

	// The notice was seen: that stands for the warning `original` asks once.
	private void NoticeAnswer(FlashLevel level)
	{
		_flashNotice = false;
		Report(_s.SetProfile(_s.Profile() with { FlashNoticeSeen = true }));
		Report(SetFlashing(level, confirmed: true));
		_log($"flashing: {level.ToString().ToLowerInvariant()} from the notice");
	}

	// The photosensitivity notice is up: nothing but it draws or takes input.
	private bool _flashNotice;

	// Sets the level in the profile; `confirmed` stands for the warning's answer (the notice, a script's `flashing` verb).
	public PsivResult SetFlashing(FlashLevel level, bool confirmed = false)
	{
		Profile p = _s.Profile();
		if (level == FlashLevel.Original && !p.FlashNoticeSeen && !confirmed)
		{
			_confirm.Ask(T("ui.options.flashing_warning"), () => Report(SetFlashing(FlashLevel.Original, confirmed: true)));
			return PsivResult.Success;
		}
		return _s.SetProfile(p with { Flashing = level, ReducedFlash = level == FlashLevel.Reduced, FlashNoticeSeen = p.FlashNoticeSeen || confirmed && level == FlashLevel.Original });
	}

	public DisplayLook DisplayChoice => _bindings.DisplayLook;

	public int DisplayStrength => _bindings.DisplayStrength;

	private string LookText(DisplayLook look) => T("ui.options.display." + DisplayDevices.Name(look));

	private PsivResult SetDisplayLook(DisplayLook look)
	{
		_bindings.DisplayLook = look;
		SaveControls();
		return PsivResult.Success;
	}

	private PsivResult SetDisplayStrength(int strength)
	{
		_bindings.DisplayStrength = Math.Clamp(strength, 0, 100);
		SaveControls();
		return PsivResult.Success;
	}

	private OptionRow DisplayLookRow()
	{
		DisplayLook[] looks = [DisplayLook.Auto, DisplayLook.Off, DisplayLook.Soft, DisplayLook.Crt, DisplayLook.Lcd];
		DisplayLook chosen = _bindings.DisplayLook;
		int at = Math.Max(0, Array.IndexOf(looks, chosen));
		string value = chosen == DisplayLook.Auto
			? $"{LookText(DisplayLook.Auto)} ({LookText(DisplayDevices.Resolve(chosen))})"
			: LookText(chosen);
		return new(T("ui.options.display"), value, T("ui.options.display_help"),
			by => SetDisplayLook(looks[(at + by + looks.Length) % looks.Length]),
			[.. looks.Select(LookText)], at, i => SetDisplayLook(looks[i]));
	}

	private OptionRow PlayToggle(string key, bool on, Action<bool> set) => new(T("ui.options." + key), OnOffText(on), T("ui.options." + key + "_help"),
		_ =>
		{
			set(!on);
			SaveControls();
			return PsivResult.Success;
		});

	private OptionRow BattleWeatherRow() => PlayToggle("battle_weather", _bindings.BattleWeather, v => _bindings.BattleWeather = v);

	private OptionRow EdgeFillRow() => PlayToggle("edge_fill", _bindings.EdgeFill, v => _bindings.EdgeFill = v);

	private OptionRow WindowModeRow() => new(T("ui.options.window_mode"), T(_bindings.Fullscreen ? "ui.options.window_mode_full" : "ui.options.window_mode_window"), T("ui.options.window_mode_help"),
		_ =>
		{
			Fullscreen = !_bindings.Fullscreen;
			return PsivResult.Success;
		},
		[T("ui.options.window_mode_window"), T("ui.options.window_mode_full")], _bindings.Fullscreen ? 1 : 0, i =>
		{
			Fullscreen = i == 1;
			return PsivResult.Success;
		});

	private OptionRow FillWindowRow() => PlayToggle("fill_window", _bindings.FillWindow, v => _bindings.FillWindow = v);

	private OptionRow FillZoomRow()
	{
		int at = _bindings.FillZoomOut;
		string Name(int i) => i == 0 ? T("ui.options.fill_zoom_auto") : $"-{i}";
		return new(T("ui.options.fill_zoom"), Name(at), T("ui.options.fill_zoom_help"),
			by => SetFillZoom(at + by),
			[.. Enumerable.Range(0, 4).Select(Name)], at, SetFillZoom);
	}

	private PsivResult SetFillZoom(int value)
	{
		_bindings.FillZoomOut = Math.Clamp(value, 0, 3);
		SaveControls();
		return PsivResult.Success;
	}

	private OptionRow BattleFogRow() => PlayToggle("battle_fog", _bindings.BattleFog, v => _bindings.BattleFog = v);

	private OptionRow HitSparksRow() => PlayToggle("hit_sparks", _bindings.HitSparks, v => _bindings.HitSparks = v);

	private OptionRow RumbleRow() => new(T("ui.options.rumble"), OnOffText(_bindings.Rumble), T("ui.options.rumble_help"),
		_ =>
		{
			_bindings.Rumble = !_bindings.Rumble;
			if (!_bindings.Rumble)
			{
				RumbleLevel = 0;
			}
			SaveControls();
			return PsivResult.Success;
		});

	private OptionRow FieldLifeRow() => new(T("ui.options.field_life"), OnOffText(_bindings.FieldLife), T("ui.options.field_life_help"),
		_ =>
		{
			_bindings.FieldLife = !_bindings.FieldLife;
			SaveControls();
			return PsivResult.Success;
		});

	private OptionRow DisplayStrengthRow()
	{
		int at = _bindings.DisplayStrength;
		return new(T("ui.options.display_strength"), $"{at}", T("ui.options.display_strength_help"),
			by => SetDisplayStrength(at + 10 * by),
			[.. Enumerable.Range(0, 11).Select(i => $"{i * 10}")], at / 10, i => SetDisplayStrength(i * 10));
	}

	private OptionRow FlashingRow()
	{
		FlashLevel[] levels = OriginalOffered ? [FlashLevel.Reduced, FlashLevel.Standard, FlashLevel.Original] : [FlashLevel.Reduced, FlashLevel.Standard];
		int at = Math.Max(0, Array.IndexOf(levels, Flashing));
		return new(T("ui.options.flashing"), T("ui.options.flashing." + Flashing.ToString().ToLowerInvariant()), T("ui.options.flashing_help"),
			by => SetFlashing(levels[(at + by + levels.Length) % levels.Length]),
			[.. levels.Select(l => T("ui.options.flashing." + l.ToString().ToLowerInvariant()))], at, i => SetFlashing(levels[i]));
	}

	// Only while the real-time field input is on, since nothing else reads them.
	private IEnumerable<OptionRow> RealtimeFieldRows()
	{
		if (!_realtimeField)
		{
			yield break;
		}
		yield return new(T("ui.options.always_run"), OnOffText(AlwaysRunOn), T("ui.options.always_run_help"),
			_ => { ToggleAlwaysRun(); return PsivResult.Success; });
		yield return new(T("ui.options.interact_prompt"), OnOffText(_bindings.InteractPrompt), T("ui.options.interact_prompt_help"),
			_ => { _bindings.InteractPrompt = !_bindings.InteractPrompt; return SaveFieldOptions(); });
	}

	// The interaction prompt lives in controls.json beside the bindings (the profile has no field for it), saved at once.
	private PsivResult SaveFieldOptions()
	{
		SaveControls();
		return PsivResult.Success;
	}

	private void UpdateOptions(ActionInput input)
	{
		if (_controlsPage)
		{
			UpdateControlsPage(input);
			return;
		}
		List<OptionRow> rows = OptionRows();
		_optList.Move(input, rows.Count);
		OptionRow row = rows[_optList.Cursor];
		if (input.Back)
		{
			_optionsOverlay = false;
			return;
		}
		int by = input.Pressed(GameAction.Left) ? -1 : input.Pressed(GameAction.Right) || input.Confirm ? 1 : 0;
		if (row.Label == ControlsRow && input.Confirm)
		{
			_controlsPage = true;
			_optAction = null;
			_optSub.Reset();
		}
		else if (by != 0 && row.Change is not null)
		{
			Report(row.Change(by));
		}
	}

	private void UpdateControlsPage(ActionInput input)
	{
		GameAction[] actions = ControlActions();
		if (_optAction is { } action)
		{
			_optList.Move(input, 2);
			if (input.Back)
			{
				_optAction = null;
			}
			else if (input.Confirm)
			{
				_optAction = null;
				if (_optList.Cursor == 0)
				{
					BeginCapture(action);
				}
				else if (!ClearBinding(action))
				{
					Say(T("ui.options.required", ActionText(action)));
				}
			}
			return;
		}
		_optSub.Move(input, actions.Length + 1);
		if (input.Back)
		{
			_controlsPage = false;
			_optionsOverlay = !_controlsOnly;
			_optList.Cursor = OptionRows().FindIndex(r => r.Label == ControlsRow);
			if (SaveControls())
			{
				Say(T("ui.options.controls_saved"));
			}
		}
		else if (input.Confirm && _optSub.Cursor == actions.Length)
		{
			_confirm.Ask(T("ui.options.reset_confirm"), ResetControls);
		}
		else if (input.Confirm)
		{
			_optAction = actions[_optSub.Cursor];
			_optList.Reset();
		}
	}

	private void DrawOptions(IDrawSurface s, IDrawSurface t, Art art)
	{
		UiContext data = UiData()
			.Set("title_mode", _s.Mode == Mode.Title)
			.Set("scene", (UiSlot)((x, y, w, h) => DrawTitleScene(t, art, x, y, w, h)))
			.Set("backdrop", (UiSlot)((_, _, _, _) => DrawBackdrop(t, art, "options")))
			.Set("title", T(_controlsPage ? "ui.options.controls" : "ui.options.title"))
			.Set("on_controls", _controlsPage)
			.Set("controls", (UiSlot)((x, y, w, h) => DrawControlsPage(s, t, x, y, w, h)))
			.Set("toasts", (UiSlot)((x, y, w, h) => DrawToasts(t, t.Width - x - w, y + h, right: true)))
			.Set("hint", _controlsPage
				? T("ui.options.hint_controls", Hint(GameAction.Up), Hint(GameAction.Down), Hint(GameAction.Confirm), Hint(GameAction.Back))
				: T("ui.options.hint", Hint(GameAction.Up), Hint(GameAction.Down), Hint(GameAction.Left), Hint(GameAction.Right), Hint(GameAction.Confirm), Hint(GameAction.Back)));
		if (!_controlsPage)
		{
			List<OptionRow> rows = OptionRows();
			data.Set("rows", rows.Select(row => new UiContext(data)
					.Set("text", $"{row.Label}: {row.Value}".TrimEnd(' ', ':'))
					.Set("label", row.Label)
					.Set("value", row.Value)
					.Set("changeable", row.Change is not null)
					.Set("enabled", row.Change is not null || row.Label == ControlsRow)).ToList())
				.Set("list", _optList)
				.Set("description", rows[Math.Clamp(_optList.Cursor, 0, rows.Count - 1)].Description);
		}
		Ui.Draw("options", s, t, data);
	}

	private void DrawControlsPage(IDrawSurface s, IDrawSurface t, int x, int y, int w, int h)
	{
		GameAction[] actions = ControlActions();
		string resetRow = T("ui.options.reset");
		UiContext data = UiArea(x, y, w, h);
		Ui.Draw("controls", s, t, data
			.Set("actions", actions.Select((a, i) => new UiContext(data)
					.Set("label", ActionText(a))
					.Set("description", T("ui.action_help." + Snake(a.ToString())))
					.Set("group", i == 0 || ControlGroup(actions[i - 1]) != ControlGroup(a) ? T("ui.controls.group." + ControlGroup(a)) : "")
					.Set("keys", BindingsText(_bindings.KeysOf(a).Select(KeyText)))
					.Set("buttons", BindingsText(_bindings.ButtonsOf(a).Select(ButtonText)))
					.Set("reset", false))
				.Append(new UiContext(data).Set("label", resetRow).Set("description", T("ui.options.reset_help")).Set("group", "")
					.Set("reset", true)).ToList())
			.Set("list", _optSub)
			.Set("active", _optAction is null && Capturing is null)
			.Set("picking", _optAction is not null)
			.Set("action_name", _optAction is { } picked ? ActionText(picked) : "")
			.Set("choices", new List<string> { T("ui.options.rebind"), T("ui.options.clear") })
			.Set("choice", _optList.Cursor)
			.Set("capturing", Capturing is not null)
			.Set("ask", Capturing is { } capturing ? T("ui.options.press_for", ActionText(capturing), KeyText(Keys.Escape)) : ""));
		_probeSelected = _optSub.Cursor == actions.Length ? resetRow : ActionText(actions[_optSub.Cursor]);
		_probeTop = _optSub.Top;
		if (_optAction is not null)
		{
			_probeSelected = T(_optList.Cursor == 0 ? "ui.options.rebind" : "ui.options.clear");
		}
	}
}
