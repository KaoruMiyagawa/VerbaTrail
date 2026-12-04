"""Persistent observe → decide → execute → observe loop."""
from datetime import datetime, timedelta
import json
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import func, select

from app.application.cross_skill_review import CrossSkillReview, SpeakingSignal, lock_review_writes
from app.application.exceptions import ApplicationError
from app.application.study_tools import SAFE_ID, LocalSpeakingState, StudyTools
from app.decision.adaptive_study import StudyCandidate, StudyChoice, rank_candidates
from app.domain.exceptions import DomainRuleViolationError
from app.model_provider import FakeModelProvider, ModelProviderError, ModelRequest
from app.persistence.models import AdaptiveStudyDecision

PROMPT_VERSION = "adaptive-study-v1"
RESERVED_TOKENS = 1536
ACTIVE = {"planning", "recommended", "starting", "running"}
LEASE = timedelta(minutes=2)
SKIP_DURATION = timedelta(minutes=30)


def follows_lesson(candidate, decision):
    execution, result = decision.execution or {}, decision.result or {}
    source = candidate.source
    if decision.state != "completed" or candidate.action == "review":
        return False
    if not any(item["id"] == decision.action_id and item["skill"] == candidate.skill for item in decision.candidates):
        return False
    if attempt_id := (result.get("teaching") or {}).get("attempt_id"):
        if source.get("attempt_id") != attempt_id:
            return False
    if source.get("recording_id") and source["recording_id"] == result.get("reference"):
        return True
    return any(source.get(key) and source[key] == execution.get(key)
               for key in ("session_id", "article_id", "run_id", "review_id"))


class LocalState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    speaking: list[LocalSpeakingState] = Field(default_factory=list, max_length=250)


class DecideRequest(LocalState):
    request_key: str = Field(min_length=8, max_length=64, pattern=SAFE_ID)
    minutes: int = Field(default=15, strict=True, ge=1, le=120)
    allow_model: bool = Field(default=False, strict=True)
    review_signals: list[SpeakingSignal] = Field(default_factory=list, max_length=250)


class StartRequest(LocalState):
    candidate_id: str = Field(min_length=1, max_length=64, pattern=SAFE_ID)


class StudyDecisionView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    minutes: int
    allow_model: bool
    state: str
    mode: Literal["rules", "model"]
    reason: str
    candidates: list[StudyCandidate]
    selected_id: str | None
    action_id: str | None
    execution: dict | None
    result: dict | None
    model_audit: dict
    charged_tokens: int


