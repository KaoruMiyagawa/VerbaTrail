"""Verify A2 daily planning, real Listening actions and Electron restart recovery."""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from app.content import listening_tutorial
from scripts.verify_adaptive_study_desktop import play
from scripts.verify_review_r1_desktop import CLOCK_HOOK, observed_desktop
from scripts.verify_writing_d4_desktop import FRONTEND
from scripts.writing_d4_harness import local_port, scratch
from tests.test_adaptive_study import record_listening_error
from tests.test_daily_study import API


def day_view(api):
    return api.get(API).raise_for_status().json()


def finish_diagnosis(page, api, clock, at):
    record_listening_error(api, {3: "10:50"})
    page.reload()
    daily = page.get_by_role("region", name="每日学习中心")
    expect(daily.get_by_text("听力 · 核对一道正式错题", exact=True)).to_be_visible()
    first = day_view(api)
    assert first["completed"] == [] and first["actual_seconds"] == 0
    daily.get_by_role("button", name="开始今日学习").click()
    expect(page).to_have_url(re.compile(r"/learn/listening$"))
    tutor = page.get_by_role("region", name="错题专项教学")
    play(tutor.get_by_label("原题证据音频", exact=True))
    expect(page.get_by_text("每日计划剩余", exact=False)).to_be_visible(timeout=10_000)
    clock.write_text((at + timedelta(seconds=8)).isoformat(), encoding="ascii")
    tutor.get_by_role("radio", name=listening_tutorial.REPORTS["detail"]).check()
    tutor.get_by_role("button", name="保存追问回答").click()
    page.get_by_role("button", name="查看今日计划").click()
    expect(daily.get_by_text("今日已完成 1 项", exact=False)).to_be_visible()
    expect(daily.get_by_text("听力 · 完成对应薄弱点的训练", exact=True)).to_be_visible()
    after = day_view(api)
    assert after["actual_seconds"] == 8 and after["completed"][0]["candidate"]["action"] == "diagnose"
    daily.get_by_role("button", name="调整计划").click()
    daily.get_by_role("spinbutton", name="每日可用分钟").fill("5")
    daily.get_by_role("checkbox", name="听力").check()
    daily.get_by_role("button", name="保存计划设置").click()
    expect(daily.get_by_text("每日预算 5 分钟", exact=False)).to_be_visible()
    edited = day_view(api)
    assert edited["completed"] == after["completed"] and edited["preferences"]["preferred_skills"] == ["listening"]
    assert sum(slot["estimated_minutes"] for slot in edited["slots"]) <= 4
    daily.get_by_role("button", name="开始今日学习").click()
    expect(page.get_by_role("region", name="专项精听", exact=True)).to_be_visible()
    clock.write_text((at + timedelta(seconds=12)).isoformat(), encoding="ascii")
    page.get_by_role("button", name="暂停并返回今日计划").click()
    expect(daily.get_by_text("已暂停，可从原任务继续。", exact=False)).to_be_visible()
    paused = day_view(api)
    assert paused["active"]["status"] == "paused"
    return first, paused


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--electron", required=True, type=Path)
    parser.add_argument("--evidence-dir", required=True, type=Path)
    args = parser.parse_args()
    args.evidence_dir.mkdir(parents=True, exist_ok=True)
    with scratch() as directory, sync_playwright() as playwright:
        root = Path(directory)
        profile, hook = root / "profile", root / "clock-hook"
        profile.mkdir()
        hook.mkdir()
        (hook / "sitecustomize.py").write_text(CLOCK_HOOK, encoding="utf-8")
        clock = root / "test-clock.txt"
        at = datetime.now(timezone.utc).replace(hour=2, minute=0, second=0, microsecond=0)
        clock.write_text(at.isoformat(), encoding="ascii")
        environment = {"VERBATRAIL_R1_TEST_CLOCK": str(clock),
                       "PYTHONPATH": os.pathsep.join((str(hook), str(FRONTEND.parent / "backend")))}
        with patch.dict(os.environ, environment):
            port = local_port()
            with observed_desktop(playwright, args.electron, profile, port, ()) as (page, api):
                first, paused = finish_diagnosis(page, api, clock, at)
                page.screenshot(path=args.evidence_dir / "daily-paused.png", timeout=45_000, animations="disabled")
            # Simulate a missed day while leaving the app closed. The exact task is still resumable.
            later = at + timedelta(days=2)
            clock.write_text(later.isoformat(), encoding="ascii")
            with observed_desktop(playwright, args.electron, profile, port, ()) as (page, api):
                daily = page.get_by_role("region", name="每日学习中心")
                expect(daily.get_by_text("错过的未开始任务", exact=False).first).to_be_visible()
                restored = day_view(api)
                assert restored["day"] != first["day"] and restored["actual_seconds"] == 0
                assert restored["active"]["id"] == paused["active"]["id"]
                assert restored["active"]["decision"]["id"] == paused["active"]["decision"]["id"]
                assert any(row["id"] == first["plan_id"] for row in restored["history"])
                daily.get_by_role("button", name="继续任务").click()
                practice = page.get_by_role("region", name="专项精听", exact=True)
                play(practice.get_by_label("专项精听音频", exact=True))
                expect(page.get_by_text("每日计划剩余", exact=False)).to_be_visible(timeout=10_000)
                item = listening_tutorial.PRACTICE["detail"]
                clock.write_text((later + timedelta(seconds=6)).isoformat(), encoding="ascii")
                practice.get_by_role("radio", name=item.options[item.correct_index], exact=True).check()
                practice.get_by_role("button", name="提交精听作答").click()
                page.get_by_role("button", name="查看今日计划").click()
                expect(daily.get_by_text("今日已完成 1 项", exact=False)).to_be_visible()
                expect(daily.get_by_text("听力 · 独立完成新材料", exact=True)).to_be_visible()
                final = day_view(api)
                assert final["actual_seconds"] == 6 and final["completed"][0]["result"]["outcome"] == "passed"
                assert api.get(API, params={"learner_id": "another-a2"}).raise_for_status().json() is None
                page.screenshot(path=args.evidence_dir / "daily-replanned.png", timeout=45_000, animations="disabled")
    result = {"skills_executed": ["listening"], "actions": ["diagnose", "practice", "next_transfer"],
              "budget_minutes": [15, 5], "first_day_recorded_seconds": paused["actual_seconds"],
              "resumed_day_recorded_seconds": final["actual_seconds"], "same_a1_task_after_restart": True,
              "missed_day": "simulated with injected clock", "isolated_restarts": 1, "verified_backend_exits": 2}
    (args.evidence_dir / "desktop-result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
