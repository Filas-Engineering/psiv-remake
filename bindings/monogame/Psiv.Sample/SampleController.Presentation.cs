using Microsoft.Xna.Framework;

using Psiv.Session;

namespace Psiv.Sample;

public sealed partial class SampleController
{
	// Script actions play for their own length, held between these so the sample stays brisk.
	private const int ShortestAnimationMs = 150;
	private const int LongestAnimationMs = 600;

	// A presentation action being played: the session waits on it until FinishAction. Only an action the sample has
	// no picture for (`labeled`) slides its subject across the top.
	private sealed class Animation(PresentationAction action, int lengthMs, bool labeled = false)
	{
		public PresentationAction Action { get; } = action;
		public int LengthMs { get; } = lengthMs;
		public bool Labeled { get; } = labeled;
		public int ElapsedMs { get; set; }
		public float Progress => LengthMs == 0 ? 1f : Math.Clamp(ElapsedMs / (float)LengthMs, 0f, 1f);
	}

	private readonly List<Animation> _animations = [];
	// The screen's darkness after the last black or white fade, 0 to 1.
	private float _darkness;
	// The last black or white fade was to or from white (`fade ... white`), so the darkness is drawn white.
	private bool _fadeWhite;
	// The color a tint fade (`fade ... tint R G B`) adds over the scene and the darkness, and how much of it stands until
	// its own fade in or the next black or white fade.
	private Color _tint;
	private float _tintAmount;
	// The standing tint is a `map` one: the field adds it over the map's own pictures and not over what stands on them.
	private bool _tintMap;

	// A tint fade's color, how far it goes (`to`, 1 without it) and whether it is a `map` tint; null for a black or white
	// fade.
	private static (Color Color, float Peak, bool Map)? TintOf(PresentationAction a)
	{
		string[] w = a.Subject.Split(' ');
		return (w.Length == 4 || w.Length == 5 && w[4] == "map") && w[0] == "tint" && byte.TryParse(w[1], out byte r) && byte.TryParse(w[2], out byte g) && byte.TryParse(w[3], out byte b)
			? (new Color(r, g, b), a.Strength > 0 ? (float)a.Strength : 1f, w.Length == 5)
			: null;
	}

	// The labels sliding across the top, one per playing action that has no picture of its own.
	public IEnumerable<string> Labels => _animations.Where(a => a.Labeled).Select(a => LabelOf(a.Action));

	private static string LabelOf(PresentationAction a) => a.Subject.Length > 0 ? a.Subject : a.Description;

