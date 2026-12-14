using System.Globalization;

using Microsoft.Xna.Framework.Input;

using Psiv.Session;

namespace Psiv.Sample;

// The sample's own words come from the game's text tables (keys under ui.), in the profile's text language.
public sealed partial class SampleController
{
	// Keys with a word for a name; letters, digits and function keys show as themselves, and other keys by their MonoGame name.
	private static readonly HashSet<Keys> NamedKeys =
	[
		Keys.Back, Keys.Delete, Keys.Down, Keys.End, Keys.Enter, Keys.Escape, Keys.Home, Keys.Insert, Keys.Left, Keys.LeftAlt, Keys.LeftControl,
		Keys.LeftShift, Keys.PageDown, Keys.PageUp, Keys.Right, Keys.RightAlt, Keys.RightControl, Keys.RightShift, Keys.Space, Keys.Tab, Keys.Up,
	];

	// Called with each key the text table of the profile's language lacks; the key itself is shown in its place.
	public Action<string>? MissingText { get; set; }

	// The bitmap font the surface was given last, null when none (a run without bitmap fonts never gives one).
	private BitmapFont? _bitmapFont;
	// The dialogue box's lines as the last frame wrapped them: how many, and each one's measured width.
	private string _probeWrapped = "-";

	// Text in the asset directory's bitmap font for the text language and `role` from now on, if it gives one. Given every
	// time once a font was in use, since the developer previewer draws through the same surface with its own.
	private void UseTextRole(IDrawSurface s, TextRole role)
	{
		BitmapFont? font = _art?.BitmapFontFor(_s.Profile().TextLanguage, role);
		if (font is not null || _bitmapFont is not null)
		{
			s.UseBitmapFont(font);
		}
		_bitmapFont = font;
	}

	// The step from one line of wrapped text to the next at a text size: the bitmap font's line height when one draws the
	// text, else the sample's own.
	private int LineStep(int size) => _bitmapFont?.LineStep((int)MathF.Round(size * _scale)) ?? Px(Style.LineHeight);

	// The bitmap font for each role in the text language, as `ROLE FILE` or `ROLE -`; the hint only when it has a font
	// other than the menu's.
	private string BitmapFontProbe() => string.Join(", ", Enum.GetValues<TextRole>()
		.Where(r => r switch
		{
			TextRole.Hint => _art?.BitmapFontFor(_s.Profile().TextLanguage, r) != _art?.BitmapFontFor(_s.Profile().TextLanguage, TextRole.Menu),
			TextRole.Narration => _art?.BitmapFontFor(_s.Profile().TextLanguage, r) != _art?.BitmapFontFor(_s.Profile().TextLanguage, TextRole.Dialogue),
			_ => true,
		})
		.Select(r => $"{Snake(r.ToString())} {_art?.BitmapFontFor(_s.Profile().TextLanguage, r)?.Key ?? "-"}"));

	// Text from the game's tables as a screen other than the dialogue box shows it: control tags acted on as the text log
	// does (a `{var:...}` filled with its value, presentation tags dropped, a `{name}` token the glossary lacks kept as
	// written), the pages joined by a space. ShownPages keeps each `{page}`'s text apart, and ShownTagPages each page's tags
	// with it, at their places in the trimmed text.
	private string Shown(string text) => text.Contains('{') ? string.Join(" ", ShownPages(text)) : text;

	private List<string> ShownPages(string text) => [.. ShownTagPages(text).Select(page => page.Text)];

	private List<DialoguePage> ShownTagPages(string text) => [.. Parse(text, null).Select(page =>
	{
		string trimmed = page.Text.Trim();
		int lead = page.Text.Length - page.Text.TrimStart().Length;
		return new DialoguePage(trimmed, [.. page.Tags.Select(tag => tag with { At = Math.Clamp(tag.At - lead, 0, trimmed.Length) })]);
	}).Where(page => page.Text.Length > 0)];

	private string T(string key, params object[] parameters)
	{
		string text = _s.FormatText(key, [.. parameters.Select(p => Convert.ToString(p, CultureInfo.InvariantCulture) ?? "")]);
		if (text == key && SampleWords.TryGetValue(key, out string? word))
		{
			return string.Format(CultureInfo.InvariantCulture, word, parameters);
		}
		if (text == key)
		{
			MissingText?.Invoke(key);
		}
		return text;
	}

