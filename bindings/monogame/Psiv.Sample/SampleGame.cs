using FontStashSharp;

using Microsoft.Xna.Framework;
using Microsoft.Xna.Framework.Graphics;
using Microsoft.Xna.Framework.Input;

using Psiv.Session;

namespace Psiv.Sample;

// The windowed front end: MonoGame owns the window, the clock, the keyboard, the mouse and the gamepad;
// SampleController does the rest. One session update per frame, driven from Update with the frame's elapsed
// milliseconds. The controller draws a frame at the layout's logical resolution (1280x720 by default), which goes into the window letterboxed (Letterbox): the window
// can be resized, and F11 toggles borderless fullscreen; clicks are mapped back to the frame's pixels.
public sealed class SampleGame : Game
{
	private readonly GraphicsDeviceManager _graphics;
	private readonly GameSession _session;
	public const string ControlsFile = "controls.json";

	private SampleController _controller;
	private readonly RecordingAudio _audio;
	private readonly InputState _input = new();
	private readonly InputState _local = new();
	// Frames of input sent before they are applied, so a round trip shorter than this does not stop the frame.
	private const int LinkDelay = 2;
	private readonly Queue<LinkFrame> _sentLocal = new();
	private int _linkFrame;
	private long _lastLinkStepMs = -1;
	private readonly StickSnap _snap = new();
	private readonly string? _fontPath;
	private readonly int _exitAfterMs;
	private readonly string? _scriptPath;
	private readonly string? _screenshot;
	private readonly string? _controlsPath;
	private readonly string? _saves;
	private ScriptPlayer? _player;
	private readonly List<string> _shots = [];
	private int _frame;
	// The last frame drawn. A script's frame is updated only once the one before it is drawn, as headless: the field
	// follows the session's moves (and reports the walks the session waits for) as it draws, and the probes read the
	// last drawn frame, so an update MonoGame runs to catch up without a draw would change both.
	private int _drawnFrame;
	private SpriteBatch? _batch;
	private MonoGameSurface? _surface;
	private FontSystem? _fonts;
	private double _carryMs;
	private double _elapsedMs;
	private bool _exiting;
	private bool _finished;
	private bool _padConnected;
	private RenderTarget2D? _target;
	private RenderTarget2D? _lastFrame;
	private bool _mouseWasDown;
	private bool _fullscreenKeyWasDown;
	// The window mode last applied from the Options row's setting, so a saved choice takes hold once and F11 or `--fullscreen` are not undone.
	private bool _appliedFullscreen;
	private Letterbox _box = Letterbox.Fit(Letterbox.BaseWidth, Letterbox.BaseHeight);
	private readonly GameData _data;
	private readonly string? _assets;
	private readonly bool _dev;
	private readonly string? _dataDir;
	private readonly BattleLayout? _battleLayout;
	private readonly FileSystemWatcher? _watcher;
	// The real-time field input with the window's own clock: always without a script, with one only on --realtime.
	private readonly bool _realtime;
	// With --pacing-log, one line per drawn frame: the wall milliseconds since the last draw, the frame time the
	// controller got, and the leader's drawn position in field pixels.
	private readonly StreamWriter? _pacing;
	private readonly string? _recordDir;
	private readonly int _recordEvery;
	private int _recorded;
	private PartyLink? _link;
	private Task<PartyLink>? _rejoin;
	private string? _roomSecret;
	private bool _hosting;
	private int _hostPort;
	private ulong _hostSeed;
	private string? _relay;
	private string? _room;
	private readonly System.Diagnostics.Stopwatch _wall = System.Diagnostics.Stopwatch.StartNew();
	private long _lastDrawTicks;
	private int _lastDt;
	// When the watcher last saw a change in the asset directory; the reload waits for a quiet moment after it.
	private long _assetChangeTicks;
	private const int WatchQuietMs = 300;

