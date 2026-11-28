"""Evidence adapters for the existing Reading and Listening records."""
from collections import defaultdict
from datetime import timezone
from functools import lru_cache

from sqlalchemy import select

from app.application.evidence_validity import evidence_status
from app.application.learning_memory import MemoryBuilder, MemoryEvidence, Reference, combined_validity
from app.content import listening_tutorial, reading_tfng_tutorial, reading_tfng_tutorial_v2
from app.content.listening_l2 import L2_TRANSFER_ITEMS
from app.evaluation.reading_error_taxonomy import READING_ERROR_CATEGORIES
from app.persistence.models import Attempt, DecisionEvent, DiagnosticCase, EvidenceLink, ListeningTutorial, ReviewItem

LISTENING_ANSWERED = "listening_tutorial_answer"
READING_ANSWERED = "reading_tfng_tutorial_answered"
READING_ASSIGNED = "reading_tfng_tutorial_assigned"
READING_PRACTICE = {item.id: cause for bank in (reading_tfng_tutorial, reading_tfng_tutorial_v2)
                    for cause, item in bank.PRACTICE.items()}
LISTENING_PRACTICE = {item.id: cause for cause, item in listening_tutorial.PRACTICE.items()}
LISTENING_ITEMS = listening_tutorial.ITEMS | L2_TRANSFER_ITEMS


def attempt_reference(attempt: Attempt, *, item_id=None, quote=None) -> Reference:
    snapshot = attempt.question_snapshot_json or {}
    version = snapshot.get("content_version") or (attempt.item_evaluation_json or {}).get("content_version")
    return Reference(kind="attempt", id=attempt.id, content_version=version,
                     item_id=item_id or attempt.question_id, quote=quote, group_version_id=attempt.group_version_id,
                     audio_url=snapshot.get("audio_url"),
                     start_seconds=snapshot.get("audio_start"), end_seconds=snapshot.get("audio_end"))


