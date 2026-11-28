import type { CuePoint, DiscussionFocus, PromptKind, SpeakingPart, SpeakingTopic } from '../api/speaking';

export const SPEAKING_TUTOR_VERSION = 'speaking-tutor-s1-v1';

export type AudioRange = { start: number; end: number };
export type SpeechSegment = AudioRange & {
  text: string;
  confidence: 'recognized' | 'low' | 'unrecognized';
};
export type SpeechTranscript = {
  engine: string;
  model: string;
  processedAt: string;
  duration: number;
  segments: SpeechSegment[];
  pauses: AudioRange[];
  speechDetected: boolean;
};
export type SpeechStatus = { available: true } | { available: false; reason: string };
type SpeechBridge = {
  status(): Promise<SpeechStatus>;
  transcribe(audio: ArrayBuffer): Promise<SpeechTranscript | { error: string }>;
};

declare global {
  interface Window { verbaTrailSpeech?: SpeechBridge }
}

export type SpeechReview = {
  text: string;
  source: 'reviewed_model' | 'manual';
  segments?: string[];
  reviewedAt: string;
  partial: boolean;
};
export type TranscriptRecord = { original?: SpeechTranscript; review?: SpeechReview };
export type SpeakingTake = { id: string; blob: Blob; seconds: number; recordedAt: string };
export type TrainingTake = SpeakingTake & { transcript: TranscriptRecord };
export type SpeakingSkill = 'direct' | 'detail' | 'organization' | 'language' | 'delivery';
export type TutorPrompt = {
  id: string; text: string; kind: PromptKind; part?: SpeakingPart; topic?: SpeakingTopic;
  cues?: CuePoint[]; discussionFocus?: DiscussionFocus;
};
export type TutorRecord = {
  version: typeof SPEAKING_TUTOR_VERSION;
  revision: number;
  recordingId: string;
  learnerId: string;
  promptVersion: string;
  prompt: TutorPrompt;
  initial: TranscriptRecord;
  earlierReviews?: SpeechReview[];
  probe?: { skill: SpeakingSkill; answer: 'expression' | 'recognition' | 'unsure' };
  plan?: string;
  rehearsal?: TrainingTake;
  transfer?: { prompt: TutorPrompt; prepEndsAt?: number; take?: TrainingTake };
};

export const INITIAL_KIND: Record<string, PromptKind> = {
  'daily-routine': 'enjoy', 'study-place': 'place', 'hobby': 'intention',
};

export const SPEAKING_SKILLS: Record<SpeakingSkill, {
  name: string; probe: string; training: string;
}> = {
  direct: {
    name: '直接回应',
    probe: '回听开头。你当时说出了一个明确选择或立场吗？转写有没有漏掉这句核心回答？',
    training: '先用一句完整的话直接回答题目，再补充一句理由。写下核心句，然后对同一道题重新口述。',
  },
  detail: {
    name: '理由和具体例子',
    probe: '回听你给出的理由。你当时说过具体的人、地点、时间或事件吗？转写有没有漏掉这些细节？',
    training: '写下一条理由和一个亲历或具体情景，口述时说清这件事怎样支持你的回答。',
  },
  organization: {
    name: '表达组织',
    probe: '回听相邻两句。它们回应同一个观点吗？你当时说了连接两句的词，还是口述时跳过了这层关系？',
    training: '用「观点 → 理由 → 例子」列出三个要点，再口述一次。说明理由和例子的关系。',
  },
  language: {
    name: '词汇与语法',
    probe: '回听标出的用词或结构。它是你实际说的原词，还是识别错误？原词有没有让含义变得模糊？',
    training: '选一句需要澄清的表达，用能说清动作或对象的具体词，或修正影响意思的结构，再完整口述。',
  },
  delivery: {
    name: '停顿与重复',
    probe: '回听对应片段。你当时在找词、调整句子或有意停顿吗？如果看到重复，核对它是否真的说了两次。',
    training: '把答案分成两到三个短意群。写下各意群的关键词，重新口述时在意群之间自然停顿。',
  },
};

export type Observation = {
  skill: SpeakingSkill;
  status: 'candidate' | 'observed' | 'insufficient';
  detail: string;
  quote?: string;
  range?: AudioRange;
};

