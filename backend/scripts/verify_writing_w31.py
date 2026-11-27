"""Run the original W3.1 corpus offline or with an explicitly enabled provider."""

import argparse
from contextlib import ExitStack
import json
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from app.content.writing_initial_assessment import GUIDED_TASKS
from scripts.writing_d4_harness import WritingRun, database_url, local_port, prepare_database, scratch, server
from scripts.writing_w31_cases import CASES, EssayCase


def start_case(run: WritingRun, case: EssayCase):
    task = GUIDED_TASKS[case.task_id]
    run.call("POST", "/start", {"task_id": case.task_id, "prompt_version": task.prompt["prompt_version"]})
    return run.submit_essay(case.body)[1]


def evaluate_case(run: WritingRun, case: EssayCase):
    original = start_case(run, case)
    session = run.call("POST", "/diagnostic/start", {"allow_model": True, "idempotency_key": uuid4().hex})
    initial = session["initial"]["outcome"]
    reviewed = None
    if initial["followup"] and case.reply:
        result = run.call("POST", "/diagnostic/answer", {
            "allow_model": True, "idempotency_key": uuid4().hex,
            "question_id": session["initial"]["id"], "body": case.reply,
        })
        reviewed = result["followup"]["outcome"]
    by_aspect = {item["aspect"]: item for item in initial["argument_analysis"]}
    checked = []
    for expected in case.expected:
        observation = by_aspect.get(expected.aspect, {})
        quote = observation.get("excerpt")
        overlap = (quote is None if expected.quote is None else
                   bool(quote and (expected.quote in quote or (len(quote) >= 12 and quote in expected.quote))))
        checked.append({
            "aspect": expected.aspect, "expected_finding": expected.finding,
            "observed_finding": observation.get("finding"),
            "reference_quote": expected.quote, "observed_quote": quote,
            "reference_hit": observation.get("finding") == expected.finding and overlap,
        })
    assert run.call("GET")["submission"] == original
    return {
        "id": case.id, "category": case.category, "provider": (session["initial"]["model_call"] or {}).get("provider_name"),
        "method": initial["method"], "fallback_reason": initial["fallback_reason"], "checks": checked,
        "followup": initial["followup"]["question"] if initial["followup"] else None,
        "reply_review_method": reviewed["method"] if reviewed else None,
        "reviewed_candidate_training": reviewed["training_suggestion"] if reviewed else None,
    }


def benchmark(api, *, live: bool):
    rows = [evaluate_case(WritingRun.create(api), case) for case in CASES]
    print(json.dumps({
        "mode": "live_provider" if live else "scripted_fixture",
        "cases": len(rows), "structured_results": sum(row["method"] == "structured_model" for row in rows),
        "reference_hits": sum(check["reference_hit"] for row in rows for check in row["checks"]),
        "reference_total": sum(len(row["checks"]) for row in rows),
        "note": ("Reference overlap is a strict comparison, not a calibrated ability measure. "
                 "Prefabricated follow-up replies may not answer the model's particular question."
                 if live else "Fixture hits check contract and data wiring, not model diagnostic accuracy."),
        "results": rows,
    }, ensure_ascii=False))


def run_live(runner=None):
    from fastapi.testclient import TestClient

    from app.api.v1.dependencies import get_model_provider
    from app.config import get_settings

    configured = get_settings()
    if not configured.allow_remote_model_calls or configured.app_env == "testing":
        print("Live benchmark unavailable: model calls are not enabled by the existing configuration.")
        return 2
    provider = get_model_provider(configured)
    if provider.provider_name == "fake" or not provider.is_configured():
        print("Live benchmark unavailable: no configured real provider.")
        return 2

    from app.main import create_app

    with scratch() as directory:
        root = Path(directory)
        prepare_database(root)
        settings = configured.model_copy(update={"database_url": database_url(root), "app_env": "production"})
        app = create_app(settings)
        app.dependency_overrides[get_settings] = lambda: settings
        with TestClient(app) as api:
            if runner is None:
                benchmark(api, live=True)
            else:
                runner(api)
    return 0


def use_isolated_fixture(page, fixture, desktop):
    fixture_origin = str(fixture.base_url).rstrip("/")
    desktop_origin = str(desktop.base_url).rstrip("/")

    def forward(route):
        source = urlsplit(route.request.url)
        if f"{source.scheme}://{source.netloc}" != desktop_origin:
            route.abort()
            return
        response = route.fetch(url=fixture_origin + source.path + ("?" + source.query if source.query else ""))
        route.fulfill(response=response)

    page.route("**/api/v1/**", forward)


