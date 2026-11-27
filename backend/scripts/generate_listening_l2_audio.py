"""Render the versioned Listening L2 recordings and timestamp manifest offline."""

import argparse
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from pprint import pformat
import subprocess
from tempfile import TemporaryDirectory
import wave

from app.content.listening_l2 import AUDIO_VERSION, MATERIALS, TRANSFER_RECORDINGS
from scripts.generate_listening_tutorial_audio import CONFIG_SHA256, VOICE_SHA256

VOICES = {
    "joe": ("en_US-joe-medium", VOICE_SHA256, CONFIG_SHA256),
    "ljspeech": ("en_US-ljspeech-medium",
                 "6f52a751e2349abe7a76735eb09dc1875298c77ea2342ffd2fef79ff81b87f22",
                 "141d612cc0a95ed7efc1ca936b845c2364967f2e9217c5dbfcf69fc4d6c65860"),
    "cori": ("en_GB-cori-medium",
             "2e0a55e140de672aa19b182602b407607bd2e6c35fc6020c0b1516053c02e995",
             "f89b01c5e483c75ce9085ff89c79446c1a95a1cb4a362f629dac3b5a4b5dde75"),
}
RATE = 22_050


def load_voices(root):
    from piper import PiperVoice

    voices = {}
    for speaker, (name, model_hash, config_hash) in VOICES.items():
        model, config = root / f"{name}.onnx", root / f"{name}.onnx.json"
        for path, expected in ((model, model_hash), (config, config_hash)):
            if sha256(path.read_bytes()).hexdigest() != expected:
                raise ValueError(f"{path.name} does not match the pinned voice revision")
        voices[speaker] = PiperVoice.load(model, config_path=config)
    return voices


def render(material, voices, wav_path):
    from piper import SynthesisConfig

    with wave.open(str(wav_path), "wb") as recording:
        recording.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        recording.writeframesraw(bytes(int(0.25 * RATE) * 2))
        ranges = []
        for index, (speaker, speed, text) in enumerate(material["turns"]):
            turn = BytesIO()
            with wave.open(turn, "wb") as clip:
                voices[speaker].synthesize_wav(text, clip, SynthesisConfig(length_scale=speed, volume=0.85))
            turn.seek(0)
            with wave.open(turn, "rb") as clip:
                assert (clip.getnchannels(), clip.getsampwidth(), clip.getframerate()) == (1, 2, RATE)
                start = recording.getnframes() / RATE - 0.10
                recording.writeframesraw(clip.readframes(clip.getnframes()))
            end = recording.getnframes() / RATE + 0.13
            ranges.append((round(start, 2), round(end, 2)))
            next_speaker = material["turns"][index + 1][0] if index + 1 < len(material["turns"]) else None
            pause = 0.36 if next_speaker == speaker else 0.27
            recording.writeframesraw(bytes(int(pause * RATE) * 2))
        return round(recording.getnframes() / RATE, 2), ranges


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help=f"New {AUDIO_VERSION} directory")
    parser.add_argument("--manifest", type=Path, required=True, help="New Python metadata file")
    args = parser.parse_args()
    if args.output.exists() or args.manifest.exists():
        parser.error("Use new destinations to preserve published versions")
    voices = load_voices(args.models)
    with TemporaryDirectory(prefix="verbatrail-l2-encode-") as directory:
        root = Path(directory)
        transfers = [
            {"id": item.id, "turns": ((speaker, 1.04, item.transcript),)}
            for recordings in TRANSFER_RECORDINGS.values() for speaker, item in recordings
        ]
        metadata = {}
        for material in (*MATERIALS, *transfers):
            material_id = material["id"]
            wav_path = root / "source.wav"
            mp3 = root / f"{material_id}.mp3"
            duration, ranges = render(material, voices, wav_path)
            subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(wav_path),
                            "-c:a", "libmp3lame", "-b:a", "64k", "-map_metadata", "-1", str(mp3)],
                           check=True)
            metadata[material_id] = {
                "duration": duration, "turns": ranges, "sha256": sha256(mp3.read_bytes()).hexdigest(),
            }
        args.output.mkdir(parents=True)
        for mp3 in root.glob("*.mp3"):
            with (args.output / mp3.name).open("xb") as target:
                target.write(mp3.read_bytes())
        with args.manifest.open("x", encoding="utf-8", newline="\n") as manifest:
            manifest.write('"""Published Listening L2 recording durations, evidence ranges and hashes."""\n\n')
            manifest.write("AUDIO_METADATA = {\n")
            for material_id, recording in metadata.items():
                manifest.write(f"    {material_id!r}: {{\n")
                for key, value in recording.items():
                    manifest.write(f"        {key!r}: {pformat(value, width=120)},\n")
                manifest.write("    },\n")
            manifest.write("}\n")


if __name__ == "__main__":
    main()
