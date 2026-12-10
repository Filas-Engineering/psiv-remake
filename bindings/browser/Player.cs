using System.Runtime.InteropServices.JavaScript;
using System.Runtime.Versioning;
using Microsoft.Xna.Framework.Input;
using Psiv.Sample;
using Psiv.Session;

[assembly: SupportedOSPlatform("browser")]

namespace Psiv.Browser;

public static partial class Player
{
	private static readonly InputState Input = new();
	private static SampleController controller = null!;
	private static BrowserSurface surface = null!;
	private static readonly Buttons[] PadButtons = [Buttons.A, Buttons.B, Buttons.X, Buttons.Y,
		Buttons.LeftShoulder, Buttons.RightShoulder, Buttons.LeftTrigger, Buttons.RightTrigger, Buttons.Back,
		Buttons.Start, Buttons.LeftStick, Buttons.RightStick, Buttons.DPadUp, Buttons.DPadDown, Buttons.DPadLeft, Buttons.DPadRight];

	public static void Main()
	{
		DisplayDevices.Hint = SurfaceJs.DeviceClass();
		const string data = "/game/data";
		const string saves = "/saves";
		SampleController.NewProfile = !File.Exists(saves + "/profile.cfg");
		var session = GameSession.Create(new SessionOptions { DataDirectory = data, SaveDirectory = saves,
			WallClock = true, Seed = (ulong)Random.Shared.NextInt64(), Presentation = Presentation.Wait });
		controller = new SampleController(session, GameData.Load(session, data), Console.WriteLine,
			saves + "/controls.json", new BrowserAudio(), "/game/assets", dataDir: data) { RealtimeField = true };
		var (width, height) = controller.LogicalSize;
		surface = new BrowserSurface("game", width, height);
	}

	[JSExport]
	public static bool Update(int elapsed, int[] keys, int buttons, bool connected, int x, int y)
	{
		Input.Set(keys.Select(k => (Keys)k), PadButtons.Where((_, i) => (buttons & (1 << i)) != 0),
			connected, x < 0 ? null : (x, y));
		controller.Update(elapsed, Input);
		return !controller.QuitRequested;
	}

	[JSExport]
	public static float Rumble() => controller.RumbleLevel;

	[JSExport]
	public static string Look() => DisplayDevices.Name(DisplayDevices.Resolve(controller.DisplayChoice));

	[JSExport]
	public static int LookStrength() => controller.DisplayStrength;

	[JSExport]
	public static float Draw()
	{
		float fade = controller.LeftFrameFade;
		if (fade < 0)
		{
			surface.BeginFrame();
			controller.Draw(surface);
			surface.EndFrame();
		}
		return fade;
	}
}
