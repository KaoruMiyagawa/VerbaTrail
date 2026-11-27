"""Exercise all Listening L2 materials in an isolated Windows Electron profile."""

import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import re

from playwright.sync_api import TimeoutError as PlaywrightTimeout, expect, sync_playwright

from app.api.v1.listening import CATALOGUE, LEGACY_LESSON
from app.content import listening_tutorial
from app.content.listening_l2 import L2_TRANSFER_ITEMS, MATERIALS
from app.content.listening_l2_audio import AUDIO_METADATA
from scripts.verify_listening_l1 import SESSIONS, click, open_listening, playback
from scripts.verify_writing_d4_desktop import open_desktop, watch_backend
from scripts.writing_d4_harness import local_port, scratch


CASES = {
    "saturday-repair-market": ({1: "At the train station", 3: "  BLUE   TAG ", 4: "entrance"},
                               {1: "distractor", 4: "qualifier"}, {}),
    "cycle-service-booking": ({1: " FRIDAY ", 2: " ０９ : ３０ A.M. ", 3: "side gat"},
                              {1: "qualifier"}, {3: "unresolved_fill"}),
    "campus-rain-garden": ({3: "Label storage trays", 6: " SKETCH-MAP "}, {3: "paraphrase"}, {}),
    "harbour-community-centre": ({1: "A class timetable", 4: "by the café"}, {1: "detail"}, {4: "word_limit"}),
    "urban-night-temperatures": ({2: ("Free movement of air", "A position beside an outdoor fan"), 3: " 12 A.M. "},
                                 {2: "distractor"}, {}),
}
BACK = "← 返回材料列表"


def open_card(page, lesson, label="开始练习"):
    click(page.get_by_role("article", name=lesson["title"]), label)
    expect(page.get_by_role("heading", name=lesson["title"], exact=True)).to_be_visible()


def media_start(page, lesson, rate):
    audio = page.get_by_label("英语听力音频", exact=True)
    audio.scroll_into_view_if_needed()
    media = audio.element_handle()
    page.wait_for_function("a => a.readyState >= 1", arg=media)
    audio.evaluate("(a, rate) => { a.playbackRate = rate; }", rate)
    audio.click(position={"x": 20, "y": audio.bounding_box()["height"] / 2})
    observed = page.wait_for_function(
        """({audio, rate}) => !audio.paused && !audio.muted && audio.volume > 0
                && audio.playbackRate === rate && audio.currentTime > 0.25
                && {duration: audio.duration, source: audio.currentSrc, playbackRate: rate}""",
        arg={"audio": media, "rate": rate},
    ).json_value()
    assert observed["source"].endswith(lesson["audio_url"])
    assert abs(observed["duration"] - AUDIO_METADATA[lesson["id"]]["duration"]) < 0.12
    response = page.request.get(observed["source"])
    assert response.ok and response.headers["content-type"] == "audio/mpeg"
    return media, observed


def fill_question(question, item, selection):
    kind = item["kind"]
    if kind in {"table_fill", "sentence_fill"}:
        question.get_by_role("textbox").fill(selection)
    elif kind == "matching":
        question.get_by_role("combobox").select_option(selection)
    elif kind == "multi_select":
        for option in reversed(selection):
            question.get_by_role("checkbox", name=option, exact=True).check()
    else:
        question.get_by_role("radio", name=selection, exact=True).check()


def teach(page, api, uri, lesson, question_id, number, skill, *, check_boundary=False):
    question = page.locator(".listening-question").nth(number - 1)
    click(question, "进入错题教学")
    panel = page.get_by_role("region", name="错题专项教学", exact=True)
    expect(panel.get_by_role("button", name="保存追问回答")).to_be_visible()
    tutorial = f"{uri}/tutorial/{question_id}"
    state = api.get(tutorial).raise_for_status().json()
    assert state["hypotheses"][0]["id"] == skill
    original = lesson["questions"][number - 1]
    source_play = playback(page, "原题证据音频", scope=panel.locator(".listening-tutorial-audio").first,
                           start=original["start"], end=original["end"] if check_boundary else None)
    assert source_play["source"].endswith(lesson["audio_url"])
    panel.get_by_role("radio", name=listening_tutorial.REPORTS[skill], exact=True).check()
    click(panel, "保存追问回答")
    practice = panel.get_by_role("region", name="专项精听", exact=True)
    item = listening_tutorial.PRACTICE[skill]
    assert playback(page, "专项精听音频", scope=practice)["source"].endswith(item.audio_url)
    practice.get_by_role("radio", name=item.options[item.correct_index], exact=True).check()
    click(practice, "提交精听作答")
    transfer = panel.get_by_role("region", name="独立迁移", exact=True)
    expect(transfer).to_be_visible()
    state = api.get(tutorial).raise_for_status().json()
    new_item = L2_TRANSFER_ITEMS[state["transfer"]["id"]]
    assert "feedback" not in state["transfer"]
    expect(transfer.get_by_text(new_item.transcript, exact=True)).to_have_count(0)
    assert playback(page, "独立迁移音频", scope=transfer)["source"].endswith(new_item.audio_url)
    transfer.get_by_role("radio", name=new_item.options[new_item.correct_index], exact=True).check()
    click(transfer, "提交新题作答")
    expect(transfer.get_by_text(new_item.transcript, exact=True)).to_be_visible()
    saved = api.get(tutorial).raise_for_status().json()
    assert saved["transfer"]["feedback"]["is_correct"] and saved["ability_status"] == "not_assessed"
    return tutorial, saved


