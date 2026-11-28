"""Project error histories from attributable learning evidence."""
from collections import defaultdict
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, field_validator
from sqlalchemy import select

from app.persistence.models import EvidenceValidityEvent


class Reference(BaseModel):
    kind: str
    id: str
    content_version: str | None = None
    item_id: str | None = None
    group_version_id: str | None = None
    quote: str | None = None
    audio_url: str | None = None
    start_seconds: float | None = None
    end_seconds: float | None = None


State = Literal["insufficient_evidence", "candidate_weakness", "supported_weakness",
                "improvement_observed", "transfer_verified"]
Retention = Literal["unverified", "pending_delayed_review", "delayed_review_supported"]


class ValidityChange(BaseModel):
    id: str
    status: str
    reason: str
    audited_at: datetime


class MemoryEvidence(BaseModel):
    id: str
    occasion_id: str
    observed_at: datetime | None
    stage: Literal["answer", "diagnosis", "followup", "practice", "revision", "transfer", "delayed_review"]
    method: Literal["objective_answer", "self_report", "rule_observation", "model_inference"]
    effect: Literal["neutral", "supports", "contradicts", "improved", "transfer_passed",
                    "transfer_failed", "review_passed", "review_failed"] = "neutral"
    validity: str = "eligible"
    observation: str
    references: list[Reference]
    uncertainty: str | None = None
    counts_as_independent_support: bool = True
    validity_history: list[ValidityChange] = []
    state_after: State = "insufficient_evidence"
    retention_after: Retention = "unverified"

    @field_validator("observed_at")
    @classmethod
    def utc_timestamp(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


class ErrorMemory(BaseModel):
    id: str
    skill: str
    competency: str
    cause: str
    label: str
    first_seen: datetime | None
    last_seen: datetime | None
    occurrence_count: int
    independent_support_count: int
    independent_counter_count: int
    state: State
    retention: Retention
    uncertainty: str
    next_step: str
    history: list[MemoryEvidence]


class CrossSkillHypothesis(BaseModel):
    id: str
    label: str
    memory_ids: list[str]
    next_step: str


def combined_validity(*states: str) -> str:
    return next((state for state in ("invalidated", "review_required") if state in states), "eligible")


def attach_validity_history(db, memory: list[ErrorMemory]) -> None:
    def targets(event):
        pairs = set()
        for ref in event.references:
            pairs.add((ref.kind, ref.id))
            if ref.group_version_id:
                pairs.add(("reading_group_version", ref.group_version_id))
        return pairs

    events = [event for row in memory for event in row.history]
    references = [targets(event) for event in events]
    keys = sorted({identifier for pairs in references for _, identifier in pairs})
    audits = defaultdict(list)
    for offset in range(0, len(keys), 500):
        for change in db.scalars(select(EvidenceValidityEvent).where(
                EvidenceValidityEvent.target_id.in_(keys[offset:offset + 500]))).all():
            audits[(change.target_type, change.target_id)].append((change.audited_at, change))
    for event, pairs in zip(events, references, strict=True):
        changes = sorted((item for pair in pairs for item in audits[pair]), key=lambda item: (item[0], item[1].id))
        event.validity_history = [ValidityChange(id=change.id, status=change.status, reason=change.reason,
            audited_at=when.replace(tzinfo=timezone.utc) if when.tzinfo is None else when)
            for when, change in changes]


class MemoryBuilder:
    def __init__(self):
        self.rows = defaultdict(dict)
        self.labels = {}

    def add(self, skill: str, competency: str, cause: str, label: str, event: MemoryEvidence) -> None:
        key = (skill, competency, cause)
        self.labels.setdefault(key, label)
        self.rows[key].setdefault(event.id, event)

    def build(self) -> list[ErrorMemory]:
        return [self._project(key, self.rows[key].values()) for key in sorted(self.rows)]

    def _project(self, key, evidence) -> ErrorMemory:
        skill, competency, cause = key
        dates = {}
        for event in evidence:
            if event.observed_at:
                dates[event.occasion_id] = min(dates.get(event.occasion_id, event.observed_at), event.observed_at)
        order = {stage: index for index, stage in enumerate(
            ("answer", "diagnosis", "followup", "practice", "revision", "transfer", "delayed_review"))}
        history = sorted(evidence, key=lambda event: (
            event.observed_at or dates.get(event.occasion_id, datetime.min.replace(tzinfo=timezone.utc)),
            order[event.stage], event.id))
        state: State = "insufficient_evidence"
        retention: Retention = "unverified"
        supported = {}
        opposed = set()
        occurrences = {}
        improvement: State | None = None
        transfer_occasion = None
        points = []
        strong = {"objective_answer", "rule_observation"}
        for event in history:
            if event.stage == "answer" or event.effect == "supports":
                occurrences.setdefault(event.occasion_id, event.observed_at or dates.get(event.occasion_id))
            if event.validity == "eligible":
                if event.effect == "supports":
                    direct = event.method in strong and event.counts_as_independent_support
                    supported[event.occasion_id] = direct or supported.get(event.occasion_id, False)
                    if direct:
                        opposed.discard(event.occasion_id)
                    if direct or improvement != "transfer_verified":
                        improvement = None
                        retention = "unverified"
                elif event.effect == "contradicts":
                    direct = event.method in strong and event.counts_as_independent_support
                    if direct or not supported.get(event.occasion_id):
                        supported.pop(event.occasion_id, None)
                    if direct:
                        opposed.add(event.occasion_id)
                elif event.effect == "improved":
                    if improvement != "transfer_verified":
                        improvement = "improvement_observed"
                elif event.effect == "transfer_passed" and event.method == "objective_answer":
                    improvement = "transfer_verified"
                    transfer_occasion = event.occasion_id
                    retention = "pending_delayed_review"
                elif event.effect in {"transfer_failed", "review_failed"} and event.method == "objective_answer":
                    if event.effect == "transfer_failed" or event.occasion_id == transfer_occasion:
                        improvement = None
                        retention = "unverified"
                        if event.effect == "review_failed":
                            supported.setdefault(event.occasion_id, False)
                elif (event.effect == "review_passed" and event.method == "objective_answer"
                      and improvement == "transfer_verified" and event.occasion_id == transfer_occasion):
                    retention = "delayed_review_supported"
                corroborated = sum(supported.values())
                state = improvement or ("supported_weakness" if corroborated >= 2 and corroborated > len(opposed) else
                                        "candidate_weakness" if supported else "insufficient_evidence")
            points.append(event.model_copy(update={"state_after": state, "retention_after": retention}))
        seen = [date for date in occurrences.values() if date]
        if retention == "delayed_review_supported":
            uncertainty = "已通过符合条件的延迟复习，保持证据限于本次复习。"
            next_step = "安排后续间隔复习，继续记录同一能力的表现。"
        elif retention == "pending_delayed_review":
            uncertainty = "已在新材料上通过一次独立作答，保持情况仍待延迟复习。"
            next_step = "间隔一段时间后，用未见过的材料复查同一能力。"
        elif state == "improvement_observed":
            uncertainty = "已观察到本次变化，独立应用情况仍需核查。"
            next_step = "换一个主题或材料，独立完成同类任务。"
        elif state == "supported_weakness":
            uncertainty = "多次独立作答支持当前原因，原因仍可随新证据修正。"
            next_step = "复盘支持证据，完成对应训练后再进行独立迁移。"
        elif state == "candidate_weakness":
            uncertainty = ("已有观察支持和削弱这一解释，仍需新的作答区分原因。" if opposed else
                           "当前原因是候选解释，仍需独立作答或更直接的证据。")
            next_step = "完成区分原因的追问，换一份同类材料继续练习。"
        else:
            uncertainty = "现有记录不足以确认原因，可能仍有其他解释。"
            next_step = "回到原题核对证据，补充能区分原因的作答。"
        return ErrorMemory(
            id=":".join(key), skill=skill, competency=competency, cause=cause, label=self.labels[key],
            first_seen=min(seen, default=None), last_seen=max(seen, default=None),
            occurrence_count=len(occurrences), independent_support_count=sum(supported.values()),
            independent_counter_count=len(opposed),
            state=state, retention=retention, uncertainty=uncertainty, next_step=next_step, history=points)


def cross_skill_hypotheses(memory: list[ErrorMemory]) -> list[CrossSkillHypothesis]:
    links = []
    reading_listening = [row for row in memory if row.competency == "paraphrase_recognition"
                         and row.skill in {"reading", "listening"}
                         and row.state in {"candidate_weakness", "supported_weakness"}]
    if {row.skill for row in reading_listening} == {"reading", "listening"}:
        links.append(CrossSkillHypothesis(
            id="paraphrase_recognition", label="阅读与听力可能都需要核对同义替换",
            memory_ids=[row.id for row in reading_listening],
            next_step="分别用新文章和新音频验证同义表达与题干的对应。"))
    return links
