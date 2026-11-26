from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.persistence.models import Attempt, KnowledgeTopic, LearningSession, WritingDraft

BASE = "/api/v1/writing/sessions"


def open_session(client, learner="writer-a", *, task_id=None):
    payload = {"learner_id": learner}
    if task_id is not None:
        payload["task_id"] = task_id
    response = client.post(BASE, json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def save(client, session, body, version, learner="writer-a"):
    return client.put(f"{BASE}/{session}/draft", params={"learner_id": learner},
                      json={"body": body, "version": version})


def submit(client, session, body, version, key, learner="writer-a"):
    return client.post(f"{BASE}/{session}/revisions", params={"learner_id": learner},
                       json={"body": body, "version": version, "idempotency_key": key})


def test_writing_round_trip(client, session_factory):
    opened = open_session(client)
    sid = opened["session_id"]
    assert opened["task"]["suggested_words"] == 250
    assert opened["task"]["version"] == "writing-shared-spaces-v1"
    first_text = "Gardens help neighbours.\n\nThey share space."
    saved = save(client, sid, first_text.replace("\n", "\r\n"), 0)
    assert saved.status_code == 200 and saved.json()["version"] == 1
    assert open_session(client)["draft"] == saved.json()
    assert save(client, sid, "stale", 0).status_code == 409
    assert submit(client, sid, "\t  \n", 1, "writing-empty").status_code == 422

    first = submit(client, sid, first_text, 1, "writing-first").json()
    assert first["number"] == 1 and first["source_revision_id"] is None
    assert first["feedback"]["paragraph_blocks"] == 2
    assert first["feedback"]["word_count"] == 6
    assert first["feedback"]["semantic_quality"] == "not_assessed"
    assert first["feedback"]["below_suggested_words"]
    assert submit(client, sid, first_text, 1, "writing-first").json() == first
    assert submit(client, sid, "changed", 1, "writing-first").status_code == 409
    assert submit(client, sid, first_text, 2, "different-key").status_code == 409

    later_text = first_text + "\n\nSports facilities help too."
    second = submit(client, sid, later_text, 2, "writing-second").json()
    assert second["source_revision_id"] == first["id"]
    assert second["feedback"]["word_count_change"] == 4
    assert open_session(client)["revisions"][0]["number"] == 2
    assert "body" not in open_session(client)["revisions"][0]
    first_url = f"{BASE}/{sid}/revisions/{first['id']}"
    assert client.get(first_url, params={"learner_id": "writer-a"}).json() == first
    assert client.get(first_url, params={"learner_id": "writer-b"}).status_code == 404
    assert open_session(client, "writer-b")["draft"]["body"] == ""
    assert save(client, sid, "wrong learner", 3, "writer-b").status_code == 404
    assert submit(client, sid, "wrong learner", 3, "writing-other", "writer-b").status_code == 404

    profile = client.get("/api/v1/profile/history", params={"learner_id": "writer-a", "limit": 1}).json()
    assert profile[0]["kind"] == "writing_submission" and profile[0]["session_id"] == sid
    assert profile[0]["attempt_id"] is None and later_text not in str(profile)
    assert client.get("/api/v1/profile/history", params={"learner_id": "writer-b"}).json() == []
    with session_factory() as db:
        assert db.scalars(select(Attempt).where(Attempt.session_id == sid)).all() == []
        with pytest.raises(IntegrityError):
            db.execute(text("UPDATE writing_revisions SET body='altered' WHERE id = :id"), {"id": first["id"]})
        db.rollback()
        with pytest.raises(IntegrityError):
            db.execute(text("DELETE FROM writing_revisions WHERE id = :id"), {"id": first["id"]})


def test_length_unicode_and_simultaneous_retry(client, session_factory):
    sid = open_session(client)["session_id"]
    body = "<script>document.body.remove()</script> Café doesn’t 🇬🇧\n\n" + ("word " * 3980)
    assert len(body) < 20000
    assert save(client, sid, body, 0).json()["body"] == body
    invalid = save(client, sid, "a" * 20001, 1)
    assert invalid.status_code == 422 and "a" * 100 not in invalid.text
    assert save(client, sid, "a\x00b", 1).status_code == 422
    malformed = client.put(f"{BASE}/{sid}/draft", params={"learner_id": "writer-a"},
                           content=json.dumps({"body": "a\ud800b", "version": 1}),
                           headers={"Content-Type": "application/json"})
    assert malformed.status_code == 422
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: submit(client, sid, body, 1, "writing-parallel"), range(2)))
    assert all(result.status_code == 200 for result in results)
    assert results[0].json() == results[1].json()
    assert len(open_session(client)["revisions"]) == 1


