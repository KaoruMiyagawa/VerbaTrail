"""Safe multi-skill action ranking and the model's restricted selection contract."""
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Action = Literal["collect_evidence", "diagnose", "practice", "transfer", "review"]
Skill = Literal["reading", "listening", "writing", "speaking"]


class StudyCandidate(BaseModel):
    id: str
    skill: Skill
    action: Action
    tool: str
    title: str
    reason: str
    minutes: int
    target: str | None = None
    evidence: list[str] = Field(default_factory=list)
    evidence_notes: dict[str, str] = Field(default_factory=dict)
    priority: int
    source: dict[str, str]


class StudyChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_id: str = Field(min_length=1, max_length=64)
    criterion: Literal["due_review", "evidence_gap", "targeted_skill", "time_fit", "continue_task"]


def rank_candidates(candidates: list[StudyCandidate], minutes: int, goal: dict | None,
                    preferred: tuple[str, ...] = (), as_of: date | None = None) -> list[StudyCandidate]:
    goal = goal or {}
    targets = goal.get("target_skill_bands") or {}
    overall = goal.get("target_overall_band")
    exam_date = goal.get("exam_date")
    exam_near = as_of is not None and exam_date and 0 <= (date.fromisoformat(exam_date) - as_of).days <= 14
    available = []
    for candidate in candidates:
        if candidate.minutes > minutes:
            continue
        target = targets.get(candidate.skill)
        requested_emphasis = target is not None and (overall is None or target > overall)
        available.append(candidate.model_copy(update={
            "priority": candidate.priority + (8 if requested_emphasis else 0)
            + (12 if candidate.skill in preferred else 0)
            + (12 if exam_near and candidate.action in {"review", "transfer"} else 0),
        }))
    # Tie-breaks depend on the authored task's estimated fit and stable identity.
    return sorted(available, key=lambda candidate: (-candidate.priority, candidate.minutes, candidate.id))
