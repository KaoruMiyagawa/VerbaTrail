"""Budgeted, independently authorized Writing feedback on formal text."""

from datetime import timedelta, timezone

from sqlalchemy import select

from app.application.writing_agent_service import WritingAgentService, charged_writing_tokens, lock_writing_task
from app.decision.writing_agent import plan_writing_request
from app.decision.writing_evaluation import (
    SYSTEM_PROMPT, VERSION, EvaluationInput, EvaluationProposal, EvaluationView, validate_evaluation,
)
from app.domain.enums import ModelCallStatus
from app.model_provider import ModelProviderError
from app.persistence.models import AssessmentWritingDiagnosticDecision, AssessmentWritingEvaluation, utc_now
from app.persistence.repositories import LearningRepository


class WritingEvaluationConflict(ValueError):
    pass


class WritingEvaluationService:
    def __init__(self, agent: WritingAgentService, task_id: str, source: EvaluationInput):
        self.agent = agent
        self.db = agent.db
        self.task_id = task_id
        self.source = source
        self.fingerprint = source.fingerprint()

    def _find(self) -> AssessmentWritingEvaluation | None:
        row = self.db.scalar(select(AssessmentWritingEvaluation).where(
            AssessmentWritingEvaluation.submission_id == self.source.submission_id,
            AssessmentWritingEvaluation.stage == self.source.stage,
        ).execution_options(populate_existing=True))
        if row and row.source_sha256 != self.fingerprint:
            raise WritingEvaluationConflict("The saved feedback does not match the formal Writing texts.")
        return row

    def _unavailable(self) -> str | None:
        if self.source.repeated_exposure:
            return "repeated_exposure"
        if not self.agent.settings.allow_remote_model_calls:
            return "remote_disabled"
        if not self.agent.model_available:
            return "model_unavailable"
        return None

    def _expired(self, row: AssessmentWritingEvaluation) -> bool:
        deadline = row.recover_after
        return (deadline if deadline.tzinfo else deadline.replace(tzinfo=timezone.utc)) <= utc_now()

    def _view(self, row: AssessmentWritingEvaluation | None) -> EvaluationView:
        stage = self.source.stage
        if row is None:
            reason = self._unavailable()
            if reason is None and self._plan() is None:
                reason = "budget_exhausted"
            return EvaluationView(stage=stage, reason=reason or "awaiting_consent", can_request=reason is None)
        call = row.model_call
        if row.result is not None:
            return EvaluationView(stage=stage, state="candidate", result=row.result,
                                  provider_name=call.provider_name if call else None,
                                  model_name=call.model_name if call else None)
        if row.completed_at is None and not self._expired(row):
            return EvaluationView(stage=stage, state="processing")
        return EvaluationView(stage=stage, reason=row.failure or "interrupted")

    def read(self) -> EvaluationView:
        return self._view(self._find())

    def _remaining(self) -> int:
        sid = self.source.submission_id
        diagnostic = list(self.db.scalars(select(AssessmentWritingDiagnosticDecision).where(
            AssessmentWritingDiagnosticDecision.submission_id == sid,
        )))
        evaluations = list(self.db.scalars(select(AssessmentWritingEvaluation).where(
            AssessmentWritingEvaluation.submission_id == sid,
        )))
        configured = self.agent.settings.diagnostic_session_token_budget
        original_limit = next((row.token_budget for row in diagnostic if row.phase == "initial"), configured)
        return min(configured, original_limit) - sum(charged_writing_tokens(row) for row in (*diagnostic, *evaluations))

    def _plan(self):
        return plan_writing_request(self.source.payload(), SYSTEM_PROMPT, VERSION, self._remaining(), self.agent.settings)

    def start(self) -> EvaluationView:
        # The caller holds the AssessmentTask write lock until reservation is committed.
        if row := self._find():
            if row.completed_at is None and self._expired(row):
                row.failure = "interrupted"
                row.completed_at = utc_now()
                self.db.commit()
            return self._view(row)
        if reason := self._unavailable():
            return EvaluationView(stage=self.source.stage, reason=reason)
        settings = self.agent.settings
        planned = self._plan()
        if planned is None:
            return EvaluationView(stage=self.source.stage, reason="budget_exhausted")
        request, tokens = planned
        row = AssessmentWritingEvaluation(
            submission_id=self.source.submission_id, stage=self.source.stage, source_sha256=self.fingerprint,
            reserved_tokens=tokens, recover_after=utc_now() + timedelta(seconds=max(30, settings.model_timeout_seconds + 15)),
        )
        self.db.add(row)
        self.db.commit()
        provider = self.agent.provider
        audit = {"provider_name": provider.provider_name, "model_name": provider.model_name, "prompt_version": VERSION}
        result = None
        failure = None
        try:
            reply = provider.generate_structured(request, EvaluationProposal)
            usage = reply.usage
            audit.update(
                provider_name=reply.provider_name, model_name=reply.model_name, prompt_version=reply.prompt_version,
                prompt_tokens=usage.prompt_tokens, completion_tokens=usage.completion_tokens,
                total_tokens=max(usage.total_tokens, usage.prompt_tokens + usage.completion_tokens),
                latency_ms=reply.latency_ms, attempt_count=reply.attempt_count,
            )
            result = validate_evaluation(reply.parsed_output, self.source).model_dump(mode="json")
            audit.update(status=ModelCallStatus.SUCCEEDED, redacted_summary="Writing evaluation accepted.")
        except ModelProviderError as exc:
            failure = {
                ModelCallStatus.INVALID_JSON: "invalid_model_output", ModelCallStatus.SCHEMA_ERROR: "invalid_model_output",
                ModelCallStatus.BUDGET_EXCEEDED: "budget_exhausted",
            }.get(exc.status, "model_error")
            audit.update(status=exc.status, error_code=exc.error_code, attempt_count=exc.attempt_count,
                         latency_ms=exc.latency_ms, redacted_summary="Writing evaluation provider failed.")
        except (ValueError, TypeError, AttributeError, KeyError):
            failure = "invalid_model_output"
            audit.update(status=ModelCallStatus.SCHEMA_ERROR, error_code="WRITING_EVALUATION_INVALID",
                         redacted_summary="Writing evaluation failed evidence validation.")
        lock_writing_task(self.db, self.task_id)
        row = self._find()
        if row is None:
            raise WritingEvaluationConflict("The Writing feedback reservation is unavailable.")
        if row.model_call_id is None:
            row.model_call_id = LearningRepository(self.db).record_model_call(**audit).id
        if row.completed_at is None:
            if self._expired(row):
                row.failure = "interrupted"
            else:
                row.result, row.failure = result, failure
            row.completed_at = utc_now()
        self.db.commit()
        return self._view(row)
