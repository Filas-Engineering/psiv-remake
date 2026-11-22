#!/bin/sh
# Plays the newest imported build: the sample from the assets worktree (newest engine) on game_preview data
# (current converters plus the original's walking speed and black opening) with assets_full.
# Usage: tools/import/play_latest.sh [extra Psiv.Sample arguments]
set -e
IMPORT=$(cd "$(dirname "$0")/../.." && pwd)
SAMPLE_ROOT=${PSIV_SAMPLE_ROOT:-$HOME/Code/psiv-remake-assets}
DATA=${PSIV_DATA:-$IMPORT/source-material/import/game_preview}
export PATH="$HOME/.dotnet:$PATH" DOTNET_ROOT="$HOME/.dotnet"
make -C "$SAMPLE_ROOT/bindings" build/libpsiv_session.dylib >/dev/null
(cd "$SAMPLE_ROOT/bindings" && dotnet build monogame/Psiv.Sample -v q >/dev/null)
mkdir -p "$HOME/psiv_saves"
cd "$SAMPLE_ROOT/bindings"
exec dotnet run --no-build --project monogame/Psiv.Sample -- \
	--data "$DATA" \
	--assets "$IMPORT/source-material/import/assets_full" \
	--saves "$HOME/psiv_saves" "$@"
