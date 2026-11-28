"""Exercise the Windows shortcut's Electron app with a disposable desktop profile."""

import argparse
from contextlib import ExitStack, closing, contextmanager
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
from urllib.parse import urlsplit

import httpx
from playwright.sync_api import expect, sync_playwright

from app.content.writing_initial_assessment import PROMPT
from scripts.verify_writing_d4_browser import (
    ESSAY_EDITOR, FRONTEND, LEARNER, REVISION_EDITOR, TRANSFER_EDITOR, button, heading, open_free_writing_task,
)
from scripts.writing_d4_harness import (
    RUNS, WritingRun, local_port, local_process, scratch, wait_http, wait_until,
)

ESSAY = """If a town has only one unused site, I would turn it into a community garden. An outdoor sports area would help people exercise, but a garden can provide a shared place for residents who do not belong to a team or find vigorous exercise difficult.

A garden gives neighbours a reason to return regularly. For example, people who share a watering rota need to talk about their plans and notice when someone needs help. Those small conversations can build relationships that outlast the growing season. The council could offer raised beds for people who cannot kneel and leave a few plots for schools. This would let several age groups use the same site throughout the week.

The strongest case for a sports area is that it would give young people a safe place to practise without paying club fees. If the town has few public courts, this benefit deserves serious weight. Even so, a court has a limited number of players at any one time, and its busiest periods may coincide with the times when nearby residents want quiet. The town could explore opening an existing school court after lessons instead, provided that it can cover supervision and maintenance.

A garden also needs reliable volunteers, water and a plan for quiet months. I would ask local groups to commit to running it before the council spends money. If they can do so, a garden is the better choice because it creates a regular shared activity for a wider range of residents."""
ANSWER = ("My position is 'I would turn it into a community garden.' I used the watering rota to show how repeated "
          "cooperation can build relationships. My first paragraph does not yet state that connection directly.")
REVISION = ("I would use the land for a community garden because people of different ages can return to it regularly "
            "and cooperate on shared tasks. A sports area offers valuable exercise, but this site would serve a wider "
            "range of residents if it combined accessible plots with a weekly activity that brings neighbours together.")
TRANSFER = ("I recommend digitising the alumni letters first. They let students read how earlier pupils described "
            "ordinary school life in their own words. Teachers could use a small set of letters alongside photographs "
            "already available at school, so students can compare the writers' accounts with what the pictures show.")
FREE_PRACTICE = "Free practice has a separate draft and a separate submission history."


@contextmanager
def open_desktop(playwright, executable, profile, port, *, inspector_port=None, electron_args=()):
    debug_port = local_port()
    while debug_port in {port, inspector_port}:
        debug_port = local_port()
    ui = f"http://127.0.0.1:{port}"
    debug = f"http://127.0.0.1:{debug_port}"
    env = os.environ | {
        "VERBATRAIL_DESKTOP_PROFILE_DIR": str(profile),
        "VERBATRAIL_DESKTOP_PORT": str(port),
        "ALLOW_REMOTE_MODEL_CALLS": "false",
    }
    command = [str(executable)]
    if inspector_port is not None:
        command.append(f"--inspect=127.0.0.1:{inspector_port}")
    command.extend([str(FRONTEND), f"--remote-debugging-port={debug_port}",
                    "--remote-debugging-address=127.0.0.1", *electron_args])
    logfile = profile.parent / f"electron-{debug_port}.log"
    with local_process(command, cwd=FRONTEND, env=env, logfile=logfile) as process, \
            httpx.Client(base_url=ui, trust_env=False) as api, \
            httpx.Client(base_url=debug, trust_env=False) as devtools:
        wait_http(devtools, "/json/version", process, logfile)
        assert "Electron/" in devtools.get("/json/version").json()["User-Agent"]
        wait_http(api, "/api/v1/health", process, logfile)
        browser = playwright.chromium.connect_over_cdp(debug)
        context = browser.contexts[0]
        page = context.pages[0] if context.pages else context.wait_for_event("page")
        page.set_default_timeout(15_000)
        page.wait_for_url(f"{ui}/")
        assert urlsplit(page.url).netloc == urlsplit(ui).netloc
        yield page, api, process
        if not page.is_closed():
            page.close(run_before_unload=True)
        process.wait(timeout=15)
        assert process.returncode == 0, logfile.read_text(encoding="utf-8", errors="replace")
        # The app's quit handler waits for its child backend before exiting.
        browser.close()


