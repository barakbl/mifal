import { Hint } from '@/components/hint'
import { useEffect, useMemo, useRef, useState } from 'react'
import { AlertTriangleIcon, ArrowDownIcon, ArrowUpIcon, CheckIcon, ExternalLinkIcon, LoaderCircleIcon, BotIcon, SparklesIcon, ClockIcon, GitPullRequestIcon, ScaleIcon, Undo2Icon } from 'lucide-react'
import { ABOVE_TAB_BAR } from '@/components/mobile-tab-bar'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import type { UseQueryResult } from '@tanstack/react-query'
import type { FactCheck, BrainAutoMerged, BrainCandidate, BrainDropped, BrainNote, BrainPendingNote, BrainRetiredNote, BrainRefusal, BrainView, KindStats, LearningStats } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { formatRelative } from '@/lib/format-run'
import { useChallenges, useFactChecks } from '@/features/challenger/hooks'
import { cardRef } from '@/features/challenger/lib'
import { Link } from 'react-router'
import { repoPath } from '@/lib/repo'
import { useRepoId } from '@/lib/repo'
import { ChallengeThis } from '@/features/challenger/ChallengeThis'
import { useBrain, useBrainActions, useRetiredNotes } from './hooks'
import { FactCheckBadge, factState, latestByNote } from './FactCheckBadge'
import { ReasonPicker } from './ReasonPicker'
import { NOTE_KINDS, NOT_CLASSIFIED, REFUSAL_LABEL, refusalReady, NOTE_SORT_LABEL, filterNotes, kindLabel, recheckLabel, sortNotes, type NoteSortDir, type NoteSortKey } from './lib'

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

function Explain({ label, value, testId }: { label: string; value: string; testId: string }) {
  const text = value.trim()
  return (
    <div data-testid={testId} className="min-w-0">
      <dt className="text-xs font-medium text-muted-foreground">{label}</dt>
      <dd className={cn('text-sm break-words', !text && 'text-muted-foreground italic')}>{text || 'No explanation was recorded for this note.'}</dd>
    </div>
  )
}

const TRIGGER_LABEL: Record<string, string> = {
  failure: 'A check or command failed',
  repair: 'A repair fixed something',
  answer: 'A person answered',
  observation: 'Seen in more than one run',
}

/** A `path:line` item links to the file on GitHub (the owner and name are in the note's path); anything else is text. */
function evidenceHref(item: string, notePath: string): string | null {
  const m = /^([\w@+./-]+\.\w+)(?::\s*(\d+)(?:-\d+)?)?$/.exec(item.trim())
  const repo = /^repos\/([^/]+\/[^/]+)\//.exec(notePath)
  if (!m || !repo || m[1].startsWith('/') || m[1].split('/').includes('..')) return null
  return `https://github.com/${repo[1]}/blob/HEAD/${m[1].split('/').map(encodeURIComponent).join('/')}${m[2] ? `#L${m[2]}` : ''}`
}

/** Where a fact came from: what triggered it, the evidence to check, and how many runs saw it. Only with the toggle on. */
function Provenance({ note }: { note: BrainPendingNote }) {
  const runs = note.runs ?? 0
  const evidence = note.evidence ?? []
  const trigger = note.trigger ?? ''
  if (!trigger && evidence.length === 0 && runs === 0) return null
  return (
    <>
      {trigger && (
        <div data-testid="note-trigger" className="min-w-0">
          <dt className="text-xs font-medium text-muted-foreground">What produced it</dt>
          <dd className="text-sm break-words">{TRIGGER_LABEL[trigger] ?? trigger}</dd>
        </div>
      )}
      {evidence.length > 0 && (
        <div data-testid="note-evidence" className="min-w-0">
          <dt className="text-xs font-medium text-muted-foreground">Evidence</dt>
          <dd>
            <ul className="space-y-0.5">
              {evidence.map((item, i) => {
                const href = evidenceHref(item, note.path)
                return (
                  <li key={i} className="font-mono text-xs break-all">
                    {href ? (
                      <a href={href} target="_blank" rel="noreferrer" aria-label={`${item} (opens GitHub)`} className="inline-flex items-baseline gap-1 underline underline-offset-2 hover:text-foreground">
                        {item}<ExternalLinkIcon className="size-3 shrink-0 self-center" aria-hidden />
                      </a>
                    ) : item}
                  </li>
                )
              })}
            </ul>
          </dd>
        </div>
      )}
      {runs > 0 && (
        <div data-testid="note-runs" className="min-w-0">
          <dt className="text-xs font-medium text-muted-foreground">Seen in</dt>
          <dd className="text-sm">{runs} {runs === 1 ? 'run' : 'runs'}</dd>
        </div>
      )}
    </>
  )
}

