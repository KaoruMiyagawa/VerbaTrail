"""Original, versioned scripts and question rubrics for Learn Listening L2.

Each evidence range references inclusive zero-based turns in the published recording.
Only explicitly heard wrong answers can trigger a distractor or qualifier path.
"""

from app.content.listening_tutorial import Item

AUDIO_VERSION = "listening-l2-v1"
RULE_VERSION = "listening-mixed-items-v1"
VOICE_REVISION = "2f358b6a560e3a913ebf509b2f3344f20b367f94"


def choice(prompt, options, answer, explanation, turns, *, focus="detail", contrasts=(),
           kind="single_choice"):
    return {
        "prompt": prompt, "kind": kind, "options": options, "answer": answer,
        "explanation": explanation, "turns": turns, "focus": focus, "contrasts": contrasts,
    }


def multiple(prompt, options, answer, explanation, turns, *, focus="detail", contrasts=()):
    return choice(prompt, options, answer, explanation, turns, focus=focus,
                  contrasts=contrasts, kind="multi_select") | {"select_count": len(answer)}


def fill(prompt, answer, explanation, turns, *, max_words, variants=(), row=None, contrasts=()):
    return {
        "prompt": prompt, "kind": "table_fill" if row else "sentence_fill",
        "options": (), "answer": answer, "explanation": explanation, "turns": turns,
        "max_words": max_words, "variants": variants, "table_row": row, "contrasts": contrasts,
    }


def matching(group, subject, options, answer, explanation, turns):
    return choice(f"{group} — {subject}", options, answer, explanation, turns,
                  focus="paraphrase", kind="matching")


CAMPUS_OPTIONS = ("Measure water levels", "Record visitor comments", "Photograph new growth", "Label storage trays")
CENTRE_OPTIONS = ("Borrow equipment", "Find a quiet place to read", "Join a group class", "Leave a bicycle")

