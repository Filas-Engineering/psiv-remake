using Psiv.Session;

namespace Psiv.Sample;

public sealed partial class SampleController
{
	// The shop layout's `flow` (else its `steps` 1: `mode`, `list`, `quantity`, `result`): the shop goes through those steps
	// in order; Back goes a step back, and leaves from the first. Without either the two tabs as before.
	private string _shopStep = "";
	private int _shopChoice;
	private int _shopCount = 1;
	private bool _shopYes = true;
	// Time the `question` step has shown, for the layout's `question_ms`.
	private int _shopQuestionMs;
	// Time the `result` step has shown, for the layout's `result_ms`.
	private int _shopResultMs;
	// The last trade's outcome in the steps (the session's notice or refusal) and whether it went through.
	private string _shopResult = "";
	private bool _shopResultOk;
	// The page of the list shown under the shop layout's `page_rows`.
	private int _shopPage;
	// A sale back on the list (`sale_result` "list"): the list takes no press until the layout's `result_ms` has passed.
	private bool _shopSoldHold;
	// Time the `welcome`, `mode` or `confirm` step has shown, for the layout's `welcome_ms`, `mode_ms` and `confirm_wait_ms`.
	private int _shopStepMs;
	// The `mode` step came from the welcome: its choices wait for `mode_ms` (field `choices_ready`).
	private bool _shopModeFirst;

	private static readonly List<string> ShopStepsFlow = ["mode", "list", "quantity", "result"];

	private List<string> ShopFlow => Layout.Screen("shop").Flow ?? ShopStepsFlow;

	private bool ShopSteps => Layout.Screen("shop").Flow is not null || Ui.Param("shop", "steps", UiData(), 0) != 0;

	// A layout that shows `result_text` takes the trades' outcomes there instead of the notices.
	private bool ShopResultShown => Layout.Screen("shop").Reads("result_text");

	// The list's rows: the stock, or the bag (in the order things came into it under the shop layout's `bag_order`
	// "acquired", every copy a row under its `stack_rows` "single"), only the page shown under its `page_rows`.
	private List<InventoryEntry> ShopRows(ShopInfo shop)
	{
		List<InventoryEntry> rows = ShopAllRows(shop);
		return ShopPageRows > 0 ? [.. rows.Skip(_shopPage * ShopPageRows).Take(ShopPageRows)] : rows;
	}

	private List<InventoryEntry> ShopAllRows(ShopInfo shop)
	{
		if (_tab == 0)
		{
			return shop.Stock.ToList();
		}
		bool acquired = Ui.ParamText("shop", "bag_order", UiData(), "sort") == "acquired";
		List<InventoryEntry> bag = [.. _s.Inventory(acquired ? ItemSort.Acquired : ItemSort.Id).Where(i => i.Price >= 0)];
		return Ui.ParamText("shop", "stack_rows", UiData(), "stacked") == "single" ? [.. bag.SelectMany(i => Enumerable.Repeat(i, i.Count))] : bag;
	}

	// The shop layout's `page_rows` N (default 0, one scrolling list): the list goes in pages of N, Left and Right turn to
	// the page before or after (not past the first or last) with the cursor on its first row.
	private int ShopPageRows => Math.Max(0, Ui.Param("shop", "page_rows", UiData(), 0));

	private void ShopListReset()
	{
		_list.Reset();
		_shopPage = 0;
	}

	// Left or Right on a paged list: true when the page turned.
	private bool ShopTurnPage(ActionInput input, ShopInfo shop)
	{
		if (ShopPageRows <= 0)
		{
			return false;
		}
		int pages = Math.Max(1, (ShopAllRows(shop).Count + ShopPageRows - 1) / ShopPageRows);
		int turn = input.Pressed(GameAction.Right) ? 1 : input.Pressed(GameAction.Left) ? -1 : 0;
		if (turn == 0 || _shopPage + turn < 0 || _shopPage + turn >= pages)
		{
			return false;
		}
		_shopPage += turn;
		_list.Reset();
		_audio.PlayCue("cursor");
		return true;
	}

