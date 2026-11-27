"""Drive the Writing D4 UI in Chromium using a disposable Uvicorn and Vite pair."""

import argparse

import os
from pathlib import Path
import re
from urllib.parse import urlsplit

import httpx

from scripts.writing_d4_harness import (
    ANSWER, BACKEND, ESSAY, REVISION, RUNS, TRANSFER, WritingRun,
    local_port, local_process, prepare_database, scratch, server, wait_http,
)

FRONTEND = BACKEND.parent / "frontend"
LEARNER = "default_learner"
SELECTED = f"assessment:selected:{LEARNER}"
SKILL = f"assessment:skill:{LEARNER}"
WRITING_TAB = '[data-assessment-skill="writing"]'
ESSAY_EDITOR = "#assessment-writing-body"
REVISION_EDITOR = "#writing-practice-revision"
TRANSFER_EDITOR = "#writing-transfer-body"
DEFAULT_FREE_TASK = "Shared spaces for neighbourhoods"


def button(page, label):
    return page.get_by_role("button", name=label, exact=True)


def heading(page, label):
    return page.get_by_role("heading", name=label, exact=True)


def open_free_writing_task(page, title=DEFAULT_FREE_TASK):
    card = page.get_by_role("article", name=title, exact=True)
    task = heading(page, title).and_(page.locator("#writing-task-title"))
    card.or_(task).wait_for()
    if card.is_visible():
        card.get_by_role("button").click()
    task.wait_for()


def create_runs(client, count):
    return [WritingRun.create(client, LEARNER) for _ in range(count)]


def init_context(browser, run, ui, *, block_storage=False):
    context = browser.new_context(service_workers="block")
    context.set_default_timeout(10_000)
    ui_host = urlsplit(ui).netloc
    api_host = urlsplit(str(run.client.base_url)).netloc

    def local_only(route):
        target = urlsplit(route.request.url)
        # Also prevent the dev server's default /api proxy from receiving a test request.
        allowed = (target.netloc == api_host or
                   (target.netloc == ui_host and target.path != "/api" and not target.path.startswith("/api/")))
        if target.scheme in {"http", "https"} and not allowed:
            route.abort("blockedbyclient")
        else:
            route.continue_()

    context.route("**/*", local_only)
    context.add_init_script(f"""
        if (location.hostname === '127.0.0.1') {{
            if (!localStorage.getItem({SELECTED!r})) localStorage.setItem({SELECTED!r}, {run.run_id!r});
            localStorage.setItem({SKILL!r}, 'writing');
        }}
    """)
    if block_storage:
        context.add_init_script("""
            const set = Storage.prototype.setItem;
            Storage.prototype.setItem = function (key, value) {
                if (this === sessionStorage && key.startsWith('assessment:writing-')) {
                    throw new DOMException('Simulated storage failure', 'QuotaExceededError');
                }
                return set.call(this, key, value);
            };
        """)
    return context


def enroll(context, ui):
    page = context.new_page()
    page.on("dialog", lambda dialog: dialog.accept())
    page.goto(f"{ui}/learn/assessment", wait_until="domcontentloaded")
    return page


def switch_run(page, run, *, expect):
    response = run.client.get(RUNS, params={"learner_id": run.learner})
    response.raise_for_status()
    ordered = [item["run_id"] for item in response.json()]
    history = page.locator("section").filter(has=heading(page, "评估记录"))
    records = history.locator("ul button")
    expect(records).to_have_count(len(ordered))
    target = records.nth(ordered.index(run.run_id))
    expect(target).to_have_attribute("aria-pressed", "false")
    target.click()
    page.wait_for_function("(keyAndId) => localStorage.getItem(keyAndId[0]) === keyAndId[1]",
                           arg=[SELECTED, run.run_id])


def start_essay(page):
    button(page, "开始 Writing").click()
    return page.locator(ESSAY_EDITOR)


