using Microsoft.Xna.Framework;

using Psiv.Session;

namespace Psiv.Sample;

// The front layout's own parts: the members seen from behind making room for the command window, the backdrop's ground
// under the status strip, and the probes that read the strip, the ranks and what the windows cover.
public sealed partial class SampleController
{
	// The status strip's slots the `strip` probe reports, one per member of the largest party.
	private const int StripSlots = 5;

	private string _probeStrip = "-";
	private string _probeRanks = "-";
	private string _probeFigures = "-";
	private string _probeOverlaps = "-";
	private string _probeMarks = "none";
	private string _probeFlying = "none";

	// While the command window is open the members make room for it: the window goes beside the member choosing, toward
	// the screen's middle, and the members on that side step along past it, as close to their places as the screen allows,
	// so the window hides no one. `actor` is the member choosing, -1 with no window; `windowWidth` the laid-out window's.
	// Returns each member's middle; `windowX` the window's middle, or -1 when there is none.
	private static Dictionary<int, int> FrontMemberCenters(IReadOnlyList<Combatant> all, string vehicle, int actor, int windowWidth, StageRules rules, int screenWidth,
		out int windowX)
	{
		var members = all.Where(c => c.Side == Side.Party && c.Id != vehicle).Select(c => c.Index).ToList();
		Dictionary<int, int> centers = members.Select((index, slot) => (index, slot)).ToDictionary(m => m.index, m => rules.MemberX(m.slot));
		windowX = -1;
		if (!centers.ContainsKey(actor) || !rules.StepAside)
		{
			return centers;
		}
		int gap = rules.StepGap;
		// Left to right as the slots stand, whatever the marching order.
		var row = members.Select(m => (Key: m, Width: rules.PartySize, Pref: centers[m])).OrderBy(m => m.Pref).ToList();
		int at = row.FindIndex(m => m.Key == actor);
		bool right = centers[actor] <= screenWidth / 2;
		int windowPref = centers[actor] + (right ? 1 : -1) * (rules.PartySize / 2 + gap + windowWidth / 2);
		row.Insert(right ? at + 1 : at, (-1, windowWidth, windowPref));
		var x = row.Select(m => m.Pref).ToArray();
		for (int k = 0; k < row.Count; k++)
		{
			int least = k == 0 ? rules.StepMargin + row[k].Width / 2 : x[k - 1] + (row[k - 1].Width + row[k].Width) / 2 + gap;
			x[k] = Math.Max(x[k], least);
		}
		for (int k = row.Count - 1; k >= 0; k--)
		{
			int most = k == row.Count - 1 ? screenWidth - rules.StepMargin - row[k].Width / 2 : x[k + 1] - (row[k + 1].Width + row[k].Width) / 2 - gap;
			x[k] = Math.Min(x[k], most);
		}
		for (int k = 0; k < row.Count; k++)
		{
			if (row[k].Key < 0)
			{
				windowX = x[k];
			}
			else
			{
				centers[row[k].Key] = x[k];
			}
		}
		return centers;
	}

	// The backdrop over the stage, `height` tall, its ground (below 62% of its height, past the generated horizon's shadow)
	// drawn again, `ground` tall, under it down to the screen's bottom, so the members stand on ground.
	private void DrawFrontBackdrop(IDrawSurface s, int backdrop, Point jolt, int height, int ground)
	{
		if (DrawExtendedBackdrop(s, backdrop, jolt, height))
		{
			return;
		}
		s.Image(backdrop, jolt.X - 8, jolt.Y - 8, s.Width + 16, height, Color.White);
		int bottom = height - 8;
		// A logical screen no taller than the backdrop has no ground left to draw under it.
		if (s.Height <= bottom)
		{
			return;
		}
		s.Clip(0, bottom, s.Width, s.Height - bottom);
		s.Image(backdrop, jolt.X - 8, jolt.Y + bottom - ground * 62 / 100, s.Width + 16, ground, Color.White);
		s.Unclip();
	}