	// After a trade the page stays within the rows left.
	private void ShopClampPage(ShopInfo shop)
	{
		if (ShopPageRows > 0)
		{
			_shopPage = Math.Clamp(_shopPage, 0, Math.Max(0, (ShopAllRows(shop).Count - 1) / ShopPageRows));
		}
	}

	private int ShopPrice(ShopInfo shop, InventoryEntry entry) => _tab == 0 ? entry.Price : entry.Price * shop.SellPercent / 100;

	// The most of the row one trade may take: what the money buys (at least 1, so a refusal can show), or what is held.
	private int ShopMost(ShopInfo shop, InventoryEntry entry) =>
		Math.Clamp(_tab == 0 ? _s.WorldInfo().Money / Math.Max(1, entry.Price) : entry.Count, 1, 99);

	private void UpdateShop(int dtMs, ActionInput input)
	{
		ShopInfo? shop = _s.Shop();
		if (ShopSteps)
		{
			UpdateShopSteps(dtMs, input, shop);
			return;
		}
		if (input.Pressed(GameAction.PagePrev) || input.Pressed(GameAction.PageNext))
		{
			_tab = 1 - _tab;
			ShopListReset();
		}
		if (input.Back)
		{
			_keeperPoint = null;
			Report(_s.CloseMenu());
			return;
		}
		KeeperOpened(shop?.Id, "welcome");
		if (shop is null)
		{
			return;
		}
		if (ShopTurnPage(input, shop))
		{
			return;
		}
		var list = ShopRows(shop);
		_list.Move(input, list.Count);
		if (input.Confirm && list.Count > 0)
		{
			PsivResult traded = _tab == 0 ? _s.Buy(list[_list.Cursor].Id) : _s.Sell(list[_list.Cursor].Id);
			RememberTrade(shop, list[_list.Cursor], 1, traded);
			KeeperAnswered(traded);
			ShopReport(traded);
			ShopClampPage(shop);
		}
	}

	// A refusal to the layout's `result_text` when it shows one, else to the notices; a trade's own notice follows the
	// same way (TakeNotices).
	private void ShopReport(PsivResult traded)
	{
		_shopResult = "";
		_shopResultOk = traded.Ok;
		if (traded.Error is { } error && ShopResultShown)
		{
			_shopResult = Shown(error.Text);
			_log("notice: " + error.Text);
			_refused = true;
			return;
		}
		Report(traded);
	}

	// The step after or before `step` in the flow, null past either end.
	private string? ShopStepBy(string step, int by) =>
		ShopFlow.IndexOf(step) is var at and >= 0 && at + by >= 0 && at + by < ShopFlow.Count ? ShopFlow[at + by] : null;

	// The next of the steps that follow `step` among `wanted`, else null.
	private string? ShopNext(string step, params string[] wanted) =>
		ShopFlow.Skip(ShopFlow.IndexOf(step) + 1).FirstOrDefault(wanted.Contains);

	// The step a press goes to begins on that press's frame: its time toward a hold counts the frame (an original that
	// draws the line's first letter on the frame it reads the press), hurried as a held button hurries a keeper's line.
	private void ShopGo(string step, int dtMs = 0, ActionInput? input = null)
	{
		int pressMs = input is not { } held ? 0 : step == "confirm" ? dtMs : ShopTyped(dtMs, held);
		_shopModeFirst = step == "mode" && _shopStep == "welcome";
		_shopStep = step;
		_shopStepMs = pressMs;
		_keeperMoment = step switch { "quantity" or "question" or "confirm" => "confirm", "farewell" => "farewell", "mode" => "mode", _ => "welcome" };
		_shopQuestionMs = pressMs;
		_shopSoldHold = false;
		if (step == "farewell")
		{
			_shopResult = "";
		}
	}

	// A hold param of the shop layout, 0 without one: an expression that may read the keeper's line as `voice_line` and the
	// row's `tab`, `equipment` and `item_id`. `mode_ms` holds nothing while the step's line falls back to the welcome,
	// which has had its own hold.
	private int ShopHold(string param, ShopInfo shop, InventoryEntry? entry)
	{
		string line = ShopVoiceLine(shop, entry, _shopCount);
		if (param == "mode_ms" && _probeVoice.EndsWith(".welcome", StringComparison.Ordinal))
		{
			return 0;
		}
		return Ui.Param("shop", param, UiData().Set("voice_line", line).Set("tab", _tab).Set("equipment", entry?.IsEquipment ?? false).Set("item_id", entry?.Id ?? ""), 0);
	}

