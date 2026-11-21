import type { WorkflowSummary, WorkflowType } from '@/lib/api/types'

export const TYPES: WorkflowType[] = [
  { id: 'dev', name: 'Development', icon: 'code', color: 'blue', builtin: true, has_template: true, template_count: 1 },
  { id: 'input', name: 'Input', icon: 'gauge', color: 'amber', builtin: true, has_template: true, template_count: 1 },
  { id: 'bugs', name: 'Bug fixing', icon: 'bug', color: 'red', builtin: false, has_template: false, template_count: 0 },
]

export function wf(id: string, active_version: number | null, over: Partial<Omit<WorkflowSummary, 'counts'>> & { type?: string; name?: string; counts?: Partial<WorkflowSummary['counts']> } = {}): WorkflowSummary {
  const { type = 'dev', name = id, counts, ...rest } = over
  return {
    meta: { id, name, description: `${name} description`, type, created_at: '2026-11-01T00:00:00Z', active_version, filter_labels: [] },
    latest_version: 3, has_draft: false, draft_updated_at: null, node_count: 5, issues: [],
    counts: { workflow: id, name, type, active_version, backlog: 0, ready: 0, running: 0, failed: 0, in_review: 0, review: 0, done: 0, ...counts },
    ...rest,
  }
}
