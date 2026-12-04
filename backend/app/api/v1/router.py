"""Root router for /api/v1 endpoints."""

from fastapi import APIRouter

from app.api.v1.adaptive_study import router as adaptive_study_router
from app.api.v1.daily_study import router as daily_study_router
from app.api.v1.diagnoses import router as diagnoses_router
from app.api.v1.exams import router as exams_router
from app.api.v1.listening import router as listening_router
from app.api.v1.listening_tutorial import router as listening_tutorial_router
from app.api.v1.health import router as health_router
from app.api.v1.profile import router as profile_router
from app.api.v1.reviews import router as reviews_router
from app.api.v1.sessions import router as sessions_router
from app.api.v1.topics import router as topics_router
from app.api.v1.writing import router as writing_router
from app.api.v1.speaking import router as speaking_router

from app.api.v1.learner_model import router as learner_model_router
from app.api.v1.assessment_runs import router as assessment_runs_router
from app.api.v1.assessment_reading import router as assessment_reading_router
from app.api.v1.assessment_listening import router as assessment_listening_router
from app.api.v1.assessment_speaking import router as assessment_speaking_router
from app.api.v1.assessment_writing import router as assessment_writing_router
from app.api.v1.reading_practice import router as reading_practice_router
from app.api.v1.model_settings import router as model_settings_router

api_v1_router = APIRouter()
api_v1_router.include_router(model_settings_router)
api_v1_router.include_router(adaptive_study_router)
api_v1_router.include_router(daily_study_router)
api_v1_router.include_router(assessment_runs_router)
api_v1_router.include_router(assessment_reading_router)
api_v1_router.include_router(assessment_listening_router)
api_v1_router.include_router(assessment_speaking_router)
api_v1_router.include_router(assessment_writing_router)
api_v1_router.include_router(reading_practice_router)
api_v1_router.include_router(learner_model_router)
api_v1_router.include_router(health_router)
api_v1_router.include_router(topics_router)
api_v1_router.include_router(sessions_router)
api_v1_router.include_router(diagnoses_router)
api_v1_router.include_router(reviews_router)
api_v1_router.include_router(profile_router)
api_v1_router.include_router(exams_router)
api_v1_router.include_router(listening_router)
api_v1_router.include_router(listening_tutorial_router)
api_v1_router.include_router(writing_router)
api_v1_router.include_router(speaking_router)
