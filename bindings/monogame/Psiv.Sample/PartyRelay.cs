using System.Net;
using System.Net.Sockets;
using System.Text;

namespace Psiv.Sample;

// Pairs two outbound connections. Neither player accepts one. A line "host" or "host CODE" is answered
// "code CODE SECRET", and a host that lost its guest says "host CODE SECRET" to take the room back. A line "join CODE" is answered "ok", or "no" when that room does not exist or already has a guest.
// A join of a room whose host is not connected yet stays open until the host arrives. After that the two sockets are copied both ways
// and the party link's own bytes are untouched.
public static class PartyRelay
{
	private static readonly object Gate = new();
	private static readonly Dictionary<string, Room> Rooms = [];
	// A room's secret outlives the room, so the host that lost its guest can take the code back and nobody else can.
	private static readonly Dictionary<string, (string Secret, DateTime At)> Secrets = [];
	private static readonly Dictionary<string, Queue<DateTime>> Attempts = [];
	private const int AttemptsPerMinute = 30;
	// Across every address, so a flood from many of them cannot try codes any faster than this: six characters of 32 are about a billion.
	private const int AllAttemptsPerMinute = 3000;
	private static readonly Queue<DateTime> AllAttempts = new();

	// With `webSocketPort`, a page can reach the same rooms: each WebSocket is joined to a connection of this relay's own, and
	// the line protocol and the party link's bytes go through unchanged. A page on https needs wss, so put a TLS
	// front (a tunnel, a reverse proxy) before that port.
	public static void Serve(int port, int webSocketPort = 0)
	{
		if (webSocketPort > 0)
		{
			var thread = new Thread(() => ServeWebSockets(webSocketPort, port)) { IsBackground = true };
			thread.Start();
		}
		var listener = new TcpListener(IPAddress.Any, port);
		listener.Start();
		while (true)
		{
			TcpClient client = listener.AcceptTcpClient();
			client.NoDelay = true;
			ThreadPool.QueueUserWorkItem(_ => Welcome(client));
		}
	}

	private static void ServeWebSockets(int webSocketPort, int port)
	{
		var listener = new HttpListener();
		listener.Prefixes.Add($"http://+:{webSocketPort}/");
		listener.Start();
		while (true)
		{
			HttpListenerContext context = listener.GetContext();
			_ = Task.Run(() => Bridge(context, port));
		}
	}

	private static async Task Bridge(HttpListenerContext context, int port)
	{
		try
		{
			if (!context.Request.IsWebSocketRequest)
			{
				context.Response.StatusCode = 426;
				context.Response.Close();
				return;
			}
			// A tunnel or proxy on this machine says who it is carrying; anyone else's header is not believed.
			IPAddress? peer = context.Request.RemoteEndPoint?.Address;
			string who = peer is not null && IPAddress.IsLoopback(peer) && context.Request.Headers["X-Forwarded-For"]?.Split(',')[^1].Trim() is { Length: > 0 } forwarded ? forwarded
				: peer?.ToString() ?? "";
			if (TooMany(who))
			{
				context.Response.StatusCode = 429;
				context.Response.Close();
				return;
			}
			System.Net.WebSockets.WebSocket socket = (await context.AcceptWebSocketAsync(null)).WebSocket;
			using var tcp = new TcpClient { NoDelay = true };
			await tcp.ConnectAsync(IPAddress.Loopback, port);
			NetworkStream stream = tcp.GetStream();
			Task up = Task.Run(async () =>
			{
				var buffer = new byte[8192];
				while (socket.State == System.Net.WebSockets.WebSocketState.Open)
				{
					System.Net.WebSockets.WebSocketReceiveResult got = await socket.ReceiveAsync(buffer, CancellationToken.None);
					if (got.MessageType == System.Net.WebSockets.WebSocketMessageType.Close)
					{
						return;
					}
					await stream.WriteAsync(buffer.AsMemory(0, got.Count));
				}
			});
			Task down = Task.Run(async () =>
			{
				var buffer = new byte[8192];
				int n;
				while ((n = await stream.ReadAsync(buffer)) > 0)
				{
					await socket.SendAsync(buffer.AsMemory(0, n), System.Net.WebSockets.WebSocketMessageType.Binary, true, CancellationToken.None);
				}
			});
			await Task.WhenAny(up, down);
			tcp.Close();
			socket.Abort();
		}
		catch (Exception e) when (e is IOException or SocketException or System.Net.WebSockets.WebSocketException or HttpListenerException or ObjectDisposedException or InvalidOperationException)
		{
		}
	}

