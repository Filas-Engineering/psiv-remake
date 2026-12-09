using System.Globalization;

using Microsoft.Xna.Framework;

using Psiv.Session;

namespace Psiv.Sample;

// Frames of one picture set: idle and named animations are runs over Images, by index.
// Shadow: whether the battle draws the generated ground shadow under it.
// Palette: the manifest's colors of the picture in order, which a color transform's palette names by index.
public sealed record Figure(int[] Images, FrameRun Idle, IReadOnlyDictionary<string, FrameRun> Animations, bool Shadow = true, IReadOnlyList<Color>? Palette = null);

// A window frame cut in nine: corners drawn at their size times Scale, edges and middle stretched.
public sealed record NineSliceImage(int[] Images, int Border, int Scale);

// A whole-area picture loaded: the ground and above images, pixels a cell, and per change flag the patch's cells cut out.
public sealed record AreaPicture(int Ground, int? Above, int Cell, int Width, int Height, IReadOnlyList<(string Flag, IReadOnlyDictionary<(int X, int Y), int> Cells)> Patches);

// An area's motion loaded: each run's frames, and each layer's picture with, when its bands or a wave move its rows (or a
// wave its columns) apart, every row (column) as an image of its own.
public sealed record LoadedLayer(AreaLayer Layer, int Image, int[] Strips);

public sealed record LoadedMotion(AreaMotion Motion, IReadOnlyList<int[]> Runs, IReadOnlyList<LoadedLayer> Layers);

// An object loaded: its entry and the images each state's frame run indexes (none for a person's standing frame).
public sealed record LoadedObject(ObjectEntry Entry, int[] Closed, int[] Open);

// The title art loaded: the background and logo images, each layer's frames, and the traveler's and creature's. Multiple:
// the logical pixels a file pixel of the logo, traveler and creature at their natural size, 0 without a reference height.
public sealed record TitlePictures(int? Background, int? Logo, IReadOnlyList<(TitleLayer Layer, int[] Images)> Layers, Figure? Traveler, Figure? Creature,
	int Multiple = 0);

// The UI skin from the asset directory: any part left out keeps the generated look, drawn with rectangles.
public sealed record UiSkin(NineSliceImage? Frame, NineSliceImage? PanelFrame, IReadOnlyDictionary<string, NineSliceImage> CameraFrames, int? Cursor, int? BarTrack, int? BarFill,
	NineSliceImage? BattleFrame = null, int? PageArrow = null);

// The pictures the asset directory's manifest names, cut into the same images the generated ones are, so every screen
// draws them the same way. Loaded once when the art is built; FromFile says which ids they replaced.
public sealed partial class Art
{
	private readonly Dictionary<string, (int W, int H, Color[] Pixels)> _files = [];
	private readonly Dictionary<string, TileSet> _areaTiles = [];
	private readonly Dictionary<string, (CharacterEntry Entry, int[] Images)> _people = [];
	// Every frame of a sheet that mirrors a facing, flipped.
	private readonly Dictionary<string, int[]> _mirroredPeople = [];
	private readonly Dictionary<string, int> _portraits = [];
	private readonly Dictionary<(string, bool), Figure> _figures = [];
	private readonly Dictionary<string, Figure> _backFigures = [];
	private readonly Dictionary<string, Figure> _fieldEnemies = [];
	private readonly Dictionary<string, int> _backdrops = [];
	private readonly Dictionary<string, int> _namedBackdrops = [];

	// A backdrop by its key (kind:, area:, encounter:, terrain:, id:), or null.
	public int? BackdropByKey(string key) => key.StartsWith("id:", StringComparison.Ordinal) ? _namedBackdrops.TryGetValue(key[3..], out int named) ? named : null
		: _backdrops.TryGetValue(key, out int image) ? image : null;
	// The backdrops chosen by a flag, in the manifest's order: the flag, the area it is limited to, and the key.
	private readonly List<(string Flag, string? Area, string Key)> _flagBackdrops = [];
	private readonly Dictionary<string, BackdropMap> _backdropMaps = [];
	private readonly Dictionary<string, Figure> _effects = [];
	private readonly Dictionary<string, int> _statusIcons = [];
	private readonly Dictionary<string, int> _commandIcons = [];
	private readonly Dictionary<string, int> _pictures = [];
	private readonly Dictionary<string, AreaPicture> _areaPictures = [];
	private readonly Dictionary<string, LoadedMotion> _areaMotions = [];
	private readonly Dictionary<string, List<PaletteTrack>> _spritePalettes = [];
	private readonly Dictionary<string, List<LoadedObject>> _objects = [];
	private readonly Dictionary<string, (int[] Images, FrameRun? Run)> _vehicleOverlays = [];
	private FieldLook _fieldLook = new(true, true);
	private readonly Dictionary<string, FieldLook> _fieldLooks = [];
	private readonly Dictionary<int, (int W, int H)> _sizes = [];
	// How a picture with a scale, a natural size or a foot row stands: file pixels per grid pixel (0: the generated
	// pictures' factor, -1: the natural multiple) and the row its feet stand on.
	private readonly Dictionary<int, (float Scale, int Foot)> _fits = [];
	// Logical pixels per file pixel for figures drawn at their natural size: the logical screen height (720 by default) over battle_figures'
	// reference height, rounded down, at least 1.
	private int _naturalMultiple;
	private bool _figureShadows = true;
	// Effect frames with a scale: file pixels per grid pixel.
	private readonly Dictionary<int, float> _effectScales = [];
	private readonly Dictionary<(string Language, TextRole? Role), BitmapFont> _bitmapFonts = [];
	private Figure? _tileHookOverlay;
	private readonly Dictionary<ExitFires, Figure> _exitMarkers = [];
	private (Dictionary<Direction, int[]> Facings, int Ms, int[] Images)? _conveyorOverlay;
	private readonly Dictionary<string, string> _fromFile = [];
	private readonly string _assetDir = "";

