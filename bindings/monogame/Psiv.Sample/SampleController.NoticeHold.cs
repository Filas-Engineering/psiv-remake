using Psiv.Session;

namespace Psiv.Sample;

// The field layout's `chest_events` "wait": an event that starts in the update a chest is opened on the field (a flag hook
// on the chest's flag) waits until the player confirms the chest's notices (`game.chest_opened...`, `game.found`,
// `game.found_money`). Meanwhile the field is drawn with the notices standing in their boxes (their time does not run),
// the event's line is not drawn and its actions are kept back, all but the sounds the update began with (the chest's
// own); Confirm or Back takes the notices down and lets the event go on with what was kept, in order. "show" (the
// default) lets the event go on over the notices at once.
public sealed partial class SampleController
{
	// The notices the hold keeps up, and the actions it keeps back; the hold lasts while the first is not empty.
	private readonly List<string> _noticeHold = [];
	private readonly List<PresentationAction> _noticeHeldActions = [];

	private bool NoticeHoldWaits => _noticeHold.Count > 0 && _s.Mode == Mode.Event;

	private bool ChestEventsWait => Ui.ParamText("field", "chest_events", UiData(), "show") == "wait";

	private static bool ChestNotice(string key) => key.StartsWith("game.chest_opened", StringComparison.Ordinal) || key is "game.found" or "game.found_money";

	// From TakeNotices: the chest's notices it showed this update. The hold starts when an event took over from the field.
	private void StartNoticeHold(List<string> shown)
	{
		if (shown.Count > 0 && _noticeHold.Count == 0 && _s.Mode == Mode.Event && _lastScreen == Screen.Field && ChestEventsWait)
		{
			_noticeHold.AddRange(shown);
		}
	}

	// Whether an action is kept back: once the hold is on, every action after the update's leading sounds.
	private bool HoldsForNotices(PresentationAction a, bool leading)
	{
		if (_noticeHold.Count == 0 || (leading && a.Type == ActionType.Sound && _noticeHeldActions.Count == 0))
		{
			return false;
		}
		_noticeHeldActions.Add(a);
		return true;
	}

	private void ReleaseNoticeHold()
	{
		foreach (string text in _noticeHold)
		{
			int at = _ticker.FindIndex(t => t.Text == text);
			if (at >= 0)
			{
				_ticker.RemoveAt(at);
			}
		}
		_noticeHold.Clear();
		List<PresentationAction> kept = [.. _noticeHeldActions];
		_noticeHeldActions.Clear();
		if (kept.Count == 0)
		{
			return;
		}
		FieldView? view = _s.Field();
		List<string> lineup = Lineup();
		foreach (PresentationAction a in kept)
		{
			if (HoldsAudio(a))
			{
				_heldAudio.Add(a);
				continue;
			}
			Present(a, view, lineup);
		}
	}
}