function PendingCard({ note, accepted, reason, showProvenance, onToggle, onReason }: {
  note: BrainPendingNote; accepted: boolean; reason: BrainRefusal | undefined; showProvenance: boolean; onToggle: () => void; onReason: (v: BrainRefusal) => void
}) {
  const id = `pending-${note.id.replace(/[^a-z0-9]+/gi, '-')}`
  const reasonId = `${id}-reason`
  return (
    <li data-testid={`pending-${note.id}`} className={cn('rounded-xl border bg-card p-4 shadow-[var(--shadow-card)] transition-colors', !accepted && 'border-dashed bg-card/60')}>
      <div className="flex items-start gap-3">
        {/* on a phone the label is the 44 x 44 px hit area; the negative margin keeps the 24 px box where it was */}
        <label className="flex shrink-0 items-center justify-center md:mt-1 max-md:-mx-2.5 max-md:-mt-1.5 max-md:-mb-2.5 max-md:size-11">
          <input
            id={id} type="checkbox" checked={accepted}
            onChange={onToggle}
            aria-controls={accepted ? undefined : reasonId}
            aria-label={`Accept ${note.title}`} data-testid="note-check"
            className="size-5 shrink-0 cursor-pointer accent-foreground max-md:size-6"
          />
        </label>
        <div className="min-w-0 flex-1">
          <label htmlFor={id} className="flex cursor-pointer flex-wrap items-center gap-x-2 gap-y-1">
            <span className="text-sm font-semibold">{note.title}</span>
            <Badge tone={note.change === 'deleted' ? 'bad' : note.change === 'added' ? 'good' : 'muted'}>{CHANGE_LABEL[note.change]}</Badge>
            <Badge>{note.type}</Badge>
            {note.kind && <Badge testId="pending-kind">{kindLabel(note.kind)}</Badge>}
            {note.team && <Badge tone="warn">team</Badge>}
          </label>
          <p className="mt-0.5 break-all font-mono text-xs text-muted-foreground">{note.path}</p>
          {note.judge && (
            <p data-testid="judge-unsure" className="mt-2 flex items-start gap-2 rounded-lg bg-amber-500/10 px-3 py-2 text-sm break-words">
              <ScaleIcon className="mt-0.5 size-4 shrink-0 text-amber-700 dark:text-amber-300" aria-hidden />
              <span><span className="font-medium">The judge is not sure:</span> {note.judge.reason}</span>
            </p>
          )}
          {note.why.trim() || note.solves.trim() || (showProvenance && (note.trigger || note.evidence?.length)) ? (
            <dl className="mt-2 space-y-1.5" data-testid="note-explain">
              {(note.why.trim() || note.solves.trim() || !showProvenance) && (
                <>
                  <Explain label={note.change === 'deleted' ? 'Why it is removed' : 'Why it was added'} value={note.why} testId="note-why" />
                  <Explain label="What it solves" value={note.solves} testId="note-solves" />
                </>
              )}
              {showProvenance && <Provenance note={note} />}
            </dl>
          ) : (
            <p className="mt-2 text-sm break-words text-muted-foreground italic" data-testid="note-explain-missing">No explanation was recorded for this note.</p>
          )}
          <details className="group mt-2">
            <summary className="cursor-pointer text-xs font-medium text-muted-foreground select-none hover:text-foreground">Show changes</summary>
            <div className="mt-2"><DiffView diff={note.diff} /></div>
          </details>
          {accepted && reason && (
            <p className="mt-2 text-xs text-muted-foreground" data-testid="reason-kept">Your reason is kept if you untick it again.</p>
          )}
          {!accepted && <ReasonPicker id={reasonId} value={reason} onChange={onReason} />}
        </div>
      </div>
    </li>
  )
}

function Pending({ view }: { view: BrainView }) {
  const { approve, reject } = useBrainActions()
  const notes = view.pending.notes
  const [rejected, setRejected] = useState<Set<string>>(new Set())
  const [reasons, setReasons] = useState<Record<string, BrainRefusal>>({})
  const accepted = notes.filter((n) => !rejected.has(n.id))
  const busy = approve.isPending || reject.isPending
  const [confirmDiscard, setConfirmDiscard] = useState(false)
  const noun = (n: number) => (n === 1 ? 'note' : 'notes')

  const toggle = (id: string) =>
    setRejected((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n })
  const missing = [...rejected].filter((id) => !refusalReady(reasons[id])).length
  const submit = () =>
    approve.mutate(
      {
        accepted: accepted.map((n) => n.id),
        refusals: Object.fromEntries([...rejected].map((id) => [id, { code: reasons[id].code, text: reasons[id].text.trim() }])),
      },
      { onSuccess: () => { setRejected(new Set()); setReasons({}) } },
    )

  // contents: the bar below sticks inside the nearest box, so a box that starts low on the screen pins the bar under the tab bar
  // or the home indicator; on phones (max-md) and on every touch screen (pointer-coarse: an unfolded iPhone is 951 px wide) the boxes
  // up to the page column go away (the section too: its Brain heading can sit low on the screen). The space-y margins go with them
  // and the page grid's gap (24 px there) plus one negative margin keep the old distances.
  return (
    <div data-testid="brain-pending" className="space-y-3 max-md:contents md:pointer-coarse:contents md:pointer-coarse:space-y-0">
      <ul className="space-y-3 md:pointer-coarse:-mb-3" aria-label="Pending notes">
        {notes.map((n) => (
          <PendingCard key={n.id} note={n} showProvenance={view.learning_stats != null} accepted={!rejected.has(n.id)} reason={reasons[n.id]} onToggle={() => toggle(n.id)} onReason={(v) => setReasons((r) => ({ ...r, [n.id]: v }))} />
        ))}
      </ul>
      <div data-testid="approve-bar" className={cn('sticky bottom-3 z-10 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl border bg-card/95 px-4 py-3 shadow-lg backdrop-blur md:bottom-[calc(0.75rem+var(--safe-bottom))]', ABOVE_TAB_BAR)}>
        {confirmDiscard ? (
          <>
            <p className="min-w-0 flex-1 basis-48 text-sm font-medium max-md:basis-full" role="alert" data-testid="discard-confirm">
              Discard all {notes.length} pending {noun(notes.length)}? The librarian starts over on the next run. Discarding saves no reason; untick notes to say why.
            </p>
            <Button type="button" variant="outline" className="max-md:h-11 max-md:flex-1" disabled={busy} onClick={() => setConfirmDiscard(false)} data-testid="discard-cancel" autoFocus>
              Keep them
            </Button>
            <Button
              type="button" variant="destructive" className="max-md:h-11 max-md:flex-1" disabled={busy} data-testid="discard-confirm-button"
              onClick={() => reject.mutate(undefined, { onSettled: () => setConfirmDiscard(false) })}
            >
              {reject.isPending && <LoaderCircleIcon className="animate-spin" />} Discard all
            </Button>
          </>
        ) : (
          <>
            <div className="min-w-0 flex-1 basis-40">
              <p className="text-sm font-medium" data-testid="approve-summary">
                {accepted.length} of {notes.length} {noun(notes.length)} will be merged
                {rejected.size > 0 && <span className="font-normal text-muted-foreground">, {rejected.size} dropped</span>}
              </p>
              {accepted.length === 0 ? (
                <p className="text-xs text-muted-foreground" data-testid="approve-hint">Tick at least one note, or discard them all.</p>
              ) : missing > 0 && (
                <p className="text-xs text-muted-foreground" data-testid="approve-hint">Pick a reason for each unticked note.</p>
              )}
            </div>
            <Button type="button" variant="ghost" className="text-muted-foreground max-md:h-11 max-md:order-last max-md:basis-full" disabled={busy} onClick={() => setConfirmDiscard(true)} data-testid="discard-all">
              Discard all…
            </Button>
            <Button type="button" className="max-md:h-11 max-md:min-w-fit max-md:flex-1" disabled={busy || accepted.length === 0 || missing > 0} onClick={submit} data-testid="approve">
              {approve.isPending ? <LoaderCircleIcon className="animate-spin" /> : <CheckIcon />} Merge {accepted.length} {noun(accepted.length)}
            </Button>
          </>
        )}
      </div>
    </div>
  )
}

