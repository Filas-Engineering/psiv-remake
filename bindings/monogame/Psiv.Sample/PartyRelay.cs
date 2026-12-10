using System.Net;
using System.Net.Sockets;
using System.Text;

namespace Psiv.Sample;

// Pairs two outbound connections. Neither player accepts one. A line "host" or "host CODE" is answered
// "code CODE". A line "join CODE" is answered "ok" or "no". After that the two sockets are copied both ways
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
		bool start;
		lock (Gate)
		{
			if (code is not null && Rooms.TryGetValue(code, out Room? existing) && existing.Host is not { Connected: true })
			{
				room = existing;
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
			start = room.Guest is { Connected: true } && !room.Splicing;
			if (start)
			{
				room.Splicing = true;
			}
		}
		WriteLine(stream, "code " + room.Code);
		if (start && room.Guest is { } guest)
		{
			Splice(room, client, guest);
		}
	}

	private static void Join(TcpClient client, NetworkStream stream, string code)
	{
		Room? room;
		bool start;
		lock (Gate)
		{
			if (!Rooms.TryGetValue(code, out room) || room.Host is not { Connected: true } || room.Guest is { Connected: true })
			{
				WriteLine(stream, "no");
				client.Close();
				return;
			}
			room.Guest = client;
			start = !room.Splicing;
			room.Splicing = true;
		}
		WriteLine(stream, "ok");
		if (start && room.Host is { } host)
		{
			Splice(room, host, client);
		}
	}

	private static void Splice(Room room, TcpClient host, TcpClient guest)
	{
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
			room.Host = null;
			room.Guest = null;
			room.Splicing = false;
		}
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
