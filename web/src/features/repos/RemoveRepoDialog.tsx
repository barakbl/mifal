import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { LoaderCircleIcon } from 'lucide-react'
import { toast } from 'sonner'
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { api, HttpError, qk } from '@/lib/api/client'
import type { RepoSummary } from '@/lib/api/types'

const LIVE = new Set(['queued', 'running', 'interrupted'])

function isRunsActive(e: unknown): boolean {
  if (!(e instanceof HttpError) || e.status !== 409) return false
  const b = e.body as { reason?: string; detail?: { reason?: string } } | undefined
  return b?.reason === 'runs_active' || b?.detail?.reason === 'runs_active'
}

/**
 * Unregister a repo (files untouched). On 409 `runs_active` it offers "Pause and cancel runs": pause the
 * runtime, cancel each live run (issue runs and the explore run), then retry the removal.
 */
export function RemoveRepoDialog({ repo, onClose, onRemoved }: {
  repo: RepoSummary | null
  onClose: () => void
  onRemoved?: (repo: RepoSummary) => void
}) {
  const qc = useQueryClient()
  const [active, setActive] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const close = () => { setActive(false); setError(null); onClose() }

  const remove = useMutation({
    mutationFn: async (cancelRuns: boolean) => {
      if (!repo) return
      if (cancelRuns) {
        // pause first so nothing new starts, then cancel every live run: the full list, not the summary's
        // `live` (it holds the newest five only), and the explore run through its own endpoint
        if (repo.runtime?.state !== 'paused') await api.pauseRuntime(repo.id).catch(() => {})
        const runs = await api.listRuns(repo.id).catch(() => repo.live)
        const live = runs.filter((r) => LIVE.has(r.status))
        await Promise.allSettled(
          live.map((r) => (/^\d+$/.test(r.ticket) ? api.cancelIssue(repo.id, Number(r.ticket)) : api.cancelExplore(repo.id))),
        )
      }
      try {
        await api.removeRepo(repo.id)
      } catch (e) {
        // a cancelled run can take a moment to wind down (its agent is stopped, its worktree cleaned up)
        if (cancelRuns && isRunsActive(e)) throw new Error('Runs are still stopping. Wait a moment and try again.')
        throw e
      }
    },
    onSuccess: async () => {
      if (!repo) return
      const gone = repo
      qc.removeQueries({ queryKey: qk.repo(gone.id) })
      await qc.invalidateQueries({ queryKey: qk.repos })
      toast.success(`Removed ${gone.name}`, { description: 'Its files were left untouched.' })
      close()
      onRemoved?.(gone)
    },
    onError: (e: Error) => {
      if (isRunsActive(e)) { setActive(true); setError(null) } else setError(e.message)
    },
  })

  return (
    <AlertDialog open={repo !== null} onOpenChange={(o) => !o && !remove.isPending && close()}>
      <AlertDialogContent data-testid="remove-repo-dialog">
        <AlertDialogHeader>
          <AlertDialogTitle>Remove {repo?.name} from mifal?</AlertDialogTitle>
          <AlertDialogDescription>
            This only unregisters the repo. Its files, including the <span className="font-mono">.mifal</span> folder, stay where they are, and you can add it again later.
          </AlertDialogDescription>
        </AlertDialogHeader>
        {active && (
          <p role="alert" data-testid="remove-runs-active" className="rounded-lg border border-status-warn/40 bg-status-warn/10 p-3 text-sm">
            This repo has runs in progress. Pause it and cancel those runs to remove it.
          </p>
        )}
        {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
        <AlertDialogFooter>
          <AlertDialogCancel disabled={remove.isPending}>Cancel</AlertDialogCancel>
          <AlertDialogAction
            variant="destructive"
            data-testid={active ? 'remove-cancel-runs' : 'remove-confirm'}
            disabled={remove.isPending}
            onClick={(e) => { e.preventDefault(); setError(null); remove.mutate(active) }}
          >
            {remove.isPending && <LoaderCircleIcon className="animate-spin" />}
            {active ? 'Pause and cancel runs' : 'Remove'}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
