"""Verify all Speaking modes, local teaching, and restart recovery in Windows Electron."""

import argparse
from base64 import b64encode
from contextlib import ExitStack
import json
from pathlib import Path
import re
import shutil
import time
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from scripts.verify_speaking_s1 import (
    METADATA_FIELDS, PRACTICES, capture, choose_probe, fixtures, open_speaking,
    playback, saved, speech_window, start_question, transcribe,
)
from scripts.verify_writing_d4_desktop import watch_backend
from scripts.writing_d4_harness import local_port, scratch


SAMPLES = (
    ("one", ("I usually walk to the bakery.", "It is close to my home and I can get fresh bread.")),
    ("one-rehearsal", ("I walk to the bakery because it gives me a break.", "For example, last Saturday I bought bread and sat beside the river.")),
    ("one-transfer", ("I would suggest a seed swap because it gives neighbours a reason to meet.",
                      "For example, last spring we shared tomato seeds by the library.")),
    ("two", ("I learned a skill from a friend at home. She showed me how to fold a paper boat.",
             "First I tried to copy each fold. Later I made a boat alone because that helped me remember.")),
    ("two-rehearsal", ("I learned the skill of folding paper from my friend at home.", "First I tried a small piece of paper. Finally I repeated the last fold to remember it.")),
    ("two-transfer", ("I saw a notice near the library. It said the entrance had moved.", "Then I followed the arrows. Finally it was easier to find the door because the notice showed a map.")),
    ("three", ("I think demonstrations help people use tools, whereas written instructions give exact measurements.",
               "If a skill is risky, a live demonstration helps because the teacher can stop an unsafe action.")),
    ("three-rehearsal", ("I think demonstrations work best for actions that are hard to describe.",
                         "By contrast, a written diagram helps with exact measurements. For example, a carpenter can check the length later.")),
    ("three-transfer", ("I think a free repair stall is useful for simple faults, whereas a paid shop can handle complex repairs.",
                        "If the object has an electrical fault, a specialist is safer because they have better equipment.")),
)
ONE = "Which small errand do you like to do on foot, and why?"
TWO = "Describe something you learned by watching another person."
THREE = "How do demonstration and written instructions suit different kinds of skills?"
MOCK_CARD = "Describe a small change that made a normal day easier for you."
OLD = "What part of your daily routine do you enjoy most, and why?"
BACK = "← 返回口语题库"


def runs(page):
    return page.evaluate("""() => new Promise((resolve, reject) => {
        const request = indexedDB.open('verbatrail-speaking-v1');
        request.onerror = () => reject(request.error);
        request.onsuccess = () => {
            const db = request.result;
            const records = db.transaction('practice-runs').objectStore('practice-runs').getAll();
            records.onerror = () => { db.close(); reject(records.error); };
            records.onsuccess = () => { db.close(); resolve(records.result); };
        };
    })""")


def active_run(page, mode):
    current = [run for run in runs(page) if run["mode"] == mode]
    return max(current, key=lambda run: run["updatedAt"])


def choose(page, mode, title, action):
    page.get_by_label("练习模式", exact=True).select_option(mode)
    start_question(page, title, action)
    return page.locator("[aria-labelledby=speaking-run-title]")


def seed_legacy(page, audio):
    page.evaluate("""({ bytes, question }) => new Promise((resolve, reject) => {
        const request = indexedDB.open('verbatrail-speaking-v1', 2);
        request.onupgradeneeded = () => {
            request.result.createObjectStore('recordings', { keyPath: 'metadata.recording_id' });
            request.result.createObjectStore('tutorials', { keyPath: ['recordingId', 'version'] })
                .createIndex('transferExposure', ['learnerId', 'transfer.prompt.id'], { unique: true });
        };
        request.onerror = () => reject(request.error);
        request.onsuccess = () => {
            const db = request.result;
            const tx = db.transaction(['recordings', 'tutorials'], 'readwrite');
        const blob = new Blob([Uint8Array.from(atob(bytes), letter => letter.charCodeAt(0))], { type: 'audio/wav' });
            tx.objectStore('recordings').add({blob, pending: false, metadata: {
                learner_id: 'default_learner', recording_id: 'legacy-s1-recording', prompt_id: 'daily-routine',
                prompt_version: 'speaking-part1-v1', duration_seconds: 5,
                recorded_at: '2026-11-27T02:00:00Z', self_check: [],
            }});
            tx.objectStore('tutorials').add({ version: 'speaking-tutor-s1-v1', revision: 1,
                recordingId: 'legacy-s1-recording', learnerId: 'default_learner', promptVersion: 'speaking-part1-v1',
                prompt: { id: 'daily-routine', text: question, kind: 'enjoy' },
                initial: { review: { text: 'I enjoy walking in the morning.', source: 'manual',
                    reviewedAt: '2026-11-27T02:01:00Z', partial: false } },
            });
            tx.oncomplete = () => { db.close(); resolve(); };
            tx.onabort = () => { db.close(); reject(tx.error); };
        };
    })""", {"bytes": b64encode(audio.read_bytes()).decode("ascii"), "question": OLD})


