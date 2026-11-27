"""Versioned listening materials, formal scoring and shared practice history."""

from datetime import datetime, timezone
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.v1.dependencies import get_db
from app.application.listening_scoring import Answer, check_answer, display_answer, teaching_route
from app.content import listening_l2
from app.content.listening_l2_audio import AUDIO_METADATA
from app.persistence.models import Attempt, KnowledgeTopic, LearningSession, Question

router = APIRouter(prefix="/listening", tags=["listening"])
CONTENT_VERSION = "listening-study-group-v1"
RULE_VERSION = "listening-exact-choice-v1"
TOPIC_ID = "ielts-listening-study-group"
AUDIO_URL = "/audio/listening/study-group.wav"
LESSON: dict[str, Any] = {
    "id": "study-group-workshop", "title": "A study skills workshop", "scenario": "A student support officer calls to confirm workshop arrangements.",
    "category": "phone_booking", "duration_seconds": 64, "audio_url": AUDIO_URL, "content_version": CONTENT_VERSION,
    "evaluation_rule_version": RULE_VERSION, "evaluation_source": "rule_check",
    "audio_source": "Original script authored for VerbaTrail and synthesized offline with Piper 1.8.0 using the en_US-joe-medium voice at rhasspy/piper-voices commit 2f358b6a560e3a913ebf509b2f3344f20b367f94.",
    "rights": "Original VerbaTrail text; voice card and upstream voice-chain use list identify CC0 training data (rdh base and joe recordings). Voice model is not bundled. No IELTS source audio or material used.",
    "questions": [
        {"prompt": "Which room will the workshop use?", "options": ["Room 12", "Room 24", "Room 42"], "answer": "Room 24", "explanation": "The caller says the original room 12 is unavailable and confirms room 24.", "start": 9.24, "end": 17.39},
        {"prompt": "Which entrance should students use?", "options": ["The north entrance", "The west door", "The main reception"], "answer": "The west door", "explanation": "The west door is identified by the bicycle racks.", "start": 17.51, "end": 21.73},
        {"prompt": "What time does the workshop begin?", "options": ["10:15", "10:50", "11:15"], "answer": "10:15", "explanation": "The start time is spoken as ten fifteen.", "start": 21.85, "end": 26.55},
        {"prompt": "What should students bring?", "options": ["A student card and a notebook", "A printed reading pack", "A laptop and headphones"], "answer": "A student card and a notebook", "explanation": "The caller asks students to bring their student card and a notebook; the pack is provided there.", "start": 26.67, "end": 29.14},
        {"prompt": "By when should a student email if they cannot attend?", "options": ["Before Tuesday afternoon", "By Wednesday morning", "Before Thursday"], "answer": "Before Tuesday afternoon", "explanation": "Email before Tuesday afternoon so the place can be offered to someone on the waiting list.", "start": 34.30, "end": 41.69},
    ],
}

L2_AUDIO_SOURCE = f"Original VerbaTrail scripts, synthesized offline with Piper 1.8.0 (voice revision {listening_l2.VOICE_REVISION})."
L2_RIGHTS = "Original VerbaTrail scripts. Piper voice-source credits: Joe and rdh (CC0), LJ Speech (public domain), Hi-Fi TTS reader 92 (CC BY 4.0)."
ASSESSMENT_NOTE = "本次练习结果，仅代表这次原创听力任务表现；不构成 IELTS Band 分数或长期能力评估。"
LEARNER = Query(default="default_learner", min_length=1, max_length=64)


def _l2_lesson(material: dict) -> dict:
    recording = AUDIO_METADATA[material["id"]]
    questions = []
    for item in material["questions"]:
        first, last = item["turns"]
        questions.append(item | {"start": recording["turns"][first][0], "end": recording["turns"][last][1]})
    return {
        **{key: material[key] for key in ("id", "category", "title", "scenario")},
        "topic_id": f"ielts-listening-{material['id']}",
        "audio_url": f"/audio/listening/{listening_l2.AUDIO_VERSION}/{material['id']}.mp3",
        "content_version": f"listening-{material['id']}-v1", "audio_version": listening_l2.AUDIO_VERSION,
        "evaluation_rule_version": listening_l2.RULE_VERSION, "evaluation_source": "rule_check",
        "duration_seconds": round(recording["duration"]), "questions": questions,
        "audio_source": L2_AUDIO_SOURCE, "rights": L2_RIGHTS,
    }