const leadSignals: Record<PromptKind, RegExp> = {
  enjoy: /\b(i (?:really |most )?(?:enjoy|like|love)|my (?:favorite|favourite))\b/i,
  place: /\b(i (?:usually |often )?study (?:in|at|on)|i prefer|my (?:favorite|favourite)|at home|in the library)\b/i,
  intention: /\b(i (?:would like|want|hope|plan)|i['’]d (?:like|love))\b/i,
  choice: /\b(i (?:would|prefer|choose|think|want)|i['’]d|my choice)\b/i,
  routine: /\b(i (?:usually|often|normally|always|tend to|keep|set|start|go|make|use)|my usual)\b/i,
  long_turn: /\b(i (?:would like to talk about|want to describe|learned|remember|chose|made|used)|i['’]d like to|the (?:time|place|person|skill)|one (?:time|thing))\b/i,
  discussion: /\b(i (?:think|would|believe)|it depends|one (?:reason|way)|a (?:benefit|drawback)|the (?:main|most))\b/i,
};
const specific = /\b(for example|for instance|last (?:week|month|year|night)|every (?:morning|evening)|\d+)\b/i;
const reason = /\b(because|since|so that|that helps|the reason)\b/i;
const connectors = /\b(first|then|finally|however|but|as a result|because|so that|for example|for instance)\b/i;
const sequence = /\b(first|to begin with|at the beginning|then|later|afterwards|eventually|finally|in the end|looking back)\b/i;
const analysisSignals: Record<DiscussionFocus, RegExp> = {
  compare: /\b(whereas|while|on the other hand|however|by contrast|compared (?:with|to)|unlike)\b/i,
  cause: /\b(because|since|this leads to|as a result|therefore|can cause|one reason)\b/i,
  proposal: /\b(should|could|would help|one option|another option|if|provided that|a drawback)\b/i,
};
const analysisLabels = { compare: '对比或取舍', cause: '原因或后果', proposal: '方案或适用条件' };
const languagePattern = /\b(i am agree|people is|he go|she go|i can to|more better|many informations|some stuff|things and things)\b/i;
const repeatPattern = /\b([a-z]+)(?:\s+|[,—-]\s*)\1\b/i;
const words = (line: string) => line.match(/[a-z]+(?:['’][a-z]+)?|\d+/gi) ?? [];
const excerpt = (value: string) => value.length > 180 ? value.slice(0, 177) + '…' : value;

export function skillForPrompt(prompt: TutorPrompt, skill: SpeakingSkill) {
  const base = SPEAKING_SKILLS[skill];
  if (prompt.part === 2) {
    if (skill === 'detail') return {
      name: '主题卡提示点', probe: '回听主题卡对应片段。这个提示点是口述时没有展开，还是识别漏掉了原话？',
      training: '为每条主题卡提示写一个关键词和一条具体事实。用自己的话把这些提示连成一次长回答。',
    };
    if (skill === 'organization') return {
      name: '长回答的组织', probe: '回听从背景到主要经历的过渡。你当时交代了事件顺序或把经历和结尾连接起来了吗？',
      training: '用「背景 → 经过 → 结果与感受」给长回答分段。为每一段准备一个转接句，然后按顺序重新口述。',
    };
    if (skill === 'direct') return {
      name: '交代主题', probe: '回听开头。听者当时能确定你要讲哪一次经历吗？识别结果有没有漏掉对象或背景？',
      training: '用两句话介绍所讲的对象和相关背景，然后用主题卡提示展开经历。',
    };
  }
  if (prompt.part === 3) {
    const aim = analysisLabels[prompt.discussionFocus ?? 'cause'];
    if (skill === 'detail' || skill === 'organization') return {
      name: skill === 'detail' ? '论证和影响' : '讨论结构',
      probe: '回听你的分析。你当时说出了' + aim + '并说明它如何支持观点吗？转写有没有漏掉关键关系？',
      training: '先给出立场，用一个理由支持它，再解释' + aim + '。最后说明在什么情况下你的判断会改变。',
    };
    if (skill === 'direct') return {
      name: '讨论立场', probe: '回听第一段。你明确回应了题目讨论的对象和范围吗？立场句有没有被漏转写？',
      training: '用一句话回应讨论范围，明确表态或提出适用条件，再用理由展开。',
    };
  }
  return base;
}

function wholePhrase(text: string, phrase: string) {
  const normalized = words(text).map(word => word.toLowerCase().replace(/’/g, "'")).join(' ');
  return (' ' + normalized + ' ').includes(' ' + phrase + ' ');
}

function partEvidence(prompt: TutorPrompt, lines: string[], observations: Observation[]): Observation[] {
  const [opening, detail, organization, ...shared] = observations;
  if (prompt.part === 2) {
    const cues = prompt.cues ?? [];
    const hints = cues.flatMap(cue => {
      const line = lines.find(sentence => cue.signals.some(signal => wholePhrase(sentence, signal)));
      return line ? [{ cue: cue.text, line }] : [];
    });
    const transitions = lines.filter(line => sequence.test(line));
    return [opening, {
      ...detail, status: !lines.length || !cues.length ? 'insufficient' : hints.length === cues.length ? 'observed' : 'candidate',
      detail: '定位到 ' + hints.length + '/' + cues.length + ' 个提示点的相关词组。回听核对各点是否有实际展开。',
      quote: hints.length ? hints.map(item => item.cue + ' — ' + excerpt(item.line)).join('\n') : detail.quote,
    }, {
      ...organization, status: transitions.length >= 2 ? 'observed' : lines.length >= 2 ? 'candidate' : 'insufficient',
      detail: transitions.length >= 2 ? '定位到多处时序提示，可复核背景、经过与结果的衔接。'
        : '还需核对长回答是否从背景过渡到经过和结果。',
      quote: transitions.length ? transitions.slice(0, 2).map(excerpt).join('\n') : organization.quote,
    }, ...shared];
  }
  if (prompt.part === 3) {
    const focus = prompt.discussionFocus ?? 'cause';
    const line = lines.find(sentence => analysisSignals[focus].test(sentence));
    const reasoning = lines.find(sentence => reason.test(sentence));
    const scope = lines.find(sentence => /\b(if|in some cases|depends|not always|for example)\b/i.test(sentence));
    return [opening, {
      ...detail, status: line ? 'observed' : lines.length ? 'candidate' : 'insufficient',
      detail: line ? '找到与' + analysisLabels[focus] + '有关的表达，回听核对它是否支持你的判断。'
        : '还需核对回答有没有说明' + analysisLabels[focus] + '。',
      quote: line ? excerpt(line) : detail.quote,
    }, {
      ...organization, status: reasoning && scope ? 'observed' : lines.length >= 2 ? 'candidate' : 'insufficient',
      detail: reasoning && scope ? '找到理由与例子或条件的线索，可核对论证是否完整。'
        : '回听立场、理由和例子或适用条件是否连成一条论证。',
      quote: reasoning || scope ? [...new Set([reasoning, scope].filter((item): item is string => !!item))].map(excerpt).join('\n')
        : organization.quote,
    }, ...shared];
  }
  return observations;
}

export function observeSpeech(prompt: TutorPrompt, transcript: TranscriptRecord): Observation[] {
  const review = transcript.review;
  const text = review?.text ?? '';
  const lines = text.split(/(?<=[.!?])\s+|\n+/).map(line => line.trim()).filter(Boolean);
  const first = lines[0] ?? '';
  const total = words(text).length;
  const direct = leadSignals[prompt.kind].test(first);
  const evidence = lines.find(line => specific.test(line));
  const hasReason = lines.find(line => reason.test(line));
  const join = lines.find(line => connectors.test(line));
  const language = lines.find(line => languagePattern.test(line));
  const repeated = lines.find(line => repeatPattern.test(line));
  const pause = [...(transcript.original?.pauses ?? [])].sort((a, b) => (b.end - b.start) - (a.end - a.start))[0];
  const missing = review?.partial ? '核对稿仍有空白片段，结论只覆盖已核对文字。' : '';

  return partEvidence(prompt, lines, [
    {
      skill: 'direct', status: direct ? 'observed' : total >= 5 ? 'candidate' : 'insufficient',
      detail: direct ? '开头出现了明确的选择或回答句式。请对照题目核对它是否切题。'
        : '还需核对开头有没有直接回答题目。隐含回答或识别漏词也可能产生这个提示。',
      quote: excerpt(first),
    },
    {
      skill: 'detail', status: evidence ? 'observed' : total >= 5 ? 'candidate' : 'insufficient',
      detail: evidence ? '核对稿中出现了可定位的例子、数字或时间细节。'
        : hasReason ? '核对稿中有理由连接词，具体例子或场景需要回听核对。'
          : '核对稿中暂未定位到明确的理由或例子。可以回听是否已经说出具体内容。',
      quote: excerpt(evidence ?? hasReason ?? first),
    },
    {
      skill: 'organization', status: join ? 'observed' : total >= 15 ? 'candidate' : 'insufficient',
      detail: join ? '可定位到连接词，用于核对相邻想法之间的关系。'
        : total >= 15 ? '较长回答中未定位到明确连接词，请核对理由、例子之间的关系是否说清。'
          : '当前回答较短，连贯性需要更多口述证据。',
      quote: excerpt(join ?? first),
    },
    {
      skill: 'language', status: language ? 'candidate' : 'insufficient',
      detail: language ? '找到一处可能影响表达清晰度的用词或结构。请回听是否为原话，再判断含义。'
        : '现有规则未定位到可具体引用的词汇或语法问题。' + missing,
      quote: language && excerpt(language),
    },
    {
      skill: 'delivery', status: repeated || pause ? 'candidate' : transcript.original?.speechDetected ? 'observed' : 'insufficient',
      detail: pause ? '本机语音活动检测在两段语音间测到约 ' + (pause.end - pause.start).toFixed(2) + ' 秒间隔。回听确认间隔的性质。'
        : repeated ? '核对稿中出现相邻的重复词。请核对它在录音中是否真的重复，以及是否影响理解。'
          : transcript.original?.speechDetected ? '可用音频中未检出达到阈值的内部语音间隔。'
            : '当前没有可用于核验停顿的音频分析结果。',
      range: pause,
      quote: repeated && excerpt(repeated),
    },
  ]);
}

const TRANSFER_TOPICS = [
  ['neighborhood-event', 'a community event for your neighbourhood', 'community'],
  ['travel-day', 'a day trip for a visitor', 'travel'],
  ['local-exhibition', 'a small exhibition for a library', 'study'],
  ['outdoor-space', 'an improvement to a public park', 'community'],
  ['food-waste', 'a way for a market to reduce food waste', 'life'],
  ['museum-visit', 'an activity for a museum visitor', 'hobbies'],
] as const;

const TRANSFER_TEXT: Record<SpeakingSkill, (topic: string) => string> = {
  direct: topic => 'If you had to choose ' + topic + ', what would you choose and why?',
  detail: topic => 'What would you suggest for ' + topic + ', and how might it work in practice?',
  organization: topic => 'What idea would you propose for ' + topic + '? Explain how it would work.',
  language: topic => 'How would you describe your idea for ' + topic + ' to someone hearing it for the first time?',
  delivery: topic => 'Tell someone about your idea for ' + topic + ' and why it would be worth trying.',
};

const LONG_TRANSFER = [
  { id: 'library-notice', topic: 'community', text: 'Describe a notice that helped you use a shared place.',
    cues: ['Where you saw the notice', 'What information it gave', 'How you acted on it', 'Explain why it was helpful.'],
    signals: [['saw', 'near', 'library', 'on the wall'], ['notice', 'said', 'information'], ['went', 'followed', 'used'], ['helpful', 'because', 'easier']] },
  { id: 'missed-connection', topic: 'travel', text: 'Describe a time you had to change your route during a journey.',
    cues: ['Where you were going', 'Why your route changed', 'What route you took instead', 'Explain what you learned from the change.'],
    signals: [['going', 'journey', 'train'], ['changed', 'delay', 'because'], ['instead', 'took', 'walked'], ['learned', 'next time', 'realised']] },
  { id: 'lend-an-item', topic: 'life', text: 'Describe something you lent to another person.',
    cues: ['What you lent', 'Why the person needed it', 'How you arranged to get it back', 'Explain whether you would lend it again.'],
    signals: [['lent', 'borrowed', 'gave'], ['needed', 'because', 'asked'], ['back', 'returned', 'agreed'], ['again', 'next time', 'would']] },
  { id: 'device-setting', topic: 'technology', text: 'Describe a setting you changed on a device.',
    cues: ['What the device was', 'What the setting did', 'How you tested the change', 'Explain who else might find it useful.'],
    signals: [['device', 'phone', 'tablet'], ['setting', 'changed', 'turned'], ['tested', 'tried', 'checked'], ['useful', 'help', 'because']] },
  { id: 'project-pause', topic: 'hobbies', text: 'Describe a project you stopped and later decided to finish.',
    cues: ['What the project was', 'Why you stopped', 'What made you return to it', 'Explain what you did differently.'],
    signals: [['project', 'made', 'started'], ['stopped', 'couldn\'t', 'because'], ['returned', 'again', 'later'], ['different', 'instead', 'changed']] },
  { id: 'practice-explanation', topic: 'study', text: 'Describe a time you changed the way you explained something.',
    cues: ['What you were explaining', 'Who you were talking to', 'What you changed in your explanation', 'Explain how you knew the change worked.'],
    signals: [['explained', 'showed', 'taught'], ['friend', 'student', 'class', 'colleague'], ['changed', 'example', 'instead'], ['worked', 'understood', 'asked']] },
  { id: 'lost-property', topic: 'community', text: 'Describe a time you helped return something to its owner.',
    cues: ['What you found and where', 'How you identified the owner', 'How you returned it', 'Explain what helped you decide what to do.'],
    signals: [['found', 'saw', 'near'], ['owner', 'name', 'label'], ['returned', 'gave', 'called'], ['decided', 'because', 'helped']] },
  { id: 'overnight-bag', topic: 'travel', text: 'Describe an item you were glad to have packed for a short trip.',
    cues: ['What you packed', 'Why you were travelling', 'When you used it', 'Explain how you would pack for a similar trip.'],
    signals: [['packed', 'bag', 'brought'], ['trip', 'visited', 'travel'], ['used', 'needed', 'when'], ['pack', 'next time', 'would']] },
  { id: 'unexpected-meal', topic: 'life', text: 'Describe a meal you made with ingredients you already had.',
    cues: ['What food you had available', 'How you chose what to make', 'How the meal turned out', 'Explain whether you would make it again.'],
    signals: [['ingredients', 'fridge', 'had'], ['chose', 'decided', 'instead'], ['meal', 'tasted', 'finished'], ['again', 'would', 'because']] },
  { id: 'digital-map', topic: 'technology', text: 'Describe a time a digital map gave you unexpected information.',
    cues: ['What you were looking for', 'What the map showed', 'What you did next', 'Explain how you checked the information.'],
    signals: [['looking for', 'trying', 'wanted'], ['map', 'showed', 'route'], ['next', 'went', 'changed'], ['checked', 'asked', 'looked']] },
  { id: 'borrowed-instrument', topic: 'hobbies', text: 'Describe a time you tried someone else’s hobby equipment.',
    cues: ['What equipment you tried', 'Who helped you get started', 'What it was like to use', 'Explain whether the experience changed your plans.'],
    signals: [['tried', 'equipment', 'used'], ['helped', 'friend', 'showed'], ['felt', 'hard', 'easier'], ['changed', 'decided', 'because']] },
  { id: 'useful-question', topic: 'study', text: 'Describe a question that helped you understand a difficult topic.',
    cues: ['What you were learning', 'Who asked the question', 'What answer you heard', 'Explain what became clearer afterwards.'],
    signals: [['learning', 'subject', 'topic'], ['asked', 'question', 'teacher'], ['answer', 'said', 'explained'], ['clearer', 'understood', 'because']] },
] as const;

const DISCUSSION_TRANSFER = [
  { id: 'repair-stalls', topic: 'community', compare: 'How do free repair stalls and paid repair shops serve different needs?',
    cause: 'Why might residents be reluctant to use a free repair stall?', proposal: 'How could a neighbourhood make a repair service easier to use?' },
  { id: 'station-information', topic: 'travel', compare: 'When are announcements at a station more helpful than written signs?',
    cause: 'Why do some station notices confuse visitors even when they are clearly written?',
    proposal: 'How could stations explain sudden platform changes to unfamiliar travellers?' },
  { id: 'shared-tools', topic: 'life', compare: 'What are the trade-offs of sharing basic tools instead of buying them?',
    cause: 'Why might neighbours share some items willingly but keep others private?',
    proposal: 'What rules could make a small tool-sharing scheme work well?' },
  { id: 'software-updates', topic: 'technology', compare: 'For whom are automatic software updates more useful than manual updates?',
    cause: 'Why do some users delay software updates even when they have the time?',
    proposal: 'How could a software company tell users about an important update without interrupting them?' },
  { id: 'local-exhibits', topic: 'hobbies', compare: 'How can online exhibits and in-person exhibits appeal to different hobbyists?',
    cause: 'Why might people enjoy looking at other people’s work yet hesitate to show their own?',
    proposal: 'How could hobby groups make a public exhibit less intimidating for beginners?' },
  { id: 'learning-in-pairs', topic: 'study', compare: 'What kinds of tasks work better in pairs than alone?',
    cause: 'Why might two learners with similar abilities benefit differently from working together?',
    proposal: 'What could teachers do when one partner tends to do all the speaking?' },
] as const;

// Each additional setting gives a distinct situation and two realistic ways to handle it.
const EXTRA_SETTINGS = [
  ['tool-library', 'community', 'a community tool library', 'lending items by appointment', 'allowing walk-in borrowing'],
  ['courtyard-events', 'community', 'a courtyard events programme', 'running small weekly groups', 'holding one large monthly event'],
  ['notice-board', 'community', 'a neighbourhood notice board', 'posting permanent information', 'rotating notices every week'],
  ['luggage-storage', 'travel', 'a station luggage service', 'offering staffed storage', 'providing self-service lockers'],
  ['route-guide', 'travel', 'a walking trail guide', 'marking one standard route', 'suggesting several shorter routes'],
  ['market-visitors', 'travel', 'a weekend market visit', 'booking a guided walk', 'providing a printed map'],
  ['parcel-collection', 'life', 'a parcel collection arrangement', 'putting parcels in lockers', 'leaving them with a caretaker'],
  ['morning-delivery', 'life', 'a grocery delivery service', 'guaranteeing a narrow time window', 'offering wider but cheaper slots'],
  ['shared-laundry', 'life', 'a shared laundry room', 'requiring bookings', 'allowing people to use free machines immediately'],
  ['bike-route-app', 'technology', 'a cycling route app', 'prioritising shorter routes', 'prioritising quiet streets'],
  ['device-support', 'technology', 'a public device help desk', 'publishing step-by-step videos', 'providing individual appointments'],
  ['event-reminders', 'technology', 'an event reminder service', 'sending automatic prompts', 'letting people request reminders'],
  ['music-rehearsal', 'hobbies', 'a rehearsal space for amateur musicians', 'booking the whole room', 'sharing it with smaller groups'],
  ['art-materials', 'hobbies', 'a small art club', 'lending basic materials', 'asking members to bring what they need'],
  ['photo-walk', 'hobbies', 'a photography club outing', 'giving everyone the same subject', 'letting people choose their own subjects'],
  ['peer-feedback', 'study', 'a peer feedback session', 'pairing learners of similar ability', 'mixing levels in small groups'],
  ['listening-notes', 'study', 'a listening workshop', 'providing a checklist in advance', 'asking learners to design their own notes'],
  ['study-appointments', 'study', 'a drop-in study service', 'taking bookings in advance', 'serving students in arrival order'],
] as const;

export function assignSpeakingTransfer(skill: SpeakingSkill, previouslySeen: string[], source?: TutorPrompt): TutorPrompt | undefined {
  if (source?.part === 2) {
    const card = LONG_TRANSFER.find(item => item.topic !== source.topic && !previouslySeen.includes('p2-transfer-' + item.id));
    return card && { id: 'p2-transfer-' + card.id, text: card.text, topic: card.topic, part: 2, kind: 'long_turn',
      cues: card.cues.map((text, index) => ({ text, signals: [...card.signals[index]] })) };
  }
  if (source?.part === 3) {
    const focus = source.discussionFocus ?? 'cause';
    const topic = DISCUSSION_TRANSFER.find(item => item.topic !== source.topic && !previouslySeen.includes('p3-transfer-' + item.id));
    if (topic) return { id: 'p3-transfer-' + topic.id, text: topic[focus], topic: topic.topic,
      part: 3, kind: 'discussion', discussionFocus: focus };
    const extra = EXTRA_SETTINGS.find(([id, theme]) => theme !== source.topic && !previouslySeen.includes('p3-transfer-' + id));
    if (!extra) return;
    const [id, theme, subject, first, second] = extra;
    const text = {
      compare: 'What are the trade-offs between ' + first + ' and ' + second + ' for ' + subject + '?',
      cause: 'Why might ' + first + ' work better than ' + second + ' for some users of ' + subject + '?',
      proposal: 'How could someone organising ' + subject + ' choose between ' + first + ' and ' + second + '?',
    }[focus];
    return { id: 'p3-transfer-' + id, text, topic: theme, part: 3, kind: 'discussion', discussionFocus: focus };
  }
  const topic = TRANSFER_TOPICS.find(([id, , theme]) => theme !== source?.topic && !previouslySeen.includes(id));
  if (topic) return { id: topic[0], text: TRANSFER_TEXT[skill](topic[1]), kind: 'choice', part: 1, topic: topic[2] };
  if (source?.part === 1) {
    const extra = EXTRA_SETTINGS.find(([id, theme]) => theme !== source.topic && !previouslySeen.includes('p1-transfer-' + id));
    if (extra) return { id: 'p1-transfer-' + extra[0], text: TRANSFER_TEXT[skill](extra[2]), kind: 'choice', part: 1, topic: extra[1] };
  }
}
