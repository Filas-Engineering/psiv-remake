using System.Globalization;

using Microsoft.Xna.Framework;
using Microsoft.Xna.Framework.Input;

using Psiv.Session;

namespace Psiv.Sample;

public enum Screen { Title, Field, Dialogue, Battle, Menu, Shop, Inn, SavePrompt, NameEntry, QuestLog, TextLog, Options, Pause, LoadGame, Travel, SoundTest, Credits, Extras, Find, Enhancements }

// The sample's screens: reads the session after each update and draws it through the surface with the
// sample's own generated pictures (Art), rectangles and text. Holds no game state of its own beyond cursors,
// the battle playback queue and what the drawing needs to animate (a clock, the field's glides, and where a
// scene has put party members, which the game leaves to the front end).
public sealed partial class SampleController
{
	private readonly GameSession _s;
	private readonly Action<string> _log;
	// Every script actor, wherever it stands, to tell one outside the party's area from a party member.
	private HashSet<string> _actorIds;
	private readonly FieldRenderer _field = new();
	private Art? _art;
	private GameData _data;
	// The asset directory the sample was started with, and what loaded from it; null without one.
	private readonly string? _assetDir;
	private Assets? _assets;
	// The art is rebuilt at the next draw, after a reload.
	private bool _rebuildArt;
	// The UI skin font the surface was last given, as file and scale; null after switching back to the system font,
	// "" while it was never switched, so a run without a skin never calls UseFont.
	private string? _font = "";
	// Milliseconds of frame time seen, for animations; advances only with the frame times Update gets.
	private int _clockMs;
	private readonly List<(string Text, int MsLeft)> _ticker = [];
	private Screen _lastScreen = (Screen)(-1);
	// A battle seen since the field was last shown (`battle_members`).
	private bool _battleSinceField;
	// The screen an overlay (options, pause, the load list) opened over, which keeps its place for the return.
	private Screen _beforeOverlay;
	private bool _questOverlay;
	private bool _logOverlay;
	private bool _pause;
	private bool _optionsOverlay;
	private bool _loadOverlay;
	private bool _soundTestOverlay;
	private int _cursor;
	private int _tab;
	private string? _pickMember;
	private string? _pickAction;
	private readonly ScrollList _list = new();
	private readonly ScrollList _sub = new();
	private readonly ConfirmPrompt _confirm = new();
	// The profile's text size as a factor, read at each draw.
	private float _scale = 1f;
	// The row under the cursor of the list that had it in the last frame, and that list's first row shown.
	private string _probeSelected = "";
	private int _probeTop;
	// The Equip page's comparison and the description shown for the highlighted row, as the last frame drew them.
	private string _probeCompare = "-";
	private string _probeDescription = "-";

	// `controlsPath` is where the bindings load from and save to; null keeps the defaults and saves nothing. Without
	// `audio` nothing plays and the calls are only recorded. `assetDir` is the asset directory, whose files replace the
	// generated pictures and sounds they name; problems in it are logged and the generated ones stand in. `dev` turns the
	// developer tools on; they reload and preview from `dataDir`. `battleLayout` overrides the presentation table's.
	public SampleController(GameSession session, GameData data, Action<string>? log = null, string? controlsPath = null, IAudioOut? audio = null, string? assetDir = null,
		bool dev = false, string? dataDir = null, BattleLayout? battleLayout = null)
	{
		_layoutOverride = battleLayout;
		_s = session;
		_dev = dev;
		_dataDir = dataDir;
		_data = data;
		_log = log ?? (_ => { });
		_audio = audio ?? new RecordingAudio();
		_actorIds = [.. session.ActorIds()];
		LogDataProblems();
		ControlsPath = controlsPath;
		_bindings = Bindings.Load(controlsPath, _log);
		_field.Flag = session.Flag;
		_field.MapOf = area => _data.Maps.GetValueOrDefault(area);
		// An actor named after an encounter is that encounter's field enemy, unless the asset directory gives it a sheet.
		_field.CreatureLook = id => _data.Encounters.Contains(id) && _art?.FromFile("character:" + id) != true;
		_field.EnemyEncounter = enemy => _data.EnemyEncounters.GetValueOrDefault(enemy);
		_field.WanderPercent = id => _data.WanderPercent.TryGetValue(id, out int percent) ? percent : null;
		_field.CellPixels = session.GameInfo().CellPixels;
		_field.ActorHome = id => _data.ActorAt.TryGetValue(id, out (int X, int Y) home) ? home : null;
		_assetDir = assetDir;
		if (assetDir is not null)
		{
			_assets = Assets.Load(assetDir, data);
			LogAssetProblems();
			_audio.UseAssets(_assets.Manifest);
		}
	}

	public string? AssetDirectory => _assetDir;

	private BattlePresentation PresentationTable => _assets?.Battle ?? (_defaultPresentation ??= BattlePresentation.Defaults());
	private BattlePresentation? _defaultPresentation;

	private void LogDataProblems()
	{
		foreach (string problem in _data.Problems)
		{
			_log("data problem: " + problem);
		}
	}

	private void LogAssetProblems()
	{
		foreach (AssetProblem problem in _assets!.Problems)
		{
			_log("assets: " + problem);
		}
	}

	// The manifest and every file again, keeping the session and the screens where they are: pictures from the next
	// draw, sounds from the next time each plays, the battle presentation table from the next round.
	public void ReloadAssets()
	{
		if (_assetDir is null)
		{
			_log("assets: no asset directory to reload");
			return;
		}
		Assets before = _assets!;
		_assets = Assets.Load(_assetDir, _data);
		List<string> changed = [.. _assets.ChangedSince(before)];
		_log($"assets: reloaded, {(changed.Count == 0 ? "nothing changed" : "changed: " + string.Join(", ", changed))}");
		LogAssetProblems();
		_audio.UseAssets(_assets.Manifest);
		_rebuildArt = true;
	}

	// Whether the picture or sound for a key (see Art.FromFile; sounds are `audio:KIND:ID`) came from a file.
	public bool AssetFromFile(string key)
	{
		if (key.StartsWith("audio:", StringComparison.Ordinal) && key.Split(':') is [_, string kind, string id])
		{
			return _assets?.Manifest.Audio.Any(a => a.Kind.ToString().Equals(kind, StringComparison.OrdinalIgnoreCase) && a.Id == id) == true;
		}
		return _art?.FromFile(key) == true;
	}

	public bool QuitRequested { get; private set; }

	// The people drawn in the last field frame (script actors and party members), for headless expectations.
	public IReadOnlyDictionary<string, DrawnPerson> DrawnActors => _field.DrawnActors;