	public SampleGame(GameSession session, GameData data, string? fontPath, int exitAfterMs, string? saves, string? scriptPath = null, string? screenshot = null, bool mute = false,
		(int Width, int Height)? windowSize = null, bool fullscreen = false, string? assets = null, bool watchAssets = false, bool dev = false, string? dataDir = null,
		BattleLayout? battleLayout = null, bool realtime = false, string? pacingLog = null, PartyLink? link = null, string? recordDir = null, int recordEvery = 0)
	{
		_recordDir = recordDir;
		_recordEvery = recordEvery;
		_link = link;
		Remember(link);
		_dev = dev;
		_realtime = realtime || scriptPath is null;
		_pacing = pacingLog is null ? null : new StreamWriter(pacingLog);
		_battleLayout = battleLayout;
		_dataDir = dataDir;
		_data = data;
		_assets = assets;
		if (watchAssets && assets is not null)
		{
			_watcher = new FileSystemWatcher(assets) { IncludeSubdirectories = true, EnableRaisingEvents = true };
			FileSystemEventHandler changed = (_, _) => Interlocked.Exchange(ref _assetChangeTicks, DateTime.UtcNow.Ticks);
			_watcher.Changed += changed;
			_watcher.Created += changed;
			_watcher.Deleted += changed;
			_watcher.Renamed += (_, _) => Interlocked.Exchange(ref _assetChangeTicks, DateTime.UtcNow.Ticks);
		}
		_saves = saves;
		_controlsPath = saves is null ? null : Path.Combine(saves, ControlsFile);
		_session = session;
		_fontPath = fontPath;
		_exitAfterMs = exitAfterMs;
		_scriptPath = scriptPath;
		_screenshot = screenshot;
		_audio = MonoGameAudio.Create(mute, Console.WriteLine);
		_controller = new SampleController(session, data, Console.WriteLine, _controlsPath, _audio, assets, dev, dataDir, battleLayout) { RealtimeField = _realtime };
		// One update then one draw per tick for a script, never updates to catch up with the wall clock.
		// A linked game steps a fixed 16 ms on both machines, so the wall clock cannot pull them apart.
		IsFixedTimeStep = _link is null && _realtime;
		_graphics = new GraphicsDeviceManager(this)
		{
			PreferredBackBufferWidth = windowSize?.Width ?? Letterbox.BaseWidth,
			PreferredBackBufferHeight = windowSize?.Height ?? Letterbox.BaseHeight,
			HardwareModeSwitch = false,
			IsFullScreen = fullscreen,
		};
		Window.Title = session.GameInfo().Title + (link is null ? "" : link.IsHost ? " — hosting" : " — joined");
		Window.AllowUserResizing = true;
		Window.ClientSizeChanged += (_, _) =>
		{
			if (!_graphics.IsFullScreen && Window.ClientBounds.Width > 0 && Window.ClientBounds.Height > 0)
			{
				_graphics.PreferredBackBufferWidth = Window.ClientBounds.Width;
				_graphics.PreferredBackBufferHeight = Window.ClientBounds.Height;
				_graphics.ApplyChanges();
			}
		};
		IsMouseVisible = true;
	}

	// A new window size, or borderless fullscreen, from the window or a script's `window` line.
	private void Resize(int width, int height, bool fullscreen)
	{
		_graphics.IsFullScreen = fullscreen;
		if (!fullscreen)
		{
			_graphics.PreferredBackBufferWidth = width;
			_graphics.PreferredBackBufferHeight = height;
		}
		_graphics.ApplyChanges();
	}

	protected override void LoadContent()
	{
		_batch = new SpriteBatch(GraphicsDevice);
		_fonts = Fonts.Load(_fontPath);
		_surface = new MonoGameSurface(GraphicsDevice, _batch, _fonts);
		if (_scriptPath is not null)
		{
			_player = new ScriptPlayer(_session, _controller, _scriptPath, () => [], () => _frame, _shots.Add,
				() => _controller = new SampleController(_session, _data, Console.WriteLine, _controlsPath, _audio, _assets, _dev, _dataDir, _battleLayout), _saves, Resize);
		}
	}

	public int Failures => _player?.Failures ?? 0;

