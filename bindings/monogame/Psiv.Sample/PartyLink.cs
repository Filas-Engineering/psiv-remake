using System.Net;
using System.Net.Sockets;

namespace Psiv.Sample;

// One other player on a TCP socket. The host picks the seed and waits; the guest reads it before creating a session.
// Every frame both sides send the actions their own bindings resolved, then read the other side.

// What one player did this frame, already resolved on their machine. ClickX is -1 when they did not click.
public readonly struct LinkFrame(int down, int pressed, int clickX, int clickY, int[] keys, int[] buttons, int state)
{
	public int Down { get; } = down;
	public int Pressed { get; } = pressed;
	public int ClickX { get; } = clickX;
	public int ClickY { get; } = clickY;
	public int[] Keys { get; } = keys;
	public int[] Buttons { get; } = buttons;
	// Where the sender's game was when it sent this frame. Both sides compare it with their own record of that frame.
	public int State { get; } = state;
}
public sealed class PartyLink : IDisposable
{
	private readonly TcpClient? _client;
	private readonly Stream _stream;
	// Set for a link over a page's socket, which never waits: what is buffered says what can be read.
	private readonly QueueStream? _queue;
	private readonly object _gate = new();

	public bool IsHost { get; }
	public int Port { get; private set; }
	public ulong Seed { get; private set; }
	public bool HostAlwaysRun { get; private set; }
	public string? ResumeText { get; private set; }
	public string? RelayAddress { get; private set; }
	public string? RoomCode { get; private set; }
	// What the relay gave the host with the room: the host shows it to take the room back after a drop.
	public string? RoomSecret { get; private set; }
	private const int MaxResume = 16 * 1024 * 1024;

	private PartyLink(TcpClient client, bool host, ulong seed)
	{
		_client = client;
		_stream = client.GetStream();
		_client.NoDelay = true;
		IsHost = host;
		Seed = seed;
	}

	private PartyLink(QueueStream queue, bool host, ulong seed)
	{
		_queue = queue;
		_stream = queue;
		IsHost = host;
		Seed = seed;
	}

	// A link over a page's socket, which the browser fills (`QueueStream.Push`) and which sends through `Sent`.
	public static PartyLink OverQueue(QueueStream queue, bool host, ulong seed) => new(queue, host, seed);

	// The relay's side of the handshake without waiting, for a page: send the request, then ask each Try until it says yes.
	public void BeginHost(string? room = null, string? secret = null)
	{
		string kept = room?.Trim().ToUpperInvariant() ?? "";
		WriteAscii(kept.Length > 0 ? "host " + kept + (string.IsNullOrEmpty(secret) ? "" : " " + secret) + "\n" : "host\n");
	}

	public bool TryReadCode()
	{
		if (!LineReady())
		{
			return false;
		}
		string answer = ReadAsciiLine();
		if (!answer.StartsWith("code ", StringComparison.Ordinal) || answer.Length < 6)
		{
			throw new IOException("the relay did not give a room");
		}
		string[] given = answer[5..].Split(' ', StringSplitOptions.RemoveEmptyEntries);
		RoomCode = given[0].ToUpperInvariant();
		RoomSecret = given.Length > 1 ? given[1] : null;
		return true;
	}

	public bool TryReadJoined()
	{
		if (!LineReady())
		{
			return false;
		}
		if (ReadAsciiLine() != "joined")
		{
			throw new IOException("the other player did not join");
		}
		return true;
	}

	public void BeginJoin(string code)
	{
		RoomCode = code.Trim().ToUpperInvariant();
		WriteAscii("join " + RoomCode + "\n");
	}

	public bool TryReadOk()
	{
		if (!LineReady())
		{
			return false;
		}
		if (ReadAsciiLine() != "ok")
		{
			throw new IOException("there is no room " + RoomCode);
		}
		return true;
	}