	// The notices on screen (or waiting to be, on a screen without them), oldest first.
	public IEnumerable<string> Toasts => _ticker.Select(t => t.Text);

	public Screen Screen
	{
		get
		{
			if (_optionsOverlay)
			{
				return _enhancements ? Screen.Enhancements : Screen.Options;
			}
			if (_extrasOverlay)
			{
				return Screen.Extras;
			}
			if (_pause && (_battle.Active || _s.Mode == Mode.Field))
			{
				return Screen.Pause;
			}
			if (_battle.Active)
			{
				return Screen.Battle;
			}
			if (FindShown)
			{
				return Screen.Find;
			}
			return _s.Mode switch
			{
				Mode.Title when _loadOverlay => Screen.LoadGame,
				Mode.Title when _soundTestOverlay => Screen.SoundTest,
				Mode.Title => Screen.Title,
				Mode.Field when _questOverlay => Screen.QuestLog,
				Mode.Field when _logOverlay => Screen.TextLog,
				Mode.Field when _innAfter is not null => Screen.Inn,
				Mode.Field when _travelPhase == "arrive" => Screen.Travel,
				Mode.Field => Screen.Field,
				Mode.Event => Screen.Dialogue,
				Mode.Battle => Screen.Battle,
				Mode.Shop => Screen.Shop,
				Mode.Menu => _s.MenuKind switch
				{
					MenuKind.Inn => Screen.Inn,
					MenuKind.SavePrompt => Screen.SavePrompt,
					MenuKind.NameEntry => Screen.NameEntry,
					MenuKind.Port => Screen.Travel,
					MenuKind.Credits => Screen.Credits,
					MenuKind.Field when _travelPick is not null => Screen.Travel,
					_ => Screen.Menu,
				},
				_ => Screen.Title,
			};
		}
	}

	private static bool IsOverlay(Screen screen) => screen is Screen.Options or Screen.Enhancements or Screen.Pause or Screen.LoadGame or Screen.SoundTest or Screen.Extras;

	private int Px(int value) => (int)MathF.Round(value * _scale);

	// The field layout's `quiet_notices`: notice keys, split by spaces, that are logged and never shown.
	private bool QuietNotice(string key) =>
		Ui.ParamText("field", "quiet_notices", UiData(), "").Split(' ', StringSplitOptions.RemoveEmptyEntries).Contains(key);

	private void Say(string text)
	{
		text = Shown(text);
		_ticker.Add((text, Timing("toast_ms")));
		if (_ticker.Count > 6)
		{
			_ticker.RemoveAt(0);
		}
		_log("notice: " + text);
	}

	private void Report(PsivResult result)
	{
		if (result.Error is { } error)
		{
			Say(error.Text);
			_refused = true;
		}
	}

	private void TakeNotices()
	{
		List<string> shown = [];
		foreach (Notice n in _s.DrainNotices())
		{
			if (_battle.Active)
			{
				AddBattleNotice(n);
			}
			else if (Screen == Screen.Find && n.Kind != NoticeKind.Action)
			{
				_findNotices.Add(n);
				_log("notice: " + n.Text);
			}
			else if (n.Kind == NoticeKind.Action)
			{
				// Every script action plays on screen (on a sprite, as a fade or as a label), so it stays out of the
				// toasts and only reaches the log.
				_log("notice: (" + n.Text + ")");
				if (n.Text == "picture clear")
				{
					// A script's `picture clear` empties the one stack: the dialogue tags' pictures go with the script's.
					_picture = "";
					_pictureStack.Clear();
				}
			}
			else if (_travelUseQuiet && n.Key is "game.used" or "game.used_ability")
			{
				_travelUseQuiet = false;
				_log("notice: " + n.Text);
			}
			else if (_saveCapture && n.Key == "game.saved")
			{
				ShowSaved(n);
			}
			else if (Screen == Screen.Shop && ShopResultShown)
			{
				_shopResult = Shown(n.Text);
				_log("notice: " + _shopResult);
			}
			else if (Screen == Screen.Menu && MenuPage == "items" && ItemResultShown)
			{
				_itemResult = Shown(n.Text);
				_log("notice: " + _itemResult);
			}
			else if ((n.Key == "game.arrive" && Ui.Param("field", "arrive_toast", UiData(), 1) == 0) || QuietNotice(n.Key))
			{
				// The field layout's `arrive_toast` 0 and `quiet_notices`: the notice is logged as ever but not shown.
				_log("notice: " + n.Text);
			}
			else
			{
				Say(n.Text);
				if (ChestNotice(n.Key))
				{
					shown.Add(Shown(n.Text));
				}
				if (NoticeCue(n) is { } cue)
				{
					_audio.PlayCue(cue);
				}
			}
		}
		StartNoticeHold(shown);
		IReadOnlyList<PresentationAction> actions = _s.PollActions();
		if (_heldAudio.Count > 0 && !MapHoldWaits)
		{
			actions = [.. _heldAudio, .. actions];
			_heldAudio.Clear();
		}
		if (actions.Count > 0)
		{
			FieldView? view = _s.Field();
			List<string> lineup = Lineup();
			bool leading = true;
			foreach (PresentationAction a in actions)
			{
				leading &= a.Type == ActionType.Sound;
				if (HoldsForNotices(a, leading))
				{
					continue;
				}
				if (HoldsAudio(a))
				{
					_heldAudio.Add(a);
					continue;
				}
				Present(a, view, lineup);
			}
		}
		// The field layout's `battle_members` "line": back from a battle, the members a scene placed are in the line again.
		if (_s.Mode == Mode.Battle)
		{
			_battleSinceField = true;
		}
		else if (_battleSinceField && _s.Mode is Mode.Field or Mode.Event)
		{
			_battleSinceField = false;
			if (Ui.ParamText("field", "battle_members", UiData(), "keep") == "line")
			{
				_field.LineUpMembers();
			}
		}
		// Outside an event nothing is scripted: party members walk back into line, poses stop, panels and the scene's
		// camera go, and the area's music comes back.
		if (_s.Mode == Mode.Field)
		{
			_field.EndScene(Lineup(), _s.BackgroundEvents().Count > 0);
		}
		else if (_s.Mode == Mode.Title)
		{
			_field.ClearScene();
		}
		if (_s.Mode is Mode.Field or Mode.Title)
		{
			_panels.Clear();
			_picture = "";
			_pictureStack.Clear();
			_camera = null;
			_cameraMove = null;
			_shake = null;
			if (_s.Mode == Mode.Field && !string.IsNullOrEmpty(_scriptMusic) && SceneMusicKeeps)
			{
				_sceneMusicKept = true;
			}
			else
			{
				_scriptMusic = null;
				_sceneMusicKept = false;
			}
			_scriptAmbient = null;
		}
	}

