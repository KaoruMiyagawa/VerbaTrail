from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from threading import Barrier

import pytest
from sqlalchemy import func, select

from app.api.v1.listening import CATALOGUE, LEGACY_LESSON, LESSONS_BY_VERSION, question_items
from app.application.listening_scoring import check_answer
from app.content import listening_tutorial
from app.content.listening_l2 import L2_TRANSFERS, L2_TRANSFER_ITEMS, MATERIALS, RULE_VERSION
from app.content.listening_l2_audio import AUDIO_METADATA
from app.persistence.models import Attempt, ListeningTutorial


BASE = "/api/v1/listening"
NEW_LESSONS = [CATALOGUE[material["id"]] for material in MATERIALS]
WRONG = (
    ("saturday-repair-market", 1, "At the train station", "distractor"),
    ("saturday-repair-market", 4, "entrance", "qualifier"),
    ("cycle-service-booking", 1, " FRIDAY ", "qualifier"),
    ("campus-rain-garden", 3, "Label storage trays", "paraphrase"),
    ("harbour-community-centre", 1, "A class timetable", "detail"),
    ("urban-night-temperatures", 2, ["Free movement of air", "A position beside an outdoor fan"], "distractor"),
)


@pytest.fixture
def http(client, migrated_engine):
    return client


def start(http, lesson):
    data = http.post(BASE + "/sessions", json={
        "lesson_id": lesson["id"], "content_version": lesson["content_version"],
    }).raise_for_status().json()
    assert data["status"] == "active" and data["answers"] == {}
    assert all(not {"correct_answer", "explanation", "start_seconds"} & set(q) for q in data["lesson"]["questions"])
    answers = {qid: item["answer"] for qid, _, item in question_items(lesson)}
    return data, BASE + "/sessions/" + data["session_id"], {
        "answers": answers, "idempotency_key": "listen-" + data["session_id"],
    }


def cards(http, learner="default_learner"):
    return {c["id"]: c for c in http.get(BASE + "/lessons", params={"learner_id": learner}).raise_for_status().json()}


@pytest.mark.parametrize("lesson", NEW_LESSONS, ids=lambda lesson: lesson["id"])
def test_catalogue_formal_scoring_and_history(http, lesson):
    before = cards(http)
    assert set(before) == set(CATALOGUE)
    assert len({card["category"] for card in before.values()}) == 5
    card = before[lesson["id"]]
    total = len(lesson["questions"])
    assert card["question_count"] == total
    assert card["question_types"] == list(dict.fromkeys(q["kind"] for q in lesson["questions"]))
    assert card["active_session_id"] is card["latest_score"] is None
    data, uri, payload = start(http, lesson)
    assert cards(http)[lesson["id"]]["active_session_id"] == data["session_id"]
    assert cards(http, "another")[lesson["id"]]["active_session_id"] is None
    assert all(cards(http)[other]["active_session_id"] is None for other in before if other != lesson["id"])
    assert http.get(uri, params={"learner_id": "another"}).status_code == 404

    for qid, _, item in question_items(lesson):
        if item["kind"] == "multi_select":
            payload["answers"][qid] = list(reversed(item["answer"]))
        elif item.get("variants"):
            payload["answers"][qid] = "  " + item["variants"][0].upper().replace(" ", "   ") + "  "
    formal = http.post(uri + "/submit", json=payload).raise_for_status().json()
    assert formal["score"] == total and formal["status"] == "completed"
    assert formal["lesson"]["evaluation_rule_version"] == RULE_VERSION
    assert all(row["is_correct"] and not row["tutorial_available"] for row in formal["results"])
    assert http.get(uri).raise_for_status().json() == formal
    assert http.post(uri + "/submit", json=payload).raise_for_status().json() == formal
    card = cards(http)[lesson["id"]]
    assert card["latest_score"] == total and card["completed_count"] == 1
    assert card["active_session_id"] is None and card["latest_completed_session_id"] == data["session_id"]
    record, = http.get(BASE + "/history").raise_for_status().json()
    assert (record["lesson_id"], record["content_version"], record["score"], record["question_count"]) == (
        lesson["id"], lesson["content_version"], total, total,
    )
    shared = http.get(f"/api/v1/sessions/{data['session_id']}/attempts").raise_for_status().json()
    assert len(shared) == total and all(item["is_correct"] for item in shared)
    for item in shared:
        answer = formal["answers"][item["question_id"]]
        assert item["submitted_answer"] == (" / ".join(answer) if isinstance(answer, list) else answer)
    detail = http.get(f"/api/v1/attempts/{shared[0]['id']}").raise_for_status().json()
    assert detail["evaluation_source"] == "rule_check" and detail["group_evaluation"] is None


