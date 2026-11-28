"""Versioned original Speaking prompts and linked Part 2/3 sets."""

LEGACY_VERSION = "speaking-part1-v1"
CATALOGUE_VERSION = "speaking-s2-v1"
LEGACY = (
    ("daily-routine", "life", "enjoy", "What part of your daily routine do you enjoy most, and why?"),
    ("study-place", "study", "place", "Where do you prefer to study, and what makes that place helpful?"),
    ("hobby", "hobbies", "intention", "What hobby would you like to spend more time on?"),
)


def short(prompt_id, topic, kind, text, version=CATALOGUE_VERSION):
    return dict(id=prompt_id, topic=topic, kind=kind, text=text, version=version, part=1, suggested_seconds=30)


def linked(topic, suffix, title, cues, discussion):
    card_id = f"p2-{suffix}"
    card = dict(id=card_id, topic=topic, kind="long_turn", text=title, version=CATALOGUE_VERSION, part=2,
                suggested_seconds=120, preparation_seconds=60, cue_points=[
                    {"text": text, "signals": signals} for text, signals in cues
                ])
    questions = [
        dict(id=f"p3-{suffix}-{index}", topic=topic, kind="discussion", text=text,
             version=CATALOGUE_VERSION, part=3, suggested_seconds=45, card_id=card_id, discussion_focus=focus)
        for index, (text, focus) in enumerate(discussion, 1)
    ]
    return (card, *questions)


ORIGINAL_PART_ONE = (
    short("p1-study-feedback", "study", "choice", "How do you prefer to get feedback when you are learning something new?"),
    short("p1-study-notes", "study", "routine", "What do you usually keep in your study notes, and why?"),
    short("p1-life-small-errand", "life", "routine", "Which small errand do you like to do on foot, and why?"),
    short("p1-life-evening", "life", "choice", "How do you decide what to do with a quiet evening at home?"),
    short("p1-hobby-materials", "hobbies", "routine", "Where do you get the materials or equipment you use for a hobby?"),
    short("p1-hobby-sharing", "hobbies", "choice", "Do you prefer showing other people what you make, or keeping it for yourself?"),
    short("p1-travel-arrival", "travel", "routine", "What do you normally do first when you arrive somewhere unfamiliar?"),
    short("p1-travel-return", "travel", "intention", "Which place nearby would you like to visit again, and what would you do there?"),
    short("p1-tech-reminders", "technology", "routine", "What kind of reminders do you set on a digital device?"),
    short("p1-tech-break", "technology", "choice", "When do you prefer to turn off notifications, and why?"),
    short("p1-community-quiet", "community", "enjoy", "What do you enjoy doing in a shared space near where you live?"),
    short("p1-community-hello", "community", "routine", "In what situations do you usually talk to people who live near you?"),
)


LINKED_SETS = (
    *linked("study", "learning-by-watching", "Describe something you learned by watching another person.",
            (
                ("What the skill was", ("skill", "learned", "learn")),
                ("Who showed you and where you were", ("showed", "teacher", "friend", "at work", "at home")),
                ("What you tried the first time", ("first time", "first attempt", "tried", "practised", "practiced")),
                ("Explain what helped you remember it.", ("remember", "repeated", "because", "afterwards")),
            ), (
                ("How do demonstration and written instructions suit different kinds of skills?", "compare"),
                ("Why might someone who understands a skill still find it hard to teach it?", "cause"),
                ("What could workplaces do to make informal learning accessible to new staff?", "proposal"),
            )),
    *linked("life", "changing-a-routine", "Describe a small change that made a normal day easier for you.",
            (
                ("What your routine was like before", ("used to", "before", "normally", "routine")),
                ("What you changed", ("changed", "started", "stopped", "instead")),
                ("When you first noticed the difference", ("noticed", "first", "after", "week")),
                ("Explain whether you would keep the change.", ("keep", "continue", "because", "would")),
            ), (
                ("What makes a convenient change helpful for one household and difficult for another?", "compare"),
                ("Why do people keep some routines even when there are faster alternatives?", "cause"),
                ("How might employers support people who have irregular schedules?", "proposal"),
            )),
    *linked("hobbies", "making-something-useful", "Describe something useful you made or repaired in your free time.",
            (
                ("What it was and who used it", ("made", "repaired", "fixed", "used")),
                ("Which materials or tools you used", ("tools", "materials", "wood", "paper", "glue")),
                ("What went differently from your plan", ("planned", "expected", "problem", "different")),
                ("Explain what you would do on a second attempt.", ("next time", "again", "improve", "would")),
            ), (
                ("What can a shared workshop offer that learning at home cannot easily provide?", "compare"),
                ("Why might repairing a familiar object matter even if replacement is cheaper?", "cause"),
                ("How could a local workshop balance safety and access for beginners?", "proposal"),
            )),
    *linked("travel", "unplanned-stop", "Describe an unplanned stop you made during a trip.",
            (
                ("Where you were going", ("trip", "travel", "on my way", "heading")),
                ("What made you change your plan", ("changed", "stopped", "saw", "decided")),
                ("What you did at the stop", ("visited", "walked", "met", "bought", "spent")),
                ("Explain what the stop added to the trip.", ("remember", "made", "because", "unexpected")),
            ), (
                ("How does exploring without a fixed schedule affect different travellers?", "compare"),
                ("Why do recommendations sometimes concentrate visitors in only a few places?", "cause"),
                ("What could a town do to encourage visitors to explore beyond its busiest street?", "proposal"),
            )),
    *linked("technology", "helpful-device", "Describe a digital tool that solved a small problem for you.",
            (
                ("What problem you had", ("problem", "difficult", "couldn't", "forgot")),
                ("Which tool you chose", ("app", "tool", "device", "phone", "software")),
                ("How you used it", ("used", "set", "recorded", "clicked", "shared")),
                ("Explain when you would choose a different solution.", ("instead", "if", "different", "would")),
            ), (
                ("When does a digital reminder help more than a written note, and when does it help less?", "compare"),
                ("Why can a useful digital tool still be difficult for someone to adopt?", "cause"),
                ("What should designers do to make a public digital service usable with a poor connection?", "proposal"),
            )),
    *linked("community", "shared-place", "Describe a shared place in your area that you would like to improve.",
            (
                ("Where the place is and who uses it", ("near", "park", "library", "families", "neighbours", "neighbors")),
                ("What people can do there now", ("currently", "now", "people", "can")),
                ("What one change you would make", ("change", "add", "build", "replace", "improve")),
                ("Explain who would benefit and why.", ("benefit", "help", "because", "easier")),
            ), (
                ("How can the same public space serve people who want quiet and people who want to meet?", "compare"),
                ("Why do some useful public spaces get fewer visitors than planners expected?", "cause"),
                ("How could residents help decide which local improvements deserve funding first?", "proposal"),
            )),
)

LEGACY_PROMPTS = tuple(short(*row, version=LEGACY_VERSION) for row in LEGACY)
CATALOGUE = (*LEGACY_PROMPTS, *ORIGINAL_PART_ONE, *LINKED_SETS)
BY_VERSION = {(prompt["id"], prompt["version"]): prompt for prompt in CATALOGUE}