	// The party's area's tiles, for the pictures menus show of its objects.
	private Art.TileSet AreaTiles(Art art) => _s.FieldInfo() is { } f ? art.Tiles(f.AreaKind, f.AreaId) : art.Tiles(Theme.Field);

	private List<string> Lineup() => _s.Party().Where(m => m.InLineup).Select(m => m.Id).ToList();

	private void ResetUi()
	{
		_cursor = 0;
		_tab = _menuTabNext;
		_menuTabNext = 0;
		_menuOnly = _menuOnlyNext;
		_menuOnlyNext = null;
		_menuPageOpen = _menuPageNext;
		_menuPageNext = false;
		// The inn's and the travel's steps after the session has closed them stay while their screen does.
		if (Screen != Screen.Inn)
		{
			_innAfter = null;
		}
		if (Screen != Screen.Travel)
		{
			_travelPhase = "";
		}
		_innStep = InnFlow[0];
		_shopStep = ShopFlow[0];
		// A shop opened again starts its first step's holds afresh.
		_shopStepMs = 0;
		_shopModeFirst = false;
		ResetMenuChild();
		_pickMember = null;
		_pickAction = null;
		_list.Reset();
		_sub.Reset();
		_confirm.Close();
		_pause = _optionsOverlay = _loadOverlay = _soundTestOverlay = _erasing = _extrasOverlay = false;
		_soundTestTrack = "";
		_clearRecord = null;
		_titleStarted = false;
		_titleEntered = false;
		_introPlaying = false;
		ResetMenuPages();
		_nameEntry.Reset();
	}

	public float RumbleLevel { get; private set; }

	// Drops the walk and the menus the save text does not carry, after a rejoin loads that text.
	public void CatchUp()
	{
		EndWalk();
		ResetUi();
	}

	private ActionInput? _link1;
	private ActionInput? _link2;

	// While linked, the actions each player already resolved. Null in a game played alone.
	public void SetLinkActions(ActionInput? player1, ActionInput? player2)
	{
		_link1 = player1;
		_link2 = player2;
	}

	// Repeats list keys, then records the actions this machine's bindings resolve and the keys that went down.
	public LinkFrame EncodeLink(InputState raw, int dtMs, int state)
	{
		if (Timing("list_repeat_delay_ms") is > 0 and int delay && Screen is not (Screen.Field or Screen.Dialogue))
		{
			GameAction[] directions = [GameAction.Up, GameAction.Down, GameAction.Left, GameAction.Right];
			raw.Repeat(dtMs, delay, Timing("list_repeat_ms"), k => directions.Any(a => _bindings.KeysOf(a).Contains(k)), b => directions.Any(a => _bindings.ButtonsOf(a).Contains(b)));
		}
		var view = new ActionInput(raw, _bindings);
		int down = 0, pressed = 0;
		foreach (GameAction action in Enum.GetValues<GameAction>())
		{
			int bit = 1 << (int)action;
			if (view.Down(action))
			{
				down |= bit;
			}
			if (view.Pressed(action))
			{
				pressed |= bit;
			}
		}
		(int x, int y) = raw.Click is { } click ? (click.X, click.Y) : (-1, -1);
		return new LinkFrame(down, pressed, x, y, [.. raw.PressedKeys.Select(k => (int)k)], [.. raw.PressedButtons.Select(b => (int)b)], state);
	}

	public static ActionInput DecodeLink(LinkFrame frame)
	{
		var raw = new InputState();
		(int X, int Y)? click = frame.ClickX < 0 ? null : (frame.ClickX, frame.ClickY);
		raw.Set(frame.Keys.Select(k => (Keys)k), frame.Buttons.Select(b => (Buttons)b), click: click);
		return new ActionInput(frame.Down, frame.Pressed, click, raw);
	}

	public void Update(int dtMs, InputState raw)
	{
		// Sets the layout's fill frame from the window before anything reads W and H.
		_ = LogicalSize;
		if (RumbleLevel > 0)
		{
			RumbleLevel = Math.Max(0, RumbleLevel - dtMs / 160f);
		}
		// F5 reloads the asset directory, like F11 a key of the window's own outside the bindings.
		if (raw.Pressed(Microsoft.Xna.Framework.Input.Keys.F5))
		{
			ReloadAssets();
		}
		if (_dev && !DevUpdate(ref dtMs, raw))
		{
			return;
		}
		ActionInput shared = _link1 is { } one && _link2 is { } two ? ActionInput.Combine(one, two) : new ActionInput(raw, _bindings);
		var input = CommandInput(shared);
		_usingGamepad = raw.UsingGamepad;
		_clockMs += dtMs;
		AdvanceAnimations(dtMs);
		for (int i = _ticker.Count - 1; i >= 0 && !NoticeHoldWaits; i--)
		{
			_ticker[i] = (_ticker[i].Text, _ticker[i].MsLeft - dtMs);
			if (_ticker[i].MsLeft <= 0)
			{
				_ticker.RemoveAt(i);
			}
		}
		if (_battle.Active && _stage is null && _s.Mode == Mode.Title && _s.BattleInfo() is null)
		{
			// Quitting to the title drops the battle (after a game over the ended battle stays up until confirmed).
			_battle.Active = false;
		}
		if (_s.Mode == Mode.Battle && !_battle.Active)
		{
			_autoPlaying = "";
			_autoChosen = false;
			StartBattle();
		}
		Screen screen = Screen;
		if (_link1 is null && Timing("list_repeat_delay_ms") is > 0 and int delay && screen is not (Screen.Field or Screen.Dialogue))
		{
			GameAction[] directions = [GameAction.Up, GameAction.Down, GameAction.Left, GameAction.Right];
			raw.Repeat(dtMs, delay, Timing("list_repeat_ms"), k => directions.Any(a => _bindings.KeysOf(a).Contains(k)), b => directions.Any(a => _bindings.ButtonsOf(a).Contains(b)));
		}
		if (screen != _lastScreen)
		{
			_log($"screen: {screen}");
			if (IsOverlay(screen))
			{
				if (!IsOverlay(_lastScreen))
				{
					_beforeOverlay = _lastScreen;
				}
			}
			else if ((!IsOverlay(_lastScreen) || screen != _beforeOverlay) && !KeepsMenuPage(_lastScreen, screen))
			{
				ResetUi();
			}
			_lastScreen = screen;
		}
		ShowTravelRefusal();
		BattlePhase phaseBefore = _battle.Phase;
		_flowStepBefore = screen switch { Screen.Shop => _shopStep, Screen.Inn => _innStep, _ => "" };
		if (Capturing is { } capturing)
		{
			Capture(capturing, raw);
		}
		else if (_confirm.Question is not null)
		{
			_confirm.Update(input);
		}
		else if (_noticeHold.Count > 0)
		{
			// The event waits for the chest's notices to be confirmed (`chest_events`).
			if (input.Confirm || input.Back || _s.Mode != Mode.Event)
			{
				ReleaseNoticeHold();
			}
		}
		else if (MapHoldWaits)
		{
			// The event waits for the hold and its fade-in.
		}
		else if (!(UpdateOutro(dtMs) && screen is Screen.Field or Screen.Battle))
		{
			UpdateScreen(screen, dtMs, input);
		}
		TakeNotices();
		UpdateMapHold(dtMs);
		UpdateFx();
		UpdateAudio(dtMs, screen, Screen, phaseBefore, input);
	}

