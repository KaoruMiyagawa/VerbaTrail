"""Run the free-writing catalogue and recovery checks on disposable profiles."""

import argparse
from contextlib import ExitStack
from hashlib import sha256
import os
from pathlib import Path
import re

import httpx
from playwright.sync_api import expect, sync_playwright

from app.content.writing_practice import DEFAULT_TASK_ID, TASKS
from scripts.verify_writing_d4_browser import FRONTEND, LEARNER, button, heading, open_free_writing_task
from scripts.verify_writing_d4_desktop import open_desktop, watch_backend
from scripts.writing_d4_harness import local_port, local_process, prepare_database, scratch, server, wait_http


BASE = "/api/v1/writing/sessions"
PARAMS = {"learner_id": LEARNER}
AI = "ai-in-education"
REMOTE = "working-from-home"
LEGACY_TEXT = "A shared garden can help neighbours meet and cooperate."
AI_TEXT = ("Schools should allow limited use of AI in written assignments when students explain how it helped. "
           "Disclosure gives teachers a way to distinguish outside assistance from the student's own judgement.\n\n"
           "For example, a student might ask a tool for a counterargument, then examine whether it fits the "
           "evidence. The student should explain which suggestions they rejected and why.")
REMOTE_TEXT = ("Working from home can make it easier to plan uninterrupted work and avoid a long commute. "
               "Employers may also need less office space.\n\n"
               "On the other hand, new employees may receive fewer informal explanations from colleagues. "
               "Teams can reduce that cost by setting aside regular time for questions and feedback.")


def opened(api, task_id=None):
    payload = PARAMS if task_id is None else PARAMS | {"task_id": task_id}
    return api.post(BASE, json=payload).raise_for_status().json()


def current(api, session_id):
    return api.get(f"{BASE}/{session_id}", params=PARAMS).raise_for_status().json()


def editor(page):
    return page.locator("#writing-essay")


def task_card(page, task_id):
    return page.get_by_role("article", name=TASKS[task_id].title, exact=True)


def select(page, task_id):
    open_free_writing_task(page, title=TASKS[task_id].title)
    expect(page.get_by_text(TASKS[task_id].prompt, exact=True)).to_be_visible()


def browse(page):
    control = button(page, "← 返回题目列表")
    catalogue = page.locator(".writing-catalogue")
    control.or_(catalogue).wait_for()
    if control.is_visible():
        control.click()
    expect(catalogue).to_be_visible()


def enter(page):
    page.get_by_role("link", name="Writing 写作 可练习 进入写作").click()
    browse(page)
    expect(button(page, "开始或继续引导写作")).to_be_visible()


def save(page, body):
    editor(page).fill(body)
    expect(page.locator("#writing-save-status")).to_contain_text("服务器草稿已保存")


def submission_url(session_id):
    return re.compile(re.escape(f"{BASE}/{session_id}/revisions") + r"\?")


def lose_response(page, session_id):
    pattern = submission_url(session_id)
    intents = []

    def commit_then_disconnect(route):
        intents.append(route.request.post_data_json)
        assert route.fetch().ok
        route.abort("internetdisconnected")

    page.route(pattern, commit_then_disconnect)
    button(page, "提交作文").click()
    expect(page.get_by_text(re.compile(r"^暂时无法确认提交结果"))).to_be_visible()
    page.unroute(pattern, commit_then_disconnect)
    assert len(intents) == 1
    return intents[0]


def replay(page, session_id, intent):
    record = page.locator(f'[data-writing-intent="{intent["idempotency_key"]}"]')
    record.locator("summary").click()
    expect(record.locator("pre")).to_have_text(intent["body"])
    pattern = submission_url(session_id)
    with page.expect_request(lambda req: req.method == "POST" and pattern.search(req.url)) as retry:
        record.get_by_role("button", name="重试此提交", exact=True).click()
    assert retry.value.post_data_json == intent
    expect(record).to_have_count(0)
    expect(page.get_by_label("提交正文", exact=True)).to_have_text(intent["body"])
    expect(page.locator("#writing-save-status")).to_contain_text("服务器草稿已保存")