@pytest.mark.parametrize("lesson_id,number,wrong,focus", WRONG)
def test_wrong_item_routes_to_its_evidence_and_new_transfer(http, migrated_engine, lesson_id, number, wrong, focus):
    lesson = CATALOGUE[lesson_id]
    _, uri, payload = start(http, lesson)
    question_id, _, item = list(question_items(lesson))[number - 1]
    tutorial = f"{uri}/tutorial/{question_id}"
    payload["answers"][question_id] = wrong
    assert http.post(tutorial + "/start").status_code == 404
    formal = http.post(uri + "/submit", json=payload).raise_for_status().json()
    assert formal["score"] == len(lesson["questions"]) - 1
    assert formal["results"][number - 1]["tutorial_available"]
    state = http.post(tutorial + "/start").raise_for_status().json()
    assert state["hypotheses"][0]["id"] == focus
    assert state["source"]["audio_url"] == lesson["audio_url"]
    assert (state["source"]["start_seconds"], state["source"]["end_seconds"]) == (item["start"], item["end"])
    stage = tutorial + "/answer"
    practice = listening_tutorial.PRACTICE[focus]
    assert http.put(stage, json={"stage": "probe", "selection": focus}).raise_for_status().json()["practice"]["id"] == practice.id
    assigned = http.put(stage, json={"stage": "practice", "selection": practice.correct_index}).raise_for_status().json()
    transfer = L2_TRANSFERS[focus][0]
    assert assigned["transfer"]["id"] == transfer.id and "feedback" not in assigned["transfer"]
    assert len({lesson["audio_url"], practice.audio_url, transfer.audio_url}) == 3
    saved = http.put(stage, json={"stage": "transfer", "selection": transfer.correct_index}).raise_for_status().json()
    assert saved["transfer"]["feedback"]["is_correct"]
    assert http.get(tutorial).raise_for_status().json() == saved
    assert http.get(uri).raise_for_status().json() == formal
    with migrated_engine.connect() as db:
        assert db.scalar(select(func.count()).select_from(Attempt)) == len(lesson["questions"])
        assert db.scalar(select(func.count()).select_from(ListeningTutorial)) == 1


def test_fill_limits_supported_variants_and_unsupported_evidence(http):
    lesson = CATALOGUE["cycle-service-booking"]
    _, uri, payload = start(http, lesson)
    qids = [qid for qid, _, _ in question_items(lesson)]
    payload["answers"].update(dict(zip(qids, ["Saturday morning", " ０９ ： ３０ A.M. ", "side gat"])))
    scored = http.post(uri + "/submit", json=payload).raise_for_status().json()
    first, second, third = scored["results"][:3]
    assert second["is_correct"]
    dropoff = lesson["questions"][1]
    assert check_answer(dropoff, "09.30A.M.")[1] == "correct"
    assert check_answer(dropoff, "09:30pm")[1] == "incorrect"
    assert first["outcome"] == first["tutorial_unavailable_reason"] == "word_limit"
    assert third["outcome"] == "incorrect" and third["tutorial_unavailable_reason"] == "unresolved_fill"
    for qid, row in ((qids[0], first), (qids[2], third)):
        assert not row["tutorial_available"]
        assert http.post(f"{uri}/tutorial/{qid}/start").status_code == 409
    sketch = CATALOGUE["campus-rain-garden"]["questions"][-1]
    assert check_answer(sketch, " SKETCH‑MAP ")[1] == "correct"
    cafe = CATALOGUE["harbour-community-centre"]["questions"][-1]
    assert check_answer(cafe, " CAFE\u0301 ")[1] == "correct"
    assert check_answer(cafe, "cafe.")[1] == "correct"


