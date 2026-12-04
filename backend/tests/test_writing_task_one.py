from uuid import uuid4

from app.content.writing_task_one import TASK_ONE
from app.decision.writing_chart_check import chart_check

from tests.test_adaptive_study import choose, decide, start, sync


WRITING = "/api/v1/writing/academic-task-1"


def post(client, uri, payload):
    return client.post(uri, json=payload).raise_for_status().json()


def new_writing(client, card):
    run = post(client, "/api/v1/assessment-runs", {"idempotency_key": uuid4().hex})
    uri = f"/api/v1/assessment-runs/{run['run_id']}/writing"
    view = post(client, uri + "/start", {"task_id": card["task_id"], "prompt_version": card["version"]})
    return uri, view


def test_chart_check_distinguishes_direction_from_missing_evidence():
    chart = TASK_ONE[0].chart
    assert chart_check(chart, "In 2016, City Loop stood at 24%, rising to 48% in 2024.").status == "supported"
    assert chart_check(chart, "City Loop fell from 24% in 2016 to 48% in 2024.").status == "conflicting"
    assert chart_check(chart, "Did City Loop rise from 24% in 2016 to 48% in 2024?").status == "unclear"
    assert chart_check(chart, "City Loop rose from 24% in 2016 to 48% in 2024?").status == "unclear"
    assert chart_check(chart, "The chart shows a sustained rise in the share using City Loop.").status == "unclear"


def test_six_original_task_one_prompts_open_with_complete_chart_data(client, migrated_engine):
    cards = client.get(WRITING).raise_for_status().json()
    assert len(cards) == 6
    assert {card["kind"] for card in cards} == {"line", "bar", "table"}
    assert len({card["task_id"] for card in cards}) == 6
    for card in cards:
        _, view = new_writing(client, card)
        prompt = view["prompt"]
        chart = prompt["chart"]
        assert prompt["suggested_words"] == 150 and prompt["task_version"] == card["version"]
        assert chart["kind"] == card["kind"] and len(chart["categories"]) >= 3
        assert len(chart["series"]) >= 2
        assert all(len(series["values"]) == len(chart["categories"]) for series in chart["series"])
        assert not {"answer", "chart_check", "solution"} & set(prompt)


def test_agent_writing_chart_lesson_quotes_real_text_and_checks_unseen_transfer(client, migrated_engine):
    cards = client.get(WRITING).raise_for_status().json()
    first = next(card for card in cards if card["task_id"] == "bus-pass-use")
    exposed = next(card for card in cards if card["task_id"] != first["task_id"] and card["kind"] == "line")
    new_writing(client, exposed)
    plan = decide(client)
    task = next(item for item in plan["candidates"] if item["tool"] == "writing_sample"
                and item["source"]["task_id"] == first["task_id"])
    sample = start(client, plan, task)
    run = sample["execution"]["run_id"]
    uri = f"/api/v1/assessment-runs/{run}/writing"
    view = client.get(uri).raise_for_status().json()
    original = "The chart shows local bus travel.\n\nCity Loop rose from 24% in 2016 to 84% in 2024."
    post(client, uri + "/submit", {
        "body": original, "version": view["draft"]["version"], "task_version": view["task_version"],
        "prompt_version": view["prompt"]["prompt_version"], "prompt_id": view["prompt"]["prompt_id"],
        "idempotency_key": uuid4().hex,
    })
    review = sync(client, sample)["result"]["teaching"]
    assert review["quote"] in original and "48" in review["explanation"]
    diagnosis = decide(client)
    assert choose(diagnosis)["action"] == "diagnose"
    start(client, diagnosis)
    session = client.get(uri + "/diagnostic/session").raise_for_status().json()
    assert session["chart_check"]["status"] == "conflicting"
    assert session["chart_check"]["quote"] in original
    initial = session["initial"]
    assert "two values" in initial["outcome"]["followup"]["question"]
    post(client, uri + "/diagnostic/answer", {
        "body": "I copied the end value incorrectly.", "question_id": initial["id"],
        "allow_model": False, "idempotency_key": uuid4().hex,
    })
    assert sync(client, diagnosis)["state"] == "completed"
    practice = decide(client)
    assert choose(practice)["action"] == "practice"
    start(client, practice)
    training = client.get(uri + "/training").raise_for_status().json()
    assert training["plan"]["chart"]["title"] == view["prompt"]["chart"]["title"]
    revised = post(client, uri + "/training/submit", {
        "body": "City Loop rose from 24% in 2016 to 48% in 2024.",
        "version": training["draft"]["version"], "idempotency_key": uuid4().hex,
    })
    assert revised["revision"]["feedback"]["chart_check"]["status"] == "supported"
    assert sync(client, practice)["state"] == "completed"
    next_plan = decide(client)
    assert choose(next_plan)["action"] == "transfer"
    start(client, next_plan)
    assignment = client.get(uri + "/transfer").raise_for_status().json()
    assert not assignment["repeated_exposure"]
    assert assignment["task"]["material_id"] not in {first["task_id"], exposed["task_id"]}
    assert assignment["response"] is None
    chart = assignment["task"]["chart"]
    series = chart["series"][0]
    before, after = series["values"][0], series["values"][-1]
    direction = "rose" if after > before else "fell"
    body = f"{series['label']} {direction} from {before} in {chart['categories'][0]} to {after} in {chart['categories'][-1]}."
    checked = post(client, uri + "/transfer/submit", {
        "body": body, "version": assignment["draft"]["version"], "idempotency_key": uuid4().hex,
    })
    observation = checked["response"]["observation"]
    assert observation["chart_check"]["status"] == "supported"
    assert observation["chart_comparison"] == "improvement_observed"
    assert not observation["ability_evidence_valid"]
    assert client.get(uri + "/transfer").raise_for_status().json() == checked
    assert sync(client, next_plan)["result"]["teaching"]["quote"] == body

