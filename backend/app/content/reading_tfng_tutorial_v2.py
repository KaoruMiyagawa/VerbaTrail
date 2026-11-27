"""Authored TFNG contrasts, practice and fresh transfer material for R1.3."""

from dataclasses import dataclass

from app.content.reading_tfng_tutorial import BOUNDARY, INFERENCE, TutorialQuestion

VERSION = "reading-article-tfng-v2"
PARAPHRASE = "paraphrase_recognition"
SCOPE = "qualifier_scope"
LOCATION = "passage_location"


@dataclass(frozen=True)
class Branch:
    code: str
    hypothesis: str
    option: str


@dataclass(frozen=True)
class Scenario:
    probe: TutorialQuestion
    branches: dict[str, Branch]


def scenario(name, material, statement, quote, first, second, check, explanation, *, answer_index):
    options = [first.option, second.option, "I am not sure what I would use to decide."]
    options.insert(answer_index, check)
    choices = tuple(zip("abcd", options, strict=True))
    answer_id = "abcd"[answer_index]
    first_id, second_id = (key for key, text in choices if text in (first.option, second.option))
    return Scenario(
        TutorialQuestion(
            name, "followup", material,
            f"{statement} Which explanation best matches how you would judge this statement?",
            quote, answer_id, explanation, choices,
        ),
        {first_id: first, second_id: second},
    )


SCENARIOS = {
    ("false", "true"): scenario(
        "v2-probe-bridge", "The new footbridge is reserved for people travelling on foot.",
        "Pedestrians can use the new footbridge.", "The new footbridge is reserved for people travelling on foot.",
        Branch(PARAPHRASE, "可能把原文与题干的同义改写读成了相反意思。",
               "False. 'Pedestrians' and 'people travelling on foot' refer to different groups."),
        Branch(SCOPE, "可能把原文的限定条件用在了错误的人群上。",
               "False. The word 'reserved' means pedestrians are excluded."),
        "True. Pedestrians are the group the bridge is reserved for.",
        "People travelling on foot are pedestrians. The restriction applies to other users.", answer_index=1,
    ),
    ("not_given", "true"): scenario(
        "v2-probe-audio-map",
        "The visitor map can be collected from reception. The audio guide is available in French.",
        "Visitors can listen to the audio guide in French.", "The audio guide is available in French.",
        Branch(PARAPHRASE, "可能读到了相关句子，但没有认出同义表达提供了支持。",
               "Not Given. 'Available in French' does not use the words 'listen in French'."),
        Branch(LOCATION, "可能只核对了相邻对象的信息，没有找到对应句子。",
               "Not Given. I looked at the sentence about the visitor map and did not see an audio language there."),
        "True. The sentence about the guide states its language.",
        "The second sentence supplies the language of the audio guide. The map sentence concerns a different object.", answer_index=2,
    ),
    ("true", "false"): scenario(
        "v2-probe-sessions",
        "The science centre admits visitors without booking in the morning. Advance bookings are required for every evening session.",
        "Visitors can attend an evening session without booking.",
        "Advance bookings are required for every evening session.",
        Branch(INFERENCE, "可能把相似情境的做法推到了原文明确另有规定的情境。",
               "True. I assumed the morning policy would also apply in the evening."),
        Branch(SCOPE, "可能看见了两个时段，却忽略了晚间规定中的强制限定。",
               "True. I read the evening rule as a recommendation, so I thought booking could be skipped."),
        "False. The centre requires advance booking for evening sessions.",
        "The walk-in policy applies in the morning. 'Required' makes a booking compulsory in the evening.", answer_index=0,
    ),
    ("not_given", "false"): scenario(
        "v2-probe-storage",
        "The north hall has lockers for coats. Bicycles must be left outside and may not be brought into the hall.",
        "Visitors are allowed to bring bicycles into the north hall.",
        "Bicycles must be left outside and may not be brought into the hall.",
        Branch(BOUNDARY, "可能读到了否定用语，却没有把明确反证识别为 False。",
               "Not Given. There is no sentence granting permission, so I treated it as unstated."),
        Branch(LOCATION, "可能停在相关段落的另一句，漏读了直接否定题干的句子。",
               "Not Given. I stopped at the information about coat lockers and found nothing about bicycles there."),
        "False. The passage explicitly prohibits bringing bicycles inside.",
        "The second sentence directly rules out indoor bicycle access. It gives negative evidence rather than leaving access unstated.", answer_index=2,
    ),
    ("true", "not_given"): scenario(
        "v2-probe-orchard",
        "The orchard opens to visitors on Saturday. Staff lead a short tour at noon.",
        "The Saturday tour is free.", "Staff lead a short tour at noon.",
        Branch(INFERENCE, "可能把常见做法或背景知识当成文章事实。",
               "True. Similar orchard tours are often free."),
        Branch(SCOPE, "可能把开放时间、活动安排等已给出的信息误当成对费用的说明。",
               "True. The notice gives the time and says staff lead it, so I took the absence of a price to mean there is no charge."),
        "Not Given. The passage states when the tour happens, with no information about the cost.",
        "Timing and the identity of the guide are stated. The passage neither states nor rules out a fee.", answer_index=1,
    ),
    ("false", "not_given"): scenario(
        "v2-probe-sculpture",
        "The sculpture trail has six outdoor stops. An illustrated guide is sold at the entrance.",
        "Admission to the sculpture trail includes the illustrated guide.",
        "An illustrated guide is sold at the entrance.",
        Branch(BOUNDARY, "可能把原文未说明的事项当成了明确反证。",
               "False. The passage does not say that the admission price includes a guide."),
        Branch(INFERENCE, "可能根据常见收费安排补出了原文没有说的排除规则。",
               "False. Guides offered for sale are usually charged separately, so admission must exclude it."),
        "Not Given. The guide is sold, but the passage says nothing about what admission includes.",
        "The guide can be purchased. The text never states what admission includes; it could be sold both on its own and in a package.", answer_index=0,
    ),
}