def verify_drafts_and_tabs(browser, client, ui, expect):
    run, other = create_runs(client, 2)
    context = init_context(browser, run, ui)
    try:
        page = enroll(context, ui)
        editor = start_essay(page)
        editor.fill(ESSAY)
        button(page, "保存服务端草稿").click()
        expect(page.locator("#assessment-writing-save-state")).to_contain_text("服务端草稿已保存")
        assert run.call("GET")["draft"]["body"] == ESSAY
        page.reload(wait_until="domcontentloaded")
        expect(editor).to_have_value(ESSAY)

        original_local = ESSAY + " This edit stays with the first assessment."
        editor.fill(original_local)
        switch_run(page, other, expect=expect)
        second = start_essay(page)
        expect(second).to_have_value("")
        second.fill("An unrelated draft in another assessment.")
        switch_run(page, run, expect=expect)
        expect(editor).to_have_value(original_local)
        assert run.call("GET")["draft"]["body"] == ESSAY

        tab = enroll(context, ui)
        tab_editor = tab.locator(ESSAY_EDITOR)
        expect(tab_editor).to_have_value(ESSAY)
        winner = "The other tab saves this version first."
        tab_editor.fill(winner)
        button(tab, "保存服务端草稿").click()
        expect(tab.locator("#assessment-writing-save-state")).to_contain_text("服务端草稿已保存")
        button(page, "保存服务端草稿").click()
        expect(button(page, "采用服务器草稿")).to_be_visible()
        expect(editor).to_have_value(original_local)
        assert run.call("GET")["draft"]["body"] == winner
        button(page, "采用服务器草稿").click()
        expect(editor).to_have_value(winner)
    finally:
        context.close()


def verify_lost_submit(browser, client, ui, expect, *, commit_before_loss):
    (run,) = create_runs(client, 1)
    context = init_context(browser, run, ui)
    try:
        page = enroll(context, ui)
        editor = start_essay(page)
        editor.fill(ESSAY)
        pattern = re.compile(rf"{re.escape(RUNS)}/{run.run_id}/writing/submit(?:\?.*)?$")
        submitted = []
        stop = True

        def submit_route(route):
            if route.request.method != "POST":
                route.fallback()
                return
            submitted.append(route.request.post_data_json)
            if not stop:
                route.fallback()
                return
            if commit_before_loss:
                assert route.fetch().ok
            route.abort("internetdisconnected")

        page.route(pattern, submit_route)
        button(page, "正式提交作文").click()
        if commit_before_loss:
            expect(heading(page, "作文已提交 · 写作能力未评估")).to_be_visible()
            page.reload(wait_until="domcontentloaded")
            expect(heading(page, "作文已提交 · 写作能力未评估")).to_be_visible()
            assert len(submitted) == 1
        else:
            expect(page.get_by_role("alert").filter(has_text="暂时无法确认提交结果")).to_be_visible()
            assert run.call("GET")["submission"] is None
            assert len(submitted) == 1
            key = f"assessment:writing-recovery:v1:{LEARNER}:{run.run_id}"
            page.reload(wait_until="domcontentloaded")
            expect(editor).to_have_value(ESSAY)
            expect(button(page, "重试正式提交")).to_be_enabled()
            saved = page.evaluate("key => JSON.parse(sessionStorage.getItem(key)).pendingSubmission", key)
            assert saved == submitted[0] and saved["idempotency_key"]
            stop = False
            button(page, "重试正式提交").click()
            expect(heading(page, "作文已提交 · 写作能力未评估")).to_be_visible()
            assert submitted == [saved, saved]
        assert run.call("GET")["submission"]["body"] == ESSAY
    finally:
        context.close()


