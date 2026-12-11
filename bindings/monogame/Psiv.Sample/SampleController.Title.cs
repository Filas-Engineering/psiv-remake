using Microsoft.Xna.Framework;

using Psiv.Session;

namespace Psiv.Sample;

public sealed partial class SampleController
{
	private static readonly string LibraryVersion = GameSession.LibraryVersion;
	private string _soundTestTrack = "";
	// The title art's sizes as the last title frame gave them to the layout.
	private string _probeTitleSizes = "-";
	// Whether the story was finished, read once each time the title comes back.
	private bool? _clearRecord;
	// The title's erase list is up, and its cursor.
	private bool _erasing;
	private int _eraseCursor;

	// The title's start state is up: the layout asks for one and no key has been pressed since the title came up.
	private bool _titleStarted;

	private bool TitleStart => Layout.Screen("title").Start && !_titleStarted && !_introPlaying;

	// The title layout's `intro` plays: on the first title since the program started, after a defeat under
	// `after_defeat` "intro" or "intro:STEP", and after any other return under `after_quit` likewise. `_introMs` counts
	// from its start.
	private bool _introPlaying;
	private int _introMs;
	private bool _titleBooted;
	// The intro played on this title and ended or was skipped: the title param `intro_end_music` then says what plays.
	private bool _introLeft;
	// The intro was left by a press (skipped), not by playing to its end: `intro_skip_music` then says what plays.
	private bool _introSkipped;
	// The title has decided how it opens since it came up.
	private bool _titleEntered;

	// How the title opens each time it comes up: after a defeat as the `after_defeat` param says (the menu, the start state,
	// the intro), after any other return (a quit, the credits' end) as `after_quit` says, else the intro on boot, else the
	// start state as before.
	private void EnterTitle()
	{
		_titleEntered = true;
		UiScreenLayout layout = Layout.Screen("title");
		string after = _s.WorldInfo().GameOver ? Ui.ParamText("title", "after_defeat", UiData(), "")
			: _titleBooted ? Ui.ParamText("title", "after_quit", UiData(), "") : "";
		_introPlaying = layout.Intro is not null && (after.StartsWith("intro", StringComparison.Ordinal) || after == "" && !_titleBooted);
		// `intro:STEP` starts the intro at that step.
		_introMs = after.StartsWith("intro:", StringComparison.Ordinal) && layout.Intro is { } steps
			? steps.TakeWhile(st => $"intro:{st.Name}" != after).Sum(st => st.Ms) : 0;
		_titleStarted = after == "menu";
		_titleBooted = true;
		_introLeft = false;
		_introSkipped = false;
	}

	// The intro's step now: its index, and the milliseconds into it; past the last step, null.
	private (int Index, int Ms)? IntroAt()
	{
		List<(string Name, int Ms)> steps = Layout.Screen("title").Intro ?? [];
		int ms = _introMs;
		for (int i = 0; i < steps.Count; i++)
		{
			if (ms < steps[i].Ms)
			{
				return (i, ms);
			}
			ms -= steps[i].Ms;
		}
		return null;
	}

	// The title's entries that can be chosen now, in the layout's order (`options`) or the built-in one.
	private List<(string Id, string Label, Func<PsivResult> Run)> TitleOptions()
	{
		var options = new List<(string, string, Func<PsivResult>)>();
		_clearRecord ??= _s.ClearRecordExists();
		UiScreenLayout layout = Layout.Screen("title");
		UiContext? fields = layout.OptionWhen.Count > 0 ? TitleSaveFields(UiData()) : null;
		foreach (string id in layout.Options ?? [.. UiFields.TitleEntries])
		{
			if (layout.OptionWhen.GetValueOrDefault(id) is { } when && !Ui.Holds(when, fields!))
			{
				continue;
			}
			switch (id)
			{
			case "retry" when _s.WorldInfo().CanRetry && AutosaveOn:
				options.Add((id, T("ui.title.retry"), _s.RetryBattle));
				break;
			case "new_game":
				options.Add((id, T("ui.title.new_game"), () =>
				{
					PsivResult r = _s.NewGame();
					if (r == PsivResult.Success && _s.Mode == Mode.Event)
					{
						_darkness = 1f;
						_fadeWhite = false;
						_mapHoldArea = _s.FieldInfo()?.AreaId ?? "";
					}
					return r;
				}));
				break;
			// The title layout's `continue` "choose" opens the Load list in place of loading the newest save; with no save
			// the session's refusal still shows.
			case "continue" when Ui.ParamText("title", "continue", UiData(), "newest") == "choose" && (_s.Saves()?.Count ?? 0) > 0:
				options.Add((id, T("ui.title.continue"), () =>
				{
					OpenLoadList(newest: true);
					return PsivResult.Success;
				}));
				break;
			case "continue":
				options.Add((id, T("ui.title.continue"), () =>
				{
					_loopNext = true;
					return _s.ContinueGame();
				}));
				break;
			// The session says whether a load is accepted from here (refused away from the title by the spec's table).
			case "load" when _s.CanLoad:
				options.Add((id, T("ui.title.load"), () =>
				{
					OpenLoadList(newest: false);
					return PsivResult.Success;
				}));
				break;
			case "sound_test" when _clearRecord == true:
				options.Add((id, T("ui.title.sound_test"), () =>
				{
					_soundTestOverlay = true;
					_list.Reset();
					return PsivResult.Success;
				}));
				break;
			// The built-in order lists erase only for a layout that sets the older `erase` param, so the built-in title
			// keeps its entries; a layout's own `options` shows it wherever it puts it.
			case "erase" when Layout.Screen("title").Options is not null || Ui.Param("title", "erase", UiData(), 0) != 0:
				options.Add((id, T("ui.title.erase"), () =>
				{
					_erasing = true;
					_eraseCursor = 0;
					return PsivResult.Success;
				}));
				break;
			case "controls":
				options.Add((id, T("ui.title.controls"), () =>
				{
					OpenControls();
					return PsivResult.Success;
				}));
				break;
			case "options":
				options.Add((id, T("ui.title.options"), () =>
				{
					OpenOptions();
					return PsivResult.Success;
				}));
				break;
			case "enhancements":
				options.Add((id, T("ui.enhancements.title"), () =>
				{
					OpenEnhancements();
					return PsivResult.Success;
				}));
				break;
			case "quit":
				options.Add((id, T("ui.title.quit"), () =>
				{
					QuitRequested = true;
					return PsivResult.Success;
				}));
				break;
			}
		}
		return options;
	}