def teach(page, scope, change_input, part, snippets, cue_or_discussion):
    formal = page.get_by_role("region", name="正式回答", exact=True)
    if part == 3:
        scope.get_by_role("button", name="打开本题教学", exact=True).click()
    assert playback(page, "正式回答录音") > .35
    transcribe(formal, snippets[0])
    first = formal.get_by_role("textbox").first
    first.fill(first.input_value().rstrip(".") + "!")
    formal.get_by_role("button", name="确认正式回答并查看诊断").click()
    diagnosis = page.get_by_role("region", name="证据诊断")
    expect(diagnosis.locator("article")).to_have_count(5)
    expect(diagnosis.get_by_text(re.compile(cue_or_discussion)).first).to_be_visible()
    choose_probe(page, "回听后，我想练习")
    page.get_by_role("textbox", name="训练要点").fill("Add specific evidence and explain how it supports the idea.")
    page.get_by_role("button", name="保存训练要点").click()
    training = page.get_by_role("region", name=re.compile("专项训练"))
    capture(training, "开始重新口述", change_input(f"{part}-rehearsal"))
    rehearsal = page.get_by_role("region", name="训练重述", exact=True)
    assert playback(page, "训练重述录音") > .35
    transcribe(rehearsal, snippets[1])
    rehearsal.get_by_role("button", name="保存训练重述").click()
    training.get_by_role("button", name="领取独立迁移题").click()
    transfer = page.get_by_role("region", name="独立口语迁移")
    if part == 2:
        expect(transfer.get_by_text("主题卡提示要点")).to_be_visible()
        virtual_preparation(page, transfer)
    capture(transfer, "开始独立迁移录音", change_input(f"{part}-transfer"))
    panel = page.get_by_role("region", name="独立迁移", exact=True)
    assert playback(page, "独立迁移录音") > .35
    transcribe(panel, snippets[2])
    panel.get_by_role("button", name="提交独立迁移并比较").click()
    compare = transfer.get_by_role("region", name="迁移证据比较")
    expect(compare.get_by_role("heading", name="独立迁移回答")).to_be_visible()
    expect(compare.get_by_text(re.compile("长期掌握需要"))).to_be_visible()
    assert scope.get_by_role("button", name="打开本题教学").is_visible()
    print(f"Part {part}: captured and transcribed original, rehearsal and independent transfer.", flush=True)


def virtual_preparation(page, scope):
    scope.get_by_role("button", name="开始 60 秒准备", exact=True).click()
    expect(scope.get_by_role("timer", name="准备剩余时间")).to_be_visible()
    page.clock.fast_forward(61_000)
    expect(scope.get_by_text("准备结束，可以开始录音。", exact=True)).to_be_visible()


