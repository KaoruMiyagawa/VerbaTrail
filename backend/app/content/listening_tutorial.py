"""Versioned teaching content for the original study-skills listening lesson."""

from dataclasses import dataclass


VERSION = "listening-tutorial-v1"
SKILLS = {
    "detail": "关键句精听",
    "paraphrase": "同义替换辨析",
    "distractor": "干扰项排除",
    "qualifier": "转折及限定信息识别",
}
HYPOTHESES = {
    "detail": "可能漏听了关键细节，或没有分清相近的数字、地点或时间。",
    "paraphrase": "可能听到了说话人的表达，但没有把它和选项的改写对应起来。",
    "distractor": "可能记住了音频里听到、但不回答当前问题的信息。",
    "qualifier": "可能听到了信息本身，但忽略了否定、转折或适用条件。",
}
REPORTS = {
    "detail": "我没听清需要核对的具体信息。",
    "paraphrase": "我听到了相关信息，但当时没认出选项里的同义表达。",
    "distractor": "我注意到了一个旧安排或其他细节，当时把它当成了答案。",
    "qualifier": "我听到了关键词，但当时没分清否定、变化或条件的作用。",
    "unsure": "重听后仍无法确定当时为什么选错。",
}


@dataclass(frozen=True)
class Probe:
    question: str
    candidates: tuple[str, ...]


PROBES = {
    1: Probe("重听房间安排。你是没分清房间号，记住了原来的房间，还是没听懂哪间已经不能使用？",
             ("detail", "distractor", "qualifier")),
    2: Probe("重听入口提示。你是没听清方位，还是听到了入口的说法却没和选项对应起来？",
             ("detail", "paraphrase")),
    3: Probe("重听开场时间。你是没分清相近的数字，还是听到了口语报时却没和数字写法对应起来？",
             ("detail", "paraphrase")),
    4: Probe("重听物品要求及后一句。你是漏听了要带的物品，记住了材料包，还是没分清自带和现场提供？",
             ("detail", "distractor", "qualifier")),
    5: Probe("重听发邮件的说明。你是没听清截止时间，还是听到了时间却没注意它只适用于不能参加的人？",
             ("detail", "qualifier")),
}


@dataclass(frozen=True)
class Item:
    id: str
    scenario: str
    transcript: str
    question: str
    options: tuple[str, str, str]
    correct_index: int
    explanation: str
    audio_version: str = VERSION

    @property
    def audio_url(self) -> str:
        return f"/audio/listening/{self.audio_version}/{self.id}.mp3"

    def public(self, answer: int | None = None) -> dict:
        result = {"id": self.id, "scenario": self.scenario, "question": self.question,
                  "options": self.options, "audio_url": self.audio_url}
        if answer is not None:
            result["feedback"] = {"selected_index": answer, "correct_index": self.correct_index,
                                  "is_correct": answer == self.correct_index, "transcript": self.transcript,
                                  "explanation": self.explanation}
        return result


PRACTICE = {
    "detail": Item("practice-detail", "体育馆储物柜",
                   "Your locker is number sixty, beside the water fountain. There are spare towels near the desk if you need one.",
                   "Which locker has been assigned?", ("Locker 16", "Locker 60", "Locker 6"), 1,
                   "听 number 后面的 sixty。Sixty 的重音靠前，和结尾重读的 sixteen 不同。"),
    "paraphrase": Item("practice-paraphrase", "图书馆书刊领取",
                       "We've put the magazine aside for you until Friday evening. Just give your surname at the counter when you come in.",
                       "What has the library done with the magazine?",
                       ("Sent it to another branch", "Taken it out of circulation", "Reserved a copy for the caller"), 2,
                       "Put aside for you 表示暂时保留给你，对应 reserved a copy。Until Friday evening 说明保留期限。"),
    "distractor": Item("practice-distractor", "步行团集合通知",
                       "The leaflet says to meet at the bridge. That's where the walk ends. For the start, please wait by the clock tower, across from the bus stop.",
                       "Where should walkers meet at the start?", ("The bridge", "The clock tower", "The bus stop"), 1,
                       "三个地点都听得到。Bridge 是终点，bus stop 是参照物，for the start 后的 clock tower 才是集合点。"),
    "qualifier": Item("practice-qualifier", "社区花园开放说明",
                      "Visitors are welcome without a booking on weekdays. At weekends, though, please reserve a place unless you're already a garden member.",
                      "Who needs to book a weekend visit?",
                      ("All visitors, including members", "Only garden members", "Visitors who are not members"), 2,
                      "Though 把周末规则与平日分开。Unless 引出会员例外，周末需要预约的是非会员访客。"),
}