def verify_decoding(page):
    values = page.evaluate(
        """async recordings => {
            const context = new AudioContext();
            try {
                return await Promise.all(recordings.map(async ([id, duration]) => {
                    const response = await fetch('/audio/listening/listening-l2-v1/' + id + '.mp3');
                    if (!response.ok || !response.headers.get('content-type').startsWith('audio/mpeg')) {
                        throw new Error('Cannot fetch ' + id);
                    }
                    const audio = await context.decodeAudioData(await response.arrayBuffer());
                    return {id, duration: audio.duration, expected: duration,
                            sound: audio.getChannelData(0).some(sample => Math.abs(sample) > 0.02)};
                }));
            } finally { await context.close(); }
        }""", [(key, value["duration"]) for key, value in AUDIO_METADATA.items()],
    )
    assert len(values) == 13 and all(record["sound"] and abs(record["duration"] - record["expected"]) < 0.12
                                     for record in values)
    return values


def verify_legacy_draft(page, api):
    data = api.post(SESSIONS, json={}).raise_for_status().json()
    question = data["lesson"]["questions"][0]
    page.evaluate(
        """({id, qid}) => {
            localStorage.setItem('verbatrail.listening.active.v1', id);
            localStorage.setItem('verbatrail.listening.draft.v1', JSON.stringify({[qid]: 'Room 24'}));
        }""", {"id": data["session_id"], "qid": question["id"]},
    )
    page.reload()
    expect(page.get_by_role("heading", name=LEGACY_LESSON["title"], exact=True)).to_be_visible()
    expect(page.get_by_role("radio", name="Room 24", exact=True)).to_be_checked()
    assert page.evaluate("localStorage.getItem('verbatrail.listening.draft.v1')") is None
    click(page, BACK)


def submit_material(page, api, lesson, *, rate, lost_response=False):
    aid = lesson["id"]
    overrides, routes, unsupported = CASES[aid]
    with page.expect_response(lambda r: r.url.endswith(SESSIONS) and r.request.method == "POST") as created:
        open_card(page, lesson)
    data = created.value.json()
    assert created.value.ok and data["lesson"]["content_version"] == lesson["content_version"]
    uri = f"{SESSIONS}/{data['session_id']}"
    questions = page.locator(".listening-question")
    expect(questions).to_have_count(len(lesson["questions"]))
    assert not any("correct_answer" in q for q in data["lesson"]["questions"])
    media, recording = media_start(page, lesson, rate)
    try:
        page.wait_for_function(
            "a => a.ended && a.currentTime >= a.duration - 0.12", arg=media,
            polling=200, timeout=(recording["duration"] / rate + 18) * 1000,
        )
    except PlaywrightTimeout as error:
        state = media.evaluate("""a => ({time: a.currentTime, duration: a.duration, paused: a.paused,
                                  ended: a.ended, ready: a.readyState, error: a.error?.code})""")
        raise AssertionError(f"{aid} did not play through: {state}") from error
    for number, item in enumerate(lesson["questions"], 1):
        fill_question(questions.nth(number - 1), item, overrides.get(number, item["answer"]))
    score = len(lesson["questions"]) - len(routes) - len(unsupported)
    if lost_response:
        def lose(route):
            response = route.fetch()
            assert response.ok and response.json()["score"] == score
            route.abort()
        page.route(f"**{uri}/submit", lose, times=1)
    click(page, "提交并查看结果")
    expect(page.get_by_role("heading", name=f"本次结果：{score} / {len(lesson['questions'])}")).to_be_visible()
    assert page.get_by_role("alert").count() == 0
    formal = api.get(uri).raise_for_status().json()
    assert formal["score"] == score
    for number, reason in unsupported.items():
        expect(questions.nth(number - 1).get_by_text(
            re.compile("超过题目字数限制" if reason == "word_limit" else "当前证据无法区分原因"),
        )).to_be_visible()
        expect(questions.nth(number - 1).get_by_role("button", name="进入错题教学")).to_have_count(0)
        assert formal["results"][number - 1]["tutorial_unavailable_reason"] == reason
    states = {}
    for number, focus in routes.items():
        question_id = data["lesson"]["questions"][number - 1]["id"]
        tutorial, state = teach(page, api, uri, lesson, question_id, number, focus,
                                check_boundary=aid == "saturday-repair-market" and number == 1)
        states[tutorial] = state
    assert api.get(uri).raise_for_status().json() == formal
    print(f"{aid}: played {recording['duration']:.2f}s in full; formal {score}/{len(lesson['questions'])}; "
          f"{len(states)} tutorials with independent transfer.", flush=True)
    return {"uri": uri, "formal": formal, "tutorials": states, "audio": recording}


