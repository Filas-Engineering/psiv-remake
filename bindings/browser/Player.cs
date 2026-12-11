using System.Runtime.InteropServices.JavaScript;
using System.Runtime.Versioning;
using Microsoft.Xna.Framework.Input;
using Psiv.Sample;
using Psiv.Session;

[assembly: SupportedOSPlatform("browser")]

namespace Psiv.Browser;

public static partial class Player
{
	private const string Data = "/game/data";
	private const string Saves = "/saves";
	private const int LinkDelay = 2;

	private static readonly InputState Input = new();
	private static readonly InputState Local = new();
	private static SampleController controller = null!;
	private static GameSession session = null!;
	private static BrowserSurface surface = null!;
	private static BrowserAudio audio = null!;
	private static ulong seed;
	private static readonly Buttons[] PadButtons = [Buttons.A, Buttons.B, Buttons.X, Buttons.Y,
		Buttons.LeftShoulder, Buttons.RightShoulder, Buttons.LeftTrigger, Buttons.RightTrigger, Buttons.Back,
		Buttons.Start, Buttons.LeftStick, Buttons.RightStick, Buttons.DPadUp, Buttons.DPadDown, Buttons.DPadLeft, Buttons.DPadRight];

	// The two-player link, through a WebSocket the page opens to a relay. The page cannot wait on a socket, so each
	// frame asks what has arrived: the handshake moves one step at a time, and a linked game steps only when the other
	// player's frame is here.
	private enum Phase { Alone, Connecting, WaitCode, WaitJoined, WaitOk, WaitHello, Linked }

	private static Phase phase = Phase.Alone;
	private static bool hosting;
	private static string joinCode = "";
	private static string status = "";
	private static PartyLink? link;
	private static QueueStream? queue;
	private static readonly Queue<LinkFrame> SentLocal = new();
	private static int linkFrame;
	private static int linkCarry;

	[JSImport("send", "net")]
	private static partial void NetSend(byte[] bytes);

	[JSImport("close", "net")]
	private static partial void NetClose();

	public static void Main()
	{
		DisplayDevices.Hint = SurfaceJs.DeviceClass();
		SampleController.NewProfile = !File.Exists(Saves + "/profile.cfg");
		seed = (ulong)Random.Shared.NextInt64();
		audio = new BrowserAudio();
		Start(seed);
		var (width, height) = controller.LogicalSize;
		surface = new BrowserSurface("game", width, height);
	}

	private static void Start(ulong withSeed)
	{
		session = GameSession.Create(new SessionOptions { DataDirectory = Data, SaveDirectory = Saves,
			WallClock = true, Seed = withSeed, Presentation = Presentation.Wait });
		controller = new SampleController(session, GameData.Load(session, Data), Console.WriteLine,
			Saves + "/controls.json", audio, "/game/assets", dataDir: Data) { RealtimeField = true };
	}

	[JSExport]
	public static bool Update(int elapsed, int[] keys, int buttons, bool connected, int x, int y)
	{
		var pressed = keys.Select(k => (Keys)k).ToArray();
		var pad = PadButtons.Where((_, i) => (buttons & (1 << i)) != 0).ToArray();
		(int X, int Y)? click = x < 0 ? null : (x, y);
		try
		{
			Handshake();
		}
		catch (Exception e) when (e is IOException or InvalidOperationException)
		{
			Leave(e.Message);
		}
		if (phase == Phase.Linked)
		{
			try
			{
				StepLinked(elapsed, pressed, pad, connected, click);
			}
			catch (Exception e) when (e is IOException or InvalidOperationException)
			{
				Leave("the other player left (" + e.Message + ")");
			}
			return !controller.QuitRequested;
		}
		Input.Set(pressed, pad, connected, click);
		controller.Update(elapsed, Input);
		return !controller.QuitRequested;
	}

	// Asks to host a game (the room code then shows in LinkStatus) or to join the room `code`. The page opens the socket
	// and calls LinkOpened when it is open.
	[JSExport]
	public static void LinkStart(bool host, string code)
	{
		Leave("");
		hosting = host;
		joinCode = code;
		queue = new QueueStream { Sent = NetSend };
		link = PartyLink.OverQueue(queue, host, seed);
		phase = Phase.Connecting;
		status = "Connecting…";
	}

	[JSExport]
	public static void LinkOpened()
	{
		if (link is null || phase != Phase.Connecting)
		{
			return;
		}
		if (hosting)
		{
			link.BeginHost();
			phase = Phase.WaitCode;
			return;
		}
		link.BeginJoin(joinCode);
		phase = Phase.WaitOk;
	}

	[JSExport]
	public static void LinkPush(byte[] bytes) => queue?.Push(bytes);

	[JSExport]
	public static void LinkClosed()
	{
		if (phase != Phase.Alone)
		{
			Leave(phase == Phase.Linked ? "the other player left" : "could not reach the relay");
		}
	}

	[JSExport]
	public static string LinkStatus() => status;