def verify(playwright, executable, piper_voice, model_dir, evidence):
    with scratch() as directory:
        root = Path(directory)
        profile = root / "speaking-s2"
        profile.mkdir()
        filenames = {1: "one", 2: "two", 3: "three"}
        clips = dict(zip((key for key, _ in SAMPLES),
                         fixtures(piper_voice, root, [(key, lines, .4) for key, lines in SAMPLES]), strict=True))
        mic = root / "microphone.wav"
        posts = []

        def change_input(stage):
            if isinstance(stage, str) and stage[0].isdigit():
                stage = filenames[int(stage[0])] + stage[1:]
            audio, seconds = clips[stage]
            staging = mic.with_suffix(".next")
            shutil.copyfile(audio, staging)
            for retry in range(10):
                try:
                    staging.replace(mic)
                    return seconds
                except PermissionError:
                    if retry == 9:
                        raise
                    time.sleep(.15)

        def inspect_requests(page):
            page.on("request", lambda request: posts.append((request.method, request.url, request.post_data_json))
                    if request.method in ("POST", "PUT", "PATCH") else None)

        port = local_port()
        change_input("one")
        with patch.dict("os.environ", {"VERBATRAIL_SPEAKING_MODEL_DIR": str(model_dir)}):
            with ExitStack() as observation:
                with speech_window(playwright, executable, profile, port, (mic, 0)) as (page, api, process):
                    _, stopped = observation.enter_context(watch_backend(process.pid, profile, port))
                    inspect_requests(page)
                    seed_legacy(page, clips["one"][0])
                    open_speaking(page)
                    expect(page.locator(".speaking-catalogue article")).to_have_count(15)
                    page.get_by_label("Part", exact=True).select_option("all")
                    expect(page.locator(".speaking-catalogue article")).to_have_count(39)
                    page.get_by_label("主题", exact=True).select_option("technology")
                    expect(page.locator(".speaking-catalogue article")).to_have_count(6)
                    page.get_by_label("主题", exact=True).select_option("all")
                    page.get_by_label("练习进度", exact=True).select_option("recorded")
                    expect(page.locator(".speaking-catalogue article")).to_have_count(1)
                    page.get_by_label("练习进度", exact=True).select_option("all")
                    history = page.get_by_role("region", name="录音版本")
                    history.get_by_role("button", name="打开口语教学记录").click()
                    expect(page.get_by_text("I enjoy walking in the morning.", exact=True).first).to_be_visible()
                    assert playback(page, "正式回答录音") > .35
                    page.get_by_role("button", name="收起口语教学").click()
                    scope = choose(page, "free", ONE, "练习此题")
                    capture(scope, "开始录音", change_input("one"))
                    teach(page, scope, change_input, 1, ("bakery|bread", "bakery|river", "seed|tomato"), "理由和具体例子")
                    history.get_by_role("button", name="完成练习", exact=True).click()
                    expect(history.get_by_role("button", name="练习已记录")).to_be_visible()
                    scope.get_by_role("button", name="完成本轮练习").click()
                    expect(scope.get_by_text("本轮已完成 · 1 题")).to_be_visible()
                    scope.get_by_role("button", name=BACK).click()
                    scope = choose(page, "part2", TWO, "开始计时主题卡")
                    expect(scope.locator(".speaking-cue-card li")).to_have_count(4)
                    expect(scope.get_by_role("button", name="开始录音", exact=True)).to_be_disabled()
                    scope.get_by_role("button", name="开始 60 秒准备").click()
                    expect(scope.get_by_role("timer")).to_be_visible()
                    prep = active_run(page, "part2")["steps"][0]["prepEndsAt"]
                    assert 54_000 <= prep - page.evaluate("Date.now()") <= 60_000
                stopped()
            print("Legacy profile and Part 1 verified. Closed Electron during the real 60-second preparation.", flush=True)

            change_input("two")
            with ExitStack() as observation:
                with speech_window(playwright, executable, profile, port, (mic, 0)) as (page, api, process):
                    _, stopped = observation.enter_context(watch_backend(process.pid, profile, port))
                    inspect_requests(page)
                    open_speaking(page)
                    scope = page.get_by_role("region", name="Part 2 计时主题卡")
                    expect(scope.get_by_role("timer")).to_be_visible()
                    assert active_run(page, "part2")["steps"][0]["prepEndsAt"] == prep
                    expect(scope.get_by_role("button", name="开始录音", exact=True)).to_be_disabled()
                    expect(scope.get_by_text("准备结束，可以开始录音。", exact=True)).to_be_visible(timeout=65_000)
                    expect(scope.get_by_text("回答上限 2:00", exact=True)).to_be_visible()
                    scope.get_by_role("button", name="开始录音", exact=True).click()
                    expect(scope.get_by_text("正在录音 · 1 秒", exact=True)).to_be_visible()
                    expect(scope.get_by_label("回听本题录音", exact=True)).to_be_visible(timeout=130_000)
                    long_turn, = [item for item in saved(page)["recordings"]
                                  if item["metadata"]["prompt_id"] == "p2-learning-by-watching"]
                    assert long_turn["metadata"]["duration_seconds"] == 120
                    page.clock.install()
                    teach(page, scope, change_input, 2, ("skill|paper", "paper|friend", "notice|library"), "提示点的相关词组")
                    part2 = next(tutor for tutor in saved(page)["tutorials"] if tutor["prompt"]["id"] == "p2-learning-by-watching")
                    assert 117 <= part2["initial"]["original"]["duration"] <= 122
                    scope.get_by_role("button", name="完成本轮练习").click()
                    scope.get_by_role("button", name=BACK).click()
                    scope = choose(page, "part3", THREE, "从此题开始深度讨论")
                    expect(scope.get_by_text(re.compile("第 1 / 3 题 · Part 3"))).to_be_visible()
                    capture(scope, "开始录音", change_input("three"))
                    teach(page, scope, change_input, 3, ("demonstrations|instructions", "measurement|carpenter", "repair|electrical"), "对比或取舍")
                    scope.get_by_role("button", name="下一题").click()
                    expect(scope.get_by_text(re.compile("第 2 / 3 题 · Part 3"))).to_be_visible()
                    scope.get_by_role("button", name=BACK).click()
                    scope = choose(page, "part1", ONE, "从此题开始连续问答")
                    expect(scope.get_by_text(re.compile("第 1 / 3 题 · Part 1"))).to_be_visible()
                    capture(scope, "开始录音", change_input("one"))
                    scope.get_by_role("button", name="下一题").click()
                    expect(scope.get_by_text(re.compile("第 2 / 3 题 · Part 1"))).to_be_visible()
                    scope.get_by_role("button", name=BACK).click()
                    scope = choose(page, "mock", MOCK_CARD, "开始此主题模拟")
                    expect(scope.get_by_text("VerbaTrail 原创训练 · Part 1–3")).to_be_visible()
                    mock = active_run(page, "mock")
                    assert [step["prompt"]["part"] for step in mock["steps"]] == [1, 1, 1, 2, 3, 3, 3]
                    for _ in range(2):
                        capture(scope, "开始录音", 2)
                        scope.get_by_role("button", name="下一题").click()
                    expect(scope.get_by_text(re.compile("第 3 / 7 题 · Part 1"))).to_be_visible()
                    before_restart = active_run(page, "mock")
                    assert sum("recordingId" in step for step in before_restart["steps"]) == 2
                stopped()
            print("Real Part 2 preparation and 120-second cutoff verified. Closed Electron after two mock answers.", flush=True)

            change_input("one")
            with ExitStack() as observation:
                with speech_window(playwright, executable, profile, port, (mic, 0)) as (page, api, process):
                    _, stopped = observation.enter_context(watch_backend(process.pid, profile, port))
                    inspect_requests(page)
                    open_speaking(page)
                    scope = page.get_by_role("region", name="Part 1–3 原创模拟")
                    expect(scope.get_by_text(re.compile("第 3 / 7 题 · Part 1"))).to_be_visible()
                    assert active_run(page, "mock") == before_restart
                    page.clock.install()
                    for step in before_restart["steps"][2:]:
                        part = step["prompt"]["part"]
                        if part == 2:
                            virtual_preparation(page, scope)
                        change_input(filenames[part])
                        capture(scope, "开始录音", 2)
                        title = "完成本轮练习" if step == before_restart["steps"][-1] else "下一题"
                        scope.get_by_role("button", name=title).click()
                    expect(scope.get_by_text("本轮已完成 · 7 题")).to_be_visible()
                    expect(scope.locator("audio")).to_have_count(7)
                    mock = active_run(page, "mock")
                    assert mock["completedAt"] and len({step["recordingId"] for step in mock["steps"]}) == 7
                    assert mock["steps"][:2] == before_restart["steps"][:2]
                    assert playback(page, "回听 · " + OLD) > .35
                    state = saved(page, blobs=True)
                    tutors = [tutor for tutor in state["tutorials"] if tutor["recordingId"] != "legacy-s1-recording"]
                    assert {tutor["prompt"]["part"] for tutor in tutors} == {1, 2, 3}
                    for tutor in tutors:
                        assert tutor["transfer"]["take"]["transcript"]["review"]
                        assert tutor["transfer"]["prompt"]["id"] != tutor["prompt"]["id"]
                        assert tutor["prompt"]["id"] in {item["metadata"]["prompt_id"] for item in state["recordings"]
                                                         if item["metadata"]["recording_id"] == tutor["recordingId"]}
                        original = tutor["initial"]["original"]
                        assert original["engine"] == "faster-whisper-s1-v1" and original["segments"]
                    assert all(row["evaluation_status"] == "not_assessed" for row in api.get(PRACTICES).raise_for_status().json())
                    if evidence:
                        page.screenshot(path=evidence / "mock-complete.png")
                stopped()

        assert len(posts) == 1 and posts[0][0] == "POST" and posts[0][1].endswith(PRACTICES) and set(posts[0][2]) == METADATA_FIELDS
        if evidence:
            (evidence / "acceptance.json").write_text(json.dumps({
                "catalogue_count": 39, "parts_transcribed_and_taught": [1, 2, 3],
                "elapsed_real_preparation_seconds": 60, "long_turn_recording_seconds": 120,
                "legacy_s1_recovered": True, "mock_restarted_after_answer": 2, "mock_completed": mock,
                "teaching": tutors, "http_post_fields": sorted(posts[0][2]),
            }, ensure_ascii=False, indent=2), encoding="utf-8")
        print("Seven-question mock resumed, completed and replayed. Only formal metadata posted over HTTP.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--electron", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--piper-voice", type=Path, required=True)
    parser.add_argument("--evidence", type=Path)
    args = parser.parse_args()
    if args.evidence:
        args.evidence.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        verify(playwright, args.electron.resolve(strict=True), args.piper_voice.resolve(strict=True),
               args.model.resolve(strict=True), args.evidence)


if __name__ == "__main__":
    main()