	// A frame's time toward the keeper's line holds: under the layout's `held_hurry` N (default 1) N times as much while
	// Confirm or Back is held, as an original that types faster while a button is down.
	private int ShopTyped(int dtMs, ActionInput input) =>
		input.Down(GameAction.Confirm) || input.Down(GameAction.Back) ? dtMs * Math.Max(1, Ui.Param("shop", "held_hurry", UiData(), 1)) : dtMs;

	// Whether the shop's keeper has a `mode` line of its own, ahead of the welcome its `mode` step falls back to (the
	// voice's keys first, then the library's, as `VoiceLine` looks them up).
	private bool ShopOwnModeLine(ShopInfo shop)
	{
		IEnumerable<string> prefixes = shop.Voice.Length > 0 ? [shop.Voice, "ui.shop"] : ["ui.shop"];
		foreach (string prefix in prefixes)
		{
			foreach (string moment in (string[])["mode", "welcome"])
			{
				string key = $"{prefix}.{moment}";
				if (_s.FormatText(key, []) != key)
				{
					return moment == "mode";
				}
			}
		}
		return false;
	}

	// The `mode` step's choices are up: not while the keeper's line that follows the welcome is held by `mode_ms`.
	private bool ShopChoicesReady(ShopInfo? shop, InventoryEntry? entry) =>
		_shopStep != "mode" || !_shopModeFirst || shop is null || _shopStepMs >= ShopHold("mode_ms", shop, entry);

	// Leaving: the farewell step when the flow has one, else the shop closes.
	private void ShopLeave()
	{
		if (_shopStep != "farewell" && ShopFlow.Contains("farewell"))
		{
			ShopGo("farewell");
			return;
		}
		_keeperPoint = null;
		Report(_s.CloseMenu());
	}

	// Back from a step: the interactive step before it (the list's choice of buying or selling, the list), else leaving.
	private void ShopBack(string step)
	{
		string? back = step switch
		{
			"quantity" or "question" or "confirm" or "result" => "list",
			"list" => ShopFlow.Contains("mode") ? "mode" : null,
			_ => null,
		};
		if (back is null)
		{
			ShopLeave();
		}
		else
		{
			ShopGo(back);
			// Back to the choice of buying or selling from the list, the keeper asks again; back to the list from the
			// question, the keeper's `declined` line.
			_keeperMoment = back == "mode" ? "again" : step is "question" or "confirm" ? "declined" : _keeperMoment;
		}
	}

	private void ShopTrade(ShopInfo shop, InventoryEntry entry, int count)
	{
		PsivResult traded = _tab == 0 ? _s.Buy(entry.Id, count) : _s.Sell(entry.Id, count);
		RememberTrade(shop, entry, count, traded);
		ShopClampPage(shop);
		// The shop layout's `sale_result` "list": a sale goes back to the list's first row with the keeper's thanks.
		if (_tab == 1 && traded.Ok && Ui.ParamText("shop", "sale_result", UiData(), "result") == "list")
		{
			ShopGo("list");
			ShopListReset();
			_shopSoldHold = true;
			_shopResultMs = 0;
		}
		else if (ShopFlow.Contains("result"))
		{
			_shopStep = "result";
			_shopResultMs = 0;
		}
		else
		{
			ShopGo("list");
		}
		KeeperAnswered(traded);
		ShopReport(traded);
	}

