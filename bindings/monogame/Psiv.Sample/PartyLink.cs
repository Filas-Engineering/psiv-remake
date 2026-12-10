using System.Net;
using System.Net.Sockets;

namespace Psiv.Sample;

// One other player on a TCP socket. The host picks the seed and waits; the guest reads it before creating a session.
// Every frame both sides send the keys they are holding, then read the other side, and the game applies the union.
public sealed class PartyLink : IDisposable
{
	private readonly TcpClient _client;
	private readonly NetworkStream _stream;
	private readonly object _gate = new();

	public bool IsHost { get; }
	public int Port { get; private set; }
	public ulong Seed { get; private set; }
	public string? ResumeText { get; private set; }
	public string? RelayAddress { get; private set; }
	public string? RoomCode { get; private set; }

	private PartyLink(TcpClient client, bool host, ulong seed)
	{
		_client = client;
		_stream = client.GetStream();
		_client.NoDelay = true;
		IsHost = host;
		Seed = seed;
	}

	public static PartyLink Listen(int port, ulong seed, string? resume = null)
	{
		using var listener = new TcpListener(IPAddress.Any, port);
		listener.Start();
		TcpClient client = listener.AcceptTcpClient();
		var link = new PartyLink(client, true, seed) { Port = port };
		link.WriteHello(resume);
		return link;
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

	// Connects out to a relay, which answers with a room code, then sends the same hello Listen sends.
	public static PartyLink HostRelay(string address, ulong seed, string? resume = null, string? room = null)
	{
		(string host, int port) = Split(address);
		var client = new TcpClient();
		client.Connect(host, port);
		var link = new PartyLink(client, true, seed) { RelayAddress = address };
		link.WriteAscii(room is { Length: > 0 } kept ? "host " + kept + "\n" : "host\n");
		string answer = link.ReadAsciiLine();
		if (!answer.StartsWith("code ", StringComparison.Ordinal) || answer.Length < 6)
		{
			link.Dispose();
			throw new IOException("the relay did not give a room");
		}
		link.RoomCode = answer[5..].Trim();
		link.WriteHello(resume);
		return link;
	}

	// Connects out to a relay's room, then reads the host's hello.
	public static PartyLink JoinRelay(string address, string code)
	{
		(string host, int port) = Split(address);
		var client = new TcpClient();
		client.Connect(host, port);
		var link = new PartyLink(client, false, 0) { RelayAddress = address, RoomCode = code.Trim() };
		link.WriteAscii("join " + link.RoomCode + "\n");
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
		if (ReadByte() == 1)
		{
			int count = ReadInt32();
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
		while (bytes.Count < 32)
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

	private void WriteHello(string? resume)
	{
		WriteByte(1);
		WriteUInt64(Seed);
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

	public (int[] Keys, int[] Buttons) Exchange(int[] keys, int[] buttons)
	{
		lock (_gate)
		{
			WritePad(keys, buttons);
			return ReadPad();
		}
	}

	public void Dispose()
	{
		_stream.Dispose();
		_client.Dispose();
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
