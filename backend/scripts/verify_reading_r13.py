"""Exercise all six TFNG error pairs in a disposable Windows Electron profile."""

import argparse
from contextlib import ExitStack
from pathlib import Path
import re

from playwright.sync_api import expect, sync_playwright

from app.content import reading_tfng_tutorial_v2 as tutorial
from app.content.reading_practice import ARTICLES, reading_articles
from scripts.verify_writing_d4_browser import button, heading
from scripts.verify_writing_d4_desktop import open_desktop, watch_backend
from scripts.writing_d4_harness import local_port, scratch

BASE = "/api/v1/reading/articles"
LABEL = {"true": "True", "false": "False", "not_given": "Not Given"}
PHASE = {"followup": "区分性追问", "practice": "针对性练习", "transfer": "独立迁移"}


def open_reading(page):
    page.locator('a[href="/learn/reading"]').click()


def article_list(page):
    back = button(page, "← 返回文章列表")
    catalogue = heading(page, "Reading · 阅读")
    back.or_(catalogue).wait_for()
    if back.is_visible():
        back.click()
    expect(page.locator(".reading-catalog > li")).to_have_count(6)


def answer_step(page, path, phase, choice):
    form = page.locator(f'.reading-tutorial-question[data-phase="{phase}"]')
    form.locator(f'input[value="{choice}"]').check()
    with page.expect_response(lambda reply: f"{path}/answer?" in reply.url) as saved:
        form.get_by_role("button", name=f"提交{PHASE[phase]}", exact=True).click()
    assert saved.value.ok, saved.value.text()
    return saved.value.json()


def practice_article(page, api, article, selected, correct, seen):
    button(page, f"打开文章 · {article.title}").click()
    expect(heading(page, article.title)).to_be_visible()
    wrong = next(item for section in article.sections if section.type == "tfng"
                 for item in section.items if item.answer == correct)
    for section in article.sections:
        for item in section.items:
            fieldset = page.locator(f"#reading-question-{item.number}")
            answer = selected if item == wrong else item.answer
            if section.type == "matching_headings":
                fieldset.locator("select").select_option(answer)
            else:
                fieldset.locator(f'input[value="{answer}"]').check()
    article_path = f"{BASE}/{article.id}"
    with page.expect_response(lambda reply: f"{article_path}/submit?" in reply.url) as saved:
        button(page, "提交答案").click()
    assert saved.value.ok, saved.value.text()
    result = saved.value.json()
    assert result["result"]["correct_count"] == 11
    wrong_row = next(row for row in result["result"]["items"] if row["item_id"] == wrong.id)
    assert (wrong_row["selected_option"], wrong_row["correct_option"]) == (selected, correct)
    expect(page.get_by_role("button", name="开始这道错题的专项教学", exact=True)).to_have_count(1)
    button(page, "开始这道错题的专项教学").click()
    expect(heading(page, f"第 {wrong.number} 题专项教学")).to_be_visible()
    panel = page.get_by_role("region", name=f"第 {wrong.number} 题专项教学")
    original = panel.get_by_role("region", name="已观察到的事实")
    expect(original.locator("blockquote")).to_have_text(wrong.quote)
    expect(original).to_contain_text(re.compile(f"我的答案 {LABEL[selected]}.*正确答案 {LABEL[correct]}"))
    path = f"{article_path}/tutorials/{wrong.id}"
    button(page, "开始区分性追问").click()
    scenario = tutorial.SCENARIOS[selected, correct]
    expect(panel.locator(".reading-tutorial-hypotheses li")).to_have_count(2)
    # Use both branches across the six cases to exercise all five practice tracks.
    branch_index = int((selected, correct) in {("not_given", "true"), ("true", "false")})
    choice, branch = tuple(scenario.branches.items())[branch_index]
    practice = answer_step(page, path, "followup", choice)
    target = tutorial.PRACTICE[branch.code]
    assert practice["question"]["id"] == target.id
    expect(panel.get_by_text(branch.hypothesis, exact=True)).to_be_visible()
    transfer = answer_step(page, path, "practice", target.answer)
    assignment = next(question for skills, question in tutorial.TRANSFER_CATALOG
                      if branch.code in skills and question.id == transfer["question"]["id"])
    assert assignment.material not in seen and "correct_option" not in transfer["question"]
    seen.add(assignment.material)
    finished = answer_step(page, path, "transfer", assignment.answer)
    expect(panel.get_by_role("status").filter(has_text="本次独立迁移通过")).to_be_visible()
    expect(panel.get_by_text(re.compile("单次独立迁移也不能证明长期掌握")).first).to_be_visible()
    assert finished["answers"][-1]["is_correct"]
    assert api.get(article_path).raise_for_status().json() == result
    print(f"Electron: {article.title} {LABEL[selected]} → {LABEL[correct]}, "
          f"{scenario.probe.id} → {target.id} → {assignment.id}.", flush=True)
    return path, finished, result


def run_check(playwright, executable):
    articles = reading_articles()
    with scratch() as directory:
        profile = Path(directory) / "reading-profile"
        profile.mkdir()
        port = local_port()
        records = {}
        with ExitStack() as observation:
            with open_desktop(playwright, executable, profile, port) as (page, api, process):
                _, stopped = observation.enter_context(watch_backend(process.pid, profile, port))
                api.put("/api/v1/profile/exam-preparation", json={"exam_variant": "academic"}).raise_for_status()
                old_article = articles["ocean-exploration-v1"]
                old_path = f"{BASE}/{old_article.id}"
                old = api.post(old_path + "/submit", json={
                    "answers": {item.id: item.answer for item in old_article.items},
                }).raise_for_status().json()
                open_reading(page)
                article_list(page)
                seen = set()
                for article_id, (selected, correct) in zip(ARTICLES, tutorial.SCENARIOS, strict=True):
                    records[article_id] = practice_article(page, api, articles[article_id], selected, correct, seen)
                    article_list(page)
                assert len(seen) == 6
            stopped()

        with ExitStack() as observation:
            with open_desktop(playwright, executable, profile, port) as (page, api, process):
                _, stopped = observation.enter_context(watch_backend(process.pid, profile, port))
                open_reading(page)
                for article_id, (path, finished, result) in records.items():
                    article_list(page)
                    button(page, f"查看解析 · {articles[article_id].title}").click()
                    expect(page.locator(".reading-tutorial-outcome")).to_have_text("本次独立迁移通过")
                    assert api.get(path).raise_for_status().json() == finished
                    assert api.get(f"{BASE}/{article_id}").raise_for_status().json() == result
                article_list(page)
                page.get_by_role("button", name=re.compile(r"Ocean Exploration · 旧版 · 已提交")).click()
                expect(heading(page, "已提交 · 12/12 题正确（100%）")).to_be_visible()
                expect(page.get_by_role("button", name="开始这道错题的专项教学")).to_have_count(0)
                assert api.get(old_path).raise_for_status().json() == old
            stopped()
        print("Electron: six results and tutorials restored, all transfer materials distinct, Ocean v1 unchanged.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--electron", type=Path, required=True, help="VerbaTrail Windows shortcut target")
    args = parser.parse_args()
    with sync_playwright() as playwright:
        run_check(playwright, args.electron.resolve(strict=True))


if __name__ == "__main__":
    main()
