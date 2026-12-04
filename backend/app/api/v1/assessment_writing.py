"""Run-scoped initial Writing response collection; no semantic scoring."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.api.v1.dependencies import get_db, get_model_provider
from app.application.writing_agent_service import WritingAgentService, WritingDiagnosticConflict
from app.application.writing_diagnostic_service import build_writing_diagnostic
from app.application.writing_evaluation_service import WritingEvaluationConflict, WritingEvaluationService
from app.application.writing_practice_service import WritingPracticeConflict, WritingPracticeService, WritingPracticeView
from app.application.writing_transfer_service import WritingTransferConflict, WritingTransferService, WritingTransferView
from app.config import Settings, get_settings
from app.content import writing_initial_assessment as content
from app.content.writing_task_one import WritingChart
from app.content.writing_transfer import MAX_CHARACTERS as MAX_TRANSFER_CHARACTERS
from app.decision.writing_agent_schemas import MAX_ANSWER_CHARACTERS, WritingAgentSessionView
from app.decision.writing_evaluation import EvaluationInput, EvaluationView, SourceText, Stage
from app.decision.writing_practice import MAX_REVISION_CHARACTERS
from app.decision.writing_schemas import WritingDiagnosticResult
from app.model_provider import ModelProvider
from app.persistence.models import (
    AssessmentRun, AssessmentTask, AssessmentWritingDiagnosticDecision, AssessmentWritingDraft,
    AssessmentWritingSubmission, new_id, utc_now,
)

router = APIRouter(prefix="/assessment-runs/{run_id}/writing", tags=["assessment"])
Learner = Annotated[str, Query(min_length=1, max_length=64)]
WORD = re.compile(r"[^\W_]+(?:['’\-][^\W_]+)*")


class StartInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_id: str = Field(min_length=1, max_length=64)
    prompt_version: str = Field(min_length=1, max_length=64)


class DraftInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    learner_id: str = Field(default="default_learner", min_length=1, max_length=64)
    body: str = Field(max_length=content.MAX_CHARACTERS)
    version: int = Field(ge=0, le=2147483646)

    @field_validator("body")
    @classmethod
    def normalize_body(cls, value: str) -> str:
        if any((ord(c) < 32 and c not in "\t\n\r") or 0xD800 <= ord(c) <= 0xDFFF for c in value):
            raise ValueError("Only plain Unicode text and standard whitespace are supported.")
        return value.replace("\r\n", "\n").replace("\r", "\n")


class SubmitInput(DraftInput):
    task_version: str = Field(min_length=1, max_length=64)
    prompt_id: str = Field(min_length=1, max_length=64)
    prompt_version: str = Field(min_length=1, max_length=64)
    idempotency_key: str = Field(min_length=8, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")


class DiagnosticStartInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    idempotency_key: str = Field(min_length=8, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    allow_model: bool = Field(default=False, strict=True)
    recover_decision_id: str | None = Field(default=None, min_length=1, max_length=64)


class DiagnosticAnswerInput(DiagnosticStartInput):
    question_id: str = Field(min_length=1, max_length=64)
    body: str = Field(min_length=1, max_length=MAX_ANSWER_CHARACTERS)

    @field_validator("body")
    @classmethod
    def validate_answer(cls, value: str) -> str:
        if not value.strip() or any(
            (ord(c) < 32 and c not in "\t\n\r") or 0xD800 <= ord(c) <= 0xDFFF for c in value
        ):
            raise ValueError("Enter a nonblank plain-text clarification.")
        return value


class PracticeDraftInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: str = Field(max_length=MAX_REVISION_CHARACTERS)
    version: int = Field(ge=0, le=2147483646, strict=True)

    @field_validator("body")
    @classmethod
    def validate_text(cls, value: str) -> str:
        if any((ord(c) < 32 and c not in "\t\n\r") or 0xD800 <= ord(c) <= 0xDFFF for c in value):
            raise ValueError("Only plain Unicode text and standard whitespace are supported.")
        return value


class PracticeSubmitInput(PracticeDraftInput):
    idempotency_key: str = Field(min_length=8, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")

    @field_validator("body")
    @classmethod
    def require_revision(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Enter a nonblank revision.")
        return value


class TransferDraftInput(PracticeDraftInput):
    body: str = Field(max_length=MAX_TRANSFER_CHARACTERS)


class TransferSubmitInput(PracticeSubmitInput):
    body: str = Field(max_length=MAX_TRANSFER_CHARACTERS)

    @field_validator("body")
    @classmethod
    def require_response(cls, value: str) -> str:
        if not WORD.search(value):
            raise ValueError("Enter some text before submitting a Writing transfer response.")
        return value


class EvaluationConsent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    allow_model: bool = Field(strict=True)


def _write_lock(db: Session) -> None:
    if db.get_bind().dialect.name == "sqlite":
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")


def _owned(db: Session, run_id: str, learner_id: str, write: bool = False) -> tuple[AssessmentRun, AssessmentTask]:
    if write:
        _write_lock(db)
    row = db.execute(select(AssessmentRun, AssessmentTask).join(
        AssessmentTask, AssessmentTask.run_id == AssessmentRun.id,
    ).where(AssessmentRun.id == run_id, AssessmentRun.learner_id == learner_id,
            AssessmentTask.skill_id == "writing")).one_or_none()
    if row is None:
        raise HTTPException(404, "Assessment run was not found.")
    run, task = row
    if db.get_bind().dialect.name != "sqlite" and write:
        db.execute(select(AssessmentTask.id).where(AssessmentTask.id == task.id).with_for_update())
        db.refresh(task)
    if task.content_version is None:
        if run.assessment_version != "initial-v2" or task.status != "not_started":
            raise HTTPException(409, "This assessment has no pinned Writing version and cannot safely enable or restore this task; start a new initial-v2 assessment.")
    elif task.content_version not in content.BY_VERSION:
        raise HTTPException(409, "The pinned Writing task version is unavailable.")
    return run, task


def _check_state(db: Session, task: AssessmentTask) -> tuple[AssessmentWritingDraft | None, AssessmentWritingSubmission | None]:
    # Read task status, draft and formal evidence from the same SQL snapshot.
    row = db.execute(
        select(AssessmentTask, AssessmentWritingDraft, AssessmentWritingSubmission)
        .select_from(AssessmentTask)
        .outerjoin(AssessmentWritingDraft, AssessmentWritingDraft.assessment_task_id == AssessmentTask.id)
        .outerjoin(AssessmentWritingSubmission, AssessmentWritingSubmission.assessment_task_id == AssessmentTask.id)
        .where(AssessmentTask.id == task.id)
        .execution_options(populate_existing=True)
    ).one_or_none()
    if row is None:
        raise HTTPException(409, "The Writing task is no longer available.")
    task, draft, submission = row
    assignment = content.BY_VERSION.get(task.content_version)
    if task.status == "not_started":
        if assignment or draft or submission or task.evidence_reference or task.evidence_source:
            raise HTTPException(409, "Unstarted Writing task contains unexpected saved state.")
    elif task.status == "in_progress":
        if assignment is None or draft is None or submission or task.evidence_reference or task.evidence_source:
            raise HTTPException(409, "Writing draft state cannot be safely restored.")
    elif task.status == "completed":
        if (assignment is None or draft is None or submission is None or task.evidence_source != content.SUBMISSION_SOURCE
                or task.evidence_reference != submission.id
                or submission.task_version != task.content_version
                or submission.prompt_id != assignment.prompt["prompt_id"]
                or submission.prompt_version != assignment.prompt["prompt_version"]
                or draft.version != submission.draft_version + 1 or draft.body != submission.body
                or sha256(submission.body.encode("utf-8")).hexdigest() != submission.body_sha256):
            raise HTTPException(409, "Completed Writing evidence is missing or inconsistent and cannot be safely restored.")
    else:
        raise HTTPException(409, "Writing task is in an unsupported state.")
    return draft, submission


def _submission_view(submission: AssessmentWritingSubmission | None) -> dict | None:
    if submission is None:
        return None
    submitted = submission.submitted_at
    if submitted.tzinfo is None:
        submitted = submitted.replace(tzinfo=timezone.utc)
    return {
        "submission_id": submission.id,
        "task_version": submission.task_version,
        "prompt_id": submission.prompt_id,
        "prompt_version": submission.prompt_version,
        "draft_version": submission.draft_version,
        "body": submission.body,
        "body_sha256": submission.body_sha256,
        "word_count": submission.word_count,
        "paragraph_count": submission.paragraph_count,
        "submitted_at": submitted,
        "evidence_type": "assessment_activity",
        "source": content.SUBMISSION_SOURCE,
        "evaluation_status": "not_assessed",
        "semantic_quality": "not_assessed",
        "ability_evidence_valid": False,
    }


def _view(db: Session, run: AssessmentRun, task: AssessmentTask) -> dict:
    draft, submission = _check_state(db, task)
    assignment = content.BY_VERSION.get(task.content_version)
    updated = draft.updated_at if draft else None
    if updated and updated.tzinfo is None:
        updated = updated.replace(tzinfo=timezone.utc)
    return {
        "assessment_run_id": run.id,
        "learner_id": run.learner_id,
        "assessment_version": run.assessment_version,
        "skill_id": "writing",
        "task_status": task.status,
        "task_id": assignment.prompt["task_id"] if assignment else None,
        "task_version": task.content_version,
        "prompt": assignment.prompt if assignment else None,
        "draft": {"body": draft.body, "version": draft.version, "updated_at": updated} if draft else None,
        "submission": _submission_view(submission),
        "evidence_source": task.evidence_source,
        "evidence_reference": task.evidence_reference,
        "limitations": (
            ["图表核对只比较指定数据点、年份和变化方向，不能确定整体任务完成度或 IELTS 写作分数。"]
            if assignment and assignment.prompt.get("chart") else content.LIMITATIONS
        ),
    }


@router.get("")
def get_writing(run_id: str, learner_id: Learner = "default_learner", db: Session = Depends(get_db)) -> dict:
    run, task = _owned(db, run_id, learner_id)
    return _view(db, run, task)


@router.get("/diagnostic")
def get_writing_diagnostic(
    run_id: str,
    response: Response,
    learner_id: Learner = "default_learner",
    db: Session = Depends(get_db),
) -> WritingDiagnosticResult:
    """Derive evidence from the owned, digest-verified formal submission."""
    _, snapshot = _owned_diagnostic_snapshot(db, run_id, learner_id)
    response.headers["Cache-Control"] = "no-store"
    return snapshot


def _owned_diagnostic_snapshot(
    db: Session, run_id: str, learner_id: str, *, write: bool = False,
) -> tuple[str, WritingDiagnosticResult]:
    _, task = _owned(db, run_id, learner_id, write=write)
    _, submission = _check_state(db, task)
    if submission is None:
        raise HTTPException(409, "Submit the Writing task before requesting diagnostic evidence.")
    assignment = content.BY_VERSION[submission.task_version]
    chart = assignment.prompt.get("chart")
    return task.id, build_writing_diagnostic(
        submission, prompt=assignment.prompt["text"], instructions=assignment.prompt["instructions"],
        response_focus=assignment.response_focus, chart=WritingChart.model_validate(chart) if chart else None,
    )


def _writing_agent(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    provider: ModelProvider = Depends(get_model_provider),
) -> WritingAgentService:
    return WritingAgentService(db, settings, provider)


@router.get("/diagnostic/session")
def get_diagnostic_session(
    run_id: str, response: Response, learner_id: Learner = "default_learner",
    agent: WritingAgentService = Depends(_writing_agent),
) -> WritingAgentSessionView:
    _, snapshot = _owned_diagnostic_snapshot(agent.db, run_id, learner_id)
    response.headers["Cache-Control"] = "no-store"
    try:
        return agent.read(snapshot)
    except WritingDiagnosticConflict as exc:
        raise HTTPException(409, str(exc)) from exc


def _advance_diagnostic(
    run_id: str, learner_id: str, payload: DiagnosticStartInput, agent: WritingAgentService,
) -> WritingAgentSessionView:
    task_id, snapshot = _owned_diagnostic_snapshot(agent.db, run_id, learner_id, write=True)
    answer = payload if isinstance(payload, DiagnosticAnswerInput) else None
    try:
        return agent.advance(
            snapshot, task_id=task_id, key=payload.idempotency_key, allow_model=payload.allow_model,
            recover_decision_id=payload.recover_decision_id,
            question_id=answer.question_id if answer else None, answer_body=answer.body if answer else None,
        )
    except WritingDiagnosticConflict as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/diagnostic/start")
def start_diagnostic(
    run_id: str, payload: DiagnosticStartInput, response: Response, learner_id: Learner = "default_learner",
    agent: WritingAgentService = Depends(_writing_agent),
) -> WritingAgentSessionView:
    response.headers["Cache-Control"] = "no-store"
    return _advance_diagnostic(run_id, learner_id, payload, agent)


@router.post("/diagnostic/answer")
def answer_diagnostic(
    run_id: str, payload: DiagnosticAnswerInput, response: Response, learner_id: Learner = "default_learner",
    agent: WritingAgentService = Depends(_writing_agent),
) -> WritingAgentSessionView:
    response.headers["Cache-Control"] = "no-store"
    return _advance_diagnostic(run_id, learner_id, payload, agent)


def _practice(db: Session, run_id: str, learner_id: str, *, write: bool = False) -> WritingPracticeService:
    _, snapshot = _owned_diagnostic_snapshot(db, run_id, learner_id, write=write)
    return WritingPracticeService(db, snapshot)


@router.get("/training")
def get_training(
    run_id: str, response: Response, learner_id: Learner = "default_learner",
    db: Session = Depends(get_db),
) -> WritingPracticeView | None:
    response.headers["Cache-Control"] = "no-store"
    try:
        return _practice(db, run_id, learner_id).read()
    except WritingPracticeConflict as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/training/start")
def start_training(
    run_id: str, response: Response, learner_id: Learner = "default_learner",
    db: Session = Depends(get_db),
) -> WritingPracticeView:
    response.headers["Cache-Control"] = "no-store"
    try:
        result = _practice(db, run_id, learner_id, write=True).start()
        db.commit()
        return result
    except WritingPracticeConflict as exc:
        raise HTTPException(409, str(exc)) from exc


@router.put("/training/draft")
def save_training_draft(
    run_id: str, payload: PracticeDraftInput, response: Response, learner_id: Learner = "default_learner",
    db: Session = Depends(get_db),
) -> WritingPracticeView:
    response.headers["Cache-Control"] = "no-store"
    try:
        result = _practice(db, run_id, learner_id, write=True).save_draft(payload.body, payload.version)
        db.commit()
        return result
    except WritingPracticeConflict as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/training/submit")
def submit_training(
    run_id: str, payload: PracticeSubmitInput, response: Response, learner_id: Learner = "default_learner",
    db: Session = Depends(get_db),
) -> WritingPracticeView:
    response.headers["Cache-Control"] = "no-store"
    try:
        result = _practice(db, run_id, learner_id, write=True).submit(payload.body, payload.version, payload.idempotency_key)
        db.commit()
        return result
    except WritingPracticeConflict as exc:
        raise HTTPException(409, str(exc)) from exc


@contextmanager
def _transfer(
    db: Session, run_id: str, learner_id: str, *, write: bool = False,
) -> Iterator[WritingTransferService]:
    run, task = _owned(db, run_id, learner_id, write=write)
    _, submission = _check_state(db, task)
    if submission is None:
        raise HTTPException(409, "Submit the initial Writing task before opening transfer.")
    try:
        yield WritingTransferService(db, submission, run.learner_id)
        if write:
            db.commit()
    except WritingTransferConflict as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/transfer")
def get_transfer(
    run_id: str, response: Response, learner_id: Learner = "default_learner",
    db: Session = Depends(get_db),
) -> WritingTransferView | None:
    response.headers["Cache-Control"] = "no-store"
    with _transfer(db, run_id, learner_id) as service:
        return service.read()


@router.post("/transfer/start")
def start_transfer(
    run_id: str, response: Response, learner_id: Learner = "default_learner",
    db: Session = Depends(get_db),
) -> WritingTransferView:
    response.headers["Cache-Control"] = "no-store"
    with _transfer(db, run_id, learner_id, write=True) as service:
        return service.start()


@router.put("/transfer/draft")
def save_transfer_draft(
    run_id: str, payload: TransferDraftInput, response: Response, learner_id: Learner = "default_learner",
    db: Session = Depends(get_db),
) -> WritingTransferView:
    response.headers["Cache-Control"] = "no-store"
    with _transfer(db, run_id, learner_id, write=True) as service:
        return service.save_draft(payload.body, payload.version)


@router.post("/transfer/submit")
def submit_transfer(
    run_id: str, payload: TransferSubmitInput, response: Response, learner_id: Learner = "default_learner",
    db: Session = Depends(get_db),
) -> WritingTransferView:
    response.headers["Cache-Control"] = "no-store"
    with _transfer(db, run_id, learner_id, write=True) as service:
        return service.submit(payload.body, payload.version, payload.idempotency_key)


def _evaluation(
    run_id: str, learner_id: str, stage: Stage, agent: WritingAgentService, *, write: bool,
) -> EvaluationView:
    db = agent.db
    run, task = _owned(db, run_id, learner_id, write=write)
    _, submission = _check_state(db, task)
    if submission is None:
        raise HTTPException(409, "A formal Writing submission is required.")
    assignment = content.BY_VERSION[submission.task_version]
    if assignment.prompt.get("chart"):
        raise HTTPException(409, "此图表题使用本地图表核对，可在修订和新图作答后查看。")
    snapshot = build_writing_diagnostic(
        submission, prompt=assignment.prompt["text"], instructions=assignment.prompt["instructions"],
        response_focus=assignment.response_focus,
    )
    try:
        practice = WritingPracticeService(db, snapshot).read()
        if practice is None or practice.revision is None:
            raise WritingEvaluationConflict("Formally submit the Writing revision before requesting feedback.")
        plan = practice.plan
        focus = next((item.statement for item in plan.hypotheses if item.id == plan.focus_hypothesis_id), None)
        context = {"training_aspect": plan.aspect, "training_goal": plan.instructions, "candidate_issue": focus}
        if stage == "revision":
            decision = db.get(AssessmentWritingDiagnosticDecision, plan.decision_id)
            if decision is None or decision.submission_id != submission.id or decision.completed_at is None:
                raise WritingEvaluationConflict("The revision's original diagnostic context is missing.")
            source = EvaluationInput(submission.id, stage, {
                "original": SourceText(submission.id, submission.body),
                "revision": SourceText(practice.revision.id, practice.revision.body),
            }, context | {"original_prompt": plan.task_prompt, "learner_reply": decision.answer_body})
        else:
            comparison = WritingTransferService(db, submission, run.learner_id).comparison_context()
            source = EvaluationInput(submission.id, stage, {
                "transfer": SourceText(comparison.transfer.id, comparison.transfer.body),
            }, context | {"material": comparison.task.material, "transfer_prompt": comparison.task.prompt,
                          "material_version": comparison.task.content_version},
                repeated_exposure=comparison.observation.repeated_exposure)
        evaluator = WritingEvaluationService(agent, task.id, source)
        return evaluator.start() if write else evaluator.read()
    except (WritingEvaluationConflict, WritingPracticeConflict, WritingTransferConflict) as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/evaluations/{stage}")
def get_evaluation(
    run_id: str, stage: Stage, response: Response, learner_id: Learner = "default_learner",
    agent: WritingAgentService = Depends(_writing_agent),
) -> EvaluationView:
    response.headers["Cache-Control"] = "no-store"
    return _evaluation(run_id, learner_id, stage, agent, write=False)


@router.post("/evaluations/{stage}")
def evaluate(
    run_id: str, stage: Stage, payload: EvaluationConsent, response: Response,
    learner_id: Learner = "default_learner", agent: WritingAgentService = Depends(_writing_agent),
) -> EvaluationView:
    response.headers["Cache-Control"] = "no-store"
    if not payload.allow_model:
        raise HTTPException(422, "Authorize this stage before requesting model feedback.")
    return _evaluation(run_id, learner_id, stage, agent, write=True)


@router.post("/start")
def start_writing(
    run_id: str, payload: StartInput | None = None, learner_id: Learner = "default_learner",
    db: Session = Depends(get_db),
) -> dict:
    run, task = _owned(db, run_id, learner_id, write=True)
    assignment = content.LEGACY
    if payload is not None:
        assignment = content.STARTABLE_TASKS.get(payload.task_id)
        if assignment is None:
            raise HTTPException(404, "Writing task was not found.")
        if assignment.prompt["prompt_version"] != payload.prompt_version:
            raise HTTPException(409, "The requested Writing prompt version is unavailable.")
    version = assignment.prompt["task_version"]
    if task.status in ("in_progress", "completed"):
        if payload is not None and task.content_version != version:
            raise HTTPException(409, "This record already has a different pinned Writing task.")
        return _view(db, run, task)
    if task.status != "not_started":
        raise HTTPException(409, "Writing task is not startable.")
    _check_state(db, task)
    task.content_version = version
    task.repeated_exposure = db.scalar(select(AssessmentTask.id).join(AssessmentRun).where(
        AssessmentRun.learner_id == run.learner_id,
        AssessmentTask.id != task.id,
        AssessmentTask.skill_id == "writing",
        AssessmentTask.content_version == version,
    ).limit(1)) is not None
    task.status = "in_progress"
    draft = AssessmentWritingDraft(assessment_task_id=task.id, body="", version=0, updated_at=utc_now())
    db.add(draft)
    run.updated_at = utc_now()
    db.commit()
    return _view(db, run, task)


@router.put("/draft")
def save_draft(run_id: str, payload: DraftInput, db: Session = Depends(get_db)) -> dict:
    run, task = _owned(db, run_id, payload.learner_id, write=True)
    _draft, submission = _check_state(db, task)
    if task.status != "in_progress" or submission is not None:
        raise HTTPException(409, "Writing draft is not editable after formal submission.")
    draft = db.get(AssessmentWritingDraft, task.id)
    if payload.version != draft.version:
        raise HTTPException(409, "Writing draft version changed; reload the latest draft before saving.")
    if payload.body != draft.body:
        draft.body = payload.body
        draft.version += 1
        draft.updated_at = utc_now()
        run.updated_at = draft.updated_at
        db.commit()
    else:
        db.rollback()
        draft = db.get(AssessmentWritingDraft, task.id)
    return {"body": draft.body, "version": draft.version, "updated_at": draft.updated_at}


@router.post("/submit")
def submit_writing(run_id: str, payload: SubmitInput, db: Session = Depends(get_db)) -> dict:
    run, task = _owned(db, run_id, payload.learner_id, write=True)
    assignment = content.BY_VERSION.get(task.content_version)
    if (assignment is None or payload.task_version != task.content_version
            or payload.prompt_id != assignment.prompt["prompt_id"]
            or payload.prompt_version != assignment.prompt["prompt_version"]):
        raise HTTPException(409, "Submission does not match this run's pinned Writing task and prompt versions.")
    draft, prior = _check_state(db, task)
    if prior is not None:
        same = (prior.idempotency_key == payload.idempotency_key and prior.body == payload.body
                and prior.draft_version == payload.version and prior.task_version == payload.task_version
                and prior.prompt_id == payload.prompt_id and prior.prompt_version == payload.prompt_version)
        if not same:
            raise HTTPException(409, "Writing task already has a different immutable submission.")
        db.rollback()
        return _view(db, run, task)
    if task.status != "in_progress" or draft is None:
        raise HTTPException(409, "Start the Writing task before submitting.")
    if payload.version != draft.version:
        raise HTTPException(409, "Writing draft version changed; reload before submitting.")
    words = len(WORD.findall(payload.body))
    if words == 0:
        raise HTTPException(422, "Enter some essay text before submitting.")
    now = utc_now()
    draft.body = payload.body
    draft.version += 1
    draft.updated_at = now
    submission = AssessmentWritingSubmission(
        id=new_id("aws"), assessment_task_id=task.id, task_version=payload.task_version, prompt_id=payload.prompt_id,
        prompt_version=payload.prompt_version, draft_version=payload.version, body=payload.body,
        body_sha256=sha256(payload.body.encode("utf-8")).hexdigest(), word_count=words,
        paragraph_count=sum(bool(block.strip()) for block in re.split(r"\n[^\S\n]*\n", payload.body)),
        submitted_at=now, idempotency_key=payload.idempotency_key,
    )
    task.evidence_reference = submission.id
    task.evidence_source = content.SUBMISSION_SOURCE
    task.status = "completed"
    db.add(submission)
    run.updated_at = now
    db.commit()
    return _view(db, run, task)
