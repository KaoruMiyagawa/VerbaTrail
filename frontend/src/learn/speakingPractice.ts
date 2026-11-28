import type { SpeakingMetadata, SpeakingPrompt, SpeakingTopic } from '../api/speaking';

export const SPEAKING_RUN_VERSION = 'speaking-run-s2-v1';
export type SpeakingMode = 'free' | 'part1' | 'part2' | 'part3' | 'mock';
export type SpeakingStep = { prompt: SpeakingPrompt; prepEndsAt?: number; recordingId?: string };
export type SpeakingRun = {
  id: string;
  learnerId: string;
  version: typeof SPEAKING_RUN_VERSION;
  revision: number;
  mode: SpeakingMode;
  steps: SpeakingStep[];
  cursor: number;
  updatedAt: string;
  completedAt?: string;
};

export const SPEAKING_TOPICS: Record<SpeakingTopic, string> = {
  study: '学习', life: '生活', hobbies: '兴趣', travel: '旅行', technology: '科技', community: '社区',
};
export const SPEAKING_MODES: Record<SpeakingMode, string> = {
  free: '单题自由练习', part1: 'Part 1 连续问答', part2: 'Part 2 计时主题卡',
  part3: 'Part 3 深度讨论', mock: 'Part 1–3 原创模拟',
};
export const MODE_PART = { free: null, part1: 1, part2: 2, part3: 3, mock: 2 } as const;
export function promptKey(prompt: Pick<SpeakingPrompt, 'id' | 'version'>): string {
  return prompt.id + ':' + prompt.version;
}
export function recordingPromptKey(record: Pick<SpeakingMetadata, 'prompt_id' | 'prompt_version'>): string {
  return record.prompt_id + ':' + record.prompt_version;
}

function startWith(list: SpeakingPrompt[], first: SpeakingPrompt) {
  const index = list.findIndex(item => promptKey(item) === promptKey(first));
  return index < 0 ? [] : [...list.slice(index), ...list.slice(0, index)];
}

export function planSpeakingRun(catalogue: SpeakingPrompt[], mode: SpeakingMode, choice: SpeakingPrompt): SpeakingPrompt[] {
  const part = MODE_PART[mode];
  if (part !== null && choice.part !== part) return [];
  if (mode === 'free' || mode === 'part2') return [choice];
  const partOne = catalogue.filter(prompt => prompt.part === 1 && prompt.topic === choice.topic);
  if (mode === 'part1') return startWith(partOne, choice);
  const card = mode === 'part3'
    ? catalogue.find(prompt => prompt.part === 2 && prompt.id === choice.card_id && prompt.version === choice.version)
    : choice;
  if (!card) return [];
  const discussion = catalogue.filter(prompt => prompt.part === 3 && prompt.card_id === card.id && prompt.version === card.version);
  if (mode === 'part3') return startWith(discussion, choice);
  return partOne.length > 1 && discussion.length ? [...partOne, card, ...discussion] : [];
}

export function preparationRemaining(endsAt: number, now: number) {
  return Math.max(0, Math.ceil((endsAt - now) / 1000));
}

export function advanceSpeakingRun(run: SpeakingRun, now: string): SpeakingRun {
  if (run.completedAt || !run.steps[run.cursor].recordingId) return run;
  return run.cursor + 1 === run.steps.length
    ? { ...run, completedAt: now }
    : { ...run, cursor: run.cursor + 1 };
}
