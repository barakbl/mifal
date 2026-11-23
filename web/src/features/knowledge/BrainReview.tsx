import { useMemo, useState } from 'react'
import { AlertTriangleIcon, CheckIcon, ExternalLinkIcon, LoaderCircleIcon, RefreshCwIcon, SparklesIcon, UnlinkIcon, ClockIcon, GitPullRequestIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import type { BrainNote, BrainPendingNote, BrainView } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { useBrain, useBrainActions } from './hooks'

const CHANGE_LABEL = { added: 'New', modified: 'Changed', deleted: 'Removed' } as const

function Badge({ children, tone = 'muted', testId }: { children: React.ReactNode; tone?: 'muted' | 'warn' | 'good' | 'bad'; testId?: string }) {
  return (
    <span
      data-testid={testId}
      className={cn(
        'inline-flex h-5 items-center gap-1 rounded-full px-2 text-[11px] font-medium',
        tone === 'muted' && 'bg-muted text-muted-foreground',
        tone === 'warn' && 'bg-amber-500/15 text-amber-700 dark:text-amber-300',
        tone === 'good' && 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300',
        tone === 'bad' && 'bg-red-500/15 text-red-700 dark:text-red-300',
      )}
    >
      {children}
    </span>
  )
}

function DiffView({ diff }: { diff: string }) {
  const lines = diff.split('\n').filter((l) => !/^(diff --git|index |--- |\+\+\+ )/.test(l))
  return (
    <pre className="max-h-80 overflow-auto rounded-lg border bg-muted/40 p-3 font-mono text-xs leading-relaxed" data-testid="note-diff">
      {lines.map((l, i) => (
        <span key={i} className={cn('block whitespace-pre-wrap break-words', l.startsWith('+') && 'bg-emerald-500/10 text-emerald-800 dark:text-emerald-300', l.startsWith('-') && 'bg-red-500/10 text-red-800 dark:text-red-300', l.startsWith('@@') && 'text-muted-foreground')}>
          {l || ' '}
        </span>
      ))}
    </pre>
  )
}

function PendingCard({ note, accepted, reason, onToggle, onReason }: {
  note: BrainPendingNote; accepted: boolean; reason: string; onToggle: () => void; onReason: (v: string) => void
}) {
  const id = `pending-${note.id.replace(/[^a-z0-9]+/gi, '-')}`
  return (
    <li data-testid={`pending-${note.id}`} className={cn('rounded-xl border bg-card p-4 shadow-[var(--shadow-card)] transition-colors', !accepted && 'border-dashed bg-card/60')}>
      <div className="flex items-start gap-3">
        <input
          id={id} type="checkbox" checked={accepted} onChange={onToggle}
          aria-label={`Accept ${note.title}`} data-testid="note-check"
          className="mt-1 size-5 shrink-0 cursor-pointer accent-foreground max-md:size-6"
        />
        <div className="min-w-0 flex-1">
          <label htmlFor={id} className="flex cursor-pointer flex-wrap items-center gap-x-2 gap-y-1">
            <span className="text-sm font-semibold">{note.title}</span>
            <Badge tone={note.change === 'deleted' ? 'bad' : note.change === 'added' ? 'good' : 'muted'}>{CHANGE_LABEL[note.change]}</Badge>
            <Badge>{note.type}</Badge>
            {note.team && <Badge tone="warn">team</Badge>}
          </label>
          <p className="mt-0.5 break-all font-mono text-xs text-muted-foreground">{note.path}</p>
          <details className="group mt-2">
            <summary className="cursor-pointer text-xs font-medium text-muted-foreground select-none hover:text-foreground">Show changes</summary>
            <div className="mt-2"><DiffView diff={note.diff} /></div>
          </details>
          {!accepted && (
            <label className="mt-3 block text-xs font-medium">
              Why not? <span className="font-normal text-muted-foreground">The librarian reads this next time.</span>
              <textarea
                value={reason} onChange={(e) => onReason(e.target.value)} rows={2} maxLength={500}
                data-testid="note-reason" placeholder="Optional reason"
                className="mt-1 block w-full resize-y rounded-lg border bg-background px-3 py-2 text-sm font-normal outline-none focus-visible:ring-2 focus-visible:ring-ring"
              />
            </label>
          )}
        </div>
      </div>
    </li>
  )
}

function Pending({ view }: { view: BrainView }) {
  const { approve, reject } = useBrainActions()
  const notes = view.pending.notes
  const [rejected, setRejected] = useState<Set<string>>(new Set())
  const [reasons, setReasons] = useState<Record<string, string>>({})
  const accepted = notes.filter((n) => !rejected.has(n.id))
  const busy = approve.isPending || reject.isPending

  const toggle = (id: string) =>
    setRejected((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n })
  const submit = () =>
    approve.mutate(
      { accepted: accepted.map((n) => n.id), reasons: Object.fromEntries([...rejected].filter((id) => reasons[id]?.trim()).map((id) => [id, reasons[id].trim()])) },
      { onSuccess: () => { setRejected(new Set()); setReasons({}) } },
    )

  return (
    <div data-testid="brain-pending" className="space-y-3">
      <ul className="space-y-3" aria-label="Pending notes">
        {notes.map((n) => (
          <PendingCard key={n.id} note={n} accepted={!rejected.has(n.id)} reason={reasons[n.id] ?? ''} onToggle={() => toggle(n.id)} onReason={(v) => setReasons((r) => ({ ...r, [n.id]: v }))} />
        ))}
      </ul>
      <div data-testid="approve-bar" className="sticky bottom-3 z-10 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl border bg-card/95 px-4 py-3 shadow-lg backdrop-blur max-md:bottom-[calc(4.5rem+env(safe-area-inset-bottom))]">
        <p className="min-w-0 flex-1 basis-40 text-sm font-medium" data-testid="approve-summary">
          {accepted.length} of {notes.length} {notes.length === 1 ? 'note' : 'notes'} will be merged
        </p>
        <Button type="button" variant="outline" className="max-md:h-11 max-md:flex-1" disabled={busy} onClick={() => reject.mutate()} data-testid="discard-all">
          Discard all
        </Button>
        <Button type="button" className="max-md:h-11 max-md:flex-1" disabled={busy || accepted.length === 0} onClick={submit} data-testid="approve">
          {approve.isPending ? <LoaderCircleIcon className="animate-spin" /> : <CheckIcon />} Approve {accepted.length}
        </Button>
      </div>
    </div>
  )
}

function NoteRow({ note }: { note: BrainNote }) {
  return (
    <li data-testid={`note-${note.id}`} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3">
      <div className="min-w-0 flex-1 basis-56">
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm font-medium">
          <span className="break-words">{note.title}</span>
          <Badge>{note.type}</Badge>
          {note.team && <Badge tone="good">team</Badge>}
          {note.stale && <Badge tone="warn" testId="badge-stale"><ClockIcon className="size-3" aria-hidden /> stale</Badge>}
          {note.orphan && <Badge tone="warn" testId="badge-orphan"><UnlinkIcon className="size-3" aria-hidden /> orphan</Badge>}
        </p>
        {note.summary && <p className="mt-0.5 line-clamp-2 text-xs text-muted-foreground">{note.summary}</p>}
      </div>
      {note.obsidian_url && (
        <a href={note.obsidian_url} data-testid="open-obsidian" className="inline-flex items-center gap-1 text-xs font-medium underline underline-offset-2 max-md:min-h-11 max-md:items-center">
          Open in Obsidian <ExternalLinkIcon className="size-3" aria-hidden />
        </a>
      )}
    </li>
  )
}

function Notes({ view }: { view: BrainView }) {
  const { promote } = useBrainActions()
  const [filter, setFilter] = useState('')
  const f = filter.trim().toLowerCase()
  const notes = useMemo(() => view.notes.filter((n) => !f || `${n.title} ${n.summary} ${n.type}`.toLowerCase().includes(f)), [view.notes, f])
  const team = view.notes.filter((n) => n.team).length
  return (
    <section aria-labelledby="notes-title" data-testid="brain-notes">
      <div className="mb-3 flex flex-wrap items-end gap-x-3 gap-y-2">
        <h3 id="notes-title" className="min-w-0 flex-1 text-sm font-semibold">Notes <span className="font-normal text-muted-foreground">({view.notes.length})</span></h3>
        {team > 0 && (
          <Button type="button" size="sm" variant="outline" className="max-md:h-11" disabled={promote.isPending} onClick={() => promote.mutate()} data-testid="promote-team">
            {promote.isPending ? <LoaderCircleIcon className="animate-spin" /> : <GitPullRequestIcon />} Promote {team} team {team === 1 ? 'note' : 'notes'} to CLAUDE.md
          </Button>
        )}
        <input
          type="search" value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter notes" aria-label="Filter notes"
          className="h-9 w-full rounded-lg border bg-background px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring sm:w-56 max-md:h-11"
        />
      </div>
      {view.notes.length === 0 ? (
        <div data-testid="empty-notes" className="flex flex-col items-center rounded-xl border border-dashed bg-card/50 px-6 py-12 text-center">
          <div aria-hidden className="mb-3 grid size-10 place-items-center rounded-full bg-muted text-muted-foreground"><SparklesIcon className="size-5" /></div>
          <h4 className="text-sm font-semibold">The brain is empty</h4>
          <p className="mt-1 max-w-sm text-sm text-balance text-muted-foreground">After a run, the librarian turns what happened into linked notes. You approve them here before agents can read them.</p>
        </div>
      ) : notes.length === 0 ? (
        <p className="rounded-xl border border-dashed px-4 py-6 text-center text-sm text-muted-foreground">No note matches “{filter}”.</p>
      ) : (
        <ul className="divide-y rounded-xl border bg-card shadow-[var(--shadow-card)]" aria-label="Notes">
          {notes.map((n) => <NoteRow key={n.id} note={n} />)}
        </ul>
      )}
    </section>
  )
}

function BrainBody({ view }: { view: BrainView }) {
  const { update } = useBrainActions()
  const updating = view.pending.updating || update.isPending
  const pending = view.pending.notes
  // a fresh pending diff starts with every note ticked
  const key = `${view.pending.branch ?? ''}:${view.pending.created_at ?? ''}:${pending.map((n) => n.id).join(',')}`
  return (
    <section aria-labelledby="brain-title" data-testid="knowledge-brain" className="space-y-6">
      <div className="flex flex-wrap items-end gap-x-3 gap-y-2">
        <div className="min-w-0 flex-1 basis-64">
          <h2 id="brain-title" className="text-base font-semibold tracking-tight">Brain</h2>
          <p className="mt-0.5 text-sm text-muted-foreground">What agents learned, compiled into notes. Agents read a note only after you approve it.</p>
        </div>
        <Button type="button" variant="outline" className="max-md:h-11 max-md:w-full" disabled={updating} onClick={() => update.mutate()} data-testid="update-brain">
          {updating ? <LoaderCircleIcon className="animate-spin" /> : <RefreshCwIcon />} {updating ? 'Updating…' : 'Update brain now'}
        </Button>
      </div>

      {view.pending.error && (
        <p role="alert" className="flex items-start gap-2 rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm"><AlertTriangleIcon className="mt-0.5 size-4 shrink-0" aria-hidden /> {view.pending.error}</p>
      )}
      {updating && (
        <p data-testid="brain-updating" role="status" className="flex items-center gap-2 rounded-xl border bg-card px-4 py-3 text-sm text-muted-foreground"><LoaderCircleIcon className="size-4 animate-spin" aria-hidden /> The librarian is compiling notes…</p>
      )}
      {pending.length > 0 ? (
        <div>
          <h3 className="mb-3 text-sm font-semibold">Pending changes <span className="font-normal text-muted-foreground">({pending.length})</span></h3>
          <Pending key={key} view={view} />
        </div>
      ) : (
        !updating && (
          <p data-testid="empty-pending" className="rounded-xl border border-dashed bg-card/50 px-4 py-6 text-center text-sm text-muted-foreground">
            Nothing to review{view.raw_waiting > 0 ? ` · ${view.raw_waiting} raw ${view.raw_waiting === 1 ? 'entry is' : 'entries are'} waiting for the librarian` : ''}.
          </p>
        )
      )}

      <Notes view={view} />

      {view.lint.length > 0 && (
        <details data-testid="brain-lint" className="rounded-xl border bg-card px-4 py-3 text-sm">
          <summary className="cursor-pointer font-medium select-none">{view.lint.length} {view.lint.length === 1 ? 'problem' : 'problems'} found by lint</summary>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-xs text-muted-foreground">{view.lint.map((l, i) => <li key={i} className="break-words">{l}</li>)}</ul>
        </details>
      )}
      <p data-testid="brain-dir" className="text-xs leading-relaxed text-muted-foreground">
        The vault is a folder of markdown you can open in Obsidian: <code className="break-all font-mono">{view.brain_dir}</code>
      </p>
    </section>
  )
}

function BrainSkeleton() {
  return (
    <div className="space-y-3" aria-busy="true" aria-label="Loading the brain">
      <Skeleton className="h-8 w-full sm:w-80" />
      {[0, 1].map((i) => (
        <div key={i} className="space-y-3 rounded-xl border bg-card p-5">
          <Skeleton className="h-5 w-2/3" />
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-4/5" />
        </div>
      ))}
    </div>
  )
}

export function BrainReview({ renderError }: { renderError: (error: Error, retry: () => void, retrying: boolean) => React.ReactNode }) {
  const q = useBrain()
  if (q.isPending) return <BrainSkeleton />
  if (q.isError) return <>{renderError(q.error as Error, () => void q.refetch(), q.isFetching)}</>
  return <BrainBody view={q.data} />
}
