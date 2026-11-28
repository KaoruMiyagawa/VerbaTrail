from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256


def test_original_catalogue_keeps_legacy_questions_and_part_links(client, migrated_engine):
    base = "/api/v1/speaking"
    legacy = client.get(base + "/prompts").raise_for_status().json()
    catalogue = client.get(base + "/catalogue").raise_for_status().json()
    assert [row["id"] for row in legacy] == ["daily-routine", "study-place", "hobby"]
    assert all({k: catalogue[index][k] for k in prompt} == prompt for index, prompt in enumerate(legacy))
    assert Counter(row["part"] for row in catalogue) == {1: 15, 2: 6, 3: 18}
    assert len({row["id"] for row in catalogue}) == len({row["text"] for row in catalogue}) == 39
    assert {row["topic"] for row in catalogue if row["part"] == 1} == {
        "study", "life", "hobbies", "travel", "technology", "community",
    }
    for card in (row for row in catalogue if row["part"] == 2):
        assert card["preparation_seconds"] == 60 and card["suggested_seconds"] == 120
        assert len(card["cue_points"]) == 4 and all(cue["text"] and cue["signals"] for cue in card["cue_points"])
        linked = [row for row in catalogue if row.get("card_id") == card["id"]]
        assert len(linked) == 3 and all(row["topic"] == card["topic"] and row["version"] == card["version"] for row in linked)
        assert {row["discussion_focus"] for row in linked} == {"compare", "cause", "proposal"}


def test_formal_metadata_remains_immutable_by_recording_question_and_version(client, migrated_engine):
    base = "/api/v1/speaking"
    catalogue = client.get(base + "/catalogue").raise_for_status().json()
    legacy = catalogue[0]
    new = [next(row for row in catalogue if row["part"] == part and row["version"] != legacy["version"]) for part in (1, 2, 3)]
    attempts = []
    for index, prompt in enumerate([legacy, *new]):
        payload = dict(learner_id="s2", recording_id=f"recording-s2-{index}", prompt_id=prompt["id"],
                       prompt_version=prompt["version"], duration_seconds=18,
                       recorded_at=datetime.now(timezone.utc).isoformat(), self_check=["detail"])
        first = client.post(base + "/practices", json=payload).raise_for_status().json()
        attempts.append(first)
        assert first == client.post(base + "/practices", json=payload).raise_for_status().json()
        assert (first["prompt_id"], first["prompt_version"], first["prompt_text"]) == (prompt["id"], prompt["version"], prompt["text"])
        assert first["evaluation_status"] == "not_assessed" and first["evidence_type"] == "practice_only"
        assert client.post(base + "/practices", json=payload | {"prompt_version": "incorrect-version"}).status_code == 422
        assert client.post(base + "/practices", json=payload | {"transcript": "must remain local"}).status_code == 422
        if prompt["part"] == 2:
            assert client.post(base + "/practices", json=payload | {"duration_seconds": 120.01}).status_code == 422
    expected_legacy_session = "speak_" + sha256(b"speaking-part1-v1:s2").hexdigest()[:40]
    assert attempts[0]["session_id"] == expected_legacy_session
    assert len({row["session_id"] for row in attempts}) == 4
    assert len(client.get(base + "/practices", params={"learner_id": "s2"}).raise_for_status().json()) == 4
    assert client.get(base + "/practices", params={"learner_id": "other"}).raise_for_status().json() == []