LEGACY_LESSON = LESSON | {"topic_id": TOPIC_ID, "audio_version": CONTENT_VERSION}
# Keep all published versions addressable by their original topic/version pair.
LESSONS = (LEGACY_LESSON, *map(_l2_lesson, listening_l2.MATERIALS))
LESSONS_BY_VERSION = {(lesson["topic_id"], lesson["content_version"]): lesson for lesson in LESSONS}
CATALOGUE = {lesson["id"]: lesson for lesson in LESSONS}


class StartRequest(BaseModel):
    learner_id: str = Field(default="default_learner", min_length=1, max_length=64)
    lesson_id: str | None = Field(default=None, min_length=1, max_length=64)
    content_version: str | None = Field(default=None, max_length=64)


AnswerText = Annotated[str, Field(strict=True, max_length=240)]


class SubmitRequest(BaseModel):
    answers: dict[str, AnswerText | list[AnswerText]]
    idempotency_key: str = Field(min_length=8, max_length=100)


def question_items(lesson: dict):
    for number, item in enumerate(lesson["questions"], 1):
        yield f"{lesson['content_version']}-q{number}", number, item


def _public_question(question_id: str, number: int, item: dict, reveal: bool = False) -> dict:
    result = {
        "id": question_id, "number": number, "prompt": item["prompt"],
        "options": item["options"], "kind": item.get("kind", "single_choice"),
    }
    for key in ("select_count", "max_words", "table_row"):
        if item.get(key) is not None:
            result[key] = item[key]
    if reveal:
        result.update(correct_answer=item["answer"], explanation=item["explanation"],
                      start_seconds=item["start"], end_seconds=item["end"])
    return result


def _public_lesson(lesson: dict, reveal: bool = False) -> dict:
    return {key: value for key, value in lesson.items() if key not in ("topic_id", "questions")} | {
        "questions": [_public_question(qid, number, item, reveal) for qid, number, item in question_items(lesson)],
    }


def _attempts(db: Session, session_id: str) -> dict[str, Attempt]:
    rows = db.scalars(select(Attempt).where(Attempt.session_id == session_id, Attempt.attempt_role == "initial"))
    return {row.question_id: row for row in rows}


def submitted_answer(attempt: Attempt) -> Answer:
    if attempt.structured_answer_json is not None:
        return attempt.structured_answer_json["selected"]
    return attempt.submitted_answer


def _view(session: LearningSession, lesson: dict, attempts: dict[str, Attempt]) -> dict:
    completed = set(attempts) == {qid for qid, _, _ in question_items(lesson)}
    result = {
        "session_id": session.id, "status": "completed" if completed else session.status,
        "lesson": _public_lesson(lesson, completed),
        "answers": {qid: submitted_answer(attempt) for qid, attempt in attempts.items()},
    }
    if completed:
        results = []
        for qid, number, item in question_items(lesson):
            attempt = attempts[qid]
            answer = submitted_answer(attempt)
            outcome = attempt.item_evaluation_json["outcome"]
            unavailable = None
            if not attempt.is_correct and lesson["content_version"] != CONTENT_VERSION:
                _, unavailable = teaching_route(item, answer, outcome)
            results.append({
                "question": _public_question(qid, number, item, True), "submitted_answer": answer,
                "is_correct": bool(attempt.is_correct), "outcome": outcome,
                "tutorial_available": not attempt.is_correct and unavailable is None,
                "tutorial_unavailable_reason": unavailable,
            })
        result.update(score=sum(item["is_correct"] for item in results), results=results,
                      assessment_note=ASSESSMENT_NOTE)
    return result


def _as_utc(value: datetime) -> str:
    # SQLite returns the stored UTC timestamps without their timezone.
    return (value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)).isoformat()