	private UiContext TitleSaveFields(UiContext ctx)
	{
		int saves = _s.Saves()?.Count ?? 0;
		return ctx.Set("has_save", saves > 0).Set("save_count", saves).Set("has_clear", _clearRecord == true).Set("can_load", _s.CanLoad);
	}

	// Any key or button but the window's and the developer tools' own function keys.
	private static bool AnyPress(InputState raw) => raw.PressedButtons.Any()
		|| raw.PressedKeys.Any(k => k is not (>= Microsoft.Xna.Framework.Input.Keys.F1 and <= Microsoft.Xna.Framework.Input.Keys.F24 or Microsoft.Xna.Framework.Input.Keys.OemTilde));

	// Set by the program for a new profile in normal play: the title says once that flashing is reduced.
	public static bool NewProfile { get; set; }

	// Every slot with a file, damaged ones too since they can be erased: manual ones first, then the autosaves.
	private List<SaveSummary> ErasableSaves() => [.. (_s.Saves() ?? []).OrderBy(v => v.Autosave)];

	private List<string> EraseRows(List<SaveSummary> saves) => saves.Count == 0 ? [T("ui.title.erase_none")]
		: [.. saves.Select(v => v.Slot + (v.Autosave && AutosaveOn ? " " + T("ui.saves.autosave") : "") + "   " + (v.Damaged ? T("ui.saves.damaged") : $"{_s.DisplayName(v.Area)}   {Clock(v.PlayTimeMs)}"))];

	// The erase list: Confirm asks with ui.title.erase_confirm, then EraseSave; the session's notice (game.save_erased) or
	// its refusal shows as a notice, and the list is read again. Back, or nothing left to erase, returns to the options.
	private void UpdateErase(ActionInput input)
	{
		List<SaveSummary> saves = ErasableSaves();
		if (input.Back)
		{
			_erasing = false;
			return;
		}
		if (saves.Count == 0)
		{
			_erasing = !input.Confirm;
			return;
		}
		if (input.Pressed(GameAction.Up))
		{
			_eraseCursor = (_eraseCursor + saves.Count - 1) % saves.Count;
		}
		if (input.Pressed(GameAction.Down))
		{
			_eraseCursor = (_eraseCursor + 1) % saves.Count;
		}
		_eraseCursor = Math.Clamp(_eraseCursor, 0, saves.Count - 1);
		if (input.Confirm)
		{
			string slot = saves[_eraseCursor].Slot;
			_confirm.Ask(T("ui.title.erase_confirm", slot), () =>
			{
				Report(_s.EraseSave(slot));
				_eraseCursor = Math.Clamp(_eraseCursor, 0, Math.Max(0, ErasableSaves().Count - 1));
			});
		}
	}

