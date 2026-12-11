using System.Globalization;

using Microsoft.Xna.Framework;

using Psiv.Session;

namespace Psiv.Sample;

// The layout files' side of the screens (docs/ui-layout.md): the renderer, each frame's common fields, the logical
// resolution, and the probes and the overlay that show where the windows went.
public sealed partial class SampleController
{
	private UiRenderer? _uiRenderer;

	// The UI skin's page arrow, else the generated pointer: the dialogue's and the battle result's `page_arrow` field.
	private int PageArrow => _art?.Skin?.PageArrow ?? _art?.Pointer ?? -1;

	// A battle's intro or outro transition script is running.
	private bool TransitionPlaying => _outro is not null || _battle.Phase == BattlePhase.Playback && _timeline.Current is { Kind: StepKind.Transition };

	// The notices' boxes the code drew this frame through the screens' `toasts` slots.
	private readonly List<Rectangle> _toastBoxes = [];

	// On the layout set now, so a param read before the first frame is drawn is the asset directory's.
	private UiRenderer Ui
	{
		get
		{
			_uiRenderer ??= new UiRenderer
			{
				Text = T,
				Px = Px,
				Role = UseTextRole,
				Log = _log,
				ProbeSelected = (selected, top) =>
				{
					_probeSelected = selected;
					_probeTop = top;
				},
			};
			_uiRenderer.Set = Layout;
			return _uiRenderer;
		}
	}

	public UiLayoutSet Layout => _assets?.Layout ?? UiLayoutSet.Defaults;

	public bool EdgeFill
	{
		get => _bindings.EdgeFill;
		set => _bindings.EdgeFill = value;
	}

	public bool FillWindow
	{
		get => _bindings.FillWindow;
		set => _bindings.FillWindow = value;
	}

	public int FillZoomOut
	{
		get => _bindings.FillZoomOut;
		set => _bindings.FillZoomOut = Math.Clamp(value, 0, 3);
	}

	// Borderless fullscreen, as the Options row and F11 set it; the window follows it.
	public bool Fullscreen
	{
		get => _bindings.Fullscreen;
		set
		{
			_bindings.Fullscreen = value;
			SaveControls();
		}
	}

	// The window's size in pixels, as the last frame saw it; only the fill-window setting reads it.
	public (int Width, int Height) WindowSize { get; set; }

	// The logical frame the screens draw: the layout set's resolution, or with the fill-window setting on, a frame the
	// window's shape (inside the safe area) at a whole-number scale, so the pixels stay sharp and no bar is left.
	public (int Width, int Height) LogicalSize
	{
		get
		{
			UiStyles st = Layout.Styles;
			st.Fill = FillFrame() is { } fill ? (fill.Width, fill.Height) : null;
			return (st.FrameWidth, st.FrameHeight);
		}
	}

	public UiScaling Scaling => FillFrame() is { } fill ? Layout.Styles.Scaling with { Mode = fill.Mode } : Layout.Styles.Scaling;

	// The frame and the scaling mode the fill-window setting asks for in this window; null when it is off or the
	// window is not known. A window the frame fits in whole times takes the frame divided by that scale (rounded down,
	// so under one pixel is left over); a smaller window takes the frame's size at its own shape and shrinks it.
	private (int Width, int Height, string Mode)? FillFrame()
	{
		(int ww, int wh) = WindowSize;
		if (!_bindings.FillWindow || ww <= 0 || wh <= 0)
		{
			return null;
		}
		UiStyles st = Layout.Styles;
		UiScaling sc = st.Scaling;
		int areaW = ww - (int)(ww * sc.SafeLeft / 100f) - (int)(ww * sc.SafeRight / 100f);
		int areaH = wh - (int)(wh * sc.SafeTop / 100f) - (int)(wh * sc.SafeBottom / 100f);
		if (areaW < 1 || areaH < 1)
		{
			return null;
		}
		double fit = Math.Min((double)areaW / st.Width, (double)areaH / st.Height);
		if (fit >= 1)
		{
			int scale = Math.Max(1, (int)Math.Floor(fit) - _bindings.FillZoomOut);
			return ((int)Math.Min(7680, areaW / scale), (int)Math.Min(4320, areaH / scale), "integer");
		}
		double aspect = (double)areaW / areaH;
		int w = st.Width, h = st.Height;
		if (aspect >= (double)w / h)
		{
			w = (int)Math.Min(7680, Math.Round(h * aspect));
		}
		else
		{
			h = (int)Math.Min(4320, Math.Round(w / aspect));
		}
		return (w, h, "stretch");
	}

	private int Timing(string key) => Layout.Styles.Timing(key, UiFields.Timings[key]);

	// A screen's data with the fields every screen has.
	private UiContext UiData() => new UiContext()
		.Set("clock_ms", _clockMs)
		.Set("text_scale", _s.Profile().TextSizePercent)
		.Set("dev", _dev)
		.Set("gamepad", _usingGamepad);

