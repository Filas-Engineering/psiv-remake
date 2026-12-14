using Microsoft.Xna.Framework;
using Microsoft.Xna.Framework.Graphics;

namespace Psiv.Sample;

// How the window presents the frame. The logical picture is unchanged; this only runs on the blit to the window.
public enum DisplayLook { Auto, Off, Soft, Crt, Lcd, Smooth, Curved, Monitor, Console }

// Auto picks from the machine: a television look on a handheld, sharp pixels on a desktop or a phone.
public static class DisplayDevices
{
	// Set by the browser host before the first frame. Empty on the desktop, which reads the environment.
	public static string Hint { get; set; } = "";

	public static string Kind()
	{
		if (Hint.Length > 0)
		{
			return Hint;
		}
		if (Environment.GetEnvironmentVariable("SteamDeck") == "1" || !string.IsNullOrEmpty(Environment.GetEnvironmentVariable("SteamOS")))
		{
			return "handheld";
		}
		return "desktop";
	}

	public static DisplayLook Resolve(DisplayLook chosen) => chosen != DisplayLook.Auto ? chosen : Kind() switch
	{
		"phone" => DisplayLook.Off,
		"handheld" => DisplayLook.Crt,
		_ => DisplayLook.Off,
	};

	public static string Name(DisplayLook look) => look switch
	{
		DisplayLook.Auto => "auto",
		DisplayLook.Off => "off",
		DisplayLook.Soft => "soft",
		DisplayLook.Crt => "crt",
		DisplayLook.Lcd => "lcd",
		DisplayLook.Smooth => "smooth",
		DisplayLook.Curved => "curved",
		DisplayLook.Monitor => "monitor",
		DisplayLook.Console => "console",
		_ => throw new ArgumentOutOfRangeException(nameof(look), look, null),
	};
}

// The window blit: sharp, smoothed pixel edges, a soft glow, a television picture or a light screen mask. The edge and
// television looks first enlarge the frame by whole steps with no blending (`Prescale`), so what the window's own scaling
// blends is the edge between two pixels, not their insides.
internal static class DisplayPresenter
{
	private const int Cols = 32;
	private const int Rows = 18;

	private static BasicEffect? _effect;
	private static RenderTarget2D? _pre;
	private static Effect? _looks;
	private static bool _looksTried;
	private static Texture2D? _scan;
	private static Texture2D? _mask;
	private static int _scanKey;
	private static int _maskKey;
	private static readonly short[] Indices = BuildIndices();

	private static readonly BlendState Multiply = new()
	{
		ColorBlendFunction = BlendFunction.Add,
		ColorSourceBlend = Blend.DestinationColor,
		ColorDestinationBlend = Blend.Zero,
		AlphaBlendFunction = BlendFunction.Add,
		AlphaSourceBlend = Blend.Zero,
		AlphaDestinationBlend = Blend.One,
	};

	public static void Present(GraphicsDevice device, SpriteBatch batch, Texture2D frame, Rectangle dest, Color tint, DisplayLook choice, int strength, bool point)
	{
		DisplayLook look = DisplayDevices.Resolve(choice);
		float amount = Math.Clamp(strength, 0, 100) / 100f;
		if (look == DisplayLook.Off || amount <= 0 || dest.Width < 2 || dest.Height < 2)
		{
			Plain(batch, frame, dest, tint, point);
			return;
		}
		switch (look)
		{
			case DisplayLook.Smooth:
				Smooth(device, batch, frame, dest, tint, amount);
				break;
			case DisplayLook.Soft:
				Soft(batch, frame, dest, tint, amount);
				break;
			case DisplayLook.Crt:
			case DisplayLook.Curved:
			case DisplayLook.Monitor:
			case DisplayLook.Console:
				if (Shaded(device, batch, frame, dest, tint, amount, look))
				{
					break;
				}
				Curve(device, Prescale(device, batch, frame, dest.Width / (float)frame.Width, ceiling: true, 1f), dest, tint, amount);
				Scanlines(device, batch, dest, frame.Height, amount);
				break;
			case DisplayLook.Lcd:
				if (Shaded(device, batch, frame, dest, tint, amount, look))
				{
					break;
				}
				Plain(batch, frame, dest, tint, point: true);
				Mask(device, batch, dest, amount);
				break;
			case DisplayLook.Auto:
			case DisplayLook.Off:
			default:
				Plain(batch, frame, dest, tint, point);
				break;
		}
	}

	public static void Dispose()
	{
		_effect?.Dispose();
		_pre?.Dispose();
		_pre = null;
		_looks?.Dispose();
		_looks = null;
		_looksTried = false;
		_scan?.Dispose();
		_mask?.Dispose();
		_effect = null;
		_scan = null;
		_mask = null;
	}

	private static void Plain(SpriteBatch batch, Texture2D frame, Rectangle dest, Color tint, bool point)
	{
		batch.Begin(samplerState: point ? SamplerState.PointClamp : SamplerState.LinearClamp);
		batch.Draw(frame, dest, tint);
		batch.End();
	}

