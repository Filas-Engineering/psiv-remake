#!/bin/sh
# Builds the sample and plays the imported game (source-material/import/game_full) with its assets.
# Usage: tools/import/play.sh [extra Psiv.Sample arguments, e.g. --dev --seed 3]
set -e
cd "$(dirname "$0")/../.."
export PATH="$HOME/.dotnet:$PATH" DOTNET_ROOT="$HOME/.dotnet"
make -C bindings build/libpsiv_session.dylib >/dev/null
(cd bindings && dotnet build monogame/Psiv.Sample -v q >/dev/null)
mkdir -p "$HOME/psiv_saves"
cd bindings
exec dotnet run --no-build --project monogame/Psiv.Sample -- \
	--data ../source-material/import/game_full \
	--assets ../source-material/import/assets_full \
	--saves "$HOME/psiv_saves" "$@"
