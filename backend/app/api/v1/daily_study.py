"""Daily learning plan endpoints backed by A1 execution."""
from fastapi import APIRouter, Depends

from app.api.v1.adaptive_study import get_study
from app.application.adaptive_study import AdaptiveStudy
from app.application.daily_study import DailyStudy, ReplanRequest, TaskRequest

router = APIRouter(prefix="/study-plan", tags=["daily-study"])


@router.get("")
def get_daily_plan(agent: AdaptiveStudy = Depends(get_study)):
    return DailyStudy(agent).view()


@router.post("/replan")
def replan(payload: ReplanRequest, agent: AdaptiveStudy = Depends(get_study)):
    return DailyStudy(agent).replan(payload)


@router.post("/task")
def task_action(payload: TaskRequest, agent: AdaptiveStudy = Depends(get_study)):
    return DailyStudy(agent).command(payload)
