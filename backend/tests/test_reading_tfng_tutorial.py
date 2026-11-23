"""Source-linked TFNG teaching uses immutable events and no model."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import func, select

from app.content.reading_practice import reading_articles
from app.content.reading_tfng_tutorial import FOLLOWUP, PRACTICE, TRANSFERS
from app.model_provider.fake import FakeModelProvider
from app.persistence.models import KnowledgeState, ModelCall, ReviewItem
from tests.test_reading_article_practice import BASE, choose_exam, publish


def submitted_article(client, article_id, learner="default_learner"):
    source = reading_articles()[article_id]
    wrong = next(item for item in source.items if item.answer == "not_given")
    answers = {item.id: item.answer for item in source.items} | {wrong.id: "false"}
    path = f"{BASE}/{article_id}"
    response = client.post(f"{path}/submit", params={"learner_id": learner}, json={"answers": answers})
    assert response.status_code == 200, response.text
    return path, f"{path}/tutorials/{wrong.id}", response.json()


def answer(client, path, current, choice, *, status=200):
    question = current["question"]
    response = client.post(f"{path}/answer", json={
        "question_id": question["id"], "turn": question["turn"], "answer": choice,
    })
    assert response.status_code == status, response.text
    return response.json()


@pytest.fixture
def seeded_tutorial(client, session_factory, monkeypatch):
    publish(session_factory)
    choose_exam(client, "default_learner", "academic")

    def forbidden(*args, **kwargs):
        raise AssertionError("This tutorial must use versioned options, without model calls.")

    monkeypatch.setattr(FakeModelProvider, "generate_structured", forbidden)
    return client


def test_genuine_boundary_tutorial_preserves_article_and_replays(seeded_tutorial, session_factory):
    client = seeded_tutorial
    article_path, path, original = submitted_article(client, "urban-green-spaces-v1")
    original_wrong = next(row for row in original["result"]["items"] if not row["is_correct"])
    assert client.get(path).json() is None
    with ThreadPoolExecutor(max_workers=2) as pool:
        one, two = [pool.submit(client.post, path) for _ in range(2)]
        first, second = one.result(), two.result()
    assert first.status_code == second.status_code == 200
    current = first.json()
    assert second.json() == current
    assert current["source_attempt_id"] == original_wrong["attempt_id"]
    assert current["mode"] == "rules" and {h["status"] for h in current["hypotheses"]} == {"candidate"}
    assert current["answers"] == [] and "correct_option" not in current["question"]
    case_uri = f"/api/v1/diagnoses/{current['case_id']}"
    assert client.get(case_uri).json()["execution_mode"] == "rules"
    assert client.post(case_uri + "/step").status_code == 400
    answer(client, path, current, "text", status=422)

    practice = answer(client, path, current, "boundary")
    assert {h["status"] for h in practice["hypotheses"]} == {"supported", "insufficient_evidence"}
    assert practice["question"]["id"] == "greenhouse-boundary"
    assert practice["answers"][0]["answer"] == "boundary"
    assert answer(client, path, current, "boundary") == practice
    answer(client, path, current, "inference", status=409)
    correction = answer(client, path, practice, "false")
    assert correction["question"]["id"] == practice["question"]["id"]
    assert correction["question"]["turn"] == 3
    transfer = answer(client, path, correction, "not_given")
    assert transfer["question"]["phase"] == "transfer"
    assert transfer["question"]["material"] not in {p["text"] for p in original["article"]["paragraphs"]}
    assert transfer["question"]["material"] != practice["question"]["material"]
    assert "quote" not in transfer["question"]
    assert client.get(path).json() == transfer

    final = answer(client, path, transfer, "false")
    assert final["state"] == "transfer_complete" and final["question"] is None
    assert final["answers"][-1]["is_correct"]
    assert client.get(path).json() == final
    assert client.get(article_path).json() == original
    with session_factory() as db:
        assert all(db.scalar(select(func.count()).select_from(model)) == 0
                   for model in (KnowledgeState, ModelCall, ReviewItem))


def test_distinct_followup_paths_and_transfer_exposure(seeded_tutorial):
    client = seeded_tutorial
    _, first, _ = submitted_article(client, "urban-green-spaces-v1")
    _, second, _ = submitted_article(client, "the-science-of-memory-v1")
    practice = answer(client, first, client.post(first).json(), "inference")
    assert practice["question"]["id"] == "theatre-inference"
    assigned = answer(client, first, practice, "false")
    exploration = answer(client, second, client.post(second).json(), "unsure")
    assert all(h["status"] == "insufficient_evidence" for h in exploration["hypotheses"])
    assert exploration["question"]["id"] == "tool-shed-review"
    other = answer(client, second, exploration, "true")
    assert other["question"]["material"] != assigned["question"]["material"]
    assert answer(client, first, assigned, "true")["answers"][-1]["is_correct"] is False

    choose_exam(client, "other-reader", "academic")
    assert client.post(first, params={"learner_id": "other-reader"}).status_code == 404
    assert client.post(f"{BASE}/urban-green-spaces-v1/tutorials/urban-green-spaces-v1-q1").status_code == 409


def test_micro_material_keys_quotes_and_independence():
    questions = (FOLLOWUP, *PRACTICE.values(), *TRANSFERS)
    assert len({question.id for question in questions}) == len(questions)
    assert len({question.material.casefold().strip() for question in questions}) == len(questions)
    assert all(question.quote in question.material and question.answer in dict(question.options) for question in questions)