	// The library's name of an enumeration value in the text language: Element 1 is heat, so ui.element.heat.
	private string T(NameKind kind, int value) => T($"ui.{Snake(kind.ToString())}.{GameSession.NameOf(kind, value)}");

	// A built-in element's word from the sample's table; an element the data declares by the game's own name for it.
	private string ElementText(Element element) => element <= Element.Holy ? T(NameKind.Element, (int)element)
		: _s.Elements().FirstOrDefault(e => e.Index == element)?.Name ?? element.ToString();

	private static string Snake(string name) => string.Concat(name.Select((c, i) => (i > 0 && char.IsUpper(c) ? "_" : "") + char.ToLowerInvariant(c)));

	private string KeyText(Keys key) => NamedKeys.Contains(key) ? T("ui.key." + Snake(key.ToString())) : Bindings.KeyName(key);

	private string ButtonText(Buttons button) => T("ui.button." + Snake(button.ToString()));

	private string ActionText(GameAction action) => T("ui.action." + Snake(action.ToString()));

	// The sample's words for keys the game's text tables do not carry: the field options' help, the credits screen, the
	// macro editor's auto play, fallback and option actions, the macro option values, the automatic and lost-turn step
	// statuses, a vehicle's grouped command rows, the title's empty erase list, the Items page's actions and discard, the full bag's find screen, the abilities page's line for a member who knows none, an item's own line for a use the field refuses, the system page picker's prompts, the battle's auto macro mark, macro
	// check, trouble and auto mode lines, the bag line, the auto mode settings, `dev rest` and `combo`, the camera
	// overlay's scene camera, the field menu list's open hint, the shop's and inn's farewell, and the travel messages. T
	// takes a table's own text for the key when it has one, else this English, without counting the key as missing.
	private static readonly Dictionary<string, string> SampleWords = new()
	{
		["ui.abilities.none.abilities"] = "{0} knows no abilities.",
		["ui.abilities.none.skills"] = "{0} knows no skills.",
		["ui.abilities.none.techniques"] = "{0} knows no techniques.",
		["ui.battle.auto_macro_row"] = "{0} (auto)",
		["ui.battle.seat.player1"] = "Player 1",
		["ui.battle.seat.player2"] = "Player 2",
		["ui.battle.command.options"] = "Options",
		["ui.battle.command.weapons"] = "Weapons",
		["ui.battle.log.auto_mode"] = "Auto-battle: {0} in trouble, {1} choices.",
		["ui.battle.log.auto_play"] = "Auto-battle plays {0} every round.",
		["ui.battle.log.trouble"] = "Trouble ({0}): {1}; automatic choice for {2}.",
		["ui.battle.log.trouble_nobody"] = "nobody",
		["ui.battle.macro_slot_empty"] = "- empty -",
		["ui.battle.macro_step_issue"] = "{0}: {1}",
		["ui.battle.macro_trouble"] = "This round would be in trouble.",
		["ui.battle.title.auto_policy"] = "Choices",
		["ui.battle.title.auto_trouble"] = "In trouble",
		["ui.common.bag"] = "Bag {0}/{1}",
		["ui.credits.hint"] = "{0} end the credits",
		["ui.dev.camera_scene"] = "scene at {0}",
		["ui.dev.camera_scene_back"] = "scene, back to the leader",
		["ui.dev.combo"] = "combination {0} leads the round",
		["ui.dev.rested"] = "rested: hit and technique points refilled",
		["ui.find.confirm_discard"] = "Throw away {0} to make room?",
		["ui.find.confirm_leave"] = "Leave {0} behind?",
		["ui.find.discard"] = "Throw away",
		["ui.find.found"] = "Found",
		["ui.find.keep"] = "{0} cannot be thrown away.",
		["ui.find.leave"] = "Leave it",
		["ui.find.left"] = "Left {0} behind.",
		["ui.find.prompt"] = "The bag is full. Throw something away, use the find, or leave it.",
		["ui.find.swapped"] = "Threw away {0} and took {1}.",
		["ui.find.to"] = "To whom?",
		["ui.find.use"] = "Use",
		["ui.find.used"] = "Used {0}.",
		["ui.find.used_bag"] = "Took {0}; {1} is used.",
		["ui.inn.farewell"] = "Safe travels.",
		["ui.items.action.discard"] = "Discard",
		["ui.items.action.look"] = "Look",
		["ui.items.action.use"] = "Use",
		["ui.items.discard_confirm"] = "Throw away {1} {0}?  {2} yes, {3} no",
		["ui.items.discard_count"] = "Throw away how many {0}?  {1} of {2}",
		["ui.macro_policy.default"] = "as the rules say",
		["ui.macro_policy.expected"] = "expected",
		["ui.macro_policy.power"] = "power",
		["ui.macro_recover_who.all"] = "everyone",
		["ui.macro_recover_who.default"] = "as the rules say",
		["ui.macro_recover_who.troubled"] = "those in trouble",
		["ui.macro_recover_who.uncovered"] = "those without a step",
		["ui.macro_step_status.automatic"] = "automatic",
		["ui.macro_step_status.lost_turn"] = "waiting (turn lost)",
		["ui.macro_trouble.continue"] = "continue",
		["ui.macro_trouble.default"] = "as the rules say",
		["ui.macro_trouble.recover"] = "recover",
		["ui.macro_trouble.stop"] = "stop",
		["ui.macro_unnamed.attack"] = "attack",
		["ui.macro_unnamed.auto"] = "automatic choice",
		["ui.macro_unnamed.default"] = "as the rules say",
		["ui.macro_unnamed.none"] = "nothing",
		["ui.macros.fallback_automatic"] = "Stuck steps: automatic choice",
		["ui.macros.fallback_basic"] = "Stuck steps: basic attack",
		["ui.macros.option.on_trouble"] = "In trouble: {0}",
		["ui.macros.option.policy"] = "Choices: {0}",
		["ui.macros.option.recover_who"] = "Recover: {0}",
		["ui.macros.option.unnamed"] = "Without a step: {0}",
		["ui.macros.options"] = "Options",
		["ui.macros.options_title"] = "The macro's options",
		["ui.macros.stop_auto_play"] = "Stop auto-battle playing it every round",
		["ui.macros.use_auto_play"] = "Auto-battle plays it every round",
		["ui.menu.hint.open"] = "{0} open",
		["ui.options.always_run_help"] = "Walk at running pace without holding Run; holding Run then walks.",
		["ui.options.auto_advance_prompt"] = "Should lines go on by themselves?",
		["ui.options.auto_policy"] = "Auto choices",
		["ui.options.auto_policy_help"] = "How auto-battle's automatic choices pick: by power, by the damage expected, or as the macro and rules say.",
		["ui.options.auto_policy_prompt"] = "How should auto-battle choose?",
		["ui.options.auto_trouble"] = "Auto in trouble",
		["ui.options.auto_trouble_help"] = "What auto-battle does in a round where a member has fallen or a step cannot run: go on, recover, or stop.",
		["ui.options.auto_trouble_prompt"] = "What should auto-battle do in trouble?",
		["ui.options.battle_speed_prompt"] = "How fast should battles play?",
		["ui.options.display"] = "Picture",
		["ui.options.display.auto"] = "Auto",
		["ui.options.display.crt"] = "Television",
		["ui.options.display.curved"] = "Curved TV",
		["ui.options.display.console"] = "Console",
		["ui.options.display.lcd"] = "LCD",
		["ui.options.display.monitor"] = "Monitor",
		["ui.options.display.off"] = "Sharp",
		["ui.options.display.smooth"] = "Smooth",
		["ui.options.display.soft"] = "Soft",
		["ui.options.display_help"] = "Sharp is the original pixels. Smooth rounds the pixel edges. Soft adds a glow. Television, Curved TV and Monitor add scan lines. Console blends the dither as a console on a television did. LCD is a handheld\u2019s pixel grid. Auto picks Television on a handheld and Sharp elsewhere.",
		["ui.options.display_strength"] = "Picture strength",
		["ui.options.display_strength_help"] = "How strong the picture look is: for Smooth, how wide the rounded edge is. Zero is the same as sharp.",
		["ui.options.window_mode"] = "Window mode",
		["ui.options.window_mode_window"] = "Windowed",
		["ui.options.window_mode_full"] = "Fullscreen",
		["ui.options.window_mode_help"] = "Windowed or borderless fullscreen. F11 switches too, and the choice is kept for next time.",
		["ui.enhancements.title"] = "Enhancements",
		["ui.options.hint_paged"] = "{0} page   {1}/{2} choose   {3}/{4} or {5} change   {6} back",
		["ui.options.hint_tabs"] = "{0}/{1} page   {2} settings   {3} back",
		["ui.options.page.audio"] = "Audio",
		["ui.options.page.controls"] = "Controls",
		["ui.options.page.display"] = "Display",
		["ui.options.page.effects"] = "Effects",
		["ui.options.page.game"] = "Game",
		["ui.options.page.play"] = "Play",
		["ui.options.page_help.audio"] = "Music, ambient sound and sound effects.",
		["ui.options.page_help.controls"] = "The keys and buttons for each action.",
		["ui.options.page_help.display"] = "The window, how the picture looks, and how a wide window is filled.",
		["ui.options.page_help.effects"] = "Small additions to the field and battles. All are off in the original.",
		["ui.options.page_help.game"] = "Text, battle pace, flashing, names, language and difficulty.",
		["ui.options.page_help.play"] = "Rumble, auto-battle and walking on the field.",
		["ui.pause.enhancements"] = "Enhancements",
		["ui.options.fill_zoom"] = "Fill zoom",
		["ui.options.fill_zoom_auto"] = "Auto",
		["ui.options.fill_zoom_help"] = "With fill window on, steps down from the largest whole-number scale: each shows more of the screen with smaller pixels.",
		["ui.options.edge_fill"] = "Extend map edges",
		["ui.options.edge_fill_help"] = "Repeats a map's edge tiles past its borders when the window shows more than the map. Off leaves them black.",
		["ui.options.fill_window"] = "Fill window",
		["ui.options.fill_window_help"] = "Shows more of the screen in a wide or tall window instead of leaving bars. Off keeps the original frame.",
		["ui.options.battle_fog"] = "Battle fog",
		["ui.options.battle_fog_help"] = "A drifting band of mist between the enemies and the party.",
		["ui.options.battle_weather"] = "Battle weather",
		["ui.options.battle_weather_help"] = "Rain or snow on the field, dust in a dungeon, spray aboard. Towns stay clear.",
		["ui.options.hit_sparks"] = "Hit sparks",
		["ui.options.hit_sparks_help"] = "A short burst of sparks where a hit lands.",
		["ui.options.rumble"] = "Rumble",
		["ui.options.rumble_help"] = "The gamepad rumbles when a hit lands. A phone vibrates instead. Off changes nothing on screen.",
		["ui.options.field_life"] = "Living world",
		["ui.options.field_life_help"] = "Water glints, tall narrow objects sway, and people standing still breathe. Off leaves the field as it was.",
		["ui.options.flashing_prompt"] = "How much flashing may the screen show?",
		["ui.options.interact_prompt_help"] = "Shows the key and a mark over what the leader can talk to, open or board.",
		["ui.options.text_size_prompt"] = "How large should text be?",
		["ui.options.text_speed_prompt"] = "How fast should text appear?",
		["ui.shop.farewell"] = "Come again.",
		["ui.title.erase_none"] = "No saves to erase.",
		["ui.travel.arrived"] = "The party arrives at {1}.",
		["ui.travel.leaving"] = "{0} carries the party to {1}.",
};