	public bool TryReadHello()
	{
		if (!HelloReady())
		{
			return false;
		}
		ReadHello();
		return true;
	}

	// Whether the frame the other player sent is all here.
	public bool FrameReady()
	{
		QueueStream q = _queue ?? throw new InvalidOperationException("a link over a socket waits on it");
		if (q.Buffered < 22)
		{
			return false;
		}
		int keys = q.At(20) | q.At(21) << 8;
		int at = 22 + 4 * keys;
		if (q.Buffered < at + 2)
		{
			return false;
		}
		int buttons = q.At(at) | q.At(at + 1) << 8;
		return q.Buffered >= at + 2 + 4 * buttons;
	}

	private bool LineReady()
	{
		QueueStream q = _queue ?? throw new InvalidOperationException("a link over a socket waits on it");
		for (int i = 0; i < q.Buffered && i < 80; i++)
		{
			if (q.At(i) == (byte)'\n')
			{
				return true;
			}
		}
		return false;
	}

	private bool HelloReady()
	{
		QueueStream q = _queue ?? throw new InvalidOperationException("a link over a socket waits on it");
		if (q.Buffered < 11)
		{
			return false;
		}
		if (q.At(10) != 1)
		{
			return true;
		}
		if (q.Buffered < 15)
		{
			return false;
		}
		long count = (uint)(q.At(11) | q.At(12) << 8 | q.At(13) << 16 | q.At(14) << 24);
		return count > MaxResume || q.Buffered >= 15 + count;
	}

	// Accepts one guest and returns before the hello, so the host can save at that moment and send the text.
	public static PartyLink Listen(int port, ulong seed)
	{
		using var listener = new TcpListener(IPAddress.Any, port);
		listener.Start();
		TcpClient client = listener.AcceptTcpClient();
		return new PartyLink(client, true, seed) { Port = port };
	}

	public static PartyLink Connect(string address)
	{
		(string host, int port) = Split(address);
		var client = new TcpClient();
		client.Connect(host, port);
		var link = new PartyLink(client, false, 0);
		link.ReadHello();
		return link;
	}

	// Connects out to a relay and reads the room code. The hello waits until WaitUntilJoined.
	public static PartyLink HostRelay(string address, ulong seed, string? room = null, string? secret = null)
	{
		(string host, int port) = Split(address);
		var client = new TcpClient();
		client.Connect(host, port);
		var link = new PartyLink(client, true, seed) { RelayAddress = address };
		string kept = room?.Trim().ToUpperInvariant() ?? "";
		link.WriteAscii(kept.Length > 0 ? "host " + kept + (string.IsNullOrEmpty(secret) ? "" : " " + secret) + "\n" : "host\n");
		string answer = link.ReadAsciiLine();
		if (!answer.StartsWith("code ", StringComparison.Ordinal) || answer.Length < 6)
		{
			link.Dispose();
			throw new IOException("the relay did not give a room");
		}
		string[] given = answer[5..].Split(' ', StringSplitOptions.RemoveEmptyEntries);
		link.RoomCode = given[0].ToUpperInvariant();
		link.RoomSecret = given.Length > 1 ? given[1] : null;
		return link;
	}

	// Blocks until the relay says the other player is on the socket. The hello is still unsent.
	public void WaitUntilJoined()
	{
		if (ReadAsciiLine() != "joined")
		{
			Dispose();
			throw new IOException("the other player did not join");
		}
	}

	// Connects out to a relay's room, then reads the host's hello.
	public static PartyLink JoinRelay(string address, string code)
	{
		(string host, int port) = Split(address);
		var client = new TcpClient();
		client.Connect(host, port);
		string room = code.Trim().ToUpperInvariant();
		var link = new PartyLink(client, false, 0) { RelayAddress = address, RoomCode = room };
		link.WriteAscii("join " + room + "\n");
		if (link.ReadAsciiLine() != "ok")
		{
			link.Dispose();
			throw new IOException("there is no room " + code);
		}
		link.ReadHello();
		return link;
	}

