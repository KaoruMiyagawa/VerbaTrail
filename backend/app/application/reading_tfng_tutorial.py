"""A bounded tutorial on the existing diagnostic case and decision-event records."""

from dataclasses import asdict
from hashlib import sha256
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.application.exceptions import ApplicationError
from app.application.cross_skill_review import exposed_review_keys
from app.content.reading_tfng_tutorial import BOUNDARY, FOLLOWUP, INFERENCE, PRACTICE, TRANSFERS, VERSION, TutorialQuestion
from app.content import reading_tfng_tutorial_v2 as expanded
from app.domain.enums import DiagnosticCaseStatus as Status, EvidenceRelation, EvidenceSourceType, HypothesisStatus
from app.domain.enums import UncertaintyLevel
from app.evaluation.reading_error_taxonomy import READING_ERROR_CATEGORIES
from app.persistence.models import Attempt, DecisionEvent, DiagnosticCase, LearningSession
from app.persistence.repositories import LearningRepository

ASSIGNED = "reading_tfng_tutorial_assigned"
ANSWERED = "reading_tfng_tutorial_answered"
QUESTIONS = {q.id: q for q in (FOLLOWUP, *PRACTICE.values(), *TRANSFERS)}
EXPANDED_QUESTIONS = {q.id: q for q in (
    *(item.probe for item in expanded.SCENARIOS.values()), *expanded.PRACTICE.values(),
    *(question for _, question in expanded.TRANSFER_CATALOG),
)}
CURRENT_VERSION = expanded.VERSION
STATEMENTS = {
    BOUNDARY: "可能把原文没有说明的信息，当成了原文明示的否定。",
    INFERENCE: "可能用常识或背景知识补足了原文没有提供的信息。",
}
INITIAL_NOTE = "原题选项只能说明判断结果有出入，无法区分上述原因。"
BOUNDARY_NOTE = "证据只描述本次选项与作答。单次独立迁移也不能证明长期掌握。"
ANSWER_LABELS = {"true": "True", "false": "False", "not_given": "Not Given"}
SOURCE_RELATION = {
    "true": "支持题干陈述", "false": "与题干陈述矛盾", "not_given": "未提供足以支持或否定题干的信息",
}
PRACTICE_GUIDANCE = {
    expanded.PARAPHRASE: "核对原文和题干的同义改写是否保留了同一事实。",
    expanded.SCOPE: "核对原文指出的对象、时间和条件，再判断题干的范围。",
    expanded.LOCATION: "定位题干所指的对象，检查相邻句中哪一句回答了这个问题。",
    BOUNDARY: "检查原文究竟明确否定了一项说法，还是留有信息缺口。",
    INFERENCE: "逐项核对题干中的信息，区分原文事实与可能的推测。",
    None: "追问不足以区分原因。先练习用原文区分支持、否定和未说明。",
}


def _material_key(material: str) -> str:
    return sha256(" ".join(material.casefold().split()).encode("utf-8")).hexdigest()


def _question_key(question: TutorialQuestion) -> str:
    return sha256(json.dumps(asdict(question), sort_keys=True).encode("utf-8")).hexdigest()


def _conflict(message: str) -> ApplicationError:
    return ApplicationError(message, code="READING_TUTORIAL_CONFLICT", status_code=409)