	private void Present(PresentationAction a, FieldView? view, List<string> lineup)
	{
		if (a.Phase == ActionPhase.Cancel)
		{
			_animations.RemoveAll(x => x.Action.Handle == a.Handle);
			_field.StopPose(a.Handle);
			EndSceneAction(a);
			_log($"action cancelled: {a.Handle}");
			return;
		}
		_log("action: " + a.Description + (a.Instant ? " (instant)" : ""));
		// Scenes, sound and warps have their own presentation; the length is what the event waits, 0 for done at once.
		int? ownMs = a.Type switch
		{
			ActionType.PanelShow or ActionType.PanelHide or ActionType.PanelClear or ActionType.CameraCut or ActionType.CameraMove or ActionType.Shake or ActionType.CameraTo
				or ActionType.CameraReset => PresentScene(a),
			ActionType.MusicPlay or ActionType.MusicStop or ActionType.MusicFade or ActionType.AmbientPlay or ActionType.AmbientStop or ActionType.Sound => PresentAudio(a),
			// The new area's banner shows the arrival; the session has already moved the party, and the field enters the
			// area now, before the step's later actions.
			ActionType.Warp => EnterArea(view, lineup),
			_ => null,
		};
		if (ownMs is { } own)
		{
			if (own == 0 || a.Instant)
			{
				if (!a.Instant)
				{
					_s.FinishAction(a.Handle);
				}
				return;
			}
			var animation = new Animation(a, own);
			_animations.Add(animation);
			FollowSceneAction(animation);
			return;
		}
		bool actor = view?.Actors.Any(x => x.Id == a.Subject) ?? false;
		// A visible enemy a script addresses by its reserved name (`enemy.<zone>.<n>`): its figure walks or waits.
		if (!actor && view?.Enemies.FirstOrDefault(e => e.Actor.Length > 0 && e.Actor == a.Subject) is { } enemy)
		{
			int enemyMs = a.Instant ? 0 : EnemyAction(a, enemy);
			if (!a.Instant && enemyMs == 0)
			{
				_s.FinishAction(a.Handle);
			}
			else if (!a.Instant)
			{
				_animations.Add(new Animation(a, enemyMs));
			}
			return;
		}
		// An actor outside the party's area, or an enemy no longer in the field, has nothing here to show, so its action is
		// done at once.
		if (!actor && (_actorIds.Contains(a.Subject) || IsEnemyActor(a.Subject)))
		{
			if (!a.Instant)
			{
				_s.FinishAction(a.Handle);
			}
			return;
		}
		// Any other subject is a party member, in the lineup or not. One outside it that a turn or pose finds without a
		// cell steps up next to the leader first.
		bool member = !actor && a.Subject.Length > 0;
		if (member && view is not null && a.Type is ActionType.Face or ActionType.Animate or ActionType.Place)
		{
			_field.Arrive(a.Subject, lineup, view);
		}
		int? spriteMs = view is null ? null : a.Type switch
		{
			ActionType.Move or ActionType.Place or ActionType.Face or ActionType.ShowActor or ActionType.HideActor when actor => ActorAction(a, view),
			ActionType.Move or ActionType.Place or ActionType.Face when member => MemberAction(a, view, lineup),
			ActionType.ShowActor or ActionType.HideActor when member => _field.HideMember(a.Subject, a.Type == ActionType.HideActor),
			ActionType.Animate when actor && LibraryAnimationMs(a, view) is int timed => timed,
			ActionType.Animate when member || actor => PoseAction(a),
			_ => null,
		};
		if (a.Instant)
		{
			EndAnimation(a);
			return;
		}
		if (spriteMs == 0)
		{
			_s.FinishAction(a.Handle);
			return;
		}
		if (spriteMs is { } length)
		{
			_animations.Add(new Animation(a, length));
			return;
		}
		if (a.Type is ActionType.FadeIn or ActionType.FadeOut && a.Seconds <= 0)
		{
			EndAnimation(a);
			_s.FinishAction(a.Handle);
			return;
		}
		if (a.Type is ActionType.FadeIn or ActionType.FadeOut)
		{
			_animations.Add(new Animation(a, Math.Clamp((int)(a.Seconds * 1000), ShortestAnimationMs, LongestAnimationMs)));
			return;
		}
		int labelLength = a.Type == ActionType.Move ? Math.Clamp((int)(a.Seconds * 1000), ShortestAnimationMs, LongestAnimationMs) : ShortestAnimationMs;
		_animations.Add(new Animation(a, labelLength, labeled: true));
	}

	private int EnterArea(FieldView? view, List<string> lineup)
	{
		if (view is not null)
		{
			// The followers' cells the warp gave them, so they are put down there and not glide in from the old ones.
			_field.SessionFollowers = _s.Followers();
			_field.EnterArea(view, lineup, warp: true);
		}
		return 0;
	}

	// Milliseconds per cell of a scripted walk: the area's step time, faster or slower with the move's speed.
	private int CellMs(PresentationAction a) => (int)(Math.Max(1, _s.FieldInfo()!.StepMs) / (a.Speed > 0 ? a.Speed : 1.0));