def request_app_quit(inspector_port, expected_pid):
    """Invoke the main process's app.quit() on our loopback-only test Electron."""
    with httpx.Client(base_url=f"http://127.0.0.1:{inspector_port}", trust_env=False) as client:
        target, = client.get("/json/list").raise_for_status().json()
    address = target["webSocketDebuggerUrl"]
    assert urlsplit(address).netloc == f"127.0.0.1:{inspector_port}"
    script = """
        const ws = new WebSocket(process.argv[1]);
        const expectedPid = Number(process.argv[2]);
        if (!Number.isSafeInteger(expectedPid) || expectedPid <= 0) throw new Error('Invalid expected Electron PID');
        ws.addEventListener('open', () => {
            ws.send(JSON.stringify({id: 1, method: 'Runtime.evaluate', params: {
                expression: `(() => {
                    if (process.pid !== ${expectedPid}) throw new Error('Inspector PID mismatch');
                    setTimeout(() => process.mainModule.require('electron').app.quit(), 50);
                    return process.pid;
                })()`,
                returnByValue: true,
            }}));
        });
        ws.addEventListener('message', event => {
            const reply = JSON.parse(event.data);
            if (reply.id !== 1) return;
            if (reply.error || reply.result.exceptionDetails) {
                console.error(JSON.stringify(reply));
                process.exitCode = 1;
            } else console.log(reply.result.result.value);
            ws.close();
        });
        ws.addEventListener('error', () => { process.exitCode = 1; });
    """
    response = subprocess.run(["node", "-e", script, address, str(expected_pid)], check=True,
                              capture_output=True, text=True, timeout=10)
    assert int(response.stdout.strip()) == expected_pid


def powershell_json(command):
    response = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                              check=True, capture_output=True, text=True, encoding="utf-8", timeout=12)
    return json.loads(response.stdout)


def listener_pids(port):
    assert isinstance(port, int) and 1024 <= port <= 65535 and port != 18191
    return set(powershell_json(f"ConvertTo-Json -InputObject @((Get-NetTCPConnection -State Listen "
                               f"-LocalPort {port} -ErrorAction SilentlyContinue).OwningProcess | Where-Object {{ $_ }}) -Compress"))


@contextmanager
def watch_backend(electron_pid, profile, port):
    rows = powershell_json("[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new(); "
                           'ConvertTo-Json -InputObject @(Get-CimInstance Win32_Process -Filter "Name = \'python.exe\'" | '
                           'Select-Object ProcessId,ParentProcessId,CommandLine) -Compress')
    out_dir = str(profile.resolve() / "dist-desktop").casefold()
    parents = {electron_pid}
    owned = set()
    while children := {row["ProcessId"] for row in rows if row["ParentProcessId"] in parents
                       and "-m scripts.desktop_server" in (row["CommandLine"] or "")
                       and out_dir in row["CommandLine"].casefold()
                       and row["CommandLine"].rstrip().endswith(f" {port}")} - owned:
        owned.update(children)
        parents = children
    listeners = listener_pids(port)
    assert len(listeners) == 1 and listeners <= owned, "Port owner is not the isolated Electron backend."

    kernel = ctypes.windll.kernel32
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    with ExitStack() as handles:
        owned_handles = {}
        for pid in owned:
            handle = kernel.OpenProcess(0x00100000 | 0x0800, False, pid)  # SYNCHRONIZE | PROCESS_SUSPEND_RESUME
            assert handle, f"Could not observe isolated backend PID {pid}."
            handles.callback(kernel.CloseHandle, handle)
            owned_handles[pid] = handle

        def verify_stopped():
            for pid, handle in owned_handles.items():
                assert kernel.WaitForSingleObject(handle, 0) == 0, f"Backend PID {pid} still alive."
            assert not listener_pids(port), f"Isolated backend port {port} still listening."

        yield owned_handles[next(iter(listeners))], verify_stopped


@contextmanager
def suspend_backend(handle):
    # The held process is the previously verified isolated listener, never a PID lookup here.
    api = ctypes.windll.ntdll
    api.NtSuspendProcess.argtypes = api.NtResumeProcess.argtypes = [wintypes.HANDLE]
    assert api.NtSuspendProcess(handle) == 0
    try:
        yield
    finally:
        if ctypes.windll.kernel32.WaitForSingleObject(handle, 0) != 0:
            api.NtResumeProcess(handle)