def test_invalid_multi_select_never_creates_partial_attempts(http, migrated_engine):
    lesson = CATALOGUE["saturday-repair-market"]
    _, uri, payload = start(http, lesson)
    qid, _, item = list(question_items(lesson))[1]
    for invalid in (item["answer"][0], [], [item["answer"][0]], [item["answer"][0]] * 2,
                    ["invented", item["answer"][0]], [*item["answer"], item["options"][-1]]):
        payload["answers"][qid] = invalid
        assert http.post(uri + "/submit", json=payload).status_code == 422
    del payload["answers"][qid]
    assert http.post(uri + "/submit", json=payload).status_code == 422
    assert http.get(uri).raise_for_status().json()["status"] == "active"
    with migrated_engine.connect() as db:
        assert db.scalar(select(func.count()).select_from(Attempt)) == 0


def test_concurrent_formal_replay_writes_one_result(http, migrated_engine):
    lesson = CATALOGUE["saturday-repair-market"]
    _, uri, payload = start(http, lesson)
    barrier = Barrier(2, timeout=10)

    def submit():
        barrier.wait()
        return http.post(uri + "/submit", json=payload).raise_for_status().json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.submit(submit), pool.submit(submit)
        assert a.result() == b.result()
    with migrated_engine.connect() as db:
        assert db.scalar(select(func.count()).select_from(Attempt)) == len(lesson["questions"])


def test_concurrent_opens_resume_one_active_material_version(http):
    lesson = CATALOGUE["saturday-repair-market"]
    barrier = Barrier(2, timeout=10)

    def open_material():
        barrier.wait()
        return start(http, lesson)[0]

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.submit(open_material), pool.submit(open_material)
        assert a.result() == b.result()
    history = http.get(BASE + "/history").raise_for_status().json()
    assert len(history) == 1 and history[0]["session_id"] == a.result()["session_id"]


def test_new_content_version_has_separate_progress_and_old_results_still_open(http, monkeypatch):
    lesson = CATALOGUE["saturday-repair-market"]
    _, old_uri, payload = start(http, lesson)
    old_formal = http.post(old_uri + "/submit", json=payload).raise_for_status().json()
    _, active_old_uri, _ = start(http, lesson)
    updated = lesson | {
        "content_version": lesson["content_version"].removesuffix("v1") + "v2",
        "questions": lesson["questions"][:-1],
    }
    monkeypatch.setitem(CATALOGUE, lesson["id"], updated)
    monkeypatch.setitem(LESSONS_BY_VERSION, (updated["topic_id"], updated["content_version"]), updated)
    assert cards(http)[lesson["id"]]["latest_score"] is None
    assert cards(http)[lesson["id"]]["active_session_id"] is None
    assert http.post(BASE + "/sessions", json={"lesson_id": lesson["id"], "content_version": lesson["content_version"]}).status_code == 409
    new_data, new_uri, new_payload = start(http, updated)
    new_formal = http.post(new_uri + "/submit", json=new_payload).raise_for_status().json()
    assert new_formal["score"] == 3 and old_formal["score"] == 4
    assert http.get(old_uri).raise_for_status().json() == old_formal
    assert http.get(active_old_uri).raise_for_status().json()["lesson"]["content_version"] == lesson["content_version"]
    assert cards(http)[lesson["id"]]["latest_completed_session_id"] == new_data["session_id"]
    assert {row["content_version"] for row in http.get(BASE + "/history").raise_for_status().json()} == {
        lesson["content_version"], updated["content_version"],
    }
    assert http.post(BASE + "/sessions", json={}).raise_for_status().json()["lesson"]["id"] == LEGACY_LESSON["id"]


def test_versioned_recordings_match_manifest_and_evidence():
    recordings = Path(__file__).resolve().parents[2] / "frontend" / "public"
    urls = {lesson["id"]: lesson["audio_url"] for lesson in NEW_LESSONS}
    urls.update({item.id: item.audio_url for item in L2_TRANSFER_ITEMS.values()})
    assert set(urls) == set(AUDIO_METADATA)
    for asset_id, url in urls.items():
        recording = AUDIO_METADATA[asset_id]
        assert sha256((recordings / url.lstrip("/")).read_bytes()).hexdigest() == recording["sha256"]
        assert all(0 <= start < end < recording["duration"] for start, end in recording["turns"])
    for lesson in NEW_LESSONS:
        recording = AUDIO_METADATA[lesson["id"]]
        for item in lesson["questions"]:
            first, last = item["turns"]
            assert item["start"] == recording["turns"][first][0]
            assert item["end"] == recording["turns"][last][1]
