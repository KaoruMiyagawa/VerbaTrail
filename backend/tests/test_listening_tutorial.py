from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
import pytest
from sqlalchemy import func, inspect, select

from app.api.v1.listening import LESSON, CONTENT_VERSION
from app.content import listening_tutorial as content
from app.persistence.database import create_db_engine
from app.persistence.migrations_runner import get_alembic_config, upgrade_database
from app.persistence.models import Attempt, ListeningTutorial


BASE = "/api/v1/listening/sessions"


def run(http, learner="default_learner", wrong=None):
    started = http.post(BASE, json={"learner_id": learner}).raise_for_status().json()
    session = f"{BASE}/{started['session_id']}"
    questions = started["lesson"]["questions"]
    payload = {"answers": {
        question["id"]: (wrong or {}).get(question["number"], item["answer"])
        for question, item in zip(questions, LESSON["questions"], strict=True)
    }, "idempotency_key": f"listen-{started['session_id']}"}
    assert all("correct_answer" not in question for question in questions)
    return session, payload


def path(session, number):
    return f"{session}/tutorial/{CONTENT_VERSION}-q{number}"


def answer(http, uri, stage, selection, learner="default_learner"):
    return http.put(uri + "/answer", params={"learner_id": learner},
                    json={"stage": stage, "selection": selection})


@pytest.mark.parametrize("number,wrong,report,focus", [
    (1, "Room 12", "distractor", "distractor"),
    (2, "The north entrance", "paraphrase", "paraphrase"),
    (3, "10:50", "detail", "detail"),
    (5, "Before Thursday", "qualifier", "qualifier"),
    (4, "A laptop and headphones", "unsure", "qualifier"),
])
def test_formal_evidence_branches_and_history(client, migrated_engine, number, wrong, report, focus):
    session, payload = run(client, wrong={number: wrong})
    uri = path(session, number)
    assert client.post(uri + "/start").status_code == 404
    formal = client.post(session + "/submit", json=payload).raise_for_status().json()
    assert formal["score"] == 4
    assert client.get(uri).json() is None
    assert client.post(path(session, 2 if number == 1 else 1) + "/start").status_code == 404
    assert client.post(uri + "/start", params={"learner_id": "another"}).status_code == 404
    initial = client.post(uri + "/start").raise_for_status().json()
    assert initial == client.post(uri + "/start").raise_for_status().json()
    assert initial["source"]["selected_answer"] == wrong
    assert initial["source"]["correct_answer"] == formal["results"][number - 1]["question"]["correct_answer"]
    assert initial["source"]["audio_url"] == formal["lesson"]["audio_url"]
    assert initial["source"]["start_seconds"] < initial["source"]["end_seconds"]
    assert len(initial["hypotheses"]) >= 2
    assert {item["status"] for item in initial["hypotheses"]} == {"unresolved"}
    if wrong == "A laptop and headphones":
        assert "distractor" not in {h["id"] for h in initial["hypotheses"]}
    assert initial["practice"] is None and initial["transfer"] is None
    assert answer(client, uri, "practice", 0).status_code == 409
    assert answer(client, uri, "probe", "fabricated").status_code == 422

    after_probe = answer(client, uri, "probe", report).raise_for_status().json()
    assert [item["id"] for item in after_probe["hypotheses"] if item["status"] == "self_reported"] == (
        [] if report == "unsure" else [report]
    )
    practice = content.PRACTICE[focus]
    assert after_probe["practice"] == {
        "id": practice.id, "scenario": practice.scenario, "question": practice.question,
        "options": list(practice.options), "audio_url": practice.audio_url,
    }
    assert after_probe == answer(client, uri, "probe", report).raise_for_status().json()
    assert answer(client, uri, "probe", "detail" if report == "unsure" else "unsure").status_code == 409
    assert answer(client, uri, "transfer", 0).status_code == 409
    assert answer(client, uri, "practice", "1").status_code == 422
    assert answer(client, uri, "practice", True).status_code == 422
    practice_result = answer(client, uri, "practice", practice.correct_index).raise_for_status().json()
    assert practice_result["practice"]["feedback"]["transcript"] == practice.transcript
    assert practice_result["practice"]["feedback"]["is_correct"] is True
    transfer = content.TRANSFERS[focus][0]
    assert practice_result["transfer"]["id"] == transfer.id
    assert "feedback" not in practice_result["transfer"]
    assert len({initial["source"]["audio_url"], practice.audio_url, transfer.audio_url}) == 3

    transfer_choice = (transfer.correct_index + 1) % len(transfer.options)
    saved = answer(client, uri, "transfer", transfer_choice).raise_for_status().json()
    assert saved["transfer"]["feedback"]["is_correct"] is False
    assert saved["transfer"]["feedback"]["transcript"] == transfer.transcript
    assert saved["ability_status"] == "not_assessed"
    assert saved == client.get(uri).raise_for_status().json()
    assert saved == answer(client, uri, "transfer", transfer_choice).raise_for_status().json()
    assert answer(client, uri, "transfer", transfer.correct_index).status_code == 409
    assert client.get(session).raise_for_status().json() == formal
    with migrated_engine.connect() as db:
        assert db.scalar(select(func.count()).select_from(Attempt)) == 5
        assert db.scalar(select(func.count()).select_from(ListeningTutorial)) == 1


