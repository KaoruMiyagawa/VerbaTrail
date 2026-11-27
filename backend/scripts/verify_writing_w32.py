"""Verify Writing revision and independent-transfer evaluation with original samples."""

import argparse
from contextlib import ExitStack
import json
from pathlib import Path
from uuid import uuid4

from scripts.verify_writing_w31 import benchmark as benchmark_diagnosis, run_live, start_case, use_isolated_fixture
from scripts.writing_d4_harness import WritingRun, local_port, prepare_database, scratch, server
from scripts.writing_w32_cases import CASES, ORIGINAL_CASE


def start_practice(run: WritingRun, *, use_diagnostic_model=True):
    original = start_case(run, ORIGINAL_CASE)
    intent = lambda: {"idempotency_key": uuid4().hex, "allow_model": use_diagnostic_model}
    initial = run.call("POST", "/diagnostic/start", intent())["initial"]
    assert initial["outcome"]["followup"]
    run.call("POST", "/diagnostic/answer", intent() | {
        "question_id": initial["id"], "body": ORIGINAL_CASE.reply,
    })
    return original, run.call("POST", "/training/start")


def submit_stage(run, stage, draft, body):
    return run.call("POST", f"/{stage}/submit", {
        "body": body, "version": draft["version"], "idempotency_key": uuid4().hex,
    })


def prepare_case(run: WritingRun, case, *, use_diagnostic_model=True):
    original, practice = start_practice(run, use_diagnostic_model=use_diagnostic_model)
    revision = case if case.stage == "revision" else CASES[0]
    saved = submit_stage(run, "training", practice["draft"], revision.body)["revision"]
    if case.stage == "transfer":
        transfer = run.call("POST", "/transfer/start")
        saved = submit_stage(run, "transfer", transfer["draft"], case.body)["response"]
    return original, saved


def benchmark(api, *, live):
    rows = []
    for case in CASES:
        # Hold the transfer prompt constant across reference responses.
        run = WritingRun.create(api, f"w32-{case.id}")
        original, _ = prepare_case(run, case, use_diagnostic_model=not live)
        evaluation = run.call("POST", f"/evaluations/{case.stage}", {"allow_model": True})
        result = evaluation["result"]
        rows.append({"case": case.id, "expected": case.verdict, "state": evaluation["state"],
                     "reason": evaluation["reason"], "provider": evaluation["provider_name"],
                     "observed": result["verdict"] if result else None, "feedback": result})
        assert run.call("GET")["submission"] == original
    print(json.dumps({"mode": "live_provider" if live else "scripted_fixture", "cases": len(rows),
                      "results": rows}, ensure_ascii=False))


def request_from_ui(page, label, consent, expected_wording):
    from playwright.sync_api import expect

    from scripts.verify_writing_d4_browser import button, heading

    panel = page.locator("section").filter(has=heading(page, label)).last
    checkbox = panel.get_by_role("checkbox", name=consent, exact=False)
    expect(checkbox).not_to_be_checked()
    action = button(panel, "评价正式修订" if label.startswith("修订") else "评价迁移作答")
    expect(action).to_be_disabled()
    checkbox.check()
    action.click()
    expect(panel.get_by_text(expected_wording, exact=True)).to_be_visible()
    return panel