function MergedRow({ note, onRemoved }: { note: BrainAutoMerged; onRemoved: () => void }) {
  const { removeMerged } = useBrainActions()
  const [asking, setAsking] = useState(false)
  const [reason, setReason] = useState<BrainRefusal | undefined>()
  const removeRef = useRef<HTMLButtonElement>(null)
  const cancelled = useRef(false)
  // "Keep it" unmounts the picker and the button that had focus: hand focus back to Remove
  useEffect(() => {
    if (!asking && cancelled.current) { cancelled.current = false; removeRef.current?.focus() }
  }, [asking])
  const id = `merged-${note.id.replace(/[^a-z0-9]+/gi, '-')}`
  return (
    <li data-testid={`merged-${note.id}`} className="px-4 py-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <div className="min-w-0 flex-1 basis-56">
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm font-medium">
            <span className="break-words">{note.title}</span>
            {note.kind && <Badge testId="merged-kind">{kindLabel(note.kind)}</Badge>}
          </p>
          <p className="mt-0.5 text-xs text-muted-foreground">{note.retired ? 'retired' : 'merged'} {formatRelative(note.merged_at)}</p>
        </div>
        {!asking && (
          <Button ref={removeRef} type="button" size="sm" variant="outline" className="max-md:h-11" onClick={() => setAsking(true)} data-testid="merged-remove" aria-label={`Remove ${note.title}`}>
            Remove
          </Button>
        )}
      </div>
      {asking && (
        <div>
          <ReasonPicker id={id} value={reason} onChange={setReason} label="Why remove it?" autoFocusFirst />
          <div className="mt-3 flex flex-wrap gap-2">
            <Button type="button" variant="outline" className="max-md:h-11 max-md:flex-1" disabled={removeMerged.isPending} onClick={() => { cancelled.current = true; setAsking(false); setReason(undefined) }} data-testid="merged-cancel">
              Keep it
            </Button>
            <Button
              type="button" variant="destructive" className="max-md:h-11 max-md:flex-1" data-testid="merged-confirm"
              disabled={removeMerged.isPending || !refusalReady(reason)}
              onClick={() => reason && removeMerged.mutate({ id: note.id, refusal: { code: reason.code, text: reason.text.trim() } }, { onSuccess: onRemoved })}
            >
              {removeMerged.isPending && <LoaderCircleIcon className="animate-spin" />} Remove note
            </Button>
          </div>
        </div>
      )}
    </li>
  )
}

/** A note the judge dropped: its reason, and "Let it in anyway" (setting "Only when the judge is not sure"). */
function DroppedRow({ note, onLetIn }: { note: BrainDropped; onLetIn: () => void }) {
  const { letIn } = useBrainActions()
  const what = note.change === 'retire' ? 'The judge kept this note: it did not retire it.' : note.change === 'modified' ? 'The judge refused this rewrite.' : 'The judge refused this note.'
  return (
    <li data-testid={`dropped-${note.id}`} className="px-4 py-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <div className="min-w-0 flex-1 basis-56">
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm font-medium">
            <span className="break-words">{note.title}</span>
            {note.kind && <Badge testId="dropped-kind">{kindLabel(note.kind)}</Badge>}
            <Badge tone="bad" testId="dropped-code">{REFUSAL_LABEL[note.code]}</Badge>
          </p>
          <p className="mt-0.5 text-xs break-words text-muted-foreground" data-testid="dropped-reason">{what} {note.reason}</p>
          <p className="mt-0.5 text-xs text-muted-foreground">dropped {formatRelative(note.dropped_at)}</p>
        </div>
        <Button
          type="button" size="sm" variant="outline" className="max-md:h-11" disabled={letIn.isPending}
          onClick={() => letIn.mutate({ id: note.id, title: note.title }, { onSuccess: onLetIn })}
          data-testid="dropped-let-in" aria-label={`Let in ${note.title} anyway`}
        >
          {letIn.isPending && <LoaderCircleIcon className="animate-spin" />} Let it in anyway
        </Button>
      </div>
    </li>
  )
}