	// In a linked battle the first living member takes player 1's commands and every later member takes player 2's.
	// Playback and the result still take either player's keys. Alone, the shared input is used.
	private ActionInput CommandInput(ActionInput shared)
	{
		if (_link1 is null || _link2 is null || Screen != Screen.Battle || _stage is not null)
		{
			return shared;
		}
		if (_battle.Phase is BattlePhase.Playback or BattlePhase.Ended)
		{
			return shared;
		}
		return _battle.Phase == BattlePhase.Top || _battle.Actor <= 0 ? _link1.Value : _link2.Value;
	}

	private void UpdateScreen(Screen screen, int dtMs, ActionInput input)
	{
		if (screen != Screen.Field)
		{
			QueueClickWalk(input);
		}
		if (screen != Screen.Field && !(_clickWalkHeld && _s.EventWalksOn))
		{
			_clickWalk = null;
			_clickWalkHeld = false;
			_clickWalkQueued = false;
		}
		if (_s.Mode != Mode.Event)
		{
			_narration.Clear();
		}
		switch (screen)
		{
		case Screen.Title: UpdateTitle(dtMs, input); break;
		case Screen.Field: UpdateField(dtMs, input); break;
		case Screen.Dialogue: UpdateDialogue(dtMs, input); break;
		case Screen.Battle when _stage is not null: UpdateStagePreview(dtMs, input); break;
		case Screen.Battle: UpdateBattle(dtMs, input); NoteFirstMenu(); break;
		case Screen.Menu: UpdateMenu(dtMs, input); break;
		case Screen.Shop: UpdateShop(dtMs, input); break;
		case Screen.Inn: UpdateInn(input); break;
		case Screen.Find: UpdateFind(input); break;
		case Screen.SavePrompt: UpdateSavePrompt(input); break;
		case Screen.NameEntry: UpdateNameEntry(input); break;
		case Screen.Options or Screen.Enhancements: UpdateOptions(input); break;
		case Screen.Extras: UpdateExtras(input); break;
		case Screen.Pause: UpdatePause(input); break;
		case Screen.LoadGame: UpdateLoadGame(input); break;
		case Screen.SoundTest: UpdateSoundTest(input); break;
		case Screen.Travel: UpdateTravel(dtMs, input); break;
		case Screen.Credits: UpdateCredits(dtMs, input); break;
		case Screen.QuestLog:
		case Screen.TextLog:
			if (input.Back || input.Confirm || input.Pressed(GameAction.QuestLog) || input.Pressed(GameAction.TextLog))
			{
				_questOverlay = _logOverlay = false;
			}
			else if (screen == Screen.TextLog)
			{
				ScrollTextLog(input);
			}
			else
			{
				_list.MoveView(input, QuestRows().Count);
			}
			break;
		}
	}

	private int Move(ActionInput input, int count)
	{
		if (count == 0)
		{
			return 0;
		}
		if (input.Pressed(GameAction.Up))
		{
			_cursor = (_cursor + count - 1) % count;
		}
		if (input.Pressed(GameAction.Down))
		{
			_cursor = (_cursor + 1) % count;
		}
		return _cursor = Math.Clamp(_cursor, 0, count - 1);
	}

	// The field menu, shop, logs, save prompt and name entry share this: the field dimmed behind a window, as much as the
	// screen's `backdrop_dim` param says.
	private void DrawBackdrop(IDrawSurface s, Art art, string screen)
	{
		if (DrawField(s is ScaledSurface scaled ? scaled.Inner : s, art))
		{
			float dim = Math.Clamp((float)Ui.ParamNumber(screen, UiFields.BackdropDim, UiData(), 0.55), 0f, 1f);
			_probeBackdropDim = dim.ToString("0.###", CultureInfo.InvariantCulture);
			if (dim > 0f)
			{
				s.Fill(0, 0, s.Width, s.Height, Color.Black * dim);
			}
		}
	}

	// A screen over this one draws the notices through its own `toasts` slot, so the screen under it leaves them out.
	private bool _toastsAbove;

	// Draws the screen under an overlay: when the overlay's layout has a `toasts` slot, the notices are its alone.
	private void DrawUnder(string overlay, Action draw)
	{
		bool was = _toastsAbove;
		_toastsAbove |= Layout.Screen(overlay).HasSlot("toasts");
		draw();
		_toastsAbove = was;
	}

	// The opacity of the last frame's backdrop dimming, `-` when no backdrop slot drew the field.
	private string _probeBackdropDim = "-";

	// The newest notices as small boxes stacked up from `bottom`, newest lowest, fading as they expire; with `right`,
	// `x` is the margin from the right edge, so they stay clear of a menu's lists.
	private void DrawToasts(IDrawSurface s, int x, int bottom, int most = 4, bool right = false)
	{
		if (_toastsAbove)
		{
			return;
		}
		s = s is ScaledSurface scaled ? scaled.Inner : s;
		UiStyles st = Layout.Styles;
		int h = st.Param("toast_h");
		int y = bottom;
		foreach ((string shown, float alpha, int boxW) in ToastRows(s, x, most))
		{
			y -= h + st.Param("toast_gap");
			int bx = right ? s.Width - x - boxW : x;
			Style.Box(s, bx, y, boxW, h, alpha * 0.95f);
			s.Text(shown, bx + st.Param("toast_pad"), y + st.Param("toast_text_y"), Style.Text * alpha, ToastTextSize());
			_toastBoxes.Add(new Rectangle(bx, y, boxW, h));
		}
	}