def verify_training_and_transfer(browser, client, ui, expect):
    (run,) = create_runs(client, 1)
    run.submit_essay()
    context = init_context(browser, run, ui)
    try:
        page = enroll(context, ui)
        button(page, "打开作文诊断").click()
        button(page, "开始诊断").click()
        page.locator("#writing-diagnostic-answer").fill(ANSWER)
        button(page, "保存回答并更新假设").click()
        button(page, "生成探索性练习").click()
        revision = page.locator(REVISION_EDITOR)
        revision.fill(REVISION)
        with page.expect_response(lambda reply: "/writing/training/draft" in reply.url and reply.request.method == "PUT") as saved:
            button(page, "保存修订草稿").click()
        assert saved.value.ok
        page.reload(wait_until="domcontentloaded")
        button(page, "打开作文诊断").click()
        expect(revision).to_have_value(REVISION)
        button(page, "正式提交修订").click()
        expect(heading(page, "原文与正式修订对照")).to_be_visible()
        expect(page.get_by_role("region", name="修订语义反馈")).to_contain_text("语义尚未评价")
        expect(button(page, "评价正式修订")).to_have_count(0)
        button(page, "进入独立迁移").click()
        button(page, "开始独立迁移").click()
        transfer = page.locator(TRANSFER_EDITOR)
        expect(transfer).to_have_value("")
        expect(page.locator(WRITING_TAB)).not_to_contain_text(REVISION)
        expect(page.locator(WRITING_TAB)).not_to_contain_text(ANSWER)
        expect(page.locator(WRITING_TAB)).not_to_contain_text(ESSAY.split("\n")[0])
        expect(heading(page, "初始候选假设")).to_have_count(0)
        expect(revision).to_have_count(0)
        transfer.fill(TRANSFER)
        with page.expect_response(lambda reply: "/writing/transfer/draft" in reply.url and reply.request.method == "PUT") as saved:
            button(page, "保存迁移草稿").click()
        assert saved.value.ok
        page.reload(wait_until="domcontentloaded")
        expect(transfer).to_have_value(TRANSFER)
        button(page, "正式提交迁移").click()
        result = heading(page, "迁移作答已保存")
        expect(result).to_be_visible()
        page.reload(wait_until="domcontentloaded")
        expect(result).to_be_visible()
        expect(page.get_by_role("region", name="迁移作答记录")).to_contain_text(TRANSFER)
        expect(page.get_by_role("region", name="独立迁移语义反馈")).to_contain_text("语义尚未评价")
        expect(button(page, "评价迁移作答")).to_have_count(0)
        assert run.call("GET", "/transfer")["response"]["observation"]["evaluation_status"] == "not_assessed"
        assert run.call("GET", "/training")["revision"]["body"] == REVISION
        assert run.call("GET")["submission"]["body"] == ESSAY
    finally:
        context.close()


def verify_storage_failure(browser, client, ui, expect):
    run, other = create_runs(client, 2)
    context = init_context(browser, run, ui, block_storage=True)
    try:
        page = enroll(context, ui)
        editor = start_essay(page)
        editor.fill(ESSAY)
        expect(page.get_by_role("alert").filter(has_text="本地恢复存储不可用")).to_be_visible()
        button(page, "正式提交作文").click()
        expect(page.get_by_role("alert").filter(has_text="无法安全保存待确认提交")).to_be_visible()
        assert run.call("GET")["submission"] is None
        expect(editor).to_have_value(ESSAY)
        switch_run(page, other, expect=expect)
        expect(button(page, "开始 Writing")).to_be_visible()
        switch_run(page, run, expect=expect)
        expect(editor).to_have_value(ESSAY)
        button(page, "保存服务端草稿").click()
        expect(page.locator("#assessment-writing-save-state")).to_contain_text("服务端草稿已保存")
        page.reload(wait_until="domcontentloaded")
        expect(editor).to_have_value(ESSAY)
    finally:
        context.close()


