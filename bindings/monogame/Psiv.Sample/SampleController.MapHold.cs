using Microsoft.Xna.Framework;

using Psiv.Session;

namespace Psiv.Sample;

// game.json's `presentation.map_load_hold_ms` (GameInfo.MapLoadHoldMs), or the area's own `load_hold_ms`
// (FieldInfo.LoadHoldMs): after an area change by an exit, a warp or travel the screen stays black that long, then fades
// in, and the new area's music starts once the hold ends (a track already playing goes on through it); after a load only with `map_load_hold_on_load`. Before the hold, the layout's timing
// `map_fade_out_ms` dims the last frame of the area left to black over that long (black where the host keeps no frame).
public sealed partial class SampleController
{
	private const int MapFadeInMs = 250;

	// The hold and fade still to run, and the area the last frame stood in ("" at the title, so a load is told apart).
	private int _mapHoldMs;
	private string _mapHoldArea = "";
	// The fade-out's length, 0 without one, and the hold's whole length, both from when it began.
	private int _mapFadeOutMs;
	private int _mapHoldTotalMs;
	// The hold followed another area (not a new game's or a load's first area).
	private bool _mapHoldAfterArea;
	// The hold, its fade-in and the styles timing `map_hold_event_ms` after it, still to run: how long a held event waits.
	private int _mapHoldEventMs;

	private int MapFadeOutLeft => _mapHoldMs - (_mapHoldTotalMs - _mapFadeOutMs);

	// While the fade-out runs, how far the area left has dimmed (0 to 1), else -1: the host draws its last frame under that
	// much black in place of the controller's.
	public float LeftFrameFade => _mapFadeOutMs > 0 && MapFadeOutLeft > 0 ? 1f - (float)MapFadeOutLeft / _mapFadeOutMs : -1f;

	// The field layout's `map_hold_events` "wait": an event running through the hold and its fade-in (one that started on
	// landing, or a scene that warped) waits, drawn as the field with no line, until the screen has faded in and the
	// styles timing `map_hold_event_ms` has passed after it (the field's first frames before it runs an event); the area's
	// music starts as the fade-in begins, so it plays before the event can go on and warp the party further.
	private bool MapHoldWaits => (_mapHoldMs > 0 || _mapHoldEventMs > 0) && _s.Mode == Mode.Event && Ui.ParamText("field", "map_hold_events", UiData(), "show") == "wait";

	// Under "wait", an event's music stops and fades from the frame it lands to the end of the hold, played once the screen
	// has faded in: a landing event that opens by stopping the music stops the area's track after it has begun.
	private readonly List<PresentationAction> _heldAudio = [];

	private bool HoldsAudio(PresentationAction a)
	{
		if (a.Instant || a.Type is not (ActionType.MusicStop or ActionType.MusicFade))
		{
			return false;
		}
		if (MapHoldWaits)
		{
			return _mapHoldAfterArea;
		}
		// The frame of the area change itself, before UpdateMapHold starts the hold (not the first area of a new game or a load).
		FieldInfo? field = _s.FieldInfo();
		string area = field?.AreaId ?? "";
		return (field?.LoadHoldMs ?? 0) > 0 && _s.Mode == Mode.Event && area.Length > 0 && _mapHoldArea.Length > 0 && area != _mapHoldArea
			&& Ui.ParamText("field", "map_hold_events", UiData(), "show") == "wait";
	}

	private void UpdateMapHold(int dtMs)
	{
		GameInfo game = _gameInfo ??= _s.GameInfo();
		FieldInfo? field = _s.FieldInfo();
		if (game.MapLoadHoldMs <= 0 && (field?.LoadHoldMs ?? 0) <= 0 && _mapHoldMs <= 0 && _mapHoldEventMs <= 0)
		{
			// No hold anywhere yet: the area is still followed, so the first area with a hold of its own holds on entry.
			_mapHoldArea = _s.Mode == Mode.Title ? "" : field?.AreaId ?? _mapHoldArea;
			return;
		}
		if (_s.Mode == Mode.Title)
		{
			_mapHoldArea = "";
			_mapHoldMs = 0;
			_mapHoldEventMs = 0;
			_mapFadeOutMs = 0;
			return;
		}
		string area = field?.AreaId ?? _mapHoldArea;
		if (area.Length > 0 && area != _mapHoldArea)
		{
			_mapFadeOutMs = _mapHoldArea.Length > 0 ? Timing("map_fade_out_ms") : 0;
			_mapHoldMs = _mapHoldArea.Length > 0 || game.MapLoadHoldOnLoad ? _mapFadeOutMs + (field?.LoadHoldMs ?? game.MapLoadHoldMs) + MapFadeInMs : 0;
			_mapHoldTotalMs = _mapHoldMs;
			_mapHoldEventMs = _mapHoldMs > 0 ? _mapHoldMs + Timing("map_hold_event_ms") : 0;
			_mapHoldAfterArea = _mapHoldArea.Length > 0;
			_mapHoldArea = area;
			return;
		}
		_mapHoldMs = Math.Max(0, _mapHoldMs - dtMs);
		_mapHoldEventMs = Math.Max(0, _mapHoldEventMs - dtMs);
	}

	private void DrawMapHold(IDrawSurface s)
	{
		if (_mapHoldMs > 0 && Screen is Screen.Field or Screen.Dialogue or Screen.Travel)
		{
			float alpha = Math.Min(1f, (float)_mapHoldMs / MapFadeInMs);
			s.Fill(0, 0, s.Width, s.Height, Color.Black * alpha);
		}
	}
}
