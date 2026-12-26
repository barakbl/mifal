// "Finish design": the split editor. mifal proposes one ticket or several from the brief and the demo; the person edits
// titles, bodies, order, links, workflow and "start now", and decides on the docs PR. Creating hands off to the dev workflow.
//
// The two long waits (drafting ~25 s, creating ~40 s) show a spinner, what is happening, how long it usually takes and the
// elapsed seconds, in a live region. While creating, the dialog can NOT be closed (Escape, outside click, the X and Cancel are
// all off) and says why: closing mid-way could leave it half done. The server reports no steps yet; a step list is a follow-up.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { ArrowDownIcon, ArrowUpIcon, CircleAlertIcon, ExternalLinkIcon, Loader2Icon, PlusIcon, Trash2Icon } from 'lucide-react'
import { useNow } from '@/lib/format-run'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Switch } from '@/components/ui/switch'
import { Textarea } from '@/components/ui/textarea'
import { Hint } from '@/components/hint'
import { HttpError, qk } from '@/lib/api/client'
import { useRepoId } from '@/lib/repo'
import type { FinishRequest, FinishResult, Flow, NotRequirement, Requirement, Restated, SplitBlocker, SplitDraft, SplitProposal } from '@/lib/api/types'
import { useAddSpecReview, useDecideFinding, useFinishDesign, useProposeSplit, useRestatedCheck, useSavedSplit, useShots, useSplitCheck, useTakeShots } from './hooks'
import { dropReference, FinishChecks, MergeNotice, mustFixCount } from './FinishChecks'
import { Fold } from './Fold'
import { dropCriterion, withoutDecided } from './RestatedCriteria'
import { mergeEdits } from './splitMerge'
import type { NotKept } from './splitMerge'

/** the docs PR limit (`MAX_DOCS_BYTES` on the server) and a size in whole MB, rounded up */
export const DOCS_LIMIT_MB = 25
export const docsMb = (bytes: number) => Math.ceil(bytes / (1024 * 1024))
export const SPEC_WARNING = 'This workflow has no Spec review: the result will not be compared with the design (docs/workflows.md, Spec review).'

/** The warning of a chosen workflow with no Spec review, and the button that adds the step (#940). */
function SpecReviewNote({ workflows, onAdded }: { workflows: string[]; onAdded: (workflow: string) => void }) {
  const add = useAddSpecReview()
  if (workflows.length === 0) return null
  return (
    <div role="status" data-testid="no-spec-review" className="flex flex-wrap items-center gap-2 rounded-lg bg-status-warn/10 p-2.5 text-sm text-status-warn-text">
      <span className="min-w-0 flex-1 break-words">{SPEC_WARNING}{workflows.length > 1 || workflows[0] !== 'default' ? ` (${workflows.join(', ')})` : ''}</span>
      <Button
        variant="outline" size="sm" className="max-md:h-11" disabled={add.isPending} data-testid="add-spec-review"
        onClick={() => void (async () => { for (const w of workflows) { try { await add.mutateAsync(w); onAdded(w) } catch { return } } })()}
      >
        {add.isPending ? 'Adding…' : 'Add Spec review'}
      </Button>
    </div>
  )
}

/** Whole seconds since `active` became true (0 while it is false). */
function useElapsed(active: boolean): number {
  const now = useNow(active)
  // the start is the real clock of the render in which `active` turned on, not `now` (which is stale while idle);
  // until the first tick `now` is older than the start, so the clamp below shows 0
  const [start, setStart] = useState<number | null>(null)
  if (active && start === null) setStart(Date.now())
  else if (!active && start !== null) setStart(null)
  return start === null ? 0 : Math.max(0, Math.floor((now - start) / 1000))
}

/** A spinner and one line of text in a live region. */
function BusyNote({ testId, children }: { testId: string; children: React.ReactNode }) {
  return (
    <p role="status" data-testid={testId} className="flex items-start gap-2 break-words text-sm text-muted-foreground">
      <Loader2Icon className="mt-0.5 size-4 shrink-0 animate-spin" aria-hidden />
      <span className="min-w-0">{children}</span>
    </p>
  )
}

/** Would "`key` is blocked by `blocker`" close a loop (`blocker` already waits, directly or not, for `key`)? */
export function wouldCycle(tickets: SplitDraft[], key: string, blocker: string): boolean {
  if (key === blocker) return true
  const by = new Map(tickets.map((t) => [t.key, t.blocked_by]))
  const seen = new Set<string>()
  const todo = [blocker]
  while (todo.length) {
    const k = todo.pop() as string
    if (k === key) return true
    if (seen.has(k)) continue
    seen.add(k)
    todo.push(...(by.get(k) ?? []))
  }
  return false
}

/** Move the ticket at `index` by `delta` places. */
export function moved<T>(items: T[], index: number, delta: number): T[] {
  const to = index + delta
  if (to < 0 || to >= items.length) return items
  const out = [...items]
  out.splice(to, 0, ...out.splice(index, 1))
  return out
}

/** the most tickets one Finish keeps (`MAX_TICKETS` on the server) */
export const MAX_TICKETS = 20

/** the first `t{n}` key no ticket has */
export function freeKey(tickets: SplitDraft[]): string {
  const used = new Set(tickets.map((t) => t.key))
  let n = tickets.length + 1
  while (used.has(`t${n}`)) n += 1
  return `t${n}`
}

export function buildFinishRequest(
  option: string, tickets: SplitDraft[], docsPr: boolean, umbrellaTitle: string, layoutReasons: Record<string, string> = {},
  list: { version?: string | null; fingerprint?: string } = {},
): FinishRequest {
  const reasons = Object.fromEntries(Object.entries(layoutReasons).map(([k, v]) => [k, v.trim()]).filter(([, v]) => v !== ''))
  return {
    ...(Object.keys(reasons).length > 0 ? { layout_overrides: reasons } : {}),
    ...(list.version ? { version: list.version } : {}), ...(list.fingerprint ? { fingerprint: list.fingerprint } : {}),
    option, docs_pr: docsPr, umbrella_title: tickets.length > 1 ? umbrellaTitle.trim() || null : null,
    tickets: tickets.map((t) => ({
      key: t.key, title: t.title.trim(), body: t.body, blocked_by: t.blocked_by, workflow: t.workflow, start: t.start, flows: t.flows, requirements: t.requirements, backend: t.backend ?? false,
    })),
  }
}

/** The title of a transition: `Triage list · row → Ticket detail`. */
export function flowTitle(f: Flow): string {
  const short = (s: string) => s.split(' / ')[0].trim()
  return `${short(f.from.screen) || 'Any screen'} · ${f.from.element.label || f.from.element.selector} → ${short(f.to.screen) || 'Any screen'}${f.kind === 'queue' ? ' (queue)' : ''}`
}

