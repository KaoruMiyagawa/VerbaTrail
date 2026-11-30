"""A2 orchestration against real A1 tools with a seven-day injected calendar."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest

from app.config import get_settings
from app.api.v1.dependencies import get_model_provider
from app.main import create_app
from app.content import listening_tutorial, review_materials
from app.persistence.models import EvidenceValidityEvent, SkillReview
from fastapi.testclient import TestClient
from tests.test_adaptive_study import StructuredProvider, record_listening_error
from tests.test_cross_skill_review import call, install_clock
from tests.test_learning_memory import listening_probe
from tests.test_listening_tutorial import answer, path

API = "/api/v1/study-plan"
PREFERENCES = {"daily_minutes": 15, "preferred_skills": [], "utc_offset_minutes": 480, "allow_model": False}


def plan(client, preferences=None, learner="default_learner"):
    return client.post(API + "/replan", params={"learner_id": learner},
                       json={"preferences": preferences} if preferences else {}).raise_for_status().json()


def task(client, action, **payload):
    return client.post(API + "/task", json={"action": action, **payload}).raise_for_status().json()


def pick(view, *, action=None, tool=None):
    return next(slot for slot in view["slots"] if (not action or slot["candidate"]["action"] == action)
                and (not tool or slot["candidate"]["tool"] == tool))


def start(client, view, slot=None):
    return task(client, "start", plan_id=view["plan_id"], candidate_id=(slot or view["slots"][0])["candidate"]["id"])


def tick(client, active, clock, seconds=6):
    clock[0] += timedelta(seconds=seconds)
    return task(client, "pulse", task_id=active["id"])


def test_seven_day_replan_keeps_results_and_does_not_backfill_missed_tasks(client, session_factory):
    date = datetime.now(timezone.utc).replace(hour=2, minute=0, second=0, microsecond=0)
    clock = [date]
    install_clock(client.app, clock)
    session, _ = record_listening_error(client, {3: "10:50"})
    uri = path(session, 3)

    # Day 1 -- actual diagnostic work and same-day budget edit.
    first = plan(client, PREFERENCES)
    assert first["exam_date"] is None and first["target_overall_band"] is None
    original_slots = first["slots"]
    opened = start(client, first, pick(first, action="diagnose"))
    active = opened["active"]
    assert active["decision"]["execution"]["item_id"] in uri
    live = tick(client, active, clock)
    assert live["actual_seconds"] == 6 and not live["completed"]
    answer(client, uri, "probe", "detail").raise_for_status()
    final_first = tick(client, active, clock)
    assert final_first["completed"][0]["id"] == active["id"] and final_first["actual_seconds"] == 12
    shorter = plan(client, PREFERENCES | {"daily_minutes": 6, "preferred_skills": ["listening"]})
    assert shorter["completed"] == final_first["completed"]
    assert sum(slot["estimated_minutes"] for slot in shorter["slots"]) * 60 <= shorter["remaining_seconds"]

    # Day 2 intentionally has no activity. Day 3 uses fresh work and an actual failed transfer.
    clock[0] = date + timedelta(days=2)
    third = plan(client)
    assert "错过" in third["reason"]
    assert third["actual_seconds"] == 0 and not third["completed"]
    assert all(entry["day"] != (date + timedelta(days=1)).date().isoformat() for entry in third["history"])
    assert next(row for row in third["history"] if row["id"] == first["plan_id"])["slots"] == original_slots
    doing = start(client, third, pick(third, action="practice"))["active"]
    observed = answer(client, uri, "practice", listening_tutorial.PRACTICE["detail"].correct_index).raise_for_status().json()
    after_practice = tick(client, doing, clock)
    transfer = start(client, after_practice, pick(after_practice, action="transfer"))["active"]
    material = next(item for item in listening_tutorial.TRANSFERS["detail"] if item.id == observed["transfer"]["id"])
    answer(client, uri, "transfer", (material.correct_index + 1) % len(material.options)).raise_for_status()
    failed = tick(client, transfer, clock)
    assert "未通过" in failed["reason"]
    assert any(row["result"]["outcome"] == "failed" for row in failed["completed"])
    assert all(slot["candidate"]["id"] != transfer["candidate"]["id"] for slot in failed["slots"])

    # Day 4 -- establish a second skill episode, and attempt its due R1 review.
    clock[0] = date + timedelta(days=3)
    other = listening_probe(client, {2: "The north entrance"}, 2, "paraphrase")
    found = answer(client, other, "practice", listening_tutorial.PRACTICE["paraphrase"].correct_index).raise_for_status().json()
    candidate = next(item for item in listening_tutorial.TRANSFERS["paraphrase"] if item.id == found["transfer"]["id"])
    answer(client, other, "transfer", candidate.correct_index).raise_for_status()
    fourth = plan(client)
    review = start(client, fourth, pick(fourth, action="review"))["active"]
    review_id = review["decision"]["execution"]["review_id"]
    with session_factory() as db:
        material = db.get(SkillReview, review_id).material
    call(client, review_id + "/answer", "post", json={"answer": next(
        option for option in material["options"] if option != material["answer"])})
    recovery_plan = tick(client, review, clock)
    assert "补救" in recovery_plan["reason"]
    assert pick(recovery_plan, tool="review_remediation")

    # Day 5 -- the remedy carries forward once, as a real executable review task.
    clock[0] = date + timedelta(days=4)
    fifth = plan(client)
    remedy = start(client, fifth, pick(fifth, tool="review_remediation"))["active"]
    material = call(client, review_id)["remediation_task"]
    call(client, review_id + "/practice", "post", json={"answer": material["options"][0]})
    repaired = tick(client, remedy, clock)
    assert repaired["completed"][0]["candidate"]["tool"] == "review_remediation"

    # Day 6 -- evidence goes invalid while a diagnosis is still unstarted.
    clock[0] = date + timedelta(days=5)
    _, _ = record_listening_error(client, {1: "Room 12"})
    sixth = plan(client)
    selected = pick(sixth, action="diagnose")
    with session_factory.begin() as db:
        db.add(EvidenceValidityEvent(target_type="attempt", target_id=selected["candidate"]["source"]["attempt_id"],
            status="invalidated", reason="clock fixture", source="a2-test", idempotency_key="a2-sixth-day"))
    changed = start(client, sixth, selected)
    assert changed["active"] is None and "不可用" in changed["reason"]
    assert all(slot["candidate"]["id"] != selected["candidate"]["id"] for slot in changed["slots"])

    # Day 7 -- recreate the app; all data remains isolated and the old day's plan is expired.
    clock[0] = date + timedelta(days=6)
    settings = client.app.dependency_overrides[get_settings]()
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    install_clock(app, clock)
    with TestClient(app) as reopened:
        seventh = plan(reopened)
        assert seventh["day"] != sixth["day"]
        assert any(row["id"] == first["plan_id"] for row in seventh["history"])
        old = reopened.post(API + "/task", json={"action": "start", "plan_id": sixth["plan_id"],
                                                 "candidate_id": selected["candidate"]["id"]})
        assert old.status_code == 409
        assert reopened.get(API, params={"learner_id": "other"}).json() is None


def test_split_pause_resume_and_actual_daily_cap(client, migrated_engine):
    clock = [datetime.now(timezone.utc).replace(hour=2, minute=0, second=0, microsecond=0)]
    install_clock(client.app, clock)
    first = plan(client, PREFERENCES | {"daily_minutes": 3, "preferred_skills": ["writing"]})
    slot = pick(first, tool="writing_practice")
    assert slot["split"] and slot["estimated_minutes"] == 3 and slot["candidate"]["minutes"] > 3
    active = start(client, first, slot)["active"]
    original_decision = active["decision"]["id"]
    live = tick(client, active, clock)
    assert live["actual_seconds"] == 6
    task(client, "pause", task_id=active["id"])
    clock[0] += timedelta(minutes=20)
    resume = task(client, "resume", task_id=active["id"])
    assert resume["actual_seconds"] == 6
    assert resume["active"]["decision"]["id"] == original_decision
    for _ in range(12):
        live = tick(client, active, clock, 15)
    assert live["actual_seconds"] == 180 and live["remaining_seconds"] == 0
    assert live["active"]["status"] == "paused" and not live["completed"]
    assert client.post(API + "/task", json={"action": "resume", "task_id": active["id"]}).status_code == 409
    clock[0] += timedelta(days=1)
    next_day = plan(client)
    assert next_day["actual_seconds"] == 0 and next_day["active"]["total_seconds"] == 180
    assert task(client, "resume", task_id=active["id"])["active"]["decision"]["id"] == original_decision
    unavailable = plan(client, PREFERENCES | {"daily_minutes": 0, "preferred_skills": ["writing"]})
    assert not unavailable["slots"] and unavailable["remaining_seconds"] == 0
    assert unavailable["active"]["status"] == "paused" and unavailable["active"]["decision"]["id"] == original_decision


def test_skipped_material_and_duplicate_requests_do_not_create_parallel_tasks(client, migrated_engine):
    first = plan(client)
    candidate = first["slots"][0]["candidate"]["id"]
    skipped = task(client, "skip", plan_id=first["plan_id"], candidate_id=candidate)
    assert candidate not in {slot["candidate"]["id"] for slot in plan(client)["slots"]}
    next_candidate = skipped["slots"][0]["candidate"]["id"]
    intent = {"action": "start", "plan_id": skipped["plan_id"], "candidate_id": next_candidate}
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: client.post(API + "/task", json=intent), range(2)))
    assert all(result.status_code in (200, 409) for result in responses)
    active = plan(client)["active"]
    assert active and active["decision"]
    decision = active["decision"]["id"]
    assert all(result.status_code == 409 or result.json()["active"]["decision"] is None or
               result.json()["active"]["decision"]["id"] == decision for result in responses)
    assert client.post(API + "/task", params={"learner_id": "other"}, json={
        "action": "resume", "task_id": active["id"]}).status_code == 409


def test_replan_does_not_spend_model_budget_and_execution_uses_a1_budget(client, migrated_engine, test_settings):
    settings = test_settings.model_copy(update={"allow_remote_model_calls": True, "adaptive_study_daily_token_budget": 1536})
    client.app.dependency_overrides[get_settings] = lambda: settings
    provider = StructuredProvider()
    client.app.dependency_overrides[get_model_provider] = lambda: provider
    first = plan(client, PREFERENCES | {"allow_model": True})
    assert plan(client)["plan_id"] == first["plan_id"] and provider.calls == 0
    opened = task(client, "start", plan_id=first["plan_id"])["active"]
    assert opened["decision"]["mode"] == "model" and opened["decision"]["charged_tokens"] == 1536
    assert len(opened["decision"]["candidates"]) > 1
    assert opened["candidate"]["id"] != first["slots"][0]["candidate"]["id"]
    assert task(client, "start", plan_id=first["plan_id"])["active"]["id"] == opened["id"]
    skipped = task(client, "skip", task_id=opened["id"])
    assert skipped["active"] is None and provider.calls == 1
    following = task(client, "start", plan_id=skipped["plan_id"])["active"]
    assert following["decision"]["model_audit"]["fallback"] == "budget_exhausted"
    assert provider.calls == 1


def test_unavailable_due_material_is_explained_and_replaced(client, migrated_engine, monkeypatch):
    clock = [datetime.now(timezone.utc)]
    install_clock(client.app, clock)
    uri = listening_probe(client, {3: "10:50"}, 3, "detail")
    cooked = answer(client, uri, "practice", listening_tutorial.PRACTICE["detail"].correct_index).raise_for_status().json()
    work = next(item for item in listening_tutorial.TRANSFERS["detail"] if item.id == cooked["transfer"]["id"])
    answer(client, uri, "transfer", work.correct_index).raise_for_status()
    plan(client)
    clock[0] += timedelta(days=2)
    profile = "/api/v1/profile/exam-preparation"
    goals = {"exam_variant": "academic", "target_overall_band": 7.0,
             "target_skill_bands": {"reading": 7.0, "listening": 7.0, "writing": 7.0, "speaking": 7.0}}
    client.put(profile, json=goals | {"exam_date": (clock[0].date() + timedelta(days=30)).isoformat()}).raise_for_status()
    far = pick(plan(client), tool="start_review")["candidate"]
    exam_date = (clock[0].date() + timedelta(days=5)).isoformat()
    client.put(profile, json=goals | {"exam_date": exam_date}).raise_for_status()
    near = plan(client)
    review = pick(near, tool="start_review")["candidate"]
    assert near["exam_date"] == exam_date and near["target_overall_band"] == 7.0
    assert "考前两周" in near["stage_goal"] and review["id"] == far["id"] and review["priority"] > far["priority"]
    monkeypatch.setattr(review_materials, "listening_pool", lambda skill: iter(()))
    replacement = plan(client)
    assert any(row["due"] and not row["available"] for row in replacement["reviews"])
    assert all(slot["candidate"]["action"] != "review" for slot in replacement["slots"])
    assert replacement["slots"]