	// Whether the picture for a key (`tileset:town`, `tileset:area:tidewater`, `character:fighter`, `portrait:guide`,
	// `figure:party:fighter`, `figure:back:fighter`, `figure:enemy:gel_mite`, `field_enemy:training`, `vehicle:reed_skimmer`, `backdrop:kind:town`, `effect:slash`,
	// `sprite:shadow`, `status_icon:sleep`, `ui:frame`, `map:tidewater`, `map:tidewater:above`, `map:AREA@FLAG`, `object:AREA:POINT`,
	// `object:AREA:X,Y`, `vehicle_overlay[:ID]`, `animated:AREA:N`, `layer:AREA:N` ...) came from a file.
	public bool FromFile(string key) => _fromFile.ContainsKey(key);

	// The file a key's picture came from and a hash of its pixels as loaded, or null for a generated picture.
	public string? FileOf(string key)
	{
		if (!_fromFile.TryGetValue(key, out string? file))
		{
			return null;
		}
		uint h = 2166136261u;
		foreach (Color c in File(file).Pixels)
		{
			h = (h ^ c.PackedValue) * 16777619u;
		}
		return $"{file} {h:x8}";
	}

	public UiSkin? Skin { get; private set; }

	public TitlePictures? Title { get; private set; }

	// The picture's size in pixels; generated pictures are 16x16.
	public (int W, int H) SizeOf(int image) => _sizes.GetValueOrDefault(image, (Pixels.Size, Pixels.Size));

	// Where a picture standing on a cell goes: bottom-centered on the cell, at the cell's scale for 16 pixels, so a
	// 16x16 picture fills the cell and a taller one rises above it. A picture with a scale is drawn at the cell's factor
	// over its scale, snapped to a whole number of screen pixels per file pixel (or a whole fraction below 1); one at its
	// natural size at the natural multiple; and one with a foot row stands on that row instead of its bottom.
	public Rectangle Stand(int image, int x, int y, int cell)
	{
		(int w, int h) = SizeOf(image);
		if (!_fits.TryGetValue(image, out var fit))
		{
			int dw = w * cell / Pixels.Size, dh = h * cell / Pixels.Size;
			return new Rectangle(x + (cell - dw) / 2, y + cell - dh, dw, dh);
		}
		float p = fit.Scale > 0 ? Snap(cell / (Pixels.Size * fit.Scale)) : fit.Scale < 0 ? _naturalMultiple : cell / (float)Pixels.Size;
		int fw = (int)MathF.Round(w * p), fh = (int)MathF.Round(h * p), below = (int)MathF.Round((h - fit.Foot) * p);
		return new Rectangle(x + (cell - fw) / 2, y + cell - fh + below, fw, fh);
	}

	// An effect frame's size drawn at `factor` screen pixels a grid pixel: at the factor over its scale, snapped, when its
	// sheet gives one.
	public (int W, int H) DrawnEffectSize(int image, int factor)
	{
		(int w, int h) = SizeOf(image);
		float p = _effectScales.TryGetValue(image, out float scale) ? Snap(factor / scale) : factor;
		return ((int)MathF.Round(w * p), (int)MathF.Round(h * p));
	}

	// The bitmap font for a text language and role: the role's own, else the language's font for every role. The hint
	// without its own font draws in the menu's, the narration in the dialogue's.
	public BitmapFont? BitmapFontFor(string language, TextRole role) =>
		_bitmapFonts.GetValueOrDefault((language, role)) ?? role switch
		{
			TextRole.Hint => BitmapFontFor(language, TextRole.Menu),
			TextRole.Narration => BitmapFontFor(language, TextRole.Dialogue),
			_ => _bitmapFonts.GetValueOrDefault((language, null)),
		};

	// The picture on a cell of an active tile step hook, from the field's overlay, or null for the generated rune.
	public int? TileHookOverlay(int clockMs) => _tileHookOverlay is { } o ? o.Images[o.Idle.FrameAt(clockMs, loop: true)] : null;

	public static string ExitFiresName(ExitFires fires) => fires == ExitFires.Always ? "always" : "from_floor";

	// The picture on an open exit that fires that way, from the field's `exit_markers`, or null for the generated marker.
	public int? ExitMarker(ExitFires fires, int clockMs) => _exitMarkers.TryGetValue(fires, out Figure? o) ? o.Images[o.Idle.FrameAt(clockMs, loop: true)] : null;

