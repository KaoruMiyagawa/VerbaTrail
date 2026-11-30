"""Compose daily budgets around A1 decisions and exact task results."""
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from app.application.adaptive_study import AdaptiveStudy, DecideRequest, LocalState, SpeakingSignal, StartRequest, StudyDecisionView
from app.application.cross_skill_review import CrossSkillReview
from app.decision.adaptive_study import Skill, StudyCandidate
from app.persistence.models import AdaptiveStudyDecision, DailyStudyPlan, DailyStudyTask, StudyPlanPreference

OPEN = {"assigning", "active", "paused"}
SPLITTABLE = {"writing_practice", "writing_guided", "reading_article", "assessment_resume"}
PULSE_LIMIT_SECONDS = 18


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    daily_minutes: int = Field(default=15, ge=0, le=120, strict=True)
    preferred_skills: list[Skill] = Field(default_factory=list, max_length=4)
    utc_offset_minutes: int = Field(default=480, ge=-840, le=840, strict=True)
    allow_model: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def skills_are_unique(self):
        if len(set(self.preferred_skills)) != len(self.preferred_skills):
            raise ValueError("Each preferred skill may be entered once")
        return self


class ReplanRequest(LocalState):
    preferences: Preferences | None = None
    client_offset_minutes: int | None = Field(default=None, ge=-840, le=840, strict=True)
    review_signals: list[SpeakingSignal] = Field(default_factory=list, max_length=250)


class TaskRequest(ReplanRequest):
    action: Literal["start", "skip", "resume", "pause", "pulse"]
    plan_id: int | None = None
    candidate_id: str | None = Field(default=None, min_length=1, max_length=64)
    task_id: str | None = Field(default=None, max_length=64)
    foreground: bool = Field(default=True, strict=True)

    @model_validator(mode="after")
    def exact_identity(self):
        if self.action == "start":
            if self.plan_id is None or self.task_id is not None:
                raise ValueError("Provide the current plan")
        elif self.action == "skip" and self.task_id is None:
            if self.plan_id is None or self.candidate_id is None:
                raise ValueError("Provide the current plan and candidate to skip")
        elif not self.task_id or self.plan_id is not None or self.candidate_id is not None:
            raise ValueError("Provide the active task")
        if self.preferences is not None:
            raise ValueError("Edit preferences through the replan endpoint")
        return self


def task_identity(candidate):
    if candidate.tool == "listening_practice":
        return sha256(f"listening:{candidate.source['lesson_id']}:{candidate.source['version']}".encode()).hexdigest()
    return candidate.id


