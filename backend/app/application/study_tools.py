"""Owned observations and executable tools for the adaptive study workflow."""
from hashlib import sha256
from typing import Literal

from fastapi import HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.api.v1 import assessment_runs, assessment_writing, listening, reading_practice, writing
from app.api.v1.learner_model import learner_model
from app.api.v1.listening_tutorial import Tutorial
from app.application.cross_skill_review import CrossSkillReview, exposed_review_keys
from app.application.diagnostic_service import DiagnosticAppService
from app.application.evidence_validity import evidence_status
from app.content.speaking_practice import BY_VERSION
from app.content.writing_initial_assessment import ACADEMIC_CHART_TASKS, BY_VERSION as WRITING_CONTENT, GUIDED_TASKS
from app.decision.writing_chart_check import COMPARISON_MESSAGES
from app.application.writing_transfer_service import seen_chart_materials
from app.decision.adaptive_study import StudyCandidate
from app.decision.matching_headings import attempt_protocol, supported_protocol
from app.evaluation.reading_error_taxonomy import TAXONOMY_VERSION
from app.model_provider import FakeModelProvider
from app.persistence.models import (
    AssessmentRun, AssessmentTask, AssessmentWritingDiagnosticDecision, Attempt, DiagnosticCase,
    LearningSession, SkillReview, SpeakingPractice, WritingRevision,
)

SAFE_ID = r"^[A-Za-z0-9_-]+$"


def lesson_result(reference, summary, observation, explanation=None, *, quote=None, attempt_id=None, outcome="completed"):
    return {"outcome": outcome, "reference": reference, "summary": summary, "teaching": {
        "observation": observation, "explanation": explanation, "quote": quote, "attempt_id": attempt_id,
    }}


