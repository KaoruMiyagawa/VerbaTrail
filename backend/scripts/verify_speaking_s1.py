"""Record original speech through isolated Windows Electron and run the real local model."""

import argparse
from contextlib import ExitStack
from hashlib import sha256
import io
import json
import math
from pathlib import Path
import re
import subprocess
from unittest.mock import patch
import wave

from playwright.sync_api import expect, sync_playwright

from scripts.generate_listening_tutorial_audio import CONFIG_SHA256, VOICE_SHA256
from scripts.verify_writing_d4_desktop import open_desktop, watch_backend
from scripts.writing_d4_harness import local_port, scratch


INITIAL = ("I like making tea in the evening.", "I am agree that it helps me relax.")
REHEARSAL = (
    "I enjoy making tea because the routine helps me slow down.",
    "For example, last week I made mint tea after work and sat quietly on the balcony.",
)
TRANSFER = (
    "I would suggest a seed swap because it gives neighbours a reason to meet.",
    "For example, last spring we shared tomato seeds by the library and planted them later.",
)
METADATA_FIELDS = {
    "learner_id", "recording_id", "prompt_id", "prompt_version", "duration_seconds", "recorded_at", "self_check",
}
PRACTICES = "/api/v1/speaking/practices"


def fixtures(model, root, examples=None):
    from piper import PiperVoice

    config = model.with_suffix(".onnx.json")
    assert sha256(model.read_bytes()).hexdigest() == VOICE_SHA256
    assert sha256(config.read_bytes()).hexdigest() == CONFIG_SHA256
    voice = PiperVoice.load(model, config_path=config)
    rendered = []
    for label, lines, gap in examples or (("formal", INITIAL, 1.4), ("rehearsal", REHEARSAL, 0.3), ("transfer", TRANSFER, 0.3)):
        raw, ready = root / f"{label}-raw.wav", root / f"{label}.wav"
        with wave.open(str(raw), "wb") as recording:
            rate = 22050
            recording.setparams((1, 2, rate, 0, "NONE", "not compressed"))
            recording.writeframesraw(bytes(int(.8 * rate) * 2))
            for line in lines:
                output = io.BytesIO()
                with wave.open(output, "wb") as turn:
                    voice.synthesize_wav(line, turn)
                output.seek(0)
                with wave.open(output, "rb") as turn:
                    assert (turn.getnchannels(), turn.getsampwidth(), turn.getframerate()) == (1, 2, rate)
                    recording.writeframesraw(turn.readframes(turn.getnframes()))
                recording.writeframesraw(bytes(int(gap * rate) * 2))
            seconds = math.ceil(recording.getnframes() / rate)
        subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(raw), "-ar", "48000", str(ready)], check=True)
        rendered.append((ready, seconds))
    return rendered


def open_speaking(page):
    heading = page.get_by_role("heading", name="Speaking · 口语", exact=True)
    entry = page.get_by_role("link", name=re.compile("进入口语"))
    expect(heading.or_(entry).first).to_be_visible(timeout=15_000)
    if not heading.is_visible():
        entry.click()
    expect(heading).to_be_visible()


def start_question(page, title, label="练习此题"):
    page.get_by_role("article", name=title, exact=True).get_by_role("button", name=label, exact=True).click()


def capture(scope, label, seconds):
    scope.get_by_role("button", name=label, exact=True).click()
    expect(scope.get_by_text(f"正在录音 · {seconds} 秒", exact=True)).to_be_visible(timeout=(seconds + 10) * 1000)
    scope.get_by_role("button", name="停止录音", exact=True).click()


def playback(page, label):
    audio = page.get_by_label(label, exact=True)
    audio.scroll_into_view_if_needed()
    media = audio.element_handle()
    page.wait_for_function("a => a.readyState >= 1 && a.currentSrc.startsWith('blob:')", arg=media)
    audio.click(position={"x": 20, "y": audio.bounding_box()["height"] / 2})
    position = page.wait_for_function(
        "a => !a.paused && !a.muted && a.volume > 0 && a.currentTime > .35 && a.currentTime", arg=media,
        polling=100,
    ).json_value()
    audio.evaluate("a => a.pause()")
    return position


def saved(page, *, blobs=False):
    return page.evaluate("""async withBlobs => {
        const db = await new Promise((resolve, reject) => {
            const request = indexedDB.open('verbatrail-speaking-v1');
            request.onsuccess = () => resolve(request.result);
            request.onerror = () => reject(request.error);
        });
        try {
            const get = stores => Promise.all(stores.map(store => new Promise((resolve, reject) => {
                const request = db.transaction(store).objectStore(store).getAll();
                request.onsuccess = () => resolve(request.result);
                request.onerror = () => reject(request.error);
            })));
            const [recordings, tutorials] = await get(['recordings', 'tutorials']);
            const hash = async blob => {
                const bytes = await crypto.subtle.digest('SHA-256', await blob.arrayBuffer());
                return [...new Uint8Array(bytes)].map(value => value.toString(16).padStart(2, '0')).join('');
            };
            if (withBlobs) for (const item of recordings) item.digest = await hash(item.blob);
            if (withBlobs) for (const item of tutorials) {
                for (const take of [item.rehearsal, item.transfer?.take]) if (take) take.digest = await hash(take.blob);
            }
            return {recordings, tutorials};
        } finally { db.close(); }
    }""", blobs)