class DailyStudy:
    def __init__(self, agent: AdaptiveStudy):
        self.agent = agent
        self.service, self.db, self.learner = agent.service, agent.db, agent.learner

    def _pref(self):
        return self.db.get(StudyPlanPreference, self.learner, populate_existing=True)

    def _time(self, preferences):
        zone = timezone(timedelta(minutes=preferences.utc_offset_minutes))
        now = self.service._now().astimezone(zone)
        return now, now.date().isoformat()

    def _plans(self):
        return select(DailyStudyPlan).where(DailyStudyPlan.learner_id == self.learner).order_by(DailyStudyPlan.id.desc())

    def _tasks(self):
        return select(DailyStudyTask).where(DailyStudyTask.learner_id == self.learner)

    def _active(self):
        return self.db.scalar(self._tasks().where(DailyStudyTask.status.in_(OPEN)))

    def _usage(self, day):
        rows = self.db.scalars(self._tasks()).all()
        seconds = sum(row.time_by_day.get(day, 0) for row in rows)
        completed = [row for row in rows if row.finished_day == day and row.status == "completed"]
        return seconds, completed

    def _decision(self, identifier):
        return self.agent._owned(identifier) if identifier else None

    def _settings_dict(self, values):
        return Preferences.model_validate(values).model_dump()

    def _a1_request(self, preferences, payload, key="daily-observe"):
        return DecideRequest(request_key=key, minutes=120, allow_model=preferences.allow_model,
                             speaking=payload.speaking, review_signals=payload.review_signals)

    def _credit(self, task, preferences, now, day, *, ticking):
        prior = self.service._as_utc(task.last_seen_at)
        elapsed = int((now - prior).total_seconds())
        if task.status == "active" and ticking and 0 < elapsed <= PULSE_LIMIT_SECONDS:
            used, _ = self._usage(day)
            day_start = datetime.combine(now.date(), time(), now.tzinfo)
            today_seconds = max(0, int((now - max(prior, day_start)).total_seconds()))
            credited = min(today_seconds, max(0, preferences.daily_minutes * 60 - used))
            if credited:
                mapping = dict(task.time_by_day)
                mapping[day] = mapping.get(day, 0) + credited
                task.time_by_day = mapping
            if used + credited >= preferences.daily_minutes * 60:
                task.status = "paused"
        if elapsed != 0:
            task.last_seen_at = now.astimezone(timezone.utc)

    def _finish(self, task, decision, day):
        if decision and decision.state in {"completed", "blocked", "skipped", "empty", "superseded"}:
            task.status = "completed" if decision.state == "completed" else "skipped" if decision.state == "skipped" else "blocked"
            task.finished_day = day
            task.result = decision.result or {"outcome": task.status, "summary": "原任务已不可继续。"}
            return True
        return False

    def replan(self, payload, *, trigger=None, observe_active=True):
        CrossSkillReview(self.service).plan(self.learner, payload.review_signals)
        self.agent._lock()
        preferences = self._pref()
        edited = bool(payload.preferences and (not preferences or
                     self._settings_dict(preferences) != payload.preferences.model_dump()))
        if not preferences:
            initial = payload.preferences or Preferences(utc_offset_minutes=(
                payload.client_offset_minutes if payload.client_offset_minutes is not None else 480))
            preferences = StudyPlanPreference(learner_id=self.learner,
                **initial.model_dump())
            self.db.add(preferences)
        elif edited:
            for key, value in payload.preferences.model_dump().items():
                setattr(preferences, key, value)
        now, day = self._time(preferences)
        active = self._active()
        if active and active.decision_id and observe_active:
            identifier = active.id
            decision_id = active.decision_id
            self.db.commit()
            decision = self.agent.sync(decision_id, payload)
            self.db.commit()
            self.agent._lock()
            active = self.db.get(DailyStudyTask, identifier, populate_existing=True)
            preferences = self._pref()
            now, day = self._time(preferences)
            if active.status in OPEN and self._finish(active, self._decision(decision.id), day):
                trigger = trigger or active.result["outcome"]
            if active.status not in OPEN:
                active = None
        if active and active.status == "active" and now.date() != self.service._as_utc(
                active.last_seen_at).astimezone(now.tzinfo).date():
            active.status = "paused"
        previous = self.db.scalar(self._plans().limit(1))
        rows = self.db.scalars(self._tasks()).all()
        # A1's free-study task can be continued under the plan without dispatching twice.
        adopted = None
        if not active:
            a1 = next((row for row in self.agent.history() if row.state == "running"), None)
            if a1 and not any(row.decision_id == a1.id for row in rows):
                candidate = next(StudyCandidate.model_validate(item) for item in a1.candidates if item["id"] == a1.action_id)
                if task_identity(candidate) not in {row.candidate_id for row in rows}:
                    adopted = active = DailyStudyTask(learner_id=self.learner, candidate_id=task_identity(candidate),
                        decision_id=a1.id, candidate=candidate.model_dump(), status="paused",
                        time_by_day={}, started_day=day, last_seen_at=now.astimezone(timezone.utc))
                    rows.append(active)
        memory, candidates = self.agent.observe_ranked(self._a1_request(preferences, payload),
                                                       preferred=tuple(preferences.preferred_skills), as_of=now.date())
        used = sum(row.time_by_day.get(day, 0) for row in rows)
        remaining = max(0, preferences.daily_minutes * 60 - used) // 60
        if active and remaining == 0 and active.status == "active":
            active.status = "paused"
        if active:
            remaining = max(0, remaining - self._segment(active, day, remaining))
        excluded = {row.candidate_id for row in rows}
        actual_options = [item for item in candidates if task_identity(item) not in excluded]
        available = {task_identity(item) for item in actual_options}
        removed = bool(previous and previous.day == day and any(
            task_identity(StudyCandidate.model_validate(slot["candidate"])) not in excluded | available
            for slot in previous.snapshot["slots"]))
        slots = []
        seen = set()
        for candidate in actual_options:
            identity = task_identity(candidate)
            if remaining <= 0 or len(slots) >= 6:
                break
            if identity in seen:
                continue
            split = candidate.minutes > remaining
            if split and (candidate.tool not in SPLITTABLE or remaining < 2):
                continue
            estimate = min(remaining, candidate.minutes)
            slots.append({"candidate": candidate.model_dump(), "estimated_minutes": estimate, "split": split})
            remaining -= estimate
            seen.add(identity)
        calendar = self.service.list_reviews(self.learner)
        zone = now.tzinfo
        week_start = now.date() - timedelta(days=now.weekday())
        week_end = week_start + timedelta(days=6)
        due_materials = {item.source["review_id"] for item in candidates if item.tool == "start_review"}
        reviews = [{"id": row.id, "skill": row.skill, "target": row.competency_label or row.topic_title,
                    "scheduled_for": row.scheduled_for.isoformat(), "due": row.is_due,
                    "available": not row.question_unavailable and row.evidence_validity_status == "eligible"
                    and (not row.is_due or row.id in due_materials)}
                   for row in calendar if row.skill and (row.is_due or
                       row.scheduled_for.astimezone(zone).date() <= now.date() + timedelta(days=7))]
        weaknesses = [row for row in memory.error_memory
                      if row.state in {"candidate_weakness", "supported_weakness", "insufficient_evidence", "improvement_observed"}
                      and any(event.validity == "eligible" for event in row.history)]
        weaknesses.sort(key=lambda row: (-row.independent_support_count, row.skill, row.id))
        focus = [{"skill": row.skill, "label": row.label if row.state != "insufficient_evidence" else
                  "核对实际错因", "next_step": row.next_step}
                 for row in weaknesses[:4]]
        if not focus:
            skills = preferences.preferred_skills or list(dict.fromkeys(slot["candidate"]["skill"] for slot in slots))
            focus = [{"skill": skill, "label": "收集基线证据", "next_step": "完成一项原创任务并核对真实作答。"}
                     for skill in skills[:3]]
        goal = memory.learning_goal or {}
        days_until_exam = ((datetime.fromisoformat(goal["exam_date"]).date() - now.date()).days
                           if goal.get("exam_date") else None)
        stage = ("考前两周优先完成到期复习，并用新材料核对仍不确定的能力。"
                 if days_until_exam is not None and 0 <= days_until_exam <= 14 else
                 "为备考积累近期独立作答和到期复习证据。" if days_until_exam is not None and days_until_exam >= 0 else
                 "先区分错因，再用新材料练习及验证保持。" if weaknesses else
                 "通过新任务建立起点，之后根据真实证据调整重点。")
        snapshot = {"slots": slots, "focus": focus, "reviews": reviews,
                    "week_start": week_start.isoformat(), "week_end": week_end.isoformat(),
                    "stage_goal": stage, "exam_date": goal.get("exam_date"),
                    "target_overall_band": goal.get("target_overall_band"),
                    "budget_minutes": preferences.daily_minutes,
                    "preferences": self._settings_dict(preferences)}
        reasons = {"failed": "本次独立作答未通过，重新安排专项补救或新证据采集。",
                   "blocked": "来源证据或材料已不可用，改用当前可执行的任务。",
                   "skipped": "已移除明确跳过的任务，其余安排按剩余时间重排。",
                   "passed": "已读取新的作答证据，只重排尚未执行的任务。",
                   "passed_delayed": "已记录到期复习结果，其余安排重新计算。",
                   "budget": "今日计划时间已用完，已暂停当前任务并缩减未开始的安排。",
                   "completed": "已读取新的作答证据，只重排尚未执行的任务。"}
        reason = (reasons.get(trigger) or
                  ("已应用新的学习时长与技能偏好。" if edited else None) or
                  ("已按今天重排，错过的未开始任务仍保留在历史计划中。" if previous and previous.day != day else None) or
                  ("有复习材料不可用，已优先安排其他可执行的任务。" if any(not row["available"] for row in reviews) else None) or
                  ("原候选任务或来源证据有变化，已重新核对可执行任务。" if removed else None) or
                  "按现有证据、学习目标和今日余量安排。")
        changed = not previous or previous.day != day or previous.snapshot != snapshot
        if changed or trigger or edited:
            previous = DailyStudyPlan(learner_id=self.learner, day=day, created_at=now.astimezone(timezone.utc),
                                      reason=reason, snapshot=snapshot)
            self.db.add(previous)
            self.db.flush()
        if adopted:
            adopted.plan_id = previous.id
            self.db.add(adopted)
        self.db.commit()
        return self.view(previous)

    @staticmethod
    def _segment(task, day, remaining):
        this_day = task.time_by_day.get(day, 0)
        estimate = max(1, (task.candidate["minutes"] * 60 - this_day + 59) // 60)
        return min(remaining, estimate)

    def view(self, plan=None):
        preferences = self._pref()
        if not preferences:
            return None
        _, day = self._time(preferences)
        plan = plan or self.db.scalar(self._plans().where(DailyStudyPlan.day == day).limit(1))
        if not plan:
            return None
        used, completed = self._usage(day)
        active = self._active()
        decision = self._decision(active.decision_id) if active else None
        history = self.db.scalars(self._plans().limit(20)).all()
        task_rows = self.db.scalars(self._tasks()).all()
        return {"plan_id": plan.id, "day": day, "reason": plan.reason, **plan.snapshot,
                "actual_seconds": used, "remaining_seconds": max(0, preferences.daily_minutes * 60 - used),
                "completed": [self._task_view(row, day) for row in completed],
                "active": self._task_view(active, day) | {"decision": StudyDecisionView.model_validate(decision).model_dump(mode="json")
                                                         if decision else None} if active else None,
                "history": [{"id": row.id, "day": row.day, "reason": row.reason, "slots": row.snapshot["slots"],
                             "actual_seconds": sum(task.time_by_day.get(row.day, 0) for task in task_rows),
                             "completed_titles": [task.candidate["title"] for task in task_rows
                                                  if task.finished_day == row.day and task.status == "completed"]}
                            for row in history]}

    def _task_view(self, task, day):
        return {"id": task.id, "candidate": task.candidate, "status": task.status,
                "actual_seconds": task.time_by_day.get(day, 0),
                "total_seconds": sum(task.time_by_day.values()), "result": task.result}

    def command(self, payload):
        self.agent._lock()
        preferences = self._pref()
        if not preferences:
            raise HTTPException(409, "请先生成今日计划。")
        now, day = self._time(preferences)
        if payload.action == "start" or (payload.action == "skip" and payload.task_id is None):
            return self._open_slot(payload, preferences, now, day)
        task = self.db.scalar(self._tasks().where(DailyStudyTask.id == payload.task_id))
        if task is None:
            raise HTTPException(404, "未找到这个学习任务。")
        if task.status not in OPEN:
            return self.view()
        if payload.action == "skip":
            if task.status == "assigning":
                raise HTTPException(409, "任务仍在派发，请完成打开后再跳过。")
            identifier, decision_id = task.id, task.decision_id
            self._credit(task, preferences, now, day, ticking=payload.foreground)
            self.db.commit()
            decision = self.agent.sync(decision_id, payload)
            self.db.commit()
            if decision.state == "running":
                decision = self.agent.skip(decision.id)
            self.db.commit()
            self.agent._lock()
            task = self.db.get(DailyStudyTask, identifier, populate_existing=True)
            self._finish(task, self._decision(decision.id), day)
            self.db.commit()
            return self.replan(payload, trigger=task.result["outcome"] if task.result else "skipped", observe_active=False)
        if task.status == "assigning":
            return self._dispatch(task, payload) if payload.action == "resume" else self.view()
        was_active = task.status == "active"
        if payload.action == "resume":
            used, _ = self._usage(day)
            if used >= preferences.daily_minutes * 60:
                raise HTTPException(409, "今日学习计划的时间已用完。")
            task.status = "active"
            task.last_seen_at = now.astimezone(timezone.utc)
        else:
            # Closing, switching tabs or restarting never credits time without a close heartbeat.
            self._credit(task, preferences, now, day, ticking=payload.foreground)
            if payload.action == "pause":
                task.status = "paused"
        identifier, decision_id = task.id, task.decision_id
        self.db.commit()
        if decision_id:
            decision = self.agent.sync(decision_id, payload)
            self.db.commit()
            self.agent._lock()
            task = self.db.get(DailyStudyTask, identifier, populate_existing=True)
            finished = task.status in OPEN and self._finish(task, self._decision(decision.id), day)
            self.db.commit()
            if finished:
                return self.replan(payload, trigger=task.result["outcome"], observe_active=False)
        if payload.action == "pulse" and was_active and task.status == "paused":
            return self.replan(payload, trigger="budget", observe_active=False)
        return self.view() or self.replan(payload, observe_active=False)

    def _open_slot(self, payload, preferences, now, day):
        latest = self.db.scalar(self._plans().where(DailyStudyPlan.day == day).limit(1))
        requested = self.db.scalar(self._plans().where(DailyStudyPlan.id == payload.plan_id, DailyStudyPlan.day == day))
        if not latest or not requested:
            raise HTTPException(409, "这份计划已经过期，请刷新今日计划。")
        slots = requested.snapshot["slots"]
        flexible = payload.action == "start" and payload.candidate_id is None
        entry = slots[0] if flexible and slots else next(
            (slot for slot in slots if slot["candidate"]["id"] == payload.candidate_id), None)
        if not entry:
            raise HTTPException(404, "该任务不在今日计划中。")
        candidate = StudyCandidate.model_validate(entry["candidate"])
        identity = task_identity(candidate)
        existing = self.db.scalars(self._tasks().where(DailyStudyTask.plan_id == requested.id)).all()
        if payload.action == "start":
            prior = next((row for row in existing if row.assignment and row.assignment["entry"] == payload.candidate_id), None)
        else:
            prior = next((row for row in existing if row.candidate_id == identity), None)
        if prior:
            if prior.status == "assigning" and payload.action == "start":
                return self._dispatch(prior, payload)
            return self.view()
        if requested.id != latest.id:
            raise HTTPException(409, "这份计划已经过期，请刷新今日计划。")
        used, _ = self._usage(day)
        active = self._active()
        if active and (payload.action == "start" or active.status == "assigning"):
            raise HTTPException(409, "请先完成打开或继续已有任务。")
        remaining = preferences.daily_minutes * 60 - used
        taken = set(self.db.scalars(self._tasks().with_only_columns(DailyStudyTask.candidate_id)))
        options = [item["candidate"]["id"] for item in (slots if flexible else [entry])
                   if item["estimated_minutes"] * 60 <= remaining
                   and task_identity(StudyCandidate.model_validate(item["candidate"])) not in taken]
        if identity in taken or (payload.action == "start" and candidate.id not in options):
            raise HTTPException(409, "请先继续已有任务，或重新计算剩余时间。")
        assignment = {"entry": payload.candidate_id, "choices": options,
                      "preferences": self._settings_dict(preferences)} if payload.action == "start" else None
        task = DailyStudyTask(learner_id=self.learner, plan_id=latest.id, candidate_id=identity,
            candidate=candidate.model_dump(), status="skipped" if payload.action == "skip" else "assigning",
            time_by_day={}, started_day=day, last_seen_at=now.astimezone(timezone.utc), assignment=assignment)
        self.db.add(task)
        self.db.flush()
        if payload.action == "skip":
            task.finished_day = day
            task.result = {"outcome": "skipped", "summary": "已明确跳过此任务。"}
            self.db.commit()
            return self.replan(payload, trigger="skipped")
        return self._dispatch(task, payload)

    def _dispatch(self, task, payload):
        identifier, assignment = task.id, task.assignment
        key = "daily-" + identifier
        choices = set(assignment["choices"])
        preferences = Preferences.model_validate(assignment["preferences"])
        as_of = date.fromisoformat(task.started_day)
        self.db.commit()
        decision = self.agent.decide(self._a1_request(preferences, payload, key),
                                     allowed_ids=choices, preferred=tuple(preferences.preferred_skills), as_of=as_of)
        candidate_id = decision.action_id or decision.selected_id
        if decision.state in {"recommended", "starting"} and candidate_id in choices:
            self.db.commit()
            decision = self.agent.start(decision.id, StartRequest(candidate_id=candidate_id, speaking=payload.speaking))
        decision_id = decision.id
        self.db.commit()
        self.agent._lock()
        now, day = self._time(self._pref())
        task = self.db.get(DailyStudyTask, identifier, populate_existing=True)
        current = self._decision(decision_id)
        if task.status == "assigning":
            if current.state == "running" and current.action_id in choices:
                chosen = next(StudyCandidate.model_validate(item) for item in current.candidates
                              if item["id"] == current.action_id)
                task.candidate_id = task_identity(chosen)
                task.candidate = chosen.model_dump()
                task.decision_id = current.id
                used, _ = self._usage(day)
                has_time = used < self._pref().daily_minutes * 60
                task.status = ("active" if has_time and
                               (day == task.started_day or payload.action == "resume") else "paused")
                task.last_seen_at = now.astimezone(timezone.utc)
            elif current.state not in {"planning", "starting"}:
                task.status = "blocked"
                task.finished_day = day
                task.result = {"outcome": "blocked", "summary": "A1 已重新核对，原任务当前无法派发。"}
        blocked = task.status == "blocked"
        self.db.commit()
        return self.replan(payload, trigger="blocked" if blocked else None, observe_active=False)