	// The picture on a conveyor cell from the field's overlay (its direction's run while it runs, the first frame while it
	// stands), or null for the generated belt.
	public int? ConveyorOverlay(Direction direction, bool running, int clockMs)
	{
		if (_conveyorOverlay is not { } o)
		{
			return null;
		}
		int[] frames = o.Facings[direction];
		return o.Images[running ? frames[clockMs / o.Ms % frames.Length] : frames[0]];
	}

	// The nearest whole factor, halves up, or below 1 the nearest whole fraction 1/n, so every file pixel covers the same
	// number of screen pixels.
	public static float Snap(float raw) => raw >= 1f ? MathF.Floor(raw + 0.5f) : 1f / Math.Max(1f, MathF.Floor(1f / raw + 0.5f));

	// Whether the field draws the ground shadow under a person: not when its sheet turns it off.
	public bool PersonShadow(string id) => !_people.TryGetValue(id, out var sheet) || sheet.Entry.Shadow != false;

	private readonly Dictionary<int, byte[]> _indexPlanes = [];

	// A person's frame's palette index per pixel when its sheet is an indexed PNG, else null.
	public byte[]? IndexPlane(int image) => _indexPlanes.GetValueOrDefault(image);

	private (int W, int H, Color[] Pixels) File(string relative)
	{
		string full = Path.GetFullPath(Path.Combine(_assetDir, relative));
		if (!_files.TryGetValue(full, out var file))
		{
			Color[] pixels = _s.ReadImage(full, out int w, out int h);
			_files[full] = file = (w, h, pixels);
		}
		return file;
	}

	private (int W, int H) Dimensions(string file)
	{
		if (_s is IFileImageSurface && Png.ReadHeader(Path.Combine(_assetDir, file), out _) is { } h)
		{
			return (h.Width, h.Height);
		}
		var source = File(file);
		return (source.W, source.H);
	}

	private int Region(string file, int x, int y, int width, int height, bool mirror = false)
	{
		if (_s is IFileImageSurface files)
		{
			return files.ImageRegion(file, x, y, width, height, mirror);
		}
		var source = File(file);
		if (!mirror && x == 0 && y == 0 && width == source.W && height == source.H)
		{
			return _s.CreateImage(width, height, source.Pixels);
		}
		var pixels = new Color[width * height];
		for (int row = 0; row < height; row++)
		{
			Array.Copy(source.Pixels, (y + row) * source.W + x, pixels, row * width, width);
			if (mirror)
			{
				Array.Reverse(pixels, row * width, width);
			}
		}
		return _s.CreateImage(width, height, pixels);
	}

	private int Whole(string relative)
	{
		var (w, h) = Dimensions(relative);
		int image = Region(relative, 0, 0, w, h);
		_sizes[image] = (w, h);
		return image;
	}

	// `natural`: a battle figure, which stands at the natural multiple when battle_figures gives a reference height and
	// the entry no scale.
	// `mirrored`: each frame flipped left to right.
	// `indexed`: a person's sheet, whose frames from an indexed PNG keep their palette indexes (IndexPlane).
	private int[] Cut(GridImage grid, bool natural = false, bool mirrored = false, bool indexed = false)
	{
		int w = 0;
		byte[]? plane = indexed ? Png.ReadIndexes(Path.GetFullPath(Path.Combine(_assetDir, grid.Path)), out w, out _) : null;
		var images = new int[grid.Cells];
		for (int cell = 0; cell < grid.Cells; cell++)
		{
			int cx = cell % grid.Columns * grid.FrameWidth, cy = cell / grid.Columns * grid.FrameHeight;
			images[cell] = Region(grid.Path, cx, cy, grid.FrameWidth, grid.FrameHeight, mirrored);
			_sizes[images[cell]] = (grid.FrameWidth, grid.FrameHeight);
			if (plane is not null)
			{
				var cellPlane = new byte[grid.FrameWidth * grid.FrameHeight];
				for (int y = 0; y < grid.FrameHeight; y++)
				{
					Array.Copy(plane, (cy + y) * w + cx, cellPlane, y * grid.FrameWidth, grid.FrameWidth);
					if (mirrored)
					{
						Array.Reverse(cellPlane, y * grid.FrameWidth, grid.FrameWidth);
					}
				}
				_indexPlanes[images[cell]] = cellPlane;
			}
			float? fit = grid.Scale ?? (natural && _naturalMultiple > 0 ? -1f : grid.Foot is not null ? 0f : null);
			if (fit is float f)
			{
				_fits[images[cell]] = (f, grid.Foot ?? grid.FrameHeight);
			}
		}
		return images;
	}

	private readonly Dictionary<string, NineSliceImage?> _layoutSlices = [];
	private readonly Dictionary<string, int> _layoutPictures = [];