/** The notes the judge dropped in the last 7 days (Auto), each with "Let it in anyway". */
function DroppedByJudge({ notes }: { notes: BrainDropped[] }) {
  const heading = useRef<HTMLHeadingElement>(null)
  // the row that was let in unmounts with the focus in it: land on this heading, or on the notes heading when the list is gone
  const onLetIn = () => { (notes.length > 1 ? heading.current : document.getElementById('notes-title'))?.focus() }
  return (
    <section aria-labelledby="dropped-title" data-testid="brain-dropped">
      <h3 id="dropped-title" ref={heading} tabIndex={-1} className="text-sm font-semibold outline-none">Dropped by the judge <span className="font-normal text-muted-foreground">({notes.length}, last 7 days)</span></h3>
      <p className="mt-0.5 mb-3 text-xs text-muted-foreground">The judge refused these notes and told the librarian why. Let one in if the judge was wrong.</p>
      <ul className="divide-y rounded-xl border bg-card shadow-[var(--shadow-card)]" aria-label="Dropped by the judge">
        {notes.map((n) => <DroppedRow key={n.id} note={n} onLetIn={onLetIn} />)}
      </ul>
    </section>
  )
}

/** Notes that merged without approval (setting "Decisions, conventions and architecture"), for 7 days, each removable. */
function MergedWithoutApproval({ notes }: { notes: BrainAutoMerged[] }) {
  const heading = useRef<HTMLHeadingElement>(null)
  // the removed row unmounts with the focus in it: land on this heading, or on the notes heading when the list is gone
  const onRemoved = () => { (notes.length > 1 ? heading.current : document.getElementById('notes-title'))?.focus() }
  return (
    <section aria-labelledby="merged-title" data-testid="brain-merged">
      <h3 id="merged-title" ref={heading} tabIndex={-1} className="text-sm font-semibold outline-none">Merged without approval <span className="font-normal text-muted-foreground">({notes.length}, last 7 days)</span></h3>
      <p className="mt-0.5 mb-3 text-xs text-muted-foreground">These notes were live as soon as the librarian finished. Remove one that should not be there.</p>
      <ul className="divide-y rounded-xl border bg-card shadow-[var(--shadow-card)]" aria-label="Merged without approval">
        {notes.map((n) => <MergedRow key={n.id} note={n} onRemoved={onRemoved} />)}
      </ul>
    </section>
  )
}

/** "Confirmed on <date>" once a re-check found the note right; "Re-check pending" while one is queued. */
function RecheckLine({ note }: { note: BrainNote }) {
  const label = recheckLabel(note)
  if (!label) return null
  return (
    <p data-testid="note-recheck" className={cn('mt-0.5 text-xs', note.recheck_pending ? 'inline-flex items-center gap-1 text-amber-700 dark:text-amber-400' : 'text-muted-foreground')}>{note.recheck_pending && <ClockIcon className="size-3 shrink-0" aria-hidden />}<Hint text={note.confirmed_commit ? `Checked against ${note.confirmed_commit}` : undefined}>
      {label}
    </Hint></p>
  )
}

function RetiredRow({ note, restoring, onRestore }: { note: BrainRetiredNote; restoring: boolean; onRestore: () => void }) {
  return (
    <li data-testid={`retired-${note.id}`} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3">
      <div className="min-w-0 flex-1 basis-56">
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm font-medium">
          <span className="break-words">{note.title}</span>
          {note.kind && <Badge>{kindLabel(note.kind)}</Badge>}
        </p>
        <p className="mt-0.5 text-xs text-muted-foreground" data-testid="retired-meta">
          {note.retired ? <Hint text={note.retired}><time dateTime={note.retired}>Retired {formatRelative(note.retired)}</time></Hint> : 'Retired'}
        </p>
        {note.reason && <p className="mt-0.5 line-clamp-2 text-xs break-words text-muted-foreground" title={note.reason} data-testid="retired-reason">{note.reason}</p>}
      </div>
      <Button type="button" size="sm" variant="outline" className="max-md:h-11" disabled={restoring} onClick={onRestore} data-testid="restore-note" aria-label={`Restore ${note.title}`}>
        {restoring ? <LoaderCircleIcon className="animate-spin" /> : <Undo2Icon />} Restore
      </Button>
    </li>
  )
}

function RetiredNotes({ retired }: { retired: UseQueryResult<BrainRetiredNote[]> }) {
  const { restore } = useBrainActions()
  if (retired.isError) return <p role="alert" data-testid="retired-error" className="rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm">Couldn’t load the retired notes.</p>
  const list = retired.data ?? []
  if (retired.isPending) return <Skeleton className="h-16 w-full rounded-xl" />
  if (list.length === 0) return <p data-testid="empty-retired" className="rounded-xl border border-dashed px-4 py-6 text-center text-sm text-muted-foreground">No note is retired.</p>
  return (
    <ul className="divide-y rounded-xl border bg-card shadow-[var(--shadow-card)]" aria-label="Retired notes">
      {list.map((n) => (
        <RetiredRow key={n.id} note={n} restoring={restore.isPending && restore.variables?.id === n.id} onRestore={() => restore.mutate(n)} />
      ))}
    </ul>
  )
}

/** #1312 D25: "See ch-0146", the card whose fact check this is. Only asked for a flipped note. */
function SeeCard({ checkId }: { checkId: number }) {
  const repo = useRepoId()
  const cards = useChallenges(repo)
  const card = cards.data?.find((c) => c.fact_check?.id === checkId)
  if (!card) return null
  return <Link to={repoPath(repo, `/challenger/${card.id}`)} className="font-medium text-brand underline-offset-2 hover:underline max-md:inline-flex max-md:min-h-11 max-md:items-center" data-testid="see-card">See {cardRef(card.id)}</Link>
}

