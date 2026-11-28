"""Verify the isolated Electron review workflow with a test-only clock."""
import argparse
from contextlib import ExitStack, closing, contextmanager
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from scripts.verify_writing_d4_desktop import FRONTEND, open_desktop, watch_backend
from scripts.writing_d4_harness import local_port, scratch
from tests.test_cross_skill_review import SPEAKING, by_skill, call, seed_origins

CLOCK_HOOK = """
from datetime import datetime
import os
from pathlib import Path
from fastapi import Depends
from app.api.v1.dependencies import get_db, get_learning_service
from app.application.learning_service import LearningAppService
from app.config import get_settings
from app.main import app

def injected_service(db=Depends(get_db), settings=Depends(get_settings)):
    clock_file = Path(os.environ["VERBATRAIL_R1_TEST_CLOCK"])
    return LearningAppService(db, settings=settings,
                              clock=lambda: datetime.fromisoformat(clock_file.read_text(encoding="ascii")))

app.dependency_overrides[get_learning_service] = injected_service
"""
SKILLS = {"reading": "阅读", "listening": "听力", "writing": "写作", "speaking": "口语"}
CHECKED_TEXT = "The caller confirms the new arrangement."


def open_review(page):
    page.get_by_role("button", name="复习", exact=True).click()
    expect(page.get_by_role("heading", name="今日待复习")).to_be_visible()


def local_source(page, api):
    prompt = api.get("/api/v1/speaking/catalogue").raise_for_status().json()[0]
    page.evaluate("""async ({ signal, prompt }) => {
      const db = await new Promise((resolve, reject) => {
        const open = indexedDB.open('verbatrail-speaking-v1', 3);
        open.onupgradeneeded = () => {
          open.result.createObjectStore('recordings', { keyPath: 'metadata.recording_id' });
          open.result.createObjectStore('tutorials', { keyPath: ['recordingId', 'version'] })
            .createIndex('transferExposure', ['learnerId', 'transfer.prompt.id'], { unique: true });
          open.result.createObjectStore('practice-runs', { keyPath: 'id' }).createIndex('learner', 'learnerId');
        };
        open.onsuccess = () => resolve(open.result);
        open.onerror = () => reject(open.error);
      });
      try {
        await new Promise((resolve, reject) => {
          const tx = db.transaction(['recordings', 'tutorials'], 'readwrite');
          const recordedAt = '2026-11-21T12:00:00Z';
          const blob = new Blob([new Uint8Array([12, 42, 50])], { type: 'audio/webm' });
          const take = { id: signal.transfer_id, blob, seconds: 8, recordedAt,
            transcript: { review: { text: 'I prefer walking. For example, last week I walked for ten minutes.',
              reviewedAt: recordedAt, partial: false, source: 'manual' } } };
          tx.objectStore('recordings').add({
            metadata: { learner_id: 'default_learner', recording_id: signal.recording_id,
              prompt_id: prompt.id, prompt_version: prompt.version, duration_seconds: 12.4,
              recorded_at: recordedAt, self_check: [] }, blob, pending: false,
          });
          tx.objectStore('tutorials').add({
            learnerId: 'default_learner', recordingId: signal.recording_id, promptVersion: prompt.version, prompt,
            version: 'speaking-tutor-s1-v1', revision: 1, probe: { skill: 'detail', answer: 'expression' },
            initial: take.transcript, plan: 'detail',
            rehearsal: { ...take, id: 'r1-rehearsal' },
            transfer: { prompt: { ...prompt, id: signal.transfer_prompt_id }, take },
          });
          tx.onabort = () => reject(tx.error);
          tx.oncomplete = resolve;
        });
      } finally { db.close(); }
    }""", {"signal": SPEAKING, "prompt": prompt})


def pinned_task(profile, identifier):
    with closing(sqlite3.connect(profile / "desktop.sqlite3")) as db:
        data, = db.execute("SELECT material FROM skill_reviews WHERE review_id = ?", (identifier,)).fetchone()
    return json.loads(data)


@contextmanager
def observed_desktop(playwright, executable, profile, port, flags):
    failure = None
    with ExitStack() as resources:
        with open_desktop(playwright, executable, profile, port, electron_args=flags) as (page, api, process):
            _, stopped = resources.enter_context(watch_backend(process.pid, profile, port))
            try:
                yield page, api
            except Exception as error:
                failure = error
        stopped()
    if failure is not None:
        raise failure