	// The notices of a screen whose layout puts them in the slot (x, y, w, h) of its own frame, right-aligned to its right edge.
	// Free windows span the whole frame, so in a larger one the slot moves with the layout's design area: to the middle of
	// the frame's width and the foot of its height.
	private void DrawSlotToasts(IDrawSurface s, int x, int y, int w, int h)
	{
		IDrawSurface frame = s is ScaledSurface scaled ? scaled.Inner : s;
		UiStyles st = Layout.Styles;
		int shiftX = Math.Max(0, (frame.Width - st.Width) / 2), shiftY = Math.Max(0, frame.Height - st.Height);
		DrawToasts(frame, frame.Width - (x + shiftX + w), y + h + shiftY, right: true);
	}

	// The styles' `small` text size: the notices' text on every screen, as the field's layout draws it.
	private int ToastTextSize() =>
		Layout.Styles.TextStyles.TryGetValue("small", out UiTextStyle? ts) && ts.Size is not null ? ts.Size.Int(new StylesScope(Layout.Styles)) : Style.Small;

	// Names a styles-only expression reads: the sizes and the logical frame.
	private sealed class StylesScope(UiStyles st) : IUiScope
	{
		public bool TryGet(string name, out UiValue value)
		{
			bool found = name is "W" or "H" || name.StartsWith("size_", StringComparison.Ordinal) && st.Sizes.ContainsKey(name[5..]);
			value = !found ? UiValue.Zero : name is "W" or "H" ? new UiValue((long)(name == "W" ? st.FrameWidth : st.FrameHeight)) : new UiValue((long)st.Sizes[name[5..]]);
			return found;
		}

		public int TextScaled(int value) => value;

		public int Measure(string text, int size) => 0;

		public int MeasureUnscaled(string text, int size) => 0;
	}

	// The newest notices first, each cut to the width between margins of `x`, with its opacity and its box's width.
	private IEnumerable<(string Shown, float Alpha, int BoxW)> ToastRows(IDrawSurface s, int x, int most = 4)
	{
		for (int i = _ticker.Count - 1; i >= Math.Max(0, _ticker.Count - most); i--)
		{
			(string text, int msLeft) = _ticker[i];
			float alpha = Math.Clamp(msLeft / (float)Math.Max(1, Timing("toast_fade_ms")), 0f, 1f);
			int pad = 2 * Layout.Styles.Param("toast_pad");
			string shown = Style.Fit(s, text, s.Width - 2 * x - pad, ToastTextSize());
			yield return (shown, alpha, s.Measure(shown, ToastTextSize()) + pad);
		}
	}

	private string? DescriptionOf(InventoryEntry entry) => Description(entry.IsEquipment ? DescriptionKind.Equipment : DescriptionKind.Item, entry.Id);

	private string? Description(DescriptionKind kind, string id) => _s.Description(kind, id) is { } text ? Shown(text) : null;

	// Text rows in a box, scrolling when they do not fit; the list with the cursor is the one headless runs probe.
	private void DrawItems(IDrawSurface s, ScrollList list, int x, int y, int w, int h, IReadOnlyList<string> items, bool active = true,
		IReadOnlyList<bool>? enabled = null, int size = Style.Body)
	{
		int rowH = Px(size + 10);
		list.Draw(s, x, y, w, h, rowH, items.Count,
			(i, ry, on) => Style.ListRow(s, Style.Fit(s, items[i], w - 40, size), x, ry, w - 14, on, enabled is null || enabled[i], size, Px(size + 8)), active);
		if (active)
		{
			_probeSelected = items.Count > 0 ? items[list.Cursor] : "";
			_probeTop = list.Top;
		}
	}

	public void Draw(IDrawSurface s)
	{
		if (_dev && _preview is { } preview)
		{
			preview.Controller.Draw(s);
			DrawDev(s, preview.Controller._art!);
			return;
		}
		if (_art is null || _rebuildArt)
		{
			if (_rebuildArt)
			{
				s.ClearImages();
				// Unknown, so the font is set again even when the reloaded skin names none.
				_font = "?";
				// The glyphs' images are gone with the rest.
				if (_bitmapFont is not null)
				{
					s.UseBitmapFont(null);
					_bitmapFont = null;
				}
			}
			_rebuildArt = false;
			_animImages.Clear();
			_art = new Art(s, _assets?.Manifest);
			Style.Skin = _art.Skin;
		}
		Art art = _art;
		// The text language's font from the UI skin, switched only when it changes.
		FontEntry? font = _assets?.Manifest.Ui is { Enabled: true } ui ? ui.Fonts.GetValueOrDefault(_s.Profile().TextLanguage) : null;
		string? fontKey = font is null ? null : _assets!.Manifest.Full(font.File) + "@" + font.Scale.ToString(CultureInfo.InvariantCulture);
		if (fontKey != _font && !(fontKey is null && _font == ""))
		{
			s.UseFont(font is null ? null : _assets!.Manifest.Full(font.File), font?.Scale ?? 1f);
			_font = fontKey;
		}
		_scale = _s.Profile().TextSizePercent / 100f;
		_measure = s;
		IDrawSurface t = _scale == 1f ? s : new ScaledSurface(s, _scale);
		UseTextRole(s, TextRole.Menu);
		_probeSelected = "";
		_probeTop = 0;
		_probeCompare = "-";
		_probeDescription = "-";
		_dialogueAt = "-";
		_probeWrapped = "-";
		_probeBackdropDim = "-";
		_probeKeeper = "-";
		_overlayDrawn.Clear();
		BeginUiFrame(s);
		s.Fill(0, 0, s.Width, s.Height, Style.Background);
		if (_flashNotice)
		{
			// The photosensitivity notice comes before the title and anything that moves.
			s.Fill(0, 0, s.Width, s.Height, Color.Black);
			DrawConfirm(s, t);
			return;
		}
		// A mosaic transition draws the scene's pictures in blocks.
		IDrawSurface unblocked = s;
		if (MosaicBlock() is > 1 and int block)
		{
			s = new MosaicSurface(s, block);
		}
		switch (Screen)
		{
		case Screen.Title: DrawTitle(s, t, art); break;
		case Screen.Field: DrawFieldScreen(s, t, art); break;
		case Screen.Dialogue when MapHoldWaits:
			DrawField(s, art);
			break;
		case Screen.Dialogue when NoticeHoldWaits:
			DrawFieldScreen(s, t, art);
			break;
		case Screen.Dialogue: DrawDialogue(s, t, art); break;
		case Screen.Battle when _timeline.Current is { Kind: StepKind.Transition, Run: { } intro } && TransitionPhase(intro, _timeline.Elapsed).Phase != "reveal" && _battle.Phase == BattlePhase.Playback:
			DrawField(s, art);
			break;
		case Screen.Battle: DrawBattle(s, art); break;
		case Screen.Menu: DrawMenu(s, t, art); break;
		case Screen.Shop: DrawShop(s, t, art); break;
		case Screen.Inn: DrawInn(s, t, art); break;
		case Screen.Find: DrawFind(s, t, art); break;
		case Screen.SavePrompt: DrawSavePrompt(s, t, art); break;
		case Screen.NameEntry: DrawNameEntry(s, t, art); break;
		case Screen.Options or Screen.Enhancements: DrawOptions(s, t, art); break;
		case Screen.Extras: DrawExtras(s, t, art); break;
		case Screen.Pause: DrawPause(s, t, art); break;
		case Screen.LoadGame: DrawLoadGame(s, t, art); break;
		case Screen.SoundTest: DrawSoundTest(s, t, art); break;
		case Screen.Travel: DrawTravel(s, t, art); break;
		case Screen.Credits: DrawCredits(s, t); break;
		case Screen.QuestLog:
			Ui.Draw("quest_log", s, t, UiData()
				.Set("backdrop", (UiSlot)((_, _, _, _) => DrawBackdrop(t, art, "quest_log")))
				.Set("quests", (UiSlot)((x, y, w, h) => DrawQuestLog(s, t, x, y, w, h))));
			break;
		case Screen.TextLog:
			Ui.Draw("text_log", s, t, UiData()
				.Set("backdrop", (UiSlot)((_, _, _, _) =>
				{
					DrawBackdrop(t, art, "text_log");
					DrawDarkness(s, "text_log");
				}))
				.Set("log", (UiSlot)((x, y, w, h) => DrawTextLog(s, t, x, y, w, h))));
			break;
		}
		s = unblocked;
		if (Screen == Screen.Battle && _battle.Phase == BattlePhase.Playback && _timeline.Current is { Kind: StepKind.Transition, Run: { } coverIn })
		{
			DrawTransition(s, coverIn, _timeline.Elapsed);
		}
		if (_outro is { } coverOut)
		{
			DrawTransition(s, coverOut, (long)_outroMs * coverOut.RateMilli);
		}
		DrawMapHold(s);
		DrawFx(s);
		DrawConfirm(s, t);
		DrawAnimations(s);
		// The styles' `dev_draw` 0 keeps every developer drawing off; `dev_scale` draws it at that percent of its sizes.
		_probeDevDraw = "off";
		if (_dev && Layout.Styles.Param("dev_draw") != 0)
		{
			int devScale = Layout.Styles.Param("dev_scale");
			_probeDevDraw = $"{devScale}%";
			if (devScale != 100)
			{
				// At a fraction of their size the tools take the layout set's menu font, which a small set draws legibly.
				UseTextRole(s, TextRole.Menu);
			}
			DrawDev(devScale == 100 ? s : new ZoomSurface(s, devScale / 100f, text: _bitmapFont is null || Layout.Styles.Param("dev_scale_bitmap") != 0), art);
		}
	}

