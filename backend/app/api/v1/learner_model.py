"""Read-only projection of existing learning records; no inferred band scores."""
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.dependencies import get_db
from app.application.evidence_validity import evidence_status
from app.application.cross_skill_review import review_memory
from app.application.learning_memory import (
    CrossSkillHypothesis, ErrorMemory, MemoryBuilder, attach_validity_history, cross_skill_hypotheses,
)
from app.application.reading_listening_memory import listening_memory, reading_memory
from app.application.writing_memory import writing_memory
from app.content.speaking_initial_assessment import RECORDING_SOURCE, TASK_VERSION
from app.content.writing_initial_assessment import SUBMISSION_SOURCE as WRITING_SUBMISSION_SOURCE
from app.persistence.models import (AssessmentRun, AssessmentTask, Attempt, ExamPreparationProfile,
    KnowledgeTopic, LearningSession, ReadingGroupVersion, ReviewItem, SpeakingAssessmentRecording,
    SpeakingPractice, WritingDraft, WritingRevision, AssessmentWritingSubmission)

router = APIRouter(tags=["learner-model"])


class Evidence(BaseModel):
    learner_id: str
    language_code: Literal['en'] = 'en'
    skill_id: str
    competency_id: str
    assessment_status: Literal['not_assessed', 'observed']
    evidence_type: str
    evidence_source: str
    evidence_reference: str
    evidence_validity: str
    evaluation_method: str
    evaluation_rule_version: str | None = None
    content_version: str | None
    observed_at: datetime
    observation: str
    limitations: list[str]

    @field_validator('observed_at')
    @classmethod
    def normalize_utc(cls, value: datetime) -> datetime:
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


class Skill(BaseModel):
    skill_id: str
    assessment_status: Literal['not_assessed', 'observed']
    has_learning_record: bool
    evidence_levels: list[str]
    evidence: list[Evidence]
    limitations: list[str]


class LearnerModel(BaseModel):
    contract_version: Literal['1.0'] = '1.0'
    learner_id: str
    language_code: Literal['en'] = 'en'
    skills: list[Skill]
    learning_goal: dict[str, Any] | None
    error_memory: list[ErrorMemory]
    cross_skill_hypotheses: list[CrossSkillHypothesis]


LIMITS = {
    'listening': ['仅反映具体练习的客观作答，不能推断整体听力水平或 IELTS 分数。'],
    'reading': ['作答、独立迁移及延迟复习只反映相应题目，不代表整体阅读水平或永久掌握。旧版 Reading 初始评估 v1 的正确项全部位于第一选项，保留为历史记录但不作为无偏能力证据。'],
    'writing': ['字数和修订行为不评价写作语义质量；写作水平未评估。'],
    'speaking': ['自查由学习者提供，并非系统语音检测；口语水平未评估。',
                 '初始评估只登记客户端申报的录音元数据，服务器无法验证录音是否存在，也无法确认本机录音是否仍可用。'],
}


