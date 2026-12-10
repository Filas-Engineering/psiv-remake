using Microsoft.Xna.Framework;

using Psiv.Session;

namespace Psiv.Sample;

public sealed partial class SampleController
{
	private enum BattleSky { None, Rain, Snow, Dust, Spray }

	// Rain on the open field, snow on one field in five, dust in a dungeon, spray aboard. A town stays clear.
	private static BattleSky SkyFor(AreaKind kind, string areaId)
	{
		switch (kind)
		{
			case AreaKind.Town:
				return BattleSky.None;
			case AreaKind.Dungeon:
				return BattleSky.Dust;
			case AreaKind.Vessel:
				return BattleSky.Spray;
			case AreaKind.Field:
				uint hash = 2166136261;
				foreach (char c in areaId)
				{
					hash = (hash ^ c) * 16777619;
				}
				return hash % 5 == 0 ? BattleSky.Snow : BattleSky.Rain;
			default:
				return BattleSky.Rain;
		}
	}

	private void DrawBattleWeather(IDrawSurface s, int bottom, bool inFront)
	{
		if (!_bindings.BattleWeather)
		{
			return;
		}
		FieldInfo? field = _s.FieldInfo();
		BattleSky sky = SkyFor(field?.AreaKind ?? AreaKind.Field, field?.AreaId ?? "");
		if (sky == BattleSky.None || bottom < 8 || s.Width < 8)
		{
			return;
		}
		int age = Math.Max(0, _clockMs - _backdropStartMs);
		int count = inFront ? 22 : sky == BattleSky.Dust ? 28 : 56;
		for (int i = 0; i < count; i++)
		{
			int seed = i * 97 + (inFront ? 500 : 0);
			int fall = sky switch
			{
				BattleSky.Snow => 32,
				BattleSky.Dust => 16,
				BattleSky.Spray => 48,
				_ => 72,
			};
			int travel = (age + seed * 13) / fall;
			int x = (seed * 17 + (sky == BattleSky.Rain ? travel * 3 : 0)) % s.Width;
			int y = (seed * 11 + travel * 5) % bottom;
			switch (sky)
			{
				case BattleSky.Snow:
					s.Fill(x, y, inFront ? 5 : 4, inFront ? 5 : 4, new Color(244, 250, 255) * (inFront ? 0.9f : 1f));
					break;
				case BattleSky.Dust:
					s.Fill(x, y, 3, 3, new Color(196, 184, 160) * 0.65f);
					break;
				case BattleSky.Spray:
					s.Fill(x, y, 10, 3, new Color(220, 236, 250) * 0.75f);
					break;
				case BattleSky.Rain:
				case BattleSky.None:
					s.Fill(x, y, 3, inFront ? 22 : 16, new Color(210, 228, 248) * (inFront ? 0.7f : 0.9f));
					break;
				default:
					s.Fill(x, y, 3, 16, new Color(210, 228, 248) * 0.85f);
					break;
			}
		}
	}

	private void DrawBattleFog(IDrawSurface s, int bottom)
	{
		if (!_bindings.BattleFog || bottom < 16)
		{
			return;
		}
		int band = Math.Max(10, bottom / 18);
		int y = bottom * 58 / 100 + (int)(4 * MathF.Sin(_clockMs / 1100f));
		y = Math.Clamp(y, 0, Math.Max(0, s.Height - band));
		s.Fill(0, y, s.Width, band, new Color(176, 196, 214) * 0.22f);
	}

	// A short burst at the figure as the damage number appears. `age` is the step clock since the hit was released.
	private static void DrawHitSparks(IDrawSurface s, Rectangle at, long age, bool critical, int salt)
	{
		long frames = age / BattleClock.Frame;
		if (frames < 0)
		{
			frames = 0;
		}
		if (frames > 12)
		{
			return;
		}
		float life = 1f - frames / 12f;
		int n = critical ? 10 : 7;
		int cx = at.Center.X, cy = at.Y + at.Height / 3;
		for (int i = 0; i < n; i++)
		{
			double angle = (i + salt % 3) * (Math.PI * 2 / n);
			int reach = (int)((critical ? 40 : 26) * (0.45f + 0.55f * life));
			int x = cx + (int)(Math.Cos(angle) * reach);
			int y = cy + (int)(Math.Sin(angle) * reach * 0.7);
			int size = critical ? 8 : 6;
			Color spark = (critical ? new Color(255, 196, 64) : new Color(255, 236, 160)) * life;
			s.Fill(x, y, size, size, spark);
			s.Fill((x + cx) / 2, (y + cy) / 2, size / 2, size / 2, spark);
		}
	}
}