	// A frame or cursor picture a layout's styles name, from the asset directory; null or -1 when it cannot be read.
	public NineSliceImage? LayoutSlice(string file, int border, int scale)
	{
		string key = $"{file}#{border}#{scale}";
		if (!_layoutSlices.TryGetValue(key, out NineSliceImage? slice))
		{
			string full = Path.GetFullPath(Path.Combine(_assetDir, file));
			slice = _assetDir.Length > 0 && System.IO.File.Exists(full) && Png.ReadHeader(full, out _) is { } h && h.Width > 2 * border && h.Height > 2 * border
				? Slice(new NineSlice(null, file, border, scale)) : null;
			_layoutSlices[key] = slice;
		}
		return slice;
	}

	// An image element's picture by name (UiFields.ImageNames): a still picture of the manifest's `pictures`, the title
	// art's background, logo or a layer's frame now, a UI skin picture, or a PNG of the asset directory; -1 without one.
	public int UiImage(string name, int clockMs)
	{
		string[] part = name.Split(':');
		return part switch
		{
			["picture", string id] => NamedPicture(id) ?? -1,
			["title", "background"] => Title?.Background ?? -1,
			["title", "logo"] => Title?.Logo ?? -1,
			["title", "layer", string n] when int.TryParse(n, System.Globalization.NumberStyles.None, System.Globalization.CultureInfo.InvariantCulture, out int index)
				&& Title is { } title && index < title.Layers.Count => title.Layers[index].Images[title.Layers[index].Layer.Run.FrameAt(clockMs, loop: true)],
			["ui", "cursor"] => Skin?.Cursor ?? -1,
			["ui", "bar_track"] => Skin?.BarTrack ?? -1,
			["ui", "bar_fill"] => Skin?.BarFill ?? -1,
			["ui", "page_arrow"] => Skin?.PageArrow ?? -1,
			[string file] when file.EndsWith(".png", StringComparison.Ordinal) => LayoutPicture(file),
			_ => -1,
		};
	}

	public int LayoutPicture(string file)
	{
		if (!_layoutPictures.TryGetValue(file, out int image))
		{
			string full = Path.GetFullPath(Path.Combine(_assetDir, file));
			image = _assetDir.Length > 0 && System.IO.File.Exists(full) && Png.ReadHeader(full, out _) is not null ? Whole(file) : -1;
			_layoutPictures[file] = image;
		}
		return image;
	}

	private NineSliceImage Slice(NineSlice slice)
	{
		(int w, int h, Color[] pixels) = File(slice.Path);
		int b = slice.Border;
		int[] xs = [0, b, w - b, w], ys = [0, b, h - b, h];
		var images = new int[9];
		for (int j = 0; j < 3; j++)
		{
			for (int i = 0; i < 3; i++)
			{
				int pw = xs[i + 1] - xs[i], ph = ys[j + 1] - ys[j];
				var part = new Color[pw * ph];
				for (int y = 0; y < ph; y++)
				{
					Array.Copy(pixels, (ys[j] + y) * w + xs[i], part, y * pw, pw);
				}
				images[j * 3 + i] = _s.CreateImage(pw, ph, part);
			}
		}
		return new NineSliceImage(images, b, slice.Scale);
	}

