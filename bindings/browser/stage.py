"""Pack the engine's files and serve large textures and music on demand."""
import argparse
import concurrent.futures
import gzip
from pathlib import Path
import shutil
import struct
import subprocess
import wave

parser = argparse.ArgumentParser()
parser.add_argument("game_root", type=Path, help="directory containing game/data, game/assets and core/data")
parser.add_argument("site", type=Path)
args = parser.parse_args()
for name in ("core/data", "game/data", "game/assets"):
    if not (args.game_root / name).is_dir():
        parser.error(f"missing release directory: {args.game_root / name}")
args.site.mkdir(parents=True, exist_ok=True)
textures = {"maps", "motion", "effects", "figures", "pictures"}
audio = []

with gzip.open(args.site / "game.pack.gz", "wb", compresslevel=6) as pack:
    for folder in ("core/data", "game/data", "game/assets"):
        for path in sorted((args.game_root / folder).rglob("*")):
            if not path.is_file() or path.name.startswith("."):
                continue
            relative = path.relative_to(args.game_root)
            target = args.site / relative
            length = path.stat().st_size
            if path.suffix == ".png":
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
                with path.open("rb") as source:
                    data = source.read(33) if relative.parts[2] in textures else source.read()
                length = len(data)
            elif path.suffix == ".wav":
                with wave.open(str(path)) as wav:
                    channels, rate, frames = wav.getnchannels(), wav.getframerate(), wav.getnframes()
                    sample_bytes = wav.getsampwidth()
                if relative.parts[2:4] == ("audio", "cue"):
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(path, target)
                elif frames:
                    audio.append((path, target.with_suffix(".ogg")))
                count = frames * channels * sample_bytes
                length = 44 + count
                data = struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", length-8, b"WAVE", b"fmt ", 16, 1,
                                   channels, rate, rate * channels * sample_bytes, channels * sample_bytes,
                                   sample_bytes * 8, b"data", count)
            else:
                data = path.read_bytes()
            key = relative.as_posix().encode()
            pack.write(struct.pack("<III", len(key), len(data), length))
            pack.write(key)
            pack.write(data)

def encode(pair):
    source, target = pair
    target.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(source),
                    "-c:a", "vorbis", "-strict", "-2", "-ac", "2", "-b:a", "160k", str(target)], check=True)

with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
    list(pool.map(encode, audio))
