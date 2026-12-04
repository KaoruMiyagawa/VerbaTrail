import type { ErrorMemory, LearnerSkill } from '../api/learnerModel';
import type { StudyCandidate, StudySkill } from '../api/studyAgent';

export const skillLabels = { listening: '听力', reading: '阅读', writing: '写作', speaking: '口语' } as const;

export function learnerEvidenceLevel(skill: Pick<LearnerSkill, 'evidence'> | undefined): string {
  const evidence = new Set(skill?.evidence.filter(item => item.evidence_validity === 'eligible').map(item => item.evidence_type));
  if (evidence.has('delayed_review')) return '有延迟复习证据';
  if (evidence.has('independent_transfer')) return '有独立迁移证据';
  if (evidence.has('initial_assessment')) return '有初评证据';
  if (evidence.has('practice_performance')) return '有作答证据';
  return evidence.size ? '有练习记录' : '待了解';
}

export function tutoringFocus(rows: ErrorMemory[]): ErrorMemory | undefined {
  const priority = { supported_weakness: 0, candidate_weakness: 1, insufficient_evidence: 2, improvement_observed: 3, transfer_verified: 4 };
  return rows.filter(row => row.state !== 'transfer_verified' && row.history.some(event => event.validity === 'eligible'))
    .sort((left, right) => priority[left.state] - priority[right.state]
      || right.independent_support_count - left.independent_support_count
      || (right.last_seen ?? '').localeCompare(left.last_seen ?? ''))[0];
}

const technique: Record<StudySkill, string> = {
  listening: '先看空格或选项需要哪类信息。听到候选答案后，继续听它是否被改口或否定。',
  reading: '圈出题干的限定词。用原文定位依据，再检查转述的范围和确定程度是否相同。',
  writing: '先明确立场，再写一个直接支撑它的理由。用一个具体场景说明这个理由怎样成立。',
  speaking: '先用一句话直接回答，再补一个理由和一个具体例子。第二遍只检查意思是否连贯。',
};

const workedExamples: Record<StudySkill, { text: string; explanation: string }> = {
  listening: {
    text: '“We planned to meet at ten, but the room is only free from half past ten.”',
    explanation: '要记住最终安排 10:30。ten 是原计划，but 后面的限制改了答案。',
  },
  reading: {
    text: 'Text: “Some workers reported less stress.” Claim: “All workers felt less stressed.”',
    explanation: 'some 和 all 的范围不同。找到同一个主题词还不够，要看原文是否支持转述使用的范围。',
  },
  writing: {
    text: '“More frequent buses make car-free commuting practical. For example, a bus every ten minutes gives shift workers an alternative to driving.”',
    explanation: '第一句提出理由，第二句通过乘客、频率和具体情境把理由讲明白。',
  },
  speaking: {
    text: '“Yes, especially for commuters. If the buses run late enough, people on evening shifts can leave their cars at home.”',
    explanation: '先回应问题，再加具体条件。例子解释了观点为什么成立，也给后续追问留下空间。',
  },
};

export function coachExample(skill: StudySkill, action: StudyCandidate['action']) {
  return action === 'practice' ? workedExamples[skill] : undefined;
}

export function coachInstruction(skill: StudySkill, action: StudyCandidate['action']): string {
  switch (action) {
    case 'collect_evidence':
      return '先按平常的方式独立作答。完成后标出最不确定的一处，下一课用它定位需要训练的能力。';
    case 'diagnose':
      return '先说清当时依据了什么，再对照反馈辨别是理解偏差，还是注意或表达上的遗漏。';
    case 'transfer':
      return '先独立完成新题。提交后再对照上一课的训练重点，检查同一方法能否用到新材料。';
    case 'review':
      return '先凭记忆完成本次新题。提交后再看解释，记录哪一步还能做对、哪一步需要重练。';
    case 'practice':
      return technique[skill];
  }
}