TRANSFERS = {
    "detail": (
        Item("transfer-detail-parcel", "快递取件留言",
             "Your parcel is in the cabinet just inside the shop. Enter ninety on the keypad, then press the green button. The shop closes at seven.",
             "What number opens the cabinet?", ("19", "9", "90"), 2,
             "Enter 后的数字是 ninety。Seven 是关门时间，与柜门密码无关。"),
        Item("transfer-detail-canoe", "划艇码头广播",
             "The next canoe group will leave from bay thirteen, just beyond the ticket booth. The first trip takes about twenty minutes.",
             "Which bay should the canoe group use?", ("Bay 13", "Bay 30", "Bay 20"), 0,
             "Bay 后面是结尾重读的 thirteen。Twenty 指第一段行程的分钟数。"),
    ),
    "paraphrase": (
        Item("transfer-paraphrase-bike", "自行车维修通知",
             "We can lend you a bicycle for the day while yours is being fixed. There's no charge for that, but please bring it back before we close.",
             "What does the repair shop offer?", ("A free replacement bike for temporary use", "A discounted repair", "A free bike to keep"), 0,
             "Lend for the day 和 bring it back 说明只是临时使用，no charge 对应 free。"),
        Item("transfer-paraphrase-pantry", "社区食品站安排",
             "If you come towards the end of the afternoon, there should be fewer people waiting. Earlier, the line often stretches all the way to the gate.",
             "Why does the speaker suggest coming later?",
             ("There will be a wider choice of food", "The queue is likely to be shorter", "Volunteers can explain the rules in more detail"), 1,
             "Fewer people waiting 对应 a shorter queue；前一句谈的是人流，没有提到食品种类。"),
    ),
    "distractor": (
        Item("transfer-distractor-museum", "博物馆展览广播",
             "The glass gallery is closed this morning. The photographs are on display in the map room until noon, and the upstairs gallery still has the furniture collection.",
             "Where can visitors see the photographs this morning?",
             ("The glass gallery", "The map room", "The upstairs gallery"), 1,
             "On display in the map room 说的是照片。Glass gallery 关闭，upstairs gallery 陈列的是家具。"),
        Item("transfer-distractor-boat", "渡船码头广播",
             "The island ferry usually boards at pier two. Use pier four today while the ramp is repaired. Pier five is only for fishing boats.",
             "Which pier should island ferry passengers use today?", ("Pier 5", "Pier 2", "Pier 4"), 2,
             "Today 对应 pier four。Pier two 是通常安排，pier five 给渔船用。"),
    ),
    "qualifier": (
        Item("transfer-qualifier-pool", "游泳馆开放提醒",
             "The outdoor pool closes at six, but swimmers can stay until half past if they are taking the coached session. Spectators still need to leave at six.",
             "Who may remain at the outdoor pool after six?",
             ("Swimmers in the coached session", "Everyone already in the pool", "Spectators of the coached session"), 0,
             "If they are taking the coached session 限定了延时开放对象。Spectators 仍需六点离开。"),
        Item("transfer-qualifier-cinema", "社区影院票务通知",
             "You can pick up reserved tickets any time after four. If you haven't reserved, though, tickets will only go on sale at the door half an hour before the film.",
             "When can a visitor without a reservation buy a ticket?",
             ("Any time after four", "Half an hour before the film", "Only after the film has started"), 1,
             "If you haven't reserved 把第二条规则限定给未预约的观众。After four 只针对领取已预订的票。"),
    ),
}

ITEMS = {item.id: item for item in (*PRACTICE.values(), *(item for group in TRANSFERS.values() for item in group))}