def verify_browser_faults(page, api, ui):
    page.goto(f"{ui}/learn/writing")
    select(page, AI)
    sid_a = opened(api, AI)["session_id"]
    sid_b = opened(api, REMOTE)["session_id"]
    back = button(page, "← 返回题目列表")
    status = page.locator("#writing-save-status")
    draft_pattern = re.compile(re.escape(f"{BASE}/{sid_a}/draft") + r"\?")
    page.evaluate("""() => {
        const set = Storage.prototype.setItem;
        Storage.prototype.setItem = function (key, value) {
            if (window.blockWritingDraft && this === localStorage && key.startsWith('verbatrail.writing.draft.v2:')) {
                throw new DOMException('Draft blocked', 'QuotaExceededError');
            }
            return set.call(this, key, value);
        };
        window.blockWritingDraft = true;
    }""")
    editor(page).fill("This text is still only in the editor.")
    back.evaluate("button => button.click()")
    expect(page.get_by_role("alert").filter(has_text="尚未可靠保存")).to_be_visible()
    expect(editor(page)).to_have_value("This text is still only in the editor.")
    page.evaluate("window.blockWritingDraft = false")

    held = []
    page.route(draft_pattern, lambda route: held.append(route))
    earlier = "This earlier text reached the network."
    with page.expect_request(lambda req: req.method == "PUT" and draft_pattern.search(req.url)):
        editor(page).fill(earlier)
    editor(page).fill(AI_TEXT)
    back.click()
    expect(page.get_by_role("alert").filter(has_text="请等待处理结束后再切换")).to_be_visible()
    payload = held[0].request.post_data_json
    assert payload["body"] == earlier
    held[0].abort("internetdisconnected")
    page.unroute(draft_pattern)
    expect(status).to_have_text("服务器草稿版本待核对")
    browse(page)
    select(page, REMOTE)
    expect(editor(page)).to_have_value("")
    save(page, REMOTE_TEXT)
    saved_b = current(api, sid_b)
    assert saved_b["draft"]["body"] == REMOTE_TEXT

    # The server can still apply A's write after B is open.
    late = api.put(f"{BASE}/{sid_a}/draft", params=PARAMS, json=payload).raise_for_status().json()
    assert late["body"] == earlier and current(api, sid_b) == saved_b
    expect(editor(page)).to_have_value(REMOTE_TEXT)
    browse(page)
    select(page, AI)
    expect(editor(page)).to_have_value(earlier)
    copy = page.locator("details").filter(has_text=AI_TEXT.split("\n")[0])
    copy.locator("summary").click()
    copy.get_by_role("button", name="恢复这份草稿", exact=True).click()
    expect(editor(page)).to_have_value(AI_TEXT)
    with page.expect_request(lambda req: req.method == "GET" and f"{BASE}/{sid_a}?" in req.url):
        button(page, "保存草稿").click()
    button(page, "用当前文本覆盖服务器草稿").click()
    expect(status).to_contain_text("服务器草稿已保存")
    assert current(api, sid_a)["draft"]["body"] == AI_TEXT

    intent = lose_response(page, sid_a)
    browse(page)
    select(page, REMOTE)
    expect(editor(page)).to_have_value(REMOTE_TEXT)
    expect(page.locator("[data-writing-intent]")).to_have_count(0)
    browse(page)
    select(page, AI)
    replay(page, sid_a, intent)
    assert len(current(api, sid_a)["revisions"]) == 1 and current(api, sid_b) == saved_b
    print("Chromium: blocked unsafe switch, retained last input, isolated late write, replayed original task and key.", flush=True)


def verify_browser(playwright, chrome):
    with scratch() as directory:
        root = Path(directory)
        prepare_database(root)
        port = local_port()
        ui = f"http://127.0.0.1:{port}"
        with server(root, cors_origin=ui) as (api, _):
            vite = FRONTEND / "node_modules" / "vite" / "bin" / "vite.js"
            command = ["node", str(vite), "--host", "127.0.0.1", "--port", str(port), "--strictPort"]
            env = os.environ | {"VITE_API_BASE_URL": str(api.base_url).rstrip("/")}
            logfile = root / "vite.log"
            with local_process(command, cwd=FRONTEND, env=env, logfile=logfile) as process:
                with httpx.Client(base_url=ui, trust_env=False) as frontend:
                    wait_http(frontend, "/", process, logfile)
                browser = playwright.chromium.launch(executable_path=chrome)
                try:
                    verify_browser_faults(browser.new_page(), api, ui)
                finally:
                    browser.close()


