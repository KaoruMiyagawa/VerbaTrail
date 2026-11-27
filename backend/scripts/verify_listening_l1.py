"""Verify the Learn Listening tutorial with real playback in isolated Windows Electron."""

import argparse
from contextlib import ExitStack
from pathlib import Path
import re

from playwright.sync_api import expect, sync_playwright

from app.api.v1.listening import LESSON
from app.content import listening_tutorial as content
from scripts.verify_writing_d4_desktop import open_desktop, watch_backend
from scripts.writing_d4_harness import local_port, scratch


SESSIONS = "/api/v1/listening/sessions"
CASES = {
    1: ("Room 12", "distractor"),
    2: ("The north entrance", "paraphrase"),
    3: ("10:50", "detail"),
    5: ("Before Thursday", "qualifier"),
}


def click(page, name):
    page.get_by_role("button", name=name, exact=True).click()


def open_listening(page):
    page.get_by_role("link", name=re.compile("进入听力")).click()
    expect(page.get_by_role("heading", name="Listening · 听力")).to_be_visible()


def playback(page, label, *, scope=None, start=0, end=None):
    audio = page.get_by_label(label, exact=True)
    audio.scroll_into_view_if_needed()
    media = audio.element_handle()
    page.wait_for_function("a => a.readyState >= 1", arg=media)
    if scope is None:
        audio.click(position={"x": 20, "y": audio.bounding_box()["height"] / 2})
    else:
        scope.get_by_role("button", name=re.compile(r"^(从头播放|播放指定片段)")).click()
    observed = page.wait_for_function(
        """({audio, start}) => !audio.paused && !audio.muted && audio.volume > 0
               && audio.currentTime >= start + 0.25
               && { seconds: audio.currentTime, source: audio.currentSrc.split('#')[0],
                    duration: audio.duration }""", arg={"audio": media, "start": start},
    ).json_value()
    response = page.request.get(observed["source"])
    assert response.ok and response.headers["content-type"] in ("audio/wav", "audio/mpeg")
    if end is None:
        audio.evaluate("a => a.pause()")
    else:
        assert start <= observed["seconds"] < end
        page.wait_for_function(
            "({audio, end}) => audio.paused && Math.abs(audio.currentTime - end) < 0.55",
            arg={"audio": media, "end": end},
        )
    return observed


def teach(page, api, session_path, number, skill, *, lose_practice_response=False):
    question = page.locator(".listening-question").nth(number - 1)
    click(question, "进入错题教学")
    panel = page.get_by_role("region", name="错题专项教学", exact=True)
    expect(panel.get_by_text(content.PROBES[number].question, exact=True)).to_be_visible()
    original = LESSON["questions"][number - 1]
    playback(page, "原题证据音频", scope=panel.locator(".listening-tutorial-audio").first,
             start=original["start"], end=original["end"] if number == 1 else None)
    panel.get_by_role("radio", name=content.REPORTS[skill], exact=True).check()
    click(panel, "保存追问回答")
    practice = panel.get_by_role("region", name="专项精听", exact=True)
    item = content.PRACTICE[skill]
    expect(practice.get_by_text(item.transcript, exact=True)).to_have_count(0)
    assert playback(page, "专项精听音频", scope=practice)["source"].endswith(item.audio_url)
    practice.get_by_role("radio", name=item.options[item.correct_index], exact=True).check()
    question_id = f"{LESSON['content_version']}-q{number}"
    uri = f"{session_path}/tutorial/{question_id}"

    if lose_practice_response:
        def lose(route):
            saved = route.fetch()
            assert saved.ok and saved.json()["practice"]["feedback"]["is_correct"]
            route.abort()
        page.route(f"**{uri}/answer", lose, times=1)

    click(practice, "提交精听作答")
    expect(practice.get_by_text(item.transcript, exact=True)).to_be_visible()
    expect(panel.get_by_role("alert")).to_have_count(0)
    transfer = panel.get_by_role("region", name="独立迁移", exact=True)
    new_item = content.TRANSFERS[skill][0]
    expect(transfer.get_by_text(new_item.transcript, exact=True)).to_have_count(0)
    assert playback(page, "独立迁移音频", scope=transfer)["source"].endswith(new_item.audio_url)
    option = new_item.correct_index if number != 5 else (new_item.correct_index + 1) % len(new_item.options)
    transfer.get_by_role("radio", name=new_item.options[option], exact=True).check()
    click(transfer, "提交新题作答")
    expect(transfer.get_by_text(new_item.transcript, exact=True)).to_be_visible()
    state = api.get(uri).raise_for_status().json()
    assert state["transfer"]["feedback"]["is_correct"] == (number != 5)
    assert state["ability_status"] == "not_assessed"
    return uri, state


