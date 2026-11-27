"""Writing semantics contract tests using only the original W3.1 corpus."""

from pathlib import Path
from uuid import uuid4

from app.decision.writing_agent_schemas import WritingAgentOutcome
from scripts.verify_writing_w31 import start_case
from scripts.writing_d4_harness import WritingRun, prepare_database, scratch, server
from scripts.writing_w31_cases import CASES


def test_original_corpus_has_two_distinct_essays_per_case_type_with_exact_references():
    assert len(CASES) == len({case.body for case in CASES}) == 12
    assert len({case.category for case in CASES}) == 6
    for category in {case.category for case in CASES}:
        assert sum(case.category == category for case in CASES) == 2
    for case in CASES:
        assert len(case.body.split("\n\n")) == 2
        assert len(case.body.split()) >= 80
        assert all(observation.quote in case.body for observation in case.expected if observation.quote)


def test_all_original_cases_accept_scripted_evidence_and_route_only_supported_training():
    questions = {}
    with scratch() as directory:
        root = Path(directory)
        prepare_database(root)
        with server(root, mode="w31") as (client, _):
            for case in CASES:
                run = WritingRun.create(client)
                formal = start_case(run, case)
                initial = run.call("POST", "/diagnostic/start", {"idempotency_key": uuid4().hex, "allow_model": True})
                outcome = initial["initial"]["outcome"]
                assert outcome["method"] == "structured_model"
                assert initial["initial"]["model_call"]["provider_name"] == "writing-w31-test-double"
                assert initial["verified_conclusion"] is None and not outcome["ability_evidence_valid"]
                evidence = {item["id"]: item["source_reference"]["quote"] for item in initial["evidence"]}
                findings = {item["aspect"]: item for item in outcome["argument_analysis"]}
                for expected in case.expected:
                    actual = findings[expected.aspect]
                    assert (actual["finding"], actual["excerpt"]) == (expected.finding, expected.quote)
                    if actual["excerpt"]:
                        assert actual["excerpt"] in evidence[actual["evidence_ids"][0]]
                    else:
                        assert actual["assessment"] == "insufficient_evidence"
                question = outcome["followup"]
                if case.question:
                    assert question["question"] == case.question
                    assert {item["hypothesis_id"] for item in question["contrasts"]} == set(question["hypothesis_ids"])
                    questions[case.id] = question["question"]
                    reviewed = run.call("POST", "/diagnostic/answer", {
                        "question_id": initial["initial"]["id"], "body": case.reply,
                        "idempotency_key": uuid4().hex, "allow_model": True,
                    })
                    decision = reviewed["followup"]
                    final = decision["outcome"]
                    assert final["method"] == "structured_model" and final["followup"] is None
                    assert decision["answer"]["body"] == case.reply and final["clarification"]["excerpt"] in case.reply
                    assert reviewed["tokens_charged"] == 1200 and reviewed["tokens_pending_reservation"] == 0
                    if case.id == "thin-ai":
                        assert next(row for row in final["hypotheses"] if row["id"] == "alternative")["status"] == "lowered"
                    if not case.focus:
                        assert {row["status"] for row in final["hypotheses"]} == {"insufficient_evidence"}
                else:
                    assert question is None
                    final = outcome
                plan = run.call("POST", "/training/start")["plan"]
                assert plan["mode"] == "exploratory"
                assert plan["aspect"] == (case.focus.aspect if case.focus else "task_alignment")
                assert plan["focus_hypothesis_id"] == ("primary" if case.focus else None)
                if case.focus:
                    assert plan["diagnostic_excerpt"] == case.focus.quote
                    assert final["training_suggestion"]["hypothesis_ids"] == ["primary"]
                else:
                    assert final["training_suggestion"] is None
                assert run.call("GET")["submission"] == formal
    assert questions["thin-ai"] != questions["link-spaces"]


def test_configured_fixture_does_not_call_model_without_phase_consent():
    with scratch() as directory:
        root = Path(directory)
        prepare_database(root)
        with server(root, mode="w31") as (client, _):
            case = CASES[0]
            first = WritingRun.create(client)
            start_case(first, case)
            skipped = first.call("POST", "/diagnostic/start", {"idempotency_key": uuid4().hex})
            assert skipped["model_available"] and skipped["initial"]["model_call"] is None
            assert skipped["initial"]["outcome"]["fallback_reason"] == "model_not_requested"
            assert not (root / "calls.log").exists()

            second = WritingRun.create(client)
            start_case(second, case)
            initial = second.call("POST", "/diagnostic/start", {"idempotency_key": uuid4().hex, "allow_model": True})
            review = second.call("POST", "/diagnostic/answer", {
                "question_id": initial["initial"]["id"], "body": case.reply, "idempotency_key": uuid4().hex,
            })["followup"]
            assert review["model_call"] is None and review["outcome"]["fallback_reason"] == "model_not_requested"
            assert (root / "calls.log").read_text(encoding="utf-8").splitlines() == ["1"]


def test_saved_v3_outcome_restores_without_new_model_fields():
    outcome = WritingAgentOutcome.model_validate({
        "method": "structured_model", "method_version": "writing-diagnostic-agent-v3",
        "argument_analysis": [{"aspect": "position", "interpretation": "Prior saved result.",
                               "evidence_ids": ["old-source"], "excerpt": "Prior quote."}],
        "hypotheses": [
            {"id": "a", "statement": "Possible gap.", "unresolved_question": "Which part?", "status": "candidate"},
            {"id": "b", "statement": "Another reading.", "unresolved_question": "What else?", "status": "candidate"},
        ],
        "followup": {"question": "Which explanation fits?", "hypothesis_ids": ["a", "b"],
                     "evidence_ids": ["old-source"], "discriminating_reason": "Seek context."},
        "decision_reason": "Old decision.", "unresolved_uncertainties": ["Still unresolved."],
    })
    assert outcome.argument_analysis[0].finding is None and outcome.followup.contrasts == []
    assert outcome.clarification is None and outcome.training_suggestion is None