	private void ReadHello()
	{
		byte version = ReadByte();
		if (version != 1)
		{
			Dispose();
			throw new IOException($"party link version {version} is not 1");
		}
		Seed = ReadUInt64();
		HostAlwaysRun = ReadByte() == 1;
		if (ReadByte() == 1)
		{
			int count = ReadInt32();
			if (count < 0 || count > MaxResume)
			{
				Dispose();
				throw new IOException($"the saved game the other player sent is {count} bytes");
			}
			var bytes = new byte[count];
			ReadExact(bytes);
			ResumeText = System.Text.Encoding.UTF8.GetString(bytes);
		}
	}

	private void WriteAscii(string text)
	{
		byte[] bytes = System.Text.Encoding.ASCII.GetBytes(text);
		_stream.Write(bytes);
		_stream.Flush();
	}

	private string ReadAsciiLine()
	{
		var bytes = new List<byte>();
		while (bytes.Count < 80)
		{
			byte value = ReadByte();
			if (value == (byte)'\n')
			{
				return System.Text.Encoding.ASCII.GetString(bytes.ToArray()).Trim();
			}
			if (value != (byte)'\r')
			{
				bytes.Add(value);
			}
		}
		throw new IOException("the relay's answer was too long");
	}

	public void WriteHello(string? resume, bool alwaysRun)
	{
		WriteByte(1);
		WriteUInt64(Seed);
		WriteByte(alwaysRun ? (byte)1 : (byte)0);
		if (string.IsNullOrEmpty(resume))
		{
			WriteByte(0);
			return;
		}
		WriteByte(1);
		byte[] text = System.Text.Encoding.UTF8.GetBytes(resume);
		WriteInt32(text.Length);
		_stream.Write(text);
	}

	public void Send(LinkFrame frame)
	{
		lock (_gate)
		{
			WriteFrame(frame);
		}
	}

	public LinkFrame Receive()
	{
		lock (_gate)
		{
			if (_client is not null)
			{
				_client.ReceiveTimeout = 3000;
			}
			try
			{
				return ReadFrame();
			}
			finally
			{
				if (_client is not null)
				{
					_client.ReceiveTimeout = 0;
				}
			}
		}
	}

	public LinkFrame Exchange(LinkFrame frame)
	{
		lock (_gate)
		{
			WriteFrame(frame);
			_client!.ReceiveTimeout = 3000;
			try
			{
				return ReadFrame();
			}
			finally
			{
				_client.ReceiveTimeout = 0;
			}
		}
	}

	private void WriteFrame(LinkFrame frame)
	{
		WriteInt32(frame.Down);
		WriteInt32(frame.Pressed);
		WriteInt32(frame.ClickX);
		WriteInt32(frame.ClickY);
		WriteInt32(frame.State);
		WritePad(frame.Keys, frame.Buttons);
	}

	private LinkFrame ReadFrame()
	{
		int down = ReadInt32();
		int pressed = ReadInt32();
		int clickX = ReadInt32();
		int clickY = ReadInt32();
		int state = ReadInt32();
		(int[] keys, int[] buttons) = ReadPad();
		return new LinkFrame(down, pressed, clickX, clickY, keys, buttons, state);
	}