def review_all(page, api, profile, plans, originals):
    active = page.locator(".focus-review-session")
    spoken = {}
    for skill, label in SKILLS.items():
        row = page.locator(".focus-review-row").filter(has_text=label + " ·").filter(
            has=page.get_by_role("button", name="开始复习", exact=True)).first
        row.get_by_role("button", name="开始复习").click()
        expect(active.get_by_text("等待复习", exact=False).first).to_be_visible()
        private = pinned_task(profile, plans[skill]["id"])
        assert private["id"] != originals.get(skill)
        if skill == "listening":
            player = active.get_by_label("独立复习音频")
            assert player.evaluate("""async audio => {
                audio.muted = true; await audio.play();
                const playing = !audio.paused && audio.readyState >= 2;
                audio.pause(); return playing;
            }""")
        if skill in {"reading", "listening"}:
            choice = private["answer"]
            if skill == "listening":
                choice = next(value for value in private["options"] if value != choice)
            active.get_by_role("radio", name={"true": "True", "false": "False", "not_given": "Not Given"}.get(choice, choice),
                               exact=True).check()
        elif skill == "writing":
            active.get_by_role("textbox", name="独立写作作答").fill("I support longer opening hours because pupils could study after school.")
        else:
            active.get_by_role("button", name="开始独立复习录音").click()
            expect(active.get_by_text("正在录音", exact=False)).to_be_visible()
            expect(active.get_by_text("正在录音 · 1 秒", exact=True)).to_be_visible()
            active.get_by_role("button", name="停止录音").click()
            expect(active.get_by_label("本机独立复习录音", exact=True)).to_be_visible()
            player = active.get_by_label("本机独立复习录音", exact=True)
            assert player.evaluate("""async audio => {
                if (!audio.src.startsWith('blob:')) return false;
                audio.muted = true; await audio.play();
                const playing = !audio.paused && audio.readyState >= 2;
                audio.pause(); return playing;
            }""")
            active.get_by_role("textbox", name="手动逐字稿").fill(CHECKED_TEXT)
            active.get_by_role("button", name="保存本机核对稿").click()
            expect(active.get_by_text(CHECKED_TEXT, exact=True)).to_be_visible()
        with page.expect_response(lambda response: response.url.endswith(
                f"/reviews/{plans[skill]['id']}/answer?learner_id=default_learner") and response.request.method == "POST") as result:
            active.get_by_role("button", name="提交独立复习").click()
        assert result.value.ok, result.value.text()
        stored = result.value.json()
        if skill == "reading":
            assert stored["retention_verified"] and stored["next_review_at"]
        elif skill == "listening":
            assert stored["review_state"] == "failed"
            active.get_by_text("继续专项训练", exact=True).click()
            exercise = active.get_by_role("group", name="选出专项训练答案")
            exercise.get_by_role("radio").first.check()
            active.get_by_role("button", name="提交专项训练").click()
            expect(active.get_by_role("button", name="提交专项训练")).to_have_count(0)
            assert call(api, plans[skill]["id"])["remediation_feedback"]
        else:
            assert stored["review_state"] == "insufficient_evidence" and not stored["retention_verified"]
            if skill == "speaking":
                spoken = json.loads(result.value.request.post_data)
                assert list(spoken) == ["recording_id"]
    return spoken


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--electron", required=True, type=Path)
    parser.add_argument("--evidence-dir", required=True, type=Path)
    args = parser.parse_args()
    args.evidence_dir.mkdir(parents=True, exist_ok=True)
    microphone = FRONTEND / "public/audio/listening/study-group.wav"
    flags = ("--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
             f"--use-file-for-fake-audio-capture={microphone}")
    with scratch() as directory, sync_playwright() as playwright:
        root = Path(directory)
        profile, hook = root / "profile", root / "clock-hook"
        profile.mkdir()
        hook.mkdir()
        (hook / "sitecustomize.py").write_text(CLOCK_HOOK, encoding="utf-8")
        clock_path = root / "review-clock.txt"
        now = datetime.now(timezone.utc)
        clock_path.write_text(now.isoformat(), encoding="ascii")
        backend = FRONTEND.parent / "backend"
        with patch.dict(os.environ, {"VERBATRAIL_R1_TEST_CLOCK": str(clock_path),
                                     "PYTHONPATH": os.pathsep.join((str(hook), str(backend)))}):
            port = local_port()
            with observed_desktop(playwright, args.electron, profile, port, flags) as (page, api):
                requests = []
                page.on("request", lambda request: requests.append((request.url, request.post_data)))
                originals = seed_origins(api)
                local_source(page, api)
                open_review(page)
                expect(page.get_by_text("尚未到期", exact=True).first).to_be_visible()
                expect(page.get_by_text("口语 · 展开理由与细节", exact=True)).to_be_visible()
                plans = by_skill(api.get("/api/v1/reviews").raise_for_status().json())
                assert set(plans) == set(SKILLS)
                assert all(not item["is_due"] for item in plans.values())
                clock_path.write_text((now + timedelta(days=2)).isoformat(), encoding="ascii")
                page.reload()
                expect(page.get_by_role("button", name="开始复习", exact=True)).to_have_count(4)
                spoken = review_all(page, api, profile, plans, originals)
                assert all(CHECKED_TEXT not in str((url, payload)) for url, payload in requests)
                page.screenshot(path=args.evidence_dir / "review-workspace.png")
            with observed_desktop(playwright, args.electron, profile, port, flags) as (page, api):
                open_review(page)
                expect(page.get_by_label("本机独立复习录音", exact=True)).to_be_visible()
                expect(page.get_by_text(CHECKED_TEXT, exact=True)).to_be_visible()
                assert call(api, plans["speaking"]["id"])["local_recording_id"] == spoken["recording_id"]
                assert call(api, plans["writing"]["id"])["review_state"] == "insufficient_evidence"
                assert call(api, plans["reading"]["id"])["next_review_at"]
                assert call(api, plans["listening"]["id"])["remediation_feedback"]
    report = {"skills": list(SKILLS), "review_clock": "injected, plus two days",
              "audio_played": True, "microphone_pipeline": "Electron with original WAV fixture",
              "recording_payload_keys": list(spoken), "review_profile_reopened": True,
              "isolated_backend_exits": 2, "listening_failure_remediation_saved": True,
              "local_transcript_restored": True, "local_storage_upgraded_from_v3": True}
    (args.evidence_dir / "desktop-result.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