	// The looks drawn through their pixel shaders (Shaders/Looks.fx, one technique each); false where the shader will not
	// load, and the fallbacks draw an approximation from plain draws.
	private static bool Shaded(GraphicsDevice device, SpriteBatch batch, Texture2D frame, Rectangle dest, Color tint, float amount, DisplayLook look)
	{
		if (!_looksTried)
		{
			_looksTried = true;
			try
			{
				using Stream? stream = typeof(DisplayPresenter).Assembly.GetManifestResourceStream("Shaders/Looks.mgfx");
				if (stream is not null)
				{
					using var bytes = new MemoryStream();
					stream.CopyTo(bytes);
					_looks = new Effect(device, bytes.ToArray());
				}
			}
			catch (Exception e) when (e is InvalidOperationException or NotSupportedException or IOException or ArgumentException)
			{
				Console.WriteLine("the picture shaders did not load: " + e.Message);
				_looks = null;
			}
		}
		if (_looks is null)
		{
			return false;
		}
		string technique = look switch
		{
			DisplayLook.Monitor => "Monitor",
			DisplayLook.Console => "Console",
			DisplayLook.Lcd => "Lcd",
			_ => "Tv",
		};
		bool curved = look == DisplayLook.Curved;
		_looks.CurrentTechnique = _looks.Techniques[technique];
		_looks.Parameters["Sizes"]?.SetValue(new Vector4(frame.Width, frame.Height, dest.Width, dest.Height));
		_looks.Parameters["Look"]?.SetValue(new Vector4(amount, curved ? 1f : 0f, 1f, curved ? 1f : 0.5f));
		batch.Begin(samplerState: SamplerState.PointClamp, blendState: BlendState.Opaque, effect: _looks);
		batch.Draw(frame, dest, tint);
		batch.End();
		return true;
	}

	// Edges smoothed to a fraction of a window pixel at any size: the strength sets how many window pixels an edge spans,
	// from none (whole-step, sharp) to the full width of one picture pixel (the window's plain linear scaling).
	private static void Smooth(GraphicsDevice device, SpriteBatch batch, Texture2D frame, Rectangle dest, Color tint, float amount)
	{
		float scale = dest.Width / (float)frame.Width;
		Texture2D source = Prescale(device, batch, frame, scale, ceiling: false, 1f - amount);
		Plain(batch, source, dest, tint, point: false);
	}

	// The frame enlarged by a whole factor with no blending: `reach` 1 aims at the window's size (the edge is then one
	// window pixel wide when the window is blended down from it), 0 leaves the frame as it is; in between, the
	// factor is scale to the power `reach`. Returns the frame itself when the factor would be 1.
	private static Texture2D Prescale(GraphicsDevice device, SpriteBatch batch, Texture2D frame, float scale, bool ceiling, float reach)
	{
		int cap = Math.Max(1, Math.Min(16, 8192 / Math.Max(1, Math.Max(frame.Width, frame.Height))));
		double wanted = scale <= 1f ? 1 : Math.Pow(scale, reach);
		int k = Math.Clamp(ceiling ? (int)Math.Ceiling(wanted) : (int)Math.Round(wanted), 1, cap);
		if (k <= 1)
		{
			return frame;
		}
		int w = frame.Width * k, h = frame.Height * k;
		if (_pre is null || _pre.IsDisposed || _pre.Width != w || _pre.Height != h)
		{
			_pre?.Dispose();
			_pre = new RenderTarget2D(device, w, h);
		}
		device.SetRenderTarget(_pre);
		device.Clear(Color.Transparent);
		batch.Begin(samplerState: SamplerState.PointClamp, blendState: BlendState.Opaque);
		batch.Draw(frame, new Rectangle(0, 0, w, h), Color.White);
		batch.End();
		device.SetRenderTarget(null);
		return _pre;
	}

	private static void Soft(SpriteBatch batch, Texture2D frame, Rectangle dest, Color tint, float amount)
	{
		Plain(batch, frame, dest, tint, point: false);
		int grow = Math.Max(1, (int)(dest.Width * 0.004f * amount));
		var bloom = dest;
		bloom.Inflate(grow, grow);
		batch.Begin(samplerState: SamplerState.LinearClamp, blendState: BlendState.Additive);
		batch.Draw(frame, bloom, tint * (0.16f * amount));
		batch.End();
	}