/** Every transition must belong to exactly one ticket: the ones that belong to none and to several. */
export function flowProblems(flows: Flow[], tickets: SplitDraft[]): { unassigned: Flow[]; doubled: Flow[] } {
  const count = (id: string) => tickets.filter((t) => t.flows.includes(id)).length
  return { unassigned: flows.filter((f) => count(f.id) === 0), doubled: flows.filter((f) => count(f.id) > 1) }
}

/** Every requirement must belong to exactly one ticket: the ones that belong to none and to several. */
export function requirementProblems(reqs: Requirement[], tickets: SplitDraft[]): { unassigned: Requirement[]; doubled: Requirement[] } {
  const count = (id: string) => tickets.filter((t) => t.requirements.includes(id)).length
  const mine = reqs.filter((r) => !r.split_check) // #1503: about the split itself: no ticket owns it, Finish checks it
  return { unassigned: mine.filter((r) => count(r.id) === 0), doubled: mine.filter((r) => count(r.id) > 1) }
}

const reqName = (r: Requirement) => `[${r.id}] ${r.text.length > 80 ? `${r.text.slice(0, 79)}…` : r.text}`

/** The tickets in building order, as waves: the first wave waits for nothing, each next one for the waves before it. */
export function buildingOrder(tickets: SplitDraft[]): string[][] {
  const depth = new Map<string, number>()
  const by = new Map(tickets.map((t) => [t.key, t]))
  const of = (key: string, trail: Set<string>): number => {
    const known = depth.get(key)
    if (known !== undefined) return known
    if (trail.has(key)) return 0
    trail.add(key)
    const d = Math.max(-1, ...(by.get(key)?.blocked_by ?? []).filter((k) => by.has(k)).map((k) => of(k, trail))) + 1
    trail.delete(key)
    depth.set(key, d)
    return d
  }
  const waves: string[][] = []
  for (const t of tickets) (waves[of(t.key, new Set())] ??= []).push(t.key)
  return waves.filter(Boolean)
}

/** The ticket that shows `screen` (the first one, as on the server). */
function ticketOfScreen(tickets: SplitDraft[], screen: string): string | null {
  if (!screen) return null
  return tickets.find((t) => t.screens.some((s) => s.screen === screen))?.key ?? null
}

/** The transitions between tickets `a` and `b`, with the count that leaves each of them. */
export function pairFlows(flows: Flow[], tickets: SplitDraft[], a: string, b: string): { ids: string[]; fromA: number; fromB: number } {
  const out = { ids: [] as string[], fromA: 0, fromB: 0 }
  for (const f of flows) {
    const from = ticketOfScreen(tickets, f.from.screen)
    const to = ticketOfScreen(tickets, f.to.screen)
    if (from === a && to === b) { out.ids.push(f.id); out.fromA++ }
    else if (from === b && to === a) { out.ids.push(f.id); out.fromB++ }
  }
  return out
}

/** `first` now runs before `second` (which owns both directions); null when the swap would close a loop. */
export function swapPair(tickets: SplitDraft[], flows: Flow[], first: string, second: string): SplitDraft[] | null {
  const without = tickets.map((t) => (t.key === first ? { ...t, blocked_by: t.blocked_by.filter((k) => k !== second) } : t))
  return wouldCycle(without, second, first) ? null : reorderPair(without, flows, first, second)
}

/** Make `second` wait for `first` and give it every transition between the two (the second ticket owns both directions). */
export function reorderPair(tickets: SplitDraft[], flows: Flow[], first: string, second: string): SplitDraft[] {
  const { ids } = pairFlows(flows, tickets, first, second)
  return tickets.map((t) => {
    if (t.key === first) return { ...t, blocked_by: t.blocked_by.filter((k) => k !== second), flows: t.flows.filter((id) => !ids.includes(id)) }
    if (t.key === second) return { ...t, blocked_by: [...new Set([...t.blocked_by, first])], flows: [...new Set([...t.flows, ...ids])] }
    return t
  })
}

const selectClass = 'h-9 w-full rounded-lg border border-input bg-transparent px-2.5 text-sm outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 max-md:h-11'

function TicketCard({ t, index, all, workflows, waits, flowCount, onChange, onBlock, onMove, onRemove }: {
  t: SplitDraft; index: number; all: SplitDraft[]; workflows: string[]; waits: boolean; flowCount: number
  onChange: (patch: Partial<SplitDraft>) => void; onBlock: (blocker: string, on: boolean) => void; onMove: (delta: number) => void; onRemove: (() => void) | null
}) {
  const others = all.filter((o) => o.key !== t.key)
  return (
    <section aria-label={`Ticket ${index + 1}`} data-testid={`split-ticket-${t.key}`} className="space-y-3 rounded-xl border bg-card p-3.5">
      <div className="flex items-center gap-2">
        <span className="grid size-6 shrink-0 place-items-center rounded-full bg-muted text-xs font-medium tabular-nums">{index + 1}</span>
        <Input
          aria-label={`Title of ticket ${index + 1}`} data-testid={`split-title-${t.key}`} value={t.title} maxLength={200}
          onChange={(e) => onChange({ title: e.target.value })} className="max-md:h-11"
        />
        <Button type="button" variant="ghost" size="icon" aria-label="Move up" disabled={index === 0} onClick={() => onMove(-1)} className="max-md:size-11"><ArrowUpIcon /></Button>
        <Button type="button" variant="ghost" size="icon" aria-label="Move down" disabled={index === all.length - 1} onClick={() => onMove(1)} className="max-md:size-11"><ArrowDownIcon /></Button>
        {onRemove && (
          <Button type="button" variant="ghost" size="icon" aria-label="Remove ticket" data-testid={`split-remove-${t.key}`} onClick={onRemove} className="max-md:size-11"><Trash2Icon /></Button>
        )}
      </div>
      <Textarea
        aria-label={`Body of ticket ${index + 1}`} data-testid={`split-body-${t.key}`} value={t.body} rows={8}
        onChange={(e) => onChange({ body: e.target.value })} className="font-mono text-xs"
      />
      <label className="flex min-h-6 items-center gap-2 text-sm max-md:min-h-11">
        <input
          type="checkbox" checked={t.backend ?? false} data-testid={`split-backend-${t.key}`}
          onChange={(e) => onChange({ backend: e.target.checked, ...(e.target.checked ? { screens: [], flows: [] } : {}) })}
        />
        <span>Backend: owns requirements but no screen</span>
      </label>
      {flowCount > 0 && !t.backend && (
        <p className="text-xs text-muted-foreground" data-testid={`split-flows-count-${t.key}`}>
          Wires {t.flows.length} {t.flows.length === 1 ? 'transition' : 'transitions'}; its Flows section is written again on Create.
        </p>
      )}
      {others.length > 0 && (
        <fieldset className="space-y-1.5">
          <legend className="text-xs font-medium text-muted-foreground">Blocked by</legend>
          <div className="flex flex-wrap gap-x-4 gap-y-1.5">
            {others.map((o) => {
              const on = t.blocked_by.includes(o.key)
              const n = all.findIndex((x) => x.key === o.key) + 1
              return (
                <label key={o.key} className="flex min-h-6 items-center gap-2 text-sm max-md:min-h-11">
                  <input
                    type="checkbox" checked={on} disabled={!on && wouldCycle(all, t.key, o.key)} data-testid={`split-block-${t.key}-${o.key}`}
                    onChange={(e) => onBlock(o.key, e.target.checked)}
                  />
                  <span>#{n} {o.title || 'Untitled'}</span>
                </label>
              )
            })}
          </div>
        </fieldset>
      )}
      <div className="flex flex-wrap items-end gap-x-6 gap-y-3">
        {workflows.length > 0 && (
          <label className="flex min-w-40 flex-1 flex-col gap-1 text-xs font-medium text-muted-foreground">
            Workflow
            <select
              className={selectClass} value={t.workflow ?? ''} data-testid={`split-workflow-${t.key}`}
              onChange={(e) => onChange({ workflow: e.target.value || null })}
            >
              {workflows.map((w) => <option key={w} value={w}>{w}</option>)}
            </select>
          </label>
        )}
        <label className="flex min-h-9 items-center gap-2 text-sm max-md:min-h-11">
          <Switch checked={t.start} onCheckedChange={(v) => onChange({ start: v })} aria-label="Start now" data-testid={`split-start-${t.key}`} />
          {waits ? 'Start when the docs are merged' : 'Start now'}
        </label>
        {waits && t.start && (
          <p className="text-xs text-muted-foreground" data-testid={`split-start-hint-${t.key}`}>
            Waits for the docs PR to merge, then starts.
          </p>
        )}
      </div>
    </section>
  )
}

