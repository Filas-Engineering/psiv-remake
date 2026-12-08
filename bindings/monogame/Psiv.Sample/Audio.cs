using System.Runtime.InteropServices;

using Microsoft.Xna.Framework.Audio;

namespace Psiv.Sample;

// Everything the sample plays goes through this: one music track at a time, one ambient loop, one-shot cues, and a
// volume per group. Sounds are named by id; the implementation turns ids into sound (Synth generates them here).
// Replace it to put real audio behind the same screens.
public interface IAudioOut
{
	// The track or loop playing (or fading in), "" for none.
	string Music { get; }
	string Ambient { get; }
	// A new track fades in over `fadeMs` while the one before fades out; 0 switches at once.
	void PlayMusic(string track, int fadeMs);
	void StopMusic(int fadeMs);
	// Holds the music where it is, and lets it go on from there.
	void PauseMusic();
	void ResumeMusic();
	void PlayAmbient(string sound, int fadeMs);
	void StopAmbient(int fadeMs);
	void PlayCue(string cue);
	// A cue on a voice of its own: playing it again cuts the copy still sounding and starts it over, and StopCue silences it.
	void RestartCue(string cue);
	void StopCue(string cue);
	// Percentages, from the profile's music, ambient and effects volumes.
	void SetVolumes(int music, int ambient, int effects);
	void Update(int dtMs);
	// The asset directory's sound files replace the generated sound of the ids they name, from the next time each plays;
	// null goes back to generated sound for every id.
	void UseAssets(AssetManifest? assets);
}

// Silent: keeps what is playing and a log of every call, for headless runs, --mute and machines without an audio
// device, so scripts can assert on what would have played.
public class RecordingAudio : IAudioOut
{
	private const int MostCalls = 4096;

	private readonly List<string> _calls = [];
	// Calls dropped from the front of the log once it is full, so marks stay valid.
	private int _dropped;

	public string Music { get; private set; } = "";
	public string Ambient { get; private set; } = "";
	public (int Music, int Ambient, int Effects) Volumes { get; private set; } = (-1, -1, -1);

	// Every call so far, counting those no longer kept.
	public int CallCount => _dropped + _calls.Count;

	public IEnumerable<string> CallsSince(int mark) => _calls.Skip(Math.Max(0, mark - _dropped));

	private void Record(string call)
	{
		_calls.Add(call);
		if (_calls.Count > MostCalls)
		{
			_calls.RemoveAt(0);
			_dropped++;
		}
	}

	public virtual void PlayMusic(string track, int fadeMs)
	{
		if (track != Music)
		{
			Music = track;
			Record($"music {track} fade {fadeMs}");
		}
	}

	public bool MusicPaused { get; private set; }

	public virtual void PauseMusic()
	{
		if (!MusicPaused)
		{
			MusicPaused = true;
			Record("music pause");
		}
	}

	public virtual void ResumeMusic()
	{
		if (MusicPaused)
		{
			MusicPaused = false;
			Record("music resume");
		}
	}

	public virtual void StopMusic(int fadeMs)
	{
		if (Music.Length > 0)
		{
			Music = "";
			Record($"music stop fade {fadeMs}");
		}
	}

	public virtual void PlayAmbient(string sound, int fadeMs)
	{
		if (sound != Ambient)
		{
			Ambient = sound;
			Record($"ambient {sound} fade {fadeMs}");
		}
	}

	public virtual void StopAmbient(int fadeMs)
	{
		if (Ambient.Length > 0)
		{
			Ambient = "";
			Record($"ambient stop fade {fadeMs}");
		}
	}

	public virtual void PlayCue(string cue) => Record("cue " + cue);

	// The cues on a voice of their own (RestartCue) that are sounding.
	private readonly HashSet<string> _restarted = [];

	public virtual void RestartCue(string cue)
	{
		_restarted.Add(cue);
		Record("cue " + cue);
	}

	public virtual void StopCue(string cue)
	{
		if (_restarted.Remove(cue))
		{
			Record("cuestop " + cue);
		}
	}

	public virtual void SetVolumes(int music, int ambient, int effects)
	{
		if (Volumes != (music, ambient, effects))
		{
			Volumes = (music, ambient, effects);
			Record($"volumes {music} {ambient} {effects}");
		}
	}

	public virtual void Update(int dtMs)
	{
	}

	public virtual void UseAssets(AssetManifest? assets)
	{
	}
}

// Plays the generated sounds through MonoGame, keeping the same state and log as the silent one. Cues are generated
// when it starts, tracks and loops the first time each plays.
public sealed class MonoGameAudio : RecordingAudio, IDisposable
{
	// A looping instance fading toward a gain; one that has faded out is stopped and dropped.
	private sealed class Loop(SoundEffectInstance instance, float gain, float target, int fadeMs, float scale)
	{
		public SoundEffectInstance Instance { get; } = instance;
		// The sound file's gain from the manifest; 1 for generated sound.
		public float Scale { get; } = scale;
		public float Gain { get; set; } = gain;
		public float Target { get; set; } = target;
		public float PerMs { get; set; } = fadeMs <= 0 ? 1f : 1f / fadeMs;
	}

