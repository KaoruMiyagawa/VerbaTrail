"""API router for spaced review tasks."""

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from app.api.v1.dependencies import get_learning_service
from app.api.v1.schemas import CompleteReviewRequest, ReviewItemResponse
from app.application.learning_service import LearningAppService
from app.application.cross_skill_review import CrossSkillReview, ReviewAnswer, SpeakingSignal

router = APIRouter(tags=["reviews"])


class PlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    speaking: list[SpeakingSignal] = Field(default_factory=list, max_length=500)


@router.post("/reviews/plan", response_model=list[ReviewItemResponse])
def plan_reviews(
    payload: PlanRequest,
    learner_id: str = Query(default="default_learner", min_length=1, max_length=64),
    service: LearningAppService = Depends(get_learning_service),
) -> list[ReviewItemResponse]:
    CrossSkillReview(service).plan(learner_id, payload.speaking)
    return service.list_reviews(learner_id)


@router.post("/reviews/{review_id}/answer", response_model=ReviewItemResponse)
def answer_independent_review(
    review_id: str, payload: ReviewAnswer,
    learner_id: str = Query(default="default_learner", min_length=1, max_length=64),
    service: LearningAppService = Depends(get_learning_service),
) -> ReviewItemResponse:
    return CrossSkillReview(service).submit(review_id, learner_id, payload)


@router.post("/reviews/{review_id}/practice", response_model=ReviewItemResponse)
def practice_after_review(
    review_id: str, payload: ReviewAnswer,
    learner_id: str = Query(default="default_learner", min_length=1, max_length=64),
    service: LearningAppService = Depends(get_learning_service),
) -> ReviewItemResponse:
    return CrossSkillReview(service).practice(review_id, learner_id, payload)


@router.get(
    "/reviews",
    response_model=list[ReviewItemResponse],
    summary="List scheduled review items",
)
def list_reviews(
    learner_id: str = Query(default="default_learner", description="Learner ID filter."),
    review_status: str = Query(default="pending", alias="status", description="Status filter ('pending' or 'completed')."),
    service: LearningAppService = Depends(get_learning_service),
) -> list[ReviewItemResponse]:
    """Retrieve scheduled review tasks triggered by failed attempts or diagnosis degradations."""
    return service.list_reviews(learner_id=learner_id, status=review_status)


@router.get(
    "/reviews/{review_id}",
    response_model=ReviewItemResponse,
    summary="Get review task and resume its assigned question",
)
def get_review(
    review_id: str,
    learner_id: str = Query(default="default_learner"),
    service: LearningAppService = Depends(get_learning_service),
) -> ReviewItemResponse:
    return service.get_review(review_id, learner_id)


@router.post(
    "/reviews/{review_id}/start",
    response_model=ReviewItemResponse,
    summary="Dispatch an eligible question for a due review task",
)
def start_review(
    review_id: str,
    learner_id: str = Query(default="default_learner"),
    service: LearningAppService = Depends(get_learning_service),
) -> ReviewItemResponse:
    return service.start_review(review_id, learner_id)


@router.post(
    "/reviews/{review_id}/complete",
    response_model=ReviewItemResponse,
    summary="Complete a scheduled review task",
)
def complete_review(
    review_id: str,
    payload: CompleteReviewRequest | None = None,
    service: LearningAppService = Depends(get_learning_service),
) -> ReviewItemResponse:
    """Mark a scheduled review task as completed, recording optional tutor/learner review notes."""
    review_notes = payload.review_notes if payload else None
    return service.complete_review(review_id, review_notes=review_notes)
