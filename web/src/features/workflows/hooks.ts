import { useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api, HttpError, qk } from '@/lib/api/client'
import type { WorkflowSummary, WorkflowType } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'

/** The workflows of a repo (the one in the URL by default), kept live by SSE `workflows` events. */
export function useWorkflows(repoOverride?: string, enabled = true) {
  const current = useRepoId()
  const repo = repoOverride ?? current
  return useQuery({ queryKey: qk.workflows(repo), queryFn: () => api.listWorkflows(repo), enabled, staleTime: 10_000 })
}

/** Global workflow types (icon + color), kept live by SSE `types` events. */
export function useWorkflowTypes() {
  return useQuery({ queryKey: qk.workflowTypes, queryFn: api.listWorkflowTypes, staleTime: 30_000 })
}

/** id → type lookup (unknown ids resolve to undefined; `WorkflowTypeIcon` has a neutral fallback). */
export function useTypeMap(): Map<string, WorkflowType> {
  const { data } = useWorkflowTypes()
  return useMemo(() => new Map((data ?? []).map((t) => [t.id, t])), [data])
}

export const isActive = (w: WorkflowSummary) => w.meta.active_version != null
export const activeWorkflows = (list: WorkflowSummary[] | undefined) => (list ?? []).filter(isActive)

/** Ready + running issues of a workflow: the number shown on its tab. */
export const busyCount = (w: WorkflowSummary) => w.counts.ready + w.counts.running

/** The JSON body of a failed request as a plain object (the server answers `{detail, reason, …}`). */
export function errorBody(e: unknown): Record<string, unknown> {
  if (!(e instanceof HttpError) || typeof e.body !== 'object' || e.body === null) return {}
  const b = e.body as Record<string, unknown>
  return typeof b.detail === 'object' && b.detail !== null ? { ...b, ...(b.detail as Record<string, unknown>) } : b
}

/** `reason` of a 409 (`workflow_active`, `workflow_claimed`, `claimed`, `workflow_inactive`, `type_in_use`, …). */
export function conflictReason(e: unknown): string | null {
  if (!(e instanceof HttpError) || e.status !== 409) return null
  const r = errorBody(e).reason
  return typeof r === 'string' ? r : null
}

/** The workflow that owns an issue, from a 409 `claimed` error (`owner` in the body, else the quoted id in the
 * message "This issue is claimed by workflow 'bugs'; …"). */
export function claimOwner(e: unknown): string | null {
  const owner = errorBody(e).owner
  if (typeof owner === 'string' && owner) return owner
  const m = e instanceof Error ? /['"`]([a-z0-9][a-z0-9-]*)['"`]/.exec(e.message) : null
  return m ? m[1] : null
}

/** Lowercase slug for a workflow id (`WORKFLOW_ID_RE`) from a display name. */
export function slugify(name: string, max = 64): string {
  return name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, max)
    .replace(/-+$/g, '')
}

/** The workflow id the phase-4 migration gave a phase-3 factory name (server `initialize.slug_workflow_id`), for
 * legacy `/f/:name` links: "Review.Flow" → "review-flow". */
export function legacyWorkflowId(factoryName: string): string {
  return slugify(factoryName) || 'workflow'
}
