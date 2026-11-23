using System.Reflection;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Runtime.Loader;

using Microsoft.Xna.Framework;

using Psiv.Sample;
using Psiv.Session;

namespace FastShot;

// The sample's headless script player (Psiv.Sample's Headless.Run) with `shot FILE.png` lines written: the frame the
// line reaches is rasterized from what the recording surface kept of it (every fill and picture in order, under its clip;
// bitmap-font text is pictures there too), at the layout's logical size, over black as the window clears it.
//
//     dotnet FastShot.dll --bin SAMPLE_BIN --script FILE --frames N --data DIR [--assets DIR] [--saves DIR] [--seed N] [--dev]
//
// The run stops at the end of the script (the sample's own headless run plays on to N frames).
public static class Program
{
	public static int Main(string[] args)
	{
		int at = Array.IndexOf(args, "--bin");
		if (at < 0 || at + 1 >= args.Length)
		{
			Console.Error.WriteLine("FastShot: --bin SAMPLE_BIN is needed (the directory with Psiv.Sample.dll)");
			return 2;
		}
		string bin = Path.GetFullPath(args[at + 1]);
		AssemblyLoadContext.Default.Resolving += (context, name) =>
			File.Exists(Path.Combine(bin, name.Name + ".dll")) ? context.LoadFromAssemblyPath(Path.Combine(bin, name.Name + ".dll")) : null;
		AppDomain.CurrentDomain.AssemblyLoad += (_, e) =>
		{
			if (e.LoadedAssembly.GetName().Name == "Psiv.Session")
			{
				NativeLibrary.SetDllImportResolver(e.LoadedAssembly, (name, _, _) =>
					name == "psiv_session" && NativeLibrary.TryLoad(Path.Combine(bin, "libpsiv_session.dylib"), out IntPtr handle) ? handle : IntPtr.Zero);
			}
		};
		return Runner.Run([.. args[..at], .. args[(at + 2)..]]);
	}
}

public static class Runner
{
	private const int FrameMs = 16;

	[MethodImpl(MethodImplOptions.NoInlining)]
	public static int Run(string[] args)
	{
		string? script = null, data = null, assets = null, saves = null;
		int frames = 0;
		ulong seed = 1;
		bool dev = false;
		for (int i = 0; i < args.Length; i++)
		{
			string Next() => i + 1 < args.Length ? args[++i] : throw new ArgumentException($"{args[i]} needs a value");
			switch (args[i])
			{
			case "--script": script = Next(); break;
			case "--frames": frames = int.Parse(Next()); break;
			case "--data": data = Next(); break;
			case "--assets": assets = Next(); break;
			case "--saves": saves = Next(); break;
			case "--seed": seed = ulong.Parse(Next()); break;
			case "--dev": dev = true; break;
			default:
				Console.Error.WriteLine($"FastShot: unknown argument {args[i]}");
				return 2;
			}
		}
		if (script is null || data is null || frames <= 0)
		{
			Console.Error.WriteLine("FastShot: --script FILE --frames N --data DIR are needed");
			return 2;
		}
		saves ??= Path.Combine(Path.GetTempPath(), "fastshot-saves-" + Environment.ProcessId);
		Directory.CreateDirectory(saves);
		MotionTiming.Seed = seed;
		using GameSession session = GameSession.Create(new SessionOptions { DataDirectory = data, SaveDirectory = saves, Seed = seed, WallClock = false, Presentation = Presentation.Wait });
		GameData gameData = GameData.Load(session, data);
		int frame = 0;
		var surface = new RecordingSurface();
		var audio = new RecordingAudio();
		string controls = Path.Combine(saves, SampleGame.ControlsFile);
		SampleController NewController() => new(session, gameData, line => Console.WriteLine($"[{frame}] {line}"), controls, audio, assets, dev, data)
			{ PixelAt = surface.PixelAt, ImagePixel = surface.ImagePixel };
		SampleController controller = NewController();
		string? pending = null;
		int shots = 0;
		var player = new ScriptPlayer(session, controller, script, () => surface.FrameText, () => frame, shot: path => pending = path, restart: NewController, saves: saves);
		var input = new InputState();
		var started = System.Diagnostics.Stopwatch.StartNew();
		while (frame < frames && !controller.QuitRequested)
		{
			InputFrame next = player.Next();
			controller = player.Controller;
			input.Set(next.Keys, next.Buttons, click: next.Click);
			controller.Update(FrameMs, input);
			(surface.Width, surface.Height) = controller.LogicalSize;
			surface.BeginFrame();
			controller.Draw(surface);
			surface.EndFrame();
			if (pending is not null)
			{
				Raster.Save(surface, pending);
				shots++;
				Console.WriteLine($"[{frame}] fastshot: {Path.GetFullPath(pending)} screen={controller.Screen} mode={session.Mode} leader={controller.State("leader")} " +
					$"windows={controller.State("windows")}");
				pending = null;
			}
			frame++;
			if (player.Done)
			{
				break;
			}
		}
		player.Finish(frame);
		Console.WriteLine($"fastshot: {frame} frames in {started.ElapsedMilliseconds} ms, {shots} shots, {player.Failures} failures");
		return 0;
	}
}

