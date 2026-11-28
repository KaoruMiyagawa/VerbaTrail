"""Cross-skill projection is reconstructed from existing persisted evidence."""
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select

from app.application.reading_listening_memory import LISTENING_ITEMS
from app.content import listening_tutorial
from app.content import reading_tfng_tutorial_v2 as reading_bank
from app.persistence.models import EvidenceLink, EvidenceValidityEvent
from scripts.verify_writing_w32 import prepare_case
from scripts.writing_d4_harness import WritingRun, prepare_database, scratch, server
from scripts.writing_w32_cases import CASES
from tests.test_ielts_pivot import ielts_client  # noqa: F401
from tests.test_listening_tutorial import answer as listening_answer, path as listening_path, run as listening_run
from tests.test_matching_headings_transfer_review import _answer_for, _reach_transfer, _submit, phase4_client  # noqa: F401
from tests.test_reading_article_practice import choose_exam, publish
from tests.test_reading_tfng_tutorial import answer as reading_answer, submitted_article


def model(client, learner="default_learner"):
    return client.get("/api/v1/learner-model", params={"learner_id": learner}).raise_for_status().json()


def row_for(body, skill, cause):
    return next(row for row in body["error_memory"] if (row["skill"], row["cause"]) == (skill, cause))


def reading_probe(client, article, selected, correct, cause="paraphrase_recognition"):
    _, path, _ = submitted_article(client, article, selected=selected, correct=correct)
    current = client.post(path).raise_for_status().json()
    scenario = reading_bank.SCENARIOS[selected, correct]
    choice = next(key for key, value in scenario.branches.items() if value.code == cause)
    return path, current, reading_answer(client, path, current, choice)


def listening_probe(client, wrong, number, report, learner="default_learner"):
    session, payload = listening_run(client, learner=learner, wrong=wrong)
    params = {"learner_id": learner}
    client.post(session + "/submit", params=params, json=payload).raise_for_status()
    path = listening_path(session, number)
    client.post(path + "/start", params=params).raise_for_status()
    listening_answer(client, path, "probe", report, learner=learner).raise_for_status()
    return path


def test_cross_skill_scope_replay_new_evidence_and_invalidation(client, session_factory):
    publish(session_factory)
    choose_exam(client, "default_learner", "academic")
    first = reading_probe(client, "urban-green-spaces-v1", "false", "true")
    reading_probe(client, "the-science-of-memory-v1", "not_given", "true")
    reading_probe(client, "ocean-exploration-v2", "true", "false", "qualifier_scope")
    before = model(client)
    current = row_for(before, "reading", "paraphrase_recognition")
    assert current["state"] == "supported_weakness"
    assert current["occurrence_count"] == current["independent_support_count"] == 2
    assert row_for(before, "reading", "qualifier_scope")["state"] == "candidate_weakness"
    assert not before["cross_skill_hypotheses"]
    path = listening_probe(client, {2: "The north entrance"}, 2, "paraphrase")
    listening_probe(client, {3: "10:50"}, 3, "detail", learner="other")
    cross = model(client)
    hearing = row_for(cross, "listening", "paraphrase")
    assert hearing["state"] == "candidate_weakness" and hearing["independent_support_count"] == 0
    assert {item["method"] for item in hearing["history"]} == {"objective_answer", "self_report"}
    assert cross["cross_skill_hypotheses"][0]["memory_ids"] == [hearing["id"], current["id"]]
    assert row_for(model(client, "other"), "listening", "detail")["occurrence_count"] == 1
    assert {item["skill"] for item in model(client, "other")["error_memory"]} == {"listening"}
    assert not model(client, "new")["error_memory"]
    listening_answer(client, path, "probe", "paraphrase").raise_for_status()
    assert model(client) == cross

    first_path, _, practice = first
    transfer = reading_answer(client, first_path, practice, reading_bank.PRACTICE["paraphrase_recognition"].answer)
    material = next(question for _, question in reading_bank.TRANSFER_CATALOG if question.id == transfer["question"]["id"])
    reading_answer(client, first_path, transfer, material.answer)
    after = row_for(model(client), "reading", "paraphrase_recognition")
    assert after["state"] == "transfer_verified" and after["retention"] == "pending_delayed_review"
    assert after["occurrence_count"] == 2
    transfer_evidence = next(event for event in after["history"] if event["stage"] == "transfer")
    with session_factory.begin() as db:
        db.add(EvidenceValidityEvent(target_type="decision_event", target_id=transfer_evidence["id"], status="invalidated",
            reason="审定此版迁移材料失效", source="memory-test", idempotency_key="test-invalid-transfer"))
    invalid = row_for(model(client), "reading", "paraphrase_recognition")
    assert invalid["state"] == "improvement_observed" and invalid["retention"] == "unverified"
    assert invalid["history"][-1]["validity"] == "invalidated"
    assert invalid["history"][-1]["validity_history"][0]["reason"] == "审定此版迁移材料失效"

    support = next(event for event in invalid["history"] if event["effect"] == "supports")
    with session_factory.begin() as db:
        link = db.get(EvidenceLink, support["id"])
        db.add(EvidenceLink(hypothesis_id=link.hypothesis_id, attempt_id=link.hypothesis.diagnostic_case.trigger_attempt_id,
            source_type="rule_check", source_ref="memory-test:counterevidence", relation="contradicts",
            summary="回到原文核对后，另一种原因更符合证据。"))
        # The invalidated training record must remain historical and must no longer support improvement.
        training = next(event for event in invalid["history"] if event["effect"] == "improved")
        db.add(EvidenceValidityEvent(target_type="decision_event", target_id=training["id"], status="review_required",
            reason="训练材料待复核", source="memory-test", idempotency_key="test-review-training"))
    corrected = row_for(model(client), "reading", "paraphrase_recognition")
    assert corrected["state"] == "candidate_weakness" and corrected["independent_support_count"] == 1
    assert corrected["independent_counter_count"] == 1
    assert any(event["effect"] == "contradicts" for event in corrected["history"])
    assert any(event["id"] == support["id"] and event["effect"] == "supports" for event in corrected["history"])


