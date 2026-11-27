"""Synthesize original Listening L1 scripts using the pinned local Piper voice."""

import argparse
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import wave

from app.content.listening_tutorial import ITEMS, VERSION

VOICE_SHA256 = "abf4b998e34045cbd00eaf050de2de620f81ded6eb8b85a24b022a1c2b3f08d2"
CONFIG_SHA256 = "7b5f0293c0bf5bda8e377be1696da84af798befeef31038e43beefc01fe858da"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help=f"New {VERSION} asset directory")
    args = parser.parse_args()
    for path, expected in ((args.model, VOICE_SHA256), (args.config, CONFIG_SHA256)):
        if sha256(path.read_bytes()).hexdigest() != expected:
            parser.error(f"{path.name} does not match the pinned voice revision")
    if args.output.exists():
        parser.error("Use a new output directory to preserve previously published audio")

    from piper import PiperVoice

    voice = PiperVoice.load(args.model, config_path=args.config)
    with TemporaryDirectory(prefix="verbatrail-l1-encode-") as directory:
        root = Path(directory)
        wav_path = root / "speech.wav"
        for item in ITEMS.values():
            with wave.open(str(wav_path), "wb") as wav:
                voice.synthesize_wav(item.transcript, wav)
            mp3 = root / f"{item.id}.mp3"
            subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(wav_path),
                            "-c:a", "libmp3lame", "-b:a", "48k", "-map_metadata", "-1", str(mp3)],
                           check=True)
            with wave.open(str(wav_path), "rb") as wav:
                print(f"{mp3.name}\t{wav.getnframes() / wav.getframerate():.2f}s"
                      f"\t{sha256(mp3.read_bytes()).hexdigest()}")
        args.output.mkdir(parents=True)
        for item in ITEMS.values():
            name = f"{item.id}.mp3"
            with (args.output / name).open("xb") as target:
                target.write((root / name).read_bytes())


if __name__ == "__main__":
    main()
