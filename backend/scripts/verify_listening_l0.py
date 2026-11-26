"""Verify Assessment Listening using disposable Electron and Vite environments."""

import argparse
from contextlib import ExitStack
from hashlib import sha256
import os
from pathlib import Path
import re

import httpx
from playwright.sync_api import expect, sync_playwright

from app.content import listening_initial_assessment as content
from scripts.verify_writing_d4_desktop import open_desktop, watch_backend
from scripts.writing_d4_harness import BACKEND, RUNS, local_port, local_process, prepare_database, scratch, server, wait_http


FRONTEND = BACKEND.parent / "frontend"
LEARNER = "default_learner"
AUDIO_NAME = "Listening 初始评估音频"


def open_assessment(page):
    page.get_by_role("button", name="进入初始能力评估 →", exact=True).click()
    expect(page.get_by_role("heading", name="初始能力评估", exact=True)).to_be_visible()


def play_audio(page, expected_url):
    audio = page.get_by_label(AUDIO_NAME, exact=True)
    expect(audio).to_be_visible()
    assert audio.evaluate("(audio) => audio.src") == expected_url
    element = audio.element_handle()
    media = page.wait_for_function(
        "audio => audio.readyState >= 1 && { duration: audio.duration, url: audio.currentSrc }",
        arg=element,
    ).json_value()
    assert media["url"] == expected_url and media["duration"] > 1, media

    audio.scroll_into_view_if_needed()
    audio.click(position={"x": 20, "y": audio.bounding_box()["height"] / 2})
    playback = page.wait_for_function(
        """audio => {
            return !audio.paused && !audio.muted && audio.volume > 0 && audio.currentTime >= 1
                && { time: audio.currentTime, duration: audio.duration, volume: audio.volume };
        }""",
        arg=element,
    ).json_value()
    audio.evaluate("(audio) => audio.pause()")

    # Check the exact pinned recording via HTTP in addition to media-element playback.
    wav = page.request.get(expected_url)
    assert wav.ok, wav.status
    assert wav.headers["content-type"] == "audio/wav"
    assert sha256(wav.body()).hexdigest().upper() == content.AUDIO_SHA256
    return playback


def show_result(page, result):
    expect(page.get_by_text(f"本次答对 {result['correct_count']} / {len(content.QUESTIONS)} 题")).to_be_visible()
    task = page.locator('[data-assessment-skill="listening"]')
    expect(task.get_by_text(re.compile(r"^证据有效性："))).to_have_count(len(content.QUESTIONS))
    for fieldset, question in zip(task.locator("fieldset").all(), result["questions"], strict=True):
        expect(fieldset.get_by_text(f"正确答案：{question['correct_answer']}", exact=True)).to_be_visible()
        expect(fieldset.get_by_text(question["explanation"], exact=True)).to_be_visible()


def complete_assessment(page, api, *, absolute_audio_url=None):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    open_assessment(page)
    with page.expect_response(lambda r: r.url.endswith(RUNS) and r.request.method == "POST") as created:
        page.get_by_role("button", name="开始新一轮评估", exact=True).click()
    assert created.value.ok
    run_id = created.value.json()["run_id"]
    path = f"{RUNS}/{run_id}/listening"
    page.get_by_role("button", name=re.compile(r"^Listening：")).click()
    expected_url = absolute_audio_url or str(api.base_url.join(content.AUDIO_URL))
    media_statuses = []

    def observe_media(response):
        if response.url == expected_url and response.request.resource_type == "media":
            media_statuses.append(response.status)

    page.on("response", observe_media)
    if absolute_audio_url:
        def return_absolute(route):
            response = route.fetch()
            data = response.json()
            assert data["audio_url"] == content.AUDIO_URL
            route.fulfill(response=response, json=data | {"audio_url": expected_url})

        page.route(f"**{path}/start?learner_id={LEARNER}", return_absolute)
    with page.expect_response(lambda r: f"{path}/start?" in r.url) as started:
        page.get_by_role("button", name="开始 Listening", exact=True).click()
    assert started.value.ok
    assert started.value.json()["audio_url"] == (absolute_audio_url or content.AUDIO_URL)
    try:
        playback = play_audio(page, expected_url)
    except Exception as error:
        if errors:
            raise AssertionError(f"Listening render errors: {errors}") from error
        raise
    assert not errors, errors
    assert set(media_statuses) & {200, 206}, media_statuses
    playback["media_http"] = media_statuses

    # Select one wrong answer to exercise incorrect-result review as well.
    task = page.locator('[data-assessment-skill="listening"]')
    for index, question in enumerate(content.QUESTIONS):
        choice = question["answer"] if index < len(content.QUESTIONS) - 1 else question["options"][0]
        task.locator("fieldset").nth(index).get_by_role("radio", name=choice, exact=True).check()
    with page.expect_response(lambda r: r.url.endswith(f"{path}/submit")) as submission:
        task.get_by_role("button", name="提交作答", exact=True).click()
    assert submission.value.ok
    result = submission.value.json()
    assert result["task_status"] == "completed" and result["correct_count"] == len(content.QUESTIONS) - 1
    assert len(result["attempt_references"]) == len(content.QUESTIONS)
    assert {item["attempt_id"] for item in result["attempt_references"]} == {
        question["attempt_id"] for question in result["questions"]
    }
    show_result(page, result)
    return path, result, playback


