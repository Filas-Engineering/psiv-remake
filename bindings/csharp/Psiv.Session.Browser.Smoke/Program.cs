using System.Runtime.CompilerServices;

using Psiv.Session;
using Psiv.Session.Interop;
using Psiv.Session.Scripting;

// The engine linked into a browser-wasm app, driven the way the desktop tests drive it: the library's identity, a few
// struct sizes against the native ones (Psiv.Session.Tests checks them all), an error coming back across the boundary
// from a C++ exception, and the scripted playthrough against its golden transcript.

int failures = 0;

void Check(bool ok, string what)
{
	Console.WriteLine($"{(ok ? "ok  " : "FAIL")} {what}");
	if (!ok)
	{
		failures++;
	}
}

void Layout<T>(string name) where T : unmanaged
	=> Check(Native.SizeOf(name) == (uint)Unsafe.SizeOf<T>(), $"{name}: native {Native.SizeOf(name)}, managed {Unsafe.SizeOf<T>()}");

Check(GameSession.LibraryAbiVersion == Native.AbiVersion, $"ABI version {GameSession.LibraryAbiVersion}");
Console.WriteLine(GameSession.LibraryVersion);
Check(GameSession.Capabilities.StartsWith('{'), "capabilities are JSON");

Layout<PsivSessionOptions>("psiv_session_options");
Layout<PsivGameInfo>("psiv_game_info");
Layout<PsivFieldInfo>("psiv_field_info");
Layout<PsivWorldInfo>("psiv_world_info");
Layout<PsivSaveSummary>("psiv_save_summary");
Layout<PsivAction>("psiv_action");

try
{
	GameSession.Create(new SessionOptions { DataDirectory = "/no/such/data" }).Dispose();
	Check(false, "a missing data directory is an error");
}
catch (PsivDataException e)
{
	Check(e.Error.Status == PsivStatus.DataError && e.Problems.Count == 1 && e.Problems[0].Key == "data.cannot_read",
		$"a missing data directory is a data error ({e.Error.Status}, {e.Problems[0].Key})");
}

const string Data = "/game/data";
using (GameSession session = GameSession.Create(new SessionOptions { DataDirectory = Data, SaveDirectory = "/saves", Seed = 6 }))
{
	int pushed = 0;
	session.SetActionCallback(action =>
	{
		pushed++;
		session.FinishAction(action.Handle);
	});
	var output = new StringWriter();
	output.Write($"{session.GameInfo().Title} (seed 6)\n");
	var runner = new ScriptRunner(session, output, autoBattle: true);
	runner.RunScript(File.ReadAllText($"{Data}/scripts/playthrough.txt"));
	output.Write("End of script.\n");
	Check(pushed > 0, $"the native-to-managed action callback ran ({pushed} actions)");
	Check(runner.Errors == 0, "the playthrough script runs without errors");
	Check(output.ToString() == File.ReadAllText("/game/tests/expected/playthrough.txt"), "the playthrough matches the golden transcript");
}

Console.WriteLine(failures == 0 ? "browser smoke: passed" : $"browser smoke: {failures} failed");
return failures == 0 ? 0 : 1;
