"""Local, evidence-based tutoring on a submitted Learn Listening mistake."""

from hashlib import sha256
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.v1.dependencies import get_db
from app.api.v1.listening import CONTENT_VERSION, _get_session, question_items, submitted_answer
from app.application.listening_scoring import FILL_TYPES, check_answer, display_answer, teaching_route
from app.application.cross_skill_review import exposed_review_keys, lock_review_writes
from app.application.reading_listening_memory import LISTENING_ANSWERED
from app.content.listening_l2 import L2_TRANSFERS, L2_TRANSFER_ITEMS
from app.content import listening_tutorial as content
from app.content.review_materials import listening_material_key
from app.persistence.models import Attempt, DecisionEvent, LearningSession, ListeningTutorial

router = APIRouter(prefix="/listening/sessions/{session_id}/tutorial/{question_id}", tags=["listening"])
LEARNER = Query(default="default_learner", min_length=1, max_length=64)
TUTORIAL_ITEMS = content.ITEMS | L2_TRANSFER_ITEMS


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stage: Literal["probe", "practice", "transfer"]
    selection: str | StrictInt = Field(union_mode="left_to_right")


class Tutorial:
    def __init__(self, db: Session, session_id: str, question_id: str, learner: str, *, write=False):
        self.db = db
        self.learner = learner
        sqlite = db.get_bind().dialect.name == "sqlite"
        if write:
            lock_review_writes(db, learner)
        _, self.lesson = _get_session(db, session_id, learner)
        self.legacy = self.lesson["content_version"] == CONTENT_VERSION
        questions = {qid: (number, item) for qid, number, item in question_items(self.lesson)}
        if question_id not in questions:
            raise HTTPException(404, "该听力题目不存在。")
        self.number, self.question = questions[question_id]
        source = select(Attempt).join(LearningSession).where(
            LearningSession.id == session_id,
            LearningSession.status == "completed", Attempt.question_id == question_id,
            Attempt.attempt_role == "initial", Attempt.is_correct.is_(False),
        )
        self.source = db.scalar(source.with_for_update(of=Attempt) if write and not sqlite else source)
        if self.source is None:
            raise HTTPException(404, "完成听力练习后，可从正式错题开始专项教学。")
        self.selected = submitted_answer(self.source)
        try:
            _, outcome = check_answer(self.question, self.selected)
        except ValueError as error:
            raise HTTPException(409, "无法核对这次作答和原始音频的版本。") from error
        snapshot = self.source.question_snapshot_json
        if (self.source.question_version != 1 or self.source.evaluation_rule_version != self.lesson["evaluation_rule_version"]
                or snapshot.get("content_version") != self.lesson["content_version"]
                or snapshot.get("audio_url") != self.lesson["audio_url"]
                or snapshot.get("audio_start") != self.question["start"]
                or snapshot.get("audio_end") != self.question["end"]
                or outcome == "correct" or outcome != self.source.item_evaluation_json["outcome"]):
            raise HTTPException(409, "无法核对这次作答和原始音频的版本。")

        self.record = db.get(ListeningTutorial, self.source.id)
        if self.record and self.record.content_version != content.VERSION:
            raise HTTPException(409, "该教学记录所用的素材版本当前不可用。")

        if self.legacy:
            self._legacy_probe()
        else:
            self._mixed_probe(outcome)

    def _legacy_probe(self):
        probe = content.PROBES[self.number]
        self.candidates = probe.candidates
        self.question_text = probe.question
        self.focus = {1: "detail", 2: "paraphrase", 3: "detail", 4: "qualifier", 5: "qualifier"}[self.number]
        # Only offer the heard-distractor explanation if the selected option is in the audio evidence.
        if ((self.number == 1 and self.source.submitted_answer != "Room 12")
                or (self.number == 4 and self.source.submitted_answer != "A printed reading pack")):
            self.candidates = tuple(code for code in self.candidates if code != "distractor")
            self.question_text = ("重听后，你是没听清实际安排，还是没注意到哪项被否定或属于另一种情况？")

    def _mixed_probe(self, outcome):
        focus, unavailable = teaching_route(self.question, self.selected, outcome)
        if unavailable:
            message = ("作答超过题目字数限制，请先按题目要求复盘。"
                       if unavailable == "word_limit" else "目前无法从这次填空作答区分拼写、转写和听辨原因。")
            raise HTTPException(409, message)
        self.focus = focus
        self.candidates = (focus,)
        self.question_text = {
            "detail": "重听证据，核对你漏掉的具体信息。作答时是否听清了这些细节？",
            "paraphrase": "重听证据，将说话人的表达和选项逐一对应。作答时是否认出了相同含义？",
            "distractor": "重听证据。你选择的信息在音频里出现了，它指的是题目问的对象还是别的安排？",
            "qualifier": "重听证据。作答时，你是否听清了哪个安排适用，哪个被改动或只适用于其他情形？",
        }[focus]
        kind = self.question["kind"]
        if kind == "multi_select":
            self.question_text = "逐项核对多选答案。" + self.question_text
            if focus != self.question["focus"]:
                self.candidates += (self.question["focus"],)
        elif kind == "matching":
            self.question_text = "先定位题目所问的人或地点。" + self.question_text
        elif kind in FILL_TYPES:
            self.question_text = "你的填空与片段中另一条信息对应。" + self.question_text

    def start(self) -> dict:
        if self.record is None:
            self.record = ListeningTutorial(source_attempt_id=self.source.id, content_version=content.VERSION)
            self.db.add(self.record)
            self.db.flush()
        return self.view()

    def _assign_transfer(self, record: ListeningTutorial) -> None:
        skill = record.probe_answer if record.probe_answer != "unsure" else self.focus
        pool = content.TRANSFERS[skill]
        if not self.legacy:
            pool = L2_TRANSFERS[skill] + pool
        seen_reviews = exposed_review_keys(self.db, self.learner, "listening")
        for item in pool:
            if listening_material_key(item.id) in seen_reviews:
                continue
            key = sha256(json.dumps([self.learner, content.VERSION, item.id]).encode()).hexdigest()
            exposed = select(ListeningTutorial.source_attempt_id).where(ListeningTutorial.transfer_exposure_key == key)
            if self.db.scalar(exposed):
                continue
            try:
                with self.db.begin_nested():
                    record.transfer_id = item.id
                    record.transfer_exposure_key = key
                    self.db.flush()
            except IntegrityError:
                if not self.db.scalar(exposed):
                    raise
            else:
                return

    def answer(self, payload: Answer) -> dict:
        record = self.record
        if record is None:
            raise HTTPException(409, "请先打开这道错题的专项教学。")
        selection = payload.selection
        first_answer = getattr(record, f"{payload.stage}_answer") is None
        if payload.stage == "probe":
            if selection not in (*self.candidates, "unsure"):
                raise HTTPException(422, "请选择本题追问中提供的一项。")
            if record.probe_answer is None:
                record.probe_answer = selection
                record.practice_id = content.PRACTICE[self.focus if selection == "unsure" else selection].id
            elif record.probe_answer != selection:
                raise HTTPException(409, "已保存的追问回答不能替换。")
        else:
            item = getattr(record, f"{payload.stage}_id")
            if item is None:
                raise HTTPException(409, "当前尚未安排这项任务。")
            if not isinstance(selection, int) or not 0 <= selection < len(TUTORIAL_ITEMS[item].options):
                raise HTTPException(422, "请选择题目中提供的一项。")
            prior = getattr(record, f"{payload.stage}_answer")
            if prior is not None and prior != selection:
                raise HTTPException(409, "这道训练题已经正式作答。")
            if prior is None:
                setattr(record, f"{payload.stage}_answer", selection)
                if payload.stage == "practice":
                    self._assign_transfer(record)
        if first_answer:
            self.db.add(DecisionEvent(
                session_id=self.source.session_id, event_type=LISTENING_ANSWERED,
                action=LISTENING_ANSWERED, to_state=payload.stage,
                reason="Record the first saved answer to this Listening tutoring stage.",
                payload_json={"source_attempt_id": self.source.id, "stage": payload.stage},
                idempotency_key=f"listening-tutor:{self.source.id}:{payload.stage}",
            ))
        self.db.flush()
        return self.view()

    def view(self) -> dict:
        record = self.record
        practice = TUTORIAL_ITEMS[record.practice_id] if record.practice_id else None
        transfer = TUTORIAL_ITEMS[record.transfer_id] if record.transfer_id else None
        prompt = self.question["prompt"]
        if row := self.question.get("table_row"):
            prompt = " · ".join((prompt, *row))
        return {
            "source_attempt_id": self.source.id, "content_version": record.content_version,
            "source": {
                "prompt": prompt, "selected_answer": display_answer(self.selected),
                "correct_answer": display_answer(self.question["answer"]), "audio_url": self.lesson["audio_url"],
                "start_seconds": self.question["start"],
                # The reason the printed pack is a distractor is in the next sentence.
                "end_seconds": 34.30 if self.legacy and self.number == 4 else self.question["end"],
                "explanation": self.question["explanation"],
            },
            "hypotheses": [
                {"id": code, "text": content.HYPOTHESES[code],
                 "status": "self_reported" if record.probe_answer == code else "unresolved"}
                for code in self.candidates
            ],
            "probe": {"question": self.question_text, "answer": record.probe_answer,
                      "choices": [{"id": code, "label": content.REPORTS[code]}
                                  for code in (*self.candidates, "unsure")]},
            "practice_skill": content.SKILLS[record.probe_answer if record.probe_answer != "unsure" else self.focus]
            if practice else None,
            "practice": practice.public(record.practice_answer) if practice else None,
            "transfer": transfer.public(record.transfer_answer) if transfer else None,
            "transfer_unavailable": record.practice_answer is not None and transfer is None,
            "ability_status": "not_assessed",
        }


@router.get("")
def read_tutorial(session_id: str, question_id: str, learner_id: str = LEARNER,
                  db: Session = Depends(get_db)) -> dict | None:
    tutorial = Tutorial(db, session_id, question_id, learner_id)
    return tutorial.view() if tutorial.record else None


@router.post("/start")
def start_tutorial(session_id: str, question_id: str, learner_id: str = LEARNER,
                   db: Session = Depends(get_db)) -> dict:
    return Tutorial(db, session_id, question_id, learner_id, write=True).start()


@router.put("/answer")
def answer_tutorial(session_id: str, question_id: str, payload: Answer, learner_id: str = LEARNER,
                    db: Session = Depends(get_db)) -> dict:
    return Tutorial(db, session_id, question_id, learner_id, write=True).answer(payload)