	protected override void Update(GameTime gameTime)
	{
		// A requested shot is of the frame the script asked for, so nothing moves until it is drawn.
		if (_shots.Count > 0 || _player is not null && !_realtime && _drawnFrame < _frame)
		{
			base.Update(gameTime);
			return;
		}
		_box = Fit();
		if (_link is not null && _linkFrame > 0 && _wall.ElapsedMilliseconds - _lastLinkStepMs < Headless.FrameMs)
		{
			base.Update(gameTime);
			return;
		}
		if (_rejoin is { IsCompleted: true } joined)
		{
			_rejoin = null;
			if (joined.IsCompletedSuccessfully)
			{
				HandOver(joined.Result);
			}
			else
			{
				Console.WriteLine("could not wait for the other player: " + joined.Exception?.GetBaseException().Message);
			}
		}
		if (_player is not null)
		{
			InputFrame next = _player.Next();
			ExchangeLink(next.Keys, next.Buttons, next.Click, false);
			_input.Set(next.Keys, next.Buttons, click: next.Click);
		}
		else
		{
			GamePadState pad = GamePad.GetState(PlayerIndex.One);
			if (pad.IsConnected != _padConnected)
			{
				_padConnected = pad.IsConnected;
				Console.WriteLine(_padConnected ? "gamepad connected" : "gamepad disconnected");
			}
			KeyboardState keys = Keyboard.GetState();
			bool fullscreenKey = keys.IsKeyDown(Keys.F11);
			if (fullscreenKey && !_fullscreenKeyWasDown)
			{
				Resize(_graphics.PreferredBackBufferWidth, _graphics.PreferredBackBufferHeight, !_graphics.IsFullScreen);
				_appliedFullscreen = _graphics.IsFullScreen;
				_controller.Fullscreen = _appliedFullscreen;
			}
			else if (_controller.Fullscreen != _appliedFullscreen)
			{
				_appliedFullscreen = _controller.Fullscreen;
				if (_graphics.IsFullScreen != _appliedFullscreen)
				{
					Resize(_graphics.PreferredBackBufferWidth, _graphics.PreferredBackBufferHeight, _appliedFullscreen);
				}
			}
			_fullscreenKeyWasDown = fullscreenKey;
			MouseState mouse = Mouse.GetState();
			bool mouseDown = mouse.LeftButton == ButtonState.Pressed && IsActive;
			(int X, int Y)? click = mouseDown && !_mouseWasDown ? _box.ToBase(mouse.X, mouse.Y) : null;
			_mouseWasDown = mouseDown;
			Keys[] localKeys = keys.GetPressedKeys();
			Buttons[] localButtons = [.. Pad.ButtonsDown(pad, _snap)];
			ExchangeLink(localKeys, localButtons, click, _padConnected);
			_input.Set(localKeys, localButtons, _padConnected, click);
		}
		long changedAt = Interlocked.Read(ref _assetChangeTicks);
		if (changedAt != 0 && (DateTime.UtcNow.Ticks - changedAt) / TimeSpan.TicksPerMillisecond >= WatchQuietMs)
		{
			Interlocked.CompareExchange(ref _assetChangeTicks, 0, changedAt);
			_controller.ReloadAssets();
		}
		_frame++;
		// The session takes whole milliseconds; the remainder carries into the next frame. A script's frames take the
		// headless frame time, so its screenshots show the moments the headless run of the same script checks.
		_carryMs += gameTime.ElapsedGameTime.TotalMilliseconds;
		bool fixedFrames = _player is not null && !_realtime;
		int dt = _link is not null || fixedFrames ? Headless.FrameMs : (int)_carryMs;
		_carryMs -= fixedFrames ? _carryMs : dt;
		_lastDt = dt;
		_controller.Update(dt, _input);
		if (_link is not null && _controller.LinkSeatLabel is { Length: > 0 } seat)
		{
			Window.Title = _session.GameInfo().Title + " — " + seat;
		}
		if (_padConnected)
		{
			float v = _controller.RumbleLevel;
			GamePad.SetVibration(PlayerIndex.One, v * 0.35f, v);
		}
		_elapsedMs += gameTime.ElapsedGameTime.TotalMilliseconds;
		bool scriptDone = _player is not null && _player.Done && _exitAfterMs == 0;
		if (_controller.QuitRequested || scriptDone || (_exitAfterMs > 0 && _elapsedMs >= _exitAfterMs))
		{
			_exiting = true;
		}
		base.Update(gameTime);
	}

	// This frame's keys go out after the frame from LinkDelay ago comes in, and that older pair is what both sides play.
	private void ExchangeLink(Keys[] localKeys, Buttons[] localButtons, (int X, int Y)? click, bool padConnected)
	{
		if (_link is not { } link)
		{
			_controller.SetLinkActions(null, null);
			return;
		}
		try
		{
			_local.Set(localKeys, localButtons, padConnected, click);
			LinkFrame mine = _controller.EncodeLink(_local, Headless.FrameMs, LinkFingerprint());
			LinkFrame played = _linkFrame < LinkDelay ? new LinkFrame(0, 0, -1, -1, [], [], 0) : _sentLocal.Dequeue();
			LinkFrame theirs = _linkFrame < LinkDelay ? played : link.Receive();
			if (_linkFrame >= LinkDelay && played.State != theirs.State)
			{
				Console.WriteLine("the games drifted");
				Rejoin();
			}
			else
			{
				link.Send(mine);
				_sentLocal.Enqueue(mine);
				_linkFrame++;
				_lastLinkStepMs = _wall.ElapsedMilliseconds;
				ActionInput localActions = SampleController.DecodeLink(played);
				ActionInput remoteActions = SampleController.DecodeLink(theirs);
				if (link.IsHost)
				{
					_controller.SetLinkActions(localActions, remoteActions);
				}
				else
				{
					_controller.SetLinkActions(remoteActions, localActions);
				}
			}
		}
		catch (Exception e) when (e is IOException or EndOfStreamException or System.Net.Sockets.SocketException)
		{
			Console.WriteLine("the other player left (" + e.Message + ")");
			_controller.SetLinkActions(null, null);
			Rejoin();
		}
	}