	private void BeginUiFrame(IDrawSurface s)
	{
		UiRenderer ui = Ui;
		ui.Set = Layout;
		ui.ClockMs = _clockMs;
		ui.TimeScale = _battle.Active && Anim.SpeedSteps is null ? SpeedPercent() : 100;
		ui.SliceImage = (file, border, scale) => _art?.LayoutSlice(file, border, scale);
		ui.Picture = file => _art?.LayoutPicture(file) ?? -1;
		ui.NamedImage = name => _art?.UiImage(name, _clockMs) ?? -1;
		ui.BeginFrame();
		_toastBoxes.Clear();
		int blink = Timing("cursor_blink_ms");
		Style.PointerHidden = blink > 0 && _clockMs / blink % 2 == 1;
	}

	// `windows`: each window the last frame drew as `SCREEN/NAME X Y WxH`; `window.NAME`: one of them, `-` when not drawn.
	private string WindowsProbe() => Ui.Drawn.Count == 0 ? "none" : string.Join(", ", Ui.Drawn.Select(DrawnText));

	private static string DrawnText(UiDrawn d) => $"{d.Screen}/{d.Window} {d.Rect.X} {d.Rect.Y} {d.Rect.Width}x{d.Rect.Height}";

	private string WindowProbe(string name) => Ui.Drawn.LastOrDefault(d => d.Window == name || $"{d.Screen}/{d.Window}" == name) is { Screen: not null } d ? DrawnText(d) : "-";

	// `overlaps` off the battle: each window of the last frame a notice's box covers part of, as `toast over SCREEN/NAME`.
	// A window holding the whole box (the screen-wide ones, the one the box stands in) is not covered by it. The field's
	// boxes are its layout's `box` elements named `toast`.
	private string ToastOverlaps()
	{
		IEnumerable<Rectangle> boxes = _toastBoxes.Concat(Ui.DrawnElements.Where(e => e.Element == "toast").Select(e => e.Rect));
		List<string> covered = [.. boxes.SelectMany(b => Ui.Drawn.Where(d => d.Rect.Intersects(b) && !d.Rect.Contains(b)).Select(d => $"toast over {d.Screen}/{d.Window}")).Distinct()];
		return covered.Count == 0 ? "none" : string.Join(", ", covered);
	}

	// `uifield.SCREEN.NAME` (or `.NAME.N.FIELD` for an item of a list field): a field as the screen was last drawn with it,
	// `-` when it has none; a list reads as its length.
	private string FieldProbe(string path)
	{
		string[] parts = path.Split('.');
		if (parts.Length < 2 || !Ui.LastData.TryGetValue(parts[0], out UiContext? ctx))
		{
			return "-";
		}
		object? value = ctx.Get(parts[1]);
		for (int i = 2; i + 1 < parts.Length; i += 2)
		{
			value = value is System.Collections.IList list && int.TryParse(parts[i], CultureInfo.InvariantCulture, out int n) && n >= 0 && n < list.Count && list[n] is UiContext item
				? item.Get(parts[i + 1]) : null;
		}
		return value switch
		{
			null => "-",
			bool b => b ? "true" : "false",
			System.Collections.IList l => l.Count.ToString(CultureInfo.InvariantCulture),
			IFormattable f => f.ToString(null, CultureInfo.InvariantCulture),
			_ => value.ToString() ?? "-",
		};
	}

	// `uiframes`: each frame style the layouts drew in the last frame as `NAME HOW COUNT`, by name.
	private string FramesProbe() => Ui.FramesDrawn.Count == 0 ? "none"
		: string.Join(", ", Ui.FramesDrawn.OrderBy(f => f.Key, StringComparer.Ordinal).Select(f => $"{f.Key} {f.Value.How} {f.Value.Count}"));

	// The developer overlay `windows`: every window drawn this frame outlined, with its screen and name.
	// Its labels at `zoom` of their size: the windows stand in logical pixels, the labels follow the styles' `dev_scale`.
	private void DrawWindowOverlay(IDrawSurface s, float zoom = 1f)
	{
		int Z(int v) => zoom == 1f ? v : Math.Max(1, (int)MathF.Round(v * zoom));
		// A bitmap font draws at its own scale, so its text keeps its size.
		int size = _bitmapFont is null ? Z(Style.Small) : Style.Small;
		foreach (UiDrawn d in Ui.Drawn)
		{
			Style.Frame(s, d.Rect.X, d.Rect.Y, Math.Max(2, d.Rect.Width), Math.Max(2, d.Rect.Height), new Color(255, 96, 220), 1);
			string label = $"{d.Screen}/{d.Window}";
			int w = s.Measure(label, size) + Z(8);
			int lx = Math.Clamp(d.Rect.X, 0, Math.Max(0, s.Width - w));
			int ly = Math.Clamp(d.Rect.Y, 0, Math.Max(0, s.Height - Z(22)));
			s.Fill(lx, ly, w, Z(22), Color.Black * 0.7f);
			s.Text(label, lx + Z(4), ly + Z(2), new Color(255, 160, 236), size);
		}
		_overlayDrawn["windows"] = Ui.Drawn.Count.ToString(CultureInfo.InvariantCulture);
	}

	private void DrawConfirm(IDrawSurface s, IDrawSurface t)
	{
		if (_confirm.Question is null)
		{
			return;
		}
		Ui.Draw("confirm", s, t, UiData()
			.Set("question", _confirm.Question)
			.Set("on_yes", _confirm.OnYes)
			.Set("cursor", _confirm.Cursor)
			.Set("options", _confirm.Choices?.ToList() ?? new List<string> { T("ui.confirm.yes"), T("ui.confirm.no") }));
	}
}