	// A script actor's move or turn plays on its sprite: the session already reports where it ends, and the sprite
	// walks there from where it was drawn. Null when the actor has not been drawn yet.
	private int? ActorAction(PresentationAction a, FieldView view)
	{
		FieldActor actor = view.Actors.First(x => x.Id == a.Subject);
		if (_field.ActorCell(actor.Id) is not { } from)
		{
			return null;
		}
		// A place puts the actor down at once.
		if (a.Type == ActionType.Place)
		{
			return 0;
		}
		// A show or hide with an animation the library times lasts as long as it plays.
		if (a.Type is ActionType.ShowActor or ActionType.HideActor && LibraryAnimationMs(a, view) is int transition)
		{
			return transition;
		}
		if (a.Type != ActionType.Move || a.Instant)
		{
			return ShortestAnimationMs;
		}
		// The sprite walks there a cell per step time, along the move's route when the record gives one; the event waits
		// until it arrives.
		int cellMs = CellMs(a);
		int cells = a.Route is { Count: > 1 } walked && walked[^1] == new RouteCell(actor.X, actor.Y) ? walked.Count - 1
			: Math.Abs(actor.X - from.X) + Math.Abs(actor.Y - from.Y);
		// Under sub_cell_moves a move that changes how far off its cell the actor stands lasts the part of a cell time its
		// exact distance is, the cells walked and the glide to the new nudge sharing it.
		(float nx, float ny) = (actor.NudgeX / 256f, actor.NudgeY / 256f);
		(float fx, float fy) = _field.ActorNudge(actor.Id);
		int totalMs = cells * cellMs;
		if ((nx, ny) != (fx, fy))
		{
			float exact = Math.Abs(actor.X + nx - from.X - fx) + Math.Abs(actor.Y + ny - from.Y - fy);
			totalMs = (int)MathF.Round(exact * cellMs);
			_field.NudgePace(actor.Id, totalMs);
			cellMs = cells > 0 ? Math.Max(1, totalMs / cells) : cellMs;
		}
		if (a.Route is { Count: > 1 } route && route[^1] == new RouteCell(actor.X, actor.Y))
		{
			_field.Route(actor.Id, route.Select(c => (c.X, c.Y)), cellMs);
		}
		else
		{
			_field.Pace(actor.Id, cellMs);
		}
		return totalMs > 0 ? totalMs : ShortestAnimationMs;
	}

