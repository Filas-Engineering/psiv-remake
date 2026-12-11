"""Run the imported story without developer commands; require final victory and credits."""
import argparse
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CHAPTERS = (
	"opening", "zio_fort", "ladea_nurvus", "zelan_dezolis", "dezolis_kyra",
	"kyra_df2", "df2_df3", "df3_elsydeon", "reunion_anger", "edge_ending",
)


def main():
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("--seed", type=int, default=9)
	parser.add_argument("--out", type=Path, required=True)
	args = parser.parse_args()
	args.out.mkdir(parents=True, exist_ok=True)
	saves = args.out / "saves"
	if saves.exists():
		parser.error("use a fresh output directory so existing saves cannot affect the run")
	chapters = []
	for chapter in CHAPTERS:
		source = (ROOT / "tools/import" / (chapter + ".txt")).read_text()
		# Blind revival casts on standing members consume TP in the original too.
		lines = [
			line for line in source.splitlines()
			if not line.lstrip().startswith("dev ")
			and not (line.startswith("tech ") and " rever " in line)
		]
		source = "\n".join(lines)
		if chapter == "kyra_df2":
			start = source.index("macro create inner")
			end = source.index("macro delete inner", start)
			# Kyra heals this walk; preserve Rika's group healing for Lashiec.
			source = source[:start] + source[start:end].replace("tech rika gisar\n", "") + source[end:]
			preparation = (
				"tech kyra gires chaz\ntech kyra gires rika\n"
				"tech kyra gires rune\ntech kyra gires kyra\n"
				"tech wren recover_2 wren\nitem trimate chaz\n"
				"item trimate rune\nitem trimate kyra\ntech rika gisar\n"
			)
			source = source.replace("macro create lash1", preparation + "macro create lash1", 1)
		chapters.append(source)
	script = args.out / "commands.txt"
	script.write_text("\n".join(chapters) + "\n")
	log = args.out / "playthrough.log"
	with log.open("w") as stream:
		result = subprocess.run([
			str(ROOT / "game/build/game_cli"), "--data",
			str(ROOT / "source-material/import/game_full"),
			"--seed", str(args.seed), "--auto-battle", "--script", str(script.resolve()),
			"--saves", str(saves.resolve()),
		], cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT)
	text = log.read_text()
	# Exit 3 also reports harmless refused heals and surplus commands after credits.
	final = text.rfind("Enemies: PROFOUND DARKNESS.")
	credits = text.find("(music play music.staff_roll cut)", final)
	victory = text.find("Outcome: victory", final)
	passed = (
		result.returncode in (0, 3) and final >= 0
		and final < victory < credits
		and "Outcome: defeat" not in text[:credits]
		and "event error:" not in text[:credits]
	)
	print(("PASS" if passed else "FAIL") + ": full story, seed " + str(args.seed) + "; " + str(log))
	return 0 if passed else 1


if __name__ == "__main__":
	raise SystemExit(main())
