"""Check one explicitly stated start-to-end comparison against published data."""

import re
from typing import Literal

from pydantic import BaseModel

from app.content.writing_task_one import WritingChart


class ChartCheck(BaseModel):
    status: Literal["supported", "conflicting", "unclear"]
    observation: str
    explanation: str
    quote: str | None = None


ChartComparison = Literal["improvement_observed", "observed_on_new_chart", "conflicting", "insufficient_evidence"]

COMPARISON_MESSAGES: dict[ChartComparison, str] = {
    "improvement_observed": "原文的比较与图表不符，修订和独立新图均通过这项核对。观察到一次具体改善。",
    "observed_on_new_chart": "你在新图上准确比较了指定的两个数据点。",
    "conflicting": "新图作答中的比较仍与数据不符。下一课可重练数值、年份与变化方向的对应。",
    "insufficient_evidence": "未能从本次新图作答确认这项比较，暂时无法判断改善。",
}

RISING = "rose|increased|grew|climbed|went up"
FALLING = "fell|declined|decreased|dropped|went down"
RISING_PARTICIPLE = "rising|increasing|growing|climbing"
FALLING_PARTICIPLE = "falling|declining|decreasing|dropping"
VALUE = r"(\d+(?:,\d{3})*(?:\.\d+)?)"
SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+|\n")


def chart_check(chart: WritingChart, body: str) -> ChartCheck:
    series = chart.series[0]
    first, last = chart.categories[0], chart.categories[-1]
    start, end = series.values[0], series.values[-1]
    label = series.label
    unit = r"(?:\s*(?:%|per cent|percent))?" if chart.unit == "%" else (
        r"(?:\s+" + re.escape(chart.unit) + r")?"
    )
    # Preserve authored units in the explanation and only judge an explicit,
    # attributable comparison. Other phrasings remain open for manual review.
    subject = rf"(?:the\s+(?:figure|proportion|rate)\s+for\s+|the\s+)?{re.escape(label)}"
    ending = rf"\s+to\s+{VALUE}{unit}\s+in\s+{re.escape(last)}\s*\.?\s*$"
    patterns = (
        re.compile(rf"^{subject}\s+({RISING}|{FALLING})\s+"
                   rf"from\s+{VALUE}{unit}\s+in\s+{re.escape(first)}{ending}", re.IGNORECASE),
        re.compile(rf"^in\s+{re.escape(first)},\s+{subject}\s+(?:was(?:\s+at)?|stood\s+at)\s+"
                   rf"{VALUE}{unit}(?:,\s+|\s+before\s+)({RISING_PARTICIPLE}|{FALLING_PARTICIPLE}){ending}",
                   re.IGNORECASE),
    )
    correct_quote = None
    expected = f"{label}：{first} 年为 {start}，{last} 年为 {end}（单位 {chart.unit}）。"
    for sentence in SENTENCE_BREAK.split(body):
        quote = sentence.strip()
        direct = patterns[0].fullmatch(quote)
        dated = patterns[1].fullmatch(quote) if not direct else None
        if direct:
            verb, stated_start, stated_end = direct.groups()
        elif dated:
            stated_start, verb, stated_end = dated.groups()
        else:
            continue
        actual = (float(stated_start.replace(",", "")), float(stated_end.replace(",", "")))
        rising = re.fullmatch(f"{RISING}|{RISING_PARTICIPLE}", verb, re.IGNORECASE) is not None
        if actual != (start, end) or rising != (end > start):
            return ChartCheck(status="conflicting", quote=quote,
                observation=("这句的起止数值与图表不符。" if actual != (start, end) else
                             "这句的两个数值正确，但变化方向写反了。"), explanation=expected)
        correct_quote = quote
    if correct_quote:
        return ChartCheck(status="supported", quote=correct_quote,
            observation="这句比较准确对应了图表的年份、起止值和变化方向。", explanation=expected)
    return ChartCheck(status="unclear", observation=f"暂未核对到 {label} 明确的起止比较。",
        explanation=f"回到图表，找出 {label} 在 {first} 与 {last} 的数据。可把原文中的比较句标出来供复核。")


def compare_chart_checks(original: ChartCheck, revision: ChartCheck, new: ChartCheck) -> ChartComparison:
    if new.status == "conflicting":
        return "conflicting"
    if new.status == "unclear":
        return "insufficient_evidence"
    if original.status == "conflicting" and revision.status == "supported":
        return "improvement_observed"
    return "observed_on_new_chart"
