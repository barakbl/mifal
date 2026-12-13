import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { LoaderCircleIcon, RotateCwIcon } from 'lucide-react'
import { toast } from 'sonner'
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { api, qk } from '@/lib/api/client'
import type { UpdateState } from '@/lib/api/types'

/** Safe to restart: self-update works here, the checkout is not blocked, and no update is being applied. Running runs
 * do not matter: the restart stops them gracefully and they resume. */
export function canRestartNow(s: UpdateState | undefined): boolean {
  return s != null && ['up_to_date', 'available', 'done', 'failed'].includes(s.status)
}

export function restartDisabledReason(s: UpdateState | undefined): string | null {
  if (!s) return 'Checking…'
  switch (s.status) {
    case 'unavailable': return s.reason ?? 'Self-update is not available here.'
    case 'blocked': return s.reason ?? 'The checkout is blocked.'
    case 'waiting': case 'applying': return 'An update is in progress.'
    default: return null
  }
}

/** "Update & restart now": pulls the latest main, rebuilds the UI and restarts; running tasks are stopped and resume. */
export function RestartButton() {
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const update = useQuery({ queryKey: qk.update, queryFn: api.getUpdate, staleTime: 30_000, retry: false })
  const repos = useQuery({ queryKey: qk.repos, queryFn: api.listRepos, staleTime: 5_000 })
  const running = repos.data?.running_total ?? 0
  const merging = update.data?.merging ?? 0
  const go = useMutation({
    mutationFn: () => api.applyUpdate(false, true),
    onSuccess: (s) => { qc.setQueryData(qk.update, s); setOpen(false) },
    onError: (e: Error) => { setOpen(false); toast.error('Could not restart', { description: e.message }) },
  })
  const enabled = canRestartNow(update.data)
  const why = restartDisabledReason(update.data)
  const busy = go.isPending || update.data?.status === 'applying'
  return (
    <div className="grid gap-1.5">
      <Button
        variant="outline" className="w-full justify-center max-md:h-11 sm:w-fit" disabled={!enabled || busy}
        onClick={() => setOpen(true)} data-testid="restart-now"
      >
        {busy ? <LoaderCircleIcon className="animate-spin motion-reduce:animate-none" /> : <RotateCwIcon />}
        {busy ? `Updating mifal${update.data?.step ? `: ${update.data.step}` : ''}…` : 'Update & restart now'}
      </Button>
      {why && !busy && <p className="text-sm text-muted-foreground" data-testid="restart-why">{why}</p>}
      <AlertDialog open={open} onOpenChange={(o) => !go.isPending && setOpen(o)}>
        <AlertDialogContent data-testid="restart-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Restart mifal on the latest main?</AlertDialogTitle>
            <AlertDialogDescription data-testid="restart-dialog-text">
              {running > 0 && `${running} running ${running === 1 ? 'task' : 'tasks'} will be stopped and resume after the restart. `}
              {merging > 0 && `${merging} PR ${merging === 1 ? 'merge' : 'merges'} in progress will be stopped; each is retried once automatically after the restart. `}
              {running === 0 && merging === 0 && 'No tasks are running. '}
              mifal pulls main, rebuilds the UI and restarts; this page reloads by itself when the new version is up.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={go.isPending}>Cancel</AlertDialogCancel>
            <AlertDialogAction
              disabled={go.isPending} data-testid="restart-confirm"
              onClick={(e) => { e.preventDefault(); go.mutate() }}
            >
              {go.isPending ? 'Starting…' : 'Update & restart'}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