class ReadingTfngTutorial:
    def __init__(self, db: Session, source: Attempt, learner_id: str, original: dict):
        self.db = db
        self.repo = LearningRepository(db)
        self.source = source
        self.learner_id = learner_id
        self.original = original
        self.scenario = expanded.SCENARIOS[original["selected_option"], original["correct_option"]]
        self.version = CURRENT_VERSION

    def _key(self, action: str, turn: int, version: str | None = None) -> str:
        return f"{version or self.version}:{self.source.id}:{action}:{turn}"

    def _case(self) -> DiagnosticCase | None:
        row = self.db.execute(
            select(DiagnosticCase, DecisionEvent.idempotency_key)
            .join(DecisionEvent, DecisionEvent.diagnostic_case_id == DiagnosticCase.id)
            .where(DecisionEvent.idempotency_key.in_(
                self._key("assign", 1, version) for version in (VERSION, expanded.VERSION)),
                   DiagnosticCase.trigger_attempt_id == self.source.id,
                   DiagnosticCase.session_id == self.source.session_id)
        ).one_or_none()
        if row is None:
            return None
        case, identity = row
        self.version = identity.split(":", 1)[0]
        return case

    def _events(self, case: DiagnosticCase, action: str) -> list[DecisionEvent]:
        return list(self.db.scalars(
            select(DecisionEvent).where(DecisionEvent.diagnostic_case_id == case.id, DecisionEvent.action == action)
            .order_by(DecisionEvent.idempotency_key)
        ))

    def _transition(self, case: DiagnosticCase, status: Status, action: str, reason: str) -> None:
        self.repo.transition_diagnostic_case(case, status, action=action, reason=reason,
                                             uncertainty_level=UncertaintyLevel.INSUFFICIENT_EVIDENCE,
                                             uncertainty_note=reason)

    def _assign(self, case: DiagnosticCase, question: TutorialQuestion, turn: int, reason: str):
        self.repo.append_decision_event(
            session_id=case.session_id, diagnostic_case_id=case.id, event_type="reading_tutorial",
            action=ASSIGNED, to_state=case.status, reason=reason,
            uncertainty_level=UncertaintyLevel.INSUFFICIENT_EVIDENCE, idempotency_key=self._key("assign", turn),
            payload_json={"question": question.public(turn, self.version), "question_key": _question_key(question),
                          "material_key": _material_key(question.material)},
        )

    def start(self) -> dict:
        if case := self._case():
            return self._view(case)
        legacy = self.version == VERSION
        observed = INITIAL_NOTE if legacy else (
            f"正式作答选择了 {ANSWER_LABELS[self.original['selected_option']]}，"
            f"标准答案是 {ANSWER_LABELS[self.original['correct_option']]}。"
            f"题目所引的段落 {self.original['evidence']['paragraph']} {SOURCE_RELATION[self.original['correct_option']]}。"
            f"{INITIAL_NOTE}"
        )
        hypotheses = STATEMENTS if legacy else {branch.code: branch.hypothesis for branch in self.scenario.branches.values()}
        case = self.repo.create_diagnostic_case(session_id=self.source.session_id, trigger_attempt_id=self.source.id)
        self._transition(case, Status.INITIAL_EVALUATED, "reading_tutorial_observe", observed)
        for code, description in hypotheses.items():
            hypothesis = self.repo.add_hypothesis(
                diagnostic_case_id=case.id, error_code=code, name=READING_ERROR_CATEGORIES[code],
                description=description, confidence=0, missing_evidence_desc=observed,
            )
            self.repo.record_evidence(
                hypothesis_id=hypothesis.id, attempt_id=self.source.id, source_type=EvidenceSourceType.INITIAL_ATTEMPT,
                source_ref=f"attempt:{self.source.id}", relation=EvidenceRelation.NEUTRAL, summary=observed,
            )
        self._transition(case, Status.HYPOTHESES_GENERATED, "reading_tutorial_hypotheses", INITIAL_NOTE)
        reason = ("请选择最符合你判断过程的一项。追问区分的是把缺少信息当成反证，还是把文外常识当成证据。"
                  if legacy else "先用一小段新材料核对两个候选原因。请选择最符合你判断过程的理由。")
        self._transition(case, Status.QUESTION_SELECTED, "reading_tutorial_probe", reason)
        self._assign(case, FOLLOWUP if legacy else self.scenario.probe, 1, reason)
        return self._view(case)

    def read(self) -> dict | None:
        case = self._case()
        return self._view(case) if case else None

    def answer(self, question_id: str, turn: int, answer: str) -> dict:
        case = self._case()
        if not case:
            raise _conflict("请先从错题开启专项教学。")
        answered = self._events(case, ANSWERED)
        prior = next((e.payload_json for e in answered if e.payload_json["question"]["turn"] == turn), None)
        if prior:
            if (prior["question"]["id"], prior["answer"]) != (question_id, answer):
                raise _conflict("这一题已有正式作答，原记录保持不变。")
            return self._view(case)
        active = self._events(case, ASSIGNED)[-1]
        public = active.payload_json["question"]
        if (public["id"], public["turn"]) != (question_id, turn):
            raise _conflict("这道题不是当前待提交的教学任务。")
        catalogue = QUESTIONS if self.version == VERSION else EXPANDED_QUESTIONS
        question = catalogue.get(question_id)
        if (question is None or public["version"] != self.version
                or active.payload_json["question_key"] != _question_key(question)):
            raise _conflict("教学材料版本已变更，旧任务无法继续作答。")
        if answer not in dict(question.options):
            raise ApplicationError("请选择题目提供的选项。", code="READING_TUTORIAL_OPTION", status_code=422)

        correct = answer == question.answer
        event = self.repo.append_decision_event(
            session_id=case.session_id, diagnostic_case_id=case.id, event_type="reading_tutorial",
            action=ANSWERED, to_state=case.status, reason=question.explanation,
            uncertainty_level=UncertaintyLevel.INSUFFICIENT_EVIDENCE, idempotency_key=self._key("answer", turn),
            payload_json={"question": public, "answer": answer, "correct_option": question.answer,
                          "is_correct": correct, "quote": question.quote, "explanation": question.explanation},
        )

        if question.phase == "followup":
            self._practice_for_probe(case, event, answer, turn + 1)
        elif question.phase == "practice":
            if correct:
                self._assign_transfer(case, question, turn + 1)
            elif not any(e.payload_json["question"]["phase"] == "practice" for e in answered):
                self._assign(case, question, turn + 1, "根据刚显示的解析订正，再进入一题不同材料的独立迁移。")
            else:
                self._transition(case, Status.NEEDS_EVIDENCE, "reading_tutorial_practice_incomplete",
                                 "本次练习尚未通过，先保留已有记录。")
        elif correct:
            self._transition(case, Status.RESOLVED, "reading_tutorial_transfer_passed",
                             "这一次独立迁移通过，长期保持仍未验证。")
        else:
            self._transition(case, Status.NEEDS_EVIDENCE, "reading_tutorial_transfer_incomplete",
                             "这一次独立迁移未通过，错误原因仍待进一步验证。")
        return self._view(case)

    def _practice_for_probe(self, case: DiagnosticCase, event: DecisionEvent, answer: str, turn: int) -> None:
        legacy = self.version == VERSION
        paths = {"boundary": BOUNDARY, "inference": INFERENCE} if legacy else {
            option: branch.code for option, branch in self.scenario.branches.items()
        }
        target = paths.get(answer)
        for hypothesis in case.hypotheses:
            supported = target == hypothesis.error_code
            summary = (f"追问中选了与「{hypothesis.name}」相符的理由；仅为本次的有限支持。"
                       if supported else "本次追问未给出能支持这一原因的选项证据。")
            self.repo.record_evidence(
                hypothesis_id=hypothesis.id, decision_event_id=event.id, source_type=EvidenceSourceType.RULE_CHECK,
                source_ref=f"{self.version}:{event.id}", relation=EvidenceRelation.SUPPORTS if supported else EvidenceRelation.NEUTRAL,
                summary=summary, reliability_note="已审核的结构化选项映射，只描述本次作答表现。",
            )
            self.repo.update_hypothesis(
                hypothesis, new_status=HypothesisStatus.SUPPORTED if supported else HypothesisStatus.INSUFFICIENT_EVIDENCE,
                new_confidence=0, reason=summary,
            )
        self._transition(case, Status.HYPOTHESES_UPDATED, "reading_tutorial_update", BOUNDARY_NOTE)
        reasons = {
            BOUNDARY: "练习重点是区分原文缺少信息和原文明确否定。",
            INFERENCE: "练习重点是用原文约束常识推断，核对一般情况与文中例外。",
            None: "追问不足以区分原因。先用一题核对如何从原文找到明确支持。",
        }
        reason = (reasons if legacy else PRACTICE_GUIDANCE)[target]
        self._transition(case, Status.INTERVENTION_SELECTED, "reading_tutorial_practice", reason)
        self._assign(case, (PRACTICE if legacy else expanded.PRACTICE)[target], turn, reason)

    def _assign_transfer(self, case: DiagnosticCase, practice: TutorialQuestion, turn: int) -> None:
        # Include dispatched but unanswered materials so reopening or another tutorial
        # cannot present the same transfer passage as fresh for this learner.
        seen = {
            e.payload_json["material_key"] for e in self.db.scalars(
                select(DecisionEvent).join(LearningSession, DecisionEvent.session_id == LearningSession.id)
                .where(LearningSession.learner_id == self.learner_id, DecisionEvent.action == ASSIGNED)
            )
        }
        candidates = TRANSFERS
        if self.version != VERSION:
            target = next(skill for skill, question in expanded.PRACTICE.items() if question.id == practice.id)
            candidates = tuple(question for skills, question in expanded.TRANSFER_CATALOG if target in skills)
        review_keys = exposed_review_keys(self.db, self.learner_id, "reading")
        fresh = [q for q in candidates if _material_key(q.material) not in seen
                 and "reading:" + _material_key(q.material) not in review_keys]
        if not fresh:
            self._transition(case, Status.NEEDS_EVIDENCE, "reading_tutorial_no_transfer", "本轮没有未接触的迁移材料。")
            return
        question = next((q for q in fresh if q.answer != practice.answer), fresh[0])
        reason = "使用未派发的新材料，独立判断原文支持、否定还是未说明。"
        self._transition(case, Status.TRANSFER_CHECKING, "reading_tutorial_transfer", reason)
        self._assign(case, question, turn, reason)

    def _view(self, case: DiagnosticCase) -> dict:
        answers = [e.payload_json for e in self._events(case, ANSWERED)]
        assignment = self._events(case, ASSIGNED)[-1]
        question = assignment.payload_json["question"]
        active = len(answers) < question["turn"]
        evidence = self.repo.list_evidence_for_case(case.id)
        return {
            "case_id": case.id, "source_attempt_id": self.source.id, "version": self.version, "mode": "rules",
            "state": ("active" if active else "transfer_complete" if question["phase"] == "transfer"
                      else "transfer_unavailable" if answers[-1]["is_correct"] else "practice_incomplete"),
            "question": question if active else None, "guidance": assignment.reason if active else case.uncertainty_note,
            "answers": answers, "uncertainty": BOUNDARY_NOTE,
            "hypotheses": [{
                "id": hypothesis.id, "name": hypothesis.name, "description": hypothesis.description,
                "status": hypothesis.status,
                "evidence": [{"relation": e.relation, "summary": e.summary}
                             for e in evidence if e.hypothesis_id == hypothesis.id],
            } for hypothesis in case.hypotheses],
        }
