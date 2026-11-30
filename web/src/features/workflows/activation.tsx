import { useState } from 'react'
import { useQueryClient, type QueryClient } from '@tanstack/react-query'
import { AlertCircleIcon, ChevronRightIcon, LoaderCircleIcon, TriangleAlertIcon } from 'lucide-react'
import { useNavigate } from 'react-router'
import { toast } from 'sonner'
import { create } from 'zustand'
import { ResponsiveModal } from '@/components/responsive-modal'
import {
  AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { api, HttpError, qk } from '@/lib/api/client'
import type { ActivationError, ValidationIssue, WorkflowSummary } from '@/lib/api/types'
import { workflowEditorPath } from '@/lib/repo'
import { cn } from '@/lib/utils'

type Target = Pick<WorkflowSummary, 'meta' | 'latest_version'>

/** Everything that depends on which workflows are active: lists, details, boards, repo counts, runtime, health. */
export function invalidateWorkflowState(qc: QueryClient, repo: string) {
  void qc.invalidateQueries({ queryKey: qk.workflows(repo) })
  void qc.invalidateQueries({ queryKey: ['repo', repo, 'workflow'] })
  void qc.invalidateQueries({ queryKey: qk.runtime(repo) })
  void qc.invalidateQueries({ queryKey: qk.doctor(repo) })
  void qc.invalidateQueries({ queryKey: qk.repos })
}

// ---- activation problems (422) ---------------------------------------------------------------------------------

interface FailedActivation {
  repo: string
  id: string
  name: string
  detail: string
  issues: ValidationIssue[]
}

export const useActivationDialog = create<{
  failed: FailedActivation | null
  show: (f: FailedActivation) => void
  close: () => void
}>((set) => ({
  failed: null,
  show: (failed) => set({ failed }),
  close: () => set({ failed: null }),
}))

/** Parses the 422 body of PUT …/active (or publish with `activate`); null for any other error. */
export function parseActivationError(err: unknown): { detail: string; issues: ValidationIssue[] } | null {
  if (!(err instanceof HttpError) || err.status !== 422) return null
  const body = err.body as Partial<ActivationError> | undefined
  const issues = Array.isArray(body?.issues) ? body.issues : []
  const detail = typeof body?.detail === 'string' ? body.detail : err.message
  return { detail, issues }
}

/** Why a workflow could not be activated. Mounted once (RootLayout); "Open in editor" goes to the workflow. */
export function ActivationIssuesDialog() {
  const failed = useActivationDialog((s) => s.failed)
  const close = useActivationDialog((s) => s.close)
  const navigate = useNavigate()
  const issues = failed?.issues ?? []
  const errors = issues.filter((i) => i.severity === 'error').length
  return (
    <ResponsiveModal
      open={failed !== null}
      onOpenChange={(o) => !o && close()}
      title={failed ? `Can’t activate ${failed.name}` : 'Can’t activate'}
      description="Fix these problems in the editor and publish a new version, then try again."
    >
      <div data-testid="activation-issues-dialog" className="grid gap-4">
        {issues.length === 0 ? (
          <p role="alert" className="rounded-lg border bg-muted/40 p-3 text-sm">{failed?.detail}</p>
        ) : (
          <>
            <p className="text-xs text-muted-foreground tabular-nums">
              {errors} error{errors === 1 ? '' : 's'}
              {issues.length > errors && `, ${issues.length - errors} warning${issues.length - errors === 1 ? '' : 's'}`}
            </p>
            <ul className="-mt-2 max-h-[min(50dvh,22rem)] divide-y overflow-y-auto rounded-lg border">
              {issues.map((i, idx) => {
                const Icon = i.severity === 'error' ? AlertCircleIcon : TriangleAlertIcon
                return (
                  <li key={`${i.code}-${i.node_id}-${i.edge_id}-${idx}`} data-testid="activation-issue" data-severity={i.severity} className="flex items-start gap-2.5 px-3 py-2.5">
                    <Icon
                      aria-label={i.severity === 'error' ? 'Error' : 'Warning'}
                      className={cn('mt-0.5 size-4 shrink-0', i.severity === 'error' ? 'text-destructive' : 'text-status-warn-text')}
                    />
                    <span className="min-w-0 flex-1 text-sm leading-snug">{i.message}</span>
                  </li>
                )
              })}
            </ul>
          </>
        )}
        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button type="button" variant="ghost" className="max-md:h-11" onClick={close}>Close</Button>
          {failed && (
            <Button
              type="button"
              className="max-md:h-11"
              data-testid="activation-open-editor"
              onClick={() => { const f = failed; close(); navigate(workflowEditorPath(f.repo, f.id)) }}
            >
              Open in editor <ChevronRightIcon />
            </Button>
          )}
        </div>
      </div>
    </ResponsiveModal>
  )
}

// ---- activate / deactivate -------------------------------------------------------------------------------------

/**
 * Activate the latest version of a workflow, or deactivate it directly. Success is a toast; a 422 opens the issues
 * dialog. Deactivating from the UI goes through `requestDeactivate` (a confirmation that lists the drain effects).
 */
export function useWorkflowActivation(repo: string) {
  const qc = useQueryClient()
  const [pending, setPending] = useState<string | null>(null)

  const run = async (w: Target, version: number | null): Promise<boolean> => {
    const { id, name } = w.meta
    setPending(id)
    try {
      await api.setActiveVersion(repo, id, { version })
      invalidateWorkflowState(qc, repo)
      if (version == null) toast.success(`${name} is now inactive`, { description: 'Its board is gone; issues were returned to the backlog.' })
      else toast.success(`${name} is active (v${version})`, { description: 'New runs use this version.' })
      return true
    } catch (e) {
      const parsed = parseActivationError(e)
      if (parsed) useActivationDialog.getState().show({ repo, id, name, ...parsed })
      else toast.error(version == null ? 'Could not deactivate workflow' : 'Could not activate workflow', { description: e instanceof Error ? e.message : undefined })
      return false
    } finally {
      setPending(null)
    }
  }

  return {
    pending,
    /** activates `version`, default the latest one */
    activate: (w: Target, version?: number) => {
      const v = version ?? w.latest_version
      if (v == null) {
        toast.error(`${w.meta.name} has no published version yet`, { description: 'Open the editor and publish one first.' })
        return Promise.resolve(false)
      }
      return run(w, v)
    },
    deactivate: (w: Target) => run(w, null),
  }
}

// ---- confirm deactivation --------------------------------------------------------------------------------------

export const useDeactivateDialog = create<{
  target: { repo: string; workflow: WorkflowSummary } | null
  request: (repo: string, workflow: WorkflowSummary) => void
  close: () => void
}>((set) => ({
  target: null,
  request: (repo, workflow) => set({ target: { repo, workflow } }),
  close: () => set({ target: null }),
}))

export const requestDeactivate = (repo: string, workflow: WorkflowSummary) => useDeactivateDialog.getState().request(repo, workflow)

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`

/** What deactivating does to the issues of a workflow, from its board counts (docs/workflows.md §5). */
export function drainEffects(c: WorkflowSummary['counts']): string[] {
  const out: string[] = []
  if (c.ready > 0) out.push(`${plural(c.ready, 'queued issue')} return to the backlog`)
  if (c.running > 0) out.push(`${plural(c.running, 'running run')} finish${c.running === 1 ? 'es' : ''} first`)
  const left = c.done + c.failed + c.in_review
  if (left > 0) out.push(`${plural(left, 'done or failed issue')} leave the board (their run history stays)`)
  return out
}

/** Mounted once (RootLayout). */
export function DeactivateDialog() {
  const target = useDeactivateDialog((s) => s.target)
  const close = useDeactivateDialog((s) => s.close)
  const [busy, setBusy] = useState(false)
  const qc = useQueryClient()
  const w = target?.workflow
  const effects = w ? drainEffects(w.counts) : []

  const confirm = async () => {
    if (!target) return
    const { repo, workflow } = target
    setBusy(true)
    try {
      await api.setActiveVersion(repo, workflow.meta.id, { version: null })
      invalidateWorkflowState(qc, repo)
      toast.success(`${workflow.meta.name} is now inactive`)
      close()
    } catch (e) {
      toast.error('Could not deactivate workflow', { description: e instanceof Error ? e.message : undefined })
    } finally {
      setBusy(false)
    }
  }

  return (
    <AlertDialog open={target !== null} onOpenChange={(o) => !o && !busy && close()}>
      <AlertDialogContent data-testid="deactivate-dialog">
        <AlertDialogHeader>
          <AlertDialogTitle>Deactivate {w?.meta.name}?</AlertDialogTitle>
          <AlertDialogDescription>
            The workflow stops taking issues and its board tab disappears. You can activate it again later.
          </AlertDialogDescription>
        </AlertDialogHeader>
        {effects.length > 0 ? (
          <ul data-testid="deactivate-effects" className="list-disc space-y-1 pl-5 text-sm">
            {effects.map((e) => <li key={e}>{e}</li>)}
          </ul>
        ) : (
          <p data-testid="deactivate-effects" className="text-sm text-muted-foreground">Nothing is queued or running on it.</p>
        )}
        <AlertDialogFooter>
          <AlertDialogCancel disabled={busy}>Cancel</AlertDialogCancel>
          <Button variant="destructive" data-testid="deactivate-confirm" disabled={busy} onClick={() => void confirm()}>
            {busy && <LoaderCircleIcon className="animate-spin" />} Deactivate
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
