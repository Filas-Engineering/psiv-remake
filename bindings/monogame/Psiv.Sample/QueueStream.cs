namespace Psiv.Sample;

// Bytes a page's socket has handed over, read back in order, with what is written going out through `Sent`. A browser's
// one thread cannot wait on a socket, so the party link over this stream asks what is buffered before it reads
// (PartyLink.FrameReady and the Try methods) and never waits.
public sealed class QueueStream : Stream
{
	private byte[] _bytes = new byte[4096];
	private int _head;
	private int _count;

	public Action<byte[]>? Sent { get; set; }

	public int Buffered => _count;

	public void Push(ReadOnlySpan<byte> data)
	{
		if (_head + _count + data.Length > _bytes.Length)
		{
			var next = new byte[Math.Max(_bytes.Length, (_count + data.Length) * 2)];
			Array.Copy(_bytes, _head, next, 0, _count);
			_bytes = next;
			_head = 0;
		}
		data.CopyTo(_bytes.AsSpan(_head + _count));
		_count += data.Length;
	}

	public byte At(int index) => _bytes[_head + index];

	public override int Read(byte[] buffer, int offset, int count)
	{
		int n = Math.Min(count, _count);
		Array.Copy(_bytes, _head, buffer, offset, n);
		_head += n;
		_count -= n;
		return n;
	}

	public override int Read(Span<byte> buffer)
	{
		int n = Math.Min(buffer.Length, _count);
		_bytes.AsSpan(_head, n).CopyTo(buffer);
		_head += n;
		_count -= n;
		return n;
	}

	public override void Write(byte[] buffer, int offset, int count) => Sent?.Invoke(buffer.AsSpan(offset, count).ToArray());

	public override void Write(ReadOnlySpan<byte> buffer) => Sent?.Invoke(buffer.ToArray());

	public override bool CanRead => true;
	public override bool CanSeek => false;
	public override bool CanWrite => true;
	public override long Length => throw new NotSupportedException();
	public override long Position { get => throw new NotSupportedException(); set => throw new NotSupportedException(); }
	public override void Flush() { }
	public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();
	public override void SetLength(long value) => throw new NotSupportedException();
}
