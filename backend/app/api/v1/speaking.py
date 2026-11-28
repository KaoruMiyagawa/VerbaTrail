"""Speaking practice metadata. Recordings are retained only in the browser."""

from datetime import datetime, timezone
from hashlib import sha256
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.v1.dependencies import get_db
from app.content.speaking_practice import BY_VERSION, CATALOGUE, LEGACY_PROMPTS, LEGACY_VERSION
from app.persistence.models import KnowledgeTopic, LearningSession, SpeakingPractice

router = APIRouter(prefix="/speaking", tags=["speaking"])
Learner = Annotated[str, Query(min_length=1, max_length=64)]


class CompleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    learner_id: str = Field(default="default_learner", min_length=1, max_length=64)
    recording_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    prompt_id: str = Field(min_length=1, max_length=64)
    prompt_version: str = Field(min_length=1, max_length=64)
    duration_seconds: float = Field(gt=0, le=600, allow_inf_nan=False)
    recorded_at: AwareDatetime
    self_check: list[Literal["direct", "detail", "pauses", "improvement"]] = Field(max_length=4)


def _session_id(learner: str, version: str, part: int) -> str:
    namespace = version if version == LEGACY_VERSION else f"{version}:part{part}"
    return "speak_" + sha256(f"{namespace}:{learner}".encode()).hexdigest()[:40]


def _view(practice: SpeakingPractice) -> dict:
    def timestamp(value: datetime) -> str:
        return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).isoformat()

    return {
        "recording_id": practice.recording_id, "session_id": practice.session_id,
        "prompt_id": practice.prompt_id, "prompt_version": practice.prompt_version,
        "prompt_text": practice.prompt_text, "duration_seconds": practice.duration_seconds,
        "recorded_at": timestamp(practice.recorded_at), "completed_at": timestamp(practice.completed_at),
        "self_check": practice.self_check, "evaluation_status": practice.evaluation_status,
        "evidence_type": practice.evidence_type,
        "note": "录音未上传。练习完成不证明口语水平、迁移或长期保持。",
    }


@router.get("/prompts")
def prompts():
    return [{key: prompt[key] for key in ("id", "text", "version", "part", "suggested_seconds")}
            for prompt in LEGACY_PROMPTS]


@router.get("/catalogue")
def catalogue():
    return CATALOGUE


@router.get("/practices")
def list_practices(learner_id: Learner = "default_learner", db: Session = Depends(get_db)):
    rows = db.scalars(select(SpeakingPractice).join(LearningSession).where(
        LearningSession.learner_id == learner_id,
    ).order_by(SpeakingPractice.completed_at.desc())).all()
    return [_view(row) for row in rows]


@router.post("/practices")
def complete_practice(payload: CompleteRequest, db: Session = Depends(get_db)):
    if len(set(payload.self_check)) != len(payload.self_check):
        raise HTTPException(422, "Self-check entries must be unique.")
    prompt = BY_VERSION.get((payload.prompt_id, payload.prompt_version))
    if prompt is None:
        raise HTTPException(422, "Speaking question and version were not found.")
    part = prompt["part"]
    if part == 2 and payload.duration_seconds > prompt["suggested_seconds"]:
        raise HTTPException(422, "The long-turn recording exceeds two minutes.")
    sid = _session_id(payload.learner_id, payload.prompt_version, part)
    topic = f"ielts-speaking-part{part}"

    def replay(row: SpeakingPractice):
        recorded = row.recorded_at.replace(tzinfo=timezone.utc) if row.recorded_at.tzinfo is None else row.recorded_at
        if (row.session_id != sid or row.prompt_id != payload.prompt_id
                or row.prompt_version != payload.prompt_version
                or row.duration_seconds != payload.duration_seconds
                or recorded != payload.recorded_at or row.self_check != payload.self_check):
            raise HTTPException(409, "Recording ID already belongs to a different practice.")
        return _view(row)

    for attempt in range(2):
        existing = db.get(SpeakingPractice, payload.recording_id)
        if existing:
            return replay(existing)
        try:
            if db.get(KnowledgeTopic, topic) is None:
                db.add(KnowledgeTopic(id=topic, slug=topic, domain_code="ielts_speaking",
                                      title=f"IELTS Speaking Part {part}", summary="Original speaking practice"))
                db.flush()
            if db.get(LearningSession, sid) is None:
                db.add(LearningSession(id=sid, learner_id=payload.learner_id, topic_id=topic,
                                       exam_spec_version=payload.prompt_version))
                db.flush()
            row = SpeakingPractice(
                recording_id=payload.recording_id, session_id=sid, prompt_id=payload.prompt_id,
                prompt_version=payload.prompt_version, prompt_text=prompt["text"],
                duration_seconds=payload.duration_seconds, recorded_at=payload.recorded_at,
                self_check=payload.self_check,
            )
            db.add(row)
            db.commit()
            return _view(row)
        except IntegrityError:
            db.rollback()
            if attempt == 1:
                raise
    raise HTTPException(409, "Could not save practice metadata.")


@router.delete("/practices/{recording_id}")
def delete_practice(recording_id: str, learner_id: Learner = "default_learner", db: Session = Depends(get_db)):
    row = db.scalar(select(SpeakingPractice).join(LearningSession).where(
        SpeakingPractice.recording_id == recording_id, LearningSession.learner_id == learner_id,
    ))
    if row is None:
        raise HTTPException(404, "Practice metadata was not found.")
    db.delete(row)
    db.commit()
    return {"deleted": True}
