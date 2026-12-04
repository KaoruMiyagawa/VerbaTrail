"""Safe multi-skill action ranking and the model's restricted selection contract."""
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Action = Literal["collect_evidence", "diagnose", "practice", "transfer", "review"]
Skill = Literal["reading", "listening", "writing", "speaking"]
SKILL_LABELS = {"reading": "阅读", "listening": "听力", "writing": "写作", "speaking": "口语"}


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
    goal_reason: str | None = None


class StudyChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_id: str = Field(min_length=1, max_length=64)
    criterion: Literal["due_review", "evidence_gap", "targeted_skill", "time_fit", "continue_task"]


def rank_candidates(candidates: list[StudyCandidate], minutes: int, goal: dict | None,
                    preferred: tuple[str, ...] = (), as_of: date | None = None,
                    evidence: dict[str, set[str]] | None = None) -> list[StudyCandidate]:
    goal = goal or {}
    targets = goal.get("target_skill_bands") or {}
    overall = goal.get("target_overall_band")
    exam_date = goal.get("exam_date")
    exam_near = as_of is not None and exam_date and 0 <= (date.fromisoformat(exam_date) - as_of).days <= 14
    available = []
    for candidate in candidates:
        if candidate.minutes > minutes:
            continue
        explicit = targets.get(candidate.skill)
        target = explicit if explicit is not None else overall
        requested_emphasis = explicit is not None and (overall is None or explicit > overall)
        levels = (evidence or {}).get(candidate.skill, set())
        goal_reason = None
        goal_priority = 0
        if target is not None:
            goal_label = f"{SKILL_LABELS[candidate.skill]}目标" if explicit is not None else "总分目标"
            goal_label += f" Band {target:.1f}"
            if candidate.action == "collect_evidence" and not levels:
                goal_reason = f"结合{goal_label}，先收集该科的有效作答证据。"
                goal_priority = 5
            elif target >= 7 and candidate.action == "transfer" and "independent_transfer" not in levels:
                goal_reason = f"结合{goal_label}，用独立新题核对这项方法能否迁移。"
                goal_priority = 6
            elif requested_emphasis:
                goal_reason = f"{goal_label}是你设置的单科重点。"
        available.append(candidate.model_copy(update={
            "priority": candidate.priority + goal_priority + (8 if requested_emphasis else 0)
            + (12 if candidate.skill in preferred else 0)
            + (12 if exam_near and candidate.action in {"review", "transfer"} else 0),
            "goal_reason": goal_reason,
        }))
    # Tie-breaks depend on the authored task's estimated fit and stable identity.
    return sorted(available, key=lambda candidate: (-candidate.priority, candidate.minutes, candidate.id))