/** `checks` is null while the fact checks are not known (loading, failed or the Challenger is off): no badge then. */
function NoteRow({ note, checks }: { note: BrainNote; checks: Map<string, FactCheck> | null }) {
  const check = checks?.get(note.id)
  const flipped = check && factState(check) === 'flipped' ? check : null
  return (
    <li data-testid={`note-${note.id}`} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3">
      <div className="min-w-0 flex-1 basis-56">
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm font-medium">
          <span className="break-words">{note.title}</span>
          <Badge>{note.type}</Badge>
          {note.kind ? <Badge testId="note-kind">{kindLabel(note.kind)}</Badge> : <Badge testId="note-no-kind">No kind</Badge>}
          {note.team && <Badge tone="good">team</Badge>}
          {note.stale && <Badge tone="warn" testId="badge-stale"><ClockIcon className="size-3" aria-hidden /> stale</Badge>}
        </p>
        {note.summary && <p className="mt-0.5 line-clamp-2 text-xs text-muted-foreground">{note.summary}</p>}
        <RecheckLine note={note} />
        <ChallengeThis className="mt-1.5 max-md:h-11" target={{ subject: `Note ${note.title}`, title: 'Challenge this note', suggestion: `Is the note "${note.title}" still true, and does it change what agents do?` }} />
      </div>
      {checks && <div className="basis-full sm:basis-auto sm:text-right" data-testid="note-fact-check"><FactCheckBadge check={check} /></div>}
      <dl
        data-testid="note-use" aria-label="Use by agents"
        className="order-last flex basis-full gap-x-4 text-xs tabular-nums text-muted-foreground sm:order-none sm:basis-auto sm:grid sm:grid-cols-[3.5rem_3.5rem_5rem] sm:gap-x-2 sm:text-right"
      >
        <div className="flex gap-1 sm:block"><dt className="sm:sr-only">Shown</dt><dd data-testid="use-shown" className="font-medium text-foreground">{note.shown}</dd></div>
        <div className="flex gap-1 sm:block"><dt className="sm:sr-only">Delivered</dt><dd data-testid="use-delivered" className="font-medium text-foreground">{note.delivered}</dd></div>
        <div className="flex gap-1 sm:block"><dt className="sm:sr-only">Last used</dt><dd data-testid="use-last" className="font-medium text-foreground">{note.last_used ? formatRelative(note.last_used) : 'never'}</dd></div>
      </dl>
      {note.obsidian_url ? (
        <a href={note.obsidian_url} data-testid="open-obsidian" className="inline-flex items-center gap-1 text-xs font-medium underline underline-offset-2 max-md:items-center sm:w-32 sm:shrink-0">
          Open in Obsidian <ExternalLinkIcon className="size-3" aria-hidden />
        </a>
      ) : <span aria-hidden className="hidden sm:block sm:w-32 sm:shrink-0" />}
      {flipped && (
        <p data-testid="fact-flipped-note" className="order-last basis-full rounded-lg border border-status-fail/40 bg-status-fail/10 px-3 py-2 text-xs">
          <strong>The claim is no longer true</strong>{flipped.last_at ? ` (checked ${formatRelative(flipped.last_at)})` : ''}. The Challenger can retire it and tell you in the Inbox, with Undo.{' '}
          <SeeCard checkId={flipped.id} />
        </p>
      )}
    </li>
  )
}