	// A party member's move or turn is presentation the game does not keep (it keeps only the leader's cell, which a
	// script does not move), so the sample follows it: a move walks the member to the marker, position, actor or member,
	// shifted by its offset (with none of those, from its own cell), a turn faces it toward a marker, actor or member. Instant records (the rebuild after a skip or a restore) put the end state
	// up at once. Null when the target is not in the area.
	private int? MemberAction(PresentationAction a, FieldView view, List<string> lineup)
	{
		bool move = a.Type is ActionType.Move or ActionType.Place;
		(int X, int Y)? target = move && a.HasOffset && !a.HasPosition && a.Target.Length == 0 ? _field.MemberCell(a.Subject, lineup)
			: move && a.HasPosition
			? ((int)Math.Round(a.X, MidpointRounding.AwayFromZero), (int)Math.Round(a.Z, MidpointRounding.AwayFromZero))
			: a.Type == ActionType.Face && DirectionNamed(a.Target) is { } way && _field.MemberCell(a.Subject, lineup) is { } at ? StepFrom(at.X, at.Y, way)
			: view.Markers.FirstOrDefault(m => m.Name == a.Target) is { } marker ? (marker.X, marker.Y)
			: view.Actors.FirstOrDefault(x => x.Id == a.Target) is { } actor ? _field.ActorCell(actor.Id) ?? (actor.X, actor.Y)
			: _field.MemberCell(a.Target, lineup);
		if (target is not { } cell)
		{
			return null;
		}
		// Under sub_cell_moves a shift keeps its fraction of a cell, as the game keeps it for its actors: the member ends on
		// the cell its exact place rounds to (halves up) and stands off it by the rest. A move with no shift, a position or
		// a place puts it on a cell.
		(float X, float Y) nudge = default;
		bool subCell = move && (_gameInfo ??= _s.GameInfo()).SubCellMoves;
		(float X, float Y) fromNudge = subCell ? _field.MemberNudge(a.Subject) : default;
		if (subCell && a.Type == ActionType.Move && a.HasOffset)
		{
			bool own = !a.HasPosition && a.Target.Length == 0;
			(int, float) Exact(int c, float n, double off)
			{
				int steps = (int)Math.Round((c + n + off) * 256);
				int whole = (int)Math.Floor((steps + 128) / 256.0);
				return (whole, (steps - whole * 256) / 256f);
			}
			(int x, float nx) = Exact(cell.X, own ? fromNudge.X : 0f, a.OffsetX);
			(int y, float ny) = Exact(cell.Y, own ? fromNudge.Y : 0f, a.OffsetZ);
			(cell, nudge) = ((x, y), (nx, ny));
		}
		else if (move && a.HasOffset)
		{
			cell = (cell.X + (int)Math.Round(a.OffsetX, MidpointRounding.AwayFromZero), cell.Y + (int)Math.Round(a.OffsetZ, MidpointRounding.AwayFromZero));
		}
		if (a.Type == ActionType.Face)
		{
			_field.FaceMember(a.Subject, lineup, cell.X, cell.Y);
			return ShortestAnimationMs;
		}
		// A place puts the member down at once, turned the way it names.
		int cellMs = a.Instant || a.Type == ActionType.Place ? 0 : CellMs(a);
		int nudgeMs = 0;
		if (nudge != fromNudge && cellMs > 0 && _field.MemberCell(a.Subject, lineup) is { } start)
		{
			// The move lasts the part of a cell time its exact distance is, the cells walked and the glide sharing it.
			int whole = Math.Abs(cell.X - start.X) + Math.Abs(cell.Y - start.Y);
			nudgeMs = (int)MathF.Round((Math.Abs(cell.X + nudge.X - start.X - fromNudge.X) + Math.Abs(cell.Y + nudge.Y - start.Y - fromNudge.Y)) * cellMs);
			int moved = _field.MoveMember(a.Subject, lineup, cell.X, cell.Y, whole > 0 ? Math.Max(1, nudgeMs / whole) : cellMs, nudge, nudgeMs);
			return moved > 0 || nudgeMs > 0 ? Math.Max(nudgeMs, 1) : ShortestAnimationMs;
		}
		int cells = _field.MoveMember(a.Subject, lineup, cell.X, cell.Y, cellMs, nudge);
		if (a.Type == ActionType.Place)
		{
			if (DirectionNamed(a.Facing) is { } placed)
			{
				(int px, int py) = StepFrom(cell.X, cell.Y, placed);
				_field.FaceMember(a.Subject, lineup, px, py);
			}
			return 0;
		}
		return cells > 0 ? cells * cellMs : ShortestAnimationMs;
	}

	private static Direction? DirectionNamed(string name) => name switch
	{
		"north" => Direction.North,
		"east" => Direction.East,
		"south" => Direction.South,
		"west" => Direction.West,
		_ => null,
	};

	private static bool IsEnemyActor(string subject) => subject.StartsWith("enemy.", StringComparison.Ordinal);

	// How long an actor's `anim`, or its `show` or `hide` with an animation, plays when the library times it: the
	// milliseconds left of the animation FieldActor reports (a standard animation's own length, or the data's seconds).
	// Null when the library plays none by that name, which leaves it to the sample's own poses.
	private static int? LibraryAnimationMs(PresentationAction a, FieldView view) =>
		view.Actors.FirstOrDefault(x => x.Id == a.Subject) is { } actor && a.Target.Length > 0 && actor.Animation == a.Target && actor.AnimationTotalMs > 0
			? Math.Max(0, actor.AnimationMs) : null;