	private static void Handshake()
	{
		if (link is null)
		{
			return;
		}
		switch (phase)
		{
			case Phase.WaitCode when link.TryReadCode():
				status = $"Room {link.RoomCode}: waiting for the other player";
				phase = Phase.WaitJoined;
				break;
			case Phase.WaitJoined when link.TryReadJoined():
				HandOver(link);
				break;
			case Phase.WaitOk when link.TryReadOk():
				status = "Joining…";
				phase = Phase.WaitHello;
				break;
			case Phase.WaitHello when link.TryReadHello():
				Joined(link);
				break;
		}
	}

	// The guest is on the socket. The game they are about to play is saved here and sent, and loaded here too, so both sides leave one snapshot.
	private static void HandOver(PartyLink ready)
	{
		(PsivResult saved, string text) = session.SaveText();
		string? resume = saved.Ok && text.Length > 0 ? text : null;
		ready.WriteHello(resume, session.Profile().AlwaysRun);
		if (resume is not null)
		{
			session.QuitToTitle();
			session.LoadText(resume);
		}
		controller.CatchUp();
		BeginLinked("Playing with the other player (you are the host)");
	}

	// The host's hello is in: play the host's game from its seed, caught up to where it is.
	private static void Joined(PartyLink ready)
	{
		Start(ready.Seed);
		if (ready.ResumeText is { Length: > 0 } resume)
		{
			session.LoadText(resume);
			controller.CatchUp();
		}
		if (session.Profile().AlwaysRun != ready.HostAlwaysRun)
		{
			session.SetProfile(session.Profile() with { AlwaysRun = ready.HostAlwaysRun });
		}
		BeginLinked("Playing with the other player (you joined)");
	}

	private static void BeginLinked(string message)
	{
		SentLocal.Clear();
		linkFrame = 0;
		linkCarry = 0;
		status = message;
		phase = Phase.Linked;
	}

	private static void Leave(string message)
	{
		if (phase == Phase.Alone && message.Length == 0)
		{
			return;
		}
		bool wasLinked = phase == Phase.Linked;
		phase = Phase.Alone;
		link?.Dispose();
		link = null;
		queue = null;
		SentLocal.Clear();
		controller.SetLinkActions(null, null);
		if (wasLinked)
		{
			session.ClearGuest();
		}
		status = message;
		NetClose();
	}

	// This frame's keys go out after the frame from LinkDelay ago comes in, and that older pair is what both sides play.
	// A frame the other player has not sent yet holds the step; the time stays owed, up to a short while.
	private static void StepLinked(int elapsed, Keys[] pressed, Buttons[] pad, bool connected, (int X, int Y)? click)
	{
		PartyLink active = link!;
		linkCarry = Math.Min(linkCarry + elapsed, 250);
		bool first = true;
		while (linkCarry >= Headless.FrameMs)
		{
			if (linkFrame >= LinkDelay && !active.FrameReady())
			{
				return;
			}
			Local.Set(pressed, pad, connected, first ? click : null);
			first = false;
			LinkFrame mine = controller.EncodeLink(Local, Headless.FrameMs, Fingerprint());
			LinkFrame played = linkFrame < LinkDelay ? new LinkFrame(0, 0, -1, -1, [], [], 0) : SentLocal.Dequeue();
			LinkFrame theirs = linkFrame < LinkDelay ? played : active.Receive();
			if (linkFrame >= LinkDelay && played.State != theirs.State)
			{
				Leave("the games drifted apart");
				return;
			}
			active.Send(mine);
			SentLocal.Enqueue(mine);
			linkFrame++;
			ActionInput localActions = SampleController.DecodeLink(played);
			ActionInput remoteActions = SampleController.DecodeLink(theirs);
			if (active.IsHost)
			{
				controller.SetLinkActions(localActions, remoteActions);
			}
			else
			{
				controller.SetLinkActions(remoteActions, localActions);
			}
			Input.Set(pressed, pad, connected, null);
			controller.Update(Headless.FrameMs, Input);
			linkCarry -= Headless.FrameMs;
		}
	}

	// Mode, area, and where the leader and the guest stand. Both sides compute it, so a mismatch means they drifted.
	private static int Fingerprint()
	{
		int hash = Mix(0, (int)session.Mode);
		if (session.FieldInfo() is not { } field)
		{
			return hash;
		}
		hash = Mix(hash, field.LeaderX);
		hash = Mix(hash, field.LeaderY);
		hash = Mix(hash, (int)field.Facing);
		hash = Mix(hash, field.Guest ? 1 : 0);
		hash = Mix(hash, field.GuestX);
		hash = Mix(hash, field.GuestY);
		hash = Mix(hash, (int)field.GuestFacing);
		foreach (char c in field.AreaId)
		{
			hash = Mix(hash, c);
		}
		return hash;
	}

	private static int Mix(int hash, int value) => unchecked(hash * 16777619) ^ value;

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