def verify(playwright, executable, evidence, rate):
    with scratch() as directory:
        profile = Path(directory) / "listening-l2-profile"
        profile.mkdir()
        port = local_port()
        with ExitStack() as observation:
            with open_desktop(playwright, executable, profile, port) as (page, api, process):
                _, stopped = observation.enter_context(watch_backend(process.pid, profile, port))
                open_listening(page)
                expect(page.locator(".listening-catalogue article")).to_have_count(6)
                filter_by = page.get_by_role("combobox", name="场景分类")
                filter_by.select_option("phone_booking")
                expect(page.locator(".listening-catalogue article")).to_have_count(2)
                filter_by.select_option("")
                decoded = verify_decoding(page)
                verify_legacy_draft(page, api)
                accepted = {}
                for material in MATERIALS:
                    lesson = CATALOGUE[material["id"]]
                    accepted[lesson["id"]] = submit_material(
                        page, api, lesson, rate=rate, lost_response=lesson["id"] == "cycle-service-booking",
                    )
                    if evidence and lesson["id"] == "urban-night-temperatures":
                        page.get_by_role("region", name="独立迁移", exact=True).screenshot(
                            path=evidence / "independent-transfer.png",
                        )
                    click(page, BACK)
                if evidence:
                    page.locator(".listening-catalogue").screenshot(path=evidence / "catalogue.png")
                draft_lesson = CATALOGUE["saturday-repair-market"]
                open_card(page, draft_lesson, "再练一次")
                practice = page.get_by_role("region", name="听力题目")
                practice.get_by_role("checkbox", name="The lamp", exact=True).check()
                practice.locator(".listening-question").nth(2).get_by_role("textbox").fill("blue ")
                expect(page.get_by_role("button", name="提交并查看结果")).to_be_disabled()
                draft_card = next(card for card in api.get("/api/v1/listening/lessons").raise_for_status().json()
                                  if card["id"] == draft_lesson["id"])
                assert draft_card["active_session_id"] and draft_card["completed_count"] == 1
            stopped()

        with ExitStack() as observation:
            with open_desktop(playwright, executable, profile, port) as (page, api, process):
                _, stopped = observation.enter_context(watch_backend(process.pid, profile, port))
                open_listening(page)
                expect(page.get_by_role("heading", name=draft_lesson["title"], exact=True)).to_be_visible()
                expect(page.get_by_role("checkbox", name="The lamp", exact=True)).to_be_checked()
                expect(page.get_by_role("checkbox", name="A photo of its plug", exact=True)).not_to_be_checked()
                expect(page.locator(".listening-question").nth(2).get_by_role("textbox")).to_have_value("blue ")
                click(page, BACK)
                for lesson_id, record in accepted.items():
                    formal = record["formal"]
                    history = page.get_by_role("region", name="学习历史", exact=True)
                    history.get_by_role("button", name=re.compile(
                        re.escape(formal["lesson"]["title"]) + rf".*本次成绩 {formal['score']}\/{len(formal['results'])}",
                    )).click()
                    expect(page.get_by_role("heading", name=formal["lesson"]["title"], exact=True)).to_be_visible()
                    expect(page.get_by_role("heading", name=f"本次结果：{formal['score']} / {len(formal['results'])}")).to_be_visible()
                    expect(page.get_by_role("region", name="独立迁移", exact=True).get_by_text(
                        "本题回答正确", exact=True,
                    )).to_be_visible()
                    assert api.get(record["uri"]).raise_for_status().json() == formal
                    for uri, state in record["tutorials"].items():
                        assert api.get(uri).raise_for_status().json() == state
                    assert formal["lesson"]["id"] == lesson_id
                    click(page, BACK)
                open_card(page, draft_lesson, "继续练习")
                expect(page.get_by_role("checkbox", name="The lamp", exact=True)).to_be_checked()
                active = api.get(f"{SESSIONS}/{draft_card['active_session_id']}").raise_for_status().json()
                assert active["status"] == "active" and active["answers"] == {}
            stopped()

    transfer_ids = [state["transfer"]["id"] for record in accepted.values() for state in record["tutorials"].values()]
    assert len(set(transfer_ids)) == len(transfer_ids) == 6
    if evidence:
        (evidence / "acceptance.json").write_text(json.dumps({
            "recordings": decoded, "materials": accepted, "transfers": transfer_ids,
            "restored_unsubmitted_draft": draft_card["active_session_id"], "legacy_draft_migrated": True,
            "desktop_backend_stopped_after_each_run": True,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Windows Electron restart restored five formal results, six tutorials, and the unfinished versioned draft.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--electron", type=Path, required=True)
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--playback-rate", type=float, default=1, help="Main recordings only, 1–4")
    args = parser.parse_args()
    if not 1 <= args.playback_rate <= 4:
        parser.error("--playback-rate must be between 1 and 4")
    if args.evidence:
        args.evidence.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        verify(playwright, args.electron.resolve(strict=True), args.evidence, args.playback_rate)


if __name__ == "__main__":
    main()