function Notes({ view }: { view: BrainView }) {
  const { promote } = useBrainActions()
  const [filter, setFilter] = useState('')
  const [sortKey, setSortKey] = useState<NoteSortKey>('title')
  const [sortDir, setSortDir] = useState<NoteSortDir>('asc')
  const [neverOpened, setNeverOpened] = useState(false)
  const [kind, setKind] = useState('')
  const [showRetired, setShowRetired] = useState(false)
  const retired = useRetiredNotes(showRetired)
  const factChecks = useFactChecks(useRepoId())
  const checkMap = useMemo(() => (factChecks.data ? latestByNote(factChecks.data) : null), [factChecks.data])
  const notes = useMemo(() => sortNotes(filterNotes(view.notes, filter, neverOpened, kind), sortKey, sortDir), [view.notes, filter, neverOpened, kind, sortKey, sortDir])
  const team = view.notes.filter((n) => n.team).length
  const noCounters = view.notes.length > 0 && view.notes.every((n) => n.shown === 0 && n.delivered === 0 && n.opened === 0 && !n.last_used)
  return (
    <section aria-labelledby="notes-title" data-testid="brain-notes">
      <div className="mb-3 flex flex-wrap items-end gap-x-3 gap-y-2">
        <h3 id="notes-title" tabIndex={-1} className="min-w-0 flex-1 text-sm font-semibold outline-none">
          {showRetired ? 'Retired notes' : 'Notes'} <span className="font-normal text-muted-foreground">({showRetired ? (retired.data?.length ?? '…') : view.notes.length})</span>
        </h3>
        {team > 0 && (
          <Button type="button" size="sm" variant="outline" className="max-md:h-11" disabled={promote.isPending} onClick={() => promote.mutate()} data-testid="promote-team">
            {promote.isPending ? <LoaderCircleIcon className="animate-spin" /> : <GitPullRequestIcon />} Open CLAUDE.md PR ({team} team {team === 1 ? 'note' : 'notes'})
          </Button>
        )}
        <input
          type="search" value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter notes" aria-label="Filter notes" disabled={showRetired}
          className="h-9 w-full rounded-lg border bg-background px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring sm:w-56 max-md:h-11"
        />
        <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto" data-testid="note-controls">
          <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
            Sort by
            <select
              value={sortKey} aria-label="Sort notes by" data-testid="note-sort" disabled={showRetired}
              onChange={(e) => { const k = e.target.value as NoteSortKey; setSortKey(k); setSortDir(k === 'title' ? 'asc' : 'desc') }}
              className="h-9 rounded-lg border bg-background px-2 text-sm text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring max-md:h-11"
            >
              {(Object.keys(NOTE_SORT_LABEL) as NoteSortKey[]).map((k) => <option key={k} value={k}>{NOTE_SORT_LABEL[k]}</option>)}
            </select>
          </label>
          <Hint text={sortDir === 'asc' ? 'Ascending: tap to switch to descending' : 'Descending: tap to switch to ascending'} focusable={false}>
            <Button
              type="button" size="sm" variant="outline" className="max-md:h-11 max-md:min-w-11" data-testid="note-sort-dir" disabled={showRetired}
              aria-label={sortDir === 'asc' ? 'Ascending, switch to descending' : 'Descending, switch to ascending'}
              onClick={() => setSortDir(sortDir === 'asc' ? 'desc' : 'asc')}
            >
              {sortDir === 'asc' ? <ArrowUpIcon /> : <ArrowDownIcon />}
            </Button>
          </Hint>
          <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
            Kind
            <select
              value={kind} aria-label="Filter by kind" data-testid="note-kind-filter" disabled={showRetired} onChange={(e) => setKind(e.target.value)}
              className="h-9 rounded-lg border bg-background px-2 text-sm text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring max-md:h-11"
            >
              <option value="">All kinds</option>
              {NOTE_KINDS.map((k) => <option key={k} value={k}>{kindLabel(k)}</option>)}
              <option value={NOT_CLASSIFIED}>Not classified</option>
            </select>
          </label>
          <Button
            type="button" size="sm" variant={neverOpened ? 'default' : 'outline'} className="max-md:h-11" aria-pressed={neverOpened} disabled={showRetired}
            onClick={() => setNeverOpened(!neverOpened)} data-testid="never-opened"
          >
            Never opened
          </Button>
          <Button
            type="button" size="sm" variant={showRetired ? 'default' : 'outline'} className="max-md:h-11" aria-pressed={showRetired}
            onClick={() => setShowRetired(!showRetired)} data-testid="show-retired"
          >
            Retired
          </Button>
        </div>
      </div>
      {showRetired ? (
        <RetiredNotes retired={retired} />
      ) : view.notes.length === 0 ? (
        <div data-testid="empty-notes" className="flex flex-col items-center rounded-xl border border-dashed bg-card/50 px-6 py-12 text-center">
          <div aria-hidden className="mb-3 grid size-10 place-items-center rounded-full bg-muted text-muted-foreground"><SparklesIcon className="size-5" /></div>
          <h4 className="text-sm font-semibold">The brain is empty</h4>
          <p className="mt-1 max-w-sm text-sm text-balance text-muted-foreground">After a run, the librarian turns what happened into linked notes. You approve them here before agents can read them.</p>
        </div>
      ) : notes.length === 0 ? (
        <p className="rounded-xl border border-dashed px-4 py-6 text-center text-sm text-muted-foreground">{neverOpened && !filter.trim() && !kind ? 'Every note has been opened by an agent.' : filter.trim() && !neverOpened && !kind ? `No note matches “${filter}”.` : 'No note matches these filters.'}</p>
      ) : (
        <>
        {noCounters && <p data-testid="usage-hint" className="mb-2 text-xs text-muted-foreground">Counted from runs since usage tracking began, so older notes show “never”.</p>}
        <div aria-hidden data-testid="note-use-header" className="hidden gap-x-3 px-4 pb-1 text-xs text-muted-foreground sm:flex">
          <span className="min-w-0 flex-1" />
          <span className="grid grid-cols-[3.5rem_3.5rem_5rem] gap-x-2 text-right"><span>Shown</span><span>Delivered</span><span>Last used</span></span>
          <span className="w-32 shrink-0" />
        </div>
        <ul className="divide-y rounded-xl border bg-card shadow-[var(--shadow-card)]" aria-label="Notes">
          {notes.map((n) => <NoteRow key={n.id} note={n} checks={checkMap} />)}
        </ul>
        </>
      )}
    </section>
  )
}

/** The last 30 days of learnings: how many were proposed, dropped for missing evidence, wait, expired, became notes. */
function LearningCounter({ stats }: { stats: LearningStats }) {
  const items: [string, number, string][] = [
    ['proposed', stats.proposed, 'proposed'],
    ['dropped', stats.dropped, 'dropped'],
    ['candidates', stats.candidates, 'waiting for a second run'],
    ['expired', stats.expired, 'expired'],
    ['notes', stats.notes, 'sent to the librarian'],
  ]
  const none = items.every(([, n]) => n === 0)
  const reasons = Object.entries(stats.dropped_by_reason ?? {}).sort((a, b) => b[1] - a[1])
  return (
    <div data-testid="learning-stats" role="group" aria-label="Learnings in the last 30 days" className="rounded-xl border bg-card px-4 py-3">
      <p className="text-xs font-medium text-muted-foreground">Learnings, last 30 days</p>
      {none && <p className="mt-1 text-xs text-muted-foreground">No learnings proposed yet in the last 30 days.</p>}
      <dl className="mt-1.5 flex flex-wrap gap-x-5 gap-y-1.5">
        {items.map(([key, n, label]) => (
          <div key={key} data-testid={`learning-stat-${key}`} className="flex items-baseline gap-1.5">
            <dd className="text-base font-semibold tabular-nums">{n}</dd>
            <dt className="text-xs text-muted-foreground"><Hint text={key === 'notes' ? 'Learnings handed to the librarian; you still approve each note.' : undefined}>{label}</Hint></dt>
          </div>
        ))}
      </dl>
      {reasons.length > 0 && (
        <p data-testid="dropped-reasons" className="mt-2 text-xs text-muted-foreground">
          Dropped because: {reasons.map(([code, n]) => `${DROP_REASON[code] ?? code} (${n})`).join(', ')}
        </p>
      )}
      <KindTable byKind={stats.by_kind} />
      {(stats.expiring_this_week ?? 0) > 0 && (
        <p data-testid="expiring-week" className="mt-1 text-xs font-medium text-amber-700 dark:text-amber-400">
          {stats.expiring_this_week} seen once {stats.expiring_this_week === 1 ? 'expires' : 'expire'} this week: keep or drop below.
        </p>
      )}
    </div>
  )
}

