using System.Runtime.InteropServices;
using System.Runtime.InteropServices.JavaScript;
using System.Runtime.Versioning;

using Microsoft.Xna.Framework;

namespace Psiv.Sample;

// IDrawSurface over a Canvas2D, with surface.js (registered as the 'surface' module) doing the drawing. Draws are written
// to an int buffer and replayed in one call by EndFrame; the call a draw needs an answer from (Measure) is cached.
// Wrap a frame in BeginFrame and EndFrame. Text is positioned as FontStashSharp does and not rasterized identically.
[SupportedOSPlatform("browser")]
public sealed class BrowserSurface : IDrawSurface, IFileImageSurface, IDisposable
{
	// Op layouts, each after its code; colors are Color.PackedValue.
	private const int OpFill = 1; // x, y, w, h, color
	private const int OpText = 2; // x, y, color, pixel size, font, length, UTF-16 units
	private const int OpImage = 3; // image, sx, sy, sw, sh, x, y, w, h, color, flip
	private const int OpClip = 4; // x, y, w, h
	private const int OpUnclip = 5;
	private const int OpClear = 6;

	// A frame that grows past this is sent early rather than held.
	private const int FlushAt = 1 << 20;
	private const int MaxMeasures = 8192;

	private readonly List<(int W, int H, Color[] Pixels)> _images = [];
	private readonly Dictionary<(int, string), int> _derived = [];
	private readonly Dictionary<string, int> _fontIds = [];
	private readonly Dictionary<(string, int, int), int> _measures = [];
	private int[] _ops = new int[4096];
	private int _count;
	private int _font;
	private float _fontScale = 1f;
	private int _epoch;
	private BitmapFont? _bitmap;
	private bool _disposed;

	// Draws into the canvas with this id at width x height logical pixels, backed by pixelRatio times as many.
	public BrowserSurface(string canvasId, int width, int height, float pixelRatio = 1f)
	{
		Width = width;
		Height = height;
		SurfaceJs.Init(canvasId, width, height, pixelRatio);
	}

	public int Width { get; private set; }
	public int Height { get; private set; }

	// Between frames: anything not yet sent is dropped, because resizing clears the canvas.
	public void Resize(int width, int height, float pixelRatio = 1f)
	{
		_count = 0;
		Width = width;
		Height = height;
		SurfaceJs.Resize(width, height, pixelRatio);
	}

	// Clears the frame to black, as the desktop host does before it draws the scene.
	public void BeginFrame()
	{
		_count = 0;
		Put(OpClear);
	}

	public void EndFrame() => Flush();

	// Resolves once every font UseFont or RegisterFont started loading can draw; throws if one could not be loaded.
	public Task FontsReady() => SurfaceJs.FontsReady();

	// Starts loading a font file (read from the file system, so it has to be there already) so that UseFont need not.
	public int RegisterFont(string file)
	{
		if (!_fontIds.TryGetValue(file, out int id))
		{
			id = _fontIds.Count + 1;
			SurfaceJs.AddFont(id, File.ReadAllBytes(file));
			_fontIds[file] = id;
		}
		return id;
	}

	public void Fill(int x, int y, int w, int h, Color color)
	{
		Reserve(6);
		_ops[_count++] = OpFill;
		_ops[_count++] = x;
		_ops[_count++] = y;
		_ops[_count++] = w;
		_ops[_count++] = h;
		_ops[_count++] = Packed(color);
	}

	public void Text(string text, int x, int y, Color color, int size = Style.Body)
	{
		if (_bitmap is null)
		{
			Put(text, x, y, color, size);
			return;
		}
		_bitmap.Layout(text, size, run => FallbackWidth(run, size), (image, gx, gy, w, h) => Image(image, x + gx, y + gy, w, h, color),
			(run, fx, fy) => Put(run, x + fx, y + fy, color, size));
	}

	private void Put(string text, int x, int y, Color color, int size)
	{
		if (text.Length == 0)
		{
			return;
		}
		Reserve(7 + text.Length);
		_ops[_count++] = OpText;
		_ops[_count++] = x;
		_ops[_count++] = y;
		_ops[_count++] = Packed(color);
		_ops[_count++] = FontSize(size);
		_ops[_count++] = _font;
		_ops[_count++] = text.Length;
		foreach (char c in text)
		{
			_ops[_count++] = c;
		}
	}

	public int Measure(string text, int size = Style.Body) => _bitmap is null ? FallbackWidth(text, size) : _bitmap.Layout(text, size, run => FallbackWidth(run, size));

	private int FallbackWidth(string text, int size)
	{
		if (text.Length == 0)
		{
			return 0;
		}
		int px = FontSize(size);
		if (!_measures.TryGetValue((text, px, _font), out int width))
		{
			if (_measures.Count >= MaxMeasures)
			{
				_measures.Clear();
			}
			width = _measures[(text, px, _font)] = SurfaceJs.Measure(text, px, _font);
		}
		return width;
	}

	private int FontSize(int size) => Math.Max(1, (int)MathF.Round(size * _fontScale));

	public void UseFont(string? file, float scale)
	{
		_fontScale = file is null ? 1f : scale;
		_font = file is null ? 0 : RegisterFont(file);
	}

	public void UseBitmapFont(BitmapFont? font) => _bitmap = font;

	public Color[] ReadImage(string path, out int width, out int height) => Png.Read(path, out width, out height);

	public int CreateImage(int width, int height, Color[] pixels)
	{
		if (pixels.Length != width * height)
		{
			throw new ArgumentException($"{pixels.Length} pixels for a {width}x{height} image");
		}
		_images.Add((width, height, pixels));
		SurfaceJs.AddImage(_images.Count - 1, width, height, MemoryMarshal.AsBytes(pixels.AsSpan()));
		return _images.Count - 1;
	}

