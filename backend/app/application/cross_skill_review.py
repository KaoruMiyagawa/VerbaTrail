"""Schedule and score independent review tasks through existing ReviewItems."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictStr
from sqlalchemy import select, text

from app.application.evidence_validity import evidence_status
from app.application.learning_memory import MemoryBuilder, MemoryEvidence, Reference
from app.application.reading_listening_memory import listening_memory, reading_memory
from app.application.writing_memory import writing_memory
from app.content import review_materials as materials
from app.content.speaking_practice import CATALOGUE as SPEAKING_PROMPTS
from app.application.exceptions import EntityNotFoundError
from app.domain.exceptions import DomainRuleViolationError
from app.persistence.models import (
    AssessmentWritingTransfer, AssessmentWritingTransferResponse, Attempt, DecisionEvent, KnowledgeTopic,
    LearningSession, ListeningTutorial, ReviewItem, SkillReview, SpeakingPractice,
)

SPEAKING_LABELS = {"direct": "直接回应", "detail": "展开理由与细节", "organization": "组织表达",
                   "language": "词汇和句法", "delivery": "停顿和重复"}
SPEAKING_PARTS = {prompt["id"]: prompt["part"] for prompt in SPEAKING_PROMPTS}
PUBLIC_FIELDS = {"id", "version", "title", "prompt", "passage", "options", "audio_url",
                 "start_seconds", "end_seconds", "instruction", "cues", "part"}


class SpeakingSignal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recording_id: StrictStr = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    transfer_id: StrictStr = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    transfer_prompt_id: StrictStr = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    target: Literal["direct", "detail", "organization", "language", "delivery"]


class ReviewAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    answer: StrictStr | None = Field(default=None, min_length=1, max_length=10000)
    recording_id: StrictStr | None = Field(default=None, min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


@dataclass(frozen=True)
class Origin:
    skill: str
    competency: str
    cause: str
    label: str
    occasion: str
    at: datetime
    event_id: str
    refs: list[dict[str, str]]
    session: LearningSession | None = None
    attempt_id: str | None = None


def lock_review_writes(db, learner_id):
    # Shared with tutorial assignments so an independent material is claimed only once.
    dialect = db.get_bind().dialect.name
    if dialect == "sqlite":
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
    elif dialect == "postgresql":
        key = int.from_bytes(sha256(("review:" + learner_id).encode()).digest()[:8], "big", signed=True)
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})


def exposed_review_keys(db, learner_id, skill):
    return set(db.scalars(select(SkillReview.material_key).where(
        SkillReview.learner_id == learner_id, SkillReview.skill == skill,
        SkillReview.material_key.is_not(None))).all())


def _requires_writing_freshness(db, event):
    reference = next((ref for ref in event.references if ref.kind == "writing_transfer_response"), None)
    if reference is None:
        return False
    response = db.get(AssessmentWritingTransferResponse, reference.id)
    assignment = db.get(AssessmentWritingTransfer, response.transfer_id) if response else None
    return bool(assignment and not assignment.repeated_exposure)


class CrossSkillReview:
    def __init__(self, service):
        self.service = service
        self.db = service.db
        self.repo = service.repo

    def plan(self, learner_id: str, signals: list[SpeakingSignal]) -> None:
        lock_review_writes(self.db, learner_id)
        latest = {}
        for origin in self._origins(learner_id):
            key = (origin.skill, origin.competency, origin.cause)
            if key not in latest or latest[key].at < origin.at:
                latest[key] = origin
        for signal in signals:
            if origin := self._speaking_origin(learner_id, signal):
                latest[(origin.skill, origin.competency, origin.cause)] = origin
        active = self.db.execute(select(ReviewItem, SkillReview).join(SkillReview, SkillReview.review_id == ReviewItem.id)
            .where(ReviewItem.learner_id == learner_id, ReviewItem.status == "pending")).all()
        occupied = {(details.skill, details.competency, details.cause) for item, details in active
                    if evidence_status(self.db, "review_item", item.id) == "eligible"}
        for key, origin in latest.items():
            if key not in occupied:
                self._schedule(learner_id, origin)
        self.db.commit()

    def _origins(self, learner_id):
        builder = MemoryBuilder()
        sessions = {row.id: row for row in self.db.scalars(select(LearningSession).where(
            LearningSession.learner_id == learner_id)).all()}
        for domains, build in (({"ielts_academic", "ielts_general_training"}, reading_memory),
                               ({"ielts_listening"}, listening_memory)):
            relevant = {key for key, session in sessions.items() if session.topic.domain_code in domains}
            if not relevant:
                continue
            attempts = list(self.db.scalars(select(Attempt).where(Attempt.session_id.in_(relevant))).all())
            if build == reading_memory:
                build(self.db, builder, learner_id, attempts)
            else:
                build(self.db, builder, attempts)
        writing_memory(self.db, builder, learner_id)
        for row in builder.build():
            for event in row.history:
                if event.stage != "transfer" or not event.observed_at or event.validity != "eligible":
                    continue
                root = next((ref.id for ref in event.references if ref.kind == "attempt"), None)
                session = sessions.get(event.occasion_id)
                if row.skill == "reading":
                    # Ordinary Reading review plans are already handled by the existing service.
                    if event.effect != "transfer_passed" or not any(
                        ref.kind == "decision_event" and ref.id == event.id for ref in event.references
                    ) or not list(materials.reading_pool(row.cause)):
                        continue
                elif row.skill == "listening":
                    if event.effect != "transfer_passed":
                        continue
                elif not (event.method == "rule_observation" and _requires_writing_freshness(self.db, event)):
                    continue
                training = [entry for entry in row.history if entry.occasion_id == event.occasion_id and
                            entry.stage == "practice" and entry.validity == "eligible" and
                            entry.observed_at and entry.observed_at <= event.observed_at]
                refs = [{"kind": kind, "id": identifier} for kind, identifier in sorted({
                    (reference.kind, reference.id) for entry in (event, *training) for reference in entry.references})]
                yield Origin(row.skill, row.competency, row.cause, row.label, event.occasion_id,
                             event.observed_at, event.id, refs, session, root)

    def _speaking_origin(self, learner_id, signal):
        practice = self.db.get(SpeakingPractice, signal.recording_id)
        session = self.db.get(LearningSession, practice.session_id) if practice else None
        if (practice is None or session is None or session.learner_id != learner_id
                or signal.transfer_id == signal.recording_id or signal.transfer_prompt_id == practice.prompt_id
                or practice.prompt_id not in SPEAKING_PARTS):
            return None
        refs = [{"kind": "speaking_practice", "id": practice.recording_id},
                {"kind": "speaking_local_transfer", "id": signal.transfer_id}]
        if any(evidence_status(self.db, ref["kind"], ref["id"]) != "eligible" for ref in refs):
            return None
        # The renderer supplies no timestamp or content from the local recording. The
        # server starts its clock when it first receives this attributable signal.
        return Origin("speaking", signal.target, signal.target, SPEAKING_LABELS[signal.target],
                      practice.recording_id, self.service._now(), practice.recording_id, refs, session)

    def _schedule(self, learner_id, origin, *, previous=None):
        stage = min(previous.review_stage + 1, len(self.service.review_intervals_days) - 1) if previous else 0
        identity = sha256(f"{learner_id}\0{origin.skill}\0{origin.cause}\0{origin.event_id}".encode()).hexdigest()
        key = "cross-review:" + identity
        topic_id = origin.session.topic_id if origin.session else "ielts-writing-cross-review"
        if self.db.get(KnowledgeTopic, topic_id) is None:
            self.db.add(KnowledgeTopic(id=topic_id, slug=topic_id, domain_code="ielts_writing",
                title="Writing 写作复习", summary="独立写作复习"))
            self.db.flush()
        objective = origin.skill in {"reading", "listening"}
        due = self.service._as_utc(origin.at) + timedelta(days=self.service._review_interval(stage))
        item = self.repo.schedule_review_item(
            learner_id=learner_id, topic_id=topic_id, session_id=origin.session.id if origin.session else None,
            trigger_attempt_id=origin.attempt_id, scheduled_for=due, schedule_key=key, review_stage=stage,
            trigger_reason=("本次独立迁移有客观评分，定期用未见材料复核。" if objective else
                            "已完成独立迁移，安排新主题复习以收集待核对的表达证据。"))
        if self.db.get(SkillReview, item.id) is None:
            item.retention_eligible = objective
            self.db.add(SkillReview(review_id=item.id, learner_id=learner_id, skill=origin.skill,
                competency=origin.competency, cause=origin.cause, label=origin.label,
                occasion_id=origin.occasion, origin_refs=origin.refs, previous_review_id=previous.id if previous else None))
            self.db.flush()
        return item

    def _seen(self, details):
        seen = exposed_review_keys(self.db, details.learner_id, details.skill)
        if details.skill == "listening":
            prior = self.db.execute(select(ListeningTutorial.transfer_id)
                .join(Attempt, Attempt.id == ListeningTutorial.source_attempt_id).join(LearningSession)
                .where(LearningSession.learner_id == details.learner_id)).scalars()
            seen.update(materials.listening_material_key(key) for key in prior if key)
            from app.content.listening_l2 import MATERIALS
            versions = set(self.db.scalars(select(LearningSession.exam_spec_version)
                .where(LearningSession.learner_id == details.learner_id)).all())
            seen.update(materials.listening_material_key(item["id"]) for item in MATERIALS
                        if f"listening-{item['id']}-v1" in versions)
        elif details.skill == "reading":
            events = self.db.scalars(select(DecisionEvent).join(LearningSession)
                .where(LearningSession.learner_id == details.learner_id,
                       DecisionEvent.action == "reading_tfng_tutorial_assigned")).all()
            seen.update(materials.reading_material_key(event.payload_json["question"]["material"]) for event in events)
        return seen

    def _pool(self, details):
        if details.skill == "reading":
            return materials.reading_pool(details.cause)
        if details.skill == "listening":
            return materials.listening_pool(details.cause)
        part = 1
        if details.skill == "speaking":
            practice = self.db.get(SpeakingPractice, details.occasion_id)
            part = SPEAKING_PARTS.get(practice.prompt_id, 1) if practice else 1
        return materials.production_pool(details.skill, details.competency, details.cause, part)

    def _owned(self, review_id, learner_id):
        item = self.db.get(ReviewItem, review_id, populate_existing=True)
        details = self.db.get(SkillReview, review_id, populate_existing=True)
        if item is None or details is None or item.learner_id != learner_id or details.learner_id != learner_id:
            raise EntityNotFoundError("ReviewItem", review_id)
        return item, details

    def start(self, review_id, learner_id):
        lock_review_writes(self.db, learner_id)
        item, details = self._owned(review_id, learner_id)
        if item.status != "pending":
            return self.service._review_item_response(item)
        if evidence_status(self.db, "review_item", item.id) != "eligible":
            raise DomainRuleViolationError("当前复习的来源证据不可用。")
        if self.service._now() < self.service._as_utc(item.scheduled_for):
            raise DomainRuleViolationError("This review task is not due yet.")
        if not details.material:
            seen = self._seen(details)
            selected = next(((key, entry) for key, entry in self._pool(details) if key not in seen), None)
            if selected:
                details.material_key, details.material = selected
                item.review_outcome = None
            else:
                item.review_outcome = "material_unavailable"
        self.db.commit()
        return self.service._review_item_response(item)

    def submit(self, review_id, learner_id, payload: ReviewAnswer):
        lock_review_writes(self.db, learner_id)
        item, details = self._owned(review_id, learner_id)
        response = payload.model_dump(exclude_none=True)
        if item.status == "completed":
            if response != details.response:
                raise DomainRuleViolationError("该复习已保存另一份正式作答。")
            return self.service._review_item_response(item)
        now = self.service._now()
        if not details.material or now < self.service._as_utc(item.scheduled_for):
            raise DomainRuleViolationError("请在到期并领取独立材料后提交。")
        if evidence_status(self.db, "review_item", item.id) != "eligible":
            raise DomainRuleViolationError("当前复习的来源证据不可用。")
        material = details.material
        if details.skill == "speaking":
            if set(response) != {"recording_id"} or payload.recording_id in {
                    details.occasion_id, *(ref["id"] for ref in details.origin_refs)}:
                raise DomainRuleViolationError("请保存本次独立录音，再提交本机录音编号。")
            prior = self.db.scalars(select(SkillReview.response).where(
                SkillReview.learner_id == learner_id, SkillReview.skill == "speaking",
                SkillReview.response.is_not(None))).all()
            if (self.db.get(SpeakingPractice, payload.recording_id)
                    or any(entry.get("recording_id") == payload.recording_id for entry in prior)):
                raise DomainRuleViolationError("该录音已用于之前的练习，请为本题独立录制。")
        elif set(response) != {"answer"} or ("options" in material and payload.answer not in material["options"]):
            raise DomainRuleViolationError("请提交与派发材料匹配的正式作答。")
        details.response = response
        item.completed_at = now
        item.status = "completed"
        item.retention_verified = item.retention_eligible and payload.answer == material.get("answer")
        item.review_outcome = ("passed_delayed" if item.retention_verified else "failed" if item.retention_eligible
                               else "insufficient_evidence")
        if item.retention_verified:
            origin = Origin(details.skill, details.competency, details.cause, details.label,
                            details.occasion_id, now, item.id, details.origin_refs, item.session, item.trigger_attempt_id)
            self._schedule(learner_id, origin, previous=item)
        self.db.commit()
        return self.service._review_item_response(item)

    def view(self, item, ordinary):
        details = self.db.get(SkillReview, item.id)
        if details is None:
            return ordinary
        known = ordinary.evidence_validity_status == "eligible"
        due = ordinary.is_due
        state = ("insufficient_evidence" if not known else item.review_outcome or
                 ("waiting" if due else "not_due"))
        data = details.material or {}
        question = {key: value for key, value in data.items() if key in PUBLIC_FIELDS} if (
            known and data and (due or item.status == "completed")) else None
        next_due = self.db.scalar(select(ReviewItem.scheduled_for).join(SkillReview, SkillReview.review_id == ReviewItem.id)
            .where(SkillReview.previous_review_id == item.id))
        practice = materials.practice_material(details.skill, details.cause) if known and state == "failed" else None
        return ordinary.model_copy(update={
            "skill": details.skill, "competency_label": details.label, "review_state": state,
            "independent_task": question,
            "training_evidence": details.origin_refs,
            "evaluation_summary": data.get("explanation") if known and item.status == "completed" else None,
            "submitted_at": ordinary.completed_at,
            "next_review_at": self.service._as_utc(next_due) if next_due and known else None,
            "question_unavailable": state == "material_unavailable" or not known,
            "message": ("当前没有未曝光且匹配本能力的独立材料。" if state == "material_unavailable" else
                        "来源证据需要复核。" if not known else None),
            "local_recording_id": (details.response or {}).get("recording_id"),
            "remediation_task": {key: value for key, value in practice.items() if key in PUBLIC_FIELDS} if practice else None,
            "remediation_feedback": (practice["explanation"] if practice and details.remediation_answer else None),
        })

    def practice(self, review_id, learner_id, payload):
        lock_review_writes(self.db, learner_id)
        item, details = self._owned(review_id, learner_id)
        task = materials.practice_material(details.skill, details.cause)
        if (item.review_outcome != "failed" or evidence_status(self.db, "review_item", item.id) != "eligible"
                or not task or payload.recording_id or payload.answer not in task["options"]):
            raise DomainRuleViolationError("该复习当前无法提交补救训练。")
        if details.remediation_answer is not None and details.remediation_answer != payload.answer:
            raise DomainRuleViolationError("该补救作答已保存。")
        if details.remediation_answer is None:
            details.remediation_answer = payload.answer
            details.remediation_at = self.service._now()
        self.db.commit()
        return self.service._review_item_response(item)


def review_memory(db, builder: MemoryBuilder, learner_id: str) -> None:
    for item, details in db.execute(select(ReviewItem, SkillReview).join(
            SkillReview, SkillReview.review_id == ReviewItem.id).where(ReviewItem.learner_id == learner_id,
                SkillReview.learner_id == learner_id, ReviewItem.status == "completed")).all():
        verdict = item.review_outcome
        builder.add(details.skill, details.competency, details.cause, details.label, MemoryEvidence(
            id=item.id, occasion_id=details.occasion_id, observed_at=item.completed_at, stage="delayed_review",
            method="objective_answer" if details.skill in {"reading", "listening"} else "rule_observation",
            effect={"passed_delayed": "review_passed", "failed": "review_failed"}.get(verdict, "neutral"),
            validity=evidence_status(db, "review_item", item.id),
            observation={"passed_delayed": "本次独立延迟复习通过。", "failed": "本次独立延迟复习未通过，建议继续专项训练。"
                         }.get(verdict, "已保存独立复习，当前证据不足以判断表达能力保持。"),
            references=[Reference(kind="review_item", id=item.id, item_id=(details.material or {}).get("id")),
                        *[Reference(**ref) for ref in details.origin_refs]]))
        if details.remediation_at:
            builder.add(details.skill, details.competency, details.cause, details.label, MemoryEvidence(
                id=item.id + ":remediation", occasion_id=details.occasion_id, observed_at=details.remediation_at,
                stage="practice", method="objective_answer", validity=evidence_status(db, "review_item", item.id),
                observation="复习未通过后已提交专项训练。",
                references=[Reference(kind="review_item", id=item.id)]))
