"""Project calendar days from saved learner work, including work outside the daily plan."""

from datetime import date, timedelta, timezone

from sqlalchemy import select, union
from sqlalchemy.orm import Session

from app.application.reading_listening_memory import LISTENING_ANSWERED, READING_ANSWERED
from app.persistence.models import (
    AssessmentRun, AssessmentTask, AssessmentWritingDiagnosticDecision, AssessmentWritingPractice,
    AssessmentWritingPracticeRevision, AssessmentWritingSubmission, AssessmentWritingTransfer,
    AssessmentWritingTransferResponse, Attempt, DecisionEvent, LearningSession, ReviewItem,
    SkillReview, SpeakingAssessmentRecording, SpeakingPractice, WritingRevision,
)


def study_check_in_days(db: Session, learner_id: str, utc_offset_minutes: int) -> list[date]:
    owned = LearningSession.learner_id == learner_id
    assessment_owned = AssessmentRun.learner_id == learner_id
    submissions = union(
        select(Attempt.submitted_at).join(LearningSession, LearningSession.id == Attempt.session_id).where(owned),
        select(DecisionEvent.created_at).join(LearningSession, LearningSession.id == DecisionEvent.session_id).where(
            owned, DecisionEvent.event_type.in_((LISTENING_ANSWERED, READING_ANSWERED))),
        select(WritingRevision.submitted_at).join(LearningSession, LearningSession.id == WritingRevision.session_id)
        .where(owned),
        select(SpeakingPractice.completed_at).join(LearningSession, LearningSession.id == SpeakingPractice.session_id)
        .where(owned),
        select(SpeakingAssessmentRecording.registered_at).join(AssessmentTask).join(AssessmentRun).where(
            assessment_owned, AssessmentTask.status == "completed"),
        select(AssessmentWritingSubmission.submitted_at).join(AssessmentTask).join(AssessmentRun).where(
            assessment_owned, AssessmentTask.status == "completed"),
        select(AssessmentWritingDiagnosticDecision.created_at).join(AssessmentWritingSubmission)
        .join(AssessmentTask).join(AssessmentRun).where(
            assessment_owned, AssessmentWritingDiagnosticDecision.phase == "followup"),
        select(AssessmentWritingPracticeRevision.submitted_at).join(AssessmentWritingPractice)
        .join(AssessmentWritingSubmission).join(AssessmentTask).join(AssessmentRun).where(assessment_owned),
        select(AssessmentWritingTransferResponse.submitted_at).join(AssessmentWritingTransfer)
        .where(AssessmentWritingTransfer.learner_id == learner_id),
        select(ReviewItem.completed_at).where(
            ReviewItem.learner_id == learner_id, ReviewItem.status == "completed"),
        select(SkillReview.remediation_at).where(SkillReview.learner_id == learner_id),
    )
    zone = timezone(timedelta(minutes=utc_offset_minutes))
    return sorted({
        (stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)).astimezone(zone).date()
        for stamp in db.scalars(submissions) if stamp is not None
    })