def stay_in_editor(pid):
    """Click a native dialog button using only HWNDs in the test app process."""
    user32 = ctypes.windll.user32
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [callback, wintypes.LPARAM]
    user32.EnumChildWindows.argtypes = [wintypes.HWND, callback, wintypes.LPARAM]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]

    def windows(parent=None):
        found = []

        @callback
        def collect(hwnd, _):
            owner = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if owner.value == pid and user32.IsWindowVisible(hwnd):
                kind = ctypes.create_unicode_buffer(128)
                text = ctypes.create_unicode_buffer(512)
                user32.GetClassNameW(hwnd, kind, len(kind))
                user32.GetWindowTextW(hwnd, text, len(text))
                found.append((hwnd, kind.value, text.value))
            return True

        if parent is None:
            user32.EnumWindows(collect, 0)
        else:
            user32.EnumChildWindows(parent, collect, 0)
        return found

    def find_button():
        for dialog, kind, _ in windows():
            if kind == "#32770":
                for hwnd, control, label in windows(dialog):
                    if control == "Button" and label.replace("&", "") == "留在编辑器":
                        return dialog, hwnd
        return None

    dialog, stay = wait_until(find_button, label="the isolated Electron native quit prompt")
    assert user32.PostMessageW(stay, 0x00F5, 0, 0)  # BM_CLICK without focusing another app.
    wait_until(lambda: all(hwnd != dialog for hwnd, _, _ in windows()), label="native quit cancellation")


def verify_cancel_app_quit(playwright, executable, profile, port):
    inspector_port = local_port()
    while inspector_port == port:
        inspector_port = local_port()
    with ExitStack() as observation, open_desktop(
        playwright, executable, profile, port, inspector_port=inspector_port,
    ) as (page, api, process):
        _, verify_stopped = observation.enter_context(watch_backend(process.pid, profile, port))
        verify_stay_then_quit(page, api, process.pid, inspector_port)
        process.wait(timeout=15)
        verify_stopped()


def verify_stay_then_quit(page, api, pid, inspector_port):
    page.get_by_role("link", name="Writing 写作 可练习 进入写作").click()
    open_free_writing_task(page)
    editor = page.locator("#writing-essay")
    expect(editor).to_be_editable()
    page.evaluate("""() => {
        const original = Storage.prototype.setItem;
        Storage.prototype.setItem = function(key, value) {
            if (this === localStorage && key.startsWith('verbatrail.writing.draft.v2:')) {
                throw new DOMException('Synthetic storage failure', 'QuotaExceededError');
            }
            return original.call(this, key, value);
        };
    }""")
    drafts = re.compile(r"/api/v1/writing/sessions/[^/]+/draft\?")
    page.route(drafts, lambda route: route.abort("internetdisconnected"))
    text = "Unsaved free writing that must remain editable when application quit is canceled."
    editor.fill(text)
    expect(page.get_by_role("alert").filter(has_text="草稿未同步到服务器")).to_be_visible()
    button(page, "开始或继续引导写作").click()
    expect(page.get_by_role("alert").filter(has_text="尚未可靠保存")).to_be_visible()
    expect(editor).to_have_value(text)
    try:
        request_app_quit(inspector_port, pid + 1)
    except subprocess.CalledProcessError as error:
        assert "Inspector PID mismatch" in error.stderr
    else:
        raise AssertionError("The inspector accepted a different PID.")
    request_app_quit(inspector_port, pid)
    stay_in_editor(pid)
    expect(editor).to_have_value(text)
    api.get("/api/v1/health").raise_for_status()
    page.unroute(drafts)
    editor.fill(text + " I kept editing after canceling quit.")
    button(page, "保存草稿").click()
    expect(page.locator("#writing-save-status")).to_contain_text("服务器草稿已保存")
    with page.expect_event("close"):
        request_app_quit(inspector_port, pid)


def verify_forced_cleanup(playwright, executable, profile, port):
    inspector_port = local_port()
    while inspector_port == port:
        inspector_port = local_port()
    with ExitStack() as observation:
        with open_desktop(playwright, executable, profile, port, inspector_port=inspector_port) as (page, _, process):
            listener, verify_stopped = observation.enter_context(watch_backend(process.pid, profile, port))
            observation.enter_context(suspend_backend(listener))
            with page.expect_event("close"):
                request_app_quit(inspector_port, process.pid)
        verify_stopped()


def open_guided(page, *, submit_free_practice=False):
    page.get_by_role("link", name="Writing 写作 可练习 进入写作").click()
    open_free_writing_task(page)
    expect(heading(page, "Writing · 写作")).to_be_visible()
    expect(page.locator("#writing-essay")).to_be_editable()
    expect(heading(page, "提交历史与反馈")).to_be_visible()
    if submit_free_practice:
        page.locator("#writing-essay").fill(FREE_PRACTICE)
        button(page, "提交作文").click()
    expect(page.get_by_label("提交正文", exact=True)).to_have_text(FREE_PRACTICE)
    button(page, "开始或继续引导写作").click()
    expect(heading(page, "引导写作")).to_be_visible()
    expect(heading(page, "四科进度")).to_have_count(0)