/** Per kind of learning over 30 or 90 days: which kinds are worth proposing. The rate shows from 5 candidates; below, the counts. */
function KindTable({ byKind }: { byKind?: Record<string, Record<string, KindStats>> }) {
  const [win, setWin] = useState<'30' | '90'>('90')
  const rows = Object.entries(byKind?.[win] ?? {}).filter(([k]) => k !== 'unknown')
  if (!byKind || (Object.keys(byKind['30'] ?? {}).length === 0 && Object.keys(byKind['90'] ?? {}).length === 0)) return null
  return (
    <div data-testid="kind-stats" className="mt-3 border-t pt-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs font-medium text-muted-foreground">By kind of learning</p>
        <div role="group" aria-label="Window" className="flex gap-1">
          {(['30', '90'] as const).map((w) => (
            <Button key={w} type="button" size="xs" variant={win === w ? 'secondary' : 'ghost'} aria-pressed={win === w} data-testid={`kind-window-${w}`} onClick={() => setWin(w)}>{w} days</Button>
          ))}
        </div>
      </div>
      {rows.length === 0 && <p className="mt-1 text-xs text-muted-foreground">Nothing in the last {win} days.</p>}
      <ul className="mt-1.5 grid gap-1.5 sm:grid-cols-2">
        {rows.map(([kind, s]) => (
          <li key={kind} data-testid={`kind-stat-${kind}`} className="min-w-0 rounded-lg bg-muted/40 px-2.5 py-1.5 text-xs">
            <div className="flex flex-wrap items-baseline justify-between gap-x-2">
              <span className="font-medium break-words">{kindLabel(kind)}</span>
              <span data-testid="kind-rate" className="tabular-nums">{s.rate != null ? `${Math.round(s.rate * 100)}% confirmed` : 'n < 5'}</span>
            </div>
            <p className="text-muted-foreground break-words">
              {s.proposed} proposed · {s.candidates} seen once · {s.confirmed} confirmed · {s.expired} expired
              {s.median_days_to_confirm != null && ` · median ${s.median_days_to_confirm} days to confirm`}
            </p>
          </li>
        ))}
      </ul>
    </div>
  )
}

const DROP_REASON: Record<string, string> = {
  file_missing: 'file not found', line_past_end: 'line past the end', command_not_in_trace: 'command not run', id_unknown: 'unknown id',
  no_support: 'only run ids', no_evidence: 'no evidence given', unparseable: 'not a path or command', symbol_missing: 'symbol not found',
}

/** "2026-12-20 (in 6 days)": a local date, the days left and the full timestamp as a tooltip. */
function ExpiryDate({ iso, plain = false }: { iso: string; plain?: boolean }) {
  const [now] = useState(Date.now)
  const t = Date.parse(iso)
  if (Number.isNaN(t)) return <time dateTime={iso}>{iso.slice(0, 10)}</time>
  const days = Math.ceil((t - now) / 86_400_000)
  if (plain) return <Hint text={new Date(t).toLocaleString()}><time dateTime={iso}>{new Date(t).toLocaleDateString()}</time></Hint>
  const left = days <= 0 ? 'today' : days === 1 ? 'in 1 day' : `in ${days} days`
  return <Hint text={new Date(t).toLocaleString()}><time dateTime={iso}>{new Date(t).toLocaleDateString()} ({left})</time></Hint>
}

/** "Expires after 14 more runs, not before 3 Jan": the window counts the repo's runs as well as days. */
function ExpiryRule({ c }: { c: BrainCandidate }) {
  const runs = c.runs_left ?? 0
  if (runs <= 0) return <>expires <ExpiryDate iso={c.expires_at} /></>
  const t = Date.parse(c.expires_at)
  const daysPassed = !Number.isNaN(t) && t <= Date.now()
  if (daysPassed) return <>expires after {runs} more {runs === 1 ? 'run' : 'runs'}</>
  return <>expires after {runs} more {runs === 1 ? 'run' : 'runs'}, not before <ExpiryDate iso={c.expires_at} plain /></>
}