def test_recovery_can_retire_a_draft_version_without_overwriting_text(client, session_factory):
    sid = open_session(client)["session_id"]
    assert save(client, sid, "A", 0).json()["version"] == 1
    url = f"{BASE}/{sid}/draft"
    learner = {"learner_id": "writer-a"}

    def fence(body, version):
        return client.put(url, params=learner, json={"body": body, "version": version, "advance_version": True})

    assert fence("another tab's text", 1).status_code == 409
    assert fence("A", 0).status_code == 409
    response = fence("A", 1)
    assert response.status_code == 200
    assert response.json()["version"] == 2 and response.json()["body"] == "A"
    assert save(client, sid, "delayed B", 1).status_code == 409
    assert save(client, sid, "C", 2).json()["version"] == 3
    assert fence("A", 2).status_code == 409
    assert open_session(client)["draft"]["body"] == "C"


@pytest.mark.parametrize(
    ("body", "version", "advance_version", "status", "expected_body", "expected_version"),
    [
        pytest.param("A", 1, False, 409, "A", 2, id="stale-unchanged"),
        pytest.param("A", 2, False, 200, "A", 2, id="current-unchanged"),
        pytest.param("B", 1, False, 409, "A", 2, id="stale-changed"),
        pytest.param("B", 2, False, 200, "B", 3, id="current-changed"),
        pytest.param("A", 2, True, 200, "A", 3, id="current-advance"),
    ],
)
def test_draft_save_requires_current_version(
    client, session_factory, body, version, advance_version, status, expected_body, expected_version,
):
    sid = open_session(client)["session_id"]
    assert save(client, sid, "Initial", 0).status_code == 200
    initial = save(client, sid, "A", 1).raise_for_status().json()
    assert (initial["body"], initial["version"]) == ("A", 2)

    payload = {"body": body, "version": version}
    if advance_version:
        payload["advance_version"] = True
    response = client.put(f"{BASE}/{sid}/draft", params={"learner_id": "writer-a"}, json=payload)
    assert response.status_code == status, response.text
    if status == 200:
        result = response.json()
        assert (result["body"], result["version"]) == (expected_body, expected_version)
        if expected_version == initial["version"]:
            assert result == initial

    with session_factory() as db:
        draft = db.get(WritingDraft, sid)
        assert (draft.body, draft.version) == (expected_body, expected_version)