	private void LoadFiles(AssetManifest m)
	{
		_naturalMultiple = m.ReferenceHeight is int reference ? Math.Max(1, _s.Height / reference) : 0;
		_figureShadows = m.FigureShadows;
		// Kinds first, so an area's tileset takes the objects it leaves out from its kind's.
		foreach (TilesetEntry t in m.Tilesets.OrderBy(t => t.Kind is null))
		{
			int[] cells = Cut(t.Image);
			int Object(string name, int generated) => t.Objects.TryGetValue(name, out int cell) ? cells[cell] : generated;
			TileSet fallback = _tiles[t.Theme];
			var set = new TileSet
			{
				Floor = [.. t.Floor.Select(c => cells[c])],
				Decor = [.. t.Decor.Select(c => cells[c])],
				WallTop = [.. t.WallTop.Select(c => cells[c])],
				WallFace = [.. t.WallFace.Select(c => cells[c])],
				Water = [.. t.Water.Select(c => cells[c])],
				Edge = t.Edge,
				Bank = t.Bank,
				DecorOneIn = t.DecorOneIn,
				WallTopAltOneIn = t.WallTopAltOneIn,
				WallFaceAltOneIn = t.WallFaceAltOneIn,
				WaterFrameMs = t.WaterFrameMs,
				Animated = t.Animated.ToDictionary(a => cells[a.Key], a => new Figure(cells, a.Value, new Dictionary<string, FrameRun>())),
				Palettes = t.Palettes ?? [],
				Door = Object("door", fallback.Door),
				ChestClosed = Object("chest_closed", fallback.ChestClosed),
				ChestOpen = Object("chest_open", fallback.ChestOpen),
				Stall = Object("stall", fallback.Stall),
				Bed = Object("bed", fallback.Bed),
				Sign = Object("sign", fallback.Sign),
				Rune = Object("rune", fallback.Rune),
				ExitArrow = [Object("exit_north", fallback.ExitArrow[0]), Object("exit_east", fallback.ExitArrow[1]), Object("exit_south", fallback.ExitArrow[2]),
					Object("exit_west", fallback.ExitArrow[3])],
			};
			if (t.Kind is { } kind)
			{
				_tiles[t.Theme] = set;
				_fromFile["tileset:" + kind] = t.Image.Path;
			}
			else
			{
				_areaTiles[t.Area!] = set;
				_fromFile["tileset:area:" + t.Area] = t.Image.Path;
			}
		}
		foreach (TilesetRecolor r in m.TilesetRecolors.OrderBy(r => r.Kind is null))
		{
			if (r.Kind is not null)
			{
				_tiles[r.Theme] = _tiles[r.Theme] with { Palettes = r.Palettes };
			}
			else
			{
				_areaTiles[r.Area!] = (_areaTiles.GetValueOrDefault(r.Area!) ?? _tiles[r.Theme]) with { Palettes = r.Palettes };
			}
		}
		foreach (CharacterEntry c in m.Characters)
		{
			_people[c.Id] = (c, Cut(c.Image, indexed: true));
			if (c.Facing?.Mirror.Count > 0)
			{
				_mirroredPeople[c.Id] = Cut(c.Image, mirrored: true, indexed: true);
			}
			_fromFile["character:" + c.Id] = c.Image.Path;
		}
		foreach ((string id, string file) in m.Portraits)
		{
			_portraits[id] = Whole(file);
			_fromFile["portrait:" + id] = file;
		}
		foreach (FigureEntry f in m.Figures)
		{
			var figure = new Figure(Cut(f.Image, natural: f.Natural ?? true), f.Idle, f.Animations, f.Shadow ?? m.FigureShadows, f.Palette);
			if (f.Back)
			{
				_backFigures[f.Id] = figure;
			}
			else
			{
				_figures[(f.Id, f.Enemy)] = figure;
			}
			_fromFile[$"figure:{(f.Enemy ? "enemy" : f.Back ? "back" : "party")}:{f.Id}"] = f.Image.Path;
		}
		foreach (FieldEnemyEntry f in m.FieldEnemies)
		{
			_fieldEnemies[f.Encounter] = new Figure(Cut(f.Image), f.Run, new Dictionary<string, FrameRun>());
			_fromFile["field_enemy:" + f.Encounter] = f.Image.Path;
		}
		foreach (BackdropEntry b in m.Backdrops)
		{
			_backdrops[b.Key] = Whole(b.Path);
			_fromFile["backdrop:" + b.Key] = b.Path;
			if (b.Id is not null)
			{
				_namedBackdrops[b.Id] = _backdrops[b.Key];
			}
			if (b.Flag is not null)
			{
				_flagBackdrops.Add((b.Flag, b.Area, b.Key));
			}
		}
		foreach (BackdropMap b in m.BackdropMaps)
		{
			_backdropMaps[b.Area] = b;
		}
		foreach (EffectEntry e in m.Effects)
		{
			int[] frames = Cut(e.Image);
			if (e.Image.Scale is float scale)
			{
				foreach (int frame in frames)
				{
					_fits.Remove(frame);
					_effectScales[frame] = scale;
				}
			}
			_effects[e.Id] = new Figure(frames, e.Run, new Dictionary<string, FrameRun>(), Palette: e.Palette);
			_fromFile["effect:" + e.Id] = e.Image.Path;
		}
		foreach ((string id, string file) in m.Sprites)
		{
			int image = Whole(file);
			switch (id)
			{
			case "shadow": Shadow = image; break;
			case "bubble": Bubble = image; break;
			case "alert": Alert = image; break;
			case "pier" or "platform": break;
			default: Pointer = image; break;
			}
			_fromFile["sprite:" + id] = file;
		}
		foreach ((string id, List<PaletteTrack> tracks) in m.SpritePalettes)
		{
			_spritePalettes[id] = tracks;
		}
		foreach ((string id, string file) in m.StatusIcons)
		{
			_statusIcons[id] = Whole(file);
			_fromFile["status_icon:" + id] = file;
		}
		foreach ((string id, string file) in m.CommandIcons)
		{
			_commandIcons[id] = Whole(file);
			_fromFile["command_icon:" + id] = file;
		}
		foreach ((string id, string file) in m.Pictures)
		{
			_pictures[id] = Whole(file);
			_fromFile["picture:" + id] = file;
		}
		LoadVehicleFiles(m);
		foreach (MapEntry a in m.Maps)
		{
			var patches = new List<(string, IReadOnlyDictionary<(int X, int Y), int>)>();
			foreach (MapPatch p in a.Patches)
			{
				var cells = new Dictionary<(int X, int Y), int>();
				foreach ((int x, int y) in p.Cells)
				{
					cells[(x, y)] = Region(p.Path, x * a.Cell, y * a.Cell, a.Cell, a.Cell);
				}
				patches.Add((p.Flag, cells));
				_fromFile[$"map:{a.Area}@{p.Flag}"] = p.Path;
			}
			(int gw, int gh) = Dimensions(a.Ground);
			_areaPictures[a.Area] = new AreaPicture(Whole(a.Ground), a.Above is null ? null : Whole(a.Above), a.Cell, gw / a.Cell, gh / a.Cell, patches);
			_fromFile["map:" + a.Area] = a.Ground;
			if (a.Above is not null)
			{
				_fromFile[$"map:{a.Area}:above"] = a.Above;
			}
		}
		foreach ((string area, AreaMotion motion) in m.AreaMotions)
		{
			var layers = new List<LoadedLayer>();
			foreach (AreaLayer l in motion.Layers)
			{
				var (w, h) = Dimensions(l.Image);
				int[] strips = [];
				if (l.Wave is { Columns: true })
				{
					strips = [.. Enumerable.Range(0, w).Select(x => Region(l.Image, x, 0, 1, h))];
				}
				else if (l.Wave is not null || l.Bands.Count > 0)
				{
					strips = [.. Enumerable.Range(0, h).Select(y => Region(l.Image, 0, y, w, 1))];
				}
				layers.Add(new LoadedLayer(l, Whole(l.Image), strips));
				_fromFile[$"layer:{area}:{layers.Count - 1}"] = l.Image;
			}
			_areaMotions[area] = new LoadedMotion(motion, [.. motion.Runs.Select(r => Cut(r.Image))], layers);
			for (int i = 0; i < motion.Runs.Count; i++)
			{
				_fromFile[$"animated:{area}:{i}"] = motion.Runs[i].Image.Path;
			}
		}
		foreach (ObjectEntry o in m.Objects)
		{
			if (!_objects.TryGetValue(o.Area, out List<LoadedObject>? list))
			{
				_objects[o.Area] = list = [];
			}
			int[] closed = o.Closed is null ? [] : Cut(o.Closed.Image);
			list.Add(new LoadedObject(o, closed, o.Open is null ? [] : o.Open.Image == o.Closed!.Image ? closed : Cut(o.Open.Image)));
			if (o.Closed is not null)
			{
				_fromFile["object:" + o.Key] = o.Closed.Image.Path;
			}
		}
		foreach (OverlayEntry o in m.VehicleOverlays)
		{
			_vehicleOverlays[o.Vehicle ?? ""] = o.Grid is { } grid && o.Run is { } run ? (Cut(grid), run) : ([Whole(o.Path)], null);
			_fromFile["vehicle_overlay" + (o.Vehicle is null ? "" : ":" + o.Vehicle)] = o.Path;
		}
		foreach ((ExitFires fires, (GridImage image, FrameRun run)) in m.ExitMarkers)
		{
			_exitMarkers[fires] = new Figure(Cut(image), run, new Dictionary<string, FrameRun>());
			_fromFile["exit_marker:" + ExitFiresName(fires)] = image.Path;
		}
		if (m.TileHookOverlay is { } pad)
		{
			_tileHookOverlay = new Figure(Cut(pad.Image), pad.Run, new Dictionary<string, FrameRun>());
			_fromFile["tile_hook_overlay"] = pad.Image.Path;
		}
		if (m.ConveyorOverlay is { } belt)
		{
			_conveyorOverlay = (belt.Facings, belt.Ms, Cut(belt.Image));
			_fromFile["conveyor_overlay"] = belt.Image.Path;
		}
		if (m.BitmapFontsEnabled == true)
		{
			foreach (BitmapFontEntry f in m.BitmapFonts)
			{
				(int w, _, Color[] pixels) = File(f.Image);
				var glyphs = new Dictionary<char, int>();
				foreach ((char c, GlyphMetrics g) in f.Metrics.Glyphs)
				{
					var part = new Color[g.Width * g.Height];
					for (int y = 0; y < g.Height; y++)
					{
						Array.Copy(pixels, (g.Y + y) * w + g.X, part, y * g.Width, g.Width);
					}
					glyphs[c] = _s.CreateImage(g.Width, g.Height, part);
				}
				_bitmapFonts[(f.Language, f.Role)] = new BitmapFont(f.Image, f.Metrics, f.Scale, glyphs);
				_fromFile[$"bitmap_font:{f.Language}{(f.Role is { } role ? ":" + AssetManifest.RoleNames[(int)role] : "")}"] = f.Image;
			}
		}
		if (m.TitleArt is { } title)
		{
			int? Picture(string? file, string key)
			{
				if (file is null)
				{
					return null;
				}
				_fromFile["title:" + key] = file;
				return Whole(file);
			}
			Figure? Run((GridImage Image, FrameRun Run)? sprite, string key)
			{
				if (sprite is not { } s)
				{
					return null;
				}
				_fromFile["title:" + key] = s.Image.Path;
				return new Figure(Cut(s.Image), s.Run, new Dictionary<string, FrameRun>());
			}
			Title = new TitlePictures(Picture(title.Background, "background"), Picture(title.Logo, "logo"),
				[.. title.Layers.Select((l, i) =>
				{
					_fromFile["title:layer:" + i] = l.Image.Path;
					return (l, Cut(l.Image));
				})],
				Run(title.Traveler, "traveler"), Run(title.Creature, "creature"), title.ReferenceHeight is int titleHeight ? Math.Max(1, _s.Height / titleHeight) : 0);
		}
		_fieldLook = m.Field;
		foreach ((string area, FieldLook look) in m.FieldAreas)
		{
			_fieldLooks[area] = look;
		}
		if (m.Ui is { Enabled: true } ui)
		{
			int? Picture(string? file, string key)
			{
				if (file is null)
				{
					return null;
				}
				_fromFile["ui:" + key] = file;
				return Whole(file);
			}
			NineSliceImage? frame = ui.Frame is null ? null : Slice(ui.Frame);
			NineSliceImage? panel = ui.PanelFrames.FirstOrDefault(p => p.Camera is null) is { } any ? Slice(any) : null;
			Skin = new UiSkin(frame, panel, ui.PanelFrames.Where(p => p.Camera is not null).ToDictionary(p => p.Camera!, Slice),
				Picture(ui.Cursor, "cursor"), Picture(ui.BarTrack, "bar_track"), Picture(ui.BarFill, "bar_fill"), ui.BattleFrame is null ? null : Slice(ui.BattleFrame),
				Picture(ui.PageArrow, "page_arrow"));
			if (frame is not null)
			{
				_fromFile["ui:frame"] = ui.Frame!.Path;
			}
			if (ui.BattleFrame is not null)
			{
				_fromFile["ui:battle_frame"] = ui.BattleFrame.Path;
			}
			foreach (NineSlice p in ui.PanelFrames)
			{
				_fromFile["ui:panel_frame" + (p.Camera is null ? "" : ":" + p.Camera)] = p.Path;
			}
		}
	}

