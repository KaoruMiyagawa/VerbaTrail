import { getSpeakingPrompts } from '../api/speaking';
import type { SpeakingStage, SpeakingState, StudyPlan } from '../api/studyAgent';
import { listRecordings, listSpeakingRuns, listSpeakingTutorials, saveSpeakingRun } from './speakingStorage';
import { SPEAKING_RUN_VERSION } from './speakingPractice';

export const STUDY_LEARNER = 'default_learner';
export const ACTIVE_STUDY = 'verbatrail.adaptive-study.active';
export const ACTIVE_DAILY = 'verbatrail.daily-study.active';
export const OPEN_STUDY = 'verbatrail.adaptive-study.open';

export async function studySpeakingState(): Promise<SpeakingState[]> {
  const [recordings, tutorials] = await Promise.all([listRecordings(STUDY_LEARNER), listSpeakingTutorials(STUDY_LEARNER)]);
  const audio = new Map(recordings.filter(row => row.blob.size && !row.pending)
    .map(row => [row.metadata.recording_id, row.metadata]));
  return tutorials.slice(-250).map(record => {
    const source = audio.get(record.recordingId);
    let stage: SpeakingStage = 'missing';
    if (source && source.prompt_id === record.prompt.id && source.prompt_version === record.promptVersion) {
      stage = !record.initial.review || record.initial.review.partial ? 'review' : !record.probe ? 'diagnose' :
        !record.rehearsal?.transcript.review || record.rehearsal.transcript.review.partial ? 'practice' :
        !record.transfer?.take?.transcript.review || record.transfer.take.transcript.review.partial ? 'transfer' : 'finished';
    }
    return { recording_id: record.recordingId, stage };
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