public static class Raster
{
	private const BindingFlags Private = BindingFlags.NonPublic | BindingFlags.Instance;

	public static void Save(RecordingSurface surface, string path)
	{
		// the draw list PixelAt reads, kept private by the sample
		if (typeof(RecordingSurface).GetField("_ops", Private)?.GetValue(surface) is not List<(int Image, Rectangle Rect, Color Color, bool FlipX, Rectangle? Clip, Rectangle? Src)> ops ||
			typeof(RecordingSurface).GetField("_pixels", Private)?.GetValue(surface) is not List<(int W, int H, Color[] Pixels)> images)
		{
			throw new InvalidOperationException("this sample's RecordingSurface keeps its frame differently (_ops, _pixels): tools/import/fast/shot needs updating");
		}
		int width = surface.Width, height = surface.Height;
		var frame = new Color[width * height];
		Array.Fill(frame, Color.Transparent);
		var screen = new Rectangle(0, 0, width, height);
		foreach ((int image, Rectangle rect, Color color, bool flipX, Rectangle? clip, Rectangle? part) in ops)
		{
			Rectangle area = Rectangle.Intersect(clip is { } c ? Rectangle.Intersect(rect, c) : rect, screen);
			if (area.Width <= 0 || area.Height <= 0 || rect.Width <= 0 || rect.Height <= 0)
			{
				continue;
			}
			(int iw, int ih, Color[] pixels) = image >= 0 ? images[image] : (0, 0, []);
			Rectangle from = part ?? new Rectangle(0, 0, iw, ih);
			for (int y = area.Top; y < area.Bottom; y++)
			{
				int v = from.Y + (y - rect.Y) * from.Height / rect.Height;
				for (int x = area.Left; x < area.Right; x++)
				{
					Color src = color;
					if (image >= 0)
					{
						int u = from.X + (x - rect.X) * from.Width / rect.Width;
						Color p = pixels[v * iw + (flipX ? iw - 1 - u : u)];
						src = new Color(p.R * color.R / 255, p.G * color.G / 255, p.B * color.B / 255, p.A * color.A / 255);
					}
					ref Color d = ref frame[y * width + x];
					int keep = 255 - src.A;
					d = new Color(Math.Min(255, src.R + d.R * keep / 255), Math.Min(255, src.G + d.G * keep / 255), Math.Min(255, src.B + d.B * keep / 255),
						Math.Min(255, src.A + d.A * keep / 255));
				}
			}
		}
		// over the window's black
		for (int i = 0; i < frame.Length; i++)
		{
			frame[i] = new Color(frame[i].R, frame[i].G, frame[i].B, (byte)255);
		}
		if (Path.GetDirectoryName(Path.GetFullPath(path)) is { } dir)
		{
			Directory.CreateDirectory(dir);
		}
		Png.Write(path, width, height, frame);
	}
}
