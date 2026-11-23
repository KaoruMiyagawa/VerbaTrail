"""A bounded tutorial on the existing diagnostic case and decision-event records."""

from dataclasses import asdict
from hashlib import sha256
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.application.exceptions import ApplicationError
from app.content.reading_tfng_tutorial import BOUNDARY, FOLLOWUP, INFERENCE, PRACTICE, TRANSFERS, VERSION, TutorialQuestion
from app.domain.enums import DiagnosticCaseStatus as Status, EvidenceRelation, EvidenceSourceType, HypothesisStatus
from app.domain.enums import UncertaintyLevel
from app.evaluation.reading_error_taxonomy import READING_ERROR_CATEGORIES
from app.persistence.models import Attempt, DecisionEvent, DiagnosticCase, LearningSession
from app.persistence.repositories import LearningRepository

ASSIGNED = "reading_tfng_tutorial_assigned"
ANSWERED = "reading_tfng_tutorial_answered"
QUESTIONS = {q.id: q for q in (FOLLOWUP, *PRACTICE.values(), *TRANSFERS)}
STATEMENTS = {
    BOUNDARY: "可能把原文没有说明的信息，当成了原文明示的否定。",
    INFERENCE: "可能用常识或背景知识补足了原文没有提供的信息。",
}
INITIAL_NOTE = "原题选项只能说明判断结果有出入，无法区分上述原因。"
BOUNDARY_NOTE = "证据只描述本次选项与作答。单次独立迁移也不能证明长期掌握。"


def _material_key(material: str) -> str:
    return sha256(" ".join(material.casefold().split()).encode("utf-8")).hexdigest()


def _question_key(question: TutorialQuestion) -> str:
    return sha256(json.dumps(asdict(question), sort_keys=True).encode("utf-8")).hexdigest()


def _conflict(message: str) -> ApplicationError:
    return ApplicationError(message, code="READING_TUTORIAL_CONFLICT", status_code=409)


class ReadingTfngTutorial:
    def __init__(self, db: Session, source: Attempt, learner_id: str):
        self.db = db
        self.repo = LearningRepository(db)
        self.source = source
        self.learner_id = learner_id

    def _key(self, action: str, turn: int) -> str:
        return f"{VERSION}:{self.source.id}:{action}:{turn}"

    def _case(self) -> DiagnosticCase | None:
        return self.db.scalar(
            select(DiagnosticCase).join(DecisionEvent, DecisionEvent.diagnostic_case_id == DiagnosticCase.id)
            .where(DecisionEvent.idempotency_key == self._key("assign", 1),
                   DiagnosticCase.trigger_attempt_id == self.source.id,
                   DiagnosticCase.session_id == self.source.session_id)
        )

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
            payload_json={"question": question.public(turn), "question_key": _question_key(question),
                          "material_key": _material_key(question.material)},
        )

    def start(self) -> dict:
        if case := self._case():
            return self._view(case)
        case = self.repo.create_diagnostic_case(session_id=self.source.session_id, trigger_attempt_id=self.source.id)
        self._transition(case, Status.INITIAL_EVALUATED, "reading_tutorial_observe", INITIAL_NOTE)
        for code, description in STATEMENTS.items():
            hypothesis = self.repo.add_hypothesis(
                diagnostic_case_id=case.id, error_code=code, name=READING_ERROR_CATEGORIES[code],
                description=description, confidence=0, missing_evidence_desc=INITIAL_NOTE,
            )
            self.repo.record_evidence(
                hypothesis_id=hypothesis.id, attempt_id=self.source.id, source_type=EvidenceSourceType.INITIAL_ATTEMPT,
                source_ref=f"attempt:{self.source.id}", relation=EvidenceRelation.NEUTRAL, summary=INITIAL_NOTE,
            )
        self._transition(case, Status.HYPOTHESES_GENERATED, "reading_tutorial_hypotheses", INITIAL_NOTE)
        reason = "请选择最符合你判断过程的一项。追问区分的是把缺少信息当成反证，还是把文外常识当成证据。"
        self._transition(case, Status.QUESTION_SELECTED, "reading_tutorial_probe", reason)
        self._assign(case, FOLLOWUP, 1, reason)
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
        question = QUESTIONS.get(question_id)
        if (question is None or public["version"] != VERSION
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
        target = {"boundary": BOUNDARY, "inference": INFERENCE}.get(answer)
        for hypothesis in case.hypotheses:
            supported = target == hypothesis.error_code
            summary = (f"追问中选了与「{hypothesis.name}」相符的理由；仅为本次的有限支持。"
                       if supported else "本次追问未给出能支持这一原因的选项证据。")
            self.repo.record_evidence(
                hypothesis_id=hypothesis.id, decision_event_id=event.id, source_type=EvidenceSourceType.RULE_CHECK,
                source_ref=f"{VERSION}:{event.id}", relation=EvidenceRelation.SUPPORTS if supported else EvidenceRelation.NEUTRAL,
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
        self._transition(case, Status.INTERVENTION_SELECTED, "reading_tutorial_practice", reasons[target])
        self._assign(case, PRACTICE[target], turn, reasons[target])

    def _assign_transfer(self, case: DiagnosticCase, practice: TutorialQuestion, turn: int) -> None:
        # Include dispatched but unanswered materials so reopening or another tutorial
        # cannot present the same transfer passage as fresh for this learner.
        seen = {
            e.payload_json["material_key"] for e in self.db.scalars(
                select(DecisionEvent).join(LearningSession, DecisionEvent.session_id == LearningSession.id)
                .where(LearningSession.learner_id == self.learner_id, DecisionEvent.action == ASSIGNED)
            )
        }
        fresh = [q for q in TRANSFERS if _material_key(q.material) not in seen]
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
            "case_id": case.id, "source_attempt_id": self.source.id, "version": VERSION, "mode": "rules",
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
