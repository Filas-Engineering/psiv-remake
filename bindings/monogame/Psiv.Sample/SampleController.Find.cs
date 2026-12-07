using Psiv.Session;

namespace Psiv.Sample;

// The full bag's find (game.json bag_full_choice, GameSession.PendingFind): the notices that came with it, then the find
// and the bag side by side. A bag thing can be thrown away for it (FindSwap) or, an item usable here, used up on a member
// to make room (FindUseBag); the find can be used (FindUse) or left (FindLeave). Nothing else takes input while one waits.
public sealed partial class SampleController
{
	// full: the notices; list: the find or a bag row chosen; keep: a bag thing that cannot go; decide: throw away (or leave)
	// or use; confirm: YES / NO, starting on NO; member: who gets the use; result: what happened.
	private string _findStep = "full";
	// The cursor is on the find, not on the bag.
	private bool _findOnFound = true;
	private int _findPage;
	private readonly ScrollList _findList = new();
	private readonly ScrollList _findMembers = new();
	private int _findOption;
	private bool _findYes;
	// The bag row chosen, or null for the find.
	private InventoryEntry? _findThing;
	// The notices since the find came or since the last answer, and the line the answer's outcome starts with.
	private readonly List<Notice> _findNotices = [];
	private string _findHead = "";
	private string _findError = "";
	// The result stays up after the last find is gone, until it is confirmed.
	private bool _findHold;

	// The screen while a find waits, over the field or an event.
	private bool FindShown => _s.Mode is Mode.Field or Mode.Event && (_findHold || _s.PendingFind() is not null);

	private int FindPageRows => Ui.Param("find", "page_rows", UiData(), 0);

	// The bag's rows as the find's list shows them: in the order things came, every copy a row under `stack_rows`
	// "single", unworn pieces with `pieces`.
	private List<InventoryEntry> FindRows()
	{
		bool pieces = Ui.Param("find", "pieces", UiData(), 0) != 0;
		List<InventoryEntry> items = [.. _s.Inventory(ItemSort.Acquired).Where(i => pieces || !i.IsEquipment)];
		return Ui.ParamText("find", "stack_rows", UiData(), "stacked") == "single" ? [.. items.SelectMany(i => Enumerable.Repeat(i, i.Count))] : items;
	}

	private List<InventoryEntry> FindShownRows()
	{
		List<InventoryEntry> rows = FindRows();
		return FindPageRows > 0 ? [.. rows.Skip(_findPage * FindPageRows).Take(FindPageRows)] : rows;
	}

	private void ResetFind()
	{
		_findStep = "full";
		_findOnFound = true;
		_findPage = 0;
		_findList.Reset();
		_findMembers.Reset();
		_findThing = null;
	}

	// An item the find screen can use: one used from the field on a member or on everyone, not a travel or a vehicle's.
	private static bool FindUsable(InventoryEntry e) => !e.IsEquipment && e.Field && e.Travel is null && e.CallsVehicle.Length == 0;

	private void UpdateFind(ActionInput input)
	{
		PendingFind? find = _s.PendingFind();
		if (find is null && _findStep != "result")
		{
			_findHold = false;
			return;
		}
		switch (_findStep)
		{
		case "full":
			if (input.Confirm || input.Back)
			{
				_findNotices.Clear();
				_findStep = "list";
			}
			break;
		case "list":
			UpdateFindList(input, find!);
			break;
		case "keep":
			if (input.Confirm || input.Back)
			{
				_findStep = "list";
			}
			break;
		case "decide":
			if (input.Pressed(GameAction.Up) || input.Pressed(GameAction.Down))
			{
				_findOption = 1 - _findOption;
			}
			if (input.Back)
			{
				_findStep = "list";
			}
			else if (input.Confirm && _findOption == 0)
			{
				_findYes = false;
				_findStep = "confirm";
			}
			else if (input.Confirm)
			{
				FindUse(find!, null);
			}
			break;
		case "confirm":
			if (input.Pressed(GameAction.Up) || input.Pressed(GameAction.Down))
			{
				_findYes = !_findYes;
			}
			if (input.Confirm && _findYes)
			{
				FindAnswer(_findThing is { } thing ? _s.FindSwap(thing.Id) : _s.FindLeave(),
					_findThing is { } swapped ? T("ui.find.swapped", swapped.Name, find!.Entry.Name) : T("ui.find.left", find!.Entry.Name));
			}
			else if (input.Confirm || input.Back)
			{
				_findStep = "list";
			}
			break;
		case "member":
			List<Member> lineup = LineupMembers();
			_findMembers.Move(input, lineup.Count);
			if (input.Back)
			{
				_findStep = "decide";
			}
			else if (input.Confirm && lineup.Count > 0)
			{
				FindUse(find!, lineup[_findMembers.Cursor].Id);
			}
			break;
		case "result":
			if (input.Confirm || input.Back)
			{
				// A refusal goes back to the choice; another find starts from its notices.
				bool refused = _findError.Length > 0 && find is not null;
				_findNotices.Clear();
				_findHead = _findError = "";
				_findHold = false;
				if (refused)
				{
					_findStep = "list";
				}
				else
				{
					ResetFind();
				}
			}
			break;
		}
	}