@router.get('/learner-model', response_model=LearnerModel)
def learner_model(response: Response, learner_id: str = Query(default='default_learner', min_length=1, max_length=64),
                  db: Session = Depends(get_db)) -> LearnerModel:
    response.headers['Cache-Control'] = 'no-store'
    sessions = db.execute(select(LearningSession, KnowledgeTopic).join(KnowledgeTopic).where(
        LearningSession.learner_id == learner_id)).all()
    by_skill: dict[str, list[LearningSession]] = {k: [] for k in LIMITS}
    for session, topic in sessions:
        domain = topic.domain_code
        skill = domain.removeprefix('ielts_') if domain in ('ielts_listening', 'ielts_writing', 'ielts_speaking') else ('reading' if domain in ('ielts_academic', 'ielts_general_training') else None)
        if skill:
            by_skill[skill].append(session)
    result = []
    memory = MemoryBuilder()
    for skill in ('listening', 'speaking', 'reading', 'writing'):
        records: list[Evidence] = []
        ids = [s.id for s in by_skill[skill]]
        def add(**kwargs: Any) -> None:
            records.append(Evidence(learner_id=learner_id, skill_id=skill, limitations=LIMITS[skill], **kwargs))
        if ids and skill in ('reading', 'listening'):
            attempts = db.scalars(select(Attempt).where(Attempt.session_id.in_(ids)).order_by(Attempt.submitted_at)).all()
            if skill == 'reading':
                reading_memory(db, memory, learner_id, attempts)
            else:
                listening_memory(db, memory, attempts)
            reviews = db.scalars(select(ReviewItem).where(ReviewItem.learner_id == learner_id, ReviewItem.attempt_id.in_([a.id for a in attempts]))).all() if attempts else []
            review_by_attempt = {r.attempt_id: r for r in reviews}
            for a in attempts:
                if skill == 'listening' and (a.item_evaluation_json or {}).get('evaluation_source') != 'rule_check':
                    continue
                valid = evidence_status(db, 'attempt', a.id)
                review = review_by_attempt.get(a.id)
                if review and evidence_status(db, 'review_item', review.id) != 'eligible':
                    valid = evidence_status(db, 'review_item', review.id)
                assessment = a.question_snapshot_json.get('assessment_type') in ('initial_reading', 'initial_listening')
                repeated = bool(a.question_snapshot_json.get('repeated_exposure'))
                content_version = a.question_snapshot_json.get('content_version')
                position_biased = assessment and content_version == 'reading-initial-community-garden-v1'
                kind = ('legacy_assessment_position_biased' if position_biased else
                        'repeated_assessment' if repeated else 'initial_assessment') if assessment else 'practice_performance'
                if skill == 'reading' and a.attempt_role == 'transfer_check': kind = 'independent_transfer'
                if skill == 'reading' and a.attempt_role == 'review' and review and review.retention_eligible and review.retention_verified: kind = 'delayed_review'
                # A review without verified scheduling is merely a practice observation.
                version = db.get(ReadingGroupVersion, a.group_version_id) if a.group_version_id else None
                evaluated = a.evaluation_status == 'evaluated' and a.is_correct is not None
                add(competency_id=a.question_snapshot_json.get('competency_id') or a.question.topic_id, assessment_status='observed' if evaluated and a.is_correct is True and valid == 'eligible' and not repeated and not position_biased else 'not_assessed',
                    evidence_type=kind, evidence_source='attempt', evidence_reference=a.id, evidence_validity=valid,
                    evaluation_method='rule_check' if evaluated else 'not_evaluated', evaluation_rule_version=a.evaluation_rule_version,
                    content_version=version.content_version if version else a.question_snapshot_json.get('content_version') or str(a.question_version),
                    observed_at=a.submitted_at,
                    observation=(('旧版 v1 正确项均位于第一选项；固定选择首项可得满分，不作为无偏能力证据。' if position_biased else '') +
                                 (('正确' if a.is_correct else '错误') if evaluated else '作答尚未评价')))
        if ids and skill == 'writing':
            drafts = db.scalars(select(WritingDraft).where(WritingDraft.session_id.in_(ids))).all()
            for d in drafts:
                if d.body:
                    add(competency_id='writing_expression', assessment_status='not_assessed', evidence_type='practice_activity', evidence_source='writing_draft', evidence_reference=d.session_id, evidence_validity='not_evaluated', evaluation_method='activity_record', content_version=d.task_snapshot.get('version'), observed_at=d.updated_at, observation='已保存写作草稿')
                revisions = db.scalars(select(WritingRevision).where(WritingRevision.session_id == d.session_id).order_by(WritingRevision.number)).all()
                for rev in revisions:
                    add(competency_id='writing_expression', assessment_status='not_assessed', evidence_type='practice_activity', evidence_source='writing_revision', evidence_reference=rev.id, evidence_validity='not_evaluated', evaluation_method='deterministic_text_metrics', content_version=d.task_snapshot.get('version'), observed_at=rev.submitted_at, observation=f"第 {rev.number} 次提交，{rev.feedback.get('word_count', 0)} 词" + ('，基于前次修订' if rev.source_revision_id else ''))
        if skill == 'writing':
            submissions = db.execute(
                select(AssessmentWritingSubmission, AssessmentTask)
                .join(AssessmentTask, AssessmentTask.id == AssessmentWritingSubmission.assessment_task_id)
                .join(AssessmentRun, AssessmentRun.id == AssessmentTask.run_id)
                .where(AssessmentRun.learner_id == learner_id,
                       AssessmentTask.skill_id == 'writing',
                       AssessmentTask.status == 'completed',
                       AssessmentTask.evidence_source == WRITING_SUBMISSION_SOURCE,
                       AssessmentTask.evidence_reference == AssessmentWritingSubmission.id)
                .order_by(AssessmentWritingSubmission.submitted_at)
            ).all()
            for submission, task in submissions:
                add(competency_id='writing_expression', assessment_status='not_assessed',
                    evidence_type='assessment_activity', evidence_source=WRITING_SUBMISSION_SOURCE,
                    evidence_reference=submission.id, evidence_validity='not_evaluated',
                    evaluation_method='deterministic_text_metrics', content_version=submission.task_version,
                    observed_at=submission.submitted_at,
                    observation=(f"已采集初始评估原始文本（{submission.word_count} 词，"
                                 f"{submission.paragraph_count} 段）；semantic_quality: not_assessed；"
                                 "不构成写作能力证据。"))
        if ids and skill == 'speaking':
            practices = db.scalars(select(SpeakingPractice).where(SpeakingPractice.session_id.in_(ids)).order_by(SpeakingPractice.completed_at)).all()
            for p in practices:
                add(competency_id='speaking_expression', assessment_status='not_assessed', evidence_type='practice_activity', evidence_source='speaking_practice', evidence_reference=p.recording_id, evidence_validity='not_evaluated', evaluation_method='learner_self_check', content_version=p.prompt_version, observed_at=p.completed_at, observation=f'录音练习 {p.duration_seconds:g} 秒；用户自查 {len(p.self_check)} 项')
        if skill == 'speaking':
            registrations = db.execute(
                select(SpeakingAssessmentRecording, AssessmentTask)
                .join(AssessmentTask, AssessmentTask.id == SpeakingAssessmentRecording.assessment_task_id)
                .join(AssessmentRun, AssessmentRun.id == AssessmentTask.run_id)
                .where(
                    AssessmentRun.learner_id == learner_id,
                    AssessmentTask.skill_id == 'speaking',
                    AssessmentTask.status == 'completed',
                    AssessmentTask.content_version == TASK_VERSION,
                    AssessmentTask.evidence_source == RECORDING_SOURCE,
                    AssessmentTask.evidence_reference == SpeakingAssessmentRecording.recording_id,
                )
                .order_by(SpeakingAssessmentRecording.registered_at)
            ).all()
            for recording, task in registrations:
                add(
                    competency_id='speaking_expression', assessment_status='not_assessed',
                    evidence_type='assessment_activity', evidence_source=RECORDING_SOURCE,
                    evidence_reference=recording.recording_id, evidence_validity='not_evaluated',
                    evaluation_method='client_reported_metadata', content_version=task.content_version,
                    observed_at=recording.registered_at,
                    observation='已登记口语初始任务的客户端录音元数据，语音未核验。'
                                + ('同一学习者此前已开始过相同版本的任务。' if task.repeated_exposure else ''),
                )
        levels = []
        if any(e.evidence_type == 'practice_activity' for e in records): levels.append('practice_activity')
        for level in ('practice_performance', 'initial_assessment', 'independent_transfer', 'delayed_review'):
            if any(e.evidence_type == level and e.assessment_status == 'observed' for e in records): levels.append(level)
        result.append(Skill(skill_id=skill, assessment_status='observed' if any(e.assessment_status == 'observed' for e in records) else 'not_assessed', has_learning_record=bool(ids or records), evidence_levels=levels, evidence=records, limitations=LIMITS[skill]))
    goal = db.get(ExamPreparationProfile, learner_id)
    writing_memory(db, memory, learner_id)
    review_memory(db, memory, learner_id)
    history = memory.build()
    attach_validity_history(db, history)
    return LearnerModel(learner_id=learner_id, skills=result, learning_goal={
        'exam_variant': goal.exam_variant, 'goal_type': goal.goal_type,
        'target_overall_band': goal.target_overall_band, 'target_skill_bands': goal.target_skill_bands,
        'target_outcome': goal.target_outcome, 'exam_date': goal.exam_date.isoformat() if goal.exam_date else None,
    } if goal else None, error_memory=history, cross_skill_hypotheses=cross_skill_hypotheses(history))
