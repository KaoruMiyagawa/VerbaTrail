export type PlannedSkillWorkspace = 'listening' | 'speaking' | 'writing';
export type WorkspaceId = 'home' | 'discover' | 'agent-study' | 'reading' | 'learning' | 'assessment' | 'writing-assessment' | PlannedSkillWorkspace | 'diagnosis' | 'transfer' | 'review' | 'profile' | 'model-settings';

export const WORKSPACE_PATHS = {
  home: '/',
  discover: '/discover',
  'agent-study': '/agent',
  learning: '/learning',
  reading: '/learn/reading',
  assessment: '/learn/assessment',
  listening: '/learn/listening',
  speaking: '/learn/speaking',
  writing: '/learn/writing',
  'writing-assessment': '/learn/writing/assessment',
  diagnosis: '/diagnosis',
  transfer: '/transfer',
  review: '/review',
  profile: '/profile',
  'model-settings': '/settings/model',
} as const satisfies Record<WorkspaceId, string>;

export const WORKSPACE_SHORTCUTS = [
  { id: 'reading', label: '阅读' },
  { id: 'diagnosis', label: '诊断洞察' },
  { id: 'transfer', label: '迁移验证' },
  { id: 'review', label: '复习' },
  { id: 'profile', label: '学习档案' },
] as const;

export function isLearnWorkspace(workspace: WorkspaceId): boolean {
  return workspace === 'home' || workspace === 'learning' || WORKSPACE_PATHS[workspace].startsWith('/learn/');
}

export function resolveWorkspaceFromPath(pathname: string): WorkspaceId {
  const normalized = pathname.replace(/\/+$/, '') || '/';
  return (Object.keys(WORKSPACE_PATHS) as WorkspaceId[]).find(id => WORKSPACE_PATHS[id] === normalized) ?? 'home';
}