def test_catalogue_reports_independent_session_progress_without_creating_sessions(client, session_factory):
    def catalogue(learner="writer-a"):
        response = client.get("/api/v1/writing/tasks", params={"learner_id": learner}).raise_for_status()
        return {task["task_id"]: task for task in response.json()}

    cards = catalogue()
    assert list(cards) == [
        "shared-spaces", "ai-in-education", "working-from-home",
        "reducing-household-waste", "practical-skills-at-school",
    ]
    assert {card["question_type"] for card in cards.values()} == {
        "discussion", "opinion", "advantages_disadvantages", "problem_solution", "two_part",
    }
    assert {card["status"] for card in cards.values()} == {"not_started"}
    assert all(card["title"] and card["theme"] for card in cards.values())
    assert client.post(BASE, json={"learner_id": "writer-a", "task_id": "unknown-task"}).status_code == 404
    with session_factory() as db:
        assert db.scalar(select(func.count()).select_from(WritingDraft)) == 0

    sessions = {task_id: open_session(client, task_id=task_id) for task_id in cards}
    assert len({session["session_id"] for session in sessions.values()}) == 5
    assert len({session["task"]["prompt"] for session in sessions.values()}) == 5
    for task_id, session in sessions.items():
        assert session["task"]["version"] == cards[task_id]["version"]
        assert session["task"]["instruction"] and session["task"]["checklist"]
    assert {card["status"] for card in catalogue().values()} == {"draft"}

    first = sessions["ai-in-education"]["session_id"]
    second = sessions["working-from-home"]["session_id"]
    shared_key = "same-key-in-two-sessions"
    for sid, body in [(first, "Schools should require disclosure."), (second, "Remote work can reduce commuting.")]:
        draft = save(client, sid, body, 0).raise_for_status().json()
        result = submit(client, sid, body, draft["version"], shared_key).raise_for_status().json()
        assert result["number"] == 1 and result["feedback"]["semantic_quality"] == "not_assessed"
        assert submit(client, sid, body, draft["version"], shared_key).raise_for_status().json() == result
        view = client.get(f"{BASE}/{sid}", params={"learner_id": "writer-a"}).raise_for_status().json()
        assert view["draft"]["body"] == body and view["revisions"][0]["id"] == result["id"]
        assert client.get(f"{BASE}/{sid}", params={"learner_id": "writer-b"}).status_code == 404
        other_sid = second if sid == first else first
        assert client.get(f"{BASE}/{other_sid}/revisions/{result['id']}",
                          params={"learner_id": "writer-a"}).status_code == 404
    assert {task_id for task_id, card in catalogue().items() if card["status"] == "submitted"} == {
        "ai-in-education", "working-from-home",
    }
    assert {card["status"] for card in catalogue("writer-b").values()} == {"not_started"}
    assert open_session(client, "writer-b", task_id="ai-in-education")["session_id"] != first


def test_legacy_default_reopens_pinned_snapshot_and_existing_history(client, session_factory):
    learner = "writer-a"
    version = "writing-shared-spaces-v1"
    sid = "writ_" + sha256(f"{version}:{learner}".encode()).hexdigest()[:40]
    topic = "ielts-writing-task-2-shared-spaces"
    snapshot = {
        "title": "Shared spaces for neighbourhoods",
        "version": version,
        "prompt": "A historical prompt already pinned to this learner.",
        "instruction": "Give reasons and examples.",
        "suggested_words": 250,
        "max_characters": 20000,
        "checklist": ["Historical checklist."],
    }
    body = "The preserved essay about shared gardens."
    with session_factory.begin() as db:
        db.add(KnowledgeTopic(id=topic, slug=topic, domain_code="ielts_writing",
                              title="IELTS Writing Task 2", summary=snapshot["title"]))
        db.flush()
        db.add(LearningSession(id=sid, learner_id=learner, topic_id=topic, exam_spec_version=version))
        db.flush()
        db.add(WritingDraft(session_id=sid, task_snapshot=snapshot, body=body, version=1))
    revision = submit(client, sid, body, 1, "legacy-revision").raise_for_status().json()

    legacy = open_session(client)
    assert legacy == open_session(client, task_id="shared-spaces")
    assert legacy["session_id"] == sid and legacy["task"] == snapshot
    assert legacy["revisions"][0]["id"] == revision["id"] and legacy["draft"]["body"] == body
    assert client.get(f"{BASE}/{sid}", params={"learner_id": learner}).raise_for_status().json() == legacy
    with session_factory() as db:
        assert db.get(WritingDraft, sid).task_snapshot == snapshot


@pytest.mark.parametrize("learners", [("writer-a", "writer-a"), ("writer-a", "writer-b")])
def test_simultaneous_opens_reuse_one_topic_and_one_session_per_learner(client, session_factory, learners):
    with ThreadPoolExecutor(max_workers=2) as pool:
        sessions = list(pool.map(lambda learner: open_session(client, learner, task_id="ai-in-education"), learners))
    assert len({session["session_id"] for session in sessions}) == len(set(learners))
    with session_factory() as db:
        assert db.scalar(select(func.count()).select_from(WritingDraft)) == len(set(learners))
        topics = db.scalars(select(KnowledgeTopic.id).where(KnowledgeTopic.domain_code == "ielts_writing")).all()
        assert topics == ["ielts-writing-task-2-ai-in-education"]