def test_exposure_and_concurrent_replay(client, migrated_engine):
    cases = []
    for _ in range(3):
        session, payload = run(client, wrong={1: "Room 12"})
        client.post(session + "/submit", json=payload).raise_for_status()
        cases.append(path(session, 1))
    # A pair of requests racing to start the same source creates one record.
    barrier = Barrier(2, timeout=10)

    def start():
        barrier.wait()
        return client.post(cases[0] + "/start").raise_for_status().json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.submit(start), pool.submit(start)
        assert a.result() == b.result()
    for uri in cases:
        client.post(uri + "/start").raise_for_status()
        answer(client, uri, "probe", "distractor").raise_for_status()
    barrier = Barrier(2, timeout=10)

    def submit_practice(uri):
        barrier.wait()
        return answer(client, uri, "practice", 1).raise_for_status().json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = (pool.submit(submit_practice, uri) for uri in cases[:2])
        first, second = a.result(), b.result()
    assert first["source_attempt_id"] != second["source_attempt_id"]
    assert {first["transfer"]["id"], second["transfer"]["id"]} == {
        item.id for item in content.TRANSFERS["distractor"]
    }
    assert first == answer(client, cases[0], "practice", 1).raise_for_status().json()
    exhausted = answer(client, cases[2], "practice", 1).raise_for_status().json()
    assert exhausted["transfer"] is None and exhausted["transfer_unavailable"]
    assert exhausted["practice"]["feedback"]["is_correct"] is True

    other, payload = run(client, learner="another", wrong={1: "Room 12"})
    client.post(other + "/submit", params={"learner_id": "another"}, json=payload).raise_for_status()
    other_uri = path(other, 1)
    client.post(other_uri + "/start", params={"learner_id": "another"}).raise_for_status()
    answer(client, other_uri, "probe", "distractor", "another").raise_for_status()
    assert answer(client, other_uri, "practice", 1, "another").json()["transfer"]["id"] == (
        content.TRANSFERS["distractor"][0].id
    )
    assert client.get(other_uri).status_code == 404


def test_migration_is_additive_and_matches_orm(test_settings, client):
    url = test_settings.database_url
    old, new = "0017_writing_evaluation", "0018_listening_tutorial"
    scripts = ScriptDirectory.from_config(get_alembic_config(url))
    assert scripts.get_revision("0019_cross_skill_reviews").down_revision == new
    assert scripts.get_revision(new).down_revision == old
    engine = create_db_engine(test_settings)
    try:
        upgrade_database(database_url=url, engine=engine, revision=old)
        session, payload = run(client, wrong={1: "Room 12"})
        historical = client.post(session + "/submit", json=payload).raise_for_status().json()
        with engine.connect() as db:
            inspector = inspect(db)
            tables = set(inspector.get_table_names())
            prior = {name: inspector.get_columns(name) for name in tables}
        upgrade_database(database_url=url, engine=engine, revision=new)
        with engine.connect() as db:
            inspector = inspect(db)
            assert MigrationContext.configure(db).get_current_revision() == new
            assert set(inspector.get_table_names()) - tables == {"listening_tutorials"}
            for name, columns in prior.items():
                assert [str(column) for column in inspector.get_columns(name)] == [str(column) for column in columns]
            assert [column["name"] for column in inspector.get_columns("listening_tutorials")] == list(
                ListeningTutorial.__table__.columns.keys()
            )
            foreign_key, = inspector.get_foreign_keys("listening_tutorials")
            assert foreign_key["referred_table"] == "attempts" and foreign_key["options"]["ondelete"] == "RESTRICT"
            assert db.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
            assert not db.exec_driver_sql("PRAGMA foreign_key_check").all()
        assert client.get(session).raise_for_status().json() == historical
        assert client.post(path(session, 1) + "/start").is_success
    finally:
        engine.dispose()


def test_original_audio_catalogue():
    root = Path(__file__).resolve().parents[2] / "frontend" / "public"
    assert len(content.ITEMS) == 12
    assert len({item.scenario for item in content.ITEMS.values()}) == len(content.ITEMS)
    assert len({item.transcript for item in content.ITEMS.values()}) == len(content.ITEMS)
    assert len({(root / item.audio_url.lstrip("/")).read_bytes() for item in content.ITEMS.values()}) == len(content.ITEMS)
    for item in content.ITEMS.values():
        assert 0 <= item.correct_index < len(set(item.options)) == 3
        assert len((root / item.audio_url.lstrip("/")).read_bytes()) > 10_000
