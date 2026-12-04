from datetime import datetime, timedelta, timezone

from sqlalchemy import update

from app.persistence.models import AssessmentWritingSubmission, Attempt, SkillReview
from scripts.writing_d4_harness import WritingRun
from tests.test_cross_skill_review import call, scheduled  # noqa: F401
from tests.test_listening_tutorial import run


def test_check_in_days_include_saved_activity_across_skills_with_local_deduplication(client, session_factory):
    route = "/api/v1/profile/check-in-days"
    params = {"learner_id": "default_learner", "utc_offset_minutes": 480}
    session, answers = run(client, wrong={3: "10:50"})
    assert client.get(route, params=params).raise_for_status().json() == []

    client.post(session + "/submit", json=answers).raise_for_status()
    writing = WritingRun.create(client, "default_learner")
    writing.submit_essay("I would use the empty land for a shared garden.")
    with session_factory.begin() as db:
        db.execute(update(Attempt).values(submitted_at=datetime(2026, 12, 2, 16, tzinfo=timezone.utc)))
        db.execute(update(AssessmentWritingSubmission).values(
            submitted_at=datetime(2026, 12, 3, 16, tzinfo=timezone.utc)))
    assert client.get(route, params=params).raise_for_status().json() == ["2026-12-03", "2026-12-04"]
    assert client.get(route, params=params | {"learner_id": "another"}).raise_for_status().json() == []


def test_check_in_counts_a_saved_review_even_when_the_answer_is_wrong(scheduled):
    client, factory, clock, items, _ = scheduled
    clock[0] += timedelta(days=2)
    review_id = items["listening"]["id"]
    route = "/api/v1/profile/check-in-days"
    before = client.get(route).raise_for_status().json()
    call(client, f"{review_id}/start", "post")
    assert client.get(route).raise_for_status().json() == before

    with factory() as db:
        material = db.get(SkillReview, review_id).material
    wrong = next(option for option in material["options"] if option != material["answer"])
    assert call(client, f"{review_id}/answer", "post", json={"answer": wrong})["review_state"] == "failed"
    assert client.get(route).raise_for_status().json() == sorted([*before, clock[0].date().isoformat()])
