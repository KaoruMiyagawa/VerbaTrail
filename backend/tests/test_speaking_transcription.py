from scripts.transcribe_speaking_local import evidence_segments


def test_untimed_recognition_gaps_only_cover_detected_speech():
    speech = [
        {"start": 16_000, "end": 48_000},
        {"start": 80_000, "end": 112_000},
    ]
    original = [{"start": 1.6, "end": 2.8, "text": "Hello.", "confidence": "low"}]
    assert evidence_segments(speech, original) == [
        {"start": 1.0, "end": 1.6, "text": "", "confidence": "unrecognized"},
        original[0],
        {"start": 5.0, "end": 7.0, "text": "", "confidence": "unrecognized"},
    ]
    assert evidence_segments([{"start": 0, "end": 5000}], []) == [
        {"start": 0, "end": 0.312, "text": "", "confidence": "unrecognized"},
    ]
