"""Accept all five guided Writing tasks in a disposable Windows Electron profile."""

import argparse
from contextlib import ExitStack
from pathlib import Path
import re

from playwright.sync_api import expect, sync_playwright

from app.content.writing_initial_assessment import GUIDED_TASKS
from scripts.verify_writing_d4_browser import ESSAY_EDITOR, LEARNER, button, heading
from scripts.verify_writing_d4_desktop import open_desktop, practice_and_transfer, watch_backend
from scripts.writing_d4_harness import RUNS, WritingRun, local_port, scratch

ESSAYS = {
    "shared-spaces": (
        "A community garden gives residents a shared project, while sports facilities offer space for exercise.",
        "I would choose a garden where courts already exist because residents could work together throughout the year.",
    ),
    "ai-in-education": (
        "Schools should permit limited AI use in writing assignments when students disclose exactly what they used it for.",
        "Comparing a suggested counterargument with class evidence can reveal gaps in a student's reasoning.",
    ),
    "working-from-home": (
        "Working from home saves commuting time and can reduce employers' need for office space.",
        "New colleagues may receive less informal guidance, so teams need scheduled opportunities to ask questions.",
    ),
    "reducing-household-waste": (
        "Discarding usable appliances wastes the materials and labour invested in making them.",
        "Households can donate functioning items, and councils can arrange collection points for people without cars.",
    ),
    "practical-skills-at-school": (
        "Some students leave school without budgeting skills because their classes prioritise material covered in exams.",
        "Schools can give students a monthly budget and ask them to explain choices when an unexpected bill arrives.",
    ),
}

TRANSFER_ANSWERS = {
    "night-sky": "I would run shorter sessions because a late visitor could still join a full demonstration at the next start time.",
    "theatre-sound": "I would offer a description by email because someone arriving just before the show could read it in advance.",
    "wetland-path": "I would schedule quiet periods because the birds returned soon after visitors left, which gives them undisturbed time.",
    "train-platform": "I would add overhead signs because a passenger could still find the platform when several arrivals make the junction busy.",
    "music-collection": "I would digitise the concert tapes first because a deteriorating recording may become unreadable while staff catalogue the interviews.",
}


def open_guide(page):
    page.get_by_role("link", name="Writing 写作 可练习 进入写作").click()
    button(page, "开始或继续引导写作").click()
    expect(heading(page, "引导写作")).to_be_visible()


def complete_task(page, api, task_id):
    content = GUIDED_TASKS[task_id]
    with page.expect_response(lambda r: r.url.endswith(RUNS) and r.request.method == "POST") as created:
        button(page, "新建写作记录").click()
    assert created.value.ok
    run = WritingRun(api, created.value.json()["run_id"], LEARNER)
    chooser = page.get_by_label("题目", exact=True)
    expect(chooser.locator("option")).to_have_count(len(GUIDED_TASKS) + 1)
    chooser.select_option(task_id)
    button(page, "开始 Writing").click()
    expect(heading(page, content.title)).to_be_visible()
    expect(page.locator(".assessment-writing-question")).to_have_text(content.prompt["text"])
    page.get_by_text("本题写作自查", exact=True).click()
    expect(page.get_by_text(content.prompt["checklist"][0], exact=True)).to_be_visible()

    first, second = ESSAYS[task_id]
    essay = f"{first}\n\n{second}"
    answer = f"The second paragraph addresses part of the task: {second}"
    revision = f"{second} That point matters because it connects the example to a consequence the reader can evaluate."
    page.locator(ESSAY_EDITOR).fill(essay)
    button(page, "保存服务端草稿").click()
    expect(page.locator("#assessment-writing-save-state")).to_contain_text("服务端草稿已保存")
    assert run.call("GET")["draft"]["body"] == essay
    if task_id == "ai-in-education":
        page.reload()
        expect(heading(page, content.title)).to_be_visible()
        expect(page.locator(ESSAY_EDITOR)).to_have_value(essay)
    button(page, "正式提交作文").click()
    expect(heading(page, "作文已提交 · 写作能力未评估")).to_be_visible()
    submission = run.call("GET")["submission"]
    assert submission["body"] == essay and submission["task_version"] == content.prompt["task_version"]
    practice_and_transfer(page, run, essay=essay, answer=answer, revision=revision, transfer_answers=TRANSFER_ANSWERS)
    diagnostic = run.call("GET", "/diagnostic/session")
    assert content.response_focus in diagnostic["initial"]["outcome"]["followup"]["question"]
    assert diagnostic["followup"]["answer"]["body"] == answer and diagnostic["verified_conclusion"] is None
    practice = run.call("GET", "/training")
    assert practice["plan"]["task_prompt"] == content.prompt["text"] and practice["revision"]["body"] == revision
    transfer = run.call("GET", "/transfer")
    assert transfer["task"]["topic_id"] != content.topic_id and not transfer["repeated_exposure"]
    assert transfer["response"]["observation"]["evaluation_status"] == "not_assessed"
    assert transfer["response"]["lineage"]["original_submission_id"] == submission["submission_id"]
    print(f"Electron: completed {content.title} → {transfer['task']['title']}.", flush=True)
    return run.run_id, (submission, diagnostic, practice, transfer)