	private static void Welcome(TcpClient client)
	{
		try
		{
			client.ReceiveTimeout = 10000;
			NetworkStream stream = client.GetStream();
			string? line = ReadLine(stream);
			client.ReceiveTimeout = 0;
			if (line is null)
			{
				client.Close();
				return;
			}
			string[] parts = line.Split(' ', 2, StringSplitOptions.RemoveEmptyEntries);
			if (client.Client.RemoteEndPoint is IPEndPoint { Address: var peer } && !IPAddress.IsLoopback(peer) && TooMany(peer.ToString()))
			{
				client.Close();
				return;
			}
			if (parts.Length > 0 && parts[0] == "host")
			{
				Host(client, stream, parts.Length > 1 ? parts[1] : null);
				return;
			}
			if (parts.Length == 2 && parts[0] == "join")
			{
				Join(client, stream, parts[1]);
				return;
			}
			client.Close();
		}
		catch (Exception e) when (e is IOException or SocketException)
		{
			client.Close();
		}
	}

	private static void Host(TcpClient client, NetworkStream stream, string? request)
	{
		string[] asked = request?.Split(' ', 2, StringSplitOptions.RemoveEmptyEntries) ?? [];
		string? code = asked.Length > 0 ? asked[0].Trim().ToUpperInvariant() : null;
		string? secret = asked.Length > 1 ? asked[1].Trim() : null;
		Room room;
		TcpClient? waiting;
		lock (Gate)
		{
			Forget();
			bool known = code is not null && Secrets.ContainsKey(code);
			if (code is not null && Rooms.TryGetValue(code, out Room? existing) && Alive(existing.Host))
			{
				WriteLine(stream, "no");
				client.Close();
				return;
			}
			if (known && !Matches(Secrets[code!].Secret, secret))
			{
				WriteLine(stream, "no");
				client.Close();
				return;
			}
			if (code is not null && Rooms.TryGetValue(code, out Room? stale))
			{
				Drop(stale);
			}
			room = new Room { Code = code ?? NewCode() };
			room.Secret = known ? Secrets[room.Code].Secret : NewSecret();
			Rooms[room.Code] = room;
			Secrets[room.Code] = (room.Secret, DateTime.UtcNow);
			room.Host = client;
			waiting = room.Guest is { Connected: true } guest && !room.Splicing ? guest : null;
			if (waiting is not null)
			{
				room.Splicing = true;
			}
		}
		// The room code and secret are on the socket before any party bytes are copied.
		WriteLine(stream, "code " + room.Code + " " + room.Secret);
		if (waiting is not null)
		{
			Begin(room, client, waiting);
		}
	}

	private static bool Matches(string kept, string? given) =>
		given is not null && System.Security.Cryptography.CryptographicOperations.FixedTimeEquals(Encoding.ASCII.GetBytes(kept), Encoding.ASCII.GetBytes(given));

	private static string NewSecret() => Convert.ToHexString(System.Security.Cryptography.RandomNumberGenerator.GetBytes(16));

	private static void Forget()
	{
		DateTime old = DateTime.UtcNow.AddHours(-24);
		foreach (string stale in Secrets.Where(s => s.Value.At < old && !Rooms.ContainsKey(s.Key)).Select(s => s.Key).ToList())
		{
			Secrets.Remove(stale);
		}
	}

	// Each address gets a few tries a minute, so a room code cannot be guessed by trying them all.
	private static bool TooMany(string who)
	{
		// An IPv6 network hands out a whole /64 to one subscriber, so it is one address here.
		if (IPAddress.TryParse(who, out IPAddress? address) && address.AddressFamily == AddressFamily.InterNetworkV6 && !address.IsIPv4MappedToIPv6)
		{
			byte[] bytes = address.GetAddressBytes();
			Array.Clear(bytes, 8, 8);
			who = new IPAddress(bytes).ToString();
		}
		lock (Gate)
		{
			if (!Attempts.TryGetValue(who, out Queue<DateTime>? times))
			{
				times = Attempts[who] = new Queue<DateTime>();
			}
			DateTime now = DateTime.UtcNow;
			while (times.Count > 0 && now - times.Peek() > TimeSpan.FromMinutes(1))
			{
				times.Dequeue();
			}
			times.Enqueue(now);
			if (Attempts.Count > 8192)
			{
				foreach (string idle in Attempts.Where(a => a.Value.Count == 0 || now - a.Value.Peek() > TimeSpan.FromMinutes(1)).Select(a => a.Key).ToList())
				{
					Attempts.Remove(idle);
				}
				// Still full: the addresses seen longest ago go, so a flood of new ones cannot lock everyone out.
				if (Attempts.Count > 8192)
				{
					foreach (string oldest in Attempts.OrderBy(a => a.Value.Last()).Take(Attempts.Count - 6144).Select(a => a.Key).ToList())
					{
						Attempts.Remove(oldest);
					}
				}
			}
			// An address over its own limit does not count against the others' budget.
			if (times.Count > AttemptsPerMinute)
			{
				return true;
			}
			while (AllAttempts.Count > 0 && now - AllAttempts.Peek() > TimeSpan.FromMinutes(1))
			{
				AllAttempts.Dequeue();
			}
			if (AllAttempts.Count >= AllAttemptsPerMinute)
			{
				return true;
			}
			AllAttempts.Enqueue(now);
			return false;
		}
	}