	private void UpdateTitle(int dtMs, ActionInput input)
	{
		if (!_titleEntered)
		{
			EnterTitle();
		}
		if (_introPlaying)
		{
			_introMs += dtMs;
			bool pressed = input.AnyPressed;
			// A press during the step the title's `intro_logo_step` names skips only that step; the intro goes on.
			if (pressed && IntroAt() is { } at && Layout.Screen("title").Intro![at.Index].Name == Ui.ParamText("title", "intro_logo_step", UiData(), ""))
			{
				_introMs += Layout.Screen("title").Intro![at.Index].Ms - at.Ms;
				pressed = false;
			}
			if (pressed || IntroAt() is null)
			{
				_introPlaying = false;
				_introLeft = true;
				_introSkipped = pressed;
				// `intro_skip_to` "menu": a key that skips the intro opens the menu at once, past the press-start state.
				if (pressed && Ui.ParamText("title", "intro_skip_to", UiData(), "start") == "menu")
				{
					_titleStarted = true;
					_cursor = 0;
				}
			}
			return;
		}
		if (_erasing)
		{
			UpdateErase(input);
			return;
		}
		if (NewProfile)
		{
			NewProfile = false;
			ApplyNewProfileFlashing();
			// A first start with no saves points to the keys, when the title lists Controls.
			if ((_s.Saves()?.Count ?? 0) == 0 && TitleOptions().Any(o => o.Id == "controls"))
			{
				Say(T("ui.title.controls_notice"));
			}
			return;
		}
		if (TitleStart)
		{
			if (input.AnyPressed)
			{
				_titleStarted = true;
				_cursor = 0;
			}
			return;
		}
		if (input.Pressed(GameAction.Extras))
		{
			OpenExtras();
			return;
		}
		var options = TitleOptions();
		Move(input, options.Count);
		if (input.Confirm && options.Count > 0)
		{
			Report(options[_cursor].Run());
		}
	}

	// The field scene behind the title, the load list and the title's options, or the title art's background, then the
	// title art's layers, in the rectangle the layout's `scene` slot gives (clipped to it when it is not the whole screen).
	private void DrawTitleScene(IDrawSurface s, Art art, int left, int top, int width, int height)
	{
		bool clip = left != 0 || top != 0 || width != s.Width || height != s.Height;
		if (clip)
		{
			s.Clip(left, top, width, height);
		}
		if (art.Title?.Background is int background)
		{
			s.Image(background, left, top, width, height, Color.White);
		}
		else
		{
			Art.TileSet tiles = art.Tiles(Theme.Field);
			static CellFlags Terrain(int x, int y) => y <= 1 ? CellFlags.Wall : y is 11 or 12 ? CellFlags.Water : CellFlags.Floor;
			int frame = tiles.WaterFrame(_clockMs), cell = Layout.Styles.Param("field_cell");
			for (int y = 0; y * cell < height; y++)
			{
				for (int x = 0; x * cell < width; x++)
				{
					FieldRenderer.DrawCell(s, tiles, Terrain, x, y, left + x * cell, top + y * cell, Noise.Hash(x, y, 7), frame, cell);
				}
			}
			s.Fill(left, top, width, height, Style.Background * 0.35f);
		}
		foreach ((TitleLayer layer, int[] images) in art.Title?.Layers ?? [])
		{
			int w = layer.Image.FrameWidth * layer.Scale, h = layer.Image.FrameHeight * layer.Scale;
			int image = images[layer.Run.FrameAt(_clockMs, loop: true)];
			// A moving layer starts one copy before the screen's edge on its axis and repeats to the far edge.
			static (int First, int Last, int Step) Span(int at, float scroll, int clockMs, int size, int screen)
			{
				int offset = at + (int)MathF.Floor(scroll * clockMs / 1000f);
				return scroll == 0 ? (offset, offset, size) : ((offset % size + size) % size - size, screen, size);
			}
			(int x0, int x1, int dx) = Span(layer.X, layer.ScrollX, _clockMs, w, width);
			(int y0, int y1, int dy) = Span(layer.Y, layer.ScrollY, _clockMs, h, height);
			for (int y = y0; y <= y1; y += dy)
			{
				for (int x = x0; x <= x1; x += dx)
				{
					s.Image(image, left + x, top + y, w, h, Color.White);
				}
			}
		}
		if (clip)
		{
			s.Unclip();
		}
	}

