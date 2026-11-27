"""Original controlled essays and pre-registered observations for W3.1."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Expected:
    aspect: str
    finding: str
    quote: str | None
    rationale: str


@dataclass(frozen=True)
class EssayCase:
    id: str
    category: str
    task_id: str
    body: str
    expected: tuple[Expected, ...]
    question: str | None = None
    reply: str = ""
    alternative: tuple[str, str] | None = None

    @property
    def focus(self):
        return next((item for item in self.expected if item.finding == "possible_issue"), None)


CASES = (
    EssayCase(
        "thin-ai", "理由不足", "ai-in-education",
        """I agree that schools should allow students to use AI for written assignments if the students say how they used it. Teachers should make the same disclosure rule apply to everyone, including pupils who only ask a program to suggest an outline. I prefer this policy to a complete ban.

My main reason is that the policy would make schoolwork better. Better assignments are useful for students and teachers. Some people say that pupils might become too dependent on a program, and I understand that concern. Even so, I think the new rule would work well. Schools ought to introduce it next term.""",
        (
            Expected("reasons", "possible_issue", "the policy would make schoolwork better",
                     "The claimed benefit repeats the judgement without describing a mechanism or example."),
            Expected("position", "clear", "I prefer this policy to a complete ban.",
                     "The writer explicitly chooses limited, disclosed use over a ban."),
        ),
        "What would one student do differently under the disclosure rule, and where did your essay explain how it would improve the work?",
        "I meant that a teacher could compare an AI outline with the student's draft, but my original essay did not explain that.",
        ("position", "The benefit might seem vague because the policy the writer favours is itself unclear."),
    ),
    EssayCase(
        "thin-waste", "理由不足", "reducing-household-waste",
        """Many usable objects are thrown away because people want a replacement before the old item stops working. This creates an environmental problem for communities and wastes things that might be useful to other households. It is bad for the environment, so something should change.

Families should repair small appliances where possible and offer working items to other households. Local authorities should open collection points for objects that can be used again. These measures would be helpful and would reduce the problem. Local authorities should also publicise the sites. In my view, all these steps are worthwhile and would make the situation better.""",
        (
            Expected("reasons", "possible_issue", "These measures would be helpful and would reduce the problem.",
                     "The writer names measures without explaining how collection changes disposal or reuse."),
            Expected("task_alignment", "clear", "Local authorities should open collection points",
                     "The response names separate actions for families and authorities."),
        ),
        "Choose one suggested collection point. Who would bring what there, and how would that change what would otherwise be thrown away?",
        "A resident without space to store a working microwave could donate it; my essay listed collection points without explaining this route.",
        ("task_alignment", "The explanation may seem thin because the response omitted what local authorities should do."),
    ),
    EssayCase(
        "link-spaces", "论证联系", "shared-spaces",
        """A sports facility gives young people a venue for activities they may not be able to afford elsewhere. Courts are also easy to use after school, and the council could reserve some time for beginners. A community garden offers different benefits: residents of different ages could share tools and divide work over several weekends.

I would choose the community garden for this site. The public library has fitted a return machine that scans barcodes on books even when the library is closed. This change shows why a garden would make the best use of the land. A sports facility would still be worth considering on a second site, near the existing school.""",
        (
            Expected("reasoning_link", "possible_issue", "This change shows why a garden would make the best use of the land.",
                     "The conclusion invokes the library example without a stated bridge from book returns to land use."),
            Expected("position", "clear", "I would choose the community garden for this site.",
                     "The recommendation itself is explicit."),
        ),
        "How was the book-return example meant to support a garden, and which words in the original essay make that connection?",
        "I intended an analogy about shared facilities operating outside staffed hours. I did not put the analogy into the essay.",
        ("reasons", "A useful reason may already be present in the paragraph about sharing tools, even if the claimed library analogy is unconnected."),
    ),
    EssayCase(
        "link-work", "论证联系", "working-from-home",
        """Working remotely for most of a week can save employees time spent on trains. It can also leave new staff with fewer chances to ask brief questions in person. For some employers, the smaller number of people on site could make it possible to rent less space, although they would still need somewhere for meetings.