	// A visible enemy's move walks its figure along the record's route a cell per step time; a turn, an `anim` and the
	// rest are presentation the sample shows only by waiting their length.
	private int EnemyAction(PresentationAction a, FieldEnemy enemy)
	{
		if (a.Type == ActionType.Move && a.Route is { Count: > 1 } route)
		{
			int cellMs = CellMs(a);
			_field.WalkEnemy(enemy.Id, route.Select(c => (c.X, c.Y)), cellMs);
			return (route.Count - 1) * cellMs;
		}
		return a.Type switch
		{
			ActionType.Place or ActionType.Move => 0,
			ActionType.Animate => Math.Clamp((int)(Math.Max(a.Duration, a.Seconds) * 1000), ShortestAnimationMs, LongestAnimationMs),
			_ => ShortestAnimationMs,
		};
	}

	// An `anim` plays a pose on the person. A looping one repeats until another pose replaces it or the scene ends,
	// and is done as soon as it starts, as the script format says; the event waits for one play of any other.
	private int PoseAction(PresentationAction a)
	{
		if (_art is not null && _art.FromFile("character:" + a.Subject) && _art.SheetPose(a.Subject, a.Target) is null)
		{
			MissingPose("character:" + a.Subject, a.Target, "the standing frame plays");
		}
		_field.StartPose(a.Subject, a.Target, a.Handle, _clockMs, a.Loop);
		return a.Loop ? 0 : _art?.PoseLengthMs(a.Subject, a.Target) ?? Art.PoseLengthMs(Art.PoseFor(a.Target));
	}

	// A pose a sheet or figure from the asset directory lacks, which the check cannot know before it plays: one transcript
	// line per picture and pose.
	private readonly HashSet<string> _missingPoses = [];

	private void MissingPose(string key, string pose, string instead)
	{
		if (_missingPoses.Add($"{key} {pose}"))
		{
			_log($"pose: {key} has no pose '{pose}': {instead}");
		}
	}

	// The end state of an action, for one that finished or was put up at once.
	private void EndAnimation(PresentationAction a)
	{
		if (a.Type is ActionType.FadeOut or ActionType.FadeIn && TintOf(a) is { } tint)
		{
			// A tint stands on its own, over whatever black or white the fades before it left.
			_tint = tint.Color;
			_tintAmount = a.Type == ActionType.FadeOut ? tint.Peak : 0f;
			_tintMap = tint.Map;
		}
		else if (a.Type is ActionType.FadeOut or ActionType.FadeIn)
		{
			_darkness = a.Type == ActionType.FadeOut ? 1f : 0f;
			_fadeWhite = a.Subject == "white";
			// A black or white fade takes a standing tint away over its time.
			_tintAmount = 0f;
		}
	}

	private void AdvanceAnimations(int dtMs)
	{
		for (int i = 0; i < _animations.Count; i++)
		{
			Animation animation = _animations[i];
			animation.ElapsedMs += dtMs;
			if (animation.ElapsedMs >= animation.LengthMs)
			{
				EndAnimation(animation.Action);
				EndSceneAction(animation.Action);
				_s.FinishAction(animation.Action.Handle);
				_animations.RemoveAt(i--);
			}
		}
	}

	// How dark the scripts' black and white fades leave the screen now, 0 to 1.
	private float Darkness(out bool white)
	{
		float darkness = _darkness;
		white = _fadeWhite;
		foreach (Animation a in _animations)
		{
			if (a.Action.Type is ActionType.FadeIn or ActionType.FadeOut && TintOf(a.Action) is null)
			{
				bool nextWhite = a.Action.Subject == "white";
				darkness = a.Action.Type == ActionType.FadeIn
					? 1f - a.Progress
					: nextWhite == white ? MathF.Max(darkness, a.Progress) : a.Progress;
				white = nextWhite;
			}
		}
		return darkness;
	}