	// Mode, area, and where the leader and the guest stand. Both sides can compute it, so a mismatch means they drifted.
	private int LinkFingerprint()
	{
		int hash = Mix(0, (int)_session.Mode);
		if (_session.FieldInfo() is not { } field)
		{
			return hash;
		}
		hash = Mix(hash, field.LeaderX);
		hash = Mix(hash, field.LeaderY);
		hash = Mix(hash, (int)field.Facing);
		hash = Mix(hash, field.Guest ? 1 : 0);
		hash = Mix(hash, field.GuestX);
		hash = Mix(hash, field.GuestY);
		hash = Mix(hash, (int)field.GuestFacing);
		foreach (char c in field.AreaId)
		{
			hash = Mix(hash, c);
		}
		return hash;
	}

	private static int Mix(int hash, int value) => unchecked(hash * 16777619) ^ value;

	private void Remember(PartyLink? link)
	{
		if (link is not { IsHost: true })
		{
			return;
		}
		_hosting = true;
		_hostPort = link.Port;
		_hostSeed = link.Seed;
		_relay = link.RelayAddress;
		_room = link.RoomCode;
		_roomSecret = link.RoomSecret;
	}

	// The guest is on the socket. Save now, send that text, and load it here so both sides leave the same snapshot.
	private void HandOver(PartyLink ready)
	{
		(Psiv.Session.PsivResult saved, string text) = _session.SaveText();
		if (!saved.Ok || text.Length == 0)
		{
			Console.WriteLine("could not hand the game to the other player (" + saved.Error?.Text + ")");
			ready.Dispose();
			Rejoin();
			return;
		}
		try
		{
			ready.WriteHello(text, _session.Profile().AlwaysRun);
		}
		catch (Exception e) when (e is IOException or System.ObjectDisposedException)
		{
			Console.WriteLine("could not hand the game to the other player (" + e.Message + ")");
			ready.Dispose();
			Rejoin();
			return;
		}
		// Saves load from the title only, so the host leaves the game it is in first; otherwise the load is refused and only the guest resumes the snapshot.
		_session.QuitToTitle();
		Psiv.Session.PsivResult loaded = _session.LoadText(text);
		Console.WriteLine(loaded.Ok ? "the other player joined again" : "could not reload the handed game: " + loaded.Error?.Text);
		_controller.CatchUp();
		Remember(ready);
		_linkFrame = 0;
		_lastLinkStepMs = -1;
		_sentLocal.Clear();
		_link = ready;
		Window.Title = _session.GameInfo().Title + " — hosting";
	}

	private void Rejoin()
	{
		_session.ClearGuest();
		_link?.Dispose();
		_link = null;
		_linkFrame = 0;
		_lastLinkStepMs = -1;
		_sentLocal.Clear();
		_controller.SetLinkActions(null, null);
		if (!_hosting)
		{
			Window.Title = _session.GameInfo().Title;
			return;
		}
		Window.Title = _session.GameInfo().Title + " — waiting";
		int port = _hostPort;
		ulong seed = _hostSeed;
		string? relay = _relay;
		string? room = _room;
		string? secret = _roomSecret;
		_rejoin = relay is not null
			? Task.Run(() =>
			{
				PartyLink link = PartyLink.HostRelay(relay, seed, room, secret);
				link.WaitUntilJoined();
				return link;
			})
			: Task.Run(() => PartyLink.Listen(port, seed));
		Console.WriteLine(relay is not null ? $"waiting in room {room} for the other player to join again" : $"waiting on port {port} for the other player to join again");
	}

	private Letterbox Fit()
	{
		int width = GraphicsDevice.PresentationParameters.BackBufferWidth, height = GraphicsDevice.PresentationParameters.BackBufferHeight;
		_controller.WindowSize = (width, height);
		return Letterbox.Fit(width, height, _controller.LogicalSize.Width, _controller.LogicalSize.Height, _controller.Scaling);
	}

