"""Exercise server-owned recommendations against real task entry points and results."""
from datetime import datetime, timedelta, timezone
import json
from uuid import uuid4

import pytest

from app.api.v1.dependencies import get_model_provider
from app.config import get_settings
from app.content import listening_tutorial, review_materials
from app.model_provider import ModelResponse, TokenUsage
from app.persistence.models import EvidenceValidityEvent, SkillReview
from scripts.writing_d4_harness import WritingRun
from tests.test_cross_skill_review import by_skill, call, install_clock, seed_origins
from tests.test_learning_memory import listening_probe, reading_probe
from tests.test_listening_tutorial import answer, path, run
from tests.test_ielts_pivot import ielts_client  # noqa: F401
from tests.test_matching_headings_transfer_review import _submit, phase4_client  # noqa: F401
from tests.test_reading_article_practice import choose_exam, publish

BASE = "/api/v1/study-agent/decisions"


def decide(client, *, minutes=15, learner="default_learner", model=False, **extra):
    return client.post(BASE, params={"learner_id": learner}, json={
        "request_key": uuid4().hex, "minutes": minutes, "allow_model": model, **extra,
    }).raise_for_status().json()


def choose(plan, *, tool=None, action=None):
    if tool is None and action is None:
        return next(item for item in plan["candidates"] if item["id"] == plan["selected_id"])
    return next(item for item in plan["candidates"]
                if (tool is None or item["tool"] == tool) and (action is None or item["action"] == action))


def start(client, plan, task=None, **extra):
    return client.post(f"{BASE}/{plan['id']}/start", json={
        "candidate_id": (task or choose(plan))["id"], **extra,
    }).raise_for_status().json()


def sync(client, plan, **extra):
    return client.post(f"{BASE}/{plan['id']}/sync", json=extra).raise_for_status().json()


def record_listening_error(client, wrong):
    session, payload = run(client, wrong=wrong)
    return session, client.post(session + "/submit", json=payload).raise_for_status().json()


def test_new_learner_time_and_switch_skip_resume(client, migrated_engine):
    short = decide(client, minutes=1)
    assert short["state"] == "empty" and not short["candidates"]
    plan = decide(client, minutes=5, model=True)
    assert plan["mode"] == "rules" and plan["model_audit"]["fallback"] == "model_unavailable"
    assert all(item["minutes"] <= 5 and item["target"] is None for item in plan["candidates"])
    assert {item["skill"] for item in plan["candidates"]} >= {"listening", "speaking"}
    assert client.get(BASE, params={"learner_id": "another"}).json() == []
    assert client.post(f"{BASE}/{plan['id']}/start", params={"learner_id": "another"},
                       json={"candidate_id": plan["selected_id"]}).status_code == 404
    unidentified = client.post(f"{BASE}/{plan['id']}/start", json={"candidate_id": "unknown"})
    assert unidentified.status_code == 422
    row = start(client, plan, choose(plan, tool="speaking_prompt"))
    assert row["execution"]["workspace"] == "speaking"
    assert sync(client, row)["state"] == "running"
    selected = row["execution"]
    client.post("/api/v1/speaking/practices", json={
        "recording_id": "a1-speaking-real-registration", "prompt_id": selected["prompt_id"],
        "prompt_version": selected["version"], "duration_seconds": 8,
        "recorded_at": datetime.now(timezone.utc).isoformat(), "self_check": [],
    }).raise_for_status()
    assert sync(client, row)["result"]["reference"] == "a1-speaking-real-registration"
    fresh = decide(client, minutes=5)
    skipped = client.post(f"{BASE}/{fresh['id']}/skip").raise_for_status().json()
    assert skipped["state"] == "skipped"
    assert fresh["selected_id"] not in {item["id"] for item in decide(client, minutes=5)["candidates"]}