def save_original(page, api):
    open_guided(page, submit_free_practice=True)
    button(page, "新建写作记录").click()
    button(page, "开始 Writing").click()
    expect(page.locator(".assessment-writing-question")).to_have_text(PROMPT["text"])
    assert page.locator(ESSAY_EDITOR).bounding_box()["height"] >= 180
    expect(button(page, "正式提交作文")).to_be_disabled()
    page.locator(ESSAY_EDITOR).fill(ESSAY)
    button(page, "保存服务端草稿").click()
    expect(page.locator("#assessment-writing-save-state")).to_contain_text("服务端草稿已保存")
    page.reload()
    expect(page.locator(ESSAY_EDITOR)).to_have_value(ESSAY)
    history = api.get(RUNS, params={"learner_id": LEARNER}).raise_for_status().json()
    assert len(history) == 1
    return history[0]["run_id"]


def recover_submit(page, run):
    path = f"**{RUNS}/{run.run_id}/writing/submit"
    run_status = re.compile(rf"{re.escape(RUNS)}/{run.run_id}\?learner_id=")
    attempts = []

    def lose_network(route):
        attempts.append(route.request.post_data_json)
        route.abort("internetdisconnected")

    def lose_response(route):
        attempts.append(route.request.post_data_json)
        assert route.fetch().ok
        route.abort("internetdisconnected")

    page.route(path, lose_network)
    button(page, "正式提交作文").click()
    expect(button(page, "重试正式提交")).to_be_enabled()
    expect(page.get_by_role("alert").filter(has_text="暂时无法确认提交结果")).to_be_visible()
    assert run.call("GET")["submission"] is None
    button(page, "重新读取 Writing").click()
    expect(page.locator(ESSAY_EDITOR)).to_have_value(ESSAY)
    page.unroute(path, lose_network)
    page.route(path, lose_response)
    page.route(run_status, lambda route: route.abort("internetdisconnected"), times=1)
    button(page, "重试正式提交").click()
    expect(heading(page, "作文已提交 · 写作能力未评估")).to_be_visible()
    button(page, "同步评估进度").click()
    records = page.locator("section").filter(has=heading(page, "引导写作记录"))
    expect(records.locator("ul button")).to_contain_text("已提交 · 写作能力未评估")
    assert len(attempts) == 2 and attempts[0] == attempts[1]
    page.unroute(path, lose_response)
    saved = run.call("GET")["submission"]
    assert saved["body"] == ESSAY
    assert run.call("POST", "/submit", attempts[0])["submission"] == saved
    return saved