	private void UpdateShopSteps(int dtMs, ActionInput input, ShopInfo? shop)
	{
		if (shop is null || shop.Id != _keeperPoint)
		{
			_shopStep = ShopFlow[0];
			_shopChoice = 0;
			_shopStepMs = 0;
			_shopModeFirst = false;
		}
		KeeperOpened(shop?.Id, "welcome");
		if (shop is null)
		{
			return;
		}
		List<InventoryEntry> rows = ShopRows(shop);
		InventoryEntry? entry = rows.Count > 0 ? rows[Math.Clamp(_list.Cursor, 0, rows.Count - 1)] : null;
		switch (_shopStep)
		{
		// The welcome takes no press until the layout's `welcome_ms` (one meanwhile plays no cue, as at every hold below).
		// Under `welcome_auto_ms` a keeper with no `mode` line of its own takes none at all: the welcome goes on to the next
		// step by itself once that has passed.
		case "welcome":
			_shopStepMs += ShopTyped(dtMs, input);
			if (!ShopOwnModeLine(shop) && ShopHold("welcome_auto_ms", shop, entry) is int auto and > 0)
			{
				_silentPress = true;
				if (_shopStepMs >= auto)
				{
					ShopGo(ShopStepBy("welcome", 1) ?? "list");
				}
				break;
			}
			if (_shopStepMs < ShopHold("welcome_ms", shop, entry))
			{
				_silentPress = true;
				break;
			}
			if (input.Back)
			{
				ShopLeave();
			}
			else if (input.Confirm)
			{
				ShopGo(ShopStepBy("welcome", 1) ?? "list", dtMs, input);
			}
			break;
		// The choice of buying or selling takes no press until the layout's `mode_ms`.
		case "mode":
			_shopStepMs += ShopTyped(dtMs, input);
			if (_shopStepMs < ShopHold("mode_ms", shop, entry))
			{
				_silentPress = true;
				break;
			}
			if (input.Back)
			{
				ShopBack("mode");
				return;
			}
			if (input.Pressed(GameAction.Up) || input.Pressed(GameAction.Down))
			{
				_shopChoice = 1 - _shopChoice;
			}
			if (input.Confirm)
			{
				_tab = _shopChoice;
				ShopListReset();
				_shopStep = "list";
				_keeperMoment = "list";
			}
			break;
		case "list":
			if (input.Back)
			{
				ShopBack("list");
				return;
			}
			// A sale back on the list waits for the keeper's thanks (`result_ms`).
			if (_shopSoldHold)
			{
				_shopResultMs += ShopTyped(dtMs, input);
				if (_shopResultMs < ShopHold("result_ms", shop, entry))
				{
					return;
				}
				_shopSoldHold = false;
			}
			// Without a mode step the tab keys switch buying and selling, as on the tabs.
			if (!ShopFlow.Contains("mode") && (input.Pressed(GameAction.PagePrev) || input.Pressed(GameAction.PageNext)))
			{
				_tab = 1 - _tab;
				ShopListReset();
				return;
			}
			if (ShopTurnPage(input, shop))
			{
				return;
			}
			_list.Move(input, rows.Count);
			if (input.Confirm && rows.Count > 0)
			{
				_shopCount = 1;
				_shopYes = true;
				if (ShopNext("list", "quantity", "question", "confirm") is { } next)
				{
					ShopGo(next, dtMs, input);
				}
				else
				{
					ShopTrade(shop, rows[_list.Cursor], 1);
				}
			}
			break;
		case "quantity" or "question" or "confirm" when entry is null:
			_shopStep = "list";
			break;
		case "quantity":
			int most = ShopMost(shop, entry!);
			if (input.Back)
			{
				ShopBack("quantity");
				return;
			}
			int by = input.Pressed(GameAction.Right) || input.Pressed(GameAction.Up) ? 1 : input.Pressed(GameAction.Left) || input.Pressed(GameAction.Down) ? -1 : 0;
			_shopCount = (_shopCount - 1 + by + most) % most + 1;
			if (input.Confirm)
			{
				if (ShopNext("quantity", "question", "confirm") is { } next)
				{
					_shopYes = true;
					ShopGo(next, dtMs, input);
				}
				else
				{
					ShopTrade(shop, entry!, _shopCount);
				}
			}
			break;
		// The keeper's question alone: the YES/NO opens on the next Confirm, or by itself after the layout's `question_ms`;
		// under `question_press` "ignore" (with a `question_ms`) only by itself, Confirm and Back doing nothing meanwhile.
		case "question":
			_shopQuestionMs += ShopTyped(dtMs, input);
			// The param may read the question as `voice_line`, so the hold can follow its length.
			int hold = ShopHold("question_ms", shop, entry);
			bool presses = hold <= 0 || Ui.ParamText("shop", "question_press", UiData(), "advance") != "ignore";
			_silentPress = !presses;
			if (presses && input.Back)
			{
				ShopBack("question");
			}
			else if (presses && input.Confirm || hold > 0 && _shopQuestionMs >= hold)
			{
				_shopYes = true;
				_shopStep = "confirm";
				_shopStepMs = 0;
			}
			break;
		// The YES/NO takes no press until the layout's `confirm_wait_ms` after it opens (an original that draws the window
		// before it reads the pad).
		case "confirm":
			_shopStepMs += dtMs;
			if (_shopStepMs < ShopHold("confirm_wait_ms", shop, entry))
			{
				_silentPress = true;
				break;
			}
			if (input.Back || input.Confirm && !_shopYes)
			{
				ShopBack("confirm");
				return;
			}
			if (input.Pressed(GameAction.Up) || input.Pressed(GameAction.Down) || input.Pressed(GameAction.Left) || input.Pressed(GameAction.Right))
			{
				_shopYes = !_shopYes;
			}
			if (input.Confirm)
			{
				ShopTrade(shop, entry!, _shopCount);
			}
			break;
		// The outcome takes no Confirm or Back until the layout's `result_ms` (it may read the keeper's line as `voice_line`).
		case "result":
			_shopResultMs += ShopTyped(dtMs, input);
			int typing = ShopHold("result_ms", shop, entry);
			if ((input.Confirm || input.Back) && _shopResultMs >= typing)
			{
				ShopGo("list");
				_list.Move(input, ShopRows(shop).Count);
			}
			break;
		case "farewell":
			if (input.Confirm || input.Back)
			{
				_keeperPoint = null;
				Report(_s.CloseMenu());
			}
			break;
		}
	}