def verify_audio_catalogue(page):
    decoded = page.evaluate(
        """async urls => {
            const context = new AudioContext();
            try {
                return await Promise.all(urls.map(async url => {
                    const response = await fetch(url);
                    if (!response.ok || !response.headers.get('content-type').startsWith('audio/mpeg')) {
                        throw new Error('Cannot fetch audio: ' + url);
                    }
                    const recording = await context.decodeAudioData(await response.arrayBuffer());
                    const sound = recording.getChannelData(0).some(sample => Math.abs(sample) > 0.02);
                    return { duration: recording.duration, sound };
                }));
            } finally {
                await context.close();
            }
        }""", [item.audio_url for item in content.ITEMS.values()],
    )
    assert len(decoded) == 12 and all(4 < item["duration"] < 15 and item["sound"] for item in decoded)


def verify(playwright, executable, screenshots):
    with scratch() as directory:
        profile = Path(directory) / "listening-l1-profile"
        profile.mkdir()
        port = local_port()
        with ExitStack() as observation:
            with open_desktop(playwright, executable, profile, port) as (page, api, process):
                _, stopped = observation.enter_context(watch_backend(process.pid, profile, port))
                open_listening(page)
                with page.expect_response(lambda r: r.url.endswith(SESSIONS) and r.request.method == "POST") as created:
                    click(page.get_by_role("article", name=LESSON["title"]), "开始练习")
                data = created.value.json()
                assert created.value.ok
                session_path = f"{SESSIONS}/{data['session_id']}"
                assert playback(page, "英语听力音频")["source"].endswith(LESSON["audio_url"])
                for number, item in enumerate(LESSON["questions"], 1):
                    selected = CASES[number][0] if number in CASES else item["answer"]
                    page.locator(".listening-question").nth(number - 1).get_by_role(
                        "radio", name=selected, exact=True).check()
                expect(page.get_by_role("button", name="进入错题教学")).to_have_count(0)
                click(page, "提交并查看结果")
                expect(page.get_by_role("heading", name="本次结果：1 / 5")).to_be_visible()
                formal = api.get(session_path).raise_for_status().json()
                states = dict(teach(page, api, session_path, number, skill, lose_practice_response=number == 1)
                              for number, (_, skill) in CASES.items())
                verify_audio_catalogue(page)
                assert len({state["source_attempt_id"] for state in states.values()}) == len(CASES)
                assert api.get(session_path).raise_for_status().json() == formal
                if screenshots:
                    page.get_by_role("region", name="独立迁移", exact=True).screenshot(
                        path=screenshots / "listening-l1-transfer.png")
            stopped()
        print("Electron: four tutorial branches; eight new clips and four source segments played; "
              "all twelve new clips decoded; lost practice response recovered.", flush=True)

        with ExitStack() as observation:
            with open_desktop(playwright, executable, profile, port) as (page, api, process):
                _, stopped = observation.enter_context(watch_backend(process.pid, profile, port))
                open_listening(page)
                expect(page.get_by_role("heading", name="本次结果：1 / 5")).to_be_visible()
                expect(page.get_by_text(content.TRANSFERS["qualifier"][0].transcript, exact=True)).to_be_visible()
                # Exercise the server-backed history entry as well as the active-session shortcut.
                click(page, "← 返回材料列表")
                page.get_by_role("button", name=re.compile(r"本次成绩 1\/5.*打开记录")).click()
                click(page.locator(".listening-question").nth(0), "进入错题教学")
                expect(page.get_by_text(content.TRANSFERS["distractor"][0].transcript, exact=True)).to_be_visible()
                assert api.get(session_path).raise_for_status().json() == formal
                for uri, state in states.items():
                    assert api.get(uri).raise_for_status().json() == state
            stopped()
        print("Electron: relaunched isolated SQLite restored the formal score and all four tutorial records.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--electron", type=Path, required=True, help="Target of the Windows VerbaTrail shortcut")
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        verify(playwright, args.electron.resolve(strict=True), args.screenshots)


if __name__ == "__main__":
    main()