def practice_and_transfer(page, run, *, essay=ESSAY, answer=ANSWER, revision=REVISION, transfer_answers=None):
    button(page, "打开作文诊断").click()
    button(page, "开始诊断").click()
    expect(heading(page, "初始候选假设")).to_be_visible()
    expect(page.locator(".assessment-writing-diagnostic")).to_contain_text("本地规则")
    expect(heading(page, "区分性追问")).to_be_visible()
    page.get_by_text("展开这道追问所引用的原文", exact=True).click()
    quote = page.locator(".assessment-writing-followup blockquote").first
    expect(quote).to_be_visible()
    assert quote.inner_text() in essay
    page.locator("#writing-diagnostic-answer").fill(answer)
    button(page, "保存回答并更新假设").click()
    expect(heading(page, "追问后的假设更新")).to_be_visible()
    button(page, "生成探索性练习").click()
    page.locator(REVISION_EDITOR).fill(revision)
    with page.expect_response(lambda reply: "/writing/training/draft" in reply.url and reply.request.method == "PUT") as draft:
        button(page, "保存修订草稿").click()
    assert draft.value.ok
    button(page, "正式提交修订").click()
    expect(heading(page, "原文与正式修订对照")).to_be_visible()
    comparison = page.locator(".assessment-writing-practice-comparison")
    expect(comparison).to_contain_text(revision)
    anchor = run.call("GET", "/training")["plan"]["anchor"]["source_reference"]["quote"]
    assert anchor in essay
    expect(comparison).to_contain_text(anchor)
    button(page, "进入独立迁移").click()
    button(page, "开始独立迁移").click()
    expect(page.locator(TRANSFER_EDITOR)).to_have_value("")
    expect(page.locator(REVISION_EDITOR)).to_have_count(0)
    expect(page.locator('[data-assessment-skill="writing"]')).not_to_contain_text(essay.split("\n")[0])
    transfer = run.call("GET", "/transfer")
    assert transfer["task"]["prompt"] != run.call("GET")["prompt"]["text"]
    assert not transfer["repeated_exposure"]
    if transfer_answers is None:
        assert transfer["task"]["material_id"] == "school-archive"
    response_body = TRANSFER if transfer_answers is None else transfer_answers[transfer["task"]["material_id"]]
    page.locator(TRANSFER_EDITOR).fill(response_body)
    with page.expect_response(lambda reply: "/writing/transfer/draft" in reply.url and reply.request.method == "PUT") as draft:
        button(page, "保存迁移草稿").click()
    assert draft.value.ok
    button(page, "正式提交迁移").click()
    expect(heading(page, "迁移作答已保存")).to_be_visible()
    expect(page.get_by_role("region", name="迁移作答记录")).to_contain_text(response_body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--electron", type=Path, required=True, help="TargetPath of the Windows VerbaTrail shortcut")
    args = parser.parse_args()
    with scratch() as directory, sync_playwright() as playwright:
        profile = Path(directory) / "profile"
        profile.mkdir()
        port = local_port()
        with open_desktop(playwright, args.electron.resolve(strict=True), profile, port) as (page, api, _):
            run_id = save_original(page, api)
        print("Electron: Learn entry, original prompt and server draft verified after reload.", flush=True)
        with open_desktop(playwright, args.electron, profile, port) as (page, api, _):
            open_guided(page)
            expect(page.locator(ESSAY_EDITOR)).to_have_value(ESSAY)
            run = WritingRun(api, run_id, LEARNER)
            submission = recover_submit(page, run)
            practice_and_transfer(page, run)
        print("Electron: restart restored draft; lost request and response recovered; diagnostic, revision and transfer saved.", flush=True)
        with open_desktop(playwright, args.electron, profile, port) as (page, api, _):
            open_guided(page)
            expect(heading(page, "作文已提交 · 写作能力未评估")).to_be_visible()
            button(page, "打开作文诊断").click()
            expect(page.locator(".assessment-writing-diagnostic")).to_contain_text(ANSWER)
            expect(heading(page, "原文与正式修订对照")).to_be_visible()
            button(page, "进入独立迁移").click()
            expect(page.get_by_role("region", name="迁移作答记录")).to_contain_text(TRANSFER)
            button(page, "返回 Writing 结果").click()
            expect(heading(page, "作文已提交 · 写作能力未评估")).to_be_visible()
            button(page, "← 返回 Writing").click()
            expect(heading(page, "提交历史与反馈")).to_be_visible()
            expect(page.get_by_label("提交正文", exact=True)).to_have_text(FREE_PRACTICE)
            run = WritingRun(api, run_id, LEARNER)
            assert run.call("GET")["submission"] == submission
            assert run.call("GET", "/training")["revision"]["body"] == REVISION
            assert run.call("GET", "/transfer")["response"]["observation"]["evaluation_status"] == "not_assessed"
            button(page, "← 返回 Learn").click()
            button(page, "进入初始能力评估 →").click()
            expect(heading(page, "四科进度")).to_be_visible()
            page.get_by_role("button", name=re.compile(r"^Writing：")).click()
            expect(heading(page, "作文已提交 · 写作能力未评估")).to_be_visible()
            expect(page.locator(".assessment-writing-result")).to_contain_text(submission["submission_id"])
        with closing(sqlite3.connect(profile / "desktop.sqlite3")) as db:
            assert db.execute("SELECT count(*) FROM assessment_writing_submissions").fetchone()[0] == 1
            assert db.execute("SELECT count(*) FROM assessment_writing_practice_revisions").fetchone()[0] == 1
            assert db.execute("SELECT count(*) FROM assessment_writing_transfer_responses").fetchone()[0] == 1
            assert db.execute("SELECT count(*) FROM writing_revisions").fetchone()[0] == 1
        print("Electron: all records restored after relaunch; SQLite confirms one submission, revision and transfer.")
        quit_profile = Path(directory) / "quit-profile"
        quit_profile.mkdir()
        verify_cancel_app_quit(playwright, args.electron, quit_profile, local_port())
        print("Electron: canceled app.quit() preserved unsaved text and a live backend; a later app.quit() cleaned up.")
        forced_profile = Path(directory) / "forced-profile"
        forced_profile.mkdir()
        verify_forced_cleanup(playwright, args.electron, forced_profile, local_port())
        print("Electron: forced cleanup ended the isolated backend process tree and released its port.")


if __name__ == "__main__":
    main()