	private void UpdateFindList(ActionInput input, PendingFind find)
	{
		List<InventoryEntry> rows = FindShownRows();
		int pages = FindPageRows > 0 ? Math.Max(1, (FindRows().Count + FindPageRows - 1) / FindPageRows) : 1;
		if (_findOnFound)
		{
			if ((input.Back || input.Pressed(GameAction.Down)) && rows.Count > 0)
			{
				_findOnFound = false;
				_findPage = 0;
				_findList.Reset();
			}
			else if (input.Confirm)
			{
				FindPick(null, find.Entry);
			}
			return;
		}
		int turn = FindPageRows > 0 ? input.Pressed(GameAction.Right) ? 1 : input.Pressed(GameAction.Left) ? -1 : 0 : 0;
		if (turn != 0 && _findPage + turn >= 0 && _findPage + turn < pages)
		{
			_findPage += turn;
			_findList.Reset();
			_audio.PlayCue("cursor");
			return;
		}
		// Up from the first row, and Back, go to the find; Down from the last wraps to the first.
		if (input.Back || (input.Pressed(GameAction.Up) && _findList.Cursor == 0) || rows.Count == 0)
		{
			_findOnFound = true;
			return;
		}
		_findList.Move(input, rows.Count);
		if (input.Confirm)
		{
			FindPick(rows[_findList.Cursor], rows[_findList.Cursor]);
		}
	}

	// A bag row (`thing`), or the find (null), chosen: a bag thing that cannot go is kept with its line; an item usable here
	// offers throwing away (or leaving) or using; anything else asks to throw it away (or leave it).
	private void FindPick(InventoryEntry? thing, InventoryEntry entry)
	{
		_findThing = thing;
		_findOption = 0;
		_findYes = false;
		_findStep = thing is { Discardable: false } ? "keep" : FindUsable(entry) ? "decide" : "confirm";
	}

	private void FindUse(PendingFind find, string? member)
	{
		InventoryEntry used = _findThing ?? find.Entry;
		if (member is null && used.Targeting is Targeting.OneAlly or Targeting.OneFallenAlly)
		{
			List<Member> lineup = LineupMembers();
			if (lineup.Count != 1)
			{
				_findMembers.Reset();
				_findStep = "member";
				return;
			}
			member = lineup[0].Id;
		}
		FindAnswer(_findThing is { } thing ? _s.FindUseBag(thing.Id, member) : _s.FindUse(member),
			_findThing is { } bagItem ? T("ui.find.used_bag", find.Entry.Name, bagItem.Name) : T("ui.find.used", find.Entry.Name));
	}

	// An answer's outcome: its own line when it went through, then the notices it brought; a refusal's text alone.
	private void FindAnswer(PsivResult result, string head)
	{
		_findNotices.Clear();
		_findHead = result.Ok ? head : "";
		_findError = result.Error is { } error ? Shown(error.Text) : "";
		if (result.Error is { } refused)
		{
			_log("notice: " + refused.Text);
			_refused = true;
		}
		_findHold = true;
		_findStep = "result";
	}

	// The notices an answer's own line already says.
	private static readonly HashSet<string> FindSaid = ["game.discarded", "game.found", "game.used", "game.drop_left"];

	private string FindMessage(PendingFind? find) => _findStep switch
	{
		"full" => _findNotices.Count > 0 ? string.Join("\n", _findNotices.Select(n => Shown(n.Text))) : T("game.bag_full"),
		"keep" => T("ui.find.keep", _findThing?.Name ?? ""),
		"confirm" => _findThing is { } thing ? T("ui.find.confirm_discard", thing.Name) : T("ui.find.confirm_leave", find?.Entry.Name ?? ""),
		"result" => string.Join("\n", new[] { _findHead, _findError }.Concat(_findNotices.Where(n => !FindSaid.Contains(n.Key)).Select(n => Shown(n.Text))).Where(l => l.Length > 0)),
		_ => T("ui.find.prompt"),
	};

	private void DrawFind(IDrawSurface s, IDrawSurface t, Art art)
	{
		bool field = DrawField(s, art);
		PendingFind? find = _s.PendingFind();
		List<InventoryEntry> rows = FindShownRows();
		UiContext data = UiData();
		bool single = Ui.ParamText("find", "stack_rows", data, "stacked") == "single";
		string RowText(InventoryEntry e) => single ? e.Name : T("ui.common.item_count", e.Name, e.Count);
		int pages = FindPageRows > 0 ? Math.Max(1, (FindRows().Count + FindPageRows - 1) / FindPageRows) : 1;
		List<Member> lineup = LineupMembers();
		Ui.Draw("find", s, t, data
			.Set("top", DialogueTop(s, field))
			.Set("step", _findStep)
			.Set("message", FindMessage(find))
			.Set("found_name", find?.Entry.Name ?? "")
			.Set("on_found", _findOnFound)
			.Set("items", rows.Select(RowText).ToList())
			.Set("item_rows", rows.Select(e => new UiContext(data).Set("text", RowText(e)).Set("name", e.Name)).ToList())
			.Set("list", _findList)
			.Set("page", _findPage)
			.Set("pages", pages)
			.Set("options", new List<string> { T(_findThing is null ? "ui.find.leave" : "ui.find.discard"), T("ui.find.use") })
			.Set("option_cursor", _findOption)
			.Set("confirm_options", new List<string> { T("ui.confirm.yes"), T("ui.confirm.no") })
			.Set("confirm_cursor", _findYes ? 0 : 1)
			.Set("members", lineup.Select(m => m.Name).ToList())
			.Set("member_rows", lineup.Select(m => new UiContext(data).Set("text", m.Name).Set("name", m.Name)).ToList())
			.Set("member_list", _findMembers));
	}
}
