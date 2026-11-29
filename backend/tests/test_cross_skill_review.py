"""Tests use real tutorial and review routes with an injectable server clock."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from alembic.script import ScriptDirectory
from fastapi import Depends
from sqlalchemy.orm import Session

from app.api.v1.dependencies import get_db, get_learning_service
from app.application.learning_service import LearningAppService
from app.application.reading_listening_memory import LISTENING_ITEMS
from app.config import Settings, get_settings
from app.content import listening_tutorial, review_materials
from app.content import reading_tfng_tutorial_v2 as reading_bank
from app.persistence.models import EvidenceValidityEvent, SkillReview
from app.persistence.migrations_runner import get_alembic_config
from scripts.writing_d4_harness import WritingRun
from tests.test_learning_memory import listening_probe, model, reading_probe, row_for
from tests.test_listening_tutorial import answer as listening_answer
from tests.test_reading_article_practice import choose_exam, publish
from tests.test_reading_tfng_tutorial import answer as reading_answer

BASE = "/api/v1/reviews"
SPEAKING = {"recording_id": "r1-speaking-source", "transfer_id": "r1-speaking-transfer",
            "transfer_prompt_id": "detail-market-check", "target": "detail"}


def install_clock(app, at, intervals=None):
    def inject(db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
        selected = settings.model_copy(update={"review_intervals_days": intervals}) if intervals else settings
        return LearningAppService(db, settings=selected, clock=lambda: at[0])

    app.dependency_overrides[get_learning_service] = inject


def seed_origins(client):
    choose_exam(client, "default_learner", "academic")
    uri, _, practice = reading_probe(client, "urban-green-spaces-v1", "false", "true")
    transfer = reading_answer(client, uri, practice, reading_bank.PRACTICE["paraphrase_recognition"].answer)
    target = next(q for _, q in reading_bank.TRANSFER_CATALOG if q.id == transfer["question"]["id"])
    reading_answer(client, uri, transfer, target.answer)
    path = listening_probe(client, {3: "10:50"}, 3, "detail")
    stage = listening_answer(client, path, "practice", listening_tutorial.PRACTICE["detail"].correct_index)
    task = LISTENING_ITEMS[stage.raise_for_status().json()["transfer"]["id"]]
    listening_answer(client, path, "transfer", task.correct_index).raise_for_status()
    writing = WritingRun.create(client, "default_learner")
    writing.finish_training()
    new = writing.call("POST", "/transfer/start")
    writing.call("POST", "/transfer/submit", {
        "body": "I would open the service after school, because more people could take part.",
        "version": new["draft"]["version"], "idempotency_key": uuid4().hex,
    })
    speaking_prompt = client.get("/api/v1/speaking/catalogue").raise_for_status().json()[0]
    client.post("/api/v1/speaking/practices", json={
        "recording_id": SPEAKING["recording_id"], "prompt_id": speaking_prompt["id"],
        "prompt_version": speaking_prompt["version"], "duration_seconds": 12.4,
        "recorded_at": datetime.now(timezone.utc).isoformat(), "self_check": [],
    }).raise_for_status()
    return {"reading": target.id, "listening": task.id}


def by_skill(response):
    return {row["skill"]: row for row in response if row["training_evidence"]}


def call(client, path, method="get", **kwargs):
    return getattr(client, method)(f"{BASE}/{path}", **kwargs).raise_for_status().json()


@pytest.fixture
def scheduled(client, session_factory):
    publish(session_factory)
    originals = seed_origins(client)
    at = [datetime.now(timezone.utc)]
    install_clock(client.app, at)
    items = by_skill(call(client, "plan", "post", json={"speaking": [SPEAKING]}))
    return client, session_factory, at, items, originals


def test_four_skill_scheduling_due_independence_and_candidate_limits(scheduled):
    client, factory, clock, items, originals = scheduled
    assert set(items) == {"reading", "listening", "writing", "speaking"}
    assert {row["review_state"] for row in items.values()} == {"not_due"}
    assert {key for key, row in items.items() if row["retention_eligible"]} == {"reading", "listening"}
    assert not by_skill(call(client, "plan", "post", params={"learner_id": "other"}, json={"speaking": [SPEAKING]}))
    for row in items.values():
        sid = row["id"]
        assert client.post(f"{BASE}/{sid}/start").status_code == 400
        assert client.post(f"{BASE}/{sid}/answer", json={"answer": "true"}).status_code == 400
        assert client.get(f"{BASE}/{sid}", params={"learner_id": "other"}).status_code == 404
    clock[0] += timedelta(hours=23)
    repeated = by_skill(call(client, "plan", "post", json={"speaking": [SPEAKING]}))
    assert {key: row["scheduled_for"] for key, row in items.items()} == {
        key: row["scheduled_for"] for key, row in repeated.items()}
    clock[0] += timedelta(hours=2)
    for skill, row in items.items():
        sid = row["id"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            assigned, replay = list(pool.map(lambda _: call(client, f"{sid}/start", "post"), range(2)))
        task = assigned["independent_task"]
        assert task == replay["independent_task"]
        assert assigned["review_state"] == "waiting" and "answer" not in task and "explanation" not in task
        assert task["id"] != originals.get(skill)
        assert call(client, sid)["independent_task"] == task
        with factory() as db:
            material = db.get(SkillReview, sid).material
        payload = ({"recording_id": "r1-new-take"} if skill == "speaking" else
                   {"answer": material.get("answer", "The library could offer space for students in the evenings.")})
        finished = call(client, f"{sid}/answer", "post", json=payload)
        assert finished["retention_verified"] == (skill in {"reading", "listening"})
        assert finished["review_state"] == ("passed_delayed" if finished["retention_verified"] else "insufficient_evidence")
        assert call(client, f"{sid}/answer", "post", json=payload) == finished
        assert client.post(f"{BASE}/{sid}/answer", json={"answer": "a different answer"}).status_code == 400
    assert row_for(model(client), "listening", "detail")["retention"] == "delayed_review_supported"
    assert row_for(model(client), "reading", "paraphrase_recognition")["retention"] == "delayed_review_supported"
    # Recreate the service against the same persisted profile and inject the same time.
    from fastapi.testclient import TestClient
    from app.main import create_app
    settings = client.app.dependency_overrides[get_settings]()
    reopened = create_app(settings)
    reopened.dependency_overrides[get_settings] = lambda: settings
    install_clock(reopened, clock)
    with TestClient(reopened) as restarted:
        assert call(restarted, items["speaking"]["id"])["local_recording_id"] == "r1-new-take"
        assert call(restarted, items["listening"]["id"])["review_state"] == "passed_delayed"


def test_successive_intervals_failed_review_remediation_and_invalid_chain(scheduled):
    client, factory, clock, items, _ = scheduled
    first = items["listening"]
    clock[0] += timedelta(days=1, minutes=5)
    seen = set()
    for interval in (3, 7, 14):
        sid = first["id"]
        task = call(client, f"{sid}/start", "post")["independent_task"]
        assert task["id"] not in seen
        seen.add(task["id"])
        with factory() as db:
            answer = db.get(SkillReview, sid).material["answer"]
        completed = call(client, f"{sid}/answer", "post", json={"answer": answer})
        due = datetime.fromisoformat(completed["next_review_at"])
        assert due == clock[0] + timedelta(days=interval)
        first = next(row for row in client.get(BASE).json() if row["skill"] == "listening")
        assert client.post(f"{BASE}/{first['id']}/start").status_code == 400
        clock[0] = due
    sid = first["id"]
    task = call(client, f"{sid}/start", "post")["independent_task"]
    assert task["id"] not in seen
    with factory() as db:
        answer = db.get(SkillReview, sid).material["answer"]
    wrong = next(choice for choice in task["options"] if choice != answer)
    failed = call(client, f"{sid}/answer", "post", json={"answer": wrong})
    assert failed["review_state"] == "failed" and failed["next_review_at"] is None
    assert row_for(model(client), "listening", "detail")["state"] == "candidate_weakness"
    practice = failed["remediation_task"]
    assert "answer" not in practice
    clock[0] += timedelta(seconds=1)
    fixed = call(client, f"{sid}/practice", "post", json={"answer": practice["options"][0]})
    assert fixed["remediation_feedback"] and not fixed["retention_verified"]
    assert row_for(model(client), "listening", "detail")["history"][-1]["stage"] == "practice"
    with factory.begin() as db:
        first_review = items["listening"]["id"]
        db.add(EvidenceValidityEvent(target_type="review_item", target_id=first_review,
            status="invalidated", reason="Test lineage invalidation", source="r1-tests", idempotency_key="invalidate-r1"))
    assert call(client, sid)["review_state"] == "insufficient_evidence"
    assert row_for(model(client), "listening", "detail")["retention"] == "pending_delayed_review"


def test_exhaustion_withholds_reused_reading_material(scheduled):
    client, _, clock, items, _ = scheduled
    item = items["reading"]
    clock[0] += timedelta(days=2)
    # A depleted approved pool is a permanent observation for this response, never a score.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(review_materials, "reading_pool", lambda cause: iter(()))
        started = call(client, f"{item['id']}/start", "post")
        assert started["review_state"] == "material_unavailable"
        assert not started["independent_task"] and not started["retention_verified"]
        assert client.post(f"{BASE}/{item['id']}/answer", json={"answer": "true"}).status_code == 400


def test_cross_skill_migration_follows_listening_and_matches_the_orm(session_factory, test_settings):
    from alembic.migration import MigrationContext
    from sqlalchemy import inspect

    revision = "0019_cross_skill_reviews"
    script = ScriptDirectory.from_config(get_alembic_config(test_settings.database_url))
    assert script.get_revision(script.get_current_head()).down_revision == revision
    assert script.get_revision(revision).down_revision == "0018_listening_tutorial"
    with session_factory() as db:
        connection = db.connection()
        inspector = inspect(connection)
        assert MigrationContext.configure(connection).get_current_revision() == script.get_current_head()
        assert [column["name"] for column in inspector.get_columns("skill_reviews")] == list(SkillReview.__table__.columns.keys())
        assert not connection.exec_driver_sql("PRAGMA foreign_key_check").all()


def test_configured_intervals_do_not_rewrite_an_existing_due_date(scheduled):
    client, _, clock, items, _ = scheduled
    scheduled_for = items["listening"]["scheduled_for"]
    install_clock(client.app, clock, (2, 5))
    fetched = by_skill(call(client, "plan", "post", json={"speaking": [SPEAKING]}))
    assert fetched["listening"]["scheduled_for"] == scheduled_for
    clock[0] += timedelta(days=2)
    sid = items["listening"]["id"]
    started = call(client, f"{sid}/start", "post")
    task = started["independent_task"]
    question = next(item for item_id, item in LISTENING_ITEMS.items() if item_id == task["id"])
    saved = call(client, f"{sid}/answer", "post", json={"answer": question.options[question.correct_index]})
    assert datetime.fromisoformat(saved["next_review_at"]) == clock[0] + timedelta(days=5)