	private string AreaKindText(AreaKind kind) => T(NameKind.AreaKind, (int)kind);

	// A name pad's sizes from the screen's `pad_*` params, each left out at the built-in size.
	private PadMetrics Pad(string screen, UiContext ctx)
	{
		PadMetrics d = TextEntry.DefaultMetrics(Px);
		int P(string name, int fallback) => Ui.Param(screen, name, ctx, fallback);
		return new PadMetrics(P("pad_box_h", d.BoxH), P("pad_gap", d.Gap), P("pad_cell_w", d.CellW), P("pad_cell_h", d.CellH), P("pad_entry_size", d.EntrySize),
			P("pad_label_size", d.LabelSize), P("pad_text_x", d.TextX), P("pad_text_y", d.TextY), P("pad_label_y", d.LabelY));
	}

	private (string Space, string Erase, string Done) PadLabels() => (T("ui.name_pad.space"), T("ui.name_pad.erase"), T("ui.name_pad.done"));

	private string ListText(IEnumerable<string> items) => string.Join(T("ui.common.separator"), items);

	private string WearersText(IReadOnlyList<string> names) => T("ui.equip.can_wear", names.Count == 0 ? T("ui.equip.nobody") : ListText(names));

	private string MemberRow(Member m) => T("ui.menu.member_row", m.Name, m.Level, m.Hp, m.MaxHp, m.Tp, m.MaxTp);

	private string BindingsText(IEnumerable<string> names) => ListText(names) is { Length: > 0 } joined ? joined : "-";

	private string OnOffText(bool on) => T(on ? "ui.common.on" : "ui.common.off");
}