def verify_desktop(playwright, executable, screenshots):
    with scratch() as directory:
        profile = Path(directory) / "writing-profile"
        profile.mkdir()
        port = local_port()
        with ExitStack() as observation:
            with open_desktop(playwright, executable, profile, port) as (page, api, process):
                _, stopped = observation.enter_context(watch_backend(process.pid, profile, port))
                legacy = opened(api)
                expected = sha256(f"writing-shared-spaces-v1:{LEARNER}".encode()).hexdigest()[:40]
                assert legacy["session_id"] == "writ_" + expected
                old_rev = api.post(f"{BASE}/{legacy['session_id']}/revisions", params=PARAMS, json={
                    "body": LEGACY_TEXT, "version": legacy["draft"]["version"], "idempotency_key": "existing-default-revision",
                }).raise_for_status().json()
                enter(page)
                sessions = {}
                for task_id in TASKS:
                    state = "已有正式提交" if task_id == DEFAULT_TASK_ID else "未开始"
                    expect(task_card(page, task_id).get_by_text(state, exact=True)).to_be_visible()
                    select(page, task_id)
                    page.get_by_text("本题写作自查", exact=True).click()
                    expect(page.get_by_text(TASKS[task_id].checklist[0], exact=True)).to_be_visible()
                    sessions[task_id] = opened(api, task_id)["session_id"]
                    browse(page)
                assert len(set(sessions.values())) == 5
                assert sessions[DEFAULT_TASK_ID] == legacy["session_id"]

                select(page, AI)
                editor(page).fill(AI_TEXT)
                button(page, "← 返回题目列表").evaluate("button => button.click()")
                expect(task_card(page, AI).get_by_text("草稿中", exact=True)).to_be_visible()
                select(page, AI)
                expect(editor(page)).to_have_value(AI_TEXT)
                button(page, "提交作文").click()
                expect(page.get_by_label("提交正文", exact=True)).to_have_text(AI_TEXT)
                ai_view = current(api, sessions[AI])
                assert len(ai_view["revisions"]) == 1

                browse(page)
                select(page, REMOTE)
                save(page, REMOTE_TEXT)
                intent = lose_response(page, sessions[REMOTE])
                remote_view = current(api, sessions[REMOTE])
                assert len(remote_view["revisions"]) == 1 and remote_view["draft"]["body"] == REMOTE_TEXT
                browse(page)
                page.screenshot(path=screenshots / "writing-catalogue.png", full_page=True, animations="disabled")
            stopped()
        print(f"Electron: five distinct sessions {sessions}; draft, submit and lost response captured.", flush=True)

        with ExitStack() as observation:
            with open_desktop(playwright, executable, profile, port) as (page, api, process):
                _, stopped = observation.enter_context(watch_backend(process.pid, profile, port))
                enter(page)
                select(page, REMOTE)
                expect(editor(page)).to_have_value(REMOTE_TEXT)
                replay(page, sessions[REMOTE], intent)
                assert current(api, sessions[REMOTE]) == remote_view
                page.evaluate("window.scrollTo({top: 0, behavior: 'instant'})")
                page.screenshot(path=screenshots / "writing-task.png", full_page=True, animations="disabled")
                for task_id, text, view in [(AI, AI_TEXT, ai_view), (DEFAULT_TASK_ID, LEGACY_TEXT, None), (AI, AI_TEXT, ai_view)]:
                    browse(page)
                    select(page, task_id)
                    expect(editor(page)).to_have_value(text)
                    expect(page.get_by_label("提交正文", exact=True)).to_have_text(text)
                    actual = current(api, sessions[task_id])
                    if view:
                        assert actual == view
                    else:
                        assert actual["task"] == legacy["task"] and actual["revisions"][0]["id"] == old_rev["id"]
            stopped()
        print("Electron: restart recovered both new submissions and legacy history; original pending key replayed.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--electron", type=Path, help="VerbaTrail Windows shortcut target")
    parser.add_argument("--screenshots", type=Path, help="New directory for Electron screenshots")
    parser.add_argument("--chrome", default=os.environ.get("CHROME_BIN"))
    args = parser.parse_args()
    if args.electron and not args.screenshots:
        parser.error("--electron requires --screenshots")
    with sync_playwright() as playwright:
        verify_browser(playwright, args.chrome)
        if args.electron:
            args.screenshots.mkdir(parents=True)
            verify_desktop(playwright, args.electron.resolve(strict=True), args.screenshots)


if __name__ == "__main__":
    main()