	// In a frame larger than the layout's own (fill window) the backdrop keeps the size it has in that layout, at the
	// frame's bottom, instead of stretching with the window: the frame's extra width takes mirrored copies of it, so the
	// bricks and floor tiles meet, and its extra height takes the wall's bright rows repeated. False in a frame no larger.
	private bool DrawExtendedBackdrop(IDrawSurface s, int backdrop, Point jolt, int height)
	{
		UiStyles st = Layout.Styles;
		int extraW = Math.Max(0, s.Width - st.Width), extraH = Math.Max(0, s.Height - st.Height);
		if (extraW == 0 && extraH == 0)
		{
			return false;
		}
		int bandW = st.Width + 16, bandH = height - extraH;
		int top = jolt.Y - 8 + extraH, left = jolt.X - 8 + extraW / 2;
		// The wall's bright rows, past the picture's dark top and short of the horizon's shade, stacked up to the frame's top.
		(int sourceW, int sourceH) = s.ImageSize(backdrop);
		int wallSource = Math.Max(1, sourceH * 19 / 100), wallFrom = sourceH * 8 / 100, wallH = Math.Max(1, bandH * wallSource / sourceH);
		for (int y = top - wallH; y > -wallH; y -= wallH)
		{
			s.ImagePart(backdrop, 0, wallFrom, sourceW, wallSource, jolt.X - 8, y, s.Width + 16, wallH, Color.White);
		}
		for (int k = -(left + bandW - 1) / bandW; left + k * bandW < s.Width; k++)
		{
			s.ImageEx(backdrop, left + k * bandW, top, bandW, bandH, Color.White, flipX: k % 2 != 0);
		}
		return true;
	}

	// The strip's slots in marching order, `-` for one without a member, and the vehicle's plate.
	private static string StripProbe(List<UiContext> members, List<UiContext> ride)
	{
		static string Marked(UiContext m) => $"{m.Get("name")}{((bool)m.Get("acting")! ? " acting" : "")}{((bool)m.Get("hit")! ? " hit" : "")}";
		return string.Join(" | ", Enumerable.Range(0, StripSlots).Select(slot => slot < members.Count ? Marked(members[slot]) : "-").Concat(ride.Select(m => "vehicle " + Marked(m))));
	}

	// What covers the enemies' labels or the visible part of a party figure: the command window with its title plate, the
	// description, the keys' line and the action's name plate, as the layout placed them.
	private void FrontProbes(IDrawSurface s, IReadOnlyList<Combatant> all, Dictionary<int, Rectangle> bodies, Dictionary<string, Rectangle> labels, string screen, UiContext ui)
	{
		var covers = new List<(string Name, Rectangle Box)>();
		if (Ui.WindowRect(screen, "command", s, ui) is { } command)
		{
			// The window's title plate stands 14 above it.
			covers.Add(("command window", new Rectangle(command.X, command.Y - 14, command.Width, command.Height + 14)));
		}
		if (Ui.WindowRect(screen, "description", s, ui) is { } description)
		{
			covers.Add(("description", description));
		}
		if (Ui.WindowRect(screen, "keys", s, ui) is { } keys)
		{
			covers.Add(("keys", keys));
		}
		Rectangle? strip = Ui.WindowRect(screen, "strip", s, ui);
		var targets = labels.Select(l => (Name: l.Key + " label", Box: l.Value)).ToList();
		foreach (int i in bodies.Keys.Where(i => i < all.Count && all[i].Side == Side.Party).Order())
		{
			// The figure as far as it is on the screen and, where the strip stands across its lower part, above the strip.
			Rectangle shows = Rectangle.Intersect(bodies[i], new Rectangle(0, 0, s.Width, s.Height));
			if (strip is { } st && st.Intersects(shows) && st.Bottom >= shows.Bottom)
			{
				shows.Height = Math.Max(0, st.Y - shows.Y);
			}
			targets.Add((all[i].Name, shows));
		}
		if (Ui.WindowRect(screen, "name_plate", s, ui) is { } plate)
		{
			covers.Add(("name plate", plate));
		}
		var overlaps = covers.SelectMany(c => targets.Where(t => c.Box.Intersects(t.Box)).Select(t => $"{c.Name} over {t.Name}")).ToList();
		_probeOverlaps = overlaps.Count == 0 ? "none" : string.Join(", ", overlaps);
		int enemies = Math.Max(1, _show.Slots);
		_probeRanks = enemies <= Ui.Param(screen, "enemy_row_max", ui, 0) ? enemies.ToString(System.Globalization.CultureInfo.InvariantCulture) : $"{(enemies + 1) / 2}+{enemies / 2}";
	}

	// The front layout's probes, `-` while the side layout draws the battle.
	private string FrontState(string key) => _stageLayout != BattleLayout.Front && key is "strip" or "ranks" or "overlaps" ? "-" : key switch
	{
		"battlelayout" => BattlePresentation.NameOf(StageLayout()),
		"strip" => _probeStrip,
		"ranks" => _probeRanks,
		"figures" => _probeFigures,
		"overlaps" => _probeOverlaps,
		"marks" => _probeMarks,
		"flying" => _probeFlying,
		_ => "?",
	};
}