	// One frame of the person's sheet by its index in the sheet; null without a sheet or past its last frame.
	public int? SheetCell(string id, int cell) => _people.TryGetValue(id, out var sheet) && cell >= 0 && cell < sheet.Images.Length ? sheet.Images[cell] : null;

	// The person's own sheet when the manifest gives one, else the generated look from its id.
	public int PersonFrame(string id, Direction facing, int frame)
	{
		if (!_people.TryGetValue(id, out var sheet))
		{
			return ActorFrame(LookFor(id), facing, frame);
		}
		(Direction from, bool mirrored) = SheetFacingOf(sheet.Entry, facing);
		int cell = sheet.Entry.Walk[from][frame];
		return mirrored ? _mirroredPeople[id][cell] : sheet.Images[cell];
	}

	// The facing of a sheet's walk frames drawn for `facing` (none is south): its own, the one its facing mirrors, flipped,
	// else its fallback.
	private static (Direction From, bool Mirrored) SheetFacingOf(CharacterEntry sheet, Direction facing)
	{
		facing = facing == Direction.None ? Direction.South : facing;
		return sheet.Walk.ContainsKey(facing) ? (facing, false) : sheet.Facing!.Mirror.TryGetValue(facing, out Direction from) ? (from, true) : (sheet.Facing.Fallback!.Value, false);
	}