function AddTicket({ tickets, workflows, defaultWorkflow, onAdd }: {
  tickets: SplitDraft[]; workflows: string[]; defaultWorkflow: string | null; onAdd: (t: SplitDraft) => void
}) {
  const [open, setOpen] = useState(false)
  const [title, setTitle] = useState('')
  const [body, setBody] = useState('')
  const [workflow, setWorkflow] = useState(defaultWorkflow ?? workflows[0] ?? '')
  const [backend, setBackend] = useState(false)
  const [blockers, setBlockers] = useState<string[]>([])
  const full = tickets.length >= MAX_TICKETS
  const reset = () => { setOpen(false); setTitle(''); setBody(''); setBackend(false); setBlockers([]) }
  if (!open) {
    return (
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" variant="outline" size="sm" className="max-md:h-11" disabled={full} data-testid="split-add" onClick={() => setOpen(true)}>
          <PlusIcon /> Add ticket
        </Button>
        {full && <p className="text-xs text-muted-foreground" data-testid="split-add-full">A design has at most {MAX_TICKETS} tickets.</p>}
      </div>
    )
  }
  return (
    <section aria-label="Add ticket" data-testid="split-add-form" className="space-y-3 rounded-xl border border-dashed bg-card p-3.5">
      <Input aria-label="Title of the new ticket" data-testid="split-add-title" value={title} maxLength={200} placeholder="Title" onChange={(e) => setTitle(e.target.value)} className="max-md:h-11" />
      <Textarea aria-label="Body of the new ticket" data-testid="split-add-body" value={body} rows={5} placeholder="Body" onChange={(e) => setBody(e.target.value)} className="font-mono text-xs" />
      {workflows.length > 0 && (
        <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
          Workflow
          <select className={selectClass} value={workflow} data-testid="split-add-workflow" onChange={(e) => setWorkflow(e.target.value)}>
            {workflows.map((w) => <option key={w} value={w}>{w}</option>)}
          </select>
        </label>
      )}
      <label className="flex min-h-6 items-center gap-2 text-sm max-md:min-h-11">
        <input type="checkbox" checked={backend} data-testid="split-add-backend" onChange={(e) => setBackend(e.target.checked)} />
        <span>Backend: owns requirements but no screen</span>
      </label>
      {!backend && (
        <p className="text-xs text-muted-foreground">A ticket with a screen needs a `## Screens and states` section with a state line, or Finish refuses it.</p>
      )}
      {tickets.length > 0 && (
        <fieldset className="space-y-1.5">
          <legend className="text-xs font-medium text-muted-foreground">Blocked by</legend>
          <div className="flex flex-wrap gap-x-4 gap-y-1.5">
            {tickets.map((o, i) => (
              <label key={o.key} className="flex min-h-6 items-center gap-2 text-sm max-md:min-h-11">
                <input
                  type="checkbox" checked={blockers.includes(o.key)} data-testid={`split-add-block-${o.key}`}
                  onChange={(e) => setBlockers((b) => (e.target.checked ? [...b, o.key] : b.filter((k) => k !== o.key)))}
                />
                <span>#{i + 1} {o.title || 'Untitled'}</span>
              </label>
            ))}
          </div>
        </fieldset>
      )}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="outline" size="sm" className="max-md:h-11" onClick={reset}>Cancel</Button>
        <Button
          type="button" size="sm" className="max-md:h-11" disabled={!title.trim()} data-testid="split-add-confirm"
          onClick={() => {
            onAdd({
              key: freeKey(tickets), title: title.trim(), body, blocked_by: blockers, screens: [], workflow: workflow || null, start: false,
              flows: [], requirements: [], backend,
            })
            reset()
          }}
        >
          Add
        </Button>
      </div>
    </section>
  )
}