def verify_free_writing_navigation(browser, client, ui, expect):
    base = "/api/v1/writing/sessions"
    context = browser.new_context(service_workers="block")
    context.set_default_timeout(10_000)
    try:
        page = context.new_page()
        page.goto(ui, wait_until="domcontentloaded")
        page.get_by_role("link", name="Writing 写作 可练习 进入写作").click()
        open_free_writing_task(page)
        page.evaluate("""() => {
            const original = Storage.prototype.setItem;
            Storage.prototype.setItem = function(key, value) {
                if (window.rejectWritingCache && this === localStorage && key.startsWith('verbatrail.writing.draft.v2:')) {
                    throw new DOMException('Synthetic failed cache write', 'QuotaExceededError');
                }
                return original.call(this, key, value);
            };
            const read = Storage.prototype.getItem;
            Storage.prototype.getItem = function(key) {
                const value = read.call(this, key);
                if (value !== null && window.rejectIntentReads && this === localStorage && key.startsWith('verbatrail.writing.submit.v2:')) {
                    throw new DOMException('Synthetic read failure', 'SecurityError');
                }
                return value;
            };
        }""")
        editor = page.locator("#writing-essay")
        status = page.locator("#writing-save-status")
        guide = button(page, "开始或继续引导写作")
        save = button(page, "保存草稿")
        blocked = page.get_by_role("alert").filter(has_text="尚未可靠保存")
        waiting = page.get_by_role("alert").filter(has_text="请等待处理结束后再切换")
        expect(editor).to_have_value("")

        def toggle_cache(block):
            page.evaluate("block => { window.rejectWritingCache = block; }", block)

        session = client.post(base, json={"learner_id": LEARNER}).raise_for_status().json()
        draft_url = f"{base}/{session['session_id']}/draft"
        drafts = re.compile(re.escape(draft_url) + r"(?:\?.*)?$")
        revisions = re.compile(re.escape(f"{base}/{session['session_id']}/revisions") + r"(?:\?.*)?$")

        def go_and_restore(body):
            guide.click()
            expect(heading(page, "引导写作")).to_be_visible()
            button(page, "← 返回 Writing").click()
            expect(editor).to_have_value(body)

        def sync_current():
            if save.is_enabled():
                save.click()
            expect(status).to_contain_text("服务器草稿已保存")

        def abort_network(route):
            if route.request.method == "PUT":
                route.abort("internetdisconnected")
            else:
                route.continue_()

        # A failed local write and blocked server never make the last edit safe.
        toggle_cache(True)
        page.route(drafts, abort_network)
        editor.fill("The first unsaved draft.")
        guide.evaluate("element => element.click()")
        expect(blocked).to_be_visible()
        expect(editor).to_have_value("The first unsaved draft.")
        expect(page.get_by_role("alert").filter(has_text="草稿未同步到服务器")).to_be_visible()
        guide.click()
        expect(blocked).to_be_visible()
        button(page, "Learn").click()
        expect(editor).to_have_value("The first unsaved draft.")
        page.evaluate("""() => {
            window.writingPopObserved = false;
            window.addEventListener('popstate', () => { window.writingPopObserved = true; }, { once: true });
            history.back();
        }""")
        page.wait_for_function("window.writingPopObserved && location.pathname === '/learn/writing'")
        expect(editor).to_have_value("The first unsaved draft.")
        latest = "I stayed in the editor and added this sentence."
        editor.fill(latest)
        page.unroute(drafts, abort_network)
        sync_current()
        go_and_restore(latest)

        # Keep the old PUT outstanding while entering newer text. Its success
        # must not unlock navigation while the newer write is blocked.
        held = []
        def hold_old(route):
            if route.request.method != "PUT":
                route.continue_()
            elif not held:
                held.append(route)
            else:
                route.abort("internetdisconnected")

        page.route(drafts, hold_old)
        old = "An older revision already sent to the server."
        with page.expect_request(lambda req: req.method == "PUT" and drafts.search(req.url)):
            editor.fill(old)
        expect(status).to_contain_text("正在保存草稿")
        newest = "An extra sentence typed while the old request was running."
        editor.fill(newest)
        guide.click()
        expect(waiting).to_be_visible()
        assert held[0].request.post_data_json["body"] == old
        with page.expect_response(lambda reply: reply.request.method == "PUT" and drafts.search(reply.url)) as older:
            held[0].continue_()
        assert older.value.ok and older.value.json()["body"] == old
        expect(status).not_to_contain_text("正在保存草稿")
        guide.click()
        expect(blocked).to_be_visible()
        expect(editor).to_have_value(newest)
        page.unroute(drafts, hold_old)
        sync_current()
        go_and_restore(newest)

        # A durable local copy may recover even when draft PUTs remain offline.
        toggle_cache(False)
        page.route(drafts, abort_network)
        cached = "This draft survives the trip through the local recovery cache."
        editor.fill(cached)
        expect(page.get_by_role("alert").filter(has_text="草稿未同步到服务器")).to_be_visible()
        cache_prefix = f"verbatrail.writing.draft.v2:{session['session_id']}:"
        page.evaluate("""prefix => {
            const key = Object.keys(localStorage).find(key => key.startsWith(prefix));
            const copy = JSON.parse(localStorage.getItem(key));
            localStorage.setItem(key, JSON.stringify({ ...copy, body: 'A stale cached draft.' }));
        }""", cache_prefix)
        guide.click()
        expect(blocked).to_be_visible()
        expect(editor).to_have_value(cached)
        cached += " This is the latest edit."
        editor.fill(cached)
        go_and_restore(cached)
        page.unroute(drafts, abort_network)
        sync_current()

        # A concurrent write makes the observed server version stale. Keep
        # the local text until the learner explicitly resolves the conflict.
        toggle_cache(True)
        current = client.post(base, json={"learner_id": LEARNER}).raise_for_status().json()["draft"]
        client.put(draft_url, json={"body": "A concurrent tab saved this.", "version": current["version"]}).raise_for_status()
        conflict_text = "This local text must survive the conflict."
        editor.fill(conflict_text)
        resolve = button(page, "用当前文本覆盖服务器草稿")
        expect(resolve).to_be_visible()
        guide.click()
        expect(blocked).to_be_visible()
        expect(editor).to_have_value(conflict_text)
        resolve.click()
        expect(status).to_contain_text("服务器草稿已保存")
        go_and_restore(conflict_text)

        # A saved draft alone does not persist a lost-response submission key.
        submitted = []
        def discard_reply(route):
            if route.request.method == "POST":
                submitted.append(route.request.post_data_json)
                assert route.fetch().ok
                route.abort("internetdisconnected")
            else:
                route.continue_()

        page.route(revisions, discard_reply)
        page.evaluate("window.rejectIntentReads = true")
        button(page, "提交作文").click()
        expect(page.get_by_role("alert").filter(has_text="无法读回这次提交的恢复记录")).to_be_visible()
        assert submitted == []
        pending_key = page.locator("[data-writing-intent]").get_attribute("data-writing-intent")
        assert page.evaluate("key => Object.keys(localStorage).some(name => name.endsWith(key))", pending_key)
        page.evaluate("window.rejectIntentReads = false")
        button(page, "重试提交").click()
        expect(button(page, "重试提交")).to_be_enabled()
        assert submitted[0]["idempotency_key"] == pending_key
        page.evaluate("window.rejectIntentReads = true")
        guide.click()
        expect(blocked).to_be_visible()
        expect(editor).to_have_value(conflict_text)
        expect(editor).not_to_be_editable()
        page.evaluate("window.rejectIntentReads = false")
        page.unroute(revisions, discard_reply)
        with page.expect_request(lambda req: req.method == "POST" and revisions.search(req.url)) as retry:
            button(page, "重试提交").click()
        assert retry.value.post_data_json == submitted[0]
        expect(page.get_by_label("提交正文", exact=True)).to_have_text(conflict_text)
        go_and_restore(conflict_text)
        assert len(client.post(base, json={"learner_id": LEARNER}).raise_for_status().json()["revisions"]) == 1
    finally:
        context.close()