def test_multiple_weaknesses_preserve_candidates_and_distinct_evidence(client, session_factory):
    publish(session_factory)
    choose_exam(client, "default_learner", "academic")
    reading_probe(client, "urban-green-spaces-v1", "false", "true")
    reading_probe(client, "the-science-of-memory-v1", "not_given", "true")
    listening_probe(client, {3: "10:50"}, 3, "detail")
    plan = decide(client)
    training = [item for item in plan["candidates"] if item["action"] == "practice"]
    assert {item["skill"] for item in training} == {"reading", "listening"}
    assert all(item["evidence"] and item["target"] for item in training)
    assert choose(plan)["skill"] == "reading"
    assert start(client, plan)["execution"]["workspace"] == "reading"


def test_saved_skill_goal_affects_executable_lesson_without_inventing_a_level(client, migrated_engine):
    client.put("/api/v1/profile/exam-preparation", json={
        "exam_variant": "academic", "target_overall_band": 7.5,
        "target_skill_bands": {"listening": 7.5, "reading": 7.5, "writing": 7.5, "speaking": 8},
    }).raise_for_status()
    candidate = choose(decide(client, minutes=5))
    assert candidate["skill"] == "speaking"
    assert candidate["goal_reason"] == "结合口语目标 Band 8.0，先收集该科的有效作答证据。"
    assert candidate["target"] is None


def test_lesson_debrief_uses_the_submitted_item_then_opens_its_real_probe(client, migrated_engine):
    session, payload = run(client, wrong={3: "10:50"})
    plan = decide(client)
    task = next(item for item in plan["candidates"]
                if item["tool"] == "listening_practice" and item["source"]["lesson_id"] == "study-group-workshop")
    opened = start(client, plan, task)
    assert sync(client, opened)["result"] is None
    submitted = client.post(session + "/submit", json=payload).raise_for_status().json()
    assert opened["execution"]["session_id"] == submitted["session_id"]
    checked = sync(client, opened)["result"]["teaching"]
    missed = submitted["results"][2]["question"]
    assert checked["observation"] == "本组答对 4/5。第 3 题值得回听。你的答案是「10:50」，正确答案是「10:15」。"
    assert checked["explanation"] == missed["explanation"]
    next_plan = decide(client)
    probe = choose(next_plan)
    assert probe["action"] == "diagnose" and probe["source"]["item_id"] == missed["id"]
    assert start(client, next_plan)["execution"]["item_id"] == missed["id"]


def test_insufficient_diagnosis_executes_full_listening_result_loop(client, migrated_engine):
    session, formal = record_listening_error(client, {3: "10:50"})
    install_clock(client.app, [datetime.now(timezone.utc)])
    plan = decide(client)
    diagnosis = choose(plan)
    assert diagnosis["action"] == "diagnose" and diagnosis["target"] is None
    opened = start(client, plan)
    assert opened["state"] == "running"
    assert opened["execution"]["session_id"] == formal["session_id"]
    assert start(client, plan)["execution"] == opened["execution"]
    uri = path(session, 3)
    assert client.get(uri).raise_for_status().json()["probe"]["answer"] is None
    assert sync(client, plan)["result"] is None
    answer(client, uri, "probe", "detail").raise_for_status()
    assert sync(client, plan)["state"] == "completed"
    next_plan = decide(client)
    assert choose(next_plan)["action"] == "practice"
    start(client, next_plan)
    checked = answer(client, uri, "practice", listening_tutorial.PRACTICE["detail"].correct_index)
    assert checked.raise_for_status().json()["practice"]["feedback"]["is_correct"]
    assert sync(client, next_plan)["result"]["outcome"] == "passed"
    final = decide(client)
    assert choose(final)["action"] == "transfer"
    assert start(client, final)["execution"]["session_id"] == formal["session_id"]
    history = client.get(BASE).raise_for_status().json()
    assert [row["id"] for row in history[:3]] == [final["id"], next_plan["id"], plan["id"]]


def test_failed_independent_transfer_changes_next_action(client, migrated_engine):
    uri = listening_probe(client, {3: "10:50"}, 3, "detail")
    current = answer(client, uri, "practice", listening_tutorial.PRACTICE["detail"].correct_index).raise_for_status().json()
    item = next(item for item in listening_tutorial.TRANSFERS["detail"] if item.id == current["transfer"]["id"])
    plan = decide(client)
    assert choose(plan)["action"] == "transfer"
    start(client, plan)
    answer(client, uri, "transfer", (item.correct_index + 1) % len(item.options)).raise_for_status()
    assert sync(client, plan)["result"]["outcome"] == "failed"
    next_plan = decide(client)
    assert choose(next_plan)["action"] == "collect_evidence"
    assert "未通过" in choose(next_plan)["reason"]
    assert start(client, next_plan)["state"] == "running"


