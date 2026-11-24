import { useQuery } from '@tanstack/react-query'
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter,
  AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { api, qk } from '@/lib/api/client'
import { formatCost } from '@/lib/format-run'
import { useRepoId } from '@/lib/repo'
import { estimateRerunCost } from './lib/model'

/** "Rerun reviews" confirm: what happens, and what it costs (the previous reviewers' cost, summed). */
export function RerunReviewsDialog({
  open, onOpenChange, estimate, onConfirm, pending = false,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** undefined = still loading, null = unknown (no reviewer step to base it on) */
  estimate: number | null | undefined
  onConfirm: () => void
  pending?: boolean
}) {
  const cost = estimate === undefined ? 'Estimating…' : estimate === null ? 'unknown' : `≈ ${formatCost(estimate)}`
  return (
    <AlertDialog open={open} onOpenChange={onOpenChange}>
      <AlertDialogContent data-testid="rerun-dialog">
        <AlertDialogHeader>
          <AlertDialogTitle>Rerun the reviews?</AlertDialogTitle>
          <AlertDialogDescription>
            The reviewers run again on the pull request branch as it is now, including commits pushed by hand. Nothing is
            re-planned or re-coded, nothing is pushed, and labels stay as they are. The result is posted as a new comment on
            the PR.
          </AlertDialogDescription>
          <p className="text-sm" data-testid="rerun-estimate">
            Estimated cost: <span className="font-mono font-medium tabular-nums">{cost}</span>
          </p>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Keep as is</AlertDialogCancel>
          <AlertDialogAction data-testid="rerun-confirm" disabled={pending} onClick={onConfirm}>Rerun reviews</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}

/** The same confirm for a board card: loads the card's run to estimate the cost. */
export function RerunReviewsConfirm({
  run, onClose, onConfirm,
}: { run: { ticket: string; seq: number }; onClose: () => void; onConfirm: () => void }) {
  const repo = useRepoId()
  const detail = useQuery({ queryKey: qk.run(repo, run.ticket, run.seq), queryFn: () => api.getRun(repo, run.ticket, run.seq), staleTime: 10_000 })
  const estimate = detail.isError ? null : detail.data ? estimateRerunCost(detail.data.record) : undefined
  return <RerunReviewsDialog open onOpenChange={(o) => !o && onClose()} estimate={estimate} onConfirm={onConfirm} />
}