	public int ImageRegion(string file, int x, int y, int width, int height, bool mirror)
	{
		int handle = _images.Count;
		_images.Add((width, height, []));
		SurfaceJs.AddRegion(handle, file, x, y, width, height, mirror);
		return handle;
	}

	// The handles start over, so what was drawn with the old ones is sent first.
	public void ClearImages()
	{
		Flush();
		_images.Clear();
		_derived.Clear();
		SurfaceJs.ClearImages();
	}

	public void Image(int image, int x, int y, int w, int h, Color tint) => ImageOp(image, 0, 0, -1, -1, x, y, w, h, tint, false);

	public void ImageEx(int image, int x, int y, int w, int h, Color tint, bool flipX) => ImageOp(image, 0, 0, -1, -1, x, y, w, h, tint, flipX);

	public void ImagePart(int image, int sx, int sy, int sw, int sh, int x, int y, int w, int h, Color tint) => ImageOp(image, sx, sy, sw, sh, x, y, w, h, tint, false);

	private void ImageOp(int image, int sx, int sy, int sw, int sh, int x, int y, int w, int h, Color tint, bool flip)
	{
		if ((uint)image >= (uint)_images.Count)
		{
			throw new ArgumentOutOfRangeException(nameof(image));
		}
		if (sw < 0)
		{
			(sw, sh) = (_images[image].W, _images[image].H);
		}
		Reserve(12);
		_ops[_count++] = OpImage;
		_ops[_count++] = image;
		_ops[_count++] = sx;
		_ops[_count++] = sy;
		_ops[_count++] = sw;
		_ops[_count++] = sh;
		_ops[_count++] = x;
		_ops[_count++] = y;
		_ops[_count++] = w;
		_ops[_count++] = h;
		_ops[_count++] = Packed(tint);
		_ops[_count++] = flip ? 1 : 0;
	}

	public (int W, int H) ImageSize(int image) => (_images[image].W, _images[image].H);

	// Made from the pixels CreateImage was given, which this surface keeps for it.
	public int Derive(int image, string key, Func<Color[], int, int, Color[]> make)
	{
		if (!_derived.TryGetValue((image, key), out int made))
		{
			(int w, int h, Color[] pixels) = _images[image];
			if (pixels.Length == 0)
			{
				if (!SurfaceJs.RegionReady(image)) return image;
				pixels = new Color[checked(w * h)];
				SurfaceJs.ReadRegion(image, MemoryMarshal.AsBytes(pixels.AsSpan()));
			}
			made = _derived[(image, key)] = CreateImage(w, h, make(pixels, w, h));
		}
		return made;
	}

	public void Clip(int x, int y, int w, int h)
	{
		Reserve(5);
		_ops[_count++] = OpClip;
		_ops[_count++] = x;
		_ops[_count++] = y;
		_ops[_count++] = w;
		_ops[_count++] = h;
	}

	public void Unclip() => Put(OpUnclip);

	public void Dispose()
	{
		if (!_disposed)
		{
			_disposed = true;
			_count = 0;
			SurfaceJs.Dispose();
		}
	}

	private static int Packed(Color color) => (int)color.PackedValue;

	private void Put(int op)
	{
		Reserve(1);
		_ops[_count++] = op;
	}

	private void Reserve(int n)
	{
		if (_count + n > FlushAt)
		{
			Flush();
		}
		if (_count + n > _ops.Length)
		{
			Array.Resize(ref _ops, Math.Max(_ops.Length * 2, _count + n));
		}
	}

	// A frame sent in parts keeps its clip: surface.js holds the state between calls.
	private void Flush()
	{
		if (_count == 0)
		{
			return;
		}
		int epoch = SurfaceJs.Flush(_ops.AsSpan(0, _count));
		_count = 0;
		// A font that finished loading measures differently from the face that stood in for it.
		if (epoch != _epoch)
		{
			_epoch = epoch;
			_measures.Clear();
		}
	}
}

[SupportedOSPlatform("browser")]
internal static partial class SurfaceJs
{
	[JSImport("init", "surface")]
	internal static partial void Init(string canvasId, int width, int height, float pixelRatio);

	[JSImport("resize", "surface")]
	internal static partial void Resize(int width, int height, float pixelRatio);

	[JSImport("dispose", "surface")]
	internal static partial void Dispose();

	[JSImport("clearImages", "surface")]
	internal static partial void ClearImages();

	[JSImport("addImage", "surface")]
	internal static partial void AddImage(int handle, int width, int height, [JSMarshalAs<JSType.MemoryView>] Span<byte> rgba);

	[JSImport("addRegion", "surface")]
	internal static partial void AddRegion(int handle, string path, int x, int y, int width, int height, bool mirror);

	[JSImport("regionReady", "surface")]
	internal static partial bool RegionReady(int handle);

	[JSImport("readRegion", "surface")]
	internal static partial void ReadRegion(int handle, [JSMarshalAs<JSType.MemoryView>] Span<byte> rgba);

	[JSImport("addFont", "surface")]
	internal static partial void AddFont(int id, [JSMarshalAs<JSType.MemoryView>] Span<byte> file);

	[JSImport("fontsReady", "surface")]
	internal static partial Task FontsReady();

	[JSImport("measure", "surface")]
	internal static partial int Measure(string text, int pixelSize, int font);

	[JSImport("flush", "surface")]
	internal static partial int Flush([JSMarshalAs<JSType.MemoryView>] Span<int> ops);

	[JSImport("deviceClass", "surface")]
	internal static partial string DeviceClass();
}