def listening_memory(db, builder: MemoryBuilder, attempts: list[Attempt]) -> None:
    sources = {attempt.id: attempt for attempt in attempts
               if attempt.attempt_role == "initial" and attempt.evaluation_status == "evaluated"
               and attempt.is_correct is False and (attempt.item_evaluation_json or {}).get("evaluation_source") == "rule_check"}
    if not sources:
        return
    tutorials = {row.source_attempt_id: row for row in db.scalars(
        select(ListeningTutorial).where(ListeningTutorial.source_attempt_id.in_(sources))).all()}
    stage_events = {(event.payload_json.get("source_attempt_id"), event.payload_json.get("stage")): event
                    for event in db.scalars(select(DecisionEvent).where(
                        DecisionEvent.session_id.in_({attempt.session_id for attempt in sources.values()}),
                        DecisionEvent.action == LISTENING_ANSWERED)).all()}
    for attempt in sources.values():
        record = tutorials.get(attempt.id)
        cause = LISTENING_PRACTICE.get(record.practice_id) if record else None
        snapshot = attempt.question_snapshot_json
        outcome = attempt.item_evaluation_json.get("outcome")
        if outcome == "word_limit":
            cause = "word_limit"
        competency = ("paraphrase_recognition" if cause == "paraphrase" else
                      cause or snapshot.get("question_type", "listening_comprehension"))
        label = ("按题目要求控制填空字数" if cause == "word_limit" else
                 listening_tutorial.HYPOTHESES.get(cause, "听力作答错误，原因待核对"))
        status = evidence_status(db, "attempt", attempt.id)
        root = attempt_reference(attempt)

        def add(event):
            builder.add("listening", competency, cause or "unclassified", label, event)

        add(MemoryEvidence(
            id=attempt.id, occasion_id=attempt.session_id, observed_at=attempt.submitted_at,
            stage="answer", method="objective_answer", validity=status, effect="supports" if cause == "word_limit" else "neutral",
            observation=("作答超出字数限制。" if outcome == "word_limit" else
                         f"正式答案「{attempt.submitted_answer}」有误。{snapshot.get('explanation', '')}"),
            references=[root],
            uncertainty="正式作答只能确定失分表现，具体原因需结合证据核对。"))
        if not record or not cause:
            continue
        tutorial_validity = combined_validity(status, evidence_status(db, "listening_tutorial", attempt.id))
        followup_validity = tutorial_validity
        practice_validity = tutorial_validity
        for stage in ("probe", "practice", "transfer"):
            answer = getattr(record, f"{stage}_answer")
            if answer is None:
                continue
            event = stage_events.get((attempt.id, stage))
            stage_validity = combined_validity(
                followup_validity, practice_validity if stage == "transfer" else "eligible",
                evidence_status(db, "decision_event", event.id) if event else "eligible",
                evidence_status(db, f"listening_{stage}", attempt.id))
            reference = Reference(kind=f"listening_{stage}", id=attempt.id, content_version=record.content_version)
            if stage == "probe":
                method, memory_stage = "self_report", "followup"
                effect = "supports" if answer == cause else "neutral"
                description = listening_tutorial.REPORTS[answer]
                uncertainty = "追问来自学习者自述，可帮助定位原因。"
                followup_validity = stage_validity
            else:
                item = LISTENING_ITEMS.get(getattr(record, f"{stage}_id"))
                if item is None:
                    continue
                correct = answer == item.correct_index
                independent = stage == "transfer" and bool(record.transfer_exposure_key) and record.practice_id != item.id
                memory_stage, method = stage, "objective_answer"
                effect = ("transfer_passed" if correct else "transfer_failed") if independent else (
                    "improved" if stage == "practice" and correct else "neutral")
                description = f"{'独立迁移' if stage == 'transfer' else '专项精听'}{'通过' if correct else '未通过'}。{item.explanation}"
                uncertainty = ("专项题检验的是该项听辨能力，原始错因仍待核对。"
                               if record.probe_answer == "unsure" else None)
                reference.item_id = item.id
                reference.quote = item.transcript
                reference.audio_url = item.audio_url
                if stage == "practice":
                    practice_validity = stage_validity
            refs = [root, reference]
            if event:
                refs.append(Reference(kind="decision_event", id=event.id))
            add(MemoryEvidence(
                id=f"{attempt.id}:{stage}", occasion_id=attempt.session_id, observed_at=event.created_at if event else None,
                stage=memory_stage, method=method, effect=effect, validity=stage_validity,
                observation=description, references=refs, uncertainty=uncertainty))


def reading_memory(db, builder: MemoryBuilder, learner_id: str, attempts: list[Attempt]) -> None:
    indexed = {attempt.id: attempt for attempt in attempts}
    if not indexed:
        return
    validity = lru_cache(maxsize=None)(lambda kind, key: evidence_status(db, kind, key))
    cases = db.scalars(select(DiagnosticCase).where(DiagnosticCase.trigger_attempt_id.in_(indexed))).all()
    by_root = defaultdict(list)
    for case in cases:
        if case.session_id == indexed[case.trigger_attempt_id].session_id:
            by_root[case.trigger_attempt_id].append(case)
    reviews = db.scalars(select(ReviewItem).where(ReviewItem.learner_id == learner_id,
                                                ReviewItem.attempt_id.in_(indexed))).all()
    reviews_by_hypothesis = defaultdict(list)
    for review in sorted(reviews, key=lambda review: indexed[review.attempt_id].submitted_at):
        reviews_by_hypothesis[review.hypothesis_id].append(review)
    for source in attempts:
        snapshot = source.question_snapshot_json or {}
        if source.evaluation_status != "evaluated" or source.is_correct is not False:
            continue
        results = [row for row in snapshot.get("practice_results", []) if row["is_correct"] is False]
        quotes = [attempt_reference(source, item_id=row["item_id"], quote=row["evidence"]["quote"]) for row in results]
        refs = quotes or [attempt_reference(source)]
        status = validity("attempt", source.id)
        if snapshot.get("content_version") == "reading-initial-community-garden-v1" or snapshot.get("repeated_exposure"):
            status = combined_validity(status, "review_required")
        observation = "；".join(f"选择 {row['selected_option']}，正确答案 {row['correct_option']}。{row['explanation']}"
                               for row in results) or "阅读作答未通过规则评分。"
        raw = MemoryEvidence(id=source.id, occasion_id=source.session_id, observed_at=source.submitted_at,
                             stage="answer", method="objective_answer", validity=status,
                             observation=observation, references=refs)
        if not by_root[source.id] or not any(case.hypotheses for case in by_root[source.id]):
            builder.add("reading", snapshot.get("question_type") or "reading_comprehension", "unclassified",
                        "阅读作答错误，原因待核对", raw)
        for case in by_root[source.id]:
            _reading_case(db, builder, source, indexed, case, raw, validity, reviews_by_hypothesis)