	// `expect state KEY VALUE` in headless scripts reads these: where the screens stand and what the session holds.
	// The headless surface's color at a pixel of the last frame (`#rrggbb`), for the `pixel.X.Y` probe; null in a window.
	public Func<int, int, string>? PixelAt { get; init; }
	public Func<int, int, int, Color>? ImagePixel { get; init; }

	// `cellpixel.X.Y[.DX.DY]`: the color at a field cell's center as the last frame drew the field, moved DX and DY
	// pixels, for checking what covers a person standing there.
	private string CellPixel(string at)
	{
		int[] n = [.. at.Split('.').Select(v => int.TryParse(v, NumberStyles.AllowLeadingSign, CultureInfo.InvariantCulture, out int i) ? i : int.MinValue)];
		if (n.Length is not (2 or 4) || n.Contains(int.MinValue) || PixelAt is not { } pixel)
		{
			return "-";
		}
		(int x, int y) = CellCenter(n[0], n[1]);
		return pixel(x + (n.Length == 4 ? n[2] : 0), y + (n.Length == 4 ? n[3] : 0));
	}

	// Whether the area's above picture covers everything standing on the map wherever it is opaque: each sprite's cell and
	// the half cell above it, every pixel where the above picture is opaque and no bubble or mark is drawn over it on
	// purpose, compared with what the last frame left there.
	// `N sprites, P pixels covered` and then `uncovered: WHO COUNT, ...`, or `-` without an above picture or headless.
	private string AboveCover()
	{
		if (_field.DrawnAbove is not { } above || PixelAt is not { } pixel || ImagePixel is not { } source || _art is null)
		{
			return "-";
		}
		(int w, int h) = _art.SizeOf(above.Image);
		int checkedPixels = 0;
		var uncovered = new SortedDictionary<string, int>(StringComparer.Ordinal);
		foreach ((string who, Rectangle rect) in _field.DrawnSprites)
		{
			Rectangle r = Rectangle.Intersect(Rectangle.Intersect(rect, above.Rect), new Rectangle(0, 0, LogicalSize.Width, LogicalSize.Height));
			for (int y = r.Top; y < r.Bottom; y++)
			{
				for (int x = r.Left; x < r.Right; x++)
				{
					Color c = source(above.Image, (x - above.Rect.X) * w / above.Rect.Width, (y - above.Rect.Y) * h / above.Rect.Height);
					if (c.A < 255 || _field.DrawnOverlays.Any(o => o.Contains(x, y)))
					{
						continue;
					}
					checkedPixels++;
					if (pixel(x, y) != $"#{c.R:x2}{c.G:x2}{c.B:x2}")
					{
						uncovered[who] = uncovered.GetValueOrDefault(who) + 1;
					}
				}
			}
		}
		string seen = $"{_field.DrawnSprites.Count} sprites, {checkedPixels} pixels covered";
		return uncovered.Count == 0 ? seen : seen + ", uncovered: " + string.Join(", ", uncovered.Select(u => $"{u.Key} {u.Value}"));
	}

