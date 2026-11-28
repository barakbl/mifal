import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import { activeWorkflows, useWorkflows } from '@/features/workflows/hooks'
import type { FixedFollowUp, FollowUp } from '@/lib/api/types'
import { compareRank } from './grouping'

const MAX_TITLE = 256

/** The board to create in: the one picked, else `preferred` while it is active, else the first active board. */
export function BoardPicker({ preferred, value, onChange, id }: { preferred?: string | null; value: string | null; onChange: (v: string) => void; id: string }) {
  const q = useWorkflows()
  const boards = activeWorkflows(q.data)
  const current = value ?? (boards.some((b) => b.meta.id === preferred) ? preferred! : boards[0]?.meta.id ?? '')
  const items = boards.map((b) => ({ value: b.meta.id, label: b.meta.name }))
  if (q.isPending) return <p className="text-sm text-muted-foreground">Loading boards…</p>
  if (boards.length === 0) return <p className="text-sm text-destructive" role="alert">No active workflow to create the ticket in.</p>
  return (
    <Select value={current} items={items} onValueChange={(v) => onChange(v as string)}>
      <SelectTrigger id={id} data-testid="board-picker" aria-label="Board" className="w-full max-md:h-11">
        <SelectValue />
      </SelectTrigger>
      <SelectContent alignItemWithTrigger={false}>
        {items.map((b) => <SelectItem key={b.value} value={b.value} className="min-h-11 md:min-h-0">{b.label}</SelectItem>)}
      </SelectContent>
    </Select>
  )
}

export function useBoard(preferred?: string | null) {
  const q = useWorkflows()
  const boards = activeWorkflows(q.data)
  const [picked, setPicked] = useState<string | null>(null)
  const value = picked ?? (boards.some((b) => b.meta.id === preferred) ? preferred! : boards[0]?.meta.id ?? null)
  return { value, setPicked, ready: value != null }
}

/** Runs `task` while the dialog stays open: busy while it runs, an inline error when it fails, so the draft survives. */
function useSubmit(task: () => Promise<void>) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const submit = async () => {
    setBusy(true)
    setError(null)
    try {
      await task()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
      setBusy(false)
    }
  }
  return { busy, error, submit }
}

function SubmitError({ error }: { error: string | null }) {
  return error ? <p role="alert" className="text-sm break-words text-destructive" data-testid="dialog-error">{error}</p> : null
}