	private static void Curve(GraphicsDevice device, Texture2D frame, Rectangle dest, Color tint, float amount)
	{
		_effect ??= new BasicEffect(device) { TextureEnabled = true, VertexColorEnabled = true, LightingEnabled = false };
		_effect.Projection = Matrix.CreateOrthographicOffCenter(0, device.PresentationParameters.BackBufferWidth, device.PresentationParameters.BackBufferHeight, 0, -1, 1);
		_effect.View = Matrix.Identity;
		_effect.World = Matrix.Identity;
		_effect.Texture = frame;
		var vertices = new VertexPositionColorTexture[(Cols + 1) * (Rows + 1)];
		float k = 0.05f * amount;
		float fit = 1f + 2f * k;
		for (int j = 0; j <= Rows; j++)
		{
			for (int i = 0; i <= Cols; i++)
			{
				float u = i / (float)Cols;
				float v = j / (float)Rows;
				float nx = (u - 0.5f) * 2f;
				float ny = (v - 0.5f) * 2f;
				float r2 = nx * nx + ny * ny;
				float warp = (1f + k * r2) / fit;
				float edge = Math.Clamp(r2 / 2f, 0f, 1f);
				float shade = 1f - 0.3f * amount * edge * edge;
				float warm = (1f - edge) * amount;
				vertices[j * (Cols + 1) + i] = new VertexPositionColorTexture(
					new Vector3(dest.X + dest.Width * (0.5f + nx * warp * 0.5f), dest.Y + dest.Height * (0.5f + ny * warp * 0.5f), 0),
					new Color(
						(byte)Math.Clamp(shade * (1f + 0.08f * warm) * tint.R, 0, 255),
						(byte)Math.Clamp(shade * (1f + 0.02f * warm) * tint.G, 0, 255),
						(byte)Math.Clamp(shade * (1f - 0.06f * warm) * tint.B, 0, 255),
						tint.A),
					new Vector2(u, v));
			}
		}
		device.BlendState = BlendState.NonPremultiplied;
		device.DepthStencilState = DepthStencilState.None;
		device.RasterizerState = RasterizerState.CullNone;
		device.SamplerStates[0] = SamplerState.LinearClamp;
		foreach (EffectPass pass in _effect.CurrentTechnique.Passes)
		{
			pass.Apply();
			device.DrawUserIndexedPrimitives(PrimitiveType.TriangleList, vertices, 0, vertices.Length, Indices, 0, Indices.Length / 3);
		}
	}

	// One bright beam a picture line, dimmer between lines, so the lines follow the picture's own rows. Under a window
	// scale of 2 the lines are too close to show and fade out.
	private static void Scanlines(GraphicsDevice device, SpriteBatch batch, Rectangle dest, int lines, float amount)
	{
		float scale = dest.Height / (float)lines;
		float depth = 0.55f * amount * Math.Clamp((scale - 1.5f) / 2f, 0f, 1f);
		int key = HashCode.Combine(dest.Height, lines, (int)(depth * 1000));
		if (_scan is null || _scanKey != key || _scan.IsDisposed)
		{
			_scan?.Dispose();
			_scan = new Texture2D(device, 1, dest.Height);
			var pixels = new Color[dest.Height];
			for (int y = 0; y < dest.Height; y++)
			{
				float t = (y + 0.5f) / dest.Height * lines;
				float d = (t - (float)Math.Floor(t) - 0.5f) * 2f;
				float beam = (float)Math.Exp(-d * d * 2.2f);
				byte level = (byte)Math.Clamp((1f - depth + depth * beam) * 255f, 0f, 255f);
				pixels[y] = new Color(level, level, level, (byte)255);
			}
			_scan.SetData(pixels);
			_scanKey = key;
		}
		batch.Begin(samplerState: SamplerState.PointClamp, blendState: Multiply);
		batch.Draw(_scan, dest, Color.White);
		batch.End();
	}

	private static void Mask(GraphicsDevice device, SpriteBatch batch, Rectangle dest, float amount)
	{
		int key = dest.Width * 256 + (int)(48 * amount);
		if (_mask is null || _maskKey != key || _mask.IsDisposed)
		{
			_mask?.Dispose();
			_mask = new Texture2D(device, dest.Width, 1);
			var pixels = new Color[dest.Width];
			byte dip = (byte)(255 - (int)(48 * amount));
			for (int x = 0; x < dest.Width; x++)
			{
				pixels[x] = (x % 3) switch
				{
					0 => new Color((byte)255, dip, dip),
					1 => new Color(dip, (byte)255, dip),
					_ => new Color(dip, dip, (byte)255),
				};
			}
			_mask.SetData(pixels);
			_maskKey = key;
		}
		batch.Begin(samplerState: SamplerState.PointClamp, blendState: Multiply);
		batch.Draw(_mask, dest, Color.White);
		batch.End();
	}

	private static short[] BuildIndices()
	{
		var indices = new short[Cols * Rows * 6];
		int n = 0;
		for (int j = 0; j < Rows; j++)
		{
			for (int i = 0; i < Cols; i++)
			{
				short a = (short)(j * (Cols + 1) + i);
				short b = (short)(a + 1);
				short c = (short)(a + Cols + 1);
				short d = (short)(c + 1);
				indices[n++] = a;
				indices[n++] = c;
				indices[n++] = b;
				indices[n++] = b;
				indices[n++] = c;
				indices[n++] = d;
			}
		}
		return indices;
	}
}