	private void DrawTitle(IDrawSurface s, IDrawSurface t, Art art)
	{
		var options = TitleOptions();
		bool start = TitleStart;
		(int Index, int Ms)? intro = _introPlaying ? IntroAt() : null;
		_probeSelected = start || intro is not null || options.Count == 0 ? "-" : options[Math.Clamp(_cursor, 0, options.Count - 1)].Label;
		List<string> eraseRows = _erasing ? EraseRows(ErasableSaves()) : [];
		if (_erasing)
		{
			_probeSelected = eraseRows[Math.Clamp(_eraseCursor, 0, eraseRows.Count - 1)];
		}
		int walk = 1 + _clockMs / 260 % 2;
		// At a reference height the title art's logo, traveler and creature draw at a whole multiple of their pixels; else
		// the logo at its size and the two figures in today's 64-pixel squares.
		int multiple = art.Title?.Multiple ?? 0;
		(int W, int H) Natural(Figure? figure) => multiple > 0 && figure is not null ? (art.SizeOf(figure.Images[0]).W * multiple, art.SizeOf(figure.Images[0]).H * multiple) : (64, 64);
		(int heroW, int heroH) = Natural(art.Title?.Traveler);
		(int creatureW, int creatureH) = Natural(art.Title?.Creature);
		(int logoW, int logoH) = art.Title?.Logo is int logo ? art.SizeOf(logo) : (0, 0);
		logoW *= Math.Max(1, multiple);
		logoH *= Math.Max(1, multiple);
		_probeTitleSizes = $"logo {logoW}x{logoH} traveler {heroW}x{heroH} creature {creatureW}x{creatureH} scale {multiple}";
		Ui.Draw("title", s, t, TitleSaveFields(UiData())
			.Set("scene", (UiSlot)((x, y, w, h) => DrawTitleScene(t, art, x, y, w, h)))
			.Set("title", _s.GameInfo().Title)
			.Set("subtitle", T("ui.title.subtitle"))
			.Set("hero_frame", art.Title?.Traveler is { } traveler ? traveler.Images[traveler.Idle.FrameAt(_clockMs, loop: true)]
				: art.ActorFrame(Art.Hero, Direction.East, walk == 1 ? 1 : 0))
			.Set("creature_frame", art.Title?.Creature is { } creature ? creature.Images[creature.Idle.FrameAt(_clockMs, loop: true)]
				: art.Creature(Noise.Hash("title"), _clockMs / 400 % 2))
			.Set("logo", art.Title?.Logo ?? -1)
			.Set("logo_w", logoW)
			.Set("logo_h", logoH)
			.Set("hero_w", heroW)
			.Set("hero_h", heroH)
			.Set("creature_w", creatureW)
			.Set("creature_h", creatureH)
			.Set("art_scale", multiple)
			.Set("game_over", _s.WorldInfo().GameOver)
			.Set("options", options.Select(o => o.Label).ToList())
			.Set("option_ids", options.Select(o => o.Id).ToList())
			.Set("start", start)
			.Set("intro", _introPlaying && intro is not null)
			.Set("intro_step", intro is { } atIntro ? Layout.Screen("title").Intro![atIntro.Index].Name : "")
			.Set("intro_index", intro?.Index ?? -1)
			.Set("intro_ms", intro?.Ms ?? 0)
			.Set("intro_step_ms", intro is { } stepIntro ? Layout.Screen("title").Intro![stepIntro.Index].Ms : 0)
			.Set("start_hint", T("ui.title.press_start"))
			.Set("cursor", _cursor)
			.Set("erasing", _erasing)
			.Set("erase_rows", eraseRows)
			.Set("erase_cursor", _eraseCursor)
			.Set("version", LibraryVersion)
			.Set("toasts", (UiSlot)((_, _, _, _) => DrawToasts(t, 16, t.Height - 40, right: true)))
			.Set("hint", TitleHint()));
	}

	// The keys to choose and confirm, then the Extras key and what it opens, while it has a binding.
	private string TitleHint()
	{
		string hint = T("ui.title.hint", Hint(GameAction.Up), Hint(GameAction.Down), Hint(GameAction.Confirm));
		return _bindings.KeysOf(GameAction.Extras).Count + _bindings.ButtonsOf(GameAction.Extras).Count == 0 ? hint
			: hint + "   " + T("ui.title.hint_extras", Hint(GameAction.Extras));
	}

	// F15: every track the data lists, once the story has been finished. Confirm plays one; back returns to the title
	// and its own music.
	private void UpdateSoundTest(ActionInput input)
	{
		IReadOnlyList<string> tracks = _s.AudioIds();
		_list.Move(input, tracks.Count);
		if (input.Back)
		{
			_soundTestOverlay = false;
			_soundTestTrack = "";
		}
		else if (input.Confirm && tracks.Count > 0)
		{
			_soundTestTrack = tracks[_list.Cursor];
		}
	}

	private void DrawSoundTest(IDrawSurface s, IDrawSurface t, Art art)
	{
		Ui.Draw("sound_test", s, t, UiData()
			.Set("scene", (UiSlot)((x, y, w, h) => DrawTitleScene(t, art, x, y, w, h)))
			.Set("tracks", _s.AudioIds().Select(id => T("ui.track." + id)).ToList())
			.Set("list", _list)
			.Set("playing", _soundTestTrack.Length > 0 ? T("ui.track." + _soundTestTrack) : "")
			.Set("hint", T("ui.sound_test.hint", Hint(GameAction.Up), Hint(GameAction.Down), Hint(GameAction.Confirm), Hint(GameAction.Back))));
	}
}