def test_listening_practice_and_transfer_are_one_original_occasion(client, migrated_engine):
    path = listening_probe(client, {2: "The north entrance", 3: "10:50"}, 2, "paraphrase")
    other_path = listening_path(path.split("/tutorial/")[0], 3)
    client.post(other_path + "/start").raise_for_status()
    listening_answer(client, other_path, "probe", "paraphrase").raise_for_status()
    practice = listening_answer(client, path, "practice", listening_tutorial.PRACTICE["paraphrase"].correct_index)
    task = LISTENING_ITEMS[practice.raise_for_status().json()["transfer"]["id"]]
    listening_answer(client, path, "transfer", task.correct_index).raise_for_status()
    before = model(client)
    row = row_for(before, "listening", "paraphrase")
    assert row["occurrence_count"] == 1 and row["independent_support_count"] == 0
    assert row["state"] == "transfer_verified" and row["retention"] == "pending_delayed_review"
    assert {event["stage"] for event in row["history"]} == {"answer", "followup", "practice", "transfer"}
    assert all(event["observed_at"] for event in row["history"])
    listening_answer(client, path, "transfer", task.correct_index).raise_for_status()
    assert model(client) == before


def test_due_review_reuses_attempt_lineage_and_audit(phase4_client):
    client, factory, clock = phase4_client
    cause = "main_idea_vs_detail"
    session, _, transfer = _reach_transfer(client, factory, "academic", cause, "m1-retention")
    learner = "default_learner"
    submitted = _submit(client, session["id"], transfer, _answer_for(factory, transfer), "m1-transfer")
    row = row_for(model(client, learner), "reading", cause)
    assert row["state"] == "transfer_verified" and row["retention"] == "pending_delayed_review"
    review = next(item for item in client.get("/api/v1/reviews?status=pending").json()
                  if item["trigger_attempt_id"] == submitted["attempt_id"])
    assert client.post(f"/api/v1/reviews/{review['id']}/start").status_code == 400
    clock[0] += timedelta(days=1)
    started = client.post(f"/api/v1/reviews/{review['id']}/start").raise_for_status().json()
    sid = started["review_session_id"]
    question = client.get(f"/api/v1/sessions/{sid}").raise_for_status().json()["current_question"]
    result = _submit(client, sid, question, _answer_for(factory, question), "m1-due-review")
    verified = row_for(model(client, learner), "reading", cause)
    assert verified["retention"] == "delayed_review_supported"
    assert verified["occurrence_count"] == 1
    with factory.begin() as db:
        db.add(EvidenceValidityEvent(target_type="attempt", target_id=result["attempt_id"],
            status="invalidated", reason="复习版本失效", source="memory-test", idempotency_key="test-invalid-review"))
    audited = row_for(model(client, learner), "reading", cause)
    assert audited["retention"] == "pending_delayed_review" and audited["history"][-1]["validity"] == "invalidated"


def test_formal_writing_candidate_revision_and_transfer_keep_the_same_source(client, migrated_engine):
    run = WritingRun.create(client, "writing-memory")
    submission, _, _, _ = run.finish_training()
    transfer = run.call("POST", "/transfer/start")
    submitted = run.call("POST", "/transfer/submit", {
        "body": "I would try the later time because more neighbours can attend.",
        "version": transfer["draft"]["version"], "idempotency_key": uuid4().hex,
    })
    history = [event for row in model(client, run.learner)["error_memory"] for event in row["history"]]
    assert all(event["occasion_id"] == submission["submission_id"] for event in history)
    assert {"diagnosis", "followup", "practice", "transfer"} <= {item["stage"] for item in history}
    assert any(ref["id"] == submitted["response"]["id"] for item in history for ref in item["references"])
    assert any(item["method"] == "self_report" for item in history)
    assert any(item["effect"] == "supports" for item in history)
    assert all(item["retention_after"] == "unverified" for item in history)
    assert not model(client, "other")["error_memory"]


def test_writing_model_revision_observation_and_transfer_evaluation_restore_without_claiming_retention():
    with scratch() as directory:
        root = Path(directory)
        prepare_database(root)
        with server(root, mode="w32") as (client, _):
            results = {}
            for stage in ("revision", "transfer"):
                case = next(case for case in CASES if case.stage == stage and case.verdict == "improved")
                run = WritingRun.create(client, f"memory-writing-{stage}")
                original, final = prepare_case(run, case)
                evaluation = run.call("POST", f"/evaluations/{stage}", {"allow_model": True})
                assert evaluation["result"]["verdict"] == "improved"
                result = model(client, run.learner)
                rows = [row for row in result["error_memory"] if any(event["stage"] == stage and
                        event["method"] == "model_inference" for event in row["history"])]
                assert len(rows) == 1
                row = rows[0]
                assert row["retention"] == "unverified"
                assert row["independent_support_count"] == 0
                assert (row["state"] == "improvement_observed") == (stage == "revision")
                event = next(event for event in row["history"] if event["method"] == "model_inference"
                             and event["stage"] == stage)
                assert event["occasion_id"] == original["submission_id"]
                assert any(ref["id"] == final["id"] and ref["quote"] for ref in event["references"])
                assert event["effect"] == ("improved" if stage == "revision" else "neutral")
                results[run.learner] = result
        with server(root, mode="w32") as (client, _):
            assert all(model(client, learner) == result for learner, result in results.items())
