// The changes list of one demo option: the one place every change is decided and the only input to "Apply changes".
// Your own pins, chat suggestions and the UI / UX review findings are items on it; each is approved, rejected (a one-line
// reason, written into the brief) or carried to dev. Filter by source, severity, screen and status; an item jumps the demo
// to its screen and state.
import { useAutoFocus } from '@/hooks/use-mobile'
import { Hint } from '@/components/hint'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import {
  CheckIcon, ClockIcon, CornerDownRightIcon, CrosshairIcon, EyeIcon, FileTextIcon, ListChecksIcon, Loader2Icon, MapPinIcon, MessageSquareIcon, PauseIcon, RepeatIcon,
  Undo2Icon, UsersIcon, XIcon,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import type { BulkDecisionRequest, DecisionAction, FindingSeverity, Pin } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { BringSelect } from './BringSelect'
import {
  filterChanges, NO_FILTERS, SEVERITY_LABEL, SEVERITY_ORDER, SOURCE_LABEL, STATUS_LABEL, validReason, type ChangeFilters, type PinClick,
  viewportLabel,
} from './pins'

const CHIP: Record<Pin['status'], string> = {
  proposed: 'bg-status-warn/15 text-status-warn-text',
  approved: 'bg-brand/12 text-brand',
  applied: 'bg-status-ok/15 text-status-ok-text',
  rejected: 'bg-muted text-muted-foreground',
  carried: 'bg-muted text-muted-foreground',
}

const SOURCE_ICON: Record<Pin['source'], typeof MapPinIcon> = { you: MapPinIcon, chat: MessageSquareIcon, ui: EyeIcon, ux: EyeIcon, brief: FileTextIcon, tester: UsersIcon }

/** What the status chip says while an Apply runs (the design's words): the changes that were sent are applying, a change added
 *  after the job started waits for the next round; after it, a change that passed its self-check says so. */
function chipOf(pin: Pin, job: { startedAt: string } | null): { text: string; title?: string; icon?: typeof ClockIcon; spin?: boolean } | null {
  if (pin.status === 'approved' && job) {
    return Date.parse(pin.created_at) > Date.parse(job.startedAt)
      ? { text: 'Next round', title: 'Added while a job runs: goes into the next Apply', icon: ClockIcon }
      : { text: 'Applying', icon: Loader2Icon, spin: true }
  }
  if (pin.status === 'applied' && !pin.unverified) return { text: 'Applied · checked', title: 'Self-check passed: the change was found at its state' }
  return null
}

export const SEVERITY_CHIP: Record<FindingSeverity, string> = {
  blocking: 'bg-status-fail/10 text-status-fail-text',
  should_fix: 'bg-status-warn/15 text-status-warn-text',
  nice_to_have: 'bg-muted text-muted-foreground',
}

const LONG = 280

function Draft({ click, saving, onSave, onCancel, bringChoices }: {
  click: PinClick; saving: boolean; onSave: (text: string, bring?: string) => void; onCancel: () => void
  bringChoices: { id: string; label: string }[]
}) {
  const autoFocusOk = useAutoFocus()
  const [text, setText] = useState('')
  const [bring, setBring] = useState('')
  const ref = useRef<HTMLDivElement>(null)
  // on a phone the panel sits far below the demo: bring the draft into view when a pin is dropped
  useEffect(() => { ref.current?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' }) }, [click])
  return (
    <div ref={ref} data-testid="pin-draft" className="space-y-2 rounded-lg border border-brand/40 bg-brand/5 p-3">
      <p className="truncate text-xs text-muted-foreground"><Hint text={click.selector}>
        New change on <code className="break-all font-mono">{click.label || click.selector}</code>
      </Hint></p>
      <Textarea
        autoFocus={autoFocusOk} data-testid="pin-draft-text" aria-label="Change request" value={text} maxLength={1000} rows={3}
        placeholder="What should change here?" onChange={(e) => setText(e.target.value)}
      />
      {bringChoices.length > 0 && <BringSelect value={bring} choices={bringChoices} onChange={setBring} />}
      <div className="flex justify-end gap-2">
        <Button variant="ghost" size="sm" className="max-md:h-11" onClick={onCancel}>Cancel</Button>
        <Button size="sm" className="max-md:h-11" data-testid="pin-draft-save" disabled={saving || !text.trim()} onClick={() => onSave(text.trim(), bring || undefined)}>
          Request change
        </Button>
      </div>
    </div>
  )
}

function ReasonForm({ id, label, confirm, busy, onSubmit, onCancel }: {
  id: string; label: string; confirm: string; busy: boolean; onSubmit: (reason: string) => void; onCancel: () => void
}) {
  const autoFocusOk = useAutoFocus()
  const [reason, setReason] = useState('')
  const ok = validReason(reason)
  const submit = () => { if (ok) onSubmit(reason.trim()) }
  return (
    <div className="space-y-2">
      <label htmlFor={`why-${id}`} className="text-xs font-medium">{label}</label>
      <Input
        id={`why-${id}`} data-testid={`reject-reason-${id}`} autoFocus={autoFocusOk} value={reason} maxLength={200} className="max-md:h-11"
        onChange={(e) => setReason(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') submit() }}
      />
      <div className="flex justify-end gap-2">
        <Button variant="ghost" size="sm" className="max-md:h-11" onClick={onCancel}>Cancel</Button>
        <Button size="sm" className="max-md:h-11" data-testid={`reject-confirm-${id}`} disabled={!ok || busy} onClick={submit}>{confirm}</Button>
      </div>
    </div>
  )
}

function Item({ pin, index, focused, editable, busy, selected, canSelectUndo, bringLabel, job, screenChoices, onChooseScreen, onSelect, onFocus, onJump, onDecide, onHold }: {
  pin: Pin; index: number; focused: boolean; editable: boolean; busy: boolean; selected: boolean
  /** the status filter shows only carried or only rejected changes: they can be ticked, to undo them together */
  canSelectUndo: boolean
  /** the name of the option an idea is brought over from, when the change asks for one */
  bringLabel?: string
  /** an Apply is running: its start */
  job: { startedAt: string } | null
  /** the brief's screens: a change that is not on a known screen is given one of them */
  screenChoices: string[]
  onChooseScreen?: (screen: string) => void
  onSelect: (on: boolean) => void; onFocus: () => void; onJump: () => void
  onDecide: (action: DecisionAction, reason?: string) => void; onHold: (status: 'approved' | 'proposed') => void
}) {
  const [rejecting, setRejecting] = useState(false)
  const [more, setMore] = useState(false)
  const undecided = pin.status === 'proposed'
  const decidable = editable && (pin.status === 'proposed' || pin.status === 'approved')
  const undoable = editable && (pin.status === 'carried' || pin.status === 'rejected')
  const long = pin.text.length > LONG
  const unknown = pin.screen_unknown === true
  const where = [unknown ? '' : pin.screen, unknown ? '' : pin.state, viewportLabel(pin.viewport, pin.viewport ?? '')].filter(Boolean).join(' · ')
  const bumps = pin.bumps ?? 0
  return (
    <li
      id={`change-${pin.id}`} data-testid={`pin-${pin.id}`}
      className={cn('scroll-mt-24 space-y-2 rounded-lg border p-2.5 text-sm', focused && 'border-brand ring-1 ring-brand/40', (pin.status === 'rejected' || pin.status === 'applied') && 'opacity-75')}
    >
      <div className="flex flex-wrap items-center gap-1.5 text-xs">
        {editable && (undecided || (undoable && canSelectUndo)) && (
          <label className="-my-2 flex size-8 cursor-pointer items-center justify-center max-md:-my-3 max-md:size-11">
            <input
              type="checkbox" data-testid={`select-${pin.id}`} aria-label={`Select change ${pin.id}`} checked={selected} disabled={busy}
              className="size-4 accent-[var(--brand)]" onChange={(e) => onSelect(e.target.checked)}
            />
          </label>
        )}
        <button
          type="button" onClick={onFocus} aria-label={`Show change ${index + 1} in the demo`}
          className="grid size-6 shrink-0 place-items-center rounded-full bg-brand text-xs font-semibold text-brand-foreground max-md:size-11"
        >
          {index + 1}
        </button>
        <span data-testid={`pin-source-${pin.id}`} className="flex items-center gap-1 font-medium text-muted-foreground">
          {(() => { const Icon = SOURCE_ICON[pin.source]; return <Icon className="size-3.5" aria-hidden /> })()}
          {SOURCE_LABEL[pin.source]}
        </span>
        {pin.severity && <span className={cn('rounded-full px-2 py-0.5 font-medium', SEVERITY_CHIP[pin.severity])}>{SEVERITY_LABEL[pin.severity]}</span>}
        {bumps > 0 && (
          <span data-testid={`pin-bumps-${pin.id}`} className="flex items-center gap-1 rounded-full bg-muted px-2 py-0.5 font-medium text-muted-foreground">
            <RepeatIcon className="size-3" aria-hidden /> Raised again ×{bumps}
          </span>
        )}
        {!(pin.status === 'applied' && pin.unverified) && (
          <Hint text={chipOf(pin, job)?.title ?? ''}>
            <span className={cn('ml-auto flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 font-medium', CHIP[pin.status])} data-testid={`pin-status-${pin.id}`}>
              {(() => { const c = chipOf(pin, job); const Icon = c?.icon; return Icon ? <Icon className={cn('size-3', c?.spin && 'animate-spin')} aria-hidden /> : null })()}
              {chipOf(pin, job)?.text ?? STATUS_LABEL[pin.status]}
            </span>
          </Hint>
        )}
      </div>
      {unknown && (
        <div data-testid={`pin-unknown-${pin.id}`} className="space-y-1.5">
          <p className="flex flex-wrap items-center gap-1.5 text-xs">
            <span className="rounded-full bg-status-warn/15 px-2 py-0.5 font-medium text-status-warn-text">Not on a known screen</span>
            <span className="min-w-0 break-words text-muted-foreground">written as “{pin.screen}”</span>
          </p>
          {editable && onChooseScreen && screenChoices.length > 0 && (
            <label className="grid gap-1 text-xs font-medium">
              Screen
              <select
                data-testid={`choose-screen-${pin.id}`} value="" disabled={busy} onChange={(e) => e.target.value && onChooseScreen(e.target.value)}
                className="h-8 w-full min-w-0 rounded-lg border bg-background px-2 text-xs font-normal max-md:h-11 max-md:text-sm"
              >
                <option value="">Choose the screen…</option>
                {screenChoices.map((s) => <option key={s} value={s}>{s}</option>)}
              </select>
            </label>
          )}
        </div>
      )}
      {(where || pin.version) && (
        <p className="flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
          {where && <span data-testid={`pin-where-${pin.id}`} className="break-words">{where}</span>}
          {pin.version && <span>raised on {pin.version}{pin.applied_in ? `, applied in ${pin.applied_in}` : ''}</span>}
        </p>
      )}
      <p className={cn('break-words', long && !more && 'line-clamp-4')} data-testid={`pin-text-${pin.id}`}>
        {pin.text || <span className="text-muted-foreground">(no comment)</span>}
      </p>
      {long && (
        <Button variant="link" size="sm" className="h-auto p-0 max-md:min-h-11" data-testid={`pin-more-${pin.id}`} onClick={() => setMore((m) => !m)}>
          {more ? 'Show less' : 'Show all'}
        </Button>
      )}
      {pin.fix && <p className="break-words text-xs text-muted-foreground"><span className="font-medium">Suggested fix:</span> {pin.fix}</p>}
      {(pin.notes?.length ?? 0) > 0 && (
        <details className="text-xs text-muted-foreground" data-testid={`pin-notes-${pin.id}`}>
          <summary className="cursor-pointer max-md:py-2">{pin.source === 'tester' ? 'From tester comments' : 'Raised again in other words'} ({pin.notes?.length})</summary>
          <ul className="mt-1 list-disc space-y-1 break-words pl-5">{pin.notes?.map((n, i) => <li key={i}>{n}</li>)}</ul>
        </details>
      )}
      {pin.status === 'applied' && pin.unverified && (
        <div className="flex flex-wrap items-center gap-2">
          <span data-testid={`pin-unverified-${pin.id}`} className="rounded-full bg-status-warn/10 px-2 py-0.5 text-xs font-medium text-status-warn-text">Applied, unverified</span>
          {editable && (
            <>
              <Button variant="outline" size="sm" className="max-md:h-11 max-md:flex-1" data-testid={`verify-${pin.id}`} disabled={busy} onClick={() => onHold('approved')}>
                <RepeatIcon /> Approve again
              </Button>
              <span data-testid={`verify-note-${pin.id}`} className="basis-full text-xs text-muted-foreground">The next Apply makes it again and re-checks it.</span>
            </>
          )}
        </div>
      )}
      {pin.reason && <p className="text-xs text-muted-foreground" data-testid={`pin-reason-${pin.id}`}>{pin.status === 'rejected' ? 'Why: ' : ''}{pin.reason}</p>}
      {pin.bring_from && <p className="text-xs text-muted-foreground" data-testid={`pin-bring-${pin.id}`}>Bring an idea over from {bringLabel ?? `Option ${pin.bring_from.option.toUpperCase()}`}</p>}
      {pin.screen && !unknown && (
        <Button variant="ghost" size="sm" className="-ml-2 max-md:h-11" data-testid={`jump-${pin.id}`} onClick={onJump}>
          <CrosshairIcon /> Show in the demo
        </Button>
      )}
      {undoable && (
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" size="sm" className="max-md:h-11 max-md:flex-1" data-testid={`undo-${pin.id}`} disabled={busy} onClick={() => onDecide('reopen')}>
            <Undo2Icon /> Undo
          </Button>
        </div>
      )}
      {decidable && (rejecting ? (
        <ReasonForm
          id={pin.id} confirm="Reject" busy={busy} onCancel={() => setRejecting(false)}
          label="Why reject it? One line: it goes into the brief, and nobody raises it again."
          onSubmit={(r) => { onDecide('reject', r); setRejecting(false) }}
        />
      ) : (
        <div className="flex flex-wrap gap-2">
          {undecided && <Button size="sm" className="max-md:h-11 max-md:flex-1" data-testid={`approve-${pin.id}`} disabled={busy} onClick={() => onDecide('approve')}><CheckIcon /> Approve</Button>}
          <Button variant="outline" size="sm" className="max-md:h-11 max-md:flex-1" data-testid={`carry-${pin.id}`} disabled={busy} onClick={() => onDecide('carry')}><CornerDownRightIcon /> Carry to dev</Button>
          <Button variant="outline" size="sm" className="max-md:h-11 max-md:flex-1" data-testid={`reject-${pin.id}`} disabled={busy} onClick={() => setRejecting(true)}><XIcon /> Reject</Button>
          {pin.status === 'approved' && (pin.source === 'you' || pin.source === 'chat') && (
            <Button variant="ghost" size="sm" className="max-md:h-11 max-md:flex-1" data-testid={`hold-${pin.id}`} disabled={busy} onClick={() => onHold('proposed')}><PauseIcon /> Hold back</Button>
          )}
        </div>
      ))}
    </li>
  )
}

/** The bar for the selected changes: one request, one reason. */
function BulkBar({ count, undo, busy, onClear, onBulk }: {
  count: number; undo: boolean; busy: boolean; onClear: () => void; onBulk: (action: BulkDecisionRequest['action'], reason?: string) => void
}) {
  const [asking, setAsking] = useState(false)
  return (
    <div data-testid="bulk-bar" className="sticky bottom-2 z-10 space-y-2 md:bottom-[calc(0.5rem+var(--safe-bottom))] rounded-xl border bg-card p-3 shadow-md">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span data-testid="bulk-count" className="font-medium">{count} selected</span>
        <Button variant="ghost" size="sm" className="max-md:h-11" onClick={onClear}>Clear</Button>
      </div>
      {undo ? (
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" size="sm" className="max-md:h-11" data-testid="bulk-undo" disabled={busy} onClick={() => onBulk('reopen')}><Undo2Icon /> Undo</Button>
        </div>
      ) : asking ? (
        <ReasonForm
          id="bulk" confirm={`Reject ${count}`} busy={busy} onCancel={() => setAsking(false)}
          label={`One reason for all ${count}: it goes into the brief, and nobody raises them again.`}
          onSubmit={(r) => { onBulk('reject', r); setAsking(false) }}
        />
      ) : (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" className="max-md:h-11" data-testid="bulk-approve" disabled={busy} onClick={() => onBulk('approve')}><CheckIcon /> Approve</Button>
          <Button variant="outline" size="sm" className="max-md:h-11" data-testid="bulk-carry" disabled={busy} onClick={() => onBulk('carry')}><CornerDownRightIcon /> Carry to dev</Button>
          <Button variant="outline" size="sm" className="max-md:h-11" data-testid="bulk-reject" disabled={busy} onClick={() => setAsking(true)}><XIcon /> Reject with one reason</Button>
        </div>
      )}
    </div>
  )
}

function Select({ id, label, value, options, onChange }: {
  id: string; label: string; value: string; options: [string, string][]; onChange: (v: string) => void
}) {
  return (
    <select
      aria-label={label} data-testid={`filter-${id}`} value={value} onChange={(e) => onChange(e.target.value)}
      className="h-8 min-w-0 max-w-full flex-1 rounded-lg border bg-background px-2 text-xs max-md:h-11 max-md:text-sm"
    >
      {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
    </select>
  )
}

export function ChangesPanel({
  pins, loading, error, editable, draft, saving, focused, deciding, onFocus, onJump, onSaveDraft, onCancelDraft, onHold, onDecide, onBulk,
  bringChoices = [], screenChoices = [], onChooseScreen, blocked, job = null, statusRequest = null, empty, foot, children,
}: {
  pins: Pin[]; loading: boolean; error: string | null
  /** changes can be added and decided only on the version you can still change (the latest one) */
  editable: boolean
  draft: PinClick | null; saving: boolean; focused: string | null; deciding: boolean
  onFocus: (id: string) => void; onJump: (pin: Pin) => void; onSaveDraft: (text: string, bring?: string) => void; onCancelDraft: () => void
  onHold: (pin: Pin, status: 'approved' | 'proposed') => void
  onDecide: (pin: Pin, action: DecisionAction, reason?: string) => void
  onBulk: (body: BulkDecisionRequest) => void
  /** the other built options of this round: a change can ask to bring an idea over from one of them */
  bringChoices?: { id: string; label: string }[]
  /** the brief's screen names, and what choosing one for a change that is not on a known screen does (#1412) */
  screenChoices?: string[]
  onChooseScreen?: (pin: Pin, screen: string) => void
  /** why nothing can be changed here, when it is not just an old version */
  blocked?: 'needsPick' | 'archived'
  /** an Apply is running (its start): the approved changes say Applying, the ones added since say Next round */
  job?: { startedAt: string } | null
  /** a request to show only one status (the checklist's "Fix ›"); applied again on each new nonce */
  statusRequest?: { status: ChangeFilters['status']; nonce: number } | null
  /** replaces the empty-list line (the Refine step says what to do first) */
  empty?: ReactNode
  /** under the list: the Apply row */
  foot?: ReactNode
  /** the review controls, above the list */
  children?: ReactNode
}) {
  const [rawFilters, setFilters] = useState<ChangeFilters>(() => (statusRequest ? { ...NO_FILTERS, status: statusRequest.status } : NO_FILTERS))
  const requested = statusRequest?.nonce ?? null
  const lastNonce = useRef(requested)
  useEffect(() => {
    if (requested === lastNonce.current) return
    lastNonce.current = requested
    if (statusRequest) setFilters({ ...NO_FILTERS, status: statusRequest.status })
  }, [requested, statusRequest])
  const screens = [...new Set(pins.map((p) => p.screen ?? '').filter(Boolean))]
  // a screen filter whose screen is gone (a refetch, another version) counts as "all screens", so the list is never empty by a stale filter
  const filters = rawFilters.screen !== 'all' && !screens.includes(rawFilters.screen) ? { ...rawFilters, screen: 'all' } : rawFilters
  const [picked, setPicked] = useState<string[]>([])
  const shown = filterChanges(pins, filters)
  const undecided = shown.filter((p) => p.status === 'proposed')
  const undoFilter = filters.status === 'carried' || filters.status === 'rejected'
  const decided = shown.filter((p) => p.status === 'carried' || p.status === 'rejected')
  // only changes that are still undecided (or carried / rejected, to undo) can stay selected (a refetch may have changed some).
  // A selection holds one kind: the bar offers the decisions for undecided items, or Undo for carried and rejected ones.
  const kind = (p: Pin) => (p.status === 'proposed' ? 'undecided' : 'decided')
  const first = shown.find((p) => picked.includes(p.id) && (p.status === 'proposed' || p.status === 'carried' || p.status === 'rejected'))
  const group = first ? (kind(first) === 'undecided' ? undecided : undoFilter ? decided : []) : []
  const selected = picked.filter((id) => group.some((p) => p.id === id))
  const undoing = first !== undefined && kind(first) === 'decided'
  const toggle = (id: string, on: boolean) => {
    const pin = shown.find((p) => p.id === id)
    // ticking the other kind starts a new selection (undecided and carried / rejected items are never decided together)
    const same = pin ? selected.filter((x) => { const o = shown.find((p) => p.id === x); return o && kind(o) === kind(pin) }) : selected
    setPicked(on ? [...same, id] : selected.filter((x) => x !== id))
  }
  const bulk = (action: DecisionAction, reason?: string) => {
    onBulk({ action, pin_ids: selected, ...(reason ? { reason } : {}) })
    setPicked([])
  }
  const toDecide = pins.filter((p) => p.status === 'proposed').length
  const approved = pins.filter((p) => p.status === 'approved').length
  return (
    <section id="changes-panel" aria-label="Changes" data-testid="changes-panel" className="scroll-mt-24 space-y-2.5 rounded-xl border bg-card p-3.5">
      <h2 className="flex flex-wrap items-center gap-2 text-sm font-semibold">
        <ListChecksIcon className="size-4 text-muted-foreground" aria-hidden /> Changes
        <span data-testid="changes-count" className="text-xs font-normal text-muted-foreground tabular-nums">
          {pins.length}{pins.length > 0 ? ` · ${approved} approved · ${toDecide} to decide` : ''}
        </span>
      </h2>
      {children}
      {draft && <Draft click={draft} saving={saving} onSave={onSaveDraft} onCancel={onCancelDraft} bringChoices={bringChoices} />}
      {error ? (
        <p role="alert" className="text-sm text-status-fail-text">{error}</p>
      ) : loading ? (
        <div className="h-10 animate-pulse rounded-lg bg-muted/50" aria-busy="true" />
      ) : pins.length === 0 && !draft ? (
        (empty ?? <p data-testid="pins-empty" className="text-sm text-muted-foreground">
          {editable ? 'No changes yet. Open the demo full screen and pick an element, or run a review.' : blocked === 'needsPick' ? 'No changes yet. Pick this option to change it.' : blocked === 'archived' ? 'No changes. Earlier round: view only.' : 'No changes on this version.'}
        </p>)
      ) : (
        <>
          {pins.length > 1 && (
            <div data-testid="change-filters" className="flex flex-wrap gap-1.5">
              <Select id="source" label="Source" value={filters.source} onChange={(v) => setFilters({ ...filters, source: v as ChangeFilters['source'] })}
                options={[['all', 'All sources'], ...(Object.entries(SOURCE_LABEL) as [string, string][])]} />
              <Select id="severity" label="Severity" value={filters.severity} onChange={(v) => setFilters({ ...filters, severity: v as ChangeFilters['severity'] })}
                options={[['all', 'All severities'], ...SEVERITY_ORDER.map((s): [string, string] => [s, SEVERITY_LABEL[s]])]} />
              <Select id="screen" label="Screen" value={filters.screen} onChange={(v) => setFilters({ ...filters, screen: v })}
                options={[['all', 'All screens'], ...screens.map((s): [string, string] => [s, s])]} />
              <Select id="status" label="Status" value={filters.status} onChange={(v) => setFilters({ ...filters, status: v as ChangeFilters['status'] })}
                options={[['all', 'All statuses'], ['open', 'Open (to decide, approved)'], ...(Object.entries(STATUS_LABEL) as [string, string][])]} />
            </div>
          )}
          {editable && !undoFilter && pins.some((p) => p.status === 'carried' || p.status === 'rejected') && (
            <p data-testid="undo-hint" className="text-xs text-muted-foreground">Filter by Carried to dev or Rejected to select several and undo them together.</p>
          )}
          {editable && undoFilter && decided.length > 1 && (
            <label className="flex min-h-9 cursor-pointer items-center gap-2 text-xs font-medium max-md:min-h-11">
              <input
                type="checkbox" data-testid="select-all-undo" className="size-4 accent-[var(--brand)]" disabled={deciding}
                checked={undoing && selected.length === decided.length} onChange={(e) => setPicked(e.target.checked ? decided.map((p) => p.id) : [])}
              />
              Select all to undo ({decided.length})
            </label>
          )}
          {editable && undecided.length > 1 && (
            <label className="flex min-h-9 cursor-pointer items-center gap-2 text-xs font-medium max-md:min-h-11">
              <input
                type="checkbox" data-testid="select-all" className="size-4 accent-[var(--brand)]" disabled={deciding}
                checked={!undoing && selected.length === undecided.length} onChange={(e) => setPicked(e.target.checked ? undecided.map((p) => p.id) : [])}
              />
              Select all to decide ({undecided.length})
            </label>
          )}
          {shown.length === 0 && <p data-testid="changes-none-match" className="text-sm text-muted-foreground">Nothing matches these filters.</p>}
          <ol className="space-y-2">
            {shown.map((p) => (
              <Item
                key={p.id} pin={p} index={pins.indexOf(p)} focused={focused === p.id} editable={editable} busy={deciding} canSelectUndo={undoFilter}
                bringLabel={p.bring_from ? bringChoices.find((c) => c.id === p.bring_from?.option)?.label : undefined} job={job}
                screenChoices={screenChoices} onChooseScreen={onChooseScreen ? (screen) => onChooseScreen(p, screen) : undefined}
                selected={selected.includes(p.id)} onSelect={(on) => toggle(p.id, on)} onFocus={() => onFocus(p.id)} onJump={() => onJump(p)}
                onDecide={(action, reason) => onDecide(p, action, reason)} onHold={(status) => onHold(p, status)}
              />
            ))}
          </ol>
          {editable && selected.length > 0 && <BulkBar count={selected.length} undo={undoing} busy={deciding} onClear={() => setPicked([])} onBulk={bulk} />}
        </>
      )}
      {foot}
    </section>
  )
}