	protected override void Draw(GameTime gameTime)
	{
		// A resize whose last event was missed (a maximize animation, a drag released off the window) leaves the back
		// buffer at an earlier size, so the picture is fit to that and the rest of the window is never drawn.
		if (!_graphics.IsFullScreen && Window.ClientBounds is { Width: > 0, Height: > 0 } client &&
			(client.Width != GraphicsDevice.PresentationParameters.BackBufferWidth || client.Height != GraphicsDevice.PresentationParameters.BackBufferHeight))
		{
			_graphics.PreferredBackBufferWidth = client.Width;
			_graphics.PreferredBackBufferHeight = client.Height;
			_graphics.ApplyChanges();
		}
		// The layout's resolution can change with an asset reload.
		(int width, int height) = _controller.LogicalSize;
		if (_target is null || _target.Width != width || _target.Height != height)
		{
			_target?.Dispose();
			_target = new RenderTarget2D(GraphicsDevice, width, height);
		}
		// While the map hold's fade-out runs (SampleController.LeftFrameFade), the frame drawn last, the area left, shows
		// dimmed in place of a new one.
		float leftFade = _controller.LeftFrameFade;
		RenderTarget2D shown;
		if (leftFade >= 0 && _lastFrame is { } last && last.Width == width && last.Height == height)
		{
			shown = last;
		}
		else
		{
			GraphicsDevice.SetRenderTarget(_target);
			GraphicsDevice.Clear(Color.Black);
			_batch!.Begin(samplerState: SamplerState.PointClamp);
			_controller.Draw(_surface!);
			_batch.End();
			shown = _target;
			_target = _lastFrame is { } spare && spare.Width == width && spare.Height == height ? spare : new RenderTarget2D(GraphicsDevice, width, height);
			if (_lastFrame is not null && _lastFrame != _target)
			{
				_lastFrame.Dispose();
			}
			_lastFrame = shown;
			leftFade = -1;
		}
		_drawnFrame = _frame;
		GraphicsDevice.SetRenderTarget(null);
		GraphicsDevice.Clear(Color.Black);
		_box = Fit();
		bool point = _controller.Scaling.Filter switch { "point" => true, "linear" => false, _ => _box.Scale >= 1f };
		Color tint = leftFade >= 0 ? Color.White * (1f - leftFade) : Color.White;
		// A script's screenshots are this back buffer, so the picture look stays off and the frame stays the one the script checks (PSIV_LOOKS=1 turns it on, to look at one).
		DisplayLook look = _player is null || Environment.GetEnvironmentVariable("PSIV_LOOKS") == "1" ? _controller.DisplayChoice : DisplayLook.Off;
		DisplayPresenter.Present(GraphicsDevice, _batch!, shown, new Rectangle(_box.X, _box.Y, _box.Width, _box.Height), tint, look, _controller.DisplayStrength, point);
		if (_pacing is not null)
		{
			long now = _wall.ElapsedTicks;
			_pacing.WriteLine(FormattableString.Invariant($"{_frame} {(now - _lastDrawTicks) * 1000.0 / System.Diagnostics.Stopwatch.Frequency:0.00} {_lastDt} {_controller.State("leaderpos")}"));
			_lastDrawTicks = now;
		}
		foreach (string shot in _shots)
		{
			SaveScreenshot(shot);
		}
		_shots.Clear();
		if (_recordEvery > 0 && _recordDir is not null && _frame > 0 && _frame % _recordEvery == 0)
		{
			SaveScreenshot(Path.Combine(_recordDir, $"{_recorded:0000}.png"));
			_recorded++;
		}
		if (_exiting && !_finished)
		{
			_finished = true;
			if (_screenshot is not null)
			{
				SaveScreenshot(_screenshot);
			}
			_player?.Finish(_frame);
			Exit();
		}
		base.Draw(gameTime);
	}

	private void SaveScreenshot(string path)
	{
		int w = GraphicsDevice.PresentationParameters.BackBufferWidth;
		int h = GraphicsDevice.PresentationParameters.BackBufferHeight;
		var pixels = new Color[w * h];
		GraphicsDevice.GetBackBufferData(pixels);
		using var texture = new Texture2D(GraphicsDevice, w, h);
		texture.SetData(pixels);
		if (Path.GetDirectoryName(Path.GetFullPath(path)) is { } dir)
		{
			Directory.CreateDirectory(dir);
		}
		using FileStream file = File.Create(path);
		texture.SaveAsPng(file, w, h);
		Console.WriteLine($"screenshot: {path} ({w}x{h})");
	}

	protected override void UnloadContent()
	{
		_watcher?.Dispose();
		_pacing?.Dispose();
		_link?.Dispose();
		_surface?.Dispose();
		_target?.Dispose();
		_lastFrame?.Dispose();
		DisplayPresenter.Dispose();
		(_audio as IDisposable)?.Dispose();
		_fonts?.Dispose();
		_batch?.Dispose();
		base.UnloadContent();
	}
}
