"""Exercise cross-skill memory on an isolated Windows Electron profile."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright
from sqlalchemy.orm import Session

from app.application.reading_listening_memory import LISTENING_ITEMS
from app.content import listening_tutorial
from app.persistence.database import create_db_engine
from app.persistence.models import EvidenceValidityEvent
from scripts.verify_writing_d4_desktop import open_desktop, watch_backend
from scripts.writing_d4_harness import WritingRun, local_port, scratch
from tests.test_learning_memory import listening_probe, model, reading_probe, row_for
from tests.test_listening_tutorial import answer as listening_answer
from tests.test_reading_article_practice import choose_exam

LEARNER = "default_learner"
OTHER = "different-memory-learner"
LOCAL_TEXT_MARKER = "localcheckedmarker"
AUDIT_REASON = "验收用材料的推断依据已失效"


def record_server_evidence(api):
    choose_exam(api, LEARNER, "academic")
    reading_probe(api, "urban-green-spaces-v1", "false", "true")
    reading_probe(api, "the-science-of-memory-v1", "not_given", "true")
    reading_probe(api, "ocean-exploration-v2", "true", "false", "qualifier_scope")
    listening_probe(api, {2: "The north entrance"}, 2, "paraphrase")
    hearing = listening_probe(api, {3: "10:50"}, 3, "detail")
    practice = listening_answer(api, hearing, "practice", listening_tutorial.PRACTICE["detail"].correct_index)
    transfer = LISTENING_ITEMS[practice.raise_for_status().json()["transfer"]["id"]]
    listening_answer(api, hearing, "transfer", transfer.correct_index).raise_for_status()
    writing = WritingRun.create(api, LEARNER)
    original, _, _, _ = writing.finish_training()
    assignment = writing.call("POST", "/transfer/start")
    writing.call("POST", "/transfer/submit", {
        "body": "I would make the garden accessible after school so more neighbours can visit.",
        "version": assignment["draft"]["version"], "idempotency_key": uuid4().hex,
    })
    listening_probe(api, {1: "Room 12"}, 1, "distractor", learner=OTHER)
    return original["submission_id"]


def open_profile(page):
    page.get_by_role("button", name="学习档案", exact=True).click()
    memory = page.get_by_role("region", name="错误记忆", exact=True)
    expect(memory).to_be_visible()
    return memory


def seed_local_speaking(page, api):
    catalogue = api.get("/api/v1/speaking/catalogue").raise_for_status().json()
    prompts = [prompt for prompt in catalogue if prompt["part"] == 1][:2]
    assert len(prompts) == 2
    rows = [{"prompt": prompt, "learner": LEARNER, "id": f"memory-local-{n}", "day": f"2026-11-0{n}"}
            for n, prompt in enumerate(prompts, start=1)]
    discussion = next(prompt for prompt in catalogue if prompt["part"] == 3 and prompt["discussion_focus"] == "cause")
    rows.append({"prompt": discussion, "learner": LEARNER, "id": "memory-local-improved", "day": "2026-11-03"})
    rows.append({"prompt": prompts[0], "learner": OTHER, "id": "memory-local-foreign", "day": "2026-11-04"})
    # Checked-text fixtures exercise local aggregation. They do not represent a speech-engine test.
    page.evaluate("""async ({ rows, marker }) => {
      const db = await new Promise((resolve, reject) => {
        const request = indexedDB.open('verbatrail-speaking-v1', 3);
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(request.error);
      });
      try {
        await new Promise((resolve, reject) => {
          const tx = db.transaction(['recordings', 'tutorials'], 'readwrite');
          for (const row of rows) {
            const prompt = { ...row.prompt, discussionFocus: row.prompt.discussion_focus };
            const recordedAt = row.day + 'T08:00:00Z';
            const discussion = prompt.part === 3;
            const review = { text: (discussion ? 'I think public spaces can make local residents feel comfortable. ' :
              'I enjoy quiet walks because green spaces help me relax. ') + marker,
              reviewedAt: row.day + 'T08:02:00Z', partial: false, source: 'manual' };
            tx.objectStore('recordings').add({
              metadata: { learner_id: row.learner, recording_id: row.id, prompt_id: prompt.id,
                prompt_version: prompt.version, duration_seconds: 8, recorded_at: recordedAt, self_check: [] },
              blob: new Blob([], { type: 'audio/webm' }), pending: false,
            });
            tx.objectStore('tutorials').add({
              learnerId: row.learner, recordingId: row.id, promptVersion: prompt.version, prompt,
              version: 'speaking-tutor-s1-v1', revision: 1, probe: { skill: 'detail', answer: 'expression' },
              initial: { review },
              ...(discussion ? {
                plan: 'detail',
                rehearsal: { id: row.id + '-rehearsal', seconds: 7, recordedAt: row.day + 'T08:05:00Z',
                  transcript: { review: { ...review,
                    text: 'I think shared spaces help because neighbours can meet regularly.',
                    reviewedAt: row.day + 'T08:07:00Z' } } },
              } : {}),
            });
          }
          tx.oncomplete = resolve;
          tx.onabort = () => reject(tx.error);
        });
      } finally { db.close(); }
    }""", {"rows": rows, "marker": LOCAL_TEXT_MARKER})


def inspect_profile(page, *, check_audio=False):
    memory = page.get_by_role("region", name="错误记忆", exact=True)
    expect(memory.get_by_role("heading", name="阅读与听力可能都需要核对同义替换")).to_be_visible()
    expect(memory.get_by_role("heading", name="写作与口语可能都需要展开理由")).to_be_visible()
    reading = memory.locator('[id="memory-reading:paraphrase_recognition:paraphrase_recognition"]')
    expect(reading.get_by_text("多次证据支持", exact=True)).to_be_visible()
    reading.locator("summary").first.click()
    expect(reading.get_by_text("相关原始作答 2 次", exact=False)).to_be_visible()
    speaking = memory.locator('[id="memory-speaking:reason_development:detail_part_1"]')
    expect(speaking.get_by_text("多次证据支持", exact=True)).to_be_visible()
    speaking.locator("summary").first.click()
    expect(speaking.get_by_text("学生自述", exact=True).first).to_be_visible()
    improved = memory.locator('[id="memory-speaking:reason_development:discussion_cause"]')
    expect(improved.get_by_text("观察到改善", exact=True)).to_be_visible()
    assert LOCAL_TEXT_MARKER not in memory.inner_text()
    assert "memory-local-foreign" not in memory.inner_html()
    listening = memory.locator('[id="memory-listening:detail:detail"]')
    expect(listening.get_by_text("独立迁移验证通过", exact=True)).to_be_visible()
    expect(listening.get_by_text("待延迟复习验证", exact=True)).to_be_visible()
    if check_audio:
        listening.locator("summary").first.click()
        listening.get_by_text("查看原始证据", exact=True).last.click()
        audio = listening.get_by_label("听力证据音频").last
        assert audio.evaluate("""async element => {
          element.muted = true;
          await element.play();
          const running = !element.paused && element.readyState >= 2;
          element.pause();
          return running;
        }""")
    return memory


def audit_reading_evidence(profile, model_response):
    qualifier = row_for(model_response, "reading", "qualifier_scope")
    assert qualifier["state"] == "candidate_weakness"
    support = next(event for event in qualifier["history"] if event["effect"] == "supports")
    db = profile / "desktop.sqlite3"
    assert db.is_file()
    engine = create_db_engine(database_url=f"sqlite:///{db.as_posix()}")
    try:
        with Session(engine) as session, session.begin():
            session.add(EvidenceValidityEvent(target_type="evidence_link", target_id=support["id"],
                status="invalidated", reason=AUDIT_REASON, source="isolated-electron-memory-test",
                idempotency_key="m1-desktop-reading-support-audit"))
    finally:
        engine.dispose()


def inspect_audit(page):
    row = page.locator('[id="memory-reading:qualifier_scope:qualifier_scope"]')
    expect(row.get_by_text("证据不足", exact=True)).to_be_visible()
    row.locator("summary").first.click()
    expect(row.get_by_text("已失效", exact=True)).to_be_visible()
    row.get_by_text("证据有效性变更", exact=True).click()
    expect(row.get_by_text(AUDIT_REASON, exact=False)).to_be_visible()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--electron", required=True, type=Path)
    parser.add_argument("--evidence-dir", required=True, type=Path)
    args = parser.parse_args()
    args.evidence_dir.mkdir(parents=True, exist_ok=True)
    executable = args.electron.resolve(strict=True)
    with scratch() as directory, sync_playwright() as playwright:
        profile = Path(directory) / "profile"
        profile.mkdir()
        port = local_port()
        traffic = []
        with ExitStack() as stack:
            with open_desktop(playwright, executable, profile, port) as (page, api, process):
                _, stopped = stack.enter_context(watch_backend(process.pid, profile, port))
                original = record_server_evidence(api)
                before = model(api)
                assert row_for(before, "reading", "paraphrase_recognition")["independent_support_count"] == 2
                assert row_for(before, "listening", "detail")["retention"] == "pending_delayed_review"
                assert any(ref["id"] == original for row in before["error_memory"] if row["skill"] == "writing"
                           for event in row["history"] for ref in event["references"])
                foreign = model(api, OTHER)
                assert {item["skill"] for item in foreign["error_memory"]} == {"listening"}
                assert row_for(foreign, "listening", "distractor")["occurrence_count"] == 1
                assert not foreign["cross_skill_hypotheses"]
                audit_reading_evidence(profile, before)
                after_audit = model(api)
                assert row_for(after_audit, "reading", "qualifier_scope")["state"] == "insufficient_evidence"
                open_profile(page)
                seed_local_speaking(page, api)
                page.on("request", lambda request: traffic.append((request.method, request.url, request.post_data)))
                page.reload()
                memory = inspect_profile(page, check_audio=True)
                inspect_audit(page)
                page.get_by_text(AUDIT_REASON, exact=False).scroll_into_view_if_needed()
                page.screenshot(path=args.evidence_dir / "memory-audit.png")
                memory.evaluate("region => region.querySelectorAll('details[open]').forEach(item => item.open = false)")
                memory.get_by_role("heading", name="错误记忆", exact=True).scroll_into_view_if_needed()
                page.screenshot(path=args.evidence_dir / "memory-overview.png")
                assert any("/api/v1/learner-model?" in url for _, url, _ in traffic)
                assert all(method == "GET" and body is None and LOCAL_TEXT_MARKER not in url
                           for method, url, body in traffic if "/api/" in url)
                assert LOCAL_TEXT_MARKER not in json.dumps(model(api))
            stopped()

        with ExitStack() as stack:
            with open_desktop(playwright, executable, profile, port) as (page, api, process):
                _, stopped = stack.enter_context(watch_backend(process.pid, profile, port))
                open_profile(page)
                inspect_profile(page)
                inspect_audit(page)
                assert model(api) == after_audit
                assert model(api, OTHER) == foreign
            stopped()
    summary = {
        "electron_restarts": 1, "isolated_backend_exits": 2, "speaking_fixture": "local checked text",
        "skills": sorted({row["skill"] for row in before["error_memory"]} | {"speaking"}),
        "practice_audio_played": True, "cross_skill_hypotheses_visible": 2,
        "server_rows_after_restart": len(before["error_memory"]),
        "isolated_learner_rows_after_restart": len(foreign["error_memory"]),
        "validity_change_restored": True,
        "renderer_uploaded_speaking_text": False,
    }
    (args.evidence_dir / "desktop-result.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
