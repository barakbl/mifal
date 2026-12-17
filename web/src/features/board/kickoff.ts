import { api } from '@/lib/api/client'
import type { WorkflowSummary, WorkflowTemplateInfo } from '@/lib/api/types'

export type KickoffChoice = 'run' | 'design' | 'backlog'

/** The board a kickoff ticket goes to for "run now" and "backlog": the first active board that is not a design one. */
export function developmentBoard(boards: WorkflowSummary[]): string | null {
  const active = boards.filter((b) => b.meta.active_version !== null)
  return (active.find((b) => b.meta.type !== 'design') ?? active[0])?.meta.id ?? null
}

/**
 * The id of the design workflow of the repo: the one it already has, else the template installed (created, then
 * published and activated). Throws when a step fails; a half-made workflow is not used.
 */
export async function ensureDesignWorkflow(repo: string, boards: WorkflowSummary[], tpl: WorkflowTemplateInfo): Promise<string> {
  const have = boards.find((b) => b.meta.type === tpl.type && b.meta.active_version !== null)
  if (have) return have.meta.id
  if (!boards.some((b) => b.meta.id === tpl.id)) {
    await api.createWorkflow(repo, { source: 'template', template: tpl.id, id: tpl.id, name: tpl.name, description: tpl.description, type: tpl.type })
  }
  await api.publishWorkflow(repo, tpl.id, { graph: tpl.graph, note: 'Installed from the template', activate: true })
  return tpl.id
}