	// How a person's sheet draws a facing: `west: east mirrored 3 4 5` (the facing, the one its frames come from, and its
	// walk frames), or `generated`.
	public string SheetProbe(string id, Direction facing)
	{
		if (!_people.TryGetValue(id, out var sheet))
		{
			return "generated";
		}
		(Direction from, bool mirrored) = SheetFacingOf(sheet.Entry, facing);
		string Name(Direction d) => d.ToString().ToLowerInvariant();
		return $"{Name(facing == Direction.None ? Direction.South : facing)}: {Name(from)}{(mirrored ? " mirrored" : "")} {string.Join(' ', sheet.Entry.Walk[from])}";
	}

	// How an actor stands until a script turns or moves it, when its sheet says.
	public Direction? StartFacing(string id) => _people.TryGetValue(id, out var sheet) ? sheet.Entry.Facing?.Start : null;

	// The sheet's pose a script animation plays: the one its `animations` maps the name to, else the pose of that name;
	// null without a sheet or such a pose.
	public string? SheetPose(string id, string animation) =>
		!_people.TryGetValue(id, out var sheet) ? null
		: sheet.Entry.Animations.TryGetValue(animation, out string? pose) ? pose
		: sheet.Entry.Poses.ContainsKey(animation) ? animation : null;

	// One play of the person's pose for a script animation: the sheet's own frames when it has that pose; else the
	// generated pose, which on a person with a sheet keeps its standing frame and adds only the lift and marks.
	public int PoseLengthMs(string id, string animation) =>
		SheetPose(id, animation) is { } pose ? _people[id].Entry.Poses[pose].Ms.Sum() : PoseLengthMs(PoseFor(animation));

	public (int Image, int Lift, bool Alert, MotionMark[] Marks) PoseFrame(string id, Direction facing, string animation, int elapsedMs, bool loop)
	{
		Pose p = PoseFor(animation);
		int length = PoseLengthMs(p);
		float t = loop ? elapsedMs % length / (float)length : elapsedMs / (float)length;
		(int image, int lift, bool alert, MotionMark[] marks) = PoseFrame(LookFor(id), facing, p, t);
		if (_people.TryGetValue(id, out var sheet) && SheetPose(id, animation) is { } name)
		{
			PoseEntry pose = sheet.Entry.Poses[name];
			Direction to = facing == Direction.None ? Direction.South : facing;
			// A facing the pose leaves out that the sheet mirrors plays the mirrored facing's frames, flipped.
			Direction? flipped = !pose.Frames.ContainsKey(to) && sheet.Entry.Facing?.Mirror.TryGetValue(to, out Direction from) == true && pose.Frames.ContainsKey(from) ? from : null;
			int[] frames = pose.Frames.GetValueOrDefault(flipped ?? to) ?? pose.Frames.GetValueOrDefault(Direction.South) ?? pose.Frames.Values.First();
			int cell = new FrameRun(frames, pose.Ms).FrameAt(elapsedMs, loop);
			int frame = flipped is null ? sheet.Images[cell] : _mirroredPeople[id][cell];
			return pose.Motion ? (frame, lift, alert, marks) : (frame, 0, false, []);
		}
		return (_people.ContainsKey(id) ? PersonFrame(id, facing, 0) : image, lift, alert, marks);
	}

