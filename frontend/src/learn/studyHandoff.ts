import { getSpeakingPrompts } from '../api/speaking';
import type { SpeakingStage, SpeakingState, StudyPlan } from '../api/studyAgent';
import { writingLessonViewKey } from './assessmentWritingState';
import { listRecordings, listSpeakingRuns, listSpeakingTutorials, openSpeakingTutorial, saveSpeakingRun } from './speakingStorage';
import { SPEAKING_RUN_VERSION } from './speakingPractice';
import { SPEAKING_TUTOR_VERSION } from './speakingTutorModel';

export const STUDY_LEARNER = 'default_learner';
export const ACTIVE_STUDY = 'verbatrail.adaptive-study.active';
export const ACTIVE_DAILY = 'verbatrail.daily-study.active';
export const OPEN_STUDY = 'verbatrail.adaptive-study.open';

export async function studySpeakingState(): Promise<SpeakingState[]> {
  const [recordings, tutorials] = await Promise.all([listRecordings(STUDY_LEARNER), listSpeakingTutorials(STUDY_LEARNER)]);
  const audio = new Map(recordings.filter(row => row.blob.size && !row.pending)
    .sort((a, b) => b.metadata.recorded_at.localeCompare(a.metadata.recorded_at))
    .map(row => [row.metadata.recording_id, row.metadata]));
  const lessons = new Map(tutorials.filter(row => row.version === SPEAKING_TUTOR_VERSION)
    .map(row => [row.recordingId, row]));
  const ids = new Set([...audio.keys(), ...lessons.keys()]);
  return Array.from(ids).slice(0, 250).map(recording_id => {
    const source = audio.get(recording_id);
    const record = lessons.get(recording_id);
    let stage: SpeakingStage = 'review';
    if (!source || (record && (source.prompt_id !== record.prompt.id || source.prompt_version !== record.promptVersion))) {
      stage = 'missing';
    } else if (record?.initial.review && !record.initial.review.partial) {
      stage = !record.probe ? 'diagnose' :
        !record.rehearsal?.transcript.review || record.rehearsal.transcript.review.partial ? 'practice' :
        !record.transfer?.take?.transcript.review || record.transfer.take.transcript.review.partial ? 'transfer' : 'finished';
    }
    return { recording_id, stage };
  });
}

export async function openStudyTask(plan: StudyPlan) {
  const task = plan.execution;
  if (!task || plan.state !== 'running') throw new Error('该学习任务尚未成功打开。');
  switch (task.workspace) {
    case 'listening':
      if (!task.session_id) throw new Error('缺少听力会话。');
      localStorage.setItem('verbatrail.listening.active.v1', task.session_id);
      if (task.item_id) localStorage.setItem('verbatrail.listening.tutorial.v1:' + task.session_id, task.item_id);
      else localStorage.removeItem('verbatrail.listening.tutorial.v1:' + task.session_id);
      break;
    case 'reading':
      if (!task.article_id) throw new Error('缺少阅读材料。');
      localStorage.setItem('reading:article:' + STUDY_LEARNER, task.article_id);
      if (task.item_id) localStorage.setItem('reading:tutorial:' + STUDY_LEARNER + ':' + task.article_id, task.item_id);
      break;
    case 'writing':
      if (!task.task_id) throw new Error('缺少写作任务。');
      sessionStorage.setItem('verbatrail.writing.selected-task', task.task_id);
      break;
    case 'assessment':
    case 'writing-assessment':
      if (!task.run_id) throw new Error('缺少引导写作记录。');
      localStorage.setItem('assessment:selected:' + STUDY_LEARNER, task.run_id);
      localStorage.setItem('assessment:skill:' + STUDY_LEARNER, task.skill ?? 'writing');
      if (task.workspace === 'writing-assessment') {
        const action = plan.candidates.find(item => item.id === plan.action_id)?.action;
        const diagnostic = writingLessonViewKey('diagnostic', STUDY_LEARNER, task.run_id);
        const transfer = writingLessonViewKey('transfer', STUDY_LEARNER, task.run_id);
        if (action === 'diagnose' || action === 'practice') sessionStorage.setItem(diagnostic, 'open');
        else sessionStorage.removeItem(diagnostic);
        if (action === 'transfer') sessionStorage.setItem(transfer, 'open');
        else sessionStorage.removeItem(transfer);
      }
      break;
    case 'review':
      if (!task.review_id) throw new Error('缺少复习记录。');
      sessionStorage.setItem('unlearnloop.real.active-review.v1', task.review_id);
      localStorage.setItem('verbatrail.real.active-independent-review.v1', task.review_id);
      break;
    case 'learning':
      if (!task.session_id) throw new Error('缺少学习会话。');
      sessionStorage.setItem('unlearnloop.real.active-session.v1', task.session_id);
      break;
    case 'speaking':
      if (task.recording_id) {
        const recording = (await listRecordings(STUDY_LEARNER)).find(row =>
          row.metadata.recording_id === task.recording_id && !row.pending && row.blob.size);
        if (!recording) throw new Error('找不到这次练习的本机录音。');
        const existing = (await listSpeakingTutorials(STUDY_LEARNER)).some(row =>
          row.recordingId === task.recording_id && row.version === SPEAKING_TUTOR_VERSION);
        if (!existing) {
          const { prompt_id, prompt_version } = recording.metadata;
          const prompt = (await getSpeakingPrompts()).find(row => row.id === prompt_id && row.version === prompt_version);
          await openSpeakingTutorial(recording, prompt);
        }
        localStorage.setItem('verbatrail.speaking.active-tutorial.v1', task.recording_id);
      } else {
        const id = task.assignment_id;
        const prompt = (await getSpeakingPrompts()).find(entry => entry.id === task.prompt_id && entry.version === task.version);
        if (!id || !prompt) throw new Error('所派发的口语题目版本当前不可用。');
        const runs = await listSpeakingRuns(STUDY_LEARNER);
        if (!runs.some(run => run.id === id)) {
          try {
            await saveSpeakingRun({ id, version: SPEAKING_RUN_VERSION, revision: 1, learnerId: STUDY_LEARNER,
              mode: 'free', cursor: 0, steps: [{ prompt }], updatedAt: new Date().toISOString() });
          } catch (cause) {
            if (!(await listSpeakingRuns(STUDY_LEARNER)).some(run => run.id === id)) throw cause;
          }
        }
        localStorage.removeItem('verbatrail.speaking.active-tutorial.v1');
        localStorage.setItem('verbatrail.speaking.active-run.v1', id);
      }
      break;
    default:
      throw new Error('学习入口当前不可用。');
  }
  localStorage.setItem(ACTIVE_STUDY, plan.id);
  localStorage.removeItem(ACTIVE_DAILY);
  return task.workspace;
}
