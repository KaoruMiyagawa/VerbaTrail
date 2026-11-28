"""Decode and transcribe one recording in memory, using a preinstalled model only."""

import io
import json
import os
from pathlib import Path
import sys
from datetime import datetime, timezone


RATE = 16_000
MAX_BYTES = 16 * 1024 * 1024
VERSION = "faster-whisper-s1-v1"


def timing(start: float, end: float) -> dict:
    return {"start": round(start, 3), "end": round(end, 3)}


def evidence_segments(speech: list[dict], recognized: list[dict]) -> list[dict]:
    """Expose speech intervals missed by the decoder separately from acoustic gaps."""
    if not recognized:
        return [timing(region["start"] / RATE, region["end"] / RATE) |
                {"text": "", "confidence": "unrecognized"} for region in speech]
    missed = []
    for region in speech:
        cursor, end = region["start"] / RATE, region["end"] / RATE
        for segment in recognized:
            if segment["end"] <= cursor:
                continue
            if segment["start"] >= end:
                break
            if segment["start"] - cursor >= 0.45:
                missed.append(timing(cursor, segment["start"]) | {"text": "", "confidence": "unrecognized"})
            cursor = max(cursor, segment["end"])
        if end - cursor >= 0.45:
            missed.append(timing(cursor, end) | {"text": "", "confidence": "unrecognized"})
    return sorted(recognized + missed, key=lambda item: item["start"])


def transcribe(model_dir: Path, audio: bytes) -> dict:
    from faster_whisper import WhisperModel
    from faster_whisper.audio import decode_audio
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    if not model_dir.is_absolute() or not all((model_dir / name).is_file()
            for name in ("config.json", "model.bin", "tokenizer.json")):
        raise ValueError("Incomplete local model")
    waveform = decode_audio(io.BytesIO(audio), sampling_rate=RATE)
    duration = len(waveform) / RATE
    if not 0 < duration <= 605:
        raise ValueError("Unsupported recording length")

    voice_options = VadOptions(min_silence_duration_ms=500, speech_pad_ms=0)
    speech = get_speech_timestamps(waveform, voice_options)
    pauses = [timing(left["end"] / RATE, right["start"] / RATE)
              for left, right in zip(speech, speech[1:])
              if (right["start"] - left["end"]) / RATE >= 0.65]
    recognized = []
    if speech:
        model = WhisperModel(str(model_dir), device="cpu", compute_type="int8",
                             cpu_threads=4, local_files_only=True)
        segments, _ = model.transcribe(waveform, language="en", beam_size=3, word_timestamps=True,
                                       condition_on_previous_text=False, vad_filter=True,
                                       vad_parameters={"min_silence_duration_ms": 500})
        for segment in segments:
            start, end = max(0, segment.start), min(duration, segment.end)
            if not segment.text.strip() or end <= start:
                continue
            words = segment.words or []
            weak = (segment.avg_logprob < -0.85 or segment.no_speech_prob > 0.6
                    or (words and sum(word.probability < 0.6 for word in words) / len(words) >= 0.3))
            recognized.append(timing(start, end) | {
                "text": segment.text.strip(), "confidence": "low" if weak else "recognized",
            })
    segments = evidence_segments(speech, recognized) if speech else [
        timing(0, duration) | {"text": "", "confidence": "unrecognized"},
    ]
    return {
        "engine": VERSION, "model": model_dir.name, "duration": round(duration, 3),
        "processedAt": datetime.now(timezone.utc).isoformat(),
        "segments": segments, "pauses": pauses, "speechDetected": bool(speech),
    }


def main() -> None:
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    if len(sys.argv) != 2:
        raise ValueError("One local model path is required")
    audio = sys.stdin.buffer.read(MAX_BYTES + 1)
    if not 0 < len(audio) <= MAX_BYTES:
        raise ValueError("Unsupported recording size")
    print(json.dumps(transcribe(Path(sys.argv[1]), audio), ensure_ascii=False))


if __name__ == "__main__":
    main()
