import { useState } from 'react'
import { CheckIcon, EyeIcon, LoaderCircleIcon, TicketPlusIcon, XIcon } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { createdNotPlacedOf } from '@/lib/api/created-not-placed'
import type { FollowUpFixed, FollowUpPick } from '@/lib/api/types'
import { ConfirmCloseDialog } from './Dialogs'
import { useFollowUpOps } from './hooks'

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e))

/** One of the picks of "Top 5 worth doing". Create makes the issue from the drafted text on the chosen board (in Ready)
 *  and then links every source follow-up to it. The new issue number is kept, so a failed link is retried without
 *  creating a second issue. */
export interface PickState { created?: { number: number; url: string }; linked?: boolean }

export function PickCard({ pick, index, board, pendingIds, state, onState }: {
  pick: FollowUpPick; index: number; board: string | null; pendingIds: Set<number> | null
  /** What the chat kept of this pick, so a remount shows "Created #N" again; `onState` hands it changes. */
  state?: PickState; onState?: (patch: PickState) => void
}) {
  const ops = useFollowUpOps()
  const [created, setCreatedLocal] = useState<{ number: number; url: string } | null>(state?.created ?? null)
  const [linked, setLinkedLocal] = useState(state?.linked ?? false)
  const setCreated = (c: { number: number; url: string }) => { setCreatedLocal(c); onState?.({ created: c }) }
  const setLinked = (l: boolean) => { setLinkedLocal(l); onState?.({ linked: l }) }
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [preview, setPreview] = useState(false)
  // sources that were closed or turned into a ticket elsewhere since the answer (only known once the list is loaded)
  const gone = !pendingIds || linked ? [] : pick.source_ids.filter((id) => !pendingIds.has(id))

  const create = async () => {
    if (busy || !board) return
    setBusy(true)
    setError(null)
    let made = created
    try {
      if (!made) {
        try {
          const c = await ops.createIssue({ title: pick.draft.title, body: pick.draft.body, workflow: board, start: true })
          made = { number: c.number, url: c.url }
        } catch (e) {
          // the issue exists but could not be placed: keep its number, so a retry never opens a second one
          const placed = createdNotPlacedOf(e)
          if (!placed) throw e
          made = { number: placed.number, url: placed.url }
        }
        setCreated(made)
      }
      await ops.link({ ids: pick.source_ids, issue_number: made.number, issue_url: made.url || undefined })
      setLinked(true)
    } catch (e) {
      setError(errText(e))
    } finally {
      setBusy(false)
      ops.refresh().catch(() => {})  // a stale list is not an error of the action
    }
  }

  const number = created?.number
  return (
    <div role="group" aria-label={`Pick ${index + 1}: ${pick.title}`} data-testid="pick-card" className="w-full rounded-xl border bg-card p-3 text-sm shadow-xs">
      <div className="flex items-start gap-2">
        <span className="grid size-6 shrink-0 place-items-center rounded-full bg-muted text-xs font-semibold" aria-hidden>{index + 1}</span>
        <h3 className="min-w-0 flex-1 font-medium break-words">{pick.title}</h3>
      </div>
      <p className="mt-1.5 break-words text-muted-foreground">{pick.why}</p>
      <div className="mt-2 flex flex-wrap items-center gap-1.5">
        {pick.impact && <Badge variant="outline" data-testid="pick-impact">Impact {pick.impact}</Badge>}
        {pick.effort && <Badge variant="outline" data-testid="pick-effort">Effort {pick.effort}</Badge>}
        <span className="text-xs text-muted-foreground" data-testid="pick-sources">
          {pick.source_ids.map((id) => `#${id}`).join(' ')}
        </span>
      </div>
      {pick.files.length > 0 && (
        <p className="mt-1.5 font-mono text-xs break-all text-muted-foreground" data-testid="pick-files">{pick.files.join(', ')}</p>
      )}
      {gone.length > 0 && (
        <p className="mt-2 text-xs text-status-fail-text" data-testid="pick-gone">
          {gone.length === 1 ? `#${gone[0]} is` : `${gone.map((i) => `#${i}`).join(' ')} are`} no longer open, so this pick is out of date.{number ? ` Ticket #${number} was already created.` : ''}
        </p>
      )}
      {error && (
        <p role="alert" className="mt-2 text-xs break-words text-status-fail-text" data-testid="pick-error">
          {number ? `Created #${number}, but linking the follow-ups failed: ${error}` : `Could not create the ticket: ${error}`}
        </p>
      )}
      <div className="mt-3 flex flex-wrap gap-2">
        {linked && number ? (
          <p role="status" className="inline-flex min-h-9 items-center gap-1.5 text-sm font-medium" data-testid="pick-done">
            <CheckIcon className="size-4" aria-hidden />
            {created?.url ? <a href={created.url} target="_blank" rel="noopener noreferrer" className="underline-offset-2 hover:underline touch-target-inline">Created #{number}</a> : `Created #${number}`}
            <span className="font-normal text-muted-foreground">in Ready</span>
          </p>
        ) : (
          <Button type="button" size="sm" onClick={() => void create()} disabled={busy || (!board && !number) || gone.length > 0} data-testid="pick-create" className="max-md:min-h-11">
            {busy ? <LoaderCircleIcon className="animate-spin motion-reduce:animate-none" /> : <TicketPlusIcon />}
            {number ? 'Retry linking' : 'Create ticket in Ready'}
          </Button>
        )}
        <Button type="button" size="sm" variant="outline" onClick={() => setPreview(true)} data-testid="pick-preview" className="max-md:min-h-11">
          <EyeIcon /> Preview
        </Button>
      </div>
      {!board && !number && !linked && <p className="mt-2 text-xs text-muted-foreground">Pick a board to create it in.</p>}
      <Dialog open={preview} onOpenChange={setPreview}>
        <DialogContent className="max-h-[85dvh] overflow-y-auto sm:max-w-xl" data-testid="pick-preview-dialog">
          <DialogHeader>
            <DialogTitle className="break-words">{pick.draft.title}</DialogTitle>
            <DialogDescription>The ticket as it will be created.</DialogDescription>
          </DialogHeader>
          <pre className="font-sans text-sm break-words whitespace-pre-wrap" data-testid="pick-preview-body">{pick.draft.body}</pre>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => setPreview(false)} className="max-md:min-h-11">Close</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}

/** The follow-ups the agent found already fixed, with one button to close them all. */
export function FixedList({ fixed, pendingIds }: { fixed: FollowUpFixed[]; pendingIds: Set<number> | null }) {
  const ops = useFollowUpOps()
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const open = pendingIds ? fixed.filter((f) => pendingIds.has(f.id)) : fixed
  const close = async () => {
    setConfirm(false)
    setBusy(true)
    setError(null)
    try {
      await ops.closeMany(open.map((f) => f.id))
      setDone(true)
    } catch (e) {
      setError(errText(e))
    } finally {
      setBusy(false)
      ops.refresh().catch(() => {})  // a stale list is not an error of the action
    }
  }
  if (fixed.length === 0) return null
  return (
    <div role="group" aria-label="Looks already fixed" data-testid="fixed-list" className="w-full rounded-xl border bg-card p-3 text-sm shadow-xs">
      <p className="mb-1 text-xs font-medium tracking-wide text-muted-foreground uppercase">Looks already fixed</p>
      <ul className="space-y-1.5">
        {fixed.map((f) => (
          <li key={f.id} className="break-words" data-testid="fixed-item">
            <span className="font-mono text-xs text-muted-foreground">#{f.id}</span> {f.summary}
            {f.reason && <span className="text-muted-foreground"> — {f.reason}</span>}
          </li>
        ))}
      </ul>
      {error && <p role="alert" className="mt-2 text-xs break-words text-status-fail-text" data-testid="fixed-error">Could not close them: {error}</p>}
      {done || open.length === 0 ? (
        <p role="status" className="mt-2 inline-flex items-center gap-1.5 text-sm font-medium" data-testid="fixed-done"><CheckIcon className="size-4" aria-hidden /> Closed</p>
      ) : (
        <Button type="button" size="sm" variant="outline" onClick={() => setConfirm(true)} disabled={busy} data-testid="fixed-close" className="mt-3 max-md:min-h-11">
          {busy ? <LoaderCircleIcon className="animate-spin motion-reduce:animate-none" /> : <XIcon />}
          Close these {open.length}
        </Button>
      )}
      {confirm && <ConfirmCloseDialog count={open.length} onCancel={() => setConfirm(false)} onConfirm={() => void close()} />}
    </div>
  )
}