	private readonly Action<string> _log;
	private readonly Dictionary<(SoundKind, string), (SoundEffect Effect, float Gain)> _sounds = [];
	private AssetManifest? _assets;
	// Sounds a reload replaced, kept until the end since an instance of one may still be playing.
	private readonly List<SoundEffect> _retired = [];
	private readonly List<Loop> _music = [];
	private readonly List<Loop> _ambient = [];
	private bool _failed;

	private MonoGameAudio(Action<string> log)
	{
		_log = log;
		foreach (string cue in Synth.SampleCues)
		{
			Sound(SoundKind.Cue, cue);
		}
	}

	// MonoGame audio, or the silent recorder with one log line when there is no device to play on (CI, Xvfb,
	// containers) or `mute` asks for none.
	public static RecordingAudio Create(bool mute, Action<string> log)
	{
		if (mute)
		{
			return new RecordingAudio();
		}
		try
		{
			return new MonoGameAudio(log);
		}
		catch (Exception e)
		{
			log($"audio: no device ({e.GetType().Name}: {e.Message}); playing silently");
			return new RecordingAudio();
		}
	}

	// One-shot files and generated sounds can use a static OpenAL buffer.
	private (SoundEffect Effect, float Gain) Sound(SoundKind kind, string id)
	{
		if (!_sounds.TryGetValue((kind, id), out var sound))
		{
			if (_assets?.Audio.FirstOrDefault(a => a.Kind == kind && a.Id == id) is { } file)
			{
				PcmSound pcm = SoundFile.Read(_assets.Full(file.Path));
				byte[] bytes = MemoryMarshal.AsBytes(pcm.Samples.AsSpan()).ToArray();
				AudioChannels channels = pcm.Channels == 2 ? AudioChannels.Stereo : AudioChannels.Mono;
				sound = (new SoundEffect(bytes, pcm.Rate, channels), file.Gain);
			}
			else
			{
				short[] pcm = Synth.Generate(kind, id);
				sound = (new SoundEffect(MemoryMarshal.AsBytes(pcm.AsSpan()).ToArray(), Synth.Rate, AudioChannels.Mono), 1f);
			}
			_sounds[(kind, id)] = sound;
		}
		return sound;
	}

	// Sounds already built are dropped, so each comes from its file or Synth the next time it plays; what plays now goes on.
	public override void UseAssets(AssetManifest? assets)
	{
		_assets = assets;
		_retired.AddRange(_sounds.Values.Select(s => s.Effect));
		_sounds.Clear();
	}

	// A device that goes away mid-run leaves the sample silent, not crashed.
	private void Guard(Action play)
	{
		if (_failed)
		{
			return;
		}
		try
		{
			play();
		}
		catch (Exception e)
		{
			_failed = true;
			_log($"audio: playback failed ({e.GetType().Name}: {e.Message}); playing silently from now on");
			foreach (Loop loop in _music.Concat(_ambient))
			{
				loop.Instance.Dispose();
			}
			_music.Clear();
			_ambient.Clear();
		}
	}

	private static void FadeOutAll(List<Loop> loops, int fadeMs)
	{
		foreach (Loop loop in loops)
		{
			loop.Target = 0f;
			loop.PerMs = fadeMs <= 0 ? 1f : 1f / fadeMs;
		}
	}

	// DesktopGL loops an entire static buffer. Queue PCM across the file's loop boundary so the intro plays once.
	private static DynamicSoundEffectInstance FileLoop(PcmSound pcm, AudioEntry file)
	{
		var channels = pcm.Channels == 2 ? AudioChannels.Stereo : AudioChannels.Mono;
		var stream = new DynamicSoundEffectInstance(pcm.Rate, channels);
		int frameBytes = pcm.Channels * sizeof(short);
		int start = checked(file.LoopStart * frameBytes);
		int end = checked(file.LoopEnd * frameBytes);
		int position = 0;
		byte[] buffer = new byte[(pcm.Rate / 4) * frameBytes];

		void Refill(object? sender, EventArgs args)
		{
			while (stream.PendingBufferCount < 3)
			{
				int written = 0;
				while (written < buffer.Length)
				{
					int count = Math.Min(end - position, buffer.Length - written);
					Buffer.BlockCopy(pcm.Samples, position, buffer, written, count);
					written += count;
					position += count;
					if (position == end)
					{
						position = start;
					}
				}
				stream.SubmitBuffer(buffer);
			}
		}

		try
		{
			Refill(null, EventArgs.Empty);
			stream.BufferNeeded += Refill;
			return stream;
		}
		catch
		{
			stream.Dispose();
			throw;
		}
	}

