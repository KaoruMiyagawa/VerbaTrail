"""Original revision and transfer cases with fixed expectations for W3.2."""

from dataclasses import dataclass

from scripts.writing_w31_cases import CASES as ESSAYS

ORIGINAL_CASE = next(item for item in ESSAYS if item.id == "thin-ai")


@dataclass(frozen=True)
class Case:
    id: str
    stage: str
    verdict: str
    body: str
    quote: str
    explanation: str
    next_step: str
    extra_kind: str | None = None
    extra_explanation: str | None = None


CASES = (
    Case("substantive", "revision", "improved",
         "I support disclosed AI use. A pupil could attach the outline suggested by a tool so the teacher can compare it with the draft. That comparison shows which claims the pupil developed and prompts a discussion about the source of the evidence.",
         "the teacher can compare it with the draft",
         "原文只说作业会变好。修订说明教师怎样对照提纲和草稿，并解释这种对照怎样帮助判断学生自己的贡献。",
         "再举一个例子，说明无须使用 AI 的学生怎样完成同样的披露。"),
    Case("surface", "revision", "not_observed",
         "I favour this policy because it would improve pupils' academic work. Higher-quality assignments help teachers and pupils alike. For these reasons, it would be a beneficial policy.",
         "it would improve pupils' academic work",
         "修订仍然只预期作业质量提高，缺少披露过程怎样带来变化的解释。",
         "写一个学生使用 AI 后如何向老师说明用途的具体场景。",
         "surface_only", "替换了关键词，但「有益」仍是原来的结论。"),
    Case("worse", "revision", "not_observed",
         "I support allowing everyone to use a tool on every written assignment. All use of the same tool on written assignments should also be banned. Students will learn more as a result.",
         "All use of the same tool on written assignments should also be banned.",
         "修订未说明学习效果如何发生，并同时主张允许和禁止同一种用途。",
         "明确选择一条一致的规则，再解释一项具体作用。",
         "new_issue", "前两句对同一情境提出了互相排斥的规则。"),
    Case("unrelated-expansion", "revision", "not_observed",
         "A policy that makes schoolwork better would be helpful. The municipal library should extend its opening hours. A late return desk would allow shift workers to bring back their books after work, and could be staffed by rotating volunteers.",
         "The municipal library should extend its opening hours.",
         "新增例子解释图书馆运营，没有展开学校披露 AI 用途的理由。",
         "保留原题中的学校场景，删除图书馆例子并写出披露的作用。",
         "new_issue", "扩写转向了与题意无关的政策。"),
    Case("incomplete", "revision", "partial",
         "I would let students use a tool only if they attach the outline it produced. One student could show a teacher the outline used before writing the essay. Such an approach would be helpful.",
         "One student could show a teacher the outline used before writing the essay.",
         "修订添加了可执行的例子，但没有解释教师从提纲中能核对什么。",
         "追加一句解释提纲与正文之间可以比较的内容。",
         "remaining_issue", "还没有把披露行为连接到预期的学习效果。"),
    Case("ambiguous", "revision", "insufficient_evidence",
         "It would make them change the second thing. I cannot specify what would happen in the first case.",
         "It would make them change the second thing.",
         "指代对象和机制无法从修订中识别，暂不能确认是否回应了训练目标。",
         "明确谁会采取什么行动，再给出一个具体后果。"),
    Case("transfer-used", "transfer", "improved",
         "I would offer several short stargazing sessions. Visitors who arrive late currently miss the only demonstration. With repeated start times, they could join a full demonstration in the next group.",
         "they could join a full demonstration in the next group",
         "本次迁移把迟到者错过演示的问题与增加开场次数联系起来，展开了可核对的理由。",
         "下次再解释这一安排对希望长时间提问的访客有何代价。"),
    Case("transfer-partial", "transfer", "partial",
         "The observatory should offer shorter sessions because visitors do not always arrive on time. The schedule should be changed before the next event.",
         "visitors do not always arrive on time",
         "作答指出了迟到问题，但没有说明短场如何让迟到者看到演示。",
         "说明迟到者到达以后可以怎样加入下一场。"),
    Case("transfer-failed", "transfer", "not_observed",
         "The observatory should repaint its ticket office. The desks and walls look old, and a brighter room would be more attractive.",
         "The observatory should repaint its ticket office.",
         "作答提供了刷漆的理由，但没有根据材料比较观星场次安排。",
         "选定一种场次安排，并用迟到者或希望多提问的访客来解释理由。"),
)


def scripted_evaluation(data):
    stage = data["stage"]
    case = next(item for item in CASES if item.stage == stage and item.body == data["texts"][stage])
    citations = [{"source": stage, "quote": case.quote}]
    if stage == "revision":
        assert data["texts"]["original"] == ORIGINAL_CASE.body
        assert data["learner_reply"] == ORIGINAL_CASE.reply
        citations.insert(0, {"source": "original", "quote": ORIGINAL_CASE.focus.quote})
    else:
        assert "observatory" in data["material"]
        assert set(data["texts"]) == {"transfer"} and "learner_reply" not in data
    findings = [{"kind": "uncertainty" if case.verdict == "insufficient_evidence" else "target",
                 "explanation": case.explanation, "citations": citations}]
    if case.extra_kind:
        findings.append({"kind": case.extra_kind, "explanation": case.extra_explanation,
                         "citations": [{"source": stage, "quote": case.quote}]})
    return {"verdict": case.verdict, "findings": findings, "next_step": case.next_step}