def verify_draft_reconciliation(browser, client, ui, expect):
    base = "/api/v1/writing/sessions"
    opened = lambda: client.post(base, json={"learner_id": LEARNER}).raise_for_status().json()
    context = browser.new_context(service_workers="block")
    try:
        page = context.new_page()
        session = opened()
        url = f"{base}/{session['session_id']}/draft"
        pattern = re.compile(re.escape(url) + r"\?")
        original = "A. This is the text the writer wants to keep."
        current = client.put(url, json={"body": original, "version": session["draft"]["version"]}).raise_for_status().json()
        page.goto(f"{ui}/learn/writing")
        open_free_writing_task(page)
        page.evaluate("""() => {
            const set = Storage.prototype.setItem, remove = Storage.prototype.removeItem;
            const isDraft = key => key.startsWith('verbatrail.writing.draft.v2:');
            Storage.prototype.setItem = function (key, value) {
                if (window.blockDraft && isDraft(key)) throw new DOMException('draft denied', 'QuotaExceededError');
                return set.call(this, key, value);
            };
            Storage.prototype.removeItem = function (key) {
                if (window.blockDraft && isDraft(key)) throw new DOMException('cleanup denied', 'SecurityError');
                return remove.call(this, key);
            };
        }""")
        editor = page.locator("#writing-essay")
        guide = button(page, "开始或继续引导写作")
        save = button(page, "保存草稿")
        blocked = page.get_by_role("alert").filter(has_text="尚未可靠保存")
        status = page.locator("#writing-save-status")
        expect(editor).to_have_value(original)
        # Keep an identifiable old cache when writes and deletion are subsequently denied.
        editor.fill("An obsolete recovery copy.")
        page.evaluate("window.blockDraft = true")
        editor.fill(original)

        for commits in (True, False):
            held = []
            page.route(pattern, lambda route: held.append(route))
            with page.expect_request(lambda req: req.method == "PUT" and pattern.search(req.url)) as sent:
                editor.fill("B. This earlier draft must not replace A.")
            old_payload = sent.value.post_data_json
            assert old_payload["version"] == current["version"], (old_payload, current)
            editor.fill(original)
            assert held
            if commits:
                assert held[0].fetch().ok
            held[0].abort("internetdisconnected")
            page.unroute(pattern)
            expect(status).to_have_text("服务器草稿版本待核对")
            guide.click()
            expect(blocked).to_be_visible()
            expect(editor).to_have_value(original)
            if commits:
                assert opened()["draft"]["body"] == old_payload["body"]
                save.click()
                resolve = button(page, "用当前文本覆盖服务器草稿")
                expect(resolve).to_be_enabled()
                assert opened()["draft"]["body"] == old_payload["body"]
                resolve.click()
            else:
                # The snapshot can still be A. Only a successful version advance
                # on A prevents a delayed B from changing it after navigation.
                assert opened()["draft"] == current
                with page.expect_response(lambda reply: pattern.search(reply.url) and reply.request.method == "PUT") as fence:
                    save.click()
                assert fence.value.ok and fence.value.request.post_data_json == {
                    "body": original, "version": current["version"], "advance_version": True,
                }
                assert client.put(url, json=old_payload).status_code == 409
            expect(status).to_contain_text("服务器草稿已保存")
            observed = opened()["draft"]
            assert observed["body"] == original and observed["version"] > current["version"]
            current = observed
        assert page.evaluate("""() => Object.entries(localStorage).some(([key, raw]) =>
            key.startsWith('verbatrail.writing.draft.v2:') && JSON.parse(raw).body === 'An obsolete recovery copy.')""")
        guide.click()
        expect(heading(page, "引导写作")).to_be_visible()
        button(page, "← 返回 Writing").click()
        expect(editor).to_have_value(original)
        assert opened()["draft"] == current
    finally:
        context.close()


