"""Deterministic scoring and evidence-based routing for versioned Listening items."""

import re
import unicodedata

Answer = str | list[str]
FILL_TYPES = {"table_fill", "sentence_fill"}
WORD = re.compile(r"\d{1,2}[:.]\d{2}|[^\W_]+(?:[-'][^\W_]+)*", re.UNICODE)
TIME = re.compile(r"(\d{1,2})\s*[:.]\s*(\d{2})\s*([ap]m)?")


def normalize_fill(answer: str) -> str:
    value = unicodedata.normalize("NFKC", answer).casefold()
    value = value.translate(str.maketrans("’‐‑–", "'---"))
    value = re.sub(r"(?<![a-z])([ap])\s*\.\s*m\.?(?!\w)", r"\1m", value)
    value = " ".join(value.split()).rstrip(".").rstrip()
    if time := TIME.fullmatch(value):
        hour, minutes, meridiem = time.groups()
        value = f"{int(hour)}:{minutes}" + (f" {meridiem}" if meridiem else "")
    return value


def check_answer(item: dict, answer: Answer) -> tuple[Answer, str]:
    """Return the stored answer and the scoring outcome, or reject an invalid input shape."""
    kind = item.get("kind", "single_choice")
    if kind in FILL_TYPES:
        if not isinstance(answer, str) or not WORD.search(normalize_fill(answer)):
            raise ValueError("Enter a word or number for the blank.")
        normalized = normalize_fill(answer)
        if len(WORD.findall(normalized)) > item["max_words"]:
            return answer.strip(), "word_limit"
        accepted = {normalize_fill(form) for form in (item["answer"], *item["variants"])}
        return answer.strip(), "correct" if normalized in accepted else "incorrect"

    if kind == "multi_select":
        if (not isinstance(answer, list) or len(answer) != item["select_count"]
                or len(set(answer)) != len(answer) or not set(answer) <= set(item["options"])):
            raise ValueError(f"Choose exactly {item['select_count']} different listed options.")
        ordered = [option for option in item["options"] if option in answer]
        return ordered, "correct" if set(ordered) == set(item["answer"]) else "incorrect"

    if not isinstance(answer, str) or answer not in item["options"]:
        raise ValueError("Choose a listed option.")
    return answer, "correct" if answer == item["answer"] else "incorrect"


def display_answer(answer: Answer | tuple[str, ...]) -> str:
    return " / ".join(answer) if isinstance(answer, (list, tuple)) else answer


def teaching_route(item: dict, answer: Answer, outcome: str) -> tuple[str | None, str | None]:
    """Return an evidence-supported focus or an explicit reason there is no route."""
    if outcome == "word_limit":
        return None, "word_limit"
    kind = item["kind"]
    contrasts = item["contrasts"]
    if kind in FILL_TYPES:
        if normalize_fill(answer) in {normalize_fill(contrast) for contrast in contrasts}:
            return "qualifier", None
        return None, "unresolved_fill"
    if any(option in contrasts for option in (answer if isinstance(answer, list) else [answer])):
        return "distractor", None
    return item["focus"], None