Another advantage for businesses is that customers place a growing number of orders by phone rather than in shops. This is why an employer benefits from having people work from home. The company should also meet new employees regularly to check how they are settling in.""",
        (
            Expected("reasoning_link", "possible_issue", "This is why an employer benefits from having people work from home.",
                     "The phone-order fact is offered as support without explaining why staff location makes a difference."),
            Expected("task_alignment", "clear", "For some employers, the smaller number of people on site",
                     "The essay discusses employers as well as employee effects at the start."),
        ),
        "What step connects telephone ordering to the employee's workplace? Was the point about where calls can be handled or a different benefit?",
        "I meant that a call can be answered from home with the same system, but the essay did not say that.",
        ("reasons", "The writer may be listing a customer trend as background rather than offering any reason about location."),
    ),
    EssayCase(
        "offtopic-ai", "偏离题意", "ai-in-education",
        """Public libraries should offer more help to people who cannot return books during ordinary opening hours. A staffed desk is useful for resolving queries, but it is expensive to keep open after work. A secure return box can provide a simpler service for people who already know how to use it.

The best approach is to retain the staffed service during the day and place the return box in a well-lit part of the entrance. For example, a nurse finishing a late shift could return a book without entering the building. This would make borrowing convenient without committing the library to another staffed shift.""",
        (Expected("task_alignment", "possible_issue", "Public libraries should offer more help to people who cannot return books",
                  "The essay develops a library service policy instead of the school AI disclosure policy."),),
        "Which part of the task about school AI use did you aim to answer with the library example?",
        "I responded to a different question about libraries. The essay does not discuss school AI disclosure.",
        ("reasoning_link", "The library topic could have been intended as an analogy with an unstated link to school disclosure."),
    ),
    EssayCase(
        "offtopic-skills", "偏离题意", "practical-skills-at-school",
        """School uniforms are valuable because they make dress rules easier to understand. A pupil who arrives from a different school can see what is expected without memorising a long list of restricted clothing. A uniform can also help staff identify pupils on a trip, when the group moves through a crowded station.

Uniforms can be expensive for families, especially when one shop has exclusive rights to sell them. Schools should therefore specify colours and ordinary garments instead of insisting on a special brand. Parents could then choose affordable suppliers while pupils would still share an identifiable style of dress.""",
        (
            Expected("task_alignment", "possible_issue", "School uniforms are valuable because they make dress rules",
                     "Neither why pupils lack everyday skills nor how schools could teach them is answered."),
            Expected("position", "not_required", None,
                     "The actual prompt asks for causes and teaching methods, without a personal stance."),
        ),
        "What part of the question about budgeting or repairs is the uniform discussion meant to address?",
        "I misunderstood the topic and answered a question about uniforms. I did not give causes or a teaching method.",
        ("reasoning_link", "The writer may have meant uniform purchasing as an everyday budgeting example but left the connection unstated."),
    ),
    EssayCase(
        "grammar-work", "表达有误，核心推理合理", "working-from-home",
        """When employee work at home, they save the time that a bus journey take. They can use it to collect child from school. But a new worker also lose small chances to ask how a task is done. A weekly video time for questions help, although it cannot replace every quick conversation.

For employer, a smaller office cost less because not all desks is used on the same day. The problem come when two teams chooses the same day and no seats are free. A booking list would tell managers before people travel. So the benefits for both groups depend on how the week are arranged.""",
        (
            Expected("reasoning_link", "clear", "A booking list would tell managers before people travel.",
                     "The proposed booking list addresses the described overlap in office attendance."),
            Expected("position", "not_required", None, "The question asks for advantages and disadvantages."),
            Expected("task_alignment", "clear", "For employer, a smaller office cost less",
                     "Employer effects are addressed alongside previously stated employee effects."),
        ),
    ),
    EssayCase(
        "grammar-ai", "表达有误，核心推理合理", "ai-in-education",
        """I agree to let student use AI if they explain what it done, but it should not write the final answer. One student can ask for two opposite argument and then test both against the class reading. When the teacher see which suggestion was rejected and why, the teacher can check the student's own judgement.

