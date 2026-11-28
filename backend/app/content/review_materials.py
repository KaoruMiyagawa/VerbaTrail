"""Original independent prompts and versioned materials available for spaced review."""
from hashlib import sha256

from app.content import listening_tutorial as listening
from app.content import reading_tfng_tutorial as reading
from app.content import reading_tfng_tutorial_v2 as reading_v2
from app.content.listening_l2 import L2_TRANSFERS, MATERIALS as LISTENING_MATERIALS, AUDIO_VERSION
from app.content.listening_l2_audio import AUDIO_METADATA

VERSION = "cross-skill-review-v1"


def reading_material_key(text: str) -> str:
    return "reading:" + sha256(" ".join(text.split()).casefold().encode()).hexdigest()


def listening_material_key(item_id: str) -> str:
    return "listening:" + item_id


def reading_pool(cause):
    items = [(item, reading_v2.VERSION) for causes, item in reading_v2.TRANSFER_CATALOG if cause in causes]
    if cause in {reading.BOUNDARY, reading.INFERENCE}:
        items.extend((item, reading.VERSION) for item in reading.TRANSFERS if item.answer == "not_given")
    for item, version in items:
        yield reading_material_key(item.material), {
            "version": version, "id": item.id, "prompt": item.prompt, "passage": item.material,
            "options": ["true", "false", "not_given"], "answer": item.answer,
            "explanation": item.explanation, "quote": item.quote,
        }


def listening_pool(cause):
    for item in (*L2_TRANSFERS.get(cause, ()), *listening.TRANSFERS.get(cause, ())):
        yield listening_material_key(item.id), {
            "version": item.audio_version, "id": item.id, "title": item.scenario, "prompt": item.question,
            "options": list(item.options), "answer": item.options[item.correct_index],
            "audio_url": item.audio_url, "explanation": item.explanation, "quote": item.transcript,
        }
    for lesson in LISTENING_MATERIALS:
        for question in lesson["questions"]:
            if question["focus"] != cause or question["kind"] != "single_choice":
                continue
            first, last = question["turns"]
            turns = AUDIO_METADATA[lesson["id"]]["turns"]
            yield listening_material_key(lesson["id"]), {
                "version": AUDIO_VERSION, "id": lesson["id"], "prompt": question["prompt"],
                "options": list(question["options"]), "answer": question["answer"],
                "audio_url": f"/audio/listening/{AUDIO_VERSION}/{lesson['id']}.mp3",
                "start_seconds": turns[first][0], "end_seconds": turns[last][1],
                "explanation": question["explanation"],
            }


def practice_material(skill, cause):
    if skill == "listening":
        item = listening.PRACTICE.get(cause)
        if item:
            return {"id": item.id, "version": item.audio_version, "prompt": item.question,
                    "audio_url": item.audio_url, "options": list(item.options),
                    "answer": item.options[item.correct_index], "explanation": item.explanation}
    if skill == "reading":
        item = reading_v2.PRACTICE.get(cause)
        if item:
            return {"id": item.id, "version": reading_v2.VERSION, "prompt": item.prompt, "passage": item.material,
                    "options": ["true", "false", "not_given"], "answer": item.answer, "explanation": item.explanation}
    return None


WRITING_TOPICS = (
    ("night-library", "A town can extend its library hours or open a second study room. Which should it do first?"),
    ("repair-school", "A school could offer a weekly repair class or a weekly cooking class. Which would benefit students more?"),
    ("community-kitchen", "A vacant shop could become a community kitchen or a tool-lending centre. Which would you support?"),
    ("park-routes", "Should a park improve its signs first or make more paths accessible?"),
)
WRITING_FOCUS = {
    "position": "State a clear position early and return to that position in your conclusion.",
    "task_alignment": "Answer the task directly and address each option in your comparison.",
    "reason_development": "Explain how one specific reason supports your choice, then develop a concrete example.",
    "reasons": "Develop one reason with a specific example and explain how it supports your choice.",
    "reasoning_link": "Make the link between your example and your position explicit.",
}

SPEAKING_TOPICS = {
    1: (
        ("weather-app", "Do you usually check the weather before leaving home? Why or why not?"),
        ("waiting-time", "What do you do when you have ten minutes to wait somewhere?"),
        ("quiet-errand", "Which small errand do you most enjoy doing, and why?"),
    ),
    2: (
        ("borrowed-room", "Describe a room you used for a special purpose.", ["Where it was", "Why you used it", "What you did there", "Explain what made the room suitable."]),
        ("changed-plan", "Describe a plan you changed at short notice.", ["What you planned", "What changed", "What you did instead", "Explain how the change turned out."]),
        ("useful-notebook", "Describe a time you recorded something useful in a notebook.", ["What you wrote", "Where you were", "How you used it later", "Explain why you kept the note."]),
    ),
    3: (
        ("late-buses", "What should a town consider when deciding whether to run buses later in the evening?"),
        ("shared-offices", "How might shared offices affect the way people and small businesses collaborate?"),
        ("neighbour-help", "In what circumstances should local governments support neighbourhood volunteer projects?"),
    ),
}
SPEAKING_FOCUS = {
    "direct": "Give a clear response early and keep it focused on the question.",
    "detail": "Develop your response with specific reasons, examples or relevant details.",
    "organization": "Connect the main points so a listener can follow the response.",
    "language": "Use precise words and sentence structures that convey your meaning.",
    "delivery": "Record a complete response and listen back for repetitions or unusually long gaps.",
}


def production_pool(skill, competency, cause, part):
    if skill == "writing":
        for key, prompt in WRITING_TOPICS:
            yield "writing:r1-" + key, {"id": "r1-" + key, "version": VERSION, "prompt": prompt,
                                        "instruction": WRITING_FOCUS.get(cause, WRITING_FOCUS.get(competency))}
    else:
        for key, prompt, *cues in SPEAKING_TOPICS[part]:
            yield "speaking:r1-" + key, {"id": "r1-" + key, "version": VERSION, "prompt": prompt,
                "part": part, "cues": cues[0] if cues else [], "instruction": SPEAKING_FOCUS[cause]}