def _reading_case(db, builder, source, indexed, case, raw, validity, reviews_by_hypothesis):
    root_status = combined_validity(raw.validity, validity("diagnostic_case", case.id))
    events = {event.id: event for event in case.decision_events if event.session_id == case.session_id}
    ordered = sorted(events.values(), key=lambda event: (event.created_at, event.id))
    hypotheses = {hypothesis.error_code: hypothesis for hypothesis in case.hypotheses}
    links = defaultdict(list)
    if hypotheses:
        for link in db.scalars(select(EvidenceLink).where(
                EvidenceLink.hypothesis_id.in_([item.id for item in hypotheses.values()]))).all():
            links[link.hypothesis_id].append(link)
    dispatch = {event.payload_json.get("selected_question_id"): event for event in ordered
                if event.action in {"dispatch_matching_headings_transfer", "assign_targeted_practice"}}
    recorded = {event.payload_json.get("attempt_id"): event for event in ordered
                if (event.payload_json.get("result") or {}).get("next_action") in
                {"transfer_verified", "matching_headings_transfer_verified", "mastery_achieved"}}
    assigned = {event.payload_json["question"]["turn"]: event for event in ordered
                if event.action == READING_ASSIGNED}
    tutor_practice = {}
    for event in ordered:
        if event.action != READING_ANSWERED:
            continue
        question = event.payload_json["question"]
        if question["phase"] == "practice":
            tutor_practice[question["turn"]] = (READING_PRACTICE.get(question["id"]), event)
    for cause, hypothesis in hypotheses.items():
        label = READING_ERROR_CATEGORIES.get(cause, hypothesis.name)

        def add(event):
            builder.add("reading", cause, cause, label, event)

        hstatus = combined_validity(root_status, validity("hypothesis", hypothesis.id))
        add(raw)
        transfers = {}
        evidence_refs = [*raw.references, Reference(kind="hypothesis", id=hypothesis.id)]
        for link in links[hypothesis.id]:
            related = indexed.get(link.attempt_id)
            event = events.get(link.decision_event_id)
            if ((link.attempt_id and (related is None or related.session_id != source.session_id))
                    or (link.decision_event_id and event is None) or (related is None and event is None)):
                continue
            if link.source_type in {"transfer_attempt", "practice_attempt"}:
                continue
            method = ("model_inference" if link.source_type == "model_evaluation" else
                      "self_report" if link.source_type == "followup_response" and related is None else "rule_observation")
            stage = ("followup" if (event and event.action == READING_ANSWERED)
                     or (related and related.attempt_role == "diagnostic_followup") else "diagnosis")
            refs = [*evidence_refs, Reference(kind="evidence_link", id=link.id)]
            if event:
                question = event.payload_json.get("question") or event.payload_json.get("observation") or {}
                refs.append(Reference(kind="decision_event", id=event.id, item_id=question.get("id") or question.get("item_id"),
                                      content_version=question.get("version"), quote=event.payload_json.get("quote")))
            if related and related.id != source.id:
                refs.append(attempt_reference(related))
            add(MemoryEvidence(
                id=link.id, occasion_id=source.session_id,
                observed_at=related.submitted_at if related and event and event.action == "observe_matching_heading_item" else link.created_at,
                stage=stage, method=method,
                effect=link.relation, validity=combined_validity(hstatus, validity("evidence_link", link.id),
                    validity("decision_event", event.id) if event else "eligible"),
                observation=link.summary, references=refs, uncertainty=hypothesis.missing_evidence_desc))
        for event in ordered:
            payload = event.payload_json
            if event.action != READING_ANSWERED:
                continue
            question = payload["question"]
            phase, turn = question["phase"], question["turn"]
            if phase not in {"practice", "transfer"}:
                continue
            previous = next((item for n, item in reversed(sorted(tutor_practice.items())) if n < turn), (None, None))
            target = READING_PRACTICE.get(question["id"]) if phase == "practice" else previous[0]
            assignment = assigned.get(turn)
            if target != cause or not assignment:
                continue
            status = combined_validity(hstatus, validity("decision_event", event.id),
                                       validity("decision_event", assignment.id),
                                       validity("decision_event", previous[1].id) if phase == "transfer" and previous[1] else "eligible")
            correct = payload.get("is_correct") is True
            effect = ("improved" if correct else "neutral") if phase == "practice" else (
                "transfer_passed" if correct else "transfer_failed")
            add(MemoryEvidence(id=event.id, occasion_id=source.session_id, observed_at=event.created_at,
                stage=phase, method="objective_answer", effect=effect, validity=status,
                observation=("专项练习" if phase == "practice" else "独立迁移") + ("通过。" if correct else "未通过。") + payload.get("explanation", ""),
                references=[*evidence_refs, Reference(kind="decision_event", id=event.id, item_id=question["id"],
                    content_version=question.get("version"), quote=payload.get("quote"))]))

        for link in links[hypothesis.id]:
            attempt = indexed.get(link.attempt_id)
            if (not attempt or attempt.session_id != source.session_id or attempt.evaluation_status != "evaluated"
                    or link.source_type not in {"transfer_attempt", "practice_attempt"}):
                continue
            assignment = dispatch.get(attempt.question_id)
            assignment_data = assignment.payload_json if assignment else {}
            explicit = assignment_data.get("target_error_code") == cause or assignment_data.get("target_error_codes") == [cause]
            if not explicit and not (link.source_type == "transfer_attempt" and len(hypotheses) == 1 and attempt.id in recorded):
                continue
            phase = "transfer" if link.source_type == "transfer_attempt" else "practice"
            status = combined_validity(hstatus, validity("attempt", attempt.id), validity("evidence_link", link.id),
                                       validity("decision_event", assignment.id) if assignment else "eligible")
            correct = attempt.is_correct is True
            effect = ("improved" if correct else "neutral") if phase == "practice" else (
                "transfer_passed" if correct and attempt.id in recorded else "neutral" if correct else "transfer_failed")
            if effect == "transfer_passed":
                status = combined_validity(status, validity("decision_event", recorded[attempt.id].id))
                transfers[attempt.id] = status
            add(MemoryEvidence(id=link.id, occasion_id=source.session_id, observed_at=attempt.submitted_at, stage=phase,
                               method="objective_answer", effect=effect, validity=status, observation=link.summary,
                               references=[*evidence_refs, attempt_reference(attempt), Reference(kind="evidence_link", id=link.id)]))
        for review in reviews_by_hypothesis[hypothesis.id]:
            attempt = indexed[review.attempt_id]
            trigger_status = transfers.get(review.trigger_attempt_id)
            if (trigger_status is None or attempt.attempt_role != "review" or review.status != "completed"
                    or attempt.evaluation_status != "evaluated" or review.review_session_id != attempt.session_id):
                continue
            status = combined_validity(trigger_status, validity("review_item", review.id),
                                       validity("decision_event", review.decision_event_id) if review.decision_event_id else "eligible")
            due = review.retention_eligible and _utc(attempt.submitted_at) >= _utc(review.scheduled_for)
            effect = ("review_passed" if review.retention_verified and attempt.is_correct is True else
                      "review_failed" if attempt.is_correct is False else "neutral") if due else "neutral"
            if effect == "review_passed":
                transfers[attempt.id] = status
            add(MemoryEvidence(
                id=review.id, occasion_id=source.session_id, observed_at=attempt.submitted_at, stage="delayed_review",
                method="objective_answer", effect=effect, validity=status,
                observation="延迟复习通过。" if effect == "review_passed" else
                "复习作答未通过。" if attempt.is_correct is False else "已完成复习，本次未达到保持验证条件。",
                references=[*evidence_refs, attempt_reference(attempt), Reference(kind="review_item", id=review.id)]))


def _utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
