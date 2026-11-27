"""Original, versioned micro-materials for the article TFNG tutorial."""

from dataclasses import dataclass

VERSION = "reading-article-tfng-v1"
BOUNDARY = "true_false_not_given"
INFERENCE = "over_inference"
TFNG_OPTIONS = (("true", "True"), ("false", "False"), ("not_given", "Not Given"))


@dataclass(frozen=True)
class TutorialQuestion:
    id: str
    phase: str
    material: str
    prompt: str
    quote: str
    answer: str
    explanation: str
    options: tuple[tuple[str, str], ...] = TFNG_OPTIONS

    def public(self, turn: int, version: str = VERSION) -> dict:
        return {
            "id": self.id, "phase": self.phase, "version": version, "turn": turn,
            "material": self.material, "prompt": self.prompt,
            "options": [{"id": key, "text": value} for key, value in self.options],
        }


FOLLOWUP = TutorialQuestion(
    "archive-probe", "followup",
    "The neighbourhood archive accepts donations on Tuesday afternoons. Staff record the donor's name and add a brief description of each item.",
    "The archive accepts only photographs. Which response best reflects how you would judge this statement?",
    "Staff record the donor's name and add a brief description of each item.",
    "check",
    "The passage describes when items are accepted and how they are recorded. It gives no list of accepted item types, so 'only photographs' is Not Given.",
    (
        ("boundary", "False. The text does not say that the archive accepts only photographs."),
        ("inference", "True. Local archives often collect photographs, so this archive probably accepts only photographs."),
        ("check", "Not Given. The text gives no evidence for or against a restriction on item types."),
        ("unsure", "I am not sure which reasoning I would use."),
    ),
)

PRACTICE = {
    BOUNDARY: TutorialQuestion(
        "greenhouse-boundary", "practice",
        "The community greenhouse keeps a shelf of seed trays near the east entrance. It opens to visitors on Sunday mornings. The notice explains how to join a tour.",
        "Visitors pay for tours at the east entrance.",
        "The notice explains how to join a tour.", "not_given",
        "The entrance is named as a location for seed trays. There is no information about payment or where it takes place. Missing information does not make the statement False.",
    ),
    INFERENCE: TutorialQuestion(
        "theatre-inference", "practice",
        "A theatre usually distributes tickets at the main counter. For the afternoon rehearsal, visitors must show their booking at the side door and collect their ticket there.",
        "Visitors collect afternoon rehearsal tickets at the main counter.",
        "For the afternoon rehearsal, visitors must show their booking at the side door and collect their ticket there.", "false",
        "The usual procedure makes the main counter a plausible guess, but the passage gives an explicit exception. The side door directly contradicts the statement.",
    ),
    None: TutorialQuestion(
        "tool-shed-review", "practice",
        "The community tool shed records the date and condition of each returned item. Volunteers put damaged items aside until they can be repaired.",
        "The condition of items is recorded when they are returned.",
        "The community tool shed records the date and condition of each returned item.", "true",
        "The passage explicitly supports the timing and the detail recorded. Look for a matching fact, a contradiction or a missing detail before choosing.",
    ),
}

TRANSFERS = (
    TutorialQuestion(
        "ferry-transfer", "transfer",
        "On market days, the harbour ferry makes an extra afternoon crossing. Passengers waiting for that crossing form a queue beside the old warehouse.",
        "Tickets for the extra crossing cost more than tickets for the regular crossings.",
        "On market days, the harbour ferry makes an extra afternoon crossing.", "not_given",
        "The schedule and queue location are given. The passage contains no fare comparison, so neither a higher nor an equal price can be established.",
    ),
    TutorialQuestion(
        "bird-survey-transfer", "transfer",
        "Volunteers count birds from a path beside the reed beds. If the path floods, they continue the count from the bridge instead of entering the reeds.",
        "When the path floods, volunteers move into the reeds to continue counting.",
        "If the path floods, they continue the count from the bridge instead of entering the reeds.", "false",
        "The bridge is the stated alternative and entering the reeds is explicitly excluded. This is a contradiction.",
    ),
    TutorialQuestion(
        "museum-transfer", "transfer",
        "The museum asks visitors to leave large bags at reception. Small notebooks may be taken into the gallery, but pens must stay in bags.",
        "Visitors can take small notebooks into the gallery.",
        "Small notebooks may be taken into the gallery", "true",
        "The permission is stated directly. The separate restriction applies to pens.",
    ),
)