def _history(db: Session, learner_id: str) -> list[dict]:
    rows = db.execute(
        select(LearningSession, func.count(Attempt.id), func.count(Attempt.id).filter(Attempt.is_correct.is_(True)))
        .outerjoin(Attempt, and_(Attempt.session_id == LearningSession.id, Attempt.attempt_role == "initial"))
        .where(LearningSession.learner_id == learner_id,
               LearningSession.topic_id.in_({topic for topic, _ in LESSONS_BY_VERSION}))
        .group_by(LearningSession.id)
        .order_by(LearningSession.started_at.desc(), LearningSession.id.desc())
    )
    history = []
    for session, count, score in rows:
        lesson = LESSONS_BY_VERSION.get((session.topic_id, session.exam_spec_version))
        if lesson is None:
            continue
        total = len(lesson["questions"])
        completed = count == total
        history.append({
            "session_id": session.id, "lesson_id": lesson["id"], "title": lesson["title"],
            "content_version": lesson["content_version"], "question_count": total,
            "started_at": _as_utc(session.started_at),
            "completed_at": _as_utc(session.completed_at) if session.completed_at else None,
            "status": "completed" if completed else session.status, "score": score if completed else None,
        })
    return history


@router.get("/lesson")
def get_lesson() -> dict:
    return _public_lesson(LEGACY_LESSON)


@router.get("/lessons")
def list_lessons(learner_id: str = LEARNER, db: Session = Depends(get_db)) -> list[dict]:
    records = _history(db, learner_id)
    cards = []
    for lesson in CATALOGUE.values():
        relevant = [s for s in records if (s["lesson_id"], s["content_version"]) ==
                    (lesson["id"], lesson["content_version"])]
        active = next((s for s in relevant if s["status"] == "active"), None)
        completed = [s for s in relevant if s["score"] is not None]
        latest = max(completed, key=lambda s: s["completed_at"] or s["started_at"], default=None)
        cards.append({
            **{key: lesson[key] for key in ("id", "category", "title", "scenario", "duration_seconds", "content_version")},
            "question_count": len(lesson["questions"]),
            "question_types": list(dict.fromkeys(q.get("kind", "single_choice") for q in lesson["questions"])),
            "active_session_id": active["session_id"] if active else None,
            "latest_completed_session_id": latest["session_id"] if latest else None,
            "latest_score": latest["score"] if latest else None,
            "completed_count": len(completed),
        })
    return cards


def _begin_write(db: Session) -> bool:
    sqlite = db.get_bind().dialect.name == "sqlite"
    if sqlite:
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
    return sqlite


def _prepare_questions(db: Session, lesson: dict, *, sqlite: bool) -> None:
    topic_id = lesson["topic_id"]
    topic = db.get(KnowledgeTopic, topic_id, with_for_update=not sqlite)
    if topic is None:
        try:
            with db.begin_nested():
                db.add(KnowledgeTopic(id=topic_id, slug=topic_id, domain_code="ielts_listening",
                                      title=lesson["title"], summary=lesson["scenario"], difficulty_level=1))
                db.flush()
        except IntegrityError:
            if db.get(KnowledgeTopic, topic_id, with_for_update=True) is None:
                raise
    for qid, _, item in question_items(lesson):
        if db.get(Question, qid) is None:
            rubric = {key: item[key] for key in ("options", "select_count", "max_words", "variants") if key in item}
            db.add(Question(
                id=qid, topic_id=topic_id, question_role="initial",
                question_type=item.get("kind", "multiple_choice"), prompt_text=item["prompt"],
                standard_answer=display_answer(item["answer"]), answer_explanation=item["explanation"],
                evaluation_rubric=rubric | {
                    "rule_version": lesson["evaluation_rule_version"], "audio_url": lesson["audio_url"],
                    "audio_start": item["start"], "audio_end": item["end"],
                }, difficulty=1, version=1,
            ))


