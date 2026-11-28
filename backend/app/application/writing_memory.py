"""Project existing formal Writing decisions without promoting model judgments to ability evidence."""
from collections import defaultdict
from functools import lru_cache

from sqlalchemy import select

from app.application.evidence_validity import evidence_status
from app.application.learning_memory import MemoryBuilder, MemoryEvidence, Reference, combined_validity
from app.application.writing_diagnostic_service import build_writing_diagnostic
from app.content.writing_initial_assessment import BY_VERSION, SUBMISSION_SOURCE
from app.decision.writing_practice import RULE_ASPECTS
from app.persistence.models import (
    AssessmentRun, AssessmentTask, AssessmentWritingDiagnosticDecision, AssessmentWritingEvaluation,
    AssessmentWritingPractice, AssessmentWritingPracticeRevision, AssessmentWritingSubmission,
    AssessmentWritingTransfer, AssessmentWritingTransferResponse,
)

RULE_LABELS = {
    "task_coverage_unclear": "题目所要求的理由可能未覆盖",
    "position_unclear": "立场可能表达得不够明确",
    "reason_underdeveloped": "理由可能需要展开",
    "reasoning_link_unclear": "理由与立场的联系可能需要说明",
}


def writing_memory(db, builder: MemoryBuilder, learner_id: str) -> None:
    owned = db.scalars(select(AssessmentWritingSubmission)
        .join(AssessmentTask, AssessmentTask.id == AssessmentWritingSubmission.assessment_task_id)
        .join(AssessmentRun, AssessmentRun.id == AssessmentTask.run_id)
        .where(AssessmentRun.learner_id == learner_id, AssessmentTask.skill_id == "writing",
               AssessmentTask.status == "completed", AssessmentTask.evidence_source == SUBMISSION_SOURCE,
               AssessmentTask.evidence_reference == AssessmentWritingSubmission.id)).all()
    if not owned:
        return
    decisions = defaultdict(list)
    for decision in db.scalars(select(AssessmentWritingDiagnosticDecision).where(
            AssessmentWritingDiagnosticDecision.submission_id.in_([submission.id for submission in owned]),
            AssessmentWritingDiagnosticDecision.completed_at.is_not(None))
            .order_by(AssessmentWritingDiagnosticDecision.completed_at)).all():
        decisions[decision.submission_id].append(decision)
    validity = lru_cache(maxsize=None)(lambda kind, key: evidence_status(db, kind, key))
    for submission in owned:
        diagnostic = decisions[submission.id]
        assignment = BY_VERSION.get(submission.task_version)
        if not diagnostic or not assignment:
            continue
        snapshot = build_writing_diagnostic(submission, prompt=assignment.prompt["text"],
            instructions=assignment.prompt["instructions"], response_focus=assignment.response_focus)
        excerpts = {entry.id: entry.source_reference.quote for entry in snapshot.evidence}
        root = Reference(kind=SUBMISSION_SOURCE, id=submission.id, content_version=submission.task_version)
        root_status = combined_validity(validity(root.kind, root.id),
                                       validity("assessment_task", submission.assessment_task_id))
        targets = {}
        initial_status = "eligible"
        for decision in diagnostic:
            outcome = decision.result or {}
            decision_ref = Reference(kind="writing_diagnostic_decision", id=decision.id,
                                     content_version=outcome.get("method_version"))
            status = combined_validity(root_status, initial_status, validity(decision_ref.kind, decision.id))
            if decision.phase == "initial":
                initial_status = status
            method = "model_inference" if outcome.get("method") == "structured_model" else "rule_observation"
            for hypothesis in outcome.get("hypotheses", []):
                identifier = hypothesis["id"]
                aspect = hypothesis.get("focus_aspect") or RULE_ASPECTS.get(identifier)
                if not aspect:
                    continue
                competency = "reason_development" if aspect in {"reasons", "reasoning_link"} else aspect
                authored = method == "rule_observation" and identifier in RULE_LABELS
                # Associate stable authored causes across submissions. A model's free-form labels belong
                # to the originating response, including when it reuses the same label in another essay.
                prior = targets.get(identifier) if decision.phase == "followup" else None
                if prior and prior[0] == competency and prior[4] == aspect:
                    _, cause, label, _, _ = prior
                else:
                    cause = identifier if authored else f"{submission.id}/{identifier}"
                    label = RULE_LABELS[identifier] if authored else hypothesis["statement"]
                targets[identifier] = (competency, cause, label, decision.id, aspect)
                refs = [root, decision_ref]
                for link in hypothesis.get("evidence_links", []):
                    key = link["evidence_id"]
                    if key in excerpts:
                        refs.append(Reference(kind="writing_excerpt", id=submission.id, item_id=key,
                                              content_version=submission.task_version, quote=excerpts[key][:240]))
                    elif (decision.phase == "followup" and isinstance(link.get("excerpt"), str)
                          and link["excerpt"] and link["excerpt"] in (decision.answer_body or "")):
                        refs.append(Reference(kind="writing_followup_response", id=decision.id,
                                              item_id=key, quote=link["excerpt"][:240]))
                value = hypothesis.get("status")
                effect = ("contradicts" if value in {"lowered", "ruled_out"} else
                          "supports" if value in {"candidate", "supported"} else "neutral")
                stage = "followup" if decision.phase == "followup" else "diagnosis"
                builder.add("writing", competency, cause, label, MemoryEvidence(
                    id=f"{decision.id}:{identifier}", occasion_id=submission.id, observed_at=decision.completed_at,
                    stage=stage, method=method, effect=effect, counts_as_independent_support=False,
                    validity=status, observation=hypothesis["statement"], references=refs,
                    uncertainty=hypothesis.get("unresolved_question")))
                if decision.phase == "followup" and decision.answer_body:
                    builder.add("writing", competency, cause, label, MemoryEvidence(
                        id=f"{decision.id}:{identifier}:response", occasion_id=submission.id,
                        observed_at=decision.completed_at, stage="followup", method="self_report", validity=status,
                        observation="学习者已补充说明原文意图，原始作文保留。",
                        references=[root, Reference(kind="writing_followup_response", id=decision.id)]))
        _training(db, builder, learner_id, submission, root, root_status, validity, targets, initial_status)