def verify_independent_submission_intents(browser, client, ui, expect):
    base = "/api/v1/writing/sessions"
    opened = lambda: client.post(base, json={"learner_id": LEARNER}).raise_for_status().json()
    context = browser.new_context(service_workers="block")
    try:
        a, b = context.new_page(), context.new_page()
        for page in (a, b):
            page.goto(f"{ui}/learn/writing")
            open_free_writing_task(page)
            expect(page.locator("#writing-essay")).to_be_editable()
        session = opened()
        sid = session["session_id"]
        draft_url = f"{base}/{sid}/draft"
        draft = re.compile(re.escape(draft_url) + r"\?")
        revisions = re.compile(re.escape(f"{base}/{sid}/revisions") + r"\?")
        editor_a, editor_b = a.locator("#writing-essay"), b.locator("#writing-essay")

        # Two real tabs start at one version. Winning tab B must not be
        # overwritten, and A keeps its independent copy after the 409.
        held = []
        a.route(draft, lambda route: held.append(route))
        with a.expect_request(lambda req: req.method == "PUT" and draft.search(req.url)):
            editor_a.fill("A tab has an unsaved draft.")
        editor_b.fill("B tab wins the concurrent draft save.")
        expect(b.locator("#writing-save-status")).to_contain_text("服务器草稿已保存")
        saved_b = opened()["draft"]
        with a.expect_response(lambda reply: draft.search(reply.url)) as conflict:
            held[0].continue_()
        assert conflict.value.status == 409
        a.unroute(draft)
        expect(editor_a).to_have_value("A tab has an unsaved draft.")
        expect(button(a, "使用服务器草稿")).to_be_enabled()
        assert opened()["draft"] == saved_b
        a_copy = a.evaluate("""() => Object.entries(localStorage).filter(([key, raw]) =>
            key.startsWith('verbatrail.writing.draft.v2:') && JSON.parse(raw).body === 'A tab has an unsaved draft.')""")
        assert len(a_copy) == 1
        button(a, "使用服务器草稿").click()
        expect(editor_a).to_have_value(saved_b["body"])

        payloads = []
        def interrupt(route, *, commit):
            payloads.append(route.request.post_data_json)
            if commit:
                assert route.fetch().ok
            route.abort("internetdisconnected")

        initial_count = len(opened()["revisions"])
        a.route(revisions, lambda route: interrupt(route, commit=True))
        submit_a = button(a, "提交修订版" if initial_count else "提交作文")
        expect(submit_a).to_be_enabled()
        submit_a.click()
        expect(button(a, "重试提交")).to_be_enabled()
        first = payloads[0]
        assert first["body"] == saved_b["body"] and len(opened()["revisions"]) == initial_count + 1
        button(a, "开始或继续引导写作").click()
        expect(heading(a, "引导写作")).to_be_visible()
        a.unroute(revisions)

        b.reload()
        next_body = "B saved this separate body while submission A was pending."
        editor_b.fill(next_body)
        expect(b.locator("#writing-save-status")).to_contain_text("服务器草稿已保存")
        assert opened()["draft"]["body"] == next_body
        b.route(revisions, lambda route: interrupt(route, commit=False))
        button(b, "提交修订版").click()
        expect(button(b, "重试提交")).to_be_enabled()
        second = payloads[1]
        assert first["idempotency_key"] != second["idempotency_key"] and second["body"] == next_body

        button(a, "← 返回 Writing").click()
        expect(editor_a).to_have_value(next_body)
        records = a.locator("[data-writing-intent]")
        expect(records).to_have_count(2)
        for payload in (first, second):
            record = a.locator(f'[data-writing-intent="{payload["idempotency_key"]}"]')
            expect(record.locator("pre")).to_have_text(payload["body"])
            record.locator("summary").click()
            with a.expect_request(lambda req: req.method == "POST" and revisions.search(req.url)) as replay:
                record.get_by_role("button", name="重试此提交").click()
            assert replay.value.post_data_json == payload
            expect(record).to_have_count(0)
        assert len(opened()["revisions"]) == initial_count + 2
        assert opened()["draft"]["body"] == next_body
        for row, payload in zip(opened()["revisions"][:2], (second, first), strict=True):
            result = client.get(f"{base}/{sid}/revisions/{row['id']}").raise_for_status().json()
            assert result["body"] == payload["body"]
    finally:
        context.close()