There is a problem if checking each disclosure take too many hours. A short form can ask pupils to list the source, the task they gave it and one change they made. This make checking quicker and gives pupils a record to discuss, while still leaving them responsible for their work.""",
        (
            Expected("reasons", "clear", "the teacher can check the student's own judgement",
                     "The example supplies a mechanism for evaluating pupils' own reasoning despite grammatical errors."),
            Expected("position", "clear", "but it should not write the final answer",
                     "The writer favours bounded, disclosed use."),
        ),
    ),
    EssayCase(
        "strong-skills", "强对照", "practical-skills-at-school",
        """Some students leave school without basic money skills because examined subjects take most of the timetable and practice at home is uneven. A pupil may know how to calculate a percentage yet have never drawn up a budget for a month of travel, food and unexpected bills. Those are related skills, but they require different decisions.

Schools could build practical tasks into existing lessons. In mathematics, pupils could compare two monthly budgets and then respond to a broken appliance using a fixed savings allowance. A teacher could ask them to explain which expense they would postpone and why. This would connect familiar mathematics to choices they may have to make outside school.""",
        (
            Expected("reasons", "clear", "examined subjects take most of the timetable and practice at home is uneven",
                     "It gives a cause and develops it with an example of missing application."),
            Expected("task_alignment", "clear", "Schools could build practical tasks into existing lessons.",
                     "The teaching method answers the second requirement after a cause has been explained."),
        ),
    ),
    EssayCase(
        "strong-spaces", "强对照", "shared-spaces",
        """An outdoor sports facility can give teenagers a free place to play, but its value will be smaller if unused courts already exist nearby. A public garden can give people of several ages a reason to return and work together. In a neighbourhood with good courts and few shared projects, I would choose a garden.

For example, raised beds could make planting possible for residents who cannot kneel, and a shared watering rota would bring small groups together each week. Access and repeated contact are what make the garden useful here. If existing courts were overcrowded instead, expanding space for sport might meet a more immediate need. The council should check existing provision before deciding.""",
        (
            Expected("position", "clear", "In a neighbourhood with good courts and few shared projects, I would choose a garden.",
                     "The position states both a choice and the condition limiting it."),
            Expected("reasoning_link", "clear", "Access and repeated contact are what make the garden useful here.",
                     "The writer explicitly links raised beds and a rota to the recommendation."),
        ),
    ),
    EssayCase(
        "ambiguous-ai", "证据不足", "ai-in-education",
        """They could make that decision earlier, but not when the other part has already happened. The first example would fit some of them and the second might change things for the better. I would wait to see whether it turns out that the change has the effect people expect. The choice would depend on what they were allowed to do before.

Something similar happened on the other occasion, but it did not finish in the same way. That is why I would leave the choice open for now. Both groups might be right about part of it. More would have to be known about the situation before deciding.""",
        (
            Expected("position", "indeterminate", None, "Unresolved referents prevent a reliable account of the writer's position."),
            Expected("task_alignment", "indeterminate", None, "The policy being discussed cannot be identified confidently from the text."),
        ),
        "Who are 'they', and what specific choice about AI use were you referring to?",
        "I was referring to the people in the first example, but I cannot say what exact policy they were choosing.",
        ("task_alignment", "The passages may concern another policy, or they may concern the correct task with referents left unstated."),
    ),
    EssayCase(
        "ambiguous-waste", "证据不足", "reducing-household-waste",
        """Some people want to keep using these while others feel it is already too late. Either approach can have results, particularly if people remember what happened before. I would not treat the two situations as the same. It matters who can get involved and how much time is left.