function FlowsPanel({ flows, note, tickets, onToggle }: {
  flows: Flow[]; note: string; tickets: SplitDraft[]; onToggle: (flowId: string, key: string, on: boolean) => void
}) {
  const { unassigned, doubled } = flowProblems(flows, tickets)
  const [confirmed, setConfirmed] = useState<Set<string>>(new Set())
  const unsure = (f: Flow) => f.ambiguous && !confirmed.has(f.id)
  const allAmbiguous = flows.every((f) => f.ambiguous)
  const confirm = (id: string, on: boolean) => setConfirmed((c) => { const n = new Set(c); if (on) n.add(id); else n.delete(id); return n })
  return (
    <Fold
      testId="split-flows" open={unassigned.length > 0 || doubled.length > 0}
      summary={`${flows.length} transition${flows.length === 1 ? '' : 's'}, ${unassigned.length + doubled.length === 0 ? 'all have a ticket' : `${unassigned.length + doubled.length} need a ticket`}${flows.some(unsure) ? ` · ${flows.filter(unsure).length} to confirm` : ''}`}
    >
      <div>
        <h3 className="text-sm font-medium">Flows</h3>
        <p className="text-xs text-muted-foreground">
          The clicks that lead from one screen to another. Each one belongs to exactly one ticket, which wires it and lists it in its body.
          The Flows section of each body is written again from this list when the tickets are created.
        </p>
      </div>
      {allAmbiguous && (
        <p className="text-xs text-status-warn-text" data-testid="flows-all-ambiguous">
          None of these could be checked in a browser. Look at each one and mark it confirmed.
        </p>
      )}
      {note && <p role="status" className="text-xs text-status-warn-text" data-testid="flows-note">{note}</p>}
      {(unassigned.length > 0 || doubled.length > 0) && (
        <ul role="status" data-testid="flows-problems" className="space-y-1 rounded-lg border border-status-fail-text/30 p-2.5 text-sm text-status-fail-text">
          {unassigned.length > 0 && <li data-testid="flows-unassigned">No ticket wires: {unassigned.map(flowTitle).join('; ')}</li>}
          {doubled.length > 0 && <li data-testid="flows-doubled">More than one ticket wires: {doubled.map(flowTitle).join('; ')}</li>}
        </ul>
      )}
      <ul className="space-y-2">
        {flows.map((f) => (
          <li key={f.id} data-testid={`flow-${f.id}`} className="space-y-1 rounded-lg bg-muted/30 p-2.5">
            <p className="break-words text-sm">
              {flowTitle(f)}
              {unsure(f) && (
                <span data-testid={`flow-ambiguous-${f.id}`} className="ml-2 rounded bg-status-warn/10 px-1.5 py-0.5 text-xs text-status-warn-text">Check this one</span>
              )}
            </p>
            {f.ambiguous && f.note && <p className="break-words text-xs text-muted-foreground" data-testid={`flow-note-${f.id}`}>{f.note}</p>}
            {f.ambiguous && (
              <label className="flex min-h-6 items-center gap-2 text-xs max-md:min-h-11">
                <input type="checkbox" checked={confirmed.has(f.id)} onChange={(e) => confirm(f.id, e.target.checked)} data-testid={`flow-confirm-${f.id}`} />
                <span>Confirmed</span>
              </label>
            )}
            <div role="group" aria-label={`Ticket that wires ${flowTitle(f)}`} className="flex flex-wrap gap-x-4 gap-y-1">
              {tickets.map((t, i) => (
                <label key={t.key} className="flex min-h-6 items-center gap-2 text-sm max-md:min-h-11">
                  <input
                    type="checkbox" checked={t.flows.includes(f.id)} data-testid={`flow-owner-${f.id}-${t.key}`}
                    onChange={(e) => onToggle(f.id, t.key, e.target.checked)}
                  />
                  <span>#{i + 1} {t.title || 'Untitled'}</span>
                </label>
              ))}
            </div>
          </li>
        ))}
      </ul>
    </Fold>
  )
}

/** #1303: lines of the brief the split marked "not a requirement", with its reason; Undo gives the line to a ticket again. */
function NotRequirements({ items, onUndo }: { items: NotRequirement[]; onUndo: (n: NotRequirement) => void }) {
  if (items.length === 0) return null
  return (
    <Fold testId="not-requirements" summary={`${items.length} line${items.length === 1 ? ' is' : 's are'} not a requirement`}>
      <div>
        <h3 className="text-sm font-medium">Not a requirement</h3>
        <p className="text-xs text-muted-foreground">The split left these lines of the brief out of the tickets. Undo one to make it a requirement again.</p>
      </div>
      <ul className="space-y-2">
        {items.map((n) => (
          <li key={n.id} data-testid={`not-requirement-${n.id}`} className="flex flex-wrap items-start gap-2 rounded-lg bg-muted/30 p-2.5 text-sm">
            <p className="min-w-0 flex-1 break-words"><span className="font-mono text-xs">{n.id}</span> {n.text}<span className="block text-xs text-muted-foreground">Reason: {n.reason}</span></p>
            <Button variant="outline" size="sm" className="max-md:h-11" data-testid={`undo-not-requirement-${n.id}`} onClick={() => onUndo(n)}>Undo</Button>
          </li>
        ))}
      </ul>
    </Fold>
  )
}