def main():
    from playwright.sync_api import expect, sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--free-writing-only", action="store_true")
    options = parser.parse_args()

    vite = FRONTEND / "node_modules" / "vite" / "bin" / "vite.js"
    if not vite.is_file():
        raise RuntimeError("The browser check requires the frontend's installed Vite dependencies.")
    port = local_port()
    ui = f"http://127.0.0.1:{port}"
    with scratch() as directory:
        root = Path(directory)
        prepare_database(root)
        with server(root, cors_origin=ui) as (client, _):
            env = os.environ | {"VITE_API_BASE_URL": str(client.base_url).rstrip("/")}
            args = ["node", str(vite), "--host", "127.0.0.1", "--port", str(port), "--strictPort"]
            logfile = root / "vite.log"
            with local_process(args, cwd=FRONTEND, env=env, logfile=logfile) as process:
                with httpx.Client(base_url=ui, trust_env=False) as frontend:
                    wait_http(frontend, "/learn/assessment", process, logfile)
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(executable_path=os.environ.get("CHROME_BIN"))
                    try:
                        verify_free_writing_navigation(browser, client, ui, expect)
                        verify_draft_reconciliation(browser, client, ui, expect)
                        verify_independent_submission_intents(browser, client, ui, expect)
                        if not options.free_writing_only:
                            verify_drafts_and_tabs(browser, client, ui, expect)
                            verify_lost_submit(browser, client, ui, expect, commit_before_loss=False)
                            verify_lost_submit(browser, client, ui, expect, commit_before_loss=True)
                            verify_training_and_transfer(browser, client, ui, expect)
                            verify_storage_failure(browser, client, ui, expect)
                    finally:
                        browser.close()
    print("Free-writing recovery fault scenarios completed." if options.free_writing_only
          else "Writing D4 browser and free-writing recovery fault scenarios completed.")


if __name__ == "__main__":
    main()