@pytest.fixture
def due_state(client, session_factory):
    publish(session_factory)
    seed_origins(client)
    clock = [datetime.now(timezone.utc)]
    install_clock(client.app, clock)
    items = by_skill(call(client, "plan", "post", json={}))
    clock[0] += timedelta(days=2)
    return client, session_factory, items


def test_due_review_starts_pinned_independent_material(due_state):
    client, _, items = due_state
    plan = decide(client)
    assert choose(plan)["action"] == "review"
    assert choose(plan)["source"]["review_id"] in {item["id"] for item in items.values()}
    opened = start(client, plan)
    item = call(client, opened["execution"]["review_id"])
    assert item["independent_task"] and "answer" not in item["independent_task"]


def test_failed_delayed_review_offers_the_real_remediation(due_state):
    client, factory, items = due_state
    plan = decide(client)
    review = next(item for item in plan["candidates"] if item["source"].get("review_id") == items["listening"]["id"])
    opened = start(client, plan, review)
    identifier = opened["execution"]["review_id"]
    with factory() as db:
        material = db.get(SkillReview, identifier).material
    wrong = next(value for value in material["options"] if value != material["answer"])
    assert call(client, identifier + "/answer", "post", json={"answer": wrong})["review_state"] == "failed"
    assert sync(client, plan)["result"]["outcome"] == "failed"
    remedy_plan = decide(client)
    remedy = choose(remedy_plan, tool="review_remediation")
    result = start(client, remedy_plan, remedy)
    task = call(client, result["execution"]["review_id"])["remediation_task"]
    assert task and "answer" not in task
    call(client, identifier + "/practice", "post", json={"answer": task["options"][0]})
    assert sync(client, remedy_plan)["state"] == "completed"


def test_invalidated_evidence_blocks_a_pinned_candidate(client, session_factory):
    record_listening_error(client, {3: "10:50"})
    plan = decide(client)
    attempt = choose(plan)["source"]["attempt_id"]
    with session_factory.begin() as db:
        db.add(EvidenceValidityEvent(target_type="attempt", target_id=attempt, status="invalidated",
            reason="test invalidity", source="a1-tests", idempotency_key="a1-invalidate"))
    assert start(client, plan)["state"] == "blocked"
    fresh = decide(client)
    assert all(item["source"].get("attempt_id") != attempt for item in fresh["candidates"])


def test_exhausted_independent_pool_gives_no_repeated_review(due_state, monkeypatch):
    client, _, items = due_state
    for skill in ("listening", "reading"):
        monkeypatch.setattr(review_materials, skill + "_pool", lambda cause: iter(()))
        closed = call(client, items[skill]["id"] + "/start", "post")
        assert closed["review_state"] == "material_unavailable"
    plan = decide(client, minutes=5)
    assert all(item["action"] != "review" for item in plan["candidates"])
    assert start(client, plan)["state"] == "running"


def test_writing_execution_pins_transfer_and_waits_for_student_submission(client, migrated_engine):
    writing = WritingRun.create(client, "default_learner")
    writing.finish_training()
    plan = decide(client)
    item = choose(plan, tool="writing_guided", action="transfer")
    open_plan = start(client, plan, item)
    assert open_plan["execution"]["run_id"] == writing.run_id
    transfer = writing.call("GET", "/transfer")
    assert not transfer["repeated_exposure"] and not transfer["response"]
    assert sync(client, plan)["state"] == "running"
    writing.call("POST", "/transfer/submit", {"body": "The first option serves more residents.",
                 "version": transfer["draft"]["version"], "idempotency_key": uuid4().hex})
    assert sync(client, plan)["state"] == "completed"