	private static void Join(TcpClient client, NetworkStream stream, string code)
	{
		code = code.Trim().ToUpperInvariant();
		Room? room;
		TcpClient? host;
		lock (Gate)
		{
			if (Rooms.TryGetValue(code, out room) && room.Host is not null && !Alive(room.Host))
			{
				Drop(room);
				room = null;
			}
			if (room is null || Alive(room.Guest) || room.Splicing)
			{
				WriteLine(stream, "no");
				client.Close();
				return;
			}
			room.Guest = client;
			// The host may still be coming back to this room. Stay on the socket until they do.
			if (Alive(room.Host) && !room.Splicing)
			{
				room.Splicing = true;
				host = room.Host;
			}
			else
			{
				host = null;
			}
		}
		if (host is null || room is null)
		{
			return;
		}
		Begin(room, host, client);
	}

	// Tells the host the guest is here, then the guest that the socket is ready, and only then copies party bytes.
	private static void Begin(Room room, TcpClient host, TcpClient guest)
	{
		WriteLine(host.GetStream(), "joined");
		WriteLine(guest.GetStream(), "ok");
		Splice(room, host, guest);
	}

	private static void Splice(Room room, TcpClient host, TcpClient guest)
	{
		host.ReceiveTimeout = 5000;
		guest.ReceiveTimeout = 5000;
		NetworkStream fromHost = host.GetStream();
		NetworkStream fromGuest = guest.GetStream();
		ThreadPool.QueueUserWorkItem(_ => Pump(room, fromHost, fromGuest));
		ThreadPool.QueueUserWorkItem(_ => Pump(room, fromGuest, fromHost));
	}

	private static void Pump(Room room, NetworkStream from, NetworkStream to)
	{
		try
		{
			var buffer = new byte[8192];
			int n;
			while ((n = from.Read(buffer, 0, buffer.Length)) > 0)
			{
				to.Write(buffer, 0, n);
			}
		}
		catch (Exception e) when (e is IOException or SocketException or ObjectDisposedException)
		{
		}
		End(room);
	}

	private static void End(Room room)
	{
		lock (Gate)
		{
			try
			{
				room.Host?.Close();
			}
			catch (Exception e) when (e is IOException or SocketException)
			{
			}
			try
			{
				room.Guest?.Close();
			}
			catch (Exception e) when (e is IOException or SocketException)
			{
			}
			Drop(room);
		}
	}

	// A socket the peer has closed still reports itself connected. Poll catches that, so the room can be claimed again.
	private static bool Alive(TcpClient? client)
	{
		if (client is null)
		{
			return false;
		}
		try
		{
			Socket socket = client.Client;
			if (!socket.Connected)
			{
				return false;
			}
			return !(socket.Poll(0, SelectMode.SelectRead) && socket.Available == 0);
		}
		catch (Exception e) when (e is IOException or SocketException or ObjectDisposedException)
		{
			return false;
		}
	}

	private static void Drop(Room room)
	{
		try
		{
			room.Host?.Close();
		}
		catch (Exception e) when (e is IOException or SocketException)
		{
		}
		try
		{
			room.Guest?.Close();
		}
		catch (Exception e) when (e is IOException or SocketException)
		{
		}
		room.Host = null;
		room.Guest = null;
		room.Splicing = false;
		Rooms.Remove(room.Code);
	}

	private static string NewCode()
	{
		const string Alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
		Span<char> chars = stackalloc char[6];
		do
		{
			for (int i = 0; i < chars.Length; i++)
			{
				chars[i] = Alphabet[Random.Shared.Next(Alphabet.Length)];
			}
		}
		while (Rooms.ContainsKey(new string(chars)) || Secrets.ContainsKey(new string(chars)));
		return new string(chars);
	}

	private static void WriteLine(NetworkStream stream, string line)
	{
		byte[] bytes = Encoding.ASCII.GetBytes(line + "\n");
		stream.Write(bytes);
		stream.Flush();
	}

	private static string? ReadLine(NetworkStream stream)
	{
		var bytes = new List<byte>();
		var one = new byte[1];
		while (bytes.Count < 80)
		{
			if (stream.Read(one, 0, 1) == 0)
			{
				return null;
			}
			if (one[0] == (byte)'\n')
			{
				return Encoding.ASCII.GetString(bytes.ToArray()).Trim();
			}
			if (one[0] != (byte)'\r')
			{
				bytes.Add(one[0]);
			}
		}
		return null;
	}

	private sealed class Room
	{
		public string Code = "";
		public string Secret = "";
		public TcpClient? Host;
		public TcpClient? Guest;
		public bool Splicing;
	}
}