def reopen_task(page, api, task_id, run_id, records):
    content = GUIDED_TASKS[task_id]
    history = page.locator("section").filter(has=heading(page, "引导写作记录"))
    record = history.get_by_role("button", name=re.compile(re.escape(content.title)))
    record.click()
    expect(record).to_have_attribute("aria-pressed", "true")
    # If the selected run opens directly in transfer, return to its original result.
    returned = button(page, "返回 Writing 结果")
    submitted = heading(page, "作文已提交 · 写作能力未评估")
    returned.or_(submitted).wait_for()
    if returned.is_visible():
        returned.click()
    expect(submitted).to_be_visible()
    expect(page.locator(".assessment-writing-result")).to_contain_text(records[0]["body"])
    button(page, "打开作文诊断").click()
    expect(page.locator(".assessment-writing-diagnostic")).to_contain_text(records[1]["followup"]["answer"]["body"])
    expect(heading(page, "原文与正式修订对照")).to_be_visible()
    button(page, "进入独立迁移").click()
    expect(page.get_by_role("region", name="迁移作答记录")).to_contain_text(records[3]["response"]["body"])
    run = WritingRun(api, run_id, LEARNER)
    restored = (run.call("GET")["submission"], run.call("GET", "/diagnostic/session"),
                run.call("GET", "/training"), run.call("GET", "/transfer"))
    assert restored == records


def run_check(playwright, executable):
    with scratch() as directory:
        profile = Path(directory) / "guided-profile"
        profile.mkdir()
        port = local_port()
        records = {}
        params = {"learner_id": LEARNER}
        with ExitStack() as observation:
            with open_desktop(playwright, executable, profile, port) as (page, api, process):
                _, stopped = observation.enter_context(watch_backend(process.pid, profile, port))
                free = api.post("/api/v1/writing/sessions", json=params | {"task_id": "ai-in-education"})
                free_path = f"/api/v1/writing/sessions/{free.raise_for_status().json()['session_id']}"
                api.post(f"{free_path}/revisions", params=params, json={
                    "body": "This is my independent free-writing history.",
                    "version": 0, "idempotency_key": "w22-free-practice-history",
                }).raise_for_status()
                free_history = api.get(free_path, params=params).raise_for_status().json()
                open_guide(page)
                for task_id in GUIDED_TASKS:
                    records[task_id] = complete_task(page, api, task_id)
                assert len({result[3]["task"]["material_id"] for _, result in records.values()}) == len(records)
            stopped()

        with ExitStack() as observation:
            with open_desktop(playwright, executable, profile, port) as (page, api, process):
                _, stopped = observation.enter_context(watch_backend(process.pid, profile, port))
                open_guide(page)
                for task_id, (run_id, saved) in records.items():
                    reopen_task(page, api, task_id, run_id, saved)
                assert api.get(free_path, params=params).raise_for_status().json() == free_history
            stopped()
        print("Electron: all five records restored through transfer after relaunch; free-writing history matched.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--electron", type=Path, required=True, help="VerbaTrail Windows shortcut target")
    args = parser.parse_args()
    with sync_playwright() as playwright:
        run_check(playwright, args.electron.resolve(strict=True))


if __name__ == "__main__":
    main()