def test_agent_starts_new_writing_on_a_path_that_can_open_a_real_followup(client, migrated_engine):
    plan = decide(client, minutes=20)
    task_two = next(item for item in plan["candidates"]
                    if item["tool"] == "writing_sample" and item["source"]["task_id"] == "working-from-home")
    opened = start(client, plan, task_two)
    assert opened["execution"]["workspace"] == "writing-assessment"
    run_id = opened["execution"]["run_id"]
    uri = f"/api/v1/assessment-runs/{run_id}/writing"
    view = client.get(uri).raise_for_status().json()
    assert view["task_status"] == "in_progress" and sync(client, opened)["result"] is None
    client.post(uri + "/submit", json={
        "body": "I favour additional bus services because people need reliable public transport.",
        "version": view["draft"]["version"], "task_version": view["task_version"],
        "prompt_version": view["prompt"]["prompt_version"], "prompt_id": view["prompt"]["prompt_id"],
        "idempotency_key": uuid4().hex,
    }).raise_for_status()
    assert sync(client, opened)["result"]["teaching"]["observation"].startswith("已收到你的原文")
    followup = decide(client, minutes=20)
    task = choose(followup)
    assert task["tool"] == "writing_guided" and task["action"] == "diagnose"
    assert start(client, followup)["execution"]["run_id"] == run_id


def test_original_diagnostic_engine_dispatches_a_real_reading_probe(phase4_client):
    client, _, _ = phase4_client
    choose_exam(client, "default_learner", "academic")
    session = client.post("/api/v1/sessions", json={
        "topic_id": "ielts-mh-academic", "exam_variant": "academic", "question_type": "matching_headings",
    }).raise_for_status().json()
    attempt = _submit(client, session["id"], session["current_question"],
        dict(zip(("paragraph-a", "paragraph-b", "paragraph-c"), ("ii", "iii", "v"))), "a1-mh-engine")
    plan = decide(client)
    choice = choose(plan, tool="diagnostic_engine")
    assert choice["source"]["case_id"] == attempt["diagnostic_case_id"]
    opened = start(client, plan, choice)
    assert opened["state"] == "running" and opened["execution"]["workspace"] == "learning"
    next_question = client.get(f"/api/v1/sessions/{session['id']}").raise_for_status().json()["current_question"]
    assert next_question["question_role"] == "diagnostic_followup"
    assert next_question["id"] == opened["execution"]["question_id"]
    assert sync(client, plan)["state"] == "running"


class StructuredProvider:
    provider_name = "structured-test"
    model_name = "selection"

    def __init__(self, invalid=False):
        self.invalid = invalid
        self.calls = 0

    def is_configured(self):
        return True

    def generate_structured(self, request, schema_cls):
        self.calls += 1
        candidates = json.loads(request.user_prompt)
        assert all(set(candidate) == {"id", "skill", "action", "minutes", "priority"} for candidate in candidates)
        assert request.max_attempts == 1
        identifier = "untrusted" if self.invalid else candidates[-1]["id"]
        parsed = schema_cls(candidate_id=identifier, criterion="time_fit")
        return ModelResponse(parsed_output=parsed, raw_json={}, prompt_version=request.prompt_version,
            provider_name=self.provider_name, model_name=self.model_name, redacted_summary="structured choice",
            usage=TokenUsage(total_tokens=250))


@pytest.mark.parametrize("invalid", [False, True])
def test_structured_model_compare_candidate_whitelist_and_budget(client, migrated_engine, test_settings, invalid):
    settings = test_settings.model_copy(update={"allow_remote_model_calls": True, "adaptive_study_daily_token_budget": 1536})
    client.app.dependency_overrides[get_settings] = lambda: settings
    provider = StructuredProvider(invalid)
    client.app.dependency_overrides[get_model_provider] = lambda: provider
    plan = decide(client, minutes=5, model=True)
    assert plan["mode"] == ("rules" if invalid else "model")
    if invalid:
        assert plan["model_audit"]["fallback"] == "candidate_rejected"
    assert plan["charged_tokens"] == 1536 and plan["model_audit"]["reported_tokens"] == 250
    client.post(f"{BASE}/{plan['id']}/skip").raise_for_status()
    second = decide(client, minutes=5, model=True)
    assert second["model_audit"]["fallback"] == "budget_exhausted" and provider.calls == 1
