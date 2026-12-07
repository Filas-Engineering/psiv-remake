#!/bin/sh
# Runs a sample script against the QA snapshot of the imported game (source-material/import/qa/{bin,data}),
# so converter and sample rebuilds by other sessions do not change a sweep halfway.
# Usage: tools/import/qa/run.sh [-w] [-n] [-f FRAMES] [-s SEED] [-k] [-S NAME] [-B] [-L] SCRIPT [extra Psiv.Sample arguments]
#   -w  window run (screenshots from `shot` lines are saved); default is headless
#   -n  no developer tools (no DEV badge; `dev` lines are refused)
#   -S  start with the saves of source-material/import/qa/seed/NAME (game_cli playthrough autosaves)
#   -B  the sample built from this branch (qa/bin) instead of the one built from main (qa/bin_main), which is
#       the one the converted layouts and battle animation file load in
#   -L  the later snapshot (qa/bin_latest from the assets worktree's sample, qa/data_latest, qa/assets_latest),
#       taken at the end of the sweep to recheck findings against what other sessions landed meanwhile
#   -k  keep the saves directory of an earlier run of the same script (default: start empty)
# The transcript goes to source-material/import/qa/runs/NAME.log; shots written by `shot shots/X.png`
# land in source-material/import/qa/shots/ (the run's working directory is source-material/import/qa).
set -u
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
Q="$ROOT/source-material/import/qa"
export PATH="$HOME/.dotnet:$PATH" DOTNET_ROOT="$HOME/.dotnet"
WINDOW=0 FRAMES=20000 SEED=7 KEEP=0 DEV=--dev SEEDSAVES= BIN=bin_main DATA=data ASSETS=assets
while getopts "wnf:s:kS:BL" o; do
	case "$o" in
	w) WINDOW=1 ;;
	n) DEV= ;;
	B) BIN=bin ;;
	L) BIN=bin_latest DATA=data_latest ASSETS=assets_latest ;;
	S) SEEDSAVES="$OPTARG" ;;
	f) FRAMES="$OPTARG" ;;
	s) SEED="$OPTARG" ;;
	k) KEEP=1 ;;
	*) exit 2 ;;
	esac
done
shift $((OPTIND - 1))
SCRIPT="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
NAME="$(basename "$1" .txt)"
shift
SAVES="$Q/saves/$NAME"
[ "$KEEP" = 1 ] || rm -rf "$SAVES"
mkdir -p "$SAVES" "$Q/runs" "$Q/shots"
[ -z "$SEEDSAVES" ] || cp "$Q/seed/$SEEDSAVES"/*.sav "$SAVES"/
cd "$Q"
if [ "$WINDOW" = 1 ]; then
	dotnet $BIN/Psiv.Sample.dll --window --mute $DEV --script "$SCRIPT" --data $DATA/game_full \
		--assets $ASSETS --saves "$SAVES" --seed "$SEED" "$@" >"runs/$NAME.log" 2>&1
else
	dotnet $BIN/Psiv.Sample.dll $DEV --script "$SCRIPT" --frames "$FRAMES" --data $DATA/game_full \
		--assets $ASSETS --saves "$SAVES" --seed "$SEED" "$@" >"runs/$NAME.log" 2>&1
fi
RC=$?
echo "exit $RC  log: $Q/runs/$NAME.log"
tail -n 5 "runs/$NAME.log"
exit $RC