MATERIALS = (
    {
        "id": "saturday-repair-market", "category": "daily_life",
        "title": "Saturday at the repair market",
        "scenario": "Two neighbours plan a visit to a weekend repair market.",
        "turns": (
            ("ljspeech", 1.03, "Are you still taking your lamp to the repair market on Saturday? I can walk there with you."),
            ("joe", 0.98, "Yes. I thought it was at the train station, but that's where the fruit market is. The repair stalls are in the old fire station's courtyard."),
            ("ljspeech", 1.03, "Right. Bring the lamp and a photo of its plug. The volunteers said they'll have every tool they need, and they'll give us a bag for loose pieces."),
            ("joe", 0.98, "Great. The organiser said there are blue tags for things that need an electrical check. Small paper labels are for clothes and books."),
            ("ljspeech", 1.03, "If the courtyard fills up, we can leave the lamp at the collection desk. Let's meet at the bridge first, so neither of us has to wait by the busy entrance."),
        ),
        "questions": (
            choice("Where are the repair stalls?", ("At the train station", "In the old fire station's courtyard", "By the bridge"),
                   "In the old fire station's courtyard", "The station is for the fruit market. The repair stalls are in the courtyard.",
                   (1, 1), contrasts=("At the train station",)),
            multiple("What should the neighbours bring?", ("The lamp", "A photo of its plug", "Their own tools", "A bag for loose pieces"),
                     ("The lamp", "A photo of its plug"), "The volunteers supply tools and bags. Visitors bring the lamp and a photo.",
                     (2, 2), focus="qualifier", contrasts=("Their own tools", "A bag for loose pieces")),
            fill("Complete the repair-market table.", "blue tags", "Blue tags identify items needing an electrical check. Paper labels serve a different purpose.",
                 (3, 3), max_words=2, variants=("blue tag",), row=("Electrical check", "Identifier"),
                 contrasts=("paper labels", "paper label")),
            fill("Before going to the market, the neighbours will meet at the ____.", "bridge",
                 "They arrange to meet at the bridge, away from the entrance.", (4, 4), max_words=1, contrasts=("entrance",)),
        ),
    },
    {
        "id": "cycle-service-booking", "category": "phone_booking",
        "title": "Booking a bicycle service",
        "scenario": "A caller confirms the date, drop-off details and contact preferences with a repair shop.",
        "turns": (
            ("cori", 1.17, "Hello, Riverside Cycles. How can I help?"),
            ("joe", 1.12, "I'd like a basic service. I wrote down Friday, but I now have to use the bike then. Do you have Saturday free?"),
            ("cori", 1.17, "Yes, Saturday is fine. I've reserved the half past nine slot. The team starts work at nine, but there are no drop-offs until half past."),
            ("joe", 1.12, "I'll use the main door then, unless you'd rather I go round the back."),
            ("cori", 1.17, "Use the side gate, please. Keep the main door clear. Bring the lock key and leave a phone number when you arrive. We can look up the receipt, and a helmet isn't needed."),
            ("joe", 1.12, "Could you text me when the bike is ready? I can read messages at work, but I can't usually answer calls."),
            ("cori", 1.17, "Of course. I'll mark text message as your collection alert."),
        ),
        "questions": (
            fill("Complete the booking table.", "Saturday", "The caller rules out Friday and the shop confirms Saturday.",
                 (1, 2), max_words=1, variants=("Sat",), row=("Service day", "Confirmed day"), contrasts=("Friday", "Fri")),
            fill("Complete the booking table.", "9:30", "The drop-off is half past nine. The staff start at nine.",
                 (2, 2), max_words=3, variants=("half past nine", "9:30 am", "nine thirty"),
                 row=("Drop-off", "Confirmed time"), contrasts=("9:00", "nine", "9 am")),
            fill("The cyclist should bring the bike through the ____.", "side gate", "The shop requests the side gate and keeps the main door clear.",
                 (3, 4), max_words=2, variants=("side-gate",), contrasts=("main door",)),
            multiple("What does the shop ask the caller to provide at drop-off?",
                     ("The lock key", "A phone number", "A helmet", "A receipt"), ("The lock key", "A phone number"),
                     "The shop asks for the key and a number. The helmet and receipt are unnecessary.",
                     (4, 4), focus="qualifier", contrasts=("A helmet", "A receipt")),
            choice("How will the caller hear that the bicycle is ready?", ("An email", "A text message", "A phone call"),
                   "A text message", "The caller can read messages at work and requests a text instead of a call.",
                   (5, 6), focus="qualifier", contrasts=("A phone call",)),
        ),
    },
    {
        "id": "campus-rain-garden", "category": "campus_discussion",
        "title": "Planning the rain garden survey",
        "scenario": "Two classmates divide the work for a small campus field study.",
        "turns": (
            ("ljspeech", 0.94, "We need to agree on the point of the study before we split the jobs. Are we still trying to count the birds?"),
            ("cori", 0.99, "That was our first idea. This time we want to find out how quickly rain drains away after a storm. Let's check the garden on Tuesday and Thursday, before the grounds team arrives on Friday."),
            ("ljspeech", 0.94, "I can take a ruler and note the depth of the water. We'll need someone to ask people passing by what they've noticed."),
            ("cori", 0.99, "I'll do the interviews and write down their remarks. Noor can take pictures of the shoots. She's documenting how the plants are developing, so she won't need the tray labels."),
            ("ljspeech", 0.94, "What should we do if it's dry? We still need to show we visited each marked spot."),
            ("cori", 0.99, "Let's make a sketch map and add a tick for every spot we get to. That's something we can hand in with the notes."),
        ),
        "questions": (
            choice("What is the main goal of the study?", ("To count birds", "To measure how quickly rain drains", "To identify garden plants"),
                   "To measure how quickly rain drains", "Counting birds was the first idea. The survey now measures how fast water drains.",
                   (0, 1), contrasts=("To count birds",)),
            multiple("On which days will the students survey the garden?", ("Tuesday", "Thursday", "Friday", "Monday"),
                     ("Tuesday", "Thursday"), "The survey takes place on Tuesday and Thursday. Friday is when the grounds team arrives.",
                     (1, 1), contrasts=("Friday",)),
            matching("Match each person to a task", "The student with the ruler", CAMPUS_OPTIONS, "Measure water levels",
                     "Noting the depth with a ruler means measuring the water level.", (2, 2)),
            matching("Match each person to a task", "The student doing interviews", CAMPUS_OPTIONS, "Record visitor comments",
                     "Writing down interview remarks means recording visitors' comments.", (2, 3)),
            matching("Match each person to a task", "Noor", CAMPUS_OPTIONS, "Photograph new growth",
                     "The shoots Noor will photograph are new plant growth.", (3, 3)),
            fill("The students will tick each visited spot on a ____.", "sketch map",
                 "They will record each visited spot on a sketch map and hand it in alongside the notes.",
                 (4, 5), max_words=2, variants=("sketch-map",), contrasts=("notes",)),
        ),
    },
    {
        "id": "harbour-community-centre", "category": "public_venue",
        "title": "A welcome tour of Harbour Centre",
        "scenario": "A guide explains where to go and which facilities are available to visitors.",
        "turns": (
            ("joe", 1.12, "Welcome to Harbour Centre. The artwork by the front door is for everyone to enjoy, but please start at reception if you'd like to use the facilities. You'll get a visitor pass, even if you've already paid for a class."),
            ("joe", 1.12, "The Boat Room used to be a classroom. These days it's where you can pick up binoculars or sports gear and return them after your visit."),
            ("joe", 1.12, "The Lantern Room is upstairs. There aren't any organised activities in there. It's set aside for visitors who want to get away from the noise and spend some time with a book."),
            ("joe", 1.12, "If you want to take a workshop, go back down to the studio. Bicycles should stay outside in the covered racks."),
            ("joe", 1.12, "One last thing: full-size backpacks go in lockers. The lockers beside reception are for staff. Visitors should use the lockers next to the café."),
        ),
        "questions": (
            choice("What should visitors collect before using the facilities?", ("A visitor pass", "A class timetable", "A gallery ticket"),
                   "A visitor pass", "Reception gives each visitor a pass, including people who have paid for a class.",
                   (0, 0)),
            matching("Match each room to a use", "Boat Room", CENTRE_OPTIONS, "Borrow equipment",
                     "Picking up gear and returning it is borrowing equipment. The room used to hold classes.",
                     (1, 1)) | {"contrasts": ("Join a group class",)},
            matching("Match each room to a use", "Lantern Room", CENTRE_OPTIONS, "Find a quiet place to read",
                     "The room is set aside for time with a book away from noise.", (2, 2)),
            fill("Complete the visitor-facilities table.", "café", "Visitors use the lockers by the café. Reception lockers are for staff.",
                 (4, 4), max_words=1, variants=("cafe",), row=("Visitor lockers", "Next to"),
                 contrasts=("reception",)),
        ),
    },
    {
        "id": "urban-night-temperatures", "category": "academic_lecture",
        "title": "Why city streets stay warm at night",
        "scenario": "A lecturer explains a field study of overnight temperatures on two city streets.",
        "turns": (
            ("cori", 0.96, "Today's question is why a city street can stay warm after sunset. Traffic releases heat, but our study focused on something else: the way street surfaces store daytime heat and slowly release it after dark."),
            ("cori", 0.96, "We chose two streets with similar traffic. On each street we placed sensors where they would avoid direct sunshine in the afternoon and where air could move freely. We kept them away from outdoor fans."),
            ("cori", 0.96, "The shaded street was cooler at midday. But our team chose midnight as the main comparison time because we wanted to focus on warmth that remained long after sunset."),
            ("cori", 0.96, "We excluded one night from the comparison because of heavy rain. A light breeze was forecast earlier in the week, but that wasn't a reason to remove any readings."),
            ("cori", 0.96, "Our results suggest trees may help reduce heat exposure. Still, we only compared two streets, and their buildings differed. We need a larger study to separate the effects of the trees and the buildings."),
        ),
        "questions": (
            choice("What process was the study designed to examine?",
                   ("Heat released by traffic", "Streets storing and releasing heat", "Wind moving between buildings"),
                   "Streets storing and releasing heat", "Traffic is mentioned, but the study focuses on surfaces releasing stored daytime heat.",
                   (0, 0), contrasts=("Heat released by traffic",)),
            multiple("What conditions did the researchers look for when placing sensors?",
                     ("Protection from direct sunlight", "Free movement of air", "A position beside an outdoor fan", "Room for a rain gauge"),
                     ("Protection from direct sunlight", "Free movement of air"),
                     "Sensors avoided direct sunshine and needed freely moving air. Outdoor fans were deliberately avoided.",
                     (1, 1), focus="paraphrase", contrasts=("A position beside an outdoor fan",)),
            fill("Complete the temperature-study table.", "midnight", "Midday is mentioned, but midnight is the main comparison time.",
                 (2, 2), max_words=2, variants=("12am", "12 am", "00:00", "12:00 am"), row=("Main comparison", "Time"),
                 contrasts=("midday", "noon")),
            fill("The researchers excluded one night because of ____.", "heavy rain",
                 "Heavy rain caused the exclusion. A forecast of a light breeze did not affect the records.",
                 (3, 3), max_words=2, contrasts=("light breeze", "breeze")),
            choice("Why does the lecturer propose a larger study?",
                   ("To test whether the results apply in heavy rain", "To distinguish the influence of trees and buildings",
                    "To measure whether traffic levels fell"), "To distinguish the influence of trees and buildings",
                   "The two streets had different buildings. More sites are needed to separate the effects of buildings and trees.",
                   (4, 4), focus="paraphrase"),
        ),
    },
)