	public string State(string key)
	{
		static string OnOff(bool on) => on ? "on" : "off";
		if (!Capabilities.IsProbe(key))
		{
			return "?";
		}
		Profile p = _s.Profile();
		Settings settings = _s.Settings();
		return key switch
		{
			"tab" => Screen == Screen.Menu ? char.ToUpperInvariant(MenuPage[0]) + MenuPage[1..]
				: Screen is Screen.Options or Screen.Enhancements && !_controlsPage && OptionsPaged ? OptionPageName(OptPage) : "-",
			"page" => Page(),
			"talk" => TalkProbe(),
			"selected" => _probeSelected,
			"top" => _probeTop.ToString(CultureInfo.InvariantCulture),
			"compare" => _probeCompare,
			"walk" => _clickWalk is { } walkGoal ? $"{walkGoal.X} {walkGoal.Y}" : "-",
			"fieldinput" or "fieldcamera" or "leaderpos" or "walkstep" or "walkbuffer" or "held" or "interactprompt" or "interacttarget" or "always_run" or "interact_prompt" => FieldState(key),
			"itemsort" => GameSession.NameOf(NameKind.ItemSort, (int)_itemSort),
			"description" => _probeDescription,
			"prompt" => _confirm.Question ?? "none",
			"buffer" => Screen == Screen.NameEntry ? _nameEntry.Buffer : _macroName.Buffer,
			"cell" => Screen == Screen.NameEntry ? _nameEntry.Cell : _macroName.Cell,
			"line" => MapHoldWaits || NoticeHoldWaits ? "-" : _s.Line()?.Text ?? "-",
			"speaker" => _s.Line() is { } spoken ? (spoken.SpeakerName.Length > 0 ? spoken.SpeakerName : "none") : "-",
			"conveyors" => $"{_field.RunningConveyors}/{_field.DrawnConveyors}",
			// The area banner's title while it shows (it follows the session's arrival announcement), `-` otherwise.
			"banner" => _field.BannerLeftMs > 0 ? _field.BannerTitle : "-",
			"playtime" => _s.WorldInfo().PlayTimeMs.ToString(CultureInfo.InvariantCulture),
			"menukind" => GameSession.NameOf(NameKind.MenuKind, (int)_s.MenuKind),
			// The credits as the last frame drew them: lines shown of the entries, and the scroll in pixels.
			"credits" => _probeCredits,
			// A visible enemy a script addresses by its reserved name, as the last frame drew it: `X Y`, `walking` or `-`.
			_ when key.StartsWith("enemy.", StringComparison.Ordinal) => _field.DrawnEnemies.GetValueOrDefault(key) ?? "-",
			// What InteractAt says of a cell (`interactat.X.Y`): the target's word, cell and facing, or `none`.
			_ when key.StartsWith("interactat.", StringComparison.Ordinal) && key.Split('.') is [_, string ix, string iy] &&
				int.TryParse(ix, CultureInfo.InvariantCulture, out int atX) && int.TryParse(iy, CultureInfo.InvariantCulture, out int atY) =>
				_s.InteractAt(atX, atY) is { } at ? $"{PromptWord(at.Kind)} at {at.X} {at.Y} facing {at.Facing.ToString().ToLowerInvariant()}" + (at.Across ? " across" : "") : "none",
			// How the field draws an actor now (`actorlook.ID`): its figure and the library's animation with its milliseconds.
			_ when key.StartsWith("actorlook.", StringComparison.Ordinal) => ActorLookProbe(key["actorlook.".Length..]),
			// The cells of the walk the field draws an actor taking (`actorroute.ID`), `-` while it stands.
			_ when key.StartsWith("actorroute.", StringComparison.Ordinal) => _field.RouteProbe(key["actorroute.".Length..]),
			"tilehooks" => $"{_field.ActiveTileHooks}/{_field.DrawnTileHooks}",
			"platforms" => _field.DrawnPlatforms,
			"exitmarks" => _field.DrawnExits,
			// Each sprite with palette tracks and its tracks' steps as the last frame set their clock, field or battle.
			"spritesteps" => _art is null || _art.SpriteSteps().ToList() is not { Count: > 0 } steps ? "-" : string.Join(" ", steps),
			// Where the last frame drew a person (`actorpos.ID`), in the data's pixels (GameInfo.CellPixels a cell), `-` when not drawn.
			_ when key.StartsWith("actorpos.", StringComparison.Ordinal) => _field.DrawnActors.TryGetValue(key["actorpos.".Length..], out DrawnPerson placed)
				? FormattableString.Invariant($"{placed.X * _field.CellPixels:0.#} {placed.Y * _field.CellPixels:0.#}") : "-",
			// How the area shows its conveyor belts and tile step hooks: generated, from the field's overlay pictures, or off.
			"fieldmarks" => _art is null || _s.FieldInfo() is not { } marked ? "-" : _art.FieldLookOf(marked.AreaId) is var ml
				? $"belts {(!ml.Conveyors ? "off" : _art.FromFile("conveyor_overlay") ? "overlay" : "generated")} pads {(!ml.TileHooks ? "off" : _art.FromFile("tile_hook_overlay") ? "overlay" : "generated")}"
				: "-",
			"bitmapfonts" => BitmapFontProbe(),
			"windows" => WindowsProbe(),
			"overlaps" when Screen != Screen.Battle => ToastOverlaps(),
			"uiframes" => FramesProbe(),
			"backdropdim" => _probeBackdropDim,
			"darkness" => _probeDarkness,
			"keeper" => _probeKeeper,
			"voice" => _probeVoice,
			"titlesizes" => _probeTitleSizes,
			_ when key.StartsWith("window.", StringComparison.Ordinal) => WindowProbe(key["window.".Length..]),
			// Where the last frame drew a named element (`uielement.NAME`, a list's row or a tab as `NAME.INDEX`): `X Y WxH`, `-` when not drawn.
			_ when key.StartsWith("uielement.", StringComparison.Ordinal) => Ui.DrawnElements.LastOrDefault(e => e.Element == key["uielement.".Length..]) is { Screen: not null } drawn
				? $"{drawn.Rect.X} {drawn.Rect.Y} {drawn.Rect.Width}x{drawn.Rect.Height}" : "-",
			_ when key.StartsWith("pixel.", StringComparison.Ordinal) => key.Split('.') is [_, string px, string py] && int.TryParse(px, CultureInfo.InvariantCulture, out int x) &&
				int.TryParse(py, CultureInfo.InvariantCulture, out int y) && PixelAt is { } pixel ? pixel(x, y) : "-",
			_ when key.StartsWith("cellpixel.", StringComparison.Ordinal) => CellPixel(key["cellpixel.".Length..]),
			"scenecamera" => SceneCameraProbe(),
			"abovecover" => AboveCover(),
			"glide" => _s.FieldInfo() is { } glide ? $"next {glide.NextTickUs} lands {glide.StepLandsInUs} run {glide.RunStepLandsInUs}" : "-",
			_ when key.StartsWith("uifield.", StringComparison.Ordinal) => FieldProbe(key["uifield.".Length..]),
			"wrapped" => _probeWrapped,
			"blinkhidden" => Ui.BlinkHidden.ToString(CultureInfo.InvariantCulture),
			"loglines" => _probeLogLines,
			"narration" or "narrationreveal" => NarrationState(key),
			// The characters of the line on screen that the dialogue's bitmap font draws in the fallback font.
			"fontmissing" or "reveal" or "tags" or "pagetext" or "dialoguepage" or "lineportrait" or "shownportrait" or "dialogueoverlaps" or "picture" or "pictures" => DialogueState(key),
			// How a person's sheet draws the facing it was last drawn in: `west: east mirrored 3 4 5`, or `generated`.
			_ when key.StartsWith("sheet.", StringComparison.Ordinal) => _art is not null && _field.DrawnActors.TryGetValue(key["sheet.".Length..], out DrawnPerson drawn)
				? _art.SheetProbe(key["sheet.".Length..], drawn.Facing) : "-",
			// The title's pictures from the asset directory, or `-`.
			"titleart" => _art?.Title is not { } title ? "-" : string.Join(" ", new[] { title.Background is null ? null : "background", title.Logo is null ? null : "logo",
				title.Layers.Count == 0 ? null : $"layers {title.Layers.Count}", title.Traveler is null ? null : "traveler", title.Creature is null ? null : "creature" }.OfType<string>()),
			"party" => string.Join(", ", _s.Party().Where(m => m.InLineup).Select(m => m.Name)),
			"macros" => string.Join(", ", _s.MacroList().Select(m => $"{m.Name}({m.Steps.Count})" + (m.Name == settings.AutoMacro ? "*" : ""))),
			"area" => _s.FieldInfo()?.AreaName ?? "-",
			"aboard" => _s.FieldInfo() is { Aboard.Length: > 0 } aboard ? aboard.Aboard : "-",
			"vehicles" => _field.DrawnVehicles.Count == 0 ? "none" : string.Join(", ", _field.DrawnVehicles.Select(v => $"{v.Key} {v.Value}")),
			"fieldpicture" => _field.DrawnPicture,
			"fieldmotion" => _field.DrawnMotion,
			// The area tileset's animated tiles: each as TILE>FRAME, the sheet frame it shows now.
			"animated" => _art is null || _s.FieldInfo() is null ? "-" : string.Join(", ", AreaTiles(_art).Animated.Select(a =>
				$"{Array.IndexOf(a.Value.Images, a.Key)}>{a.Value.Idle.FrameAt(_clockMs, loop: true)}").DefaultIfEmpty("none")),
			"fieldlook" => _art is null || _s.FieldInfo() is not { } at ? "-"
				: _art.FieldLookOf(at.AreaId) is var fl ? $"shadows {OnOff(fl.WallShadows)} foam {OnOff(fl.WaterFoam)}" : "-",
			"objects" => _field.DrawnObjects.Count == 0 ? "none" : string.Join(", ", _field.DrawnObjects.Order(StringComparer.Ordinal)),
			"destinations" => TravelProbe(),
			"panels" => _panels.Count == 0 ? "none" : string.Join(", ", _panels.Select(x => $"{x.Id} {x.Slot} {x.Camera}" + (x.Transition is null ? "" : "~"))),
			"camera" => (_camera ?? "-") + (_cameraMove is null ? "" : "~"),
			"paneltiles" => _panels.Count == 0 ? "none" : string.Join(", ", _panels.Select(x => $"{x.Id} {PanelTileSize(x)}")),
			"shake" => ShakeAmplitude().ToString(CultureInfo.InvariantCulture),
			// The notices' boxes the code drew last frame (menu, shop, Load screen...) and the size of their text.
			"toastboxes" => _toastBoxes.Count == 0 ? "none" : $"text {ToastTextSize()}: " + string.Join(", ", _toastBoxes.Select(r => $"{r.X} {r.Y} {r.Width}x{r.Height}")),
			"dialogue" => _dialogueAt,
			"maphold" => _mapHoldMs.ToString(CultureInfo.InvariantCulture),
			// The map hold's fade-out of the area left, in hundredths dimmed, -1 outside it.
			"mapfadeout" => LeftFrameFade < 0 ? "-1" : ((int)(LeftFrameFade * 100)).ToString(CultureInfo.InvariantCulture),
			// The notices on screen or waiting, oldest first.
			"toasts" => _ticker.Count == 0 ? "none" : string.Join(" | ", _ticker.Select(t => t.Text)),
			"music" => _audio.Music.Length == 0 ? "-" : _audio.Music,
			"follower" => _s.Follower() is { Length: > 0 } follower ? follower : "-",
			"ambient" => _audio.Ambient.Length == 0 ? "-" : _audio.Ambient,
			"text_speed" => LevelId(OptionSetting.TextSpeed) ?? GameSession.NameOf(NameKind.TextSpeed, (int)p.TextSpeed),
			"auto_advance" => OnOff(p.AutoAdvance),
			"macrocheck" => _probeMacroCheck,
			"auto_trouble" => GameSession.NameOf(NameKind.MacroTrouble, (int)_bindings.AutoTrouble),
			"auto_policy" => GameSession.NameOf(NameKind.MacroPolicy, (int)_bindings.AutoPolicy),
			"text_size" => p.TextSizePercent.ToString(CultureInfo.InvariantCulture),
			"battle_speed" => LevelId(OptionSetting.BattleSpeed) ?? GameSession.NameOf(NameKind.BattleSpeed, (int)p.BattleSpeed),
			"reduced_flash" => OnOff(p.ReducedFlash),
			"flashing" => Flashing.ToString().ToLowerInvariant() + (_flashNotice ? " notice" : ""),
			"logical" => $"{LogicalSize.Width}x{LogicalSize.Height}",
			"ambient_talk" => OnOff(p.AmbientTalk),
			"shipped_names" => OnOff(p.ShowShippedNames),
			"language" => p.TextLanguage,
			"volumes" => $"{p.MusicVolume} {p.AmbientVolume} {p.EffectsVolume}",
			"difficulty" => settings.Difficulty,
			"reward" => GameSession.NameOf(NameKind.RewardMultiplier, (int)settings.RewardMultiplier),
			"auto_macro" => settings.AutoMacro.Length == 0 ? "-" : settings.AutoMacro,
			// The pose the last frame drew the person in from its asset sheet, `-` for none.
			_ when key.StartsWith("sheetpose.", StringComparison.Ordinal) => _field.DrawnSheetPoses.GetValueOrDefault(key["sheetpose.".Length..]) ?? "-",
			_ when key.StartsWith("assetfile.", StringComparison.Ordinal) => _art?.FileOf(key["assetfile.".Length..]) ?? "-",
			_ when key.StartsWith("macro.", StringComparison.Ordinal) => _s.MacroList().FirstOrDefault(m => m.Name == key[6..]) is { } macro
				? string.Join(" / ", macro.Steps.Select(StepText))
				: "-",
			_ => DevState(key) is var dev && dev != "?" ? dev : BattleState(key),
		};
	}
}