	// A speaker's or member's portrait: the manifest's picture for the line's portrait id, else for the person, else the
	// front of the person's sheet or generated look.
	public int Portrait(string portrait, string person) => PortraitOf(portrait, person).Image;

	// The portrait and the key it came by: `portrait:ID`, `portrait:ID:EXPRESSION` or `person:ID`. An expression the
	// manifest lacks shows its portrait id's picture.
	public (int Image, string Key) PortraitOf(string portrait, string person) =>
		!_portraits.ContainsKey(portrait) && portrait.IndexOf(':') is int colon and > 0 ? PortraitOf(portrait[..colon], person)
		: _portraits.TryGetValue(portrait, out int image) ? (image, "portrait:" + portrait)
		: _portraits.TryGetValue(person, out image) ? (image, "portrait:" + person) : (PersonFrame(person, Direction.South, 0), "person:" + person);

	// A visible enemy in the field, by its encounter; `offsetMs` keeps neighbors out of step.
	public int FieldEnemy(string encounter, int clockMs, int offset)
	{
		if (_fieldEnemies.TryGetValue(encounter, out Figure? f))
		{
			return f.Images[f.Idle.FrameAt(clockMs + offset * f.Idle.Ms[0], loop: true)];
		}
		return Creature(Noise.Hash(encounter), (clockMs / 280 + offset) % 2);
	}

	// A still picture of the manifest's `pictures`, by name; null without one.
	public int? NamedPicture(string name) => _pictures.TryGetValue(name, out int image) ? image : null;

	public AreaPicture? AreaPictureOf(string area) => _areaPictures.GetValueOrDefault(area);

	public LoadedMotion? AreaMotionOf(string area) => _areaMotions.GetValueOrDefault(area);

	// The objects of an area with a picture of their own, at points and at cells.
	public IReadOnlyList<LoadedObject> ObjectsIn(string area) => _objects.GetValueOrDefault(area) ?? [];

	public FieldLook FieldLookOf(string area) => _fieldLooks.GetValueOrDefault(area) ?? _fieldLook;

	// The overlay over a vehicle battle's stage: the vehicle's own, else the one for every vehicle; an animated one at its
	// frame `elapsedMs` into the battle (looping), with that frame's number (-1 for a still picture).
	public (int Image, int Frame)? VehicleOverlay(string vehicle, int elapsedMs)
	{
		if (!_vehicleOverlays.TryGetValue(vehicle, out var overlay) && !_vehicleOverlays.TryGetValue("", out overlay))
		{
			return null;
		}
		if (overlay.Run is not { } run)
		{
			return (overlay.Images[0], -1);
		}
		int frame = run.FrameAt(Math.Max(0, elapsedMs), loop: true);
		return (overlay.Images[frame], frame);
	}

	// Where a sprite's palette track stands (null while its flags keep it off): the field sets it each frame it draws.
	public Func<MotionWhen, long?> MotionTime { get; set; } = _ => 0;

	// A sprite's picture through its palette tracks, the first track naming a color winning.
	public int Sprite(string name, int image)
	{
		if (!_spritePalettes.TryGetValue(name, out List<PaletteTrack>? tracks))
		{
			return image;
		}
		var pairs = new List<(Color From, Color To)>();
		foreach (PaletteTrack t in tracks)
		{
			if (MotionTime(t.When) is long ms)
			{
				pairs.AddRange(t.Steps[t.StepAt(ms)].Where(p => !pairs.Any(q => q.From == p.From)));
			}
		}
		return pairs.Count == 0 ? image : _s.Derive(image, "area_palette:" + string.Join(",", pairs.Select(p => $"{p.From.PackedValue:x}>{p.To.PackedValue:x}")),
			(px, _, _) => SampleController.Recolor(px, pairs));
	}

	// Each sprite with palette tracks and their steps now (`-` for one its flags keep off), for the `fieldmotion` probe.
	public IEnumerable<string> SpriteSteps() => _spritePalettes.OrderBy(p => p.Key, StringComparer.Ordinal)
		.Select(p => p.Key + ":" + string.Join(",", p.Value.Select(t => MotionTime(t.When) is long ms ? t.StepAt(ms).ToString(CultureInfo.InvariantCulture) : "-")));

	public TileSet Tiles(AreaKind kind, string area) => _areaTiles.GetValueOrDefault(area) ?? _tiles[ThemeOf(kind)];
}
