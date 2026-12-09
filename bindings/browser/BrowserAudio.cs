using System.Runtime.InteropServices.JavaScript;
using System.Runtime.Versioning;
using System.Text;

using Psiv.Sample;

namespace Psiv.Browser;

// Plays the asset directory's sound files through Web Audio (audio.js), keeping the same state and log as the silent
// recorder. Each file is fetched from game/assets/<path> the first time it plays, with .wav served as .ogg; the WAV
// stays in the virtual file system for its header, whose rate turns the manifest's loop frames into seconds. Ids
// without a file play nothing. Fades run on the audio clock, so Update has nothing to do.
[SupportedOSPlatform("browser")]
public sealed partial class BrowserAudio : RecordingAudio
{
	private AssetManifest? _assets;
	private readonly Dictionary<string, int> _rates = [];

	public override void UseAssets(AssetManifest? assets)
	{
		_assets = assets;
		_rates.Clear();
	}

	public override void PlayMusic(string track, int fadeMs)
	{
		bool changed = track != Music;
		base.PlayMusic(track, fadeMs);
		if (changed)
		{
			StartLoop("music", SoundKind.Music, track, fadeMs);
		}
	}

	public override void StopMusic(int fadeMs)
	{
		base.StopMusic(fadeMs);
		Js.StopLoop("music", fadeMs);
	}

	public override void PauseMusic()
	{
		base.PauseMusic();
		Js.PauseLoop("music");
	}

	public override void ResumeMusic()
	{
		base.ResumeMusic();
		Js.ResumeLoop("music");
	}

	public override void PlayAmbient(string sound, int fadeMs)
	{
		bool changed = sound != Ambient;
		base.PlayAmbient(sound, fadeMs);
		if (changed)
		{
			StartLoop("ambient", SoundKind.Ambient, sound, fadeMs);
		}
	}

	public override void StopAmbient(int fadeMs)
	{
		base.StopAmbient(fadeMs);
		Js.StopLoop("ambient", fadeMs);
	}

	public override void PlayCue(string cue)
	{
		base.PlayCue(cue);
		if (Volumes.Effects > 0 && File(SoundKind.Cue, cue) is { } file)
		{
			Js.PlayCue(file.Path, file.Gain);
		}
	}

	public override void RestartCue(string cue)
	{
		base.RestartCue(cue);
		Js.StopCue(cue);
		if (Volumes.Effects > 0 && File(SoundKind.Cue, cue) is { } file)
		{
			Js.RestartCue(cue, file.Path, file.Gain);
		}
	}

	public override void StopCue(string cue)
	{
		base.StopCue(cue);
		Js.StopCue(cue);
	}

	public override void SetVolumes(int music, int ambient, int effects)
	{
		if (Volumes == (music, ambient, effects))
		{
			return;
		}
		base.SetVolumes(music, ambient, effects);
		Js.SetVolumes(music / 100.0, ambient / 100.0, effects / 100.0);
	}

	private AudioEntry? File(SoundKind kind, string id) => _assets?.Audio.FirstOrDefault(a => a.Kind == kind && a.Id == id);

	// An id without a file still fades out what played before it.
	private void StartLoop(string channel, SoundKind kind, string id, int fadeMs)
	{
		if (File(kind, id) is not { } file || Rate(file.Path) is not int rate)
		{
			Js.StopLoop(channel, fadeMs);
			return;
		}
		Js.PlayLoop(channel, file.Path, (double)file.LoopStart / rate, (double)file.LoopEnd / rate, file.Gain, fadeMs);
	}

	private int? Rate(string path)
	{
		if (!_rates.TryGetValue(path, out int rate))
		{
			if (_assets is null || WavRate(_assets.Full(path)) is not int read)
			{
				return null;
			}
			_rates[path] = rate = read;
		}
		return rate;
	}

	// The fmt chunk's sample rate, or null when the file is not a WAV with one.
	internal static int? WavRate(string path)
	{
		try
		{
			using var r = new BinaryReader(System.IO.File.OpenRead(path), Encoding.ASCII);
			Stream s = r.BaseStream;
			if (s.Length < 12 || new string(r.ReadChars(4)) != "RIFF")
			{
				return null;
			}
			r.ReadInt32();
			if (new string(r.ReadChars(4)) != "WAVE")
			{
				return null;
			}
			while (s.Position + 8 <= s.Length)
			{
				string id = new(r.ReadChars(4));
				long size = r.ReadUInt32();
				long next = s.Position + size + (size & 1);
				if (id == "fmt " && size >= 8)
				{
					r.ReadInt16();
					r.ReadInt16();
					int rate = r.ReadInt32();
					return rate > 0 ? rate : null;
				}
				s.Position = next;
			}
			return null;
		}
		catch (Exception e) when (e is IOException or UnauthorizedAccessException or EndOfStreamException)
		{
			return null;
		}
	}

	private static partial class Js
	{
		[JSImport("playLoop", "audio")]
		public static partial void PlayLoop(string channel, string path, double loopStart, double loopEnd, double gain, int fadeMs);

		[JSImport("stopLoop", "audio")]
		public static partial void StopLoop(string channel, int fadeMs);

		[JSImport("pauseLoop", "audio")]
		public static partial void PauseLoop(string channel);

		[JSImport("resumeLoop", "audio")]
		public static partial void ResumeLoop(string channel);

		[JSImport("playCue", "audio")]
		public static partial void PlayCue(string path, double gain);

		[JSImport("restartCue", "audio")]
		public static partial void RestartCue(string cue, string path, double gain);

		[JSImport("stopCue", "audio")]
		public static partial void StopCue(string cue);

		[JSImport("setVolumes", "audio")]
		public static partial void SetVolumes(double music, double ambient, double effects);
	}
}