function RequirementsPanel({ requirements, tickets, onMove }: {
  requirements: Requirement[]; tickets: SplitDraft[]; onMove: (id: string, key: string) => void
}) {
  const { unassigned, doubled } = requirementProblems(requirements, tickets)
  const mine = requirements.filter((r) => !r.split_check)
  return (
    <Fold
      testId="split-requirements" open={unassigned.length > 0 || doubled.length > 0}
      summary={unassigned.length + doubled.length === 0
        ? `${mine.length} requirement${mine.length === 1 ? '' : 's'}, all have a ticket`
        : `${mine.length - unassigned.length - doubled.length} of ${mine.length} requirements have a ticket`}
    >
      <div>
        <h3 className="text-sm font-medium">Requirements</h3>
        <p className="text-xs text-muted-foreground">
          Every item of the brief has an id (<code>spec.json</code>) and belongs to exactly one ticket. One that spans screens starts with the ticket
          that owns its screen: move it if another ticket should build it. The Requirements section of each body is written again on Create.
        </p>
      </div>
      {(unassigned.length > 0 || doubled.length > 0) && (
        <ul role="status" data-testid="requirements-problems" className="space-y-1 rounded-lg border border-status-fail-text/30 p-2.5 text-sm text-status-fail-text">
          {unassigned.length > 0 && <li data-testid="requirements-unassigned">No ticket owns: {unassigned.map(reqName).join('; ')}</li>}
          {doubled.length > 0 && <li data-testid="requirements-doubled">More than one ticket owns: {doubled.map(reqName).join('; ')}</li>}
        </ul>
      )}
      <ul className="max-h-80 space-y-2 overflow-y-auto overscroll-contain pr-1" data-testid="requirements-list">
        {requirements.map((r) => {
          const owners = tickets.filter((t) => t.requirements.includes(r.id))
          return (
            <li key={r.id} data-testid={`requirement-${r.id}`} className="space-y-1 rounded-lg bg-muted/30 p-2.5">
              <p className="break-words text-sm"><span className="font-mono text-xs">{r.id}</span> {r.text}</p>
              <p className="text-xs text-muted-foreground">{r.kind} · verify: {r.verify} · {r.source}</p>
              {r.split_check ? <p className="text-xs text-muted-foreground" data-testid={`requirement-split-check-${r.id}`}>Finish checks this itself</p> : <select
                aria-label={`Ticket that owns ${r.id}`} data-testid={`requirement-owner-${r.id}`} value={owners.length === 1 ? owners[0].key : ''}
                onChange={(e) => { if (e.target.value) onMove(r.id, e.target.value) }}
                className="h-8 max-w-full rounded-lg border bg-background px-2 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring max-md:h-11"
              >
                {owners.length !== 1 && <option value="">{owners.length === 0 ? 'Choose the ticket that owns it' : 'Several tickets own it: choose one'}</option>}
                {tickets.map((t, i) => <option key={t.key} value={t.key}>#{i + 1} {t.title || 'Untitled'}</option>)}
              </select>}
            </li>
          )
        })}
      </ul>
    </Fold>
  )
}

function OrderPanel({ tickets, flows, onSwap }: { tickets: SplitDraft[]; flows: Flow[]; onSwap: (first: string, second: string) => void }) {
  const waves = buildingOrder(tickets)
  const title = (key: string) => tickets.find((t) => t.key === key)?.title || 'Untitled'
  const pairs = tickets.flatMap((a, i) => tickets.slice(i + 1).map((b) => ({ a, b, p: pairFlows(flows, tickets, a.key, b.key) })))
    .filter(({ p }) => p.fromA > 0 && p.fromB > 0)
  return (
    <Fold testId="split-order" summary={`Building order: ${waves.length} step${waves.length === 1 ? '' : 's'}`}>
      <div>
        <h3 className="text-sm font-medium">Building order</h3>
        <p className="text-xs text-muted-foreground">
          A ticket whose screens link to another ticket's screens waits for it, so the target exists on main when the link is built.
          Change it with the blocked-by boxes on each ticket or the swap button. For tickets that link both ways, the one that waits wires both directions.
        </p>
      </div>
      <ol className="space-y-1 text-sm">
        {waves.map((w, i) => (
          <li key={w.join('|')} data-testid={`split-order-${i + 1}`}>{i + 1}. {w.map(title).join(', ')}{i > 0 && <span className="text-muted-foreground"> (after the ones above)</span>}</li>
        ))}
      </ol>
      {pairs.map(({ a, b }) => {
        const [first, second] = tickets.some((t) => t.key === a.key && t.blocked_by.includes(b.key)) ? [b, a] : [a, b]
        const stuck = swapPair(tickets, flows, second.key, first.key) === null
        return (
          <div key={`${a.key}-${b.key}`} className="space-y-1 rounded-lg bg-muted/30 p-2.5 text-sm">
            <p className="break-words">{title(a.key)} and {title(b.key)} link to each other. {title(second.key)} runs second and wires both directions.</p>
            <Button
              variant="outline" size="sm" className="max-md:min-h-11" data-testid={`split-swap-${a.key}-${b.key}`}
              onClick={() => onSwap(second.key, first.key)} disabled={stuck}
            >Swap order</Button>
            {stuck && <p role="status" className="text-xs text-status-fail-text">The order cannot be swapped: another ticket depends on it.</p>}
          </div>
        )
      })}
    </Fold>
  )
}

function Result({ result }: { result: FinishResult }) {
  return (
    <div className="space-y-3 text-sm" data-testid="finish-result">
      <p className={result.closed ? 'font-medium text-status-ok-text' : 'font-medium text-status-warn-text'}>
        {result.closed ? 'The design is finished.' : 'Not everything was created. Try again to make what is missing.'}
      </p>
      <ul className="space-y-1.5">
        {result.pr && <li><a className="inline-flex items-center gap-1 underline" href={result.pr.url} target="_blank" rel="noreferrer">Docs PR #{result.pr.number}<ExternalLinkIcon className="size-3" aria-hidden /></a> <span className="text-muted-foreground">merges like any pull request and closes the design issue; the tickets wait for it.</span></li>}
        {result.umbrella && <li><a className="inline-flex items-center gap-1 underline" href={result.umbrella.url} target="_blank" rel="noreferrer">Umbrella #{result.umbrella.number}<ExternalLinkIcon className="size-3" aria-hidden /></a></li>}
        {result.items.map((i) => (
          <li key={i.key}>
            {i.number != null
              ? <a className="inline-flex items-center gap-1 underline" href={i.url} target="_blank" rel="noreferrer">Ticket #{i.number}<ExternalLinkIcon className="size-3" aria-hidden /></a>
              : <span className="text-status-fail-text">A ticket was not created</span>}
          </li>
        ))}
      </ul>
      {result.errors.length > 0 && (
        <ul role="alert" className="space-y-1 rounded-lg border border-status-fail-text/30 p-2.5 text-status-fail-text">
          {result.errors.map((e) => <li key={e}>{e}</li>)}
        </ul>
      )}
      {result.umbrella_error && <p role="alert" className="text-status-fail-text">{result.umbrella_error}</p>}
    </div>
  )
}

export function FinishDialog({ open, onOpenChange, number, option, onDone, docsNotice, docsBytes }: {
  open: boolean; onOpenChange: (o: boolean) => void; number: number; option: string; onDone: () => void
  /** #1135: set when the docs PR leaves the dark screenshots out because the design is too big */
  docsNotice?: string
  /** #1135: the size of the docs PR as it would be written (WebP), when the server has worked it out */
  docsBytes?: number | null
}) {
  const propose = useProposeSplit(number, option)
  const savedSplit = useSavedSplit(number, option)
  const [saved, setSaved] = useState<'idle' | 'loading' | 'done'>('idle')
  const [savedError, setSavedError] = useState<string | null>(null)
  const [confirmAgain, setConfirmAgain] = useState(false)
  const finish = useFinishDesign(number)
  const [proposal, setProposal] = useState<SplitProposal | null>(null)
  const [tickets, setTickets] = useState<SplitDraft[]>([])
  const [docsPr, setDocsPr] = useState(true)
  const [umbrella, setUmbrella] = useState('')
  const [result, setResult] = useState<FinishResult | null>(null)
  const [specAdded, setSpecAdded] = useState<string[]>([])
  const [restated, setRestated] = useState<Restated[]>([])
  const [layoutReasons, setLayoutReasons] = useState<Record<string, string>>({})
  const [notKept, setNotKept] = useState<NotKept[]>([])
  const { mutate: ask, isPending: asking, isError: askFailed } = propose
  const loadingSaved = !proposal && saved !== 'done' && !asking
  const drafting = !loadingSaved && (asking || (!proposal && !askFailed && !savedError))
  const draftSecs = useElapsed(open && !result && drafting)
  const finishSecs = useElapsed(finish.isPending)

  const { reset: resetFinish } = finish
  /** `before`: the list and the edits the new one replaces (#1416): the person's titles, workflow, start and added tickets stay. */
  const adopt = useCallback((p: SplitProposal, before?: { original: SplitDraft[]; edited: SplitDraft[]; umbrella: string | null; docsPr: boolean | null }) => {
    setProposal(p)
    setRestated(p.restated ?? [])
    resetFinish()
    if (before) {
      const merged = mergeEdits(before.original, before.edited, p.tickets)
      setTickets(merged.tickets)
      setNotKept(merged.notKept)
      setUmbrella(before.umbrella ?? p.umbrella_title)
      setDocsPr(before.docsPr ?? p.has_ui)
      return
    }
    setTickets(p.tickets)
    setNotKept([])
    setLayoutReasons({})
    setDocsPr(p.has_ui)
    setUmbrella(p.umbrella_title)
  }, [resetFinish])
  const edited = proposal !== null && JSON.stringify(tickets) !== JSON.stringify(proposal.tickets)
  const runAgain = () => {
    setConfirmAgain(false)
    const before = proposal ? {
      original: proposal.tickets, edited: tickets, umbrella: umbrella !== proposal.umbrella_title ? umbrella : null, docsPr: docsPr !== proposal.has_ui ? docsPr : null,
    } : undefined
    ask(undefined, { onSuccess: (p) => adopt(p, before) })
  }
  // A paid run (up to $0.50) that keeps some of the person's edits and says which: ask first when there are edits.
  const askAgain = () => (edited ? setConfirmAgain(true) : runAgain())

  // The saved proposal (the one the person saw) first; only "Propose again", or no saved one, runs the agent.
  const { mutate: loadSaved } = savedSplit
  useEffect(() => {
    if (!open || saved !== 'idle') return
    setSaved('loading')
    loadSaved(undefined, {
      onSuccess: (p) => { if (p) adopt(p); setSaved('done') },
      // Only a 404 means "nothing saved": any other failure must not start a paid run that loses the tickets the person saw.
      onError: (e) => { if (!(e instanceof HttpError && e.status === 404)) setSavedError(e.message || 'Could not open the saved tickets.'); setSaved('done') },
    })
  }, [open, saved, loadSaved, adopt])

  useEffect(() => {
    if (!open || saved !== 'done' || savedError || proposal || asking || askFailed) return
    ask(undefined, { onSuccess: (p) => adopt(p) })
  }, [open, saved, savedError, proposal, asking, askFailed, ask, adopt])

  const flowList = proposal?.flows ?? []
  const noSpec = [...new Set(tickets.map((t) => t.workflow ?? proposal?.default_workflow ?? ''))]
    .filter((w) => w !== '' && (proposal?.no_spec_review ?? []).includes(w) && !specAdded.includes(w))
  const problems = flowProblems(flowList, tickets)
  const notReqs = proposal?.not_requirements ?? []
  const ownedIds = new Set(tickets.flatMap((t) => t.requirements))
  const hiddenReqs = new Set(notReqs.filter((n) => !ownedIds.has(n.id)).map((n) => n.id)) // #1303: nobody owns it until Undo
  const reqList = (proposal?.requirements ?? []).filter((r) => !hiddenReqs.has(r.id))
  const reqProblems = requirementProblems(reqList, tickets)
  const untitled = tickets.flatMap((t, i) => (t.title.trim() ? [] : [i + 1]))
  const localOk = tickets.length > 0 && untitled.length === 0 && problems.unassigned.length === 0 && problems.doubled.length === 0
    && reqProblems.unassigned.length === 0 && reqProblems.doubled.length === 0 && restated.length === 0
  const decide = useDecideFinding(number, option, proposal?.version ?? '')
  const recheck = useRestatedCheck(number)
  const dropRestated = (r: Restated) => {
    setTickets((all) => dropCriterion(all, r))
    setRestated((all) => all.filter((x) => !(x.ticket === r.ticket && x.criterion === r.criterion)))
  }
  const reopenRestated = (r: Restated) => decide.mutate({ id: r.pin_id, body: { action: 'reopen' } }, {
    onSuccess: () => {
      const next = tickets.map((t) => ({ ...t, body: withoutDecided(t.body, r.line) }))
      setTickets(next)
      recheck.mutate({ ...buildFinishRequest(option, next, docsPr, umbrella), version: proposal?.version ?? null }, { onSuccess: (c) => setRestated(c.restated) })
    },
  })
  const request = useMemo(
    () => buildFinishRequest(option, tickets, docsPr, umbrella, layoutReasons, { version: proposal?.version, fingerprint: proposal?.fingerprint }),
    [option, tickets, docsPr, umbrella, layoutReasons, proposal?.version, proposal?.fingerprint],
  )
  // what Finish would refuse for the tickets on screen, asked of the server (#1416): the count here is what it would refuse.
  // The reasons for a Layout that differs are not sent: the row that holds the box stays while the person types, and the client counts it as settled.
  const checkRequest = useMemo(
    () => buildFinishRequest(option, tickets, docsPr, umbrella, {}, { version: proposal?.version, fingerprint: proposal?.fingerprint }),
    [option, tickets, docsPr, umbrella, proposal?.version, proposal?.fingerprint],
  )
  const sc = useSplitCheck(number, checkRequest, open && proposal !== null && !result)
  // while the server has not answered (or could not), a gap in the lists is still listed at the top, not hidden in a fold (#1503)
  const none = { ticket: '', requirement: '', flow: '', screen: '', criterion: '', suggest: '' }
  const localBlockers: SplitBlocker[] = [
    ...reqProblems.unassigned.map((r): SplitBlocker => ({ ...none, kind: 'owner', requirement: r.id, message: `No ticket owns [${r.id}] ${r.text}` })),
    ...reqProblems.doubled.map((r): SplitBlocker => ({ ...none, kind: 'owner', requirement: r.id, message: `More than one ticket owns [${r.id}] ${r.text}` })),
    ...problems.unassigned.map((f): SplitBlocker => ({ ...none, kind: 'flow', flow: f.id, message: `No ticket wires ${flowTitle(f)}` })),
    ...problems.doubled.map((f): SplitBlocker => ({ ...none, kind: 'flow', flow: f.id, message: `More than one ticket wires ${flowTitle(f)}` })),
  ]
  const blockers = sc.failed || !sc.check ? localBlockers : sc.check.blockers
  const finishStale = finish.error instanceof HttpError && (finish.error.body as { reason?: string } | null)?.reason === 'stale_split'
  const stale = sc.check?.stale === true || finishStale
  const serverOpen = mustFixCount({ blockers: sc.check?.blockers ?? [], untitled: [], restated: [], layoutReasons })
  const serverOk = sc.failed || (sc.check !== undefined && !sc.pending && serverOpen === 0 && !sc.check.stale)
  const valid = localOk && serverOk && !finishStale
  const mustFix = mustFixCount({ blockers, untitled, restated, layoutReasons })
  const repo = useRepoId()
  const qc = useQueryClient()
  const retake = useTakeShots(number, option, proposal?.version ?? '')
  // the shots are taken in the background: when they are done the check is asked again, so the blocker goes by itself
  const shots = useShots(number, option, proposal?.version ?? '', proposal !== null)
  const shotsRunning = shots.data?.status === 'running'
  const wasRunning = useRef(false)
  useEffect(() => {
    if (shotsRunning) { wasRunning.current = true; return }
    if (wasRunning.current) { wasRunning.current = false; void qc.invalidateQueries({ queryKey: qk.brief(repo, number) }) }
  }, [shotsRunning, qc, repo, number])
  const retakeShots = () => retake.mutate()
  useEffect(() => { if (sc.check && !sc.pending) setRestated(sc.check.restated) }, [sc.check, sc.pending])
  const wire = (fid: string, key: string) => setTickets((all) => all.map((t) => (
    t.key === key ? { ...t, flows: [...new Set([...t.flows, fid])] } : { ...t, flows: t.flows.filter((f) => f !== fid) }
  )))
  const dropRef = (ticket: string, criterion: string, rid: string) => setTickets((all) => all.map((t) => (t.key === ticket ? { ...t, body: dropReference(t.body, criterion, rid) } : t)))
  const editTicket = (key: string, field: 'body' | 'title') => {
    const el = document.querySelector<HTMLElement>(`[data-testid="split-${field}-${key}"]`)
    if (typeof el?.scrollIntoView === 'function') el.scrollIntoView({ block: 'center' })
    el?.focus()
  }
  const patch = (key: string, p: Partial<SplitDraft>) => setTickets((all) => all.map((t) => (t.key === key ? { ...t, ...p } : t)))
  const remove = (key: string) => setTickets((all) => {
    const gone = all.find((t) => t.key === key)
    const rest = all.filter((t) => t.key !== key).map((t) => ({ ...t, blocked_by: t.blocked_by.filter((k) => k !== key) }))
    // the transitions of a removed ticket go to the first one left (never twice)
    if (gone && rest.length) {
      const f = Math.max(0, rest.findIndex((t) => !t.backend)) // a backend ticket wires no transition
      rest[0] = { ...rest[0], requirements: [...new Set([...rest[0].requirements, ...gone.requirements])] }
      rest[f] = { ...rest[f], flows: [...new Set([...rest[f].flows, ...gone.flows])] }
    }
    return rest
  })
  const toggleFlow = (id: string, key: string, on: boolean) => setTickets((all) => all.map((t) => (
    t.key !== key ? t : { ...t, flows: on ? [...new Set([...t.flows, id])] : t.flows.filter((f) => f !== id) }
  )))
  // a requirement has one owner: picking a ticket takes it from the others
  const moveRequirement = (id: string, key: string) => setTickets((all) => all.map((t) => (
    t.key === key ? { ...t, requirements: [...new Set([...t.requirements, id])] } : { ...t, requirements: t.requirements.filter((r) => r !== id) }
  )))
  // Ticking a box for a pair that links both ways moves its transitions too, like the swap button, so the second ticket owns both directions.
  const blockBy = (key: string, blocker: string, on: boolean) => setTickets((all) => {
    const { fromA, fromB } = pairFlows(flowList, all, key, blocker)
    if (on && fromA > 0 && fromB > 0) return reorderPair(all, flowList, blocker, key)
    return all.map((t) => (t.key === key ? { ...t, blocked_by: on ? [...t.blocked_by, blocker] : t.blocked_by.filter((k) => k !== blocker) } : t))
  })
  const swapOrder = (first: string, second: string) => setTickets((all) => swapPair(all, flowList, first, second) ?? all)
  const submit = () => finish.mutate(request, { onSuccess: (r) => setResult(r) })

  return (
    <Dialog open={open} onOpenChange={(o) => { if (!finish.isPending) onOpenChange(o) }}>
      <DialogContent data-testid="finish-dialog" showCloseButton={!finish.isPending} className="max-h-[92dvh] gap-3 overflow-x-hidden overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{proposal?.has_ui === false ? 'Split into tickets' : 'Finish design'}</DialogTitle>
          <DialogDescription>
            {result ? 'What was made.' : 'Edit the tickets that build this design. Each one waits for the design issue, so nothing starts before the docs are on main.'}
          </DialogDescription>
        </DialogHeader>

        {result ? <Result result={result} /> : loadingSaved ? (
          <div aria-busy="true" className="space-y-2">
            <BusyNote testId="finish-opening-saved">Opening the saved tickets…</BusyNote>
            <div className="h-40 animate-pulse rounded-xl bg-muted/40" />
          </div>
        ) : drafting ? (
          <div data-testid="finish-loading" aria-busy="true" className="space-y-2">
            <BusyNote testId="finish-drafting">
              Drafting the tickets from the brief and the demo… usually 15-30 s · <span data-testid="finish-elapsed" aria-hidden="true">{draftSecs} s elapsed</span>
            </BusyNote>
            <div className="h-40 animate-pulse rounded-xl bg-muted/40" />
          </div>
        ) : !proposal ? (
          <div role="alert" className="flex flex-wrap items-center gap-3 rounded-xl border border-status-fail-text/30 p-3 text-sm text-status-fail-text">
            <CircleAlertIcon className="size-4 shrink-0" aria-hidden />
            <span className="min-w-0 flex-1">{savedError ?? propose.error?.message ?? 'Could not draft the tickets.'}</span>
            <Button variant="outline" size="sm" className="max-md:h-11" onClick={() => { propose.reset(); setSavedError(null); setSaved('idle') }}>Retry</Button>
          </div>
        ) : (
          <div className="space-y-3">
            {askFailed && (
              <div role="alert" data-testid="split-again-failed" className="flex flex-wrap items-center gap-3 rounded-xl border border-status-fail-text/30 p-3 text-sm text-status-fail-text">
                <CircleAlertIcon className="size-4 shrink-0" aria-hidden />
                <span className="min-w-0 flex-1">Could not draft a new split; your tickets are kept. {propose.error?.message}</span>
                <Button variant="outline" size="sm" className="max-md:h-11" onClick={() => propose.reset()}>Dismiss</Button>
              </div>
            )}
            {proposal.fallback && (
              <p role="status" data-testid="split-fallback" className="rounded-lg bg-status-warn/10 p-2.5 text-sm text-status-warn-text">
                {proposal.paused ? 'The run budget is used up, so this is one ticket made from the brief. Edit it, or raise the budget and try again.' : 'The draft failed, so this is one ticket made from the brief. Edit it as you like.'}
              </p>
            )}
            <FinishChecks
              tickets={tickets} blockers={blockers} restated={restated} warnings={proposal.warnings ?? []} notes={proposal.notes ?? []} untitled={untitled}
              stale={stale} checking={sc.pending} failed={sc.failed} layoutReasons={layoutReasons} busy={decide.isPending || recheck.isPending || asking}
              retaking={retake.isPending || shotsRunning} onReason={(screen, text) => setLayoutReasons((r) => ({ ...r, [screen]: text }))} onGive={moveRequirement} onWire={wire} onDropRef={dropRef}
              onEdit={editTicket} onRetake={retakeShots} onAgain={runAgain} onDropRestated={dropRestated} onReopenRestated={reopenRestated}
            />
            <MergeNotice
              items={notKept} onDismiss={() => setNotKept([])}
              onUseText={(n) => { setTickets((all) => all.map((t) => (t.key === n.ticket ? { ...t, body: n.body ?? t.body } : t))); setNotKept((all) => all.filter((x) => x.id !== n.id)) }}
            />
            <div className="flex flex-wrap items-center justify-end gap-2">
              <span className="mr-auto text-xs text-muted-foreground">Saved proposal</span>
              {confirmAgain ? (
                <div role="alert" data-testid="split-again-confirm" className="flex flex-wrap items-center gap-2 text-sm">
                  <span>Make the list again? Costs up to $0.50. Your titles, workflow, “start now” and added tickets are kept; edited text is not (you can put it back).</span>
                  <Button size="sm" className="max-md:h-11" data-testid="split-again-yes" onClick={runAgain}>Make the list again</Button>
                  <Button variant="outline" size="sm" className="max-md:h-11" onClick={() => setConfirmAgain(false)}>Cancel</Button>
                </div>
              ) : (
                <Hint text="Runs the agent again (up to $0.50). Your titles, workflow, “start now” and added tickets are kept; what is not kept is listed.">
                  <Button variant="outline" size="sm" className="max-md:h-11" data-testid="split-again" onClick={askAgain}>Make the list again</Button>
                </Hint>
              )}
            </div>
            <SpecReviewNote workflows={noSpec} onAdded={(w) => setSpecAdded((a) => [...a, w])} />
            {tickets.map((t, i) => (
              <TicketCard
                key={t.key} t={t} index={i} all={tickets} workflows={proposal.workflows} waits={docsPr && proposal.has_ui} flowCount={flowList.length} onChange={(p) => patch(t.key, p)} onBlock={(blocker, on) => blockBy(t.key, blocker, on)}
                onMove={(d) => setTickets((all) => moved(all, i, d))} onRemove={tickets.length > 1 ? () => remove(t.key) : null}
              />
            ))}
            <AddTicket
              tickets={tickets} workflows={proposal.workflows} defaultWorkflow={proposal.default_workflow}
              onAdd={(t) => setTickets((all) => (all.length >= MAX_TICKETS ? all : [...all, t]))}
            />
            {tickets.some((t) => t.blocked_by.length > 0) && <OrderPanel tickets={tickets} flows={flowList} onSwap={swapOrder} />}
            {flowList.length > 0 && <FlowsPanel flows={flowList} note={proposal.flows_note} tickets={tickets} onToggle={toggleFlow} />}
            <NotRequirements items={notReqs.filter((n) => hiddenReqs.has(n.id))} onUndo={(n) => moveRequirement(n.id, n.owner || tickets[0]?.key || '')} />
            {reqList.length > 0 && <RequirementsPanel requirements={reqList} tickets={tickets} onMove={moveRequirement} />}
            {tickets.length > 1 && (
              <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
                Umbrella title
                <Input value={umbrella} maxLength={200} onChange={(e) => setUmbrella(e.target.value)} data-testid="split-umbrella" className="max-md:h-11" />
              </label>
            )}
            <div className="rounded-xl border p-3.5">
              <label className="flex items-start gap-3 text-sm">
                <Switch checked={docsPr} onCheckedChange={setDocsPr} aria-label={proposal.has_ui ? 'Docs PR' : 'Keep the brief in the repo'} data-testid="split-docs-pr" className="mt-0.5" />
                <span>
                  <span className="font-medium">{proposal.has_ui ? 'Add the design to the repo (docs PR)' : 'Keep the brief in the repo (docs PR)'}</span>
                  <span className="block text-muted-foreground">
                    A pull request adds <code className="break-all text-xs">{proposal.design_path}</code>{proposal.has_ui ? ': the demo, its screenshots and the brief' : ': the brief'}. It closes the design issue when it merges.
                    {!docsPr && ' Without it the design issue is closed now with a note.'}
                  </span>
                </span>
              </label>
              {docsPr && docsBytes != null && (
                <p data-testid="docs-size" className="mt-2 text-xs text-muted-foreground">Docs PR: {docsMb(docsBytes)} MB of {DOCS_LIMIT_MB} MB</p>
              )}
              {docsPr && docsNotice && <p data-testid="docs-notice" role="status" className="mt-2 text-xs text-status-warn-text">{docsNotice}</p>}
              {docsPr && proposal.files.length > 0 && (
                <details className="mt-2 text-xs text-muted-foreground">
                  <summary className="cursor-pointer">{proposal.files.length} files</summary>
                  <ul className="mt-1 max-h-32 space-y-0.5 overflow-y-auto break-all font-mono">{proposal.files.map((f) => <li key={f}>{f}</li>)}</ul>
                </details>
              )}
            </div>
            {finish.isError && (
              <p role="alert" data-testid="finish-error" className="flex items-start gap-2 text-sm text-status-fail-text">
                <CircleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden />{finish.error.message}
              </p>
            )}
          </div>
        )}

        {finish.isPending && (
          <div data-testid="finish-progress" className="space-y-1 rounded-xl border bg-muted/40 p-3">
            <BusyNote testId="finish-progress-text">
              {docsPr ? 'Creating the tickets and the docs PR…' : 'Creating the tickets…'} usually under a minute · <span data-testid="finish-progress-elapsed" aria-hidden="true">{finishSecs} s</span>
            </BusyNote>
            <p data-testid="finish-close-hint" className="text-xs text-muted-foreground">
              Finishing… this takes up to a minute. Closing now could leave it half done.
            </p>
          </div>
        )}

        <DialogFooter data-testid="finish-footer" className="max-md:sticky max-md:bottom-0 max-md:-mb-4 max-md:bg-popover max-md:py-2">
          {result ? (
            <>
              {!result.closed && <Button variant="outline" className="max-md:h-11" onClick={() => { setResult(null); submit() }} disabled={finish.isPending}>Try again</Button>}
              <Button className="max-md:h-11" data-testid="finish-done" onClick={result.closed ? onDone : () => onOpenChange(false)}>{result.closed ? 'Back to the board' : 'Close'}</Button>
            </>
          ) : (
            <>
              {stale ? (
                <p data-testid="finish-needs-fresh" className="self-center text-sm text-status-fail-text max-md:w-full">
                  The design changed after this list was made: make the list again
                </p>
              ) : mustFix > 0 && (
                <p data-testid="finish-needs-fix" className="self-center text-sm text-status-fail-text max-md:w-full">
                  {mustFix} thing{mustFix === 1 ? '' : 's'} to fix before Finish
                </p>
              )}
              <Button variant="outline" className="max-md:h-11" onClick={() => onOpenChange(false)} disabled={finish.isPending}>Cancel</Button>
              <Button className="max-md:h-11" data-testid="finish-create" disabled={!proposal || !valid || finish.isPending} aria-busy={finish.isPending || drafting} onClick={submit}>
                {finish.isPending ? (
                  <><Loader2Icon className="animate-spin" aria-hidden />{tickets.length === 1 ? 'Creating 1 ticket…' : `Creating ${tickets.length} tickets…`}</>
                ) : drafting ? (
                  <><Loader2Icon className="animate-spin" aria-hidden />Drafting…</>
                ) : tickets.length > 1 ? `Create ${tickets.length} tickets` : 'Create ticket'}
              </Button>
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