	private void DrawShop(IDrawSurface s, IDrawSurface t, Art art)
	{
		ShopInfo? shop = _s.Shop();
		KeeperOpened(shop?.Id, "welcome");
		UiContext ctx = UiData()
			.Set("backdrop", (UiSlot)((_, _, _, _) => DrawBackdrop(t, art, "shop")))
			.Set("title", shop is { Name.Length: > 0 } named ? named.Name : shop is { } open ? T(NameKind.ShopKind, (int)open.Kind) : T("ui.shop.title"))
			.Set("name", shop?.Name ?? "")
			.Set("open", shop is not null)
			.Set("tab", _tab)
			.Set("page", _shopPage)
			.Set("money_value", _s.WorldInfo().Money)
			.Set("keeper", shop is null ? -1 : Keeper(art, shop.Id));
		SetBag(ctx)
			.Set("voice_line", "");
		List<InventoryEntry> entries = shop is null ? [] : ShopRows(shop);
		if (shop is not null)
		{
			ctx.Set("tabs", new List<string> { T("ui.shop.buy"), T("ui.shop.sell") })
				.Set("money", T("ui.common.money", _s.WorldInfo().Money))
				.Set("stall", AreaTiles(art).Stall)
				.Set("hint", T("ui.shop.hint", Hint(GameAction.PagePrev), Hint(GameAction.PageNext), Hint(GameAction.Confirm), Hint(GameAction.Back)))
				.Set("toasts", (UiSlot)((x, y, _, _) => DrawToasts(t, x, y, right: true)));
		}
		ctx.Set("rows", entries.Select(i => CountFields(new UiContext(ctx).Set("text", i.Name).Set("price", ShopPrice(shop!, i)).Set("have", i.Count), "shop", i.Name, i.Count)).ToList())
			.Set("list", _list)
			.Set("compare", "")
			.Set("equipment", false)
			.Set("item_id", "")
			.Set("wear_members", new List<UiContext>());
		InventoryEntry? at = entries.Count > 0 ? entries[Math.Clamp(_list.Cursor, 0, entries.Count - 1)] : null;
		bool steps = ShopSteps;
		ctx.Set("voice_line", shop is null ? "" : ShopVoiceLine(shop, at, steps ? _shopCount : 1));
		// The mode step keeps the name the steps gave it.
		ctx.Set("step", !steps ? "tabs" : _shopStep == "mode" ? "choose" : _shopStep)
			.Set("flow_step", steps ? _shopStep : "")
			.Set("confirm_options", new List<string> { T("ui.confirm.yes"), T("ui.confirm.no") })
			.Set("confirm_cursor", _shopYes ? 0 : 1)
			.Set("choices", new List<string> { T("ui.shop.buy"), T("ui.shop.sell") })
			.Set("choice_cursor", _shopChoice)
			.Set("quantity", steps ? _shopCount : 1)
			.Set("quantity_max", shop is not null && at is not null ? ShopMost(shop, at) : 0)
			.Set("unit_price", shop is not null && at is not null ? ShopPrice(shop, at) : 0)
			.Set("total", shop is not null && at is not null ? ShopPrice(shop, at) * (steps ? _shopCount : 1) : 0)
			.Set("result_text", _shopResult)
			.Set("result_ok", _shopResultOk)
			.Set("choices_ready", ShopChoicesReady(shop, at))
			.Set("flow_ms", _shopStep == "question" ? _shopQuestionMs : _shopStep is "welcome" or "mode" or "confirm" ? _shopStepMs : 0);
		if (entries.Count > 0)
		{
			InventoryEntry selected = entries[Math.Clamp(_list.Cursor, 0, entries.Count - 1)];
			SetDescription(ctx, DescriptionOf(selected));
			ctx.Set("item_id", selected.Id);
			if (selected.IsEquipment)
			{
				ctx.Set("equipment", true).Set("wear_members", LookMembers(ctx, selected.Id));
			}
			if (selected.IsEquipment && LineupMembers().FirstOrDefault() is { } leader && _s.EquipPreview(leader.Id, selected.Id) is { } preview)
			{
				ctx.Set("compare", $"{BonusText(preview.Bonus)}   " + WearersText(preview.WearerNames));
			}
		}
		Ui.Draw("shop", s, t, ctx);
		if (entries.Count > 0)
		{
			_probeSelected = entries[_list.Cursor].Name;
		}
	}