def verify_electron(playwright, executable):
    with scratch() as directory:
        profile = Path(directory) / "listening-profile"
        profile.mkdir()
        port = local_port()
        with ExitStack() as observation:
            with open_desktop(playwright, executable, profile, port) as (page, api, process):
                _, stopped = observation.enter_context(watch_backend(process.pid, profile, port))
                path, result, playback = complete_assessment(page, api)
            stopped()
        print(f"Electron: real audio playback {playback}; result {result['correct_count']}/6.", flush=True)

        with ExitStack() as observation:
            with open_desktop(playwright, executable, profile, port) as (page, api, process):
                _, stopped = observation.enter_context(watch_backend(process.pid, profile, port))
                open_assessment(page)
                expect(page.get_by_role("button", name=re.compile(r"^Listening：completed$"))).to_have_attribute(
                    "aria-pressed", "true"
                )
                show_result(page, result)
                assert api.get(path, params={"learner_id": LEARNER}).raise_for_status().json() == result
            stopped()
        print("Electron: relaunched profile restored the selected assessment and all six evidence references.", flush=True)


def verify_browser(playwright, executable):
    with scratch() as directory:
        root = Path(directory)
        prepare_database(root)
        port = local_port()
        ui = f"http://127.0.0.1:{port}"
        with server(root, cors_origin=ui) as (api, _):
            assert str(api.base_url).rstrip("/") != ui
            env = os.environ | {"VITE_API_BASE_URL": str(api.base_url).rstrip("/")}
            vite = FRONTEND / "node_modules" / "vite" / "bin" / "vite.js"
            command = ["node", str(vite), "--host", "127.0.0.1", "--port", str(port), "--strictPort"]
            logfile = root / "vite.log"
            with local_process(command, cwd=FRONTEND, env=env, logfile=logfile) as process:
                with httpx.Client(base_url=ui, trust_env=False) as frontend:
                    wait_http(frontend, "/", process, logfile)
                browser = playwright.chromium.launch(executable_path=executable)
                try:
                    for absolute_url in (None, f"{ui}{content.AUDIO_URL}"):
                        page = browser.new_page()
                        page.goto(ui)
                        _, result, playback = complete_assessment(page, api, absolute_audio_url=absolute_url)
                        kind = "absolute" if absolute_url else "relative"
                        print(f"Vite cross-origin ({kind}): real audio playback {playback}; "
                              f"result {result['correct_count']}/6.", flush=True)
                        page.close()
                finally:
                    browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--electron", type=Path, required=True, help="VerbaTrail Windows shortcut target")
    parser.add_argument("--chrome", default=os.environ.get("CHROME_BIN"), help="Optional installed Chromium executable")
    args = parser.parse_args()
    with sync_playwright() as playwright:
        verify_electron(playwright, args.electron.resolve(strict=True))
        verify_browser(playwright, args.chrome)


if __name__ == "__main__":
    main()