PRACTICE = {
    PARAPHRASE: TutorialQuestion(
        "v2-practice-refill", "practice",
        "At the refill station, customers may use a container they have brought themselves.",
        "Customers can refill their own containers.",
        "customers may use a container they have brought themselves", "true",
        "'Their own containers' restates 'a container they have brought themselves'. The permission is unchanged.",
    ),
    SCOPE: TutorialQuestion(
        "v2-practice-passes", "practice",
        "A weekly parking pass covers the east car park on weekdays. It is not valid there on Saturdays or Sundays.",
        "A weekly pass can be used in the east car park on Sundays.",
        "It is not valid there on Saturdays or Sundays.", "false",
        "The pass is limited to weekdays. Sunday use is explicitly excluded.",
    ),
    LOCATION: TutorialQuestion(
        "v2-practice-canal", "practice",
        "The canal path reopens on Monday. The footpath through the orchard remains closed until Thursday.",
        "Walkers can enter the orchard footpath on Monday.",
        "The footpath through the orchard remains closed until Thursday.", "false",
        "Locate the sentence about the orchard, rather than the canal. The orchard path is still closed on Monday.",
    ),
    INFERENCE: TutorialQuestion(
        "v2-practice-repair", "practice",
        "The repair café lends hand tools at the worktables. It publishes a list of tools online before each session.",
        "Visitors must leave a deposit before borrowing a tool.",
        "The repair café lends hand tools at the worktables.", "not_given",
        "The passage describes lending and the tool list. A deposit is possible, but the notice does not specify one.",
    ),
    BOUNDARY: TutorialQuestion(
        "v2-practice-costume", "practice",
        "Audience members may borrow costume headsets. Only staff are permitted to go backstage.",
        "An audience member may go backstage to return a headset.",
        "Only staff are permitted to go backstage.", "false",
        "The headset return procedure is unspecified, but the claim about access is explicitly contradicted.",
    ),
    None: TutorialQuestion(
        "v2-practice-map", "practice",
        "The hill trail map marks drinking fountains and shaded benches. It can be downloaded before the walk.",
        "The map identifies sources of drinking water on the hill trail.",
        "The hill trail map marks drinking fountains and shaded benches.", "true",
        "The map marks drinking fountains, which are sources of drinking water. No outside assumption is needed.",
    ),
}