class AdaptiveStudy:
    def __init__(self, service, settings, provider, learner):
        self.service, self.settings, self.provider, self.learner = service, settings, provider, learner
        self.db = service.db

    def _tools(self, payload):
        return StudyTools(self.service, self.settings, self.learner, payload.speaking)

    def _lock(self):
        lock_review_writes(self.db, self.learner)

    def _query(self):
        return select(AdaptiveStudyDecision).where(AdaptiveStudyDecision.learner_id == self.learner)

    def _owned(self, identifier):
        row = self.db.scalar(self._query().where(AdaptiveStudyDecision.id == identifier)
                             .execution_options(populate_existing=True))
        if row is None:
            raise HTTPException(404, "未找到该学习者的决策。")
        return row

    def history(self):
        return list(self.db.scalars(self._query().order_by(
            AdaptiveStudyDecision.ordinal.desc()).limit(25)).all())

    def _set_rules(self, row, reason):
        row.mode = "rules"
        row.model_audit = row.model_audit | {"fallback": reason}
        row.state = "recommended" if row.selected_id else "empty"

    def _elapsed(self, row, now):
        return now - self.service._as_utc(row.created_at)

    def observe_ranked(self, payload, *, preferred=(), as_of=None, completed=None):
        memory, options = self._tools(payload).observe()
        if completed:
            options = [item.model_copy(update={
                "priority": item.priority + 18,
                "reason": "延续刚才的练习。" + item.reason,
            }) if follows_lesson(item, completed) else item for item in options]
        levels = {skill.skill_id: {event.evidence_type for event in skill.evidence
                                   if event.evidence_validity == "eligible" and event.assessment_status == "observed"}
                  for skill in memory.skills}
        return memory, rank_candidates(options, payload.minutes, memory.learning_goal, preferred, as_of, levels)

    def decide(self, payload, *, allowed_ids=None, preferred=(), as_of=None):
        # Reuse R1's idempotent reconciliation and release its write transaction.
        CrossSkillReview(self.service).plan(self.learner, payload.review_signals)
        self._lock()
        now = self.service._now()
        replay = self.db.scalar(self._query().where(AdaptiveStudyDecision.request_key == payload.request_key))
        if replay:
            if (replay.minutes, replay.allow_model) != (payload.minutes, payload.allow_model):
                raise HTTPException(409, "相同决策请求不得更换预算或模型设置。")
            if replay.state == "planning" and self._elapsed(replay, now) >= LEASE:
                self._set_rules(replay, "interrupted")
                self.db.commit()
            return replay
        recent = self.history()
        active = next((row for row in recent if row.state in ACTIVE), None)
        if active and active.state in {"starting", "running"}:
            return active
        if active and active.state == "planning":
            if self._elapsed(active, now) < LEASE:
                return active
            self._set_rules(active, "interrupted")
        completed = next((row for row in recent if row.state == "completed"), None)
        _, ranked = self.observe_ranked(payload, preferred=preferred, as_of=as_of or now.date(), completed=completed)
        skipped = {row.action_id or row.selected_id for row in recent if row.state == "skipped"
                   and row.result and now.isoformat() < row.result.get("until", "")}
        candidates = [candidate for candidate in ranked if candidate.id not in skipped
                      and (allowed_ids is None or candidate.id in allowed_ids)][:16]
        if (active and active.state == "recommended" and active.minutes == payload.minutes
                and active.allow_model == payload.allow_model
                and [StudyCandidate.model_validate(item) for item in active.candidates] == candidates):
            return active
        if active:
            active.state = "superseded"
        chosen = candidates[0] if candidates else None
        row = AdaptiveStudyDecision(learner_id=self.learner, request_key=payload.request_key, created_at=now,
            ordinal=(recent[0].ordinal + 1) if recent else 1,
            minutes=payload.minutes, allow_model=payload.allow_model, mode="rules", state="recommended" if chosen else "empty",
            reason=chosen.reason if chosen else "当前时间和证据条件下没有合适的未完成任务。可以调整时长后重新选择。",
            candidates=[candidate.model_dump() for candidate in candidates], selected_id=chosen.id if chosen else None,
            model_audit={})
        self.db.add(row)
        if not chosen or not payload.allow_model:
            self._set_rules(row, "no_candidate" if not chosen else "not_requested")
        elif (not self.settings.allow_remote_model_calls or isinstance(self.provider, FakeModelProvider)
              or not self.provider.is_configured()):
            self._set_rules(row, "model_unavailable")
        else:
            midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
            used = self.db.scalar(select(func.coalesce(func.sum(AdaptiveStudyDecision.charged_tokens), 0))
                .where(AdaptiveStudyDecision.learner_id == self.learner, AdaptiveStudyDecision.created_at >= midnight))
            limit = self.settings.adaptive_study_daily_token_budget
            if used + RESERVED_TOKENS > limit:
                self._set_rules(row, "budget_exhausted")
            else:
                row.charged_tokens = RESERVED_TOKENS
                row.state = "planning"
                row.model_audit = {"provider": self.provider.provider_name, "model": self.provider.model_name,
                                   "reserved_tokens": RESERVED_TOKENS, "daily_limit": limit}
        self.db.commit()
        if row.state == "planning":
            return self._model_decision(row, candidates)
        return row

    def _model_decision(self, row, candidates):
        identifier = row.id
        # Use only bounded structured metadata. No learner text, audio, identifiers, or goals are sent.
        best = candidates[0]
        comparable = [item for item in candidates if best.priority - item.priority <= 12
                      and (best.action != "review" or item.action == "review")][:8]
        source = [{key: getattr(item, key) for key in ("id", "skill", "action", "minutes", "priority")}
                  for item in comparable]
        failure, selected, usage = None, None, 0
        audit = {}
        self.db.rollback()
        try:
            response = self.provider.generate_structured(ModelRequest(
                prompt_version=PROMPT_VERSION, max_tokens=min(160, self.settings.model_max_tokens_per_call),
                max_attempts=1, temperature=0,
                system_prompt="Select exactly one candidate from the list. Prefer urgent due review and strong "
                "source evidence. Return only the candidate identifier and a supported selection criterion.",
                user_prompt=json.dumps(source, separators=(",", ":"))), StudyChoice)
            choice = StudyChoice.model_validate(response.parsed_output)
            usage = max(response.usage.total_tokens, response.usage.prompt_tokens + response.usage.completion_tokens)
            audit = {"reported_tokens": usage, "attempts": response.attempt_count, "criterion": choice.criterion,
                     "latency_ms": response.latency_ms, "model": response.model_name}
            selected = next((candidate for candidate in comparable if candidate.id == choice.candidate_id), None)
            if selected is None:
                failure = "candidate_rejected"
            elif usage > RESERVED_TOKENS:
                failure = "budget_overrun"
        except ModelProviderError as error:
            failure = error.error_code
        except ValidationError:
            failure = "invalid_decision"
        self._lock()
        current = self._owned(identifier)
        if current.state != "planning":
            return current
        current.model_audit = current.model_audit | audit
        if usage > current.charged_tokens:
            current.charged_tokens = usage
        if failure or not selected:
            self._set_rules(current, failure or "invalid_decision")
        else:
            current.state = "recommended"
            current.mode = "model"
            current.selected_id = selected.id
            current.reason = selected.reason
        self.db.commit()
        return current

    def start(self, identifier, payload):
        self._lock()
        row = self._owned(identifier)
        if row.state == "running" and row.action_id == payload.candidate_id:
            return row
        if row.state not in {"recommended", "starting"}:
            raise HTTPException(409, "该决策已结束，请读取最新推荐。")
        tools = self._tools(payload)
        selected = next((StudyCandidate.model_validate(item) for item in row.candidates
                         if item["id"] == payload.candidate_id), None)
        if selected is None:
            raise HTTPException(422, "该行动不在此决策保存的候选方案中。")
        now = self.service._now()
        started_at = now.isoformat()
        if row.state == "starting":
            if row.action_id != selected.id:
                raise HTTPException(409, "已有另一项任务正在打开。")
            if now.isoformat() < (row.execution or {}).get("retry_at", ""):
                return row
            started_at = row.execution["started_at"]
        else:
            memory, current = tools.observe()
            if selected.id not in {item.id for item in rank_candidates(current, row.minutes, memory.learning_goal)}:
                row.state = "blocked"
                row.result = {"outcome": "blocked", "summary": "任务的材料或前置证据已变化。"}
                self.db.commit()
                return row
        lease = uuid4().hex
        row.action_id = selected.id
        row.state = "starting"
        row.execution = {"lease": lease, "retry_at": (now + LEASE).isoformat(), "started_at": started_at}
        self.db.commit()
        try:
            execution = tools.execute(selected, identifier)
            self.db.commit()
            result = None
        except (HTTPException, ApplicationError, DomainRuleViolationError):
            self.db.rollback()
            execution = None
            result = {"outcome": "blocked", "summary": "材料或前置条件已变化，任务未能打开。"}
        self._lock()
        row = self._owned(identifier)
        if row.state == "starting" and (row.execution or {}).get("lease") == lease:
            row.execution = execution | {"started_at": started_at} if execution else None
            row.result = result
            row.state = "running" if execution else "blocked"
            if selected.id != row.selected_id:
                row.reason = "学习者选用了备选任务。" + selected.reason
        self.db.commit()
        return row

    def sync(self, identifier, payload):
        self._lock()
        row = self._owned(identifier)
        if row.state != "running":
            return row
        selected = next(StudyCandidate.model_validate(item) for item in row.candidates if item["id"] == row.action_id)
        try:
            result = self._tools(payload).result(selected, row.execution, datetime.fromisoformat(row.execution["started_at"]))
        except (HTTPException, ApplicationError, DomainRuleViolationError):
            result = {"outcome": "blocked", "summary": "无法继续从已分配任务读取有效证据。"}
        if result:
            row.result = result
            row.state = "blocked" if result["outcome"] == "blocked" else "completed"
            self.db.commit()
        return row

    def skip(self, identifier):
        self._lock()
        row = self._owned(identifier)
        if row.state == "skipped":
            return row
        if row.state not in {"recommended", "running"}:
            raise HTTPException(409, "当前任务无法跳过。")
        row.state = "skipped"
        row.result = {"outcome": "skipped", "until": (self.service._now() + SKIP_DURATION).isoformat(),
                      "summary": "已暂时跳过此任务，原学习记录保留。"}
        self.db.commit()
        return row