	// Two sockets on this machine trade one frame. Returns 0 when the bytes come back unchanged.
	public static int SelfCheck()
	{
		var listener = new TcpListener(IPAddress.Loopback, 0);
		listener.Start();
		int port = ((IPEndPoint)listener.LocalEndpoint!).Port;
		Task<LinkFrame> host = Task.Run(() =>
		{
			using TcpClient client = listener.AcceptTcpClient();
			using var link = new PartyLink(client, true, 1) { Port = port };
			return link.Exchange(new LinkFrame(1, 2, -1, -1, [13], [64], 7));
		});
		using var guestClient = new TcpClient();
		guestClient.Connect(IPAddress.Loopback, port);
		using var guest = new PartyLink(guestClient, false, 0);
		LinkFrame back = guest.Exchange(new LinkFrame(4, 8, 10, 20, [65], [], 9));
		LinkFrame got = host.Result;
		listener.Stop();
		bool ok = back.Down == 1 && back.Pressed == 2 && back.ClickX == -1 && back.Keys is [13] && back.State == 7
			&& got.Down == 4 && got.Pressed == 8 && got.ClickX == 10 && got.ClickY == 20 && got.Keys is [65] && got.State == 9;
		return ok ? 0 : 1;
	}

	public void Dispose()
	{
		_stream.Dispose();
		_client?.Dispose();
	}

	private static (string Host, int Port) Split(string address)
	{
		int colon = address.LastIndexOf(':');
		if (colon > 0 && int.TryParse(address[(colon + 1)..], out int port))
		{
			return (address[..colon], port);
		}
		return (address, 7777);
	}

	private void WritePad(int[] keys, int[] buttons)
	{
		WriteUInt16(keys.Length);
		foreach (int key in keys)
		{
			WriteInt32(key);
		}
		WriteUInt16(buttons.Length);
		foreach (int button in buttons)
		{
			WriteInt32(button);
		}
	}

	private (int[] Keys, int[] Buttons) ReadPad()
	{
		int keys = ReadUInt16();
		var keyList = new int[keys];
		for (int i = 0; i < keys; i++)
		{
			keyList[i] = ReadInt32();
		}
		int buttons = ReadUInt16();
		var buttonList = new int[buttons];
		for (int i = 0; i < buttons; i++)
		{
			buttonList[i] = ReadInt32();
		}
		return (keyList, buttonList);
	}

	private void WriteByte(byte value)
	{
		_stream.WriteByte(value);
	}

	private byte ReadByte()
	{
		int value = _stream.ReadByte();
		if (value < 0)
		{
			throw new EndOfStreamException("the other player left");
		}
		return (byte)value;
	}

	private void WriteUInt16(int value)
	{
		Span<byte> bytes = stackalloc byte[2];
		System.Buffers.Binary.BinaryPrimitives.WriteUInt16LittleEndian(bytes, (ushort)value);
		_stream.Write(bytes);
	}

	private int ReadUInt16()
	{
		Span<byte> bytes = stackalloc byte[2];
		ReadExact(bytes);
		return System.Buffers.Binary.BinaryPrimitives.ReadUInt16LittleEndian(bytes);
	}

	private void WriteInt32(int value)
	{
		Span<byte> bytes = stackalloc byte[4];
		System.Buffers.Binary.BinaryPrimitives.WriteInt32LittleEndian(bytes, value);
		_stream.Write(bytes);
	}

	private int ReadInt32()
	{
		Span<byte> bytes = stackalloc byte[4];
		ReadExact(bytes);
		return System.Buffers.Binary.BinaryPrimitives.ReadInt32LittleEndian(bytes);
	}

	private void WriteUInt64(ulong value)
	{
		Span<byte> bytes = stackalloc byte[8];
		System.Buffers.Binary.BinaryPrimitives.WriteUInt64LittleEndian(bytes, value);
		_stream.Write(bytes);
	}

	private ulong ReadUInt64()
	{
		Span<byte> bytes = stackalloc byte[8];
		ReadExact(bytes);
		return System.Buffers.Binary.BinaryPrimitives.ReadUInt64LittleEndian(bytes);
	}

	private void ReadExact(Span<byte> bytes)
	{
		int got = 0;
		while (got < bytes.Length)
		{
			int n = _stream.Read(bytes[got..]);
			if (n == 0)
			{
				throw new EndOfStreamException("the other player left");
			}
			got += n;
		}
	}

	private void ReadExact(byte[] bytes) => ReadExact(bytes.AsSpan());
}
