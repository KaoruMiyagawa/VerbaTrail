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
type PromptKind = 'enjoy' | 'place' | 'intention' | 'choice';
export type TutorPrompt = { id: string; text: string; kind: PromptKind };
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
  transfer?: { prompt: TutorPrompt; take?: TrainingTake };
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
};
const specific = /\b(for example|for instance|last (?:week|month|year|night)|every (?:morning|evening)|\d+)\b/i;
const reason = /\b(because|since|so that|that helps|the reason)\b/i;
const connectors = /\b(first|then|finally|however|but|as a result|because|so that|for example|for instance)\b/i;
const languagePattern = /\b(i am agree|people is|he go|she go|i can to|more better|many informations|some stuff|things and things)\b/i;
const repeatPattern = /\b([a-z]+)(?:\s+|[,—-]\s*)\1\b/i;
const words = (line: string) => line.match(/[a-z]+(?:['’][a-z]+)?|\d+/gi) ?? [];
const excerpt = (value: string) => value.length > 180 ? value.slice(0, 177) + '…' : value;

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

  return [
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
  ];
}

const TRANSFER_TOPICS = [
  ['neighborhood-event', 'a community event for your neighbourhood'],
  ['travel-day', 'a day trip for a visitor'],
  ['local-exhibition', 'a small exhibition for a library'],
  ['outdoor-space', 'an improvement to a public park'],
  ['food-waste', 'a way for a market to reduce food waste'],
  ['museum-visit', 'an activity for a museum visitor'],
] as const;

const TRANSFER_TEXT: Record<SpeakingSkill, (topic: string) => string> = {
  direct: topic => 'If you had to choose ' + topic + ', what would you choose and why?',
  detail: topic => 'What would you suggest for ' + topic + ', and how might it work in practice?',
  organization: topic => 'What idea would you propose for ' + topic + '? Explain how it would work.',
  language: topic => 'How would you describe your idea for ' + topic + ' to someone hearing it for the first time?',
  delivery: topic => 'Tell someone about your idea for ' + topic + ' and why it would be worth trying.',
};

export function assignSpeakingTransfer(skill: SpeakingSkill, previouslySeen: string[]): TutorPrompt | undefined {
  const topic = TRANSFER_TOPICS.find(([id]) => !previouslySeen.includes(id));
  return topic && { id: topic[0], text: TRANSFER_TEXT[skill](topic[1]), kind: 'choice' };
}