	private void Start(List<Loop> loops, SoundKind kind, string id, int fadeMs)
	{
		FadeOutAll(loops, fadeMs);
		SoundEffectInstance instance;
		float scale;
		if (_assets?.Audio.FirstOrDefault(a => a.Kind == kind && a.Id == id) is { } file)
		{
			instance = FileLoop(SoundFile.Read(_assets.Full(file.Path)), file);
			scale = file.Gain;
		}
		else
		{
			(SoundEffect effect, float gainScale) = Sound(kind, id);
			instance = effect.CreateInstance();
			instance.IsLooped = true;
			scale = gainScale;
		}
		float gain = fadeMs <= 0 ? 1f : 0f;
		instance.Volume = 0f;
		instance.Play();
		loops.Add(new Loop(instance, gain, 1f, fadeMs, scale));
	}

	public override void PlayMusic(string track, int fadeMs)
	{
		bool changed = track != Music;
		base.PlayMusic(track, fadeMs);
		if (changed)
		{
			Guard(() => Start(_music, SoundKind.Music, track, fadeMs));
		}
	}

	public override void StopMusic(int fadeMs)
	{
		base.StopMusic(fadeMs);
		FadeOutAll(_music, fadeMs);
	}

	public override void PauseMusic()
	{
		base.PauseMusic();
		Guard(() => _music.ForEach(loop => loop.Instance.Pause()));
	}

	public override void ResumeMusic()
	{
		base.ResumeMusic();
		Guard(() => _music.ForEach(loop => loop.Instance.Resume()));
	}

	public override void PlayAmbient(string sound, int fadeMs)
	{
		bool changed = sound != Ambient;
		base.PlayAmbient(sound, fadeMs);
		if (changed)
		{
			Guard(() => Start(_ambient, SoundKind.Ambient, sound, fadeMs));
		}
	}

	public override void StopAmbient(int fadeMs)
	{
		base.StopAmbient(fadeMs);
		FadeOutAll(_ambient, fadeMs);
	}

	public override void PlayCue(string cue)
	{
		base.PlayCue(cue);
		if (Volumes.Effects > 0)
		{
			Guard(() =>
			{
				(SoundEffect effect, float gain) = Sound(SoundKind.Cue, cue);
				effect.Play(Math.Clamp(Volumes.Effects / 100f * gain, 0f, 1f), 0f, 0f);
			});
		}
	}

	// The voices of RestartCue, by cue.
	private readonly Dictionary<string, SoundEffectInstance> _voices = [];

	public override void RestartCue(string cue)
	{
		base.RestartCue(cue);
		StopVoice(cue);
		if (Volumes.Effects > 0)
		{
			Guard(() =>
			{
				(SoundEffect effect, float gain) = Sound(SoundKind.Cue, cue);
				SoundEffectInstance voice = effect.CreateInstance();
				voice.Volume = Math.Clamp(Volumes.Effects / 100f * gain, 0f, 1f);
				voice.Play();
				_voices[cue] = voice;
			});
		}
	}

	public override void StopCue(string cue)
	{
		base.StopCue(cue);
		StopVoice(cue);
	}

	private void StopVoice(string cue)
	{
		if (_voices.Remove(cue, out SoundEffectInstance? voice))
		{
			Guard(() =>
			{
				voice.Stop();
				voice.Dispose();
			});
		}
	}

	public override void Update(int dtMs)
	{
		Guard(() =>
		{
			Step(_music, Volumes.Music, dtMs);
			Step(_ambient, Volumes.Ambient, dtMs);
		});
	}

	private static void Step(List<Loop> loops, int volume, int dtMs)
	{
		for (int i = loops.Count - 1; i >= 0; i--)
		{
			Loop loop = loops[i];
			float step = loop.PerMs * dtMs;
			loop.Gain = loop.Gain < loop.Target ? Math.Min(loop.Target, loop.Gain + step) : Math.Max(loop.Target, loop.Gain - step);
			if (loop.Gain <= 0f && loop.Target <= 0f)
			{
				loop.Instance.Stop();
				loop.Instance.Dispose();
				loops.RemoveAt(i);
				continue;
			}
			loop.Instance.Volume = Math.Clamp(loop.Gain * loop.Scale * Math.Max(0, volume) / 100f, 0f, 1f);
		}
	}

	public void Dispose()
	{
		foreach (Loop loop in _music.Concat(_ambient))
		{
			loop.Instance.Dispose();
		}
		foreach (SoundEffectInstance voice in _voices.Values)
		{
			voice.Dispose();
		}
		_voices.Clear();
		foreach (SoundEffect effect in _sounds.Values.Select(s => s.Effect).Concat(_retired))
		{
			effect.Dispose();
		}
		_sounds.Clear();
	}
}