TRANSFER_CATALOG = (
    ((PARAPHRASE, LOCATION, None), TutorialQuestion(
        "v2-transfer-tiles", "transfer",
        "In the ceramics studio, unfinished clay pieces must be left to lose moisture at room temperature. Glazed tiles go on the drying rack beside the kiln.",
        "Unfinished clay pieces are dried without added heat.",
        "unfinished clay pieces must be left to lose moisture at room temperature", "true",
        "Room temperature signals no added heat in this instruction. The drying rack applies to a different group of items.",
    )),
    ((PARAPHRASE, SCOPE), TutorialQuestion(
        "v2-transfer-courier", "transfer",
        "The courier hands fragile parcels directly to the named recipient. Standard parcels can be left outside the door.",
        "A fragile parcel may be left unattended outside the door.",
        "The courier hands fragile parcels directly to the named recipient.", "false",
        "Direct delivery to a person excludes leaving a fragile parcel unattended. The permission to leave parcels applies only to standard parcels.",
    )),
    ((INFERENCE, BOUNDARY, None), TutorialQuestion(
        "v2-transfer-reed-braids", "transfer",
        "The craft guild stores samples of braided reeds in a dry cabinet. Its monthly newsletter features some of the samples.",
        "The guild charges members to view the samples.",
        "The craft guild stores samples of braided reeds in a dry cabinet.", "not_given",
        "The information on storage and publicity gives neither a price nor a statement that viewing is free.",
    )),
    ((SCOPE, LOCATION, None), TutorialQuestion(
        "v2-transfer-score", "transfer",
        "Visitors may consult printed scores in the music archive on Tuesdays. Handwritten scores are available only to registered researchers.",
        "Any visitor can consult a handwritten score on Tuesday.",
        "Handwritten scores are available only to registered researchers.", "false",
        "The Tuesday permission applies to printed scores. Handwritten scores are explicitly restricted to registered researchers.",
    )),
    ((INFERENCE, SCOPE), TutorialQuestion(
        "v2-transfer-lavender", "transfer",
        "The nursery usually ships plants in cardboard trays. For the lavender order, the notice requires reusable crates instead.",
        "The nursery will ship the lavender order in cardboard trays.",
        "For the lavender order, the notice requires reusable crates instead.", "false",
        "The usual rule is overridden for this order. Reusable crates are specified instead of cardboard trays.",
    )),
    ((LOCATION, BOUNDARY), TutorialQuestion(
        "v2-transfer-beacons", "transfer",
        "The blue survey marker identifies the deepest point of the lake. The white marker shows where the water samples are collected.",
        "The survey team collects water samples at the white marker.",
        "The white marker shows where the water samples are collected.", "true",
        "The white marker is explicitly tied to water sampling. The deepest point is a different location.",
    )),
    ((PARAPHRASE, INFERENCE), TutorialQuestion(
        "v2-transfer-type", "transfer",
        "The printer keeps movable type in trays grouped by character. New volunteers learn how to return pieces to the correct compartments.",
        "The type used by the printer was made locally.",
        "The printer keeps movable type in trays grouped by character.", "not_given",
        "Neither the storage method nor the volunteer training provides information about where the type was made.",
    )),
    ((BOUNDARY, SCOPE, None), TutorialQuestion(
        "v2-transfer-dive", "transfer",
        "The diving centre requires beginners to stay with a qualified instructor. Experienced divers may use the marked area without an instructor.",
        "A beginner can dive alone in the marked area.",
        "The diving centre requires beginners to stay with a qualified instructor.", "false",
        "The supervision requirement applies to beginners. The exception is for experienced divers.",
    )),
    ((LOCATION, INFERENCE), TutorialQuestion(
        "v2-transfer-glass", "transfer",
        "The display case near the entrance holds coloured glass cups. The rear cabinet contains clear bottles from the same collection.",
        "The clear bottles were made more recently than the coloured cups.",
        "The rear cabinet contains clear bottles from the same collection.", "not_given",
        "The sentences identify the objects and their locations. Neither gives a production date or age comparison.",
    )),
    ((PARAPHRASE, LOCATION, None), TutorialQuestion(
        "v2-transfer-drum", "transfer",
        "The drum workshop accepts a maximum of eight participants. A separate demonstration in the foyer is open to everyone.",
        "No more than eight people can take part in the workshop.",
        "The drum workshop accepts a maximum of eight participants.", "true",
        "'No more than eight' restates 'a maximum of eight'. The public demonstration is a separate event.",
    )),
    ((SCOPE, BOUNDARY, INFERENCE), TutorialQuestion(
        "v2-transfer-badges", "transfer",
        "The walking festival provides route badges to all volunteers who finish a training session. Participants are asked to carry the printed route sheet.",
        "Participants receive a route badge when they finish a walk.",
        "Participants are asked to carry the printed route sheet.", "not_given",
        "Badge eligibility is specified for trained volunteers. The passage does not say whether walk participants receive badges.",
    )),
)