def desktop_workflow(page, fixture, screenshots):
    from playwright.sync_api import expect

    from scripts.verify_writing_d4_browser import ESSAY_EDITOR, LEARNER, REVISION_EDITOR, TRANSFER_EDITOR, button, heading
    from scripts.verify_writing_w22 import open_guide
    from scripts.writing_d4_harness import RUNS

    case = next(sample for sample in CASES if sample.id == "offtopic-ai")
    open_guide(page)
    with page.expect_response(lambda reply: reply.url.endswith(RUNS) and reply.request.method == "POST") as created:
        button(page, "新建写作记录").click()
    run = WritingRun(fixture, created.value.json()["run_id"], LEARNER)
    page.get_by_label("题目", exact=True).select_option(case.task_id)
    button(page, "开始 Writing").click()
    page.locator(ESSAY_EDITOR).fill(case.body)
    button(page, "正式提交作文").click()
    expect(heading(page, "作文已提交 · 写作能力未评估")).to_be_visible()
    button(page, "打开作文诊断").click()
    consent = page.get_by_role("checkbox", name="允许向已配置模型发送本次正式作文", exact=False)
    expect(consent).not_to_be_checked()
    consent.check()
    button(page, "开始诊断").click()
    panel = page.locator(".assessment-writing-diagnostic")
    expect(panel.get_by_text("回应题目要求 · 可能有问题", exact=True)).to_be_visible()
    expect(panel.get_by_text(case.question, exact=True)).to_be_visible()
    expect(panel).to_contain_text(case.expected[0].quote)
    initial = run.call("GET", "/diagnostic/session")
    assert initial["initial"]["model_call"]["provider_name"] == "writing-w31-test-double"
    assert initial["verified_conclusion"] is None

    page.locator("#writing-diagnostic-answer").fill(case.reply)
    expect(consent).not_to_be_checked()
    consent.check()
    button(page, "保存回答并更新假设").click()
    expect(panel.get_by_text("对追问回答的候选理解", exact=True)).to_be_visible()
    expect(panel).to_contain_text(case.reply)
    expect(panel.get_by_text("候选修订建议", exact=True)).to_be_visible()
    page.locator(".assessment-writing-diagnostic").screenshot(path=screenshots / "w31-diagnostic.png", animations="disabled")

    button(page, "生成探索性练习").click()
    expect(heading(page, "对照题目要求修订")).to_be_visible()
    page.locator(".assessment-writing-practice").screenshot(path=screenshots / "w31-practice.png", animations="disabled")
    revision = ("I would allow limited AI use if pupils disclose how they used it. "
                "A disclosure lets teachers distinguish suggestions from the student's own reasoning.")
    page.locator(REVISION_EDITOR).fill(revision)
    button(page, "正式提交修订").click()
    expect(heading(page, "原文与正式修订对照")).to_be_visible()
    button(page, "进入独立迁移").click()
    button(page, "开始独立迁移").click()
    expect(page.locator(TRANSFER_EDITOR)).to_be_editable()
    assignment = run.call("GET", "/transfer")
    assert assignment["task"]["aspect"] == "task_alignment"
    transfer = ("Late arrivals miss the only demonstration. Several shorter sessions would let those visitors "
                "join the next session without missing the introduction.")
    page.locator(TRANSFER_EDITOR).fill(transfer)
    button(page, "正式提交迁移").click()
    expect(heading(page, "迁移作答已保存")).to_be_visible()
    original = run.call("GET")["submission"]
    assert original["body"] == case.body and not original["ability_evidence_valid"]
    return run.run_id, (original, run.call("GET", "/diagnostic/session"),
                        run.call("GET", "/training"), run.call("GET", "/transfer"))


def run_desktop(executable, screenshots):
    from playwright.sync_api import expect, sync_playwright

    from scripts.verify_writing_d4_browser import LEARNER, button, heading
    from scripts.verify_writing_d4_desktop import open_desktop, watch_backend
    from scripts.verify_writing_w22 import open_guide

    screenshots.mkdir(parents=True)
    with scratch() as isolated, scratch() as fixture_dir, sync_playwright() as playwright:
        root = Path(fixture_dir)
        prepare_database(root)
        profile = Path(isolated) / "w31-profile"
        profile.mkdir()
        port = local_port()
        with server(root, mode="w31") as (fixture, _), ExitStack() as observation:
            with open_desktop(playwright, executable, profile, port) as (page, desktop, process):
                _, stopped = observation.enter_context(watch_backend(process.pid, profile, port))
                use_isolated_fixture(page, fixture, desktop)
                run_id, records = desktop_workflow(page, fixture, screenshots)
            stopped()
        with server(root, mode="w31") as (fixture, _), ExitStack() as observation:
            with open_desktop(playwright, executable, profile, port) as (page, desktop, process):
                _, stopped = observation.enter_context(watch_backend(process.pid, profile, port))
                use_isolated_fixture(page, fixture, desktop)
                open_guide(page)
                expect(heading(page, "作文已提交 · 写作能力未评估")).to_be_visible()
                button(page, "打开作文诊断").click()
                expect(page.get_by_text("对追问回答的候选理解", exact=True)).to_be_visible()
                expect(heading(page, "原文与正式修订对照")).to_be_visible()
                button(page, "进入独立迁移").click()
                expect(heading(page, "迁移作答已保存")).to_be_visible()
                run = WritingRun(fixture, run_id, LEARNER)
                assert (run.call("GET")["submission"], run.call("GET", "/diagnostic/session"),
                        run.call("GET", "/training"), run.call("GET", "/transfer")) == records
            stopped()
    print("Electron: scripted provider, explicit consent, four aspects, clarification, task-alignment revision and transfer restored.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--live", action="store_true")
    mode.add_argument("--electron", type=Path, help="VerbaTrail Windows shortcut target for the scripted teaching check")
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    if args.live:
        return run_live()
    if args.electron:
        if not args.screenshots:
            parser.error("--electron requires a new --screenshots directory")
        run_desktop(args.electron.resolve(strict=True), args.screenshots)
        return 0
    with scratch() as directory:
        root = Path(directory)
        prepare_database(root)
        with server(root, mode="w31") as (api, _):
            benchmark(api, live=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
