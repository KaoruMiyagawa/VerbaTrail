"""Original, narrowly scoped writing prompt for initial assessment collection."""

from dataclasses import dataclass

from app.content.writing_practice import TASKS, PracticeTask
from app.content.writing_task_one import TASK_ONE, AcademicChartTask

TASK_ID = "writing-initial-community-land-use"
TASK_VERSION = "writing-initial-community-land-use-v1"
PROMPT_ID = "community-land-use-choice"
PROMPT_VERSION = "community-land-use-choice-v1"
SUBMISSION_SOURCE = "assessment_writing_submission"
MAX_CHARACTERS = 20000

PROMPT = {
    "task_id": TASK_ID,
    "task_version": TASK_VERSION,
    "prompt_id": PROMPT_ID,
    "prompt_version": PROMPT_VERSION,
    "text": (
        "Some towns have unused land that could become either a community garden "
        "or an outdoor sports area. Which use would benefit local residents more? "
        "Give reasons for your choice and consider the alternative."
    ),
    "instructions": "Write one response in English. Support your view with reasons and examples. You may save a draft before submitting your final response.",
    "suggested_words": 250,
    "max_characters": MAX_CHARACTERS,
    "source": "Original prompt written for VerbaTrail; no IELTS test material used.",
    "scope": "One original Task 2-style response collection task; it does not cover the full IELTS Writing test.",
}

LIMITATIONS = [
    "This task collects one text response and is not a calibrated writing proficiency measurement.",
    "Word count, paragraph count, completion, and editing activity do not establish writing ability or an IELTS Writing Band.",
    "Task Response, Coherence and Cohesion, Lexical Resource, and Grammatical Range and Accuracy are not assessed.",
]


@dataclass(frozen=True)
class WritingContent:
    prompt: dict
    title: str
    topic_id: str
    response_focus: str | None = None


LEGACY = WritingContent(PROMPT, "Community garden or sports area", "community-land-use")

# The wording of a published free-practice version must stay fixed. The guided
# task has a separate version and uses the same original text.
GUIDED_FOCUS = {
    "shared-spaces": ("community-land-use", "discuss both uses of the land and give your opinion"),
    "ai-in-education": ("school-ai-policy", "explain how far you agree with allowing AI use with disclosure"),
    "working-from-home": ("workplace-location", "explain the benefits and drawbacks for employees and employers"),
    "reducing-household-waste": ("household-reuse", "explain the problems and suggest measures for households and local authorities"),
    "practical-skills-at-school": ("school-life-skills", "explain why students may lack these skills and how schools could teach them"),
}


def _guided(task: PracticeTask) -> WritingContent:
    topic, focus = GUIDED_FOCUS[task.task_id]
    return WritingContent({
        "task_id": task.task_id,
        "task_version": f"guided-{task.version}",
        "prompt_id": task.task_id,
        "prompt_version": task.version,
        "text": task.prompt,
        "instructions": f"Write one response in English. {task.instruction}",
        "suggested_words": task.suggested_words,
        "max_characters": task.max_characters,
        "source": PROMPT["source"],
        "scope": "One original Task 2-style guided writing practice.",
        "title": task.title,
        "checklist": task.checklist,
    }, task.title, topic, focus)


GUIDED_TASKS = {task_id: _guided(TASKS[task_id]) for task_id in GUIDED_FOCUS}


def _academic_chart(task: AcademicChartTask) -> WritingContent:
    return WritingContent({
        "task_id": task.task_id, "task_version": task.version, "prompt_id": task.task_id,
        "prompt_version": task.version, "title": task.chart.title, "text": task.prompt,
        "instructions": "Write an overview and support your main comparisons with data from the chart.",
        "suggested_words": 150, "max_characters": MAX_CHARACTERS,
        "source": "Original VerbaTrail prompt and fictional chart data.",
        "scope": "Original Academic Task 1-style guided practice.",
        "checklist": ("Summarise the main features.", "Compare selected details with accurate values and units."),
        "chart": task.chart.model_dump(mode="json"),
    }, task.chart.title, task.task_id)


ACADEMIC_CHART_TASKS = {task.task_id: _academic_chart(task) for task in TASK_ONE}
STARTABLE_TASKS = GUIDED_TASKS | ACADEMIC_CHART_TASKS
BY_VERSION = {item.prompt["task_version"]: item for item in (LEGACY, *STARTABLE_TASKS.values())}
