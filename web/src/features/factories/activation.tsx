import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertCircleIcon, ChevronRightIcon, TriangleAlertIcon } from 'lucide-react'
import { toast } from 'sonner'
import { create } from 'zustand'
import { ResponsiveModal } from '@/components/responsive-modal'
import { Button } from '@/components/ui/button'
import { api, HttpError, qk } from '@/lib/api/client'
import type { ActivationError, RuntimeStatus, ValidationIssue } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'

/** Live runtime status (the SSE stream keeps this query fresh). */
export function useRuntimeStatus() {
  const repo = useRepoId()
  return useQuery<RuntimeStatus>({ queryKey: qk.runtime(repo), queryFn: () => api.getRuntime(repo), staleTime: 10_000 })
}

interface FailedActivation {
  name: string
  detail: string
  issues: ValidationIssue[]
}

interface ActivationDialogState {
  failed: FailedActivation | null
  show: (f: FailedActivation) => void
  close: () => void
}

export const useActivationDialog = create<ActivationDialogState>((set) => ({
  failed: null,
  show: (failed) => set({ failed }),
  close: () => set({ failed: null }),
}))

/** Parses the 422 body of PUT /api/runtime/active-factory; null for any other error. */
export function parseActivationError(err: unknown): { detail: string; issues: ValidationIssue[] } | null {
  if (!(err instanceof HttpError) || err.status !== 422) return null
  const body = err.body as Partial<ActivationError> | undefined
  const issues = Array.isArray(body?.issues) ? body.issues : []
  const detail = typeof body?.detail === 'string' ? body.detail : err.message
  return { detail, issues }
}

/** Activate a factory: toast on success, issues dialog on a 422. Resolves true when activated. */
export function useActivateFactory() {
  const qc = useQueryClient()
  const repo = useRepoId()
  const [pending, setPending] = useState<string | null>(null)
  const show = useActivationDialog((s) => s.show)

  const activate = async (name: string): Promise<boolean> => {
    setPending(name)
    try {
      await api.setActiveFactory(repo, name)
      await Promise.all([
        qc.invalidateQueries({ queryKey: qk.runtime(repo) }),
        qc.invalidateQueries({ queryKey: qk.board(repo) }),
      ])
      toast.success(`${name} is now the active factory`, { description: 'Issues with its trigger label will run through it.' })
      return true
    } catch (e) {
      const parsed = parseActivationError(e)
      if (parsed) show({ name, ...parsed })
      else toast.error('Could not activate factory', { description: e instanceof Error ? e.message : undefined })
      return false
    } finally {
      setPending(null)
    }
  }
  return { activate, pending }
}

/**
 * Lists why a factory cannot be activated. With `onPick`, issues that point at a node or edge are
 * clickable (the editor selects them).
 */
export function ActivationIssuesDialog({ onPick, onOpenEditor }: {
  onPick?: (issue: ValidationIssue) => void
  onOpenEditor?: (name: string) => void
}) {
  const failed = useActivationDialog((s) => s.failed)
  const close = useActivationDialog((s) => s.close)
  const issues = failed?.issues ?? []
  const errors = issues.filter((i) => i.severity === 'error').length
  return (
    <ResponsiveModal
      open={failed !== null}
      onOpenChange={(o) => !o && close()}
      title={failed ? `Can’t activate ${failed.name}` : 'Can’t activate'}
      description="Fix these problems in the editor and save, then try again. Only the saved version can be activated."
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
                const clickable = !!onPick && !!(i.node_id || i.edge_id)
                const Icon = i.severity === 'error' ? AlertCircleIcon : TriangleAlertIcon
                const body = (
                  <>
                    <Icon
                      aria-label={i.severity === 'error' ? 'Error' : 'Warning'}
                      className={cn('mt-0.5 size-4 shrink-0', i.severity === 'error' ? 'text-destructive' : 'text-status-warn')}
                    />
                    <span className="min-w-0 flex-1 text-sm leading-snug">{i.message}</span>
                    {clickable && <ChevronRightIcon className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />}
                  </>
                )
                return (
                  <li key={`${i.code}-${i.node_id}-${i.edge_id}-${idx}`}>
                    {clickable ? (
                      <button
                        type="button"
                        data-testid="activation-issue"
                        data-severity={i.severity}
                        onClick={() => { onPick!(i); close() }}
                        className="flex min-h-11 w-full items-start gap-2.5 px-3 py-2.5 text-left outline-none hover:bg-muted focus-visible:bg-muted"
                      >
                        {body}
                      </button>
                    ) : (
                      <div data-testid="activation-issue" data-severity={i.severity} className="flex items-start gap-2.5 px-3 py-2.5">
                        {body}
                      </div>
                    )}
                  </li>
                )
              })}
            </ul>
          </>
        )}
        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button type="button" variant="ghost" className="max-md:h-11" onClick={close}>Close</Button>
          {failed && onOpenEditor && (
            <Button type="button" className="max-md:h-11" onClick={() => { const n = failed.name; close(); onOpenEditor(n) }}>
              Open in editor
            </Button>
          )}
        </div>
      </div>
    </ResponsiveModal>
  )
}
