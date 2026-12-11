using System.Net;
using System.Net.Sockets;
using System.Text;

namespace Psiv.Sample;

// Pairs two outbound connections. Neither player accepts one. A line "host" or "host CODE" is answered
// "code CODE". A line "join CODE" is answered "ok", or "no" when that room does not exist or already has a guest.
// A join of a room whose host is not connected yet stays open until the host arrives. After that the two sockets are copied both ways
// and the party link's own bytes are untouched.
public static class PartyRelay
{
	private static readonly object Gate = new();
	private static readonly Dictionary<string, Room> Rooms = [];

	public static void Serve(int port)
	{
		var listener = new TcpListener(IPAddress.Any, port);
		listener.Start();
		while (true)
		{
			TcpClient client = listener.AcceptTcpClient();
			client.NoDelay = true;
			ThreadPool.QueueUserWorkItem(_ => Welcome(client));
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

	private static void Host(TcpClient client, NetworkStream stream, string? code)
	{
		Room room;
		TcpClient? waiting;
		lock (Gate)
		{
			code = code?.Trim().ToUpperInvariant();
			if (code is not null && Rooms.TryGetValue(code, out Room? existing) && !Alive(existing.Host))
			{
				Drop(existing);
				room = new Room { Code = code };
				Rooms[code] = room;
			}
			else if (code is not null && Rooms.ContainsKey(code))
			{
				WriteLine(stream, "no");
				client.Close();
				return;
			}
			else
			{
				room = new Room { Code = code ?? NewCode() };
				Rooms[room.Code] = room;
			}
			room.Host = client;
			waiting = room.Guest is { Connected: true } guest && !room.Splicing ? guest : null;
			if (waiting is not null)
			{
				room.Splicing = true;
			}
		}
		// The room code is on the socket before any party bytes are copied.
		WriteLine(stream, "code " + room.Code);
		if (waiting is not null)
		{
			Begin(room, client, waiting);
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
		Span<char> chars = stackalloc char[4];
		do
		{
			for (int i = 0; i < chars.Length; i++)
			{
				chars[i] = Alphabet[Random.Shared.Next(Alphabet.Length)];
			}
		}
		while (Rooms.ContainsKey(new string(chars)));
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
		while (bytes.Count < 32)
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
		public TcpClient? Host;
		public TcpClient? Guest;
		public bool Splicing;
	}
}