	// The portrait the assets' `keepers` give a shop or rest point, -1 without one.
	private int Keeper(Art art, string point)
	{
		string? keeper = _assets?.Manifest.Keepers.GetValueOrDefault(point);
		_probeKeeper = keeper ?? "-";
		return keeper is null ? -1 : art.Portrait(keeper, keeper);
	}

	// The keeper the last shop or inn frame showed, `-` for none.
	private string _probeKeeper = "-";

	// The shop or rest point open and what its keeper says now: `welcome` (a shop opening), `mode` (the shop's choice of
	// buying or selling), `again` (that choice once more, back from the list), `list` (the list opened from that choice),
	// `declined` (back on the list from the question), `confirm` (a rest point opening), `thanks` after a trade,
	// `cannot_afford` after a refusal for money.
	private string? _keeperPoint;
	private string _keeperMoment = "welcome";

	private void KeeperOpened(string? point, string moment)
	{
		if (point != _keeperPoint)
		{
			_keeperPoint = point;
			_keeperMoment = moment;
		}
	}

	private void KeeperAnswered(PsivResult result) =>
		_keeperMoment = result.Ok ? "thanks" : result.Error!.Key == "game.refuse.no_money" ? "cannot_afford" : _keeperMoment;

	// The keeper's line, the first key the tables have of: VOICE.MOMENT_SIDE and VOICE.MOMENT when the point has a voice,
	// then ui.KIND.MOMENT_SIDE and ui.KIND.MOMENT. SIDE (`buy` or `sell`) is given for a shop's `confirm`, `thanks`, `list`
	// and `declined`. An inn's `decline` falls back to `farewell` under each prefix, a shop's `mode` to `welcome`, its
	// `again` and `list` to `mode` and then `welcome`, its `declined` to `welcome`.
	private string VoiceLine(string voice, string kind, string moment, string side, params object[] parameters)
	{
		string[] values = [.. parameters.Select(p => Convert.ToString(p, System.Globalization.CultureInfo.InvariantCulture) ?? "")];
		IEnumerable<string> prefixes = voice.Length > 0 ? [voice, $"ui.{kind}"] : [$"ui.{kind}"];
		foreach (string prefix in prefixes)
		{
			string[] keys = moment == "list" ? [$"{prefix}.list_{side}", $"{prefix}.list", $"{prefix}.mode", $"{prefix}.welcome"]
				: moment == "declined" ? [$"{prefix}.declined_{side}", $"{prefix}.declined", $"{prefix}.welcome"]
				: side.Length > 0 ? [$"{prefix}.{moment}_{side}", $"{prefix}.{moment}"] : moment == "decline" ? [$"{prefix}.decline", $"{prefix}.farewell"]
				: moment == "mode" ? [$"{prefix}.mode", $"{prefix}.welcome"] : moment == "again" ? [$"{prefix}.again", $"{prefix}.mode", $"{prefix}.welcome"]
				: [$"{prefix}.{moment}"];
			foreach (string key in keys)
			{
				if (_s.FormatText(key, values) is var text && text != key)
				{
					_probeVoice = key;
					return Shown(text);
				}
			}
		}
		moment = moment == "decline" ? "farewell" : moment is "mode" or "again" or "list" or "declined" ? "welcome" : moment;
		_probeVoice = $"ui.{kind}.{moment}";
		return T($"ui.{kind}.{moment}", parameters);
	}