/** Learnings seen once: they wait for a second run and expire; Keep makes one a pending note, Drop forgets it. */
function SeenOnce({ candidates }: { candidates: BrainCandidate[] }) {
  const { keepCandidate, dropCandidate } = useBrainActions()
  const [open, setOpen] = useState<Set<string>>(new Set())
  const pendingId = keepCandidate.isPending ? keepCandidate.variables : dropCandidate.isPending ? dropCandidate.variables?.id : undefined
  return (
    <div data-testid="seen-once">
      <h3 className="mb-1 text-sm font-semibold">Seen once <span className="font-normal text-muted-foreground">({candidates.length})</span></h3>
      <p className="mb-3 text-xs text-muted-foreground">Waiting for a second run. Keep one you already trust, or drop it; the rest expire once the days and the runs shown have passed.</p>
      <ul className="divide-y rounded-xl border bg-card shadow-[var(--shadow-card)]" aria-label="Seen once">
        {candidates.map((c) => (
          <li key={c.id} data-testid="candidate" className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-start sm:gap-4">
            <div className="min-w-0 flex-1">
              <p className="text-sm font-medium break-words">{c.title}</p>
              <p className="mt-0.5 text-xs break-words text-muted-foreground" data-testid="candidate-expiry">
                {c.kind ? `${kindLabel(c.kind)} · ` : ''}<ExpiryRule c={c} />
              </p>
              {c.body_md && (
                <>
                  <p className={cn('mt-1 text-xs break-words whitespace-pre-line text-foreground/80', !open.has(c.id) && 'line-clamp-3')} data-testid="candidate-body">{c.body_md}</p>
                  {c.body_md.length > 160 && (
                    <button type="button" className="mt-0.5 text-xs text-primary underline-offset-2 hover:underline" aria-expanded={open.has(c.id)} data-testid="candidate-more"
                      onClick={() => setOpen((s) => { const n = new Set(s); if (n.has(c.id)) n.delete(c.id); else n.add(c.id); return n })}>
                      {open.has(c.id) ? 'Show less' : 'Show more'}
                    </button>
                  )}
                </>
              )}
            </div>
            <div className="flex gap-2 max-md:w-full">
              <Button type="button" size="sm" className="max-md:h-11 max-md:flex-1" disabled={pendingId === c.id} onClick={() => keepCandidate.mutate(c.id)} aria-label={`Keep ${c.title}`} data-testid="candidate-keep"><CheckIcon /> Keep</Button>
              <Button type="button" size="sm" variant="outline" className="max-md:h-11 max-md:flex-1" disabled={pendingId === c.id} onClick={() => dropCandidate.mutate({ id: c.id, title: c.title })} aria-label={`Drop ${c.title}`} data-testid="candidate-drop">Drop</Button>
            </div>
          </li>
        ))}
      </ul>
    </div>
  )
}

function BrainBody({ view }: { view: BrainView }) {
  const { update } = useBrainActions()
  const updating = view.pending.updating || update.isPending
  const pending = view.pending.notes
  // a fresh pending diff starts with every note ticked
  const key = `${view.pending.branch ?? ''}:${view.pending.created_at ?? ''}:${pending.map((n) => n.id).join(',')}`
  return (
    <section aria-labelledby="brain-title" data-testid="knowledge-brain" className="space-y-6 max-md:contents md:pointer-coarse:contents md:pointer-coarse:space-y-0">
      <div className="flex flex-wrap items-end gap-x-3 gap-y-2">
        <div className="min-w-0 flex-1 basis-64">
          <h2 id="brain-title" className="text-base font-semibold tracking-tight">Brain</h2>
          <p className="mt-0.5 text-sm text-muted-foreground">What agents learned, compiled into notes. Agents read a note only after you approve it, and approved notes are live right away.</p>
          {view.approval === 'auto' && (
            <p className="mt-0.5 text-xs text-muted-foreground" data-testid="approval-mode">
              A judge reads each new note against the code. Good notes merge by themselves, bad ones are dropped, and only the notes it is unsure about wait for you. Decisions that are not your answer, notes that rest on somebody else’s text, notes that go around a check and hub changes always wait. Change it in the repo settings.
            </p>
          )}
          {view.approval === 'decisions' && (
            <p className="mt-0.5 text-xs text-muted-foreground" data-testid="approval-mode">
              Only test how-to, environment and flaky-test notes with checked evidence merge by themselves. Everything else, notes without a kind and hub changes wait for you. Change it in the repo settings.
            </p>
          )}
        </div>
        <Hint text="Starts a librarian agent run: compiles new raw entries and fixes lint problems. Not needed after approving." focusable={false} className="max-md:w-full"><Button
          type="button"
          variant="outline"
          className="max-md:h-11 max-md:w-full"
          disabled={updating}
          onClick={() => update.mutate()}
          data-testid="update-brain"
        >
          {updating ? <LoaderCircleIcon className="animate-spin" /> : <BotIcon />} {updating ? 'Librarian running…' : 'Run librarian'}
        </Button></Hint>
      </div>

      {view.vault_problem && (
        <p role="alert" data-testid="vault-problem" className="flex items-start gap-2 rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm break-words"><AlertTriangleIcon className="mt-0.5 size-4 shrink-0" aria-hidden /> {view.vault_problem}</p>
      )}
      {view.pending.error && (
        <p role="alert" className="flex items-start gap-2 rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm"><AlertTriangleIcon className="mt-0.5 size-4 shrink-0" aria-hidden /> {view.pending.error}</p>
      )}
      {updating && (
        <p data-testid="brain-updating" role="status" className="flex items-center gap-2 rounded-xl border bg-card px-4 py-3 text-sm text-muted-foreground"><LoaderCircleIcon className="size-4 animate-spin" aria-hidden /> The librarian is compiling notes…</p>
      )}
      {view.learning_stats && <LearningCounter stats={view.learning_stats} />}
      {(view.candidates ?? []).length > 0 && <SeenOnce candidates={view.candidates ?? []} />}
      {pending.length > 0 ? (
        <div className="max-md:contents md:pointer-coarse:contents">
          <h3 className="mb-3 text-sm md:pointer-coarse:-mb-3 font-semibold">Pending changes <span className="font-normal text-muted-foreground">({pending.length})</span></h3>
          <Pending key={key} view={view} />
        </div>
      ) : (
        !updating && (
          <p data-testid="empty-pending" className="rounded-xl border border-dashed bg-card/50 px-4 py-6 text-center text-sm text-muted-foreground">
            Nothing to review{view.raw_waiting > 0 ? ` · ${view.raw_waiting} raw ${view.raw_waiting === 1 ? 'entry is' : 'entries are'} waiting for the librarian` : ''}.
          </p>
        )
      )}

      {(view.auto_merged ?? []).length > 0 && <MergedWithoutApproval notes={view.auto_merged ?? []} />}
      {(view.dropped ?? []).length > 0 && <DroppedByJudge notes={view.dropped ?? []} />}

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