def desktop_workflow(page, api, screenshots):
    from playwright.sync_api import expect

    from scripts.verify_writing_d4_browser import ESSAY_EDITOR, LEARNER, REVISION_EDITOR, TRANSFER_EDITOR, button, heading
    from scripts.verify_writing_w22 import open_guide
    from scripts.writing_d4_harness import RUNS

    open_guide(page)
    with page.expect_response(lambda reply: reply.url.endswith(RUNS) and reply.request.method == "POST") as created:
        button(page, "新建写作记录").click()
    run = WritingRun(api, created.value.json()["run_id"], LEARNER)
    page.get_by_label("题目", exact=True).select_option(ORIGINAL_CASE.task_id)
    button(page, "开始 Writing").click()
    page.locator(ESSAY_EDITOR).fill(ORIGINAL_CASE.body)
    button(page, "正式提交作文").click()
    expect(heading(page, "作文已提交 · 写作能力未评估")).to_be_visible()
    button(page, "打开作文诊断").click()
    consent = page.get_by_role("checkbox", name="允许向已配置模型发送本次正式作文", exact=False)
    consent.check()
    button(page, "开始诊断").click()
    page.locator("#writing-diagnostic-answer").fill(ORIGINAL_CASE.reply)
    consent.check()
    button(page, "保存回答并更新假设").click()
    button(page, "生成探索性练习").click()
    page.locator(REVISION_EDITOR).fill(CASES[0].body)
    button(page, "正式提交修订").click()
    expect(heading(page, "原文与正式修订对照")).to_be_visible()
    panel = request_from_ui(page, "修订语义反馈", "允许向已配置模型发送原题", "有改善证据")
    expect(panel).to_contain_text(CASES[0].quote)
    expect(panel).to_contain_text(ORIGINAL_CASE.focus.quote)
    panel.screenshot(path=screenshots / "w32-revision.png", animations="disabled")

    button(page, "进入独立迁移").click()
    button(page, "开始独立迁移").click()
    failed = next(case for case in CASES if case.id == "transfer-failed")
    page.locator(TRANSFER_EDITOR).fill(failed.body)
    button(page, "正式提交迁移").click()
    panel = request_from_ui(page, "独立迁移语义反馈", "允许向已配置模型发送迁移材料", "本次尚未观察到运用")
    expect(panel).to_contain_text(failed.quote)
    panel.screenshot(path=screenshots / "w32-transfer.png", animations="disabled")
    return run.run_id, saved_records(run)


def saved_records(run):
    return tuple(run.call("GET", stage) for stage in ("", "/training", "/transfer", "/evaluations/revision", "/evaluations/transfer"))


def desktop(executable, screenshots):
    from playwright.sync_api import expect, sync_playwright

    from scripts.verify_writing_d4_browser import LEARNER, button, heading
    from scripts.verify_writing_d4_desktop import open_desktop, watch_backend
    from scripts.verify_writing_w22 import open_guide

    screenshots.mkdir(parents=True)
    with scratch() as isolated, scratch() as fixture_dir, sync_playwright() as playwright:
        root = Path(fixture_dir)
        prepare_database(root)
        profile = Path(isolated) / "w32-profile"
        profile.mkdir()
        port = local_port()
        with server(root, mode="w32") as (fixture, _), ExitStack() as observation:
            with open_desktop(playwright, executable, profile, port) as (page, local_api, process):
                _, stopped = observation.enter_context(watch_backend(process.pid, profile, port))
                use_isolated_fixture(page, fixture, local_api)
                run_id, records = desktop_workflow(page, fixture, screenshots)
            stopped()
        with server(root, mode="w32") as (fixture, _), ExitStack() as observation:
            with open_desktop(playwright, executable, profile, port) as (page, local_api, process):
                _, stopped = observation.enter_context(watch_backend(process.pid, profile, port))
                use_isolated_fixture(page, fixture, local_api)
                open_guide(page)
                expect(heading(page, "作文已提交 · 写作能力未评估")).to_be_visible()
                button(page, "打开作文诊断").click()
                expect(page.get_by_text("有改善证据", exact=True)).to_be_visible()
                button(page, "进入独立迁移").click()
                expect(page.get_by_text("本次尚未观察到运用", exact=True)).to_be_visible()
                assert saved_records(WritingRun(fixture, run_id, LEARNER)) == records
            stopped()
    print("Electron: independently authorized both evaluations, preserved all formal texts, and restored both feedback records.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--live", action="store_true")
    mode.add_argument("--electron", type=Path)
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    if args.live:
        def both(api):
            benchmark_diagnosis(api, live=True)
            benchmark(api, live=True)
        return run_live(both)
    if args.electron:
        if not args.screenshots:
            parser.error("--electron requires a new --screenshots directory")
        desktop(args.electron.resolve(strict=True), args.screenshots)
        return 0
    with scratch() as directory:
        root = Path(directory)
        prepare_database(root)
        with server(root, mode="w32") as (api, _):
            benchmark(api, live=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