def transcribe(scope, snippet):
    scope.get_by_role("button", name="本机转写", exact=True).click()
    summary = scope.get_by_text(re.compile("模型原始转写"))
    alert = scope.get_by_role("alert")
    expect(summary.or_(alert).first).to_be_visible(timeout=90_000)
    assert summary.is_visible(), alert.inner_text()
    expect(scope.get_by_text(re.compile(snippet, re.I)).first).to_be_visible()


def choose_probe(page, reason):
    probe = page.get_by_role("region", name="区分性追问")
    probe.get_by_label("选择要核对的表达技能").select_option("detail")
    probe.get_by_role("radio", name=re.compile(reason)).check()
    probe.get_by_role("button", name="保存追问回答").click()


def speech_window(playwright, executable, profile, port, audio=None):
    options = () if audio is None else (
        "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
        f"--use-file-for-fake-audio-capture={audio[0]}%noloop",
    )
    return open_desktop(playwright, executable, profile, port, electron_args=options)


def verify(playwright, executable, piper_voice, model_dir, evidence):
    with scratch() as directory:
        root = Path(directory)
        profile = root / "speaking-s1"
        profile.mkdir()
        initial, rehearsal, transfer = fixtures(piper_voice, root)
        port = local_port()
        posts = []

        def inspect_requests(page):
            page.on("request", lambda request: posts.append((request.url, request.post_data_json))
                    if request.method == "POST" else None)

        with patch.dict("os.environ", {"VERBATRAIL_SPEAKING_MODEL_DIR": str(model_dir)}):
            with ExitStack() as observation:
                with speech_window(playwright, executable, profile, port, initial) as (page, api, process):
                    _, stopped = observation.enter_context(watch_backend(process.pid, profile, port))
                    inspect_requests(page)
                    open_speaking(page)
                    page.get_by_label("主题", exact=True).select_option("hobbies")
                    expect(page.get_by_role("heading", name=re.compile("What hobby"))).to_be_visible()
                    page.get_by_label("主题", exact=True).select_option("life")
                    start_question(page, "What part of your daily routine do you enjoy most, and why?")
                    initial_card = page.get_by_role("region", name="单题自由练习")
                    capture(initial_card, "开始录音", initial[1])
                    formal = page.get_by_role("region", name="正式回答", exact=True)
                    assert playback(page, "正式回答录音") > .35
                    transcribe(formal, "tea")
                    original = saved(page)["tutorials"][0]["initial"]["original"]
                    assert original["engine"] == "faster-whisper-s1-v1" and original["pauses"]
                    assert any(segment["end"] > segment["start"] for segment in original["segments"])
                    formal.get_by_role("button", name=re.compile("回听")).first.click()
                    player = page.get_by_label("正式回答录音", exact=True)
                    page.wait_for_function("a => !a.paused && a.currentTime > .5", arg=player.element_handle(), polling=100)
                    player.evaluate("a => a.pause()")
                    formal.get_by_role("textbox").first.fill(INITIAL[0] + (" " + INITIAL[1] if len(original["segments"]) == 1 else ""))
                    if len(original["segments"]) > 1:
                        formal.get_by_role("textbox").nth(1).fill(INITIAL[1])
                        for index in range(2, len(original["segments"])):
                            formal.get_by_role("textbox").nth(index).fill("")
                    formal.get_by_role("button", name="确认正式回答并查看诊断").click()
                    diagnosis = page.get_by_role("region", name="证据诊断")
                    expect(diagnosis.locator("article")).to_have_count(5)
                    expect(diagnosis.get_by_role("button", name=re.compile("回听停顿"))).to_be_visible()
                    expect(diagnosis.get_by_text(re.compile("I am agree"))).to_be_visible()
                    choose_probe(page, "这段文字与录音不符")
                    expect(page.get_by_text(re.compile("这次追问指向识别偏差"))).to_be_visible()
                    expect(page.get_by_text(re.compile("专项训练 ·"))).to_have_count(0)
                    formal.get_by_role("button", name="重新核对转写").click()
                    formal.get_by_role("button", name="确认正式回答并查看诊断").click()
                    choose_probe(page, "回听后，我想练习")
                    page.get_by_role("textbox", name="训练要点").fill("A reason and one real example from after work.")
                    page.get_by_role("button", name="保存训练要点").click()
                    expect(page.get_by_role("button", name="开始重新口述")).to_be_visible()
                    page.get_by_role("button", name="完成练习", exact=True).click()
                    expect(page.get_by_role("button", name="练习已记录")).to_be_visible()
                    baseline = saved(page, blobs=True)
                    assert baseline["tutorials"][0]["initial"]["original"] == original
                    assert len(baseline["tutorials"][0]["earlierReviews"]) == 1
                    assert len(api.get(PRACTICES).raise_for_status().json()) == 1
                stopped()
            print("Original speech captured, replayed, transcribed, corrected and saved with a targeted probe.", flush=True)

            with ExitStack() as observation:
                with speech_window(playwright, executable, profile, port, rehearsal) as (page, api, process):
                    _, stopped = observation.enter_context(watch_backend(process.pid, profile, port))
                    inspect_requests(page)
                    open_speaking(page)
                    stage = page.get_by_role("region", name=re.compile("专项训练"))
                    expect(stage.get_by_text("A reason and one real example from after work.")).to_be_visible()
                    capture(stage, "开始重新口述", rehearsal[1])
                    panel = page.get_by_role("region", name="训练重述", exact=True)
                    assert playback(page, "训练重述录音") > .35
                    transcribe(panel, "mint|balcony")
                    panel.get_by_role("button", name="保存训练重述").click()
                    stage.get_by_role("button", name="领取独立迁移题").click()
                    expect(page.get_by_role("region", name="独立口语迁移").get_by_text(re.compile("community event"))).to_be_visible()
                stopped()
            print("Windows restart restored the plan and the separate rehearsal was recorded and transcribed.", flush=True)

            with ExitStack() as observation:
                with speech_window(playwright, executable, profile, port, transfer) as (page, api, process):
                    _, stopped = observation.enter_context(watch_backend(process.pid, profile, port))
                    inspect_requests(page)
                    open_speaking(page)
                    stage = page.get_by_role("region", name="独立口语迁移")
                    capture(stage, "开始独立迁移录音", transfer[1])
                    panel = page.get_by_role("region", name="独立迁移", exact=True)
                    assert playback(page, "独立迁移录音") > .35
                    transcribe(panel, "seed|tomato")
                    panel.get_by_role("button", name="提交独立迁移并比较").click()
                    compare = stage.get_by_role("region", name="迁移证据比较")
                    expect(compare.get_by_role("heading", name="原始正式回答")).to_be_visible()
                    expect(compare.get_by_role("heading", name="训练重述")).to_be_visible()
                    expect(compare.get_by_role("heading", name="独立迁移回答")).to_be_visible()
                    expect(compare.get_by_text("待核对", exact=True)).to_have_count(1)
                    expect(compare.get_by_text("已观察到线索", exact=True)).to_have_count(2)
                    expect(compare.get_by_text(re.compile("长期掌握需要"))).to_be_visible()
                    final = saved(page, blobs=True)
                    tutorial = final["tutorials"][0]
                    assert final["recordings"][0]["digest"] == baseline["recordings"][0]["digest"]
                    assert tutorial["initial"] == baseline["tutorials"][0]["initial"]
                    assert len({final["recordings"][0]["digest"], tutorial["rehearsal"]["digest"],
                                tutorial["transfer"]["take"]["digest"]}) == 3
                    assert len(api.get(PRACTICES).raise_for_status().json()) == 1
                    if evidence:
                        compare.screenshot(path=evidence / "transfer-comparison.png")
                stopped()
            print("Independent transfer used a new topic and a third real recording, with an evidence comparison.", flush=True)

        with patch.dict("os.environ", {"VERBATRAIL_SPEAKING_MODEL_DIR": str(root / "missing-model")}):
            with ExitStack() as observation:
                with speech_window(playwright, executable, profile, port, initial) as (page, api, process):
                    _, stopped = observation.enter_context(watch_backend(process.pid, profile, port))
                    inspect_requests(page)
                    open_speaking(page)
                    expect(page.get_by_role("region", name="迁移证据比较")).to_be_visible()
                    assert saved(page, blobs=True) == final
                    assert playback(page, "独立迁移录音") > .35
                    page.get_by_role("button", name="← 返回口语题库").click()
                    start_question(page, "What part of your daily routine do you enjoy most, and why?")
                    initial_card = page.get_by_role("region", name="单题自由练习")
                    capture(initial_card, "开始录音", initial[1])
                    formal = page.get_by_role("region", name="正式回答", exact=True)
                    expect(formal.get_by_text(re.compile("尚未配置完整的本机 Whisper 模型"))).to_be_visible()
                    expect(formal.get_by_role("button", name="本机转写")).to_have_count(0)
                    formal.get_by_role("textbox", name="手动逐字稿").fill(" ".join(INITIAL))
                    formal.get_by_role("button", name="确认正式回答并查看诊断").click()
                    expect(formal.get_by_role("heading", name="已保存的手动逐字稿")).to_be_visible()
                    expect(page.get_by_text(re.compile("当前没有可用于核验停顿的音频分析结果"))).to_be_visible()
                stopped()
        assert len(posts) == 1 and posts[0][0].endswith(PRACTICES) and set(posts[0][1]) == METADATA_FIELDS
        if evidence:
            # Export only the original test data, with Blob placeholders and their checksums.
            (evidence / "acceptance.json").write_text(json.dumps({
                "model": model_dir.name, "recordings": final, "http_post_fields": sorted(posts[0][1]),
                "audio_uploaded": False, "restored_after_restart": True, "unconfigured_model_checked": True,
            }, ensure_ascii=False, indent=2), encoding="utf-8")
        print("Restart recovered both transcripts and all three audio files. Only metadata was posted over HTTP.", flush=True)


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