def transfer(item_id, speaker, scenario, transcript, question, options, correct, explanation):
    return speaker, Item(f"transfer-{item_id}", scenario, transcript, question, options, correct,
                         explanation, AUDIO_VERSION)


TRANSFER_RECORDINGS = {
    "detail": (
        transfer("planetarium", "cori", "天文馆集合",
                 "The planetarium tour starts at a quarter to six. Please meet the guide downstairs ten minutes before the start.",
                 "When does the tour start?", ("5:45", "5:15", "5:35"), 0,
                 "A quarter to six 是五点四十五分。提前十分钟是集合要求，题目问的是开始时间。"),
        transfer("parking-permit", "joe", "停车证发放",
                 "Your permit lets you use bay eighteen. If the space is occupied, press the button at the entrance and tell us the bay number.",
                 "Which bay does the permit cover?", ("Bay 80", "Bay 8", "Bay 18"), 2,
                 "Eighteen 的尾音带重音。题目要求核对 permit 对应的车位编号。"),
    ),
    "paraphrase": (
        transfer("seed-bank", "ljspeech", "社区种子库",
                 "Take only what you will sow this month. We keep some packets back so people who visit later still have a choice.",
                 "Why are some packets kept back?", ("To exchange them for new seeds", "To save some for later visitors", "To check how well they grow"), 1,
                 "Keep some packets back 和 save some 表达了留出一部分的同一含义。"),
        transfer("trail-update", "cori", "步道公告",
                 "The path beside the stream is no longer under water. You can cross there again without taking the longer route over the hill.",
                 "What can walkers do now?", ("Use the shorter route by the stream", "Follow a newly built path", "Cross only at the top of the hill"), 0,
                 "Without taking the longer route 表明沿溪的路线较短，并且已经恢复通行。"),
    ),
    "distractor": (
        transfer("flower-order", "ljspeech", "花店订单",
                 "I first wrote down yellow tulips for Saturday. The customer phoned again and asked for white carnations. Saturday is still right.",
                 "Which flowers should the shop prepare?", ("Yellow tulips", "Yellow carnations", "White carnations"), 2,
                 "第一次记录是黄色郁金香。第二次电话修改了花的品种和颜色，日期维持原样。"),
        transfer("rehearsal-room", "joe", "剧团排练通知",
                 "Last week we rehearsed in the music room. That room is booked tomorrow, so the cast should go to the small hall instead.",
                 "Where is tomorrow's rehearsal?", ("The music room", "The small hall", "The main theatre"), 1,
                 "Music room 是上周的地点。Instead 引出的 small hall 才是明天的安排。"),
    ),
    "qualifier": (
        transfer("glass-workshop", "cori", "玻璃工坊",
                 "Visitors can enter the glass studio only with a guide. You do not need a guide for the display by the entrance.",
                 "When can a visitor enter the studio?", ("Only with a guide", "As soon as the display opens", "At any time during a visit"), 0,
                 "Only with a guide 限定的是工坊入口。门口的展示区有另一套规则。"),
        transfer("winter-ferry", "joe", "冬季渡轮",
                 "On winter Sundays the ferry stops at West Pier only if passengers ask before departure. On other days it stops there every trip.",
                 "How can a Sunday passenger get off at West Pier in winter?", ("Wait for the usual stop", "Tell the crew before departure", "Ask as the ferry approaches the pier"), 1,
                 "Only if 与 before departure 共同限定了冬季周日的停靠条件。"),
    ),
}
L2_TRANSFERS = {skill: tuple(item for _, item in recordings) for skill, recordings in TRANSFER_RECORDINGS.items()}
L2_TRANSFER_ITEMS = {item.id: item for items in L2_TRANSFERS.values() for item in items}