/** `onCreate` resolves when the ticket exists (the page then closes the dialog) and rejects to keep it open. */
export function CreateTicketDialog({ item, onCancel, onCreate }: { item: FollowUp; onCancel: () => void; onCreate: (workflow: string) => Promise<void> }) {
  const board = useBoard(item.workflow_id)
  const send = useSubmit(async () => { if (board.value) await onCreate(board.value) })
  return (
    <Dialog open onOpenChange={(o) => { if (!o && !send.busy) onCancel() }}>
      <DialogContent data-testid="create-ticket-dialog">
        <DialogHeader>
          <DialogTitle>Create ticket</DialogTitle>
          <DialogDescription className="break-words">{item.summary}</DialogDescription>
        </DialogHeader>
        <label htmlFor="fu-board" className="text-sm font-medium">Board</label>
        <BoardPicker id="fu-board" preferred={item.workflow_id} value={board.value} onChange={board.setPicked} />
        <p className="text-xs text-muted-foreground">The ticket is created in the board&apos;s Backlog.</p>
        <SubmitError error={send.error} />
        <DialogFooter>
          <Button type="button" variant="outline" disabled={send.busy} onClick={onCancel}>Cancel</Button>
          <Button type="button" disabled={!board.ready || send.busy} onClick={() => void send.submit()}>{send.busy ? 'Creating…' : 'Create ticket'}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

const flat = (t: string) => t.split('\n').map((l) => l.trim()).filter(Boolean).join(' ')

/** The draft of one ticket from several items: the top-ranked summary as the title, every item in the body. */
export function draftFrom(items: FollowUp[]): { title: string; body: string } {
  const sorted = [...items].sort(compareRank)
  const first = flat(sorted[0]?.summary ?? 'Follow-ups')
  const suffix = sorted.length > 1 ? ` (and ${sorted.length - 1} more)` : ''
  const title = (first.length + suffix.length > MAX_TITLE ? first.slice(0, MAX_TITLE - suffix.length - 1) + '…' : first) + suffix
  const body = sorted.map((it) => {
    const lines = [`- ${flat(it.summary)}`]
    if (it.detail) lines.push(`  Fix: ${flat(it.detail)}`)
    if (it.file) lines.push(`  Where: ${it.file}${it.line ? `:${it.line}` : ''}`)
    lines.push(`  From: ticket #${it.run_ticket}, run ${it.run_seq}${it.pr_url ? `, ${it.pr_url}` : ''}`)
    return lines.join('\n')
  }).join('\n\n')
  return { title, body }
}

export function MergeTicketDialog({ items, onCancel, onCreate }: { items: FollowUp[]; onCancel: () => void; onCreate: (v: { title: string; body: string; workflow: string }) => Promise<void> }) {
  const first = [...items].sort(compareRank)[0]
  const board = useBoard(first?.workflow_id)
  const [draft, setDraft] = useState(() => draftFrom(items))
  const title = draft.title.trim()
  const send = useSubmit(async () => { if (board.value) await onCreate({ title, body: draft.body, workflow: board.value }) })
  return (
    <Dialog open onOpenChange={(o) => { if (!o && !send.busy) onCancel() }}>
      <DialogContent className="sm:max-w-xl" data-testid="merge-ticket-dialog">
        <DialogHeader>
          <DialogTitle>One ticket from {items.length} items</DialogTitle>
          <DialogDescription>Edit the draft, then create it. Every selected item is linked to the new ticket.</DialogDescription>
        </DialogHeader>
        <label htmlFor="fu-merge-title" className="text-sm font-medium">Title</label>
        <Input id="fu-merge-title" data-testid="merge-title" maxLength={MAX_TITLE} value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} />
        <label htmlFor="fu-merge-body" className="text-sm font-medium">Description</label>
        <Textarea id="fu-merge-body" data-testid="merge-body" rows={9} className="font-mono text-xs" value={draft.body} onChange={(e) => setDraft({ ...draft, body: e.target.value })} />
        <label htmlFor="fu-merge-board" className="text-sm font-medium">Board</label>
        <BoardPicker id="fu-merge-board" preferred={first?.workflow_id} value={board.value} onChange={board.setPicked} />
        <SubmitError error={send.error} />
        <DialogFooter>
          <Button type="button" variant="outline" disabled={send.busy} onClick={onCancel}>Cancel</Button>
          <Button type="button" disabled={!board.ready || !title || send.busy} onClick={() => void send.submit()}>{send.busy ? 'Creating…' : 'Create ticket'}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

export function FixedDialog({ items, fixed, onCancel, onConfirm }: { items: FollowUp[]; fixed: FixedFollowUp[]; onCancel: () => void; onConfirm: (ids: number[]) => void }) {
  const byId = new Map(items.map((i) => [i.id, i]))
  const rows = fixed.filter((f) => byId.has(f.id))
  const [off, setOff] = useState<ReadonlySet<number>>(new Set())
  const ids = rows.filter((r) => !off.has(r.id)).map((r) => r.id)
  return (
    <Dialog open onOpenChange={(o) => { if (!o) onCancel() }}>
      <DialogContent className="sm:max-w-xl" data-testid="fixed-dialog">
        <DialogHeader>
          <DialogTitle>{rows.length} {rows.length === 1 ? 'item looks' : 'items look'} already fixed</DialogTitle>
          <DialogDescription>The cited file or line no longer exists on the main branch. Untick any you want to keep.</DialogDescription>
        </DialogHeader>
        <ul className="max-h-[50dvh] space-y-2 overflow-y-auto">
          {rows.map((r) => (
            <li key={r.id}>
              <label className="flex cursor-pointer items-start gap-3 rounded-lg border p-2.5 has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-ring">
                <input
                  type="checkbox"
                  className="mt-1 size-4 shrink-0 accent-primary max-md:size-5"
                  checked={!off.has(r.id)}
                  onChange={(e) => setOff((cur) => { const n = new Set(cur); if (e.target.checked) n.delete(r.id); else n.add(r.id); return n })}
                />
                <span className="min-w-0">
                  <span className="block text-sm font-medium break-words">{byId.get(r.id)?.summary}</span>
                  <span className="block text-xs break-words text-muted-foreground">{r.reason}</span>
                </span>
              </label>
            </li>
          ))}
        </ul>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onCancel}>Cancel</Button>
          <Button type="button" disabled={ids.length === 0} onClick={() => onConfirm(ids)}>Close {ids.length}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** Asks before closing several items at once: a closed item cannot be reopened from the page. */
export function ConfirmCloseDialog({ count, onCancel, onConfirm }: { count: number; onCancel: () => void; onConfirm: () => void }) {
  return (
    <Dialog open onOpenChange={(o) => { if (!o) onCancel() }}>
      <DialogContent data-testid="confirm-close-dialog">
        <DialogHeader>
          <DialogTitle>Close {count} items?</DialogTitle>
          <DialogDescription>They are closed without a ticket and leave this list. A closed item cannot be reopened from here.</DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onCancel}>Cancel</Button>
          <Button type="button" variant="destructive" data-testid="confirm-close" onClick={onConfirm}>Close {count} items</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
