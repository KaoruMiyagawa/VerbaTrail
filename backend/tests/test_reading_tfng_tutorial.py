"""Source-linked TFNG teaching uses immutable events and no model."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import func, select

from app.application import reading_tfng_tutorial as service
from app.content.reading_practice import reading_articles
from app.content.reading_tfng_tutorial import FOLLOWUP, PRACTICE, TRANSFERS, VERSION
from app.content import reading_tfng_tutorial_v2 as expanded
from app.model_provider.fake import FakeModelProvider
from app.persistence.models import KnowledgeState, ModelCall, ReviewItem
from tests.test_reading_article_practice import BASE, choose_exam, publish


CASES = (
    ("urban-green-spaces-v1", "false", "true"),
    ("the-science-of-memory-v1", "not_given", "true"),
    ("ocean-exploration-v2", "true", "false"),
    ("hidden-lives-of-forests-v1", "not_given", "false"),
    ("ancient-cities-water-v1", "true", "not_given"),
    ("renewable-energy-storage-v1", "false", "not_given"),
)


def submitted_article(client, article_id, learner="default_learner", *, selected="false", correct="not_given"):
    source = reading_articles()[article_id]
    wrong = next(item for section in source.sections if section.type == "tfng"
                 for item in section.items if item.answer == correct)
    answers = {item.id: item.answer for item in source.items} | {wrong.id: selected}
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


def test_legacy_tutorial_preserves_article_and_replays(seeded_tutorial, session_factory, monkeypatch):
    client = seeded_tutorial
    article_path, path, original = submitted_article(client, "urban-green-spaces-v1")
    original_wrong = next(row for row in original["result"]["items"] if not row["is_correct"])
    assert client.get(path).json() is None
    with monkeypatch.context() as legacy:
        legacy.setattr(service, "CURRENT_VERSION", VERSION)
        with ThreadPoolExecutor(max_workers=2) as pool:
            one, two = [pool.submit(client.post, path) for _ in range(2)]
            first, second = one.result(), two.result()
    assert first.status_code == second.status_code == 200
    current = first.json()
    assert current["version"] == VERSION and current["question"]["id"] == FOLLOWUP.id
    assert client.post(path).json() == current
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


def test_legacy_followup_paths_and_transfer_exposure(seeded_tutorial, monkeypatch):
    client = seeded_tutorial
    _, first, _ = submitted_article(client, "urban-green-spaces-v1")
    _, second, _ = submitted_article(client, "the-science-of-memory-v1")
    with monkeypatch.context() as legacy:
        legacy.setattr(service, "CURRENT_VERSION", VERSION)
        first_case, second_case = (client.post(path).raise_for_status().json() for path in (first, second))
    practice = answer(client, first, first_case, "inference")
    assert practice["question"]["id"] == "theatre-inference"
    assigned = answer(client, first, practice, "false")
    exploration = answer(client, second, second_case, "unsure")
    assert all(h["status"] == "insufficient_evidence" for h in exploration["hypotheses"])
    assert exploration["question"]["id"] == "tool-shed-review"
    other = answer(client, second, exploration, "true")
    assert other["question"]["material"] != assigned["question"]["material"]
    assert answer(client, first, assigned, "true")["answers"][-1]["is_correct"] is False

    choose_exam(client, "other-reader", "academic")
    assert client.post(first, params={"learner_id": "other-reader"}).status_code == 404
    assert client.post(f"{BASE}/urban-green-spaces-v1/tutorials/urban-green-spaces-v1-q1").status_code == 409


def test_micro_material_keys_quotes_and_independence():
    questions = (FOLLOWUP, *PRACTICE.values(), *TRANSFERS,
                 *(item.probe for item in expanded.SCENARIOS.values()), *expanded.PRACTICE.values(),
                 *(question for _, question in expanded.TRANSFER_CATALOG))
    assert len({question.id for question in questions}) == len(questions)
    assert len({question.material.casefold().strip() for question in questions}) == len(questions)
    assert all(question.quote in question.material and question.answer in dict(question.options) for question in questions)
    assert len({item.probe.answer for item in expanded.SCENARIOS.values()}) >= 3
    assert {(selected, correct) for _, selected, correct in CASES} == expanded.SCENARIOS.keys()


@pytest.mark.parametrize("article_id,selected,correct", CASES)
@pytest.mark.parametrize("branch_index", [0, 1])
def test_each_error_routes_both_competing_reasons_to_distinct_training(
    seeded_tutorial, session_factory, article_id, selected, correct, branch_index,
):
    client = seeded_tutorial
    article_path, path, original = submitted_article(client, article_id, selected=selected, correct=correct)
    current = client.post(path).raise_for_status().json()
    scenario = expanded.SCENARIOS[selected, correct]
    assert current["version"] == expanded.VERSION and current["question"] == scenario.probe.public(1, expanded.VERSION)
    assert {item["description"] for item in current["hypotheses"]} == {branch.hypothesis for branch in scenario.branches.values()}
    wrong = next(item for item in original["result"]["items"] if not item["is_correct"])
    assert current["source_attempt_id"] == wrong["attempt_id"]
    assert all(item["evidence"][0]["relation"] == "neutral" for item in current["hypotheses"])
    assert client.post(path).raise_for_status().json() == current

    choice, branch = tuple(scenario.branches.items())[branch_index]
    practice = answer(client, path, current, choice)
    question = expanded.PRACTICE[branch.code]
    assert practice["question"] == question.public(2, expanded.VERSION)
    assert [item["description"] for item in practice["hypotheses"] if item["status"] == "supported"] == [branch.hypothesis]
    assert client.get(path).json() == practice
    transfer = answer(client, path, practice, question.answer)
    transfer_question = next(q for skills, q in expanded.TRANSFER_CATALOG
                             if branch.code in skills and q.id == transfer["question"]["id"])
    assert transfer["question"] == transfer_question.public(3, expanded.VERSION)
    assert transfer_question.material != question.material and transfer_question.material != scenario.probe.material
    assert transfer_question.material not in {row["text"] for row in original["article"]["paragraphs"]}
    assert set(transfer["question"]) == {"id", "phase", "version", "turn", "material", "prompt", "options"}
    final = answer(client, path, transfer, transfer_question.answer)
    assert final["state"] == "transfer_complete" and final["answers"][-1]["is_correct"]
    assert "不能证明长期掌握" in final["uncertainty"]
    assert client.get(path).json() == final and client.get(article_path).json() == original
    with session_factory() as db:
        assert all(db.scalar(select(func.count()).select_from(model)) == 0
                   for model in (KnowledgeState, ModelCall, ReviewItem))


def test_expanded_unsure_retains_uncertainty(seeded_tutorial):
    client = seeded_tutorial
    article, selected, correct = CASES[0]
    _, path, _ = submitted_article(client, article, selected=selected, correct=correct)
    current = client.post(path).raise_for_status().json()
    scenario = expanded.SCENARIOS[selected, correct]
    unsure = next(key for key, _ in scenario.probe.options if key not in scenario.branches and key != scenario.probe.answer)
    next_view = answer(client, path, current, unsure)
    assert all(h["status"] == "insufficient_evidence" for h in next_view["hypotheses"])
    assert next_view["question"]["id"] == expanded.PRACTICE[None].id


def test_targeted_transfer_stops_when_its_fresh_material_is_exhausted(seeded_tutorial):
    client = seeded_tutorial
    scenario = expanded.SCENARIOS["false", "true"]
    choice, branch = next(iter(scenario.branches.items()))
    eligible = {question.material for skills, question in expanded.TRANSFER_CATALOG if branch.code in skills}
    seen = set()
    for article_id, _, _ in CASES:
        _, path, _ = submitted_article(client, article_id, selected="false", correct="true")
        current = client.post(path).raise_for_status().json()
        practice = answer(client, path, current, choice)
        transfer = answer(client, path, practice, expanded.PRACTICE[branch.code].answer)
        if seen == eligible:
            assert transfer["state"] == "transfer_unavailable" and transfer["question"] is None
            assert client.get(path).json() == transfer
        else:
            material = transfer["question"]["material"]
            assert material in eligible - seen
            seen.add(material)
    assert seen == eligible