	// A shop keeper's line, with {0} the shop's name (its kind word when the data names none), {1} the item's name, {2} the quantity, {3} the total price and
	// {4} the price of one: after a trade those of the trade, while confirming those of the row and count chosen, empty
	// when there are none (the welcome).
	private string ShopVoiceLine(ShopInfo shop, InventoryEntry? at, int count)
	{
		string side = _keeperMoment is "confirm" or "thanks" or "list" or "declined" ? (_tab == 0 ? "buy" : "sell") : "";
		string name = shop.Name.Length > 0 ? shop.Name : T(NameKind.ShopKind, (int)shop.Kind);
		object[] values = _keeperMoment == "thanks" && _voiceTrade is { } traded ? [name, traded.Name, traded.Count, traded.Count * traded.Unit, traded.Unit]
			: _keeperMoment == "confirm" && at is not null ? [name, at.Name, count, ShopPrice(shop, at) * count, ShopPrice(shop, at)]
			: [name, "", "", "", ""];
		return VoiceLine(shop.Voice, "shop", _keeperMoment, side, values);
	}

	// The last trade, for the keeper's thanks: the item's name, the count and the price of one.
	private (string Name, int Count, int Unit)? _voiceTrade;

	private void RememberTrade(ShopInfo shop, InventoryEntry entry, int count, PsivResult traded) =>
		_voiceTrade = traded.Ok ? (entry.Name, count, ShopPrice(shop, entry)) : _voiceTrade;

	// The bag's slots (game.json `bag_slots`, R174) for the shop and the Items page: `bag_used` of `bag_slots`, and `bag` the
	// line to show, "" when the bag has no limit.
	private UiContext SetBag(UiContext ctx)
	{
		int slots = (_gameInfo ??= _s.GameInfo()).BagSlots;
		int used = _s.WorldInfo().BagUsed;
		return ctx.Set("bag_used", used).Set("bag_slots", slots).Set("bag", slots > 0 ? T("ui.common.bag", used, slots) : "");
	}

	// The text key of the keeper's line the last shop or inn frame showed.
	private string _probeVoice = "-";

	// The description fields of a highlighted row, at most two small lines; the session gives "" when the data has none.
	private UiContext SetDescription(UiContext ctx, string? text)
	{
		_probeDescription = string.IsNullOrEmpty(text) ? "-" : text;
		return ctx.Set("description", string.IsNullOrEmpty(text) ? T("ui.common.no_description") : text).Set("description_missing", string.IsNullOrEmpty(text));
	}
}
