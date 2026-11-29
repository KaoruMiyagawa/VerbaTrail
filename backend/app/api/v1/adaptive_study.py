"""Adaptive study endpoints accept candidate identities, never tool payloads."""
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from app.api.v1.dependencies import get_learning_service, get_model_provider
from app.application.adaptive_study import AdaptiveStudy, DecideRequest, LocalState, StartRequest, StudyDecisionView
from app.application.learning_service import LearningAppService
from app.config import Settings, get_settings
from app.model_provider import ModelProvider

router = APIRouter(prefix="/study-agent/decisions", tags=["adaptive-study"])
Learner = Annotated[str, Query(min_length=1, max_length=64)]


def get_study(response: Response, learner_id: Learner = "default_learner",
              service: LearningAppService = Depends(get_learning_service),
              settings: Settings = Depends(get_settings),
              provider: ModelProvider = Depends(get_model_provider)):
    response.headers["Cache-Control"] = "no-store"
    return AdaptiveStudy(service, settings, provider, learner_id)


@router.get("", response_model=list[StudyDecisionView])
def history(study: AdaptiveStudy = Depends(get_study)):
    return study.history()


@router.post("", response_model=StudyDecisionView)
def decide(payload: DecideRequest, study: AdaptiveStudy = Depends(get_study)):
    return study.decide(payload)


@router.post("/{decision_id}/start", response_model=StudyDecisionView)
def start(decision_id: str, payload: StartRequest, study: AdaptiveStudy = Depends(get_study)):
    return study.start(decision_id, payload)


@router.post("/{decision_id}/sync", response_model=StudyDecisionView)
def sync(decision_id: str, payload: LocalState, study: AdaptiveStudy = Depends(get_study)):
    return study.sync(decision_id, payload)


@router.post("/{decision_id}/skip", response_model=StudyDecisionView)
def skip(decision_id: str, study: AdaptiveStudy = Depends(get_study)):
    return study.skip(decision_id)