	// How much of a tint the scripts' tint fades add now, 0 to 1 of its color, and whether it is a `map` tint.
	private float Tint(out Color color, out bool map)
	{
		float amount = _tintAmount;
		color = _tint;
		map = _tintMap;
		foreach (Animation a in _animations)
		{
			if (a.Action.Type is ActionType.FadeIn or ActionType.FadeOut && TintOf(a.Action) is { } tint)
			{
				amount = (a.Action.Type == ActionType.FadeIn ? 1f - a.Progress : a.Progress) * tint.Peak;
				color = tint.Color;
				map = tint.Map;
			}
			else if (a.Action.Type is ActionType.FadeIn or ActionType.FadeOut)
			{
				amount = _tintAmount * (1f - a.Progress);
			}
		}
		return amount;
	}

	// The fade's black, once a frame: over the scene and its panels, under the dialogue box, the name entry and the text
	// log, which call this before they draw; else, from DrawAnimations, over everything.
	private bool _darknessDrawn;
	// The `darkness` probe: how dark the last frame's fade drew, the tint it added (`tint R G B AMOUNT`) and what they lay
	// under, `none` without either.
	private string _probeDarkness = "none";

	private void DrawDarkness(IDrawSurface s, string under = "nothing")
	{
		if (!_darknessDrawn)
		{
			float darkness = Darkness(out bool white);
			if (darkness > 0f)
			{
				s.Fill(0, 0, s.Width, s.Height, (white ? Color.White : Color.Black) * darkness);
			}
			float tint = Tint(out Color tintColor, out bool tintMap);
			// A `map` tint the field drew over its map pictures this frame is not added again over everything.
			if (tint > 0f && !(tintMap && _mapTintDrawn))
			{
				// Alpha 0 adds the color (the surfaces blend premultiplied): each channel rises, clipped at full.
				Color add = tintColor * tint;
				s.Fill(0, 0, s.Width, s.Height, new Color(add.R, add.G, add.B, (byte)0));
			}
			System.Globalization.CultureInfo inv = System.Globalization.CultureInfo.InvariantCulture;
			List<string> parts = [];
			if (darkness > 0f)
			{
				parts.Add($"{darkness.ToString("0.00", inv)}{(white ? " white" : "")}");
			}
			if (tint > 0f)
			{
				parts.Add($"tint {tintColor.R} {tintColor.G} {tintColor.B} {tint.ToString("0.00", inv)}{(tintMap ? " map" : "")}");
			}
			_probeDarkness = parts.Count > 0 ? $"{string.Join(" and ", parts)} under {under}" : "none";
		}
		_darknessDrawn = true;
	}

	private void DrawAnimations(IDrawSurface s)
	{
		foreach (Animation a in _animations)
		{
			switch (a.Action.Type)
			{
			case var _ when a.Labeled:
				string label = LabelOf(a.Action);
				int x = 20 + (int)((s.Width - s.Measure(label, Style.Small) - 64) * a.Progress);
				Style.Plate(s, label, x, 52, Style.Accent);
				break;
			}
		}
		// A battle takes the screen: a script's fade left on as it starts does not cover it.
		if (Screen != Screen.Battle)
		{
			DrawDarkness(s);
		}
		else if (!_darknessDrawn)
		{
			_probeDarkness = "none";
		}
		_darknessDrawn = false;
		_mapTintDrawn = false;
	}

	// The field drew this frame's `map` tint over the map's own pictures (FieldRenderer.MapTint).
	private bool _mapTintDrawn;

	// The color the field adds over the map's own pictures this frame for a `map` tint (alpha 0: additive), null for none.
	private Color? MapTintNow()
	{
		float tint = Tint(out Color color, out bool map);
		if (!map || tint <= 0f)
		{
			return null;
		}
		Color add = color * tint;
		return new Color(add.R, add.G, add.B, (byte)0);
	}
}