def _training(db, builder, learner_id, submission, root, root_status, validity, targets, initial_status):
    practice = db.scalar(select(AssessmentWritingPractice).where(AssessmentWritingPractice.submission_id == submission.id))
    if practice is None:
        return
    plan = practice.plan
    identifier = plan.get("focus_hypothesis_id")
    target = targets.get(identifier)
    aspect = plan.get("aspect")
    if target and aspect == target[4]:
        competency, cause, label, _, _ = target
    elif aspect:
        competency = "reason_development" if aspect in {"reasons", "reasoning_link"} else aspect
        cause, label = f"{submission.id}/{aspect}/unclassified", plan.get("title", "写作专项练习")
    else:
        return
    revision = db.scalar(select(AssessmentWritingPracticeRevision).where(
        AssessmentWritingPracticeRevision.practice_id == practice.id))
    if revision is None:
        return
    plan_ref = Reference(kind="writing_practice", id=practice.id, content_version=plan.get("version"))
    revision_ref = Reference(kind="writing_practice_revision", id=revision.id)
    status = combined_validity(root_status, initial_status, validity("writing_diagnostic_decision", practice.decision_id),
                               validity(plan_ref.kind, plan_ref.id), validity(revision_ref.kind, revision.id))

    def add(event):
        builder.add("writing", competency, cause, label, event)

    add(MemoryEvidence(id=revision.id, occasion_id=submission.id, observed_at=revision.submitted_at,
        stage="practice", method="rule_observation", validity=status,
        observation=f"已提交「{plan.get('title', '写作专项练习')}」的正式修订。", references=[root, plan_ref, revision_ref]))
    stages = {"revision": (revision_ref, status, False)}
    pair = db.execute(select(AssessmentWritingTransfer, AssessmentWritingTransferResponse)
        .join(AssessmentWritingTransferResponse, AssessmentWritingTransferResponse.transfer_id == AssessmentWritingTransfer.id)
        .where(AssessmentWritingTransfer.practice_revision_id == revision.id,
               AssessmentWritingTransfer.learner_id == learner_id)).one_or_none()
    if pair:
        assignment, response = pair
        ref = Reference(kind="writing_transfer_response", id=response.id, item_id=assignment.material_id,
                        content_version=assignment.task_snapshot.get("version"))
        transfer_status = combined_validity(status, validity("writing_transfer", assignment.id), validity(ref.kind, ref.id))
        stages["transfer"] = (ref, transfer_status, assignment.repeated_exposure)
        add(MemoryEvidence(id=response.id, occasion_id=submission.id, observed_at=response.submitted_at,
            stage="transfer", method="rule_observation", validity=transfer_status,
            observation="已提交迁移作答。" + ("本材料此前已见。" if assignment.repeated_exposure else "本次使用独立材料。"),
            references=[root, plan_ref, ref]))
    for evaluation in db.scalars(select(AssessmentWritingEvaluation).where(
            AssessmentWritingEvaluation.submission_id == submission.id,
            AssessmentWritingEvaluation.completed_at.is_not(None))).all():
        if evaluation.stage not in stages:
            continue
        ref, validity_at_stage, repeated = stages[evaluation.stage]
        evaluation_ref = Reference(kind="writing_evaluation", id=evaluation.id)
        status = combined_validity(validity_at_stage, validity(evaluation_ref.kind, evaluation_ref.id))
        result = evaluation.result or {}
        findings = result.get("findings", [])
        refs = [root, plan_ref, ref, evaluation_ref]
        source_ref = {"original": root, "revision": revision_ref, "transfer": stages.get("transfer", (None,))[0]}
        for finding in findings:
            for citation in finding.get("citations", []):
                attached = source_ref.get(citation.get("source"))
                if attached and citation.get("text_id") == attached.id:
                    refs.append(attached.model_copy(update={"quote": citation["quote"][:240]}))
        verdicts = {"improved": "观察到目标方面改善", "partial": "观察到部分变化",
                    "not_observed": "未观察到目标方面改善", "insufficient_evidence": "证据不足"}
        summary = "；".join(finding["explanation"] for finding in findings)
        method = "model_inference" if evaluation.result else "rule_observation"
        add(MemoryEvidence(id=evaluation.id, occasion_id=submission.id, observed_at=evaluation.completed_at,
            stage=evaluation.stage, method=method, validity=status,
            effect="improved" if evaluation.stage == "revision" and result.get("verdict") == "improved" else "neutral",
            observation=verdicts.get(result.get("verdict"), "本次评价未产生可用结果。") + (f"。{summary}" if summary else ""),
            references=refs, uncertainty=("同一材料已见，语义评价仍是候选观察。" if repeated else
                                           "语义评价提供待核查的变化线索。")))
