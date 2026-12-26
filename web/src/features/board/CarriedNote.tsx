import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowUpFromLineIcon } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'
import { ConfirmSheet } from '@/components/confirm-sheet'
import { Button } from '@/components/ui/button'
import { api, qk } from '@/lib/api/client'
import { useOptionalRepoId } from '@/lib/repo'

/** #1489: "Rebase onto main" for a PR that still carries a merged blocker's commits. It asks first and lists the commits
 *  it drops (the server's read-only preview); the same dialog serves the card line and the card menu. */
export function RebaseDialog({ number, open, onClose }: { number: number; open: boolean; onClose: () => void }) {
  const repo = useOptionalRepoId() ?? ''
  const qc = useQueryClient()
  const preview = useQuery({ queryKey: ['repo', repo, 'stack-rebase', number], queryFn: () => api.stackRebasePreview(repo, number), enabled: open, staleTime: 0 })
  const rebase = useMutation({
    mutationFn: () => api.stackRebase(repo, number),
    onSuccess: (r) => {
      toast.success(r.changed ? `#${number} rebased onto ${r.base}` : `#${number} already sits on ${r.base}`)
      onClose()
      void qc.invalidateQueries({ queryKey: ['repo', repo, 'workflow'] })
      void qc.invalidateQueries({ queryKey: qk.runsAll(repo) })
    },
    onError: (e: unknown) => {
      onClose()
      toast.error('Could not rebase onto main', { description: e instanceof Error ? e.message : undefined })
    },
  })
  const p = preview.data
  return (
    <ConfirmSheet
      open={open}
      title={`Rebase #${number} onto ${p?.base ?? 'main'}?`}
      description="The PR keeps its own commits and drops the ones it carries from a merged ticket. It is pushed with a lease; the old head is kept."
      confirmLabel="Rebase onto main"
      pendingLabel="Rebasing…"
      pending={rebase.isPending}
      confirmDisabled={preview.isPending || preview.isError}
      testId="carried-rebase-dialog"
      confirmTestId="carried-rebase-confirm"
      onCancel={onClose}
      onConfirm={() => rebase.mutate()}
    >
      <div className="flex flex-col gap-1.5 text-xs" data-testid="carried-rebase-preview">
        {preview.isPending && <p className="text-muted-foreground">Looking at the commits…</p>}
        {preview.isError && <p className="text-status-fail-text">{preview.error instanceof Error ? preview.error.message : 'Could not read the commits'}</p>}
        {p && p.dropped.length === 0 && <p className="text-muted-foreground">No commits to drop: the PR is only moved onto {p.base}.</p>}
        {p && p.dropped.length > 0 && (
          <>
            <p className="font-medium">Drops {p.dropped.length} commit{p.dropped.length === 1 ? '' : 's'}:</p>
            <ul className="max-h-40 overflow-y-auto break-words text-muted-foreground">
              {p.dropped.map((c) => <li key={c.sha}><code>{c.sha}</code> {c.subject}</li>)}
            </ul>
          </>
        )}
        {p?.warnings.map((w) => <p key={w} className="text-status-warn-text">{w}</p>)}
      </div>
    </ConfirmSheet>
  )
}

/** The card line: "Carries #N's commits" with the button that opens the dialog. */
export function CarriedNote({ ticket, from }: { ticket: number; from: number }) {
  const [open, setOpen] = useState(false)
  return (
    <div data-testid={`carried-note-${ticket}`} className="flex flex-wrap items-center gap-x-2 gap-y-1 px-3 pb-3 text-xs leading-snug text-status-warn-text">
      <span className="min-w-0 flex-1 break-words">Carries #{from}’s commits</span>
      <Button type="button" size="sm" variant="outline" className="max-md:h-11" data-testid={`carried-rebase-${ticket}`} onClick={(e) => { e.stopPropagation(); setOpen(true) }}>
        <ArrowUpFromLineIcon aria-hidden /> Rebase onto main
      </Button>
      <RebaseDialog number={ticket} open={open} onClose={() => setOpen(false)} />
    </div>
  )
}
