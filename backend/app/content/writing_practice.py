"""Original, versioned Task 2 prompts for free writing practice."""

from typing import Literal

from pydantic import BaseModel


MAX_LENGTH = 20000
DEFAULT_TASK_ID = "shared-spaces"
INSTRUCTION = "Give reasons for your answer and include relevant examples from your knowledge or experience."
QuestionType = Literal["discussion", "opinion", "advantages_disadvantages", "problem_solution", "two_part"]


class Task(BaseModel):
    version: str
    title: str
    prompt: str
    instruction: str
    suggested_words: int
    max_characters: int
    checklist: list[str]


class PracticeTask(Task):
    task_id: str
    theme: str
    question_type: QuestionType
    instruction: str = INSTRUCTION
    suggested_words: int = 250
    max_characters: int = MAX_LENGTH


TASKS = {task.task_id: task for task in (
    PracticeTask(
        task_id=DEFAULT_TASK_ID,
        version="writing-shared-spaces-v1",
        title="Shared spaces for neighbourhoods",
        theme="社区与城市空间",
        question_type="discussion",
        prompt=(
            "Some local councils turn unused land into community gardens, while others use it "
            "for outdoor sports facilities. Discuss both views and give your own opinion."
        ),
        checklist=[
            "我是否分别解释了社区花园和户外运动设施各自的价值？",
            "我的观点是否清楚，理由和例子是否直接支持它？",
            "每段是否围绕一个清楚的重点展开？",
            "我是否通读了全文并检查容易混淆的措辞和句子？",
        ],
    ),
    PracticeTask(
        task_id="ai-in-education",
        version="writing-ai-in-education-v1",
        title="Artificial intelligence in education",
        theme="教育与科技",
        question_type="opinion",
        prompt=(
            "Some schools are considering allowing students to use artificial intelligence tools "
            "when preparing written assignments, provided that they explain how they used them. "
            "To what extent do you agree or disagree with this policy?"
        ),
        checklist=[
            "我是否清楚说明了自己同意或反对这项政策的程度？",
            "我讨论的是允许使用工具并说明用途这项政策，而非泛谈人工智能吗？",
            "我是否用具体的作业场景解释了政策可能怎样影响学习？",
            "如果我有保留条件，是否解释了为什么这些条件重要？",
        ],
    ),
    PracticeTask(
        task_id="working-from-home",
        version="writing-working-from-home-v1",
        title="Working from home",
        theme="工作与职场",
        question_type="advantages_disadvantages",
        prompt=(
            "In some workplaces, employees can choose to work from home for most of the week "
            "instead of going to an office. What are the advantages and disadvantages of this "
            "arrangement for employees and employers?"
        ),
        checklist=[
            "我是否分析了这种安排的优点和缺点？",
            "我是否考虑了员工和雇主，而非只写其中一方？",
            "我是否解释了影响发生的原因，例如远程协作如何影响新员工？",
            "例子是否针对每周大部分时间在家办公这一安排？",
        ],
    ),
    PracticeTask(
        task_id="reducing-household-waste",
        version="writing-reducing-household-waste-v1",
        title="Reducing household waste",
        theme="环境与消费",
        question_type="problem_solution",
        prompt=(
            "In many communities, households throw away items that could still be used, such as "
            "clothing, furniture and small appliances. What problems does this create, and what "
            "measures could households and local authorities take to reduce this waste?"
        ),
        checklist=[
            "我是否解释了丢弃仍可使用的物品所造成的具体问题？",
            "我是否分别提出了家庭和地方政府可以采取的措施？",
            "我是否说明了某项措施如何减少浪费，而非只罗列建议？",
            "例子是否围绕可再使用的家庭物品？",
        ],
    ),
    PracticeTask(
        task_id="practical-skills-at-school",
        version="writing-practical-skills-at-school-v1",
        title="Learning practical skills at school",
        theme="学校与生活技能",
        question_type="two_part",
        prompt=(
            "Some secondary schools are considering adding classes on everyday skills such as "
            "planning a budget or repairing simple household items. Why might some students leave "
            "school without these skills? How could schools teach them effectively?"
        ),
        checklist=[
            "我是否回答了部分学生为什么没有学到这些生活技能？",
            "我是否回答了学校怎样有效教授这些技能？",
            "我是否给出了具体的课堂活动或实践任务，并解释其作用？",
            "两个问题是否都得到了充分展开？",
        ],
    ),
)}
