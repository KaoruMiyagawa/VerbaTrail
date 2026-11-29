"""Run a continuous adaptive study journey in an isolated Electron profile."""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from app.content import listening_tutorial
from scripts.verify_review_r1_desktop import CLOCK_HOOK, observed_desktop, pinned_task
from scripts.verify_writing_d4_desktop import FRONTEND
from scripts.writing_d4_harness import local_port, scratch
from tests.test_adaptive_study import BASE, choose, record_listening_error

NEXT = "查看智能学习下一步"


def capture_plan(api):
    return api.get(BASE).raise_for_status().json()[0]


def next_step(page, panel, label):
    link = page.get_by_role("button", name=NEXT)
    expect(link).to_be_visible(timeout=12_000)
    link.click()
    expect(panel.get_by_role("heading", name=label)).to_be_visible()


def play(player):
    assert player.evaluate("""async audio => {
      audio.muted = true;
      await audio.play();
      const ready = !audio.paused && audio.readyState >= 2;
      audio.pause();
      return ready;
    }""")


def continuous_study(page, api, profile, clock, now, evidence):
    _, formal = record_listening_error(api, {3: "10:50"})
    panel = page.get_by_role("region", name="智能学习", exact=True)
    page.get_by_role("button", name="打开智能学习").click()
    expect(panel.get_by_role("heading", name="核对一道正式错题")).to_be_visible()
    panel.get_by_role("checkbox", name="允许模型比较候选任务").check()
    panel.get_by_role("button", name="更新推荐").click()
    expect(panel.get_by_text("规则决策 · 模型当前不可用", exact=True)).to_be_visible()
    page.screenshot(path=evidence / "adaptive-study-home.png")
    plan = capture_plan(api)
    assert choose(plan)["action"] == "diagnose" and plan["mode"] == "rules"
    completed = []
    panel.get_by_role("button", name="开始学习").click()
    expect(page).to_have_url(re.compile(r"/learn/listening$"))
    wrong = page.get_by_role("region", name="错题专项教学")
    expect(wrong).to_be_visible()
    play(wrong.get_by_label("原题证据音频", exact=True))
    wrong.get_by_role("radio", name=listening_tutorial.REPORTS["detail"]).check()
    wrong.get_by_role("button", name="保存追问回答").click()
    next_step(page, panel, "完成对应薄弱点的训练")
    completed.append(plan["id"])

    plan = capture_plan(api)
    assert choose(plan)["action"] == "practice"
    panel.get_by_role("button", name="开始学习").click()
    practice = page.get_by_role("region", name="专项精听", exact=True)
    target = listening_tutorial.PRACTICE["detail"]
    play(practice.get_by_label("专项精听音频", exact=True))
    practice.get_by_role("radio", name=target.options[target.correct_index], exact=True).check()
    practice.get_by_role("button", name="提交精听作答").click()
    next_step(page, panel, "独立完成新材料")
    completed.append(plan["id"])

    plan = capture_plan(api)
    assert choose(plan)["action"] == "transfer"
    panel.get_by_role("button", name="开始学习").click()
    transfer = page.get_by_role("region", name="独立迁移", exact=True)
    target = listening_tutorial.TRANSFERS["detail"][0]
    play(transfer.get_by_label("独立迁移音频", exact=True))
    transfer.get_by_role("radio", name=target.options[target.correct_index], exact=True).check()
    transfer.get_by_role("button", name="提交新题作答").click()
    expect(page.get_by_role("button", name=NEXT)).to_be_visible(timeout=12_000)
    page.get_by_role("button", name=NEXT).click()
    expect(panel.get_by_role("button", name="更新推荐")).to_be_visible()
    completed.append(plan["id"])

    clock.write_text((now + timedelta(days=2)).isoformat(), encoding="ascii")
    panel.get_by_role("button", name="更新推荐").click()
    expect(panel.get_by_role("heading", name="完成到期的延迟复习")).to_be_visible()
    plan = capture_plan(api)
    assert choose(plan)["action"] == "review" and choose(plan)["skill"] == "listening"
    panel.get_by_role("button", name="开始学习").click()
    expect(page).to_have_url(re.compile(r"/review$"))
    active = page.locator(".focus-review-session")
    player = active.get_by_label("独立复习音频", exact=True)
    play(player)
    identifier = choose(plan)["source"]["review_id"]
    material = pinned_task(profile, identifier)
    active.get_by_role("radio", name=material["answer"], exact=True).check()
    active.get_by_role("button", name="提交独立复习").click()
    expect(active.get_by_text("本次保持验证通过", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name=NEXT)).to_be_visible(timeout=12_000)
    completed.append(plan["id"])
    page.screenshot(path=evidence / "adaptive-study-review.png")
    rows = {row["id"]: row for row in api.get(BASE).raise_for_status().json()}
    assert [rows[key]["state"] for key in completed] == ["completed"] * 4
    assert all(rows[key]["execution"].get("session_id") == formal["session_id"] for key in completed[:3])
    assert [rows[key]["result"]["outcome"] for key in completed] == ["completed", "passed", "passed", "passed_delayed"]
    page.get_by_role("button", name=NEXT).click()
    expect(panel.get_by_role("button", name="开始学习")).to_be_enabled()
    next_plan = capture_plan(api)
    assert choose(next_plan)["skill"] == "writing"
    panel.get_by_role("button", name="开始学习").click()
    expect(page).to_have_url(re.compile(r"/learn/writing$"))
    expect(page.get_by_role("textbox", name="作文草稿")).to_have_value("")
    writing = capture_plan(api)
    assert writing["state"] == "running" and writing["result"] is None
    return {key: rows[key]["result"]["outcome"] for key in completed}, writing["id"]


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
        now = datetime.now(timezone.utc)
        clock.write_text(now.isoformat(), encoding="ascii")
        environment = {"VERBATRAIL_R1_TEST_CLOCK": str(clock),
                       "PYTHONPATH": os.pathsep.join((str(hook), str(FRONTEND.parent / "backend")))}
        with patch.dict(os.environ, environment):
            port = local_port()
            with observed_desktop(playwright, args.electron, profile, port, ()) as (page, api):
                records, writing_id = continuous_study(page, api, profile, clock, now, args.evidence_dir)
            with observed_desktop(playwright, args.electron, profile, port, ()) as (page, api):
                rows = {row["id"]: row for row in api.get(BASE).raise_for_status().json()}
                assert {key: rows[key]["result"]["outcome"] for key in records} == records
                assert rows[writing_id]["state"] == "running" and rows[writing_id]["result"] is None
                page.get_by_role("button", name="打开智能学习").click()
                expect(page.get_by_text("决策与结果记录", exact=True)).to_be_visible()
                other = api.get(BASE, params={"learner_id": "other-a1-learner"}).raise_for_status().json()
                assert not other
    result = {"actions": ["diagnose", "practice", "transfer", "review"], "results": list(records.values()),
              "isolated_restarts": 1, "verified_backend_exits": 2, "mode": "rules after model unavailable",
              "clock": "injected two-day advance for the due review", "other_learner_decisions": 0,
              "next_skill": "writing", "writing_submitted_without_student": False}
    (args.evidence_dir / "desktop-result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