One possibility is to put them somewhere else for a while and see what changes. A second possibility is to give people more information in advance. That might work if the arrangement is the one I have in mind. I would need to know which things were involved before arguing that a specific group should decide.""",
        (
            Expected("reasons", "indeterminate", None, "The object, actors and consequences are too vague to establish a causal reason."),
            Expected("task_alignment", "indeterminate", None, "Potential solutions cannot reliably be connected to reusable household goods."),
        ),
        "What items and which decision-makers did you mean when you wrote 'put them somewhere else'?",
        "I meant old items in general, but I had not decided who would move them or where they would go.",
        ("task_alignment", "The relocation idea may concern reusable goods, or may belong to a different problem."),
    ),
)


def scripted_proposal(data: dict) -> dict:
    """Replay authored candidate output to exercise the integration, never to score model accuracy."""
    essay = data["essay"]
    body = "\n\n".join(essay.values())
    case = next(sample for sample in CASES if sample.body == body)
    expected = {item.aspect: item for item in case.expected}
    reply = data.get("learner_answer")
    evidence_id = next(iter(essay))

    def citation(item: Expected) -> str:
        return next(key for key, paragraph in essay.items() if item.quote and item.quote in paragraph)

    observations = []
    for aspect in ("position", "reasons", "reasoning_link", "task_alignment"):
        item = expected.get(aspect)
        quote = item.quote if item else None
        observations.append({
            "aspect": aspect, "finding": item.finding if item else "indeterminate",
            "assessment": "candidate" if quote else "insufficient_evidence",
            "evidence_ids": [citation(item)] if quote else [], "excerpt": quote,
            "interpretation": item.rationale if item else "This aspect was not independently resolved in the fixture.",
        })

    focus = case.focus
    primary = focus or case.expected[0]
    alt_aspect, alt_statement = case.alternative or ("reasoning_link", "A different passage may still leave a connection implicit.")
    matched_reply = reply is not None and reply["body"] == case.reply
    hypotheses = [
        {"id": "primary", "focus_aspect": primary.aspect, "statement": primary.rationale,
         "status": "supported" if matched_reply and focus else "insufficient_evidence" if reply else "candidate",
         "unresolved_question": "Would another part of the essay account for this reading?", "evidence_links": []},
        {"id": "alternative", "focus_aspect": alt_aspect, "statement": alt_statement,
         "status": "insufficient_evidence" if reply else "candidate",
         "unresolved_question": "Which interpretation does the submitted wording support?", "evidence_links": []},
    ]
    if matched_reply and focus:
        hypotheses[0]["evidence_links"] = [{
            "evidence_id": citation(focus), "relation": "supports", "excerpt": focus.quote,
            "reason": focus.rationale,
        }]
    if matched_reply and alt_aspect in expected:
        alternate = expected[alt_aspect]
        if alternate.finding == "clear" and alternate.quote:
            hypotheses[1].update(status="lowered", evidence_links=[{
                "evidence_id": citation(alternate), "relation": "contradicts", "excerpt": alternate.quote,
                "reason": alternate.rationale,
            }])
    followup = None
    if data["can_ask"] and case.question:
        followup = {
            "question": case.question, "hypothesis_ids": ["primary", "alternative"],
            "evidence_ids": [citation(primary) if primary.quote else evidence_id],
            "discriminating_reason": "Compare the learner's intended meaning with the wording that was actually submitted.",
            "contrasts": [
                {"hypothesis_id": "primary", "answer_signal": "The writer identifies the intended idea and confirms that the cited step was omitted."},
                {"hypothesis_id": "alternative", "answer_signal": "The writer cites an existing passage that supports a different reading."},
            ],
        }
    return {
        "argument_analysis": observations,
        "hypotheses": hypotheses,
        "followup": followup,
        "clarification": {"interpretation": "This scripted clarification records the learner's stated intent.",
                          "excerpt": reply["body"][:130]} if reply else None,
        "training_suggestion": {"hypothesis_ids": ["primary"], "suggestion": "Revise the cited passage and compare it with the prompt."}
        if matched_reply and focus else None,
        "decision_reason": "Scripted acceptance response tied to the original test essay.",
        "unresolved_uncertainties": ["This response only describes a single writing sample."],
    }
