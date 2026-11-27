"""Test semantic feedback on formal Writing stages over real isolated HTTP."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from app.decision.writing_evaluation import EvaluationInput, EvaluationProposal, SourceText, validate_evaluation
from scripts.verify_writing_w32 import prepare_case
from scripts.writing_d4_harness import WritingRun, digest, prepare_database, scratch, server, wait_until
from scripts.writing_w32_cases import CASES


def test_corpus_and_authoritative_citations_restore_with_formal_texts():
    with scratch() as directory:
        root = Path(directory)
        prepare_database(root)
        records = {}
        with server(root, mode="w32") as (client, _):
            for case in CASES:
                run = WritingRun.create(client, f"w32-{case.id}")
                path = f"/evaluations/{case.stage}"
                run.call("GET", path, status=409)
                original, final = prepare_case(run, case)
                assert run.call("GET", path)["reason"] == "awaiting_consent"
                run.call("POST", path, {"allow_model": False}, status=422)
                run.call("POST", path, {"allow_model": "true"}, status=422)
                run.call("GET", path, learner="another-reader", status=404)
                response = run.call("POST", path, {"allow_model": True})
                assert response["state"] == "candidate", (case.id, response)
                assert response["provider_name"] == "writing-w32-test-double"
                result = response["result"]
                assert result["verdict"] == case.verdict and result["next_step"] == case.next_step
                assert not result["ability_evidence_valid"] and not result["long_term_mastery_verified"]
                if case.extra_kind:
                    assert case.extra_kind in {item["kind"] for item in result["findings"]}
                for finding in result["findings"]:
                    for cite in finding["citations"]:
                        text = original if cite["source"] == "original" else final
                        assert cite["text_id"] == text.get("submission_id", text.get("id"))
                        assert cite["body_sha256"] == digest(text["body"])
                        assert text["body"].encode("utf-16-le")[2 * cite["start"]:2 * cite["end"]].decode("utf-16-le") == cite["quote"]
                assert run.call("POST", path, {"allow_model": True}) == response
                assert run.call("GET")["submission"] == original
                records[run.run_id] = (run.learner, original, path, response)
            assert len((root / "calls.log").read_text().splitlines()) == 3 * len(CASES)
        with server(root, mode="w32") as (client, _):
            for run_id, (learner, original, path, expected) in records.items():
                restored = WritingRun(client, run_id, learner)
                assert restored.call("GET")["submission"] == original
                assert restored.call("GET", path) == expected


def test_unconfigured_model_leaves_both_stages_not_assessed():
    with scratch() as directory:
        root = Path(directory)
        prepare_database(root)
        with server(root) as (client, _):
            run = WritingRun.create(client)
            prepare_case(run, CASES[-1], use_diagnostic_model=False)
            for stage in ("revision", "transfer"):
                path = f"/evaluations/{stage}"
                view = run.call("GET", path)
                assert view["state"] == "not_assessed" and view["result"] is None
                assert view["reason"] == "remote_disabled" and not view["can_request"]
                assert run.call("POST", path, {"allow_model": True}) == view
            assert not (root / "calls.log").exists()


def test_repeated_transfer_does_not_request_independence_feedback():
    with scratch() as directory:
        root = Path(directory)
        prepare_database(root)
        with server(root, mode="w32") as (client, _):
            # D1's existing position track uses two materials before re-exposure.
            runs = [WritingRun.create(client) for _ in range(3)]
            for run in runs:
                run.finish_training()
                task = run.call("POST", "/transfer/start")
            assert task["repeated_exposure"]
            run.call("POST", "/transfer/submit", {
                "body": "I suggest publishing the guide after the exhibition.", "version": 0,
                "idempotency_key": "repeated-material",
            })
            view = run.call("POST", "/evaluations/transfer", {"allow_model": True})
            assert view["reason"] == "repeated_exposure" and view["result"] is None
            assert not (root / "calls.log").exists()


def test_single_reservation_and_shared_budget_block_a_second_stage_after_overrun():
    with scratch() as directory:
        root = Path(directory)
        prepare_database(root)
        with server(root, mode="w32") as (client, _), ThreadPoolExecutor(max_workers=1) as pool:
            run = WritingRun.create(client)
            prepare_case(run, CASES[-1])
            (root / "pause-evaluation").touch()
            (root / "overrun-evaluation").touch()
            path = "/evaluations/revision"
            pending = pool.submit(run.call, "POST", path, {"allow_model": True})
            try:
                wait_until((root / "evaluation-called").exists, label="one held evaluation")
                assert run.call("GET", path)["state"] == "processing"
                assert run.call("POST", path, {"allow_model": True})["state"] == "processing"
            finally:
                (root / "release-evaluation").touch()
            final = pending.result(timeout=10)
            assert final["state"] == "candidate"
            other = run.call("POST", "/evaluations/transfer", {"allow_model": True})
            assert other["reason"] == "budget_exhausted" and other["result"] is None
            assert run.call("GET", "/evaluations/transfer") == other
            assert (root / "calls.log").read_text().splitlines() == ["1", "1", "1"]


def test_invalid_provider_quote_is_saved_as_not_assessed():
    with scratch() as directory:
        root = Path(directory)
        prepare_database(root)
        with server(root, mode="w32") as (client, _):
            run = WritingRun.create(client)
            prepare_case(run, CASES[0])
            (root / "invalid-evaluation").touch()
            path = "/evaluations/revision"
            outcome = run.call("POST", path, {"allow_model": True})
            assert outcome["reason"] == "invalid_model_output" and outcome["result"] is None
            assert run.call("GET", path) == outcome


@pytest.mark.parametrize("stage,cite,next_step", [
    ("revision", {"source": "revision", "quote": "Longer."}, "Compare the argument."),
    ("transfer", {"source": "original", "quote": "Old text."}, "Check the new case."),
    ("transfer", {"source": "transfer", "quote": "A new example."}, "This earns IELTS Band 7."),
])
def test_validator_rejects_missing_comparison_wrong_stage_or_band(stage, cite, next_step):
    texts = ({"original": SourceText("a", "Old text."), "revision": SourceText("b", "Longer.")}
             if stage == "revision" else {"transfer": SourceText("c", "A new example.")})
    proposal = EvaluationProposal(verdict="improved", findings=[{
        "kind": "target", "explanation": "A claimed change.", "citations": [cite],
    }], next_step=next_step)
    with pytest.raises(ValueError):
        validate_evaluation(proposal, EvaluationInput("a", stage, texts, {}))