class LocalSpeakingState(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recording_id: str = Field(min_length=1, max_length=64, pattern=SAFE_ID)
    stage: Literal["review", "diagnose", "practice", "transfer", "finished", "unavailable", "missing"]


class StudyTools:
    def __init__(self, service, settings, learner, local):
        self.service = service
        self.db = service.db
        self.settings = settings
        self.learner = learner
        self.local = {row.recording_id: row.stage for row in local}

    def read_learner(self):
        return learner_model(Response(), self.learner, self.db)

    def _candidate(self, skill, action, tool, title, reason, minutes, priority, source, rows=()):
        stable = "|".join((skill, action, tool, *[f"{key}={value}" for key, value in sorted(source.items())]))
        target = next((row.label for row in rows if row.state != "insufficient_evidence"), None)
        events = {}
        for row in rows:
            for event in reversed(row.history):
                if event.validity == "eligible":
                    events.setdefault(event.id, event.observation[:220])
        references = list(events)[:5]
        return StudyCandidate(id=sha256(stable.encode()).hexdigest()[:24], skill=skill, action=action, tool=tool,
            title=title, reason=reason, minutes=minutes, priority=priority, source=source, target=target,
            evidence=references, evidence_notes={identifier: events[identifier] for identifier in references})

    def _owned_attempts(self):
        return self.db.execute(select(Attempt, LearningSession).join(
            LearningSession, LearningSession.id == Attempt.session_id)
            .where(LearningSession.learner_id == self.learner, Attempt.is_correct.is_(False))
            .order_by(Attempt.submitted_at.desc())).all()

    def _related(self, memory, skill, reference):
        return [row for row in memory.error_memory if row.skill == skill
                and any(event.occasion_id == reference or any(ref.id == reference for ref in event.references)
                        for event in row.history)]

    @staticmethod
    def _strength(rows):
        return max((row.independent_support_count for row in rows), default=0) * 3

    def due_reviews(self):
        for item in self.service.list_reviews(self.learner):
            if not item.is_due or item.question_unavailable or item.evidence_validity_status != "eligible" or not item.skill:
                continue
            detail = self.db.get(SkillReview, item.id)
            if detail and not detail.material:
                review = CrossSkillReview(self.service)
                seen = review._seen(detail)
                if not any(key not in seen for key, _ in review._pool(detail)):
                    continue
            yield item

    def _tutorial(self, skill, session, attempt):
        snapshot = attempt.question_snapshot_json or {}
        if skill == "reading":
            if snapshot.get("activity_type") != "reading_article_practice" or not snapshot.get("content_version"):
                return None
            article = snapshot["content_version"]
            tutor = reading_practice._tutorial(self.db, article, attempt.question_id, self.learner)
            state = tutor.read()
            if state and evidence_status(self.db, "diagnostic_case", state["case_id"]) != "eligible":
                return None
            if state and (state["state"] != "active" or not state["question"]):
                return None
            phase = state["question"]["phase"] if state else "followup"
            return phase, str(state["question"]["turn"] if state else 1), {"article_id": article, "item_id": attempt.question_id}
        tutor = Tutorial(self.db, session.id, attempt.question_id, self.learner)
        record = tutor.record
        if not record or record.probe_answer is None:
            phase = "followup"
        elif record.practice_answer is None:
            phase = "practice"
        elif record.transfer_id and record.transfer_answer is None:
            phase = "transfer"
        else:
            return None
        return phase, phase, {"session_id": session.id, "item_id": attempt.question_id}

    def pending_tasks(self, memory):
        for result in self.service.list_reviews(self.learner, status="completed"):
            if (result.skill and result.review_state == "failed" and result.remediation_task
                    and not result.remediation_feedback and result.evidence_validity_status == "eligible"):
                yield self._candidate(result.skill, "practice", "review_remediation", "完成复习后的专项训练",
                    "本次独立延迟复习未通过，复习记录已开放同一能力的补救练习。", 4, 109,
                    {"review_id": result.id}).model_copy(update={"target": result.competency_label,
                    "evidence": [result.id], "evidence_notes": {result.id: "本次错答已保存，专项训练尚未提交。"}})
        for attempt, session in self._owned_attempts():
            domain = session.topic.domain_code
            skill = ("reading" if domain in {"ielts_academic", "ielts_general_training"} else
                     "listening" if domain == "ielts_listening" else None)
            if not skill or evidence_status(self.db, "attempt", attempt.id) != "eligible":
                continue
            try:
                step = self._tutorial(skill, session, attempt)
            except HTTPException:
                continue
            if not step:
                continue
            phase, turn, source = step
            rows = self._related(memory, skill, attempt.id)
            action = "diagnose" if phase == "followup" else phase
            if action in {"practice", "transfer"} and not any(
                event.stage == ("practice" if action == "transfer" else "followup")
                and event.validity == "eligible"
                and any(ref.kind == "attempt" and ref.id == attempt.id for ref in event.references)
                for row in rows for event in row.history
            ):
                continue
            titles = {"diagnose": "核对一道正式错题", "practice": "完成对应薄弱点的训练", "transfer": "独立完成新材料"}
            reasons = {"diagnose": "客观作答出现失分。用区分性追问补充证据，查清可能的原因。",
                       "practice": "追问后已派发专项训练，可以用实际结果核对候选原因。",
                       "transfer": "前序训练已完成，现有一项独立新材料可核查能否迁移。"}
            competing = len({row.cause for row in rows if row.state in ("candidate_weakness", "insufficient_evidence")})
            yield self._candidate(skill, action, f"{skill}_tutorial", titles[action], reasons[action],
                3 if action == "diagnose" else 4, {"diagnose": 80, "practice": 86, "transfer": 91}[action]
                + self._strength(rows) + (min(competing, 3) if action == "diagnose" else 0),
                source | {"turn": turn, "attempt_id": attempt.id}, rows)
        yield from self._generic_reading(memory)
        yield from self._writing_tasks(memory)
        yield from self._speaking_tasks()
        for task in self.db.scalars(select(AssessmentTask).join(AssessmentRun).where(
                AssessmentRun.learner_id == self.learner, AssessmentTask.status == "in_progress",
                AssessmentTask.content_version.is_not(None))).all():
            yield self._candidate(task.skill_id, "collect_evidence", "assessment_resume", "继续已开始的正式任务",
                "已有固定版本的任务可继续。你仍可核对草稿并自行决定是否提交。",
                {"reading": 8, "listening": 7, "writing": 12, "speaking": 4}[task.skill_id], 67,
                {"run_id": task.run_id, "assessment_task_id": task.id, "version": task.content_version})

    def _generic_reading(self, memory):
        for case, session in self.db.execute(select(DiagnosticCase, LearningSession).join(
                LearningSession, LearningSession.id == DiagnosticCase.session_id)
                .where(LearningSession.learner_id == self.learner, LearningSession.status.in_(("diagnosing", "intervening")))).all():
            attempt = case.trigger_attempt
            if (session.topic.domain_code not in {"ielts_academic", "ielts_general_training"}
                    or (attempt.question_snapshot_json or {}).get("activity_type") == "reading_article_practice"
                    or evidence_status(self.db, "attempt", attempt.id) != "eligible"
                    or evidence_status(self.db, "diagnostic_case", case.id) != "eligible"
                    or case.status in {"paused", "resolved"}):
                continue
            if not (supported_protocol(attempt) or attempt_protocol(attempt) == ("tfng-v1", TAXONOMY_VERSION)):
                continue
            latest = self.db.scalar(select(Attempt).where(Attempt.session_id == session.id)
                .order_by(Attempt.submitted_at.desc(), Attempt.id.desc()).limit(1))
            if latest is None or evidence_status(self.db, "attempt", latest.id) != "eligible":
                continue
            unanswered = bool(session.current_question_id and not any(
                item.question_id == session.current_question_id for item in session.attempts))
            assigned = session.current_question if unanswered else None
            if assigned and assigned.question_role not in {"diagnostic_followup", "targeted_practice"}:
                continue
            action = "practice" if assigned and assigned.question_role == "targeted_practice" else "diagnose"
            rows = self._related(memory, "reading", attempt.id)
            yield self._candidate("reading", action, "diagnostic_engine", "继续阅读诊断与教学",
                "阅读会话存在有归属的诊断记录，沿用原有受控诊断工具继续收集证据。", 5, 82 + self._strength(rows),
                {"case_id": case.id, "session_id": session.id, "latest_id": latest.id,
                 "assigned": session.current_question_id if unanswered else ""}, rows)

    def _writing_tasks(self, memory):
        for task in self.db.scalars(select(AssessmentTask).join(AssessmentRun).where(
                AssessmentRun.learner_id == self.learner, AssessmentTask.skill_id == "writing",
                AssessmentTask.status == "completed")).all():
            source = task.evidence_reference
            if not source or evidence_status(self.db, task.evidence_source or "assessment_writing_submission", source) != "eligible":
                continue
            try:
                practice = assessment_writing._practice(self.db, task.run_id, self.learner).read()
                if practice and practice.revision and evidence_status(
                        self.db, "writing_practice_revision", practice.revision.id) != "eligible":
                    continue
                with assessment_writing._transfer(self.db, task.run_id, self.learner) as transfer:
                    assigned = transfer.read()
                    if assigned and (assigned.response or assigned.repeated_exposure):
                        continue
                    if practice and practice.revision:
                        action = "transfer" if assigned or transfer.fresh_available() else None
                    elif practice:
                        action = "practice"
                    else:
                        decisions = {d.phase: d for d in self.db.scalars(select(AssessmentWritingDiagnosticDecision)
                            .where(AssessmentWritingDiagnosticDecision.submission_id == source)).all()}
                        initial, followup = decisions.get("initial"), decisions.get("followup")
                        if initial and (not initial.result or (followup and not followup.result)):
                            continue
                        action = ("practice" if initial and (followup or not initial.result.get("followup")) else "diagnose")
            except HTTPException:
                continue
            if not action:
                continue
            rows = self._related(memory, "writing", source)
            assignment = WRITING_CONTENT.get(task.content_version)
            chart = assignment and "chart" in assignment.prompt
            titles = ({"diagnose": "核对原文中的图表比较", "practice": "用图中数据修订比较", "transfer": "独立描述一张新图"}
                      if chart else {"diagnose": "核对原作文的表达意图", "practice": "继续写作专项修订",
                                     "transfer": "开始独立写作新题"})
            yield self._candidate("writing", action, "writing_guided", titles[action],
                "沿用这篇图表报告的可核对证据，继续对应教学阶段。" if chart else
                "已有正式原文和固定的指导记录，可延续同一任务的教学流程。", 5 if action == "diagnose" else 10,
                {"diagnose": 79, "practice": 88, "transfer": 92}[action] + self._strength(rows),
                {"run_id": task.run_id, "original_id": source,
                 "turn": "initial" if action == "diagnose" and not initial else "followup" if action == "diagnose" else action}
                | ({"format": "academic_chart"} if chart else {}), rows)

    def _speaking_tasks(self):
        for recording in self._speaking_records():
            stage = self.local.get(recording.recording_id)
            if stage in {None, "finished", "missing", "unavailable"}:
                continue
            action = {"review": "collect_evidence", "diagnose": "diagnose", "practice": "practice", "transfer": "transfer"}[stage]
            yield self._candidate("speaking", action, "speaking_tutor", {"review": "在本机核对口语逐字稿",
                "diagnose": "完成口语区分性追问", "practice": "完成口语专项训练", "transfer": "进行独立口语迁移"}[stage],
                "本机录音记录还可继续当前教学阶段。记录标记只用于选择任务。", 4, 77,
                {"recording_id": recording.recording_id, "stage": stage})

    def _speaking_records(self):
        return self.db.scalars(select(SpeakingPractice).join(
            LearningSession, LearningSession.id == SpeakingPractice.session_id)
            .where(LearningSession.learner_id == self.learner)).all()

    def available_materials(self, memory):
        by_skill = {skill.skill_id: skill for skill in memory.skills}
        failures = {}
        for row in memory.error_memory:
            latest = next((event for event in reversed(row.history) if event.validity == "eligible"), None)
            if latest and latest.effect in {"transfer_failed", "review_failed"}:
                failures.setdefault(row.skill, []).append(row)
        heard = exposed_review_keys(self.db, self.learner, "listening")
        for card in listening.list_lessons(self.learner, self.db):
            if not card["active_session_id"] and (card["completed_count"] or "listening:" + card["id"] in heard):
                continue
            source = {"lesson_id": card["id"], "version": card["content_version"]}
            if card["active_session_id"]:
                source["session_id"] = card["active_session_id"]
            lesson = listening.CATALOGUE[card["id"]]
            focus = {question.get("focus") for question in lesson["questions"]}
            matching_failure = [row for row in failures.get("listening", []) if row.cause in focus]
            yield self._candidate("listening", "collect_evidence", "listening_practice", card["title"],
                "上次独立作答未通过。该新材料包含对应听辨技能，可补充诊断证据。" if matching_failure else
                "可继续未提交的听力会话。" if card["active_session_id"] else "使用未完成的原创材料收集听辨作答证据。",
                max(3, (card["duration_seconds"] + 59) // 60 + 3), 75 if matching_failure else 65 if card["active_session_id"] else
                47 if not by_skill["listening"].has_learning_record else 35, source, matching_failure)
        catalog = reading_practice.list_articles(self.learner, self.db)
        for article in catalog["articles"]:
            if article["status"] != "completed":
                retry = failures.get("reading", [])
                yield self._candidate("reading", "collect_evidence", "reading_article", article["title"],
                    "上次独立作答未通过。换一篇原文补充证据，以便重新区分可能的原因。" if retry else
                    "已发布的未作答原文可用于收集阅读证据。", 8,
                    76 if retry else 48 if not by_skill["reading"].has_learning_record else 36, {"article_id": article["id"]}, retry)
        explored = set(self.db.scalars(select(AssessmentTask.content_version).join(AssessmentRun).where(
            AssessmentRun.learner_id == self.learner, AssessmentTask.skill_id == "writing",
            AssessmentTask.content_version.is_not(None))).all())
        if (memory.learning_goal or {}).get("exam_variant") in (None, "academic"):
            seen_charts = seen_chart_materials(self.db, self.learner)
            fresh = [item for key, item in ACADEMIC_CHART_TASKS.items() if key not in seen_charts]
            for item in fresh[:2]:
                prompt = item.prompt
                yield self._candidate("writing", "collect_evidence", "writing_sample", f"Academic Task 1 · {item.title}",
                    "先写一份图表报告。老师会用原文和数据核对比较，再安排修订和独立新图。",
                    12, 52 if not by_skill["writing"].has_learning_record else 39,
                    {"task_id": prompt["task_id"], "prompt_version": prompt["prompt_version"], "format": "academic_chart"})
        for card in writing.list_tasks(self.db, self.learner):
            guided = GUIDED_TASKS.get(card.task_id)
            if guided and card.status == "not_started":
                prompt = guided.prompt
                if prompt["task_version"] not in explored:
                    yield self._candidate("writing", "collect_evidence", "writing_sample", card.title,
                        "先保留一份 Task 2 原文，再围绕立场、理由与题目的关系做追问和修订。",
                        12, 49 if not by_skill["writing"].has_learning_record else 37,
                        {"task_id": card.task_id, "prompt_version": prompt["prompt_version"]})
                else:
                    continue
            if card.status != "submitted":
                yield self._candidate("writing", "collect_evidence", "writing_practice", card.title,
                    "有可继续的写作草稿。" if card.status == "draft" else "从未提交的原创写作题收集表达样本。", 12,
                    65 if card.status == "draft" else 48 if not by_skill["writing"].has_learning_record else 36,
                    {"task_id": card.task_id, "version": card.version})
        seen = {(row.prompt_id, row.prompt_version) for row in self._speaking_records()}
        for (prompt_id, version), prompt in BY_VERSION.items():
            if (prompt_id, version) in seen or prompt["part"] != 1:
                continue
            yield self._candidate("speaking", "collect_evidence", "speaking_prompt", prompt["text"],
                "尚未登记这个原创题目的录音，可先收集一份口语样本。", 3,
                46 if not by_skill["speaking"].has_learning_record else 34,
                {"prompt_id": prompt_id, "version": version})

    def observe(self):
        memory = self.read_learner()
        reviews = [self._candidate(item.skill, "review", "start_review", "完成到期的延迟复习",
            "来源证据有效，复习已到期，并有可用的独立材料。", 5 if item.skill in {"reading", "listening", "speaking"} else 12,
            125, {"review_id": item.id}).model_copy(update={"target": item.competency_label or item.topic_title,
                                                          "evidence": [item.trigger_attempt_id or item.id],
                                                          "evidence_notes": {item.trigger_attempt_id or item.id: item.trigger_reason}})
                   for item in self.due_reviews()]
        return memory, [*reviews, *self.pending_tasks(memory), *self.available_materials(memory)]

    def execute(self, candidate, decision_id):
        s, learner, db = candidate.source, self.learner, self.db
        tool = candidate.tool
        if tool == "start_review":
            result = self.service.start_review(s["review_id"], learner)
            if result.question_unavailable or (not result.current_question and not result.independent_task):
                raise HTTPException(409, "这项复习的独立材料已不可用。")
            return {"workspace": "review", "review_id": result.id}
        if tool == "review_remediation":
            self.service.get_review(s["review_id"], learner)
            return {"workspace": "review", "review_id": s["review_id"]}
        if tool == "listening_practice":
            view = (listening.get_session(s["session_id"], learner, db) if s.get("session_id") else
                    listening.start_session(listening.StartRequest(learner_id=learner, lesson_id=s["lesson_id"],
                                                                   content_version=s["version"]), db))
            return {"workspace": "listening", "session_id": view["session_id"]}
        if tool == "listening_tutorial":
            Tutorial(db, s["session_id"], s["item_id"], learner, write=True).start()
            return {"workspace": "listening", "session_id": s["session_id"], "item_id": s["item_id"]}
        if tool == "reading_article":
            reading_practice.get_article(s["article_id"], learner, db)
            return {"workspace": "reading", "article_id": s["article_id"]}
        if tool == "reading_tutorial":
            reading_practice.start_tutorial(s["article_id"], s["item_id"], learner, db)
            return {"workspace": "reading", "article_id": s["article_id"], "item_id": s["item_id"]}
        if tool == "diagnostic_engine":
            if not s["assigned"]:
                service = DiagnosticAppService(db, FakeModelProvider(), self.settings.model_copy(
                    update={"allow_remote_model_calls": False}))
                current = service.run_step(s["case_id"], idempotency_key=decision_id)
                if not current.next_question:
                    raise HTTPException(409, "当前诊断未派发可完成的题目。")
            session = db.get(LearningSession, s["session_id"], populate_existing=True)
            return {"workspace": "learning", "session_id": session.id, "question_id": session.current_question_id}
        if tool == "writing_guided":
            if candidate.action == "practice":
                assessment_writing.start_training(s["run_id"], Response(), learner, db)
            elif candidate.action == "transfer":
                with assessment_writing._transfer(db, s["run_id"], learner, write=True) as transfer:
                    result = transfer.start(require_fresh=True)
                    if result.repeated_exposure:
                        raise HTTPException(409, "本项写作迁移没有可用的独立材料。")
            elif s["turn"] == "initial":
                agent = assessment_writing._writing_agent(db, self.settings, FakeModelProvider())
                assessment_writing.start_diagnostic(s["run_id"],
                    assessment_writing.DiagnosticStartInput(idempotency_key=decision_id, allow_model=False),
                    Response(), learner, agent)
            return {"workspace": "writing-assessment", "run_id": s["run_id"]}
        if tool == "writing_practice":
            result = writing.open_session(writing.OpenRequest(learner_id=learner, task_id=s["task_id"]), db)
            return {"workspace": "writing", "task_id": s["task_id"], "session_id": result.session_id}
        if tool == "writing_sample":
            run = assessment_runs.create_run(assessment_runs.CreateRun(
                learner_id=learner, idempotency_key=f"agent-writing-{decision_id}"), db)
            assignment = assessment_writing.StartInput(task_id=s["task_id"], prompt_version=s["prompt_version"])
            assessment_writing.start_writing(run.run_id, assignment, learner, db)
            return {"workspace": "writing-assessment", "run_id": run.run_id}
        if tool == "assessment_resume":
            return {"workspace": "assessment", "run_id": s["run_id"], "skill": candidate.skill}
        if tool in {"speaking_tutor", "speaking_prompt"}:
            return {"workspace": "speaking", "assignment_id": decision_id} | s
        raise HTTPException(409, "未知的学习工具。")

    def result(self, candidate, execution, started_at):
        s, learner, db = candidate.source, self.learner, self.db
        tool = candidate.tool
        source_attempt = s.get("attempt_id")
        if source_attempt and evidence_status(db, "attempt", source_attempt) != "eligible":
            return {"outcome": "blocked", "summary": "任务的原始作答已失效或待复核。"}
        if tool in {"start_review", "review_remediation"}:
            item = self.service.get_review(s["review_id"], learner)
            if item.evidence_validity_status != "eligible":
                return {"outcome": "blocked", "summary": "复习的来源证据当前不可用。"}
            if tool == "start_review" and item.status == "completed":
                outcome = item.review_outcome
                observation = {
                    "passed_delayed": "你在到期后的独立新题上用对了这项方法。",
                    "failed": "这次独立复习没做对。接下来用补救练习找回这项方法。",
                }.get(outcome, "这次已完成复习，目前证据还不足以判断保持情况。")
                return lesson_result(item.id, "已保存独立复习结果。", observation, outcome=outcome or "completed")
            if tool == "review_remediation" and item.remediation_feedback:
                return lesson_result(item.id, "已保存补救训练作答。", "你已经尝试了这项补救练习。",
                                     item.remediation_feedback)
        elif tool == "listening_practice":
            view = listening.get_session(execution["session_id"], learner, db)
            if view["status"] == "completed":
                attempts = listening._attempts(db, view["session_id"])
                misses = [row for row in view["results"] if not row["is_correct"] and
                          evidence_status(db, "attempt", attempts[row["question"]["id"]].id) == "eligible"]
                first = next((row for row in misses if row["tutorial_available"]), misses[0] if misses else None)
                score = f"本组答对 {view['score']}/{len(view['results'])}。"
                summary = f"已完成听力正式作答，客观评分 {view['score']}。"
                if first:
                    question = first["question"]
                    selected = listening.display_answer(first["submitted_answer"])
                    correct = listening.display_answer(question["correct_answer"])
                    observation = score + f"第 {question['number']} 题值得回听。你的答案是「{selected}」，正确答案是「{correct}」。"
                    return lesson_result(view["session_id"], summary, observation,
                        question["explanation"], attempt_id=attempts[question["id"]].id)
                return lesson_result(view["session_id"], summary, score)
        elif tool == "listening_tutorial":
            tutor = Tutorial(db, s["session_id"], s["item_id"], learner)
            state = tutor.view() if tutor.record else None
            if state:
                if candidate.action == "diagnose" and state["probe"]["answer"] is not None:
                    probe = state["probe"]
                    report = next((choice["label"] for choice in probe["choices"] if choice["id"] == probe["answer"]), "")
                    return lesson_result(source_attempt, "已保存听力追问。",
                        f"你的回听判断是「{report.rstrip('。')}」。接下来用同类题核对这个线索。", state["source"]["explanation"])
                stage = state.get(candidate.action)
                if stage and "feedback" in stage:
                    feedback = stage["feedback"]
                    correct = feedback["is_correct"]
                    return lesson_result(stage["id"], "已保存本次听力教学作答。",
                        "这道练习答对了。" if correct else "这道练习还没答对，先对照录音中的关键信息。",
                        feedback["explanation"], quote=feedback["transcript"], outcome="passed" if correct else "failed")
        elif tool == "reading_article":
            view = reading_practice.get_article(s["article_id"], learner, db)
            if result := view["result"]:
                first = next((row for row in result["items"] if not row["is_correct"]
                              and evidence_status(db, "attempt", row["attempt_id"]) == "eligible"), None)
                observation = f"本组答对 {result['correct_count']}/{result['total_count']}。"
                summary = "已保存正式阅读答案和逐题证据。"
                if first:
                    return lesson_result(result["session_id"], summary,
                        observation + f"先对照第 {first['number']} 题的原文线索。", first["explanation"],
                        quote=first["evidence"]["quote"], attempt_id=first["attempt_id"])
                return lesson_result(result["session_id"], summary, observation)
        elif tool == "reading_tutorial":
            state = reading_practice.get_tutorial(s["article_id"], s["item_id"], learner, db)
            if state:
                for entry in state["answers"]:
                    if str(entry["question"]["turn"]) == s["turn"]:
                        if candidate.action == "diagnose":
                            observation, outcome = "已记录你选择的原文依据，老师会据此选择接下来的练习。", "completed"
                        else:
                            observation, outcome = (("你在这道题里找到了支持答案的证据。", "passed") if entry["is_correct"]
                                                    else ("这道题还没答对。回到原文，核对你选用的证据。", "failed"))
                        return lesson_result(state["case_id"], "已保存阅读教学作答。", observation,
                                             entry.get("explanation"), outcome=outcome)
        elif tool == "diagnostic_engine":
            answer = db.scalar(select(Attempt).join(LearningSession).where(
                LearningSession.id == s["session_id"], LearningSession.learner_id == learner,
                Attempt.question_id == execution["question_id"]).order_by(Attempt.submitted_at.desc()).limit(1))
            if answer and answer.id != s["latest_id"]:
                return {"outcome": "completed", "reference": answer.id, "summary": "已保存诊断或训练题的作答。"}
        elif tool == "writing_practice":
            saved = db.scalar(select(WritingRevision).join(
                LearningSession, LearningSession.id == WritingRevision.session_id).where(
                WritingRevision.session_id == execution["session_id"], LearningSession.learner_id == learner)
                .order_by(WritingRevision.submitted_at.desc()).limit(1))
            if saved:
                return {"outcome": "completed", "reference": saved.id, "summary": "学生已确认提交写作。"}
        elif tool == "writing_sample":
            view = assessment_writing.get_writing(execution["run_id"], learner, db)
            if submitted := view["submission"]:
                if view["prompt"].get("chart"):
                    _, snapshot = assessment_writing._owned_diagnostic_snapshot(db, execution["run_id"], learner)
                    checked = snapshot.chart_check
                    return lesson_result(submitted["submission_id"], "已保存图表报告。",
                        checked.observation, checked.explanation, quote=checked.quote)
                return lesson_result(submitted["submission_id"], "已收到本次写作。",
                    f"已收到你的原文，共 {submitted['word_count']} 词。接下来选一处与你的立场或理由有关的文字来核对。")
        elif tool == "writing_guided":
            if evidence_status(db, "assessment_writing_submission", s["original_id"]) != "eligible":
                return {"outcome": "blocked", "summary": "写作教学的正式原文需要复核。"}
            if candidate.action == "diagnose":
                rows = {row.phase: row for row in db.scalars(select(AssessmentWritingDiagnosticDecision).where(
                    AssessmentWritingDiagnosticDecision.submission_id == s["original_id"])).all()}
                initial = rows.get("initial")
                closed = rows.get("followup") or (initial if initial and initial.result and not initial.result.get("followup") else None)
                if closed and closed.result:
                    clarification = closed.result.get("clarification") or {}
                    return lesson_result(closed.id, "已保存本次写作诊断。",
                        clarification.get("interpretation") or closed.result["decision_reason"],
                        (closed.result.get("training_suggestion") or {}).get("suggestion"),
                        quote=clarification.get("excerpt"))
            elif candidate.action == "practice":
                practice = assessment_writing._practice(db, s["run_id"], learner).read()
                if practice and practice.revision:
                    revision = practice.revision
                    if checked := revision.feedback.chart_check:
                        return lesson_result(revision.id, "已保存图表比较修订。",
                            checked.observation, checked.explanation, quote=checked.quote)
                    changed = "与原文有改动" if revision.feedback.text_changed else "与对照的原文片段相同"
                    return lesson_result(revision.id, "已保存本次写作修订。",
                        f"修订稿{changed}。", revision.feedback.next_step_reason)
            else:
                with assessment_writing._transfer(db, s["run_id"], learner) as transfer:
                    state = transfer.read()
                    if state and state.response:
                        observation = state.response.observation
                        if checked := observation.chart_check:
                            return lesson_result(state.response.id, "已保存独立新图作答。",
                                COMPARISON_MESSAGES.get(observation.chart_comparison, checked.observation),
                                checked.explanation, quote=checked.quote,
                                outcome="failed" if checked.status == "conflicting" else "completed")
                        return lesson_result(state.response.id, "已保存独立写作新题。",
                            "新题已经独立提交。本次记录需要语义评价才能判断能否迁移。")
        elif tool == "speaking_prompt":
            recorded = next((row for row in self._speaking_records() if row.prompt_id == s["prompt_id"]
                and row.prompt_version == s["version"] and self.service._as_utc(row.completed_at) >= started_at), None)
            if recorded:
                return lesson_result(recorded.recording_id, "已登记你的口语作答。",
                    "已经记录本次作答。先回听并核对本机逐字稿，再讨论表达内容。")
        elif tool == "speaking_tutor":
            stage = self.local.get(s["recording_id"])
            order = ["review", "diagnose", "practice", "transfer", "finished"]
            if stage in order and order.index(stage) > order.index(s["stage"]):
                observation = {
                    "review": "逐字稿已经在本机核对。接下来回听对应片段，确认表达线索是否来自原话。",
                    "diagnose": "追问已在本机作答。专项重述会沿用这次选定的表达重点。",
                    "practice": "已保留原录音与重述。接下来换一个主题，独立练习同一表达重点。",
                    "transfer": "已保存独立新题录音，可以回听对照表达变化。",
                }[s["stage"]]
                return lesson_result(s["recording_id"], "已保存本机教学进度。", observation)
            if stage == "missing":
                return {"outcome": "blocked", "summary": "本机已无可用的关联录音。"}
        elif tool == "assessment_resume":
            task = db.scalar(select(AssessmentTask).join(AssessmentRun).where(
                AssessmentRun.learner_id == learner, AssessmentTask.id == s["assessment_task_id"]))
            if task is None or task.content_version != s["version"] or task.status == "skipped":
                return {"outcome": "blocked", "summary": "正式任务已发生变更。"}
            if task.status == "completed":
                return {"outcome": "completed", "reference": task.id, "summary": "已读取学生确认后的正式任务记录。"}
        return None