@router.post("/sessions", status_code=201)
def start_session(payload: StartRequest, db: Session = Depends(get_db)) -> dict:
    lesson = CATALOGUE.get(payload.lesson_id) if payload.lesson_id else LEGACY_LESSON
    if lesson is None:
        raise HTTPException(404, "Listening material was not found.")
    if payload.content_version is not None and payload.content_version != lesson["content_version"]:
        raise HTTPException(409, "This material was updated. Reload the listening catalogue.")
    _prepare_questions(db, lesson, sqlite=_begin_write(db))
    if payload.lesson_id is not None:
        active = db.scalar(
            select(LearningSession).where(
                LearningSession.learner_id == payload.learner_id, LearningSession.topic_id == lesson["topic_id"],
                LearningSession.exam_spec_version == lesson["content_version"], LearningSession.status == "active",
            ).order_by(LearningSession.started_at.desc(), LearningSession.id.desc()).limit(1)
        )
        if active is not None:
            return _view(active, lesson, _attempts(db, active.id))
    session = LearningSession(learner_id=payload.learner_id, topic_id=lesson["topic_id"],
                              exam_spec_version=lesson["content_version"])
    db.add(session)
    db.flush()
    return _view(session, lesson, {})


def _get_session(db: Session, session_id: str, learner_id: str, *, lock: bool = False):
    session = db.get(LearningSession, session_id, with_for_update=lock)
    lesson = LESSONS_BY_VERSION.get((session.topic_id, session.exam_spec_version)) if session else None
    if lesson is None or session.learner_id != learner_id:
        raise HTTPException(404, "Listening session was not found.")
    return session, lesson


@router.get("/sessions/{session_id}")
def get_session(session_id: str, learner_id: str = LEARNER, db: Session = Depends(get_db)) -> dict:
    session, lesson = _get_session(db, session_id, learner_id)
    return _view(session, lesson, _attempts(db, session_id))


@router.post("/sessions/{session_id}/submit")
def submit_session(session_id: str, payload: SubmitRequest,
                   learner_id: str = LEARNER, db: Session = Depends(get_db)) -> dict:
    session, lesson = _get_session(db, session_id, learner_id, lock=not _begin_write(db))
    if payload.idempotency_key != f"listen-{session_id}":
        raise HTTPException(422, "The idempotency key does not match this listening session.")
    prior = _attempts(db, session_id)
    items = list(question_items(lesson))
    if set(payload.answers) != {qid for qid, _, _ in items}:
        raise HTTPException(409 if prior else 422, "Provide one answer for each question in this listening material.")
    evaluated = {}
    for qid, number, item in items:
        try:
            evaluated[qid] = check_answer(item, payload.answers[qid])
        except ValueError as error:
            raise HTTPException(409 if prior else 422, f"Question {number}: {error}") from error
    if prior:
        if set(prior) != set(evaluated) or any(evaluated[qid][0] != submitted_answer(a) for qid, a in prior.items()):
            raise HTTPException(409, "This listening session has already been submitted with different answers.")
        return _view(session, lesson, prior)
    if session.status != "active":
        raise HTTPException(409, "This listening session is no longer active.")

    rule = lesson["evaluation_rule_version"]
    attempts = {}
    for qid, number, item in items:
        answer, outcome = evaluated[qid]
        correct = outcome == "correct"
        snapshot = {
            "question_type": item.get("kind", "multiple_choice"), "content_version": lesson["content_version"],
            "rule_version": rule, "audio_url": lesson["audio_url"], "audio_start": item["start"],
            "audio_end": item["end"], "explanation": item["explanation"], "source": lesson["rights"],
        }
        attempt = Attempt(
            session_id=session_id, question_id=qid, question_version=1, question_snapshot_json=snapshot,
            item_evaluation_json={"evaluation_source": "rule_check", "rule_version": rule, "outcome": outcome},
            attempt_role="initial", submitted_answer=display_answer(answer),
            structured_answer_json={"selected": answer} if isinstance(answer, list) else None,
            evaluation_rule_version=rule, is_correct=correct, evaluation_status="evaluated",
            evaluation_summary="Correct" if correct else "Review the highlighted audio segment.",
            idempotency_key=f"{payload.idempotency_key}:{number}",
        )
        db.add(attempt)
        attempts[qid] = attempt
    session.status = "completed"
    session.completed_at = session.updated_at = datetime.now(timezone.utc)
    db.flush()
    return _view(session, lesson, attempts)


@router.get("/history")
def history(learner_id: str = LEARNER, db: Session = Depends(get_db)) -> list[dict]:
    return _history(db, learner_id)
