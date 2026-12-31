import { Hint } from '@/components/hint'
import { useState, type ReactNode } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import {
  BanIcon, CheckCheckIcon, Loader2Icon, CircleDashedIcon, CircleSlashIcon, ClockIcon, CodeIcon, GitBranchIcon, GitMergeIcon, HourglassIcon, LayersIcon,
  MoreHorizontalIcon, PauseCircleIcon, RefreshCwIcon, RotateCcwIcon, ScanSearchIcon, ArrowUpFromLineIcon, XIcon,
  type LucideIcon,
} from 'lucide-react'
import { Link, useInRouterContext } from 'react-router'
import { toast } from 'sonner'
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter,
  AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { ConfirmSheet } from '@/components/confirm-sheet'
import { Button } from '@/components/ui/button'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { api, qk } from '@/lib/api/client'
import type { CardSuggestion, FinalPr, StackHold, StackState, SubTicket } from '@/lib/api/types'
import { useIsMobile } from '@/hooks/use-mobile'
import { repoPath, useOptionalRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'

/** The state chip of a stacked sub-ticket: icon and text, never colour alone. */
export const STACK_STATE: Record<StackState, { label: string; icon: LucideIcon; tone: string }> = {
  queued: { label: 'Queued', icon: ClockIcon, tone: 'bg-status-idle/12 text-status-idle ring-status-idle/25' },
  waiting_blocker: { label: 'Waiting for blocker', icon: HourglassIcon, tone: 'bg-status-warn/12 text-status-warn-text ring-status-warn/25' },
  waiting_slot: { label: 'Waiting for a slot', icon: CircleDashedIcon, tone: 'bg-status-idle/12 text-status-idle ring-status-idle/25' },
  coding: { label: 'Coding', icon: CodeIcon, tone: 'bg-status-active/12 text-status-active-text ring-status-active/25' },
  in_review: { label: 'In review', icon: ScanSearchIcon, tone: 'bg-brand/10 text-brand ring-brand/25' },
  restacking: { label: 'Restacking', icon: RefreshCwIcon, tone: 'bg-status-active/12 text-status-active-text ring-status-active/25' },
  in_branch: { label: 'In branch', icon: GitBranchIcon, tone: 'bg-status-ok/12 text-status-ok-text ring-status-ok/25' },
  ready_to_merge: { label: 'Ready to merge', icon: CheckCheckIcon, tone: 'bg-status-ok/12 text-status-ok-text ring-status-ok/25' },
  merged: { label: 'Merged', icon: GitMergeIcon, tone: 'bg-status-ok/12 text-status-ok-text ring-status-ok/25' },
  paused: { label: 'Paused', icon: PauseCircleIcon, tone: 'bg-status-fail/8 text-status-fail-text ring-status-fail/25' },
  in_lane: { label: 'In a lane', icon: LayersIcon, tone: 'bg-brand/10 text-brand ring-brand/25' },
  closed_not_planned: { label: 'Closed, not planned', icon: CircleSlashIcon, tone: 'bg-muted text-muted-foreground ring-border' },
}

export function StackChip({ state, className }: { state: StackState; className?: string }) {
  const m = STACK_STATE[state] ?? STACK_STATE.queued
  const Icon = m.icon
  return (
    <span
      data-testid={`stack-chip-${state}`}
      className={cn('inline-flex shrink-0 items-center gap-1 rounded-full px-1.5 py-px text-[11px] font-medium whitespace-nowrap ring-1 ring-inset', m.tone, className)}
    >
      <Icon className="size-3" aria-hidden /> {m.label}
    </span>
  )
}

export interface TreeNode { ticket: SubTicket; children: TreeNode[] }

/** The stack tree: a sub-ticket hangs under the first sibling that blocks it (none = a root), in issue order. */
export function buildStackTree(subs: SubTicket[]): TreeNode[] {
  const known = new Set(subs.map((t) => t.number))
  const parentOf = new Map<number, number>()
  for (const t of subs) {
    const p = t.blocked_by.find((n) => n !== t.number && known.has(n))
    if (p != null) parentOf.set(t.number, p)
  }
  // a node whose parent chain leads back to itself (a blocker cycle) becomes a root, so nothing is unreachable
  const closesLoop = (child: number, parent: number) => {
    const seen = new Set<number>()
    for (let cur: number | undefined = parent; cur != null && !seen.has(cur); cur = parentOf.get(cur)) {
      if (cur === child) return true
      seen.add(cur)
    }
    return false
  }
  const nodes = new Map<number, TreeNode>(subs.map((t) => [t.number, { ticket: t, children: [] }]))
  const roots: TreeNode[] = []
  for (const t of subs) {
    const parent = parentOf.get(t.number)
    const node = nodes.get(t.number)!
    if (parent != null && !closesLoop(t.number, parent)) nodes.get(parent)!.children.push(node)
    else roots.push(node)
  }
  return roots
}

function flatten(nodes: TreeNode[], depth = 0, parent?: number): { ticket: SubTicket; depth: number; parent?: number }[] {
  return nodes.flatMap((n) => [{ ticket: n.ticket, depth, parent }, ...flatten(n.children, depth + 1, n.ticket.number)])
}

function SubRow({ t, depth, parent, onOpen }: { t: SubTicket; depth: number; parent?: number; onOpen: (n: number) => void }) {
  return (
    <button
      type="button"
      data-testid={`sub-ticket-${t.number}`}
      data-depth={depth}
      onClick={() => onOpen(t.number)}
      className="flex min-h-8 w-full items-center gap-2 rounded-md px-1.5 py-1 text-left text-xs outline-none hover:bg-muted/60 focus-visible:ring-2 focus-visible:ring-ring/50"
    >
      <span className="font-mono text-muted-foreground">#{t.number}</span>
      {/* the nesting is only padding or a border: say it to a screen reader */}
      {parent != null && <span className="sr-only">stacked on #{parent}</span>}
      <Hint focusable={false} text={t.title} className="min-w-0 flex-1"><span className="min-w-0 flex-1 truncate">{t.title}</span></Hint>
      <StackChip state={t.stack_state} />
    </button>
  )
}

function TreeList({ nodes, parent, onOpen }: { nodes: TreeNode[]; parent?: number; onOpen: (n: number) => void }) {
  return (
    <ul className="flex flex-col gap-0.5">
      {nodes.map((n) => (
        <li key={n.ticket.number}>
          <SubRow t={n.ticket} depth={0} parent={parent} onOpen={onOpen} />
          {n.children.length > 0 && (
            <div className="ml-3 border-l border-border pl-2"><TreeList nodes={n.children} parent={n.ticket.number} onOpen={onOpen} /></div>
          )}
        </li>
      ))}
    </ul>
  )
}

/** The sub-tickets in stack order, each under the one it stacks on. Below `md` a flat list with indents. */
export function StackTree({ subTickets, onOpen }: { subTickets: SubTicket[]; onOpen: (n: number) => void }) {
  const mobile = useIsMobile()
  const roots = buildStackTree(subTickets)
  if (subTickets.length === 0) return null
  return mobile ? (
    <ul data-testid="stack-tree" data-layout="list" aria-label="Sub-tickets in stack order" className="flex flex-col gap-0.5">
      {flatten(roots).map(({ ticket, depth, parent }) => (
        <li key={ticket.number} style={{ paddingLeft: Math.min(depth, 4) * 12 }}>
          <SubRow t={ticket} depth={depth} parent={parent} onOpen={onOpen} />
        </li>
      ))}
    </ul>
  ) : (
    <div data-testid="stack-tree" data-layout="tree" aria-label="Sub-tickets in stack order"><TreeList nodes={roots} onOpen={onOpen} /></div>
  )
}

/** "2/3 merged" with a thin bar. */
export function StackProgress({ subTickets }: { subTickets: SubTicket[] }) {
  const total = subTickets.length
  // run as one: a sub-ticket merged into the integration branch counts, and the count reads "in branch" until the final PR merges
  const inBranch = subTickets.some((t) => t.stack_state === 'in_branch')
  const merged = subTickets.filter((t) => t.stack_state === 'merged' || t.stack_state === 'in_branch').length
  const word = inBranch ? 'in branch' : 'merged'
  if (total === 0) return null
  return (
    <div data-testid="stack-progress" className="flex items-center gap-2 text-[11px] text-muted-foreground">
      <div
        role="progressbar"
        aria-label={`Sub-tickets ${word}`}
        aria-valuemin={0}
        aria-valuemax={total}
        aria-valuenow={merged}
        aria-valuetext={`${merged} of ${total} ${word}`}
        className="h-1 min-w-0 flex-1 overflow-hidden rounded-full bg-muted"
      >
        <div className="h-full rounded-full bg-status-ok transition-[width] motion-reduce:transition-none" style={{ width: `${(merged / total) * 100}%` }} />
      </div>
      <span className="tabular-nums">{merged}/{total} {word}</span>
    </div>
  )
}

/** "2 waiting for a slot", with a link to the repo's concurrency setting. */
export function SlotHint({ count }: { count: number }) {
  const repo = useOptionalRepoId()
  const inRouter = useInRouterContext()
  if (count <= 0) return null
  const cls = 'rounded underline underline-offset-2 hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none'
  const to = repo ? `${repoPath(repo, '/settings')}#row-max-concurrent` : null
  return (
    <p data-testid="slot-hint" className="flex flex-wrap items-center gap-x-1.5 text-[11px] text-muted-foreground">
      <CircleDashedIcon className="size-3" aria-hidden />
      <span>{count} waiting for a slot</span>
      {to && (inRouter
        ? <Link to={to} data-testid="slot-hint-link" className={cls}>Concurrency setting</Link>
        : <a href={to} data-testid="slot-hint-link" className={cls}>Concurrency setting</a>)}
    </p>
  )
}

/** A stack paused on a failed blocker: the reason and the three actions. Cancel asks first. */
export function PausedPanel({ hold, held }: { hold: StackHold; held: number }) {
  const repo = useOptionalRepoId() ?? ''
  const qc = useQueryClient()
  const mobile = useIsMobile()
  const [confirmCancel, setConfirmCancel] = useState(false)
  const [confirmUnstack, setConfirmUnstack] = useState(false)
  const done = () => {
    void qc.invalidateQueries({ queryKey: ['repo', repo, 'workflow'] })
    void qc.invalidateQueries({ queryKey: qk.runsAll(repo) })
    void qc.invalidateQueries({ queryKey: ['repo', repo, 'issue'] })
  }
  const fail = (title: string) => (e: unknown) => toast.error(title, { description: e instanceof Error ? e.message : undefined })
  const retry = useMutation({
    mutationFn: () => api.stackRetryBlocker(repo, held), onSuccess: () => { toast.success(`Retrying #${hold.blocker}`); done() }, onError: fail('Could not retry the blocker'),
  })
  const unstack = useMutation({
    mutationFn: () => api.stackUnstack(repo, held), onSuccess: () => { toast.success(`#${held} rebased onto main`); setConfirmUnstack(false); done() }, onError: (e: unknown) => { setConfirmUnstack(false); fail('Could not rebase onto main')(e) },
  })
  const cancel = useMutation({
    mutationFn: () => api.stackCancel(repo, held), onSuccess: () => { toast.success('Stack cancelled'); done() }, onError: fail('Could not cancel the stack'),
  })
  const busy = retry.isPending || unstack.isPending || cancel.isPending
  const btn = 'max-md:h-11'
  return (
    <div data-testid="stack-paused" role="group" aria-label="Paused stack" className="flex flex-col gap-2 rounded-md bg-status-fail/8 p-2 text-xs ring-1 ring-status-fail/25 ring-inset">
      <p className="flex items-start gap-1.5 text-status-fail-text">
        <BanIcon className="mt-px size-3.5 shrink-0" aria-hidden />
        <span className="min-w-0 break-words" data-testid="stack-paused-reason">Stack paused: {hold.reason}</span>
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" size="sm" variant="outline" className={btn} disabled={busy} data-testid="stack-retry-blocker" onClick={() => retry.mutate()}>
          <RotateCcwIcon /> Retry blocker
        </Button>
        {mobile ? (
          <DropdownMenu>
            <DropdownMenuTrigger render={<Button type="button" size="sm" variant="outline" className={btn} disabled={busy} aria-label="More stack actions" data-testid="stack-more" />}>
              {busy ? <Loader2Icon className="animate-spin" aria-hidden /> : <MoreHorizontalIcon />}
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuItem data-testid="stack-unstack" onClick={() => setConfirmUnstack(true)}><ArrowUpFromLineIcon /> Rebase onto main</DropdownMenuItem>
              <DropdownMenuItem data-testid="stack-cancel" variant="destructive" onClick={() => setConfirmCancel(true)}><XIcon /> Cancel stack…</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        ) : (
          <>
            <Button type="button" size="sm" variant="outline" disabled={busy} data-testid="stack-unstack" onClick={() => setConfirmUnstack(true)}>
              <ArrowUpFromLineIcon /> Rebase onto main
            </Button>
            <Button type="button" size="sm" variant="outline" disabled={busy} data-testid="stack-cancel" className="text-destructive" onClick={() => setConfirmCancel(true)}>
              <XIcon /> Cancel stack
            </Button>
          </>
        )}
      </div>
      <ConfirmSheet
        open={confirmUnstack}
        title={`Rebase #${held} onto main?`}
        description="It changes the base branch of this run: it stops waiting for the blocked run and builds on main."
        confirmLabel="Rebase onto main"
        pendingLabel="Rebasing…"
        pending={unstack.isPending}
        testId="stack-unstack-dialog"
        confirmTestId="stack-unstack-confirm"
        onCancel={() => setConfirmUnstack(false)}
        onConfirm={() => unstack.mutate()}
      />
      <AlertDialog open={confirmCancel} onOpenChange={setConfirmCancel}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Cancel the stack?</AlertDialogTitle>
            <AlertDialogDescription>Every run stacked on #{hold.blocker} is cancelled. You can retry them afterwards.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Keep the stack</AlertDialogCancel>
            <AlertDialogAction variant="destructive" data-testid="stack-cancel-confirm" onClick={() => cancel.mutate()}>Cancel stack</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}

/** A lane that waits for another lane because both change a file (#1584): one line, no button. It goes on by itself when that lane merged. */
export function LaneHold({ hold, ticket }: { hold: StackHold; ticket: number }) {
  return (
    <p data-testid={`lane-hold-${ticket}`} className="mx-3 mb-3 flex items-start gap-1.5 rounded-md bg-status-warn/10 p-2 text-xs text-status-warn-text ring-1 ring-status-warn/25 ring-inset">
      <PauseCircleIcon className="mt-px size-3.5 shrink-0" aria-hidden />
      <span className="min-w-0 break-words" data-testid="lane-hold-text">{hold.reason}</span>
    </p>
  )
}

/** A run the umbrella inspector paused (#829): the reason and Resume. */
export function InspectorHold({ hold, ticket }: { hold: StackHold; ticket: number }) {
  const repo = useOptionalRepoId() ?? ''
  const qc = useQueryClient()
  const resume = useMutation({
    mutationFn: () => api.holdResume(repo, ticket),
    onSuccess: () => {
      toast.success(`#${ticket} resumed`)
      void qc.invalidateQueries({ queryKey: ['repo', repo, 'workflow'] })
      void qc.invalidateQueries({ queryKey: qk.runsAll(repo) })
      void qc.invalidateQueries({ queryKey: ['repo', repo, 'issue'] })
    },
    onError: (e: unknown) => toast.error('Could not resume the run', { description: e instanceof Error ? e.message : undefined }),
  })
  return (
    <div data-testid={`inspector-hold-${ticket}`} role="group" aria-label="Paused by the umbrella inspector" className="mx-3 mb-3 flex flex-col gap-2 rounded-md bg-status-warn/10 p-2 text-xs ring-1 ring-status-warn/25 ring-inset">
      <p className="flex items-start gap-1.5 text-status-warn-text">
        <PauseCircleIcon className="mt-px size-3.5 shrink-0" aria-hidden />
        <span className="min-w-0 break-words" data-testid="inspector-hold-text">Paused by the umbrella inspector: {hold.reason}</span>
      </p>
      <div>
        <Button type="button" size="sm" variant="outline" className="max-md:h-11" disabled={resume.isPending} data-testid="inspector-hold-resume" onClick={() => resume.mutate()}>
          {resume.isPending ? <Loader2Icon className="animate-spin" aria-hidden /> : <RotateCcwIcon aria-hidden />} Resume
        </Button>
      </div>
    </div>
  )
}

/** "Inspector suggests pause" / "Inspector suggests re-plan" on a sub-ticket's card; it links to the umbrella run, where the owner decides. */
export function InspectorSuggestionBadge({ cardNumber, suggestion }: { cardNumber: number; suggestion: CardSuggestion }) {
  const inRouter = useInRouterContext()
  const text = suggestion.kind === 'pause' ? 'Inspector suggests pause' : suggestion.kind === 'replan' ? 'Inspector suggests re-plan' : 'Inspector suggests running as one'
  const cls = 'inline-flex items-center gap-1 rounded-full bg-status-warn/12 px-1.5 py-px text-xs font-medium text-status-warn-text ring-1 ring-status-warn/25 ring-inset hover:bg-status-warn/20 focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none max-md:min-h-8'
  const label = `${text}: open umbrella #${suggestion.umbrella}`
  return (
    <div data-testid={`inspector-suggestion-${cardNumber}`} className="flex px-3 pb-3 text-xs">
      {inRouter && suggestion.link ? (
        <Link to={suggestion.link} aria-label={label} className={cls}><PauseCircleIcon className="size-3" aria-hidden /> {text}</Link>
      ) : (
        <span className={cls}><PauseCircleIcon className="size-3" aria-hidden /> {text}</span>
      )}
    </div>
  )
}

/** Everything the umbrella card and its preview show about the stack: tree, progress, slot hint, paused panel. */
export function StackSection({
  subTickets, hold, waitingForSlot = 0, onOpen, className,
}: { subTickets: SubTicket[]; hold?: StackHold | null; waitingForSlot?: number; onOpen: (n: number) => void; className?: string }): ReactNode {
  if (subTickets.length === 0) return null
  // (the inspector's pause has its own strip, and a lane that waits for another lane has nothing to retry, unstack or cancel)
  const held = subTickets.find((t) => t.stack_hold && t.stack_hold.kind !== 'inspector' && t.stack_hold.kind !== 'lane')
  const reason = hold ?? held?.stack_hold ?? null
  return (
    <div data-testid="stack-section" className={cn('flex flex-col gap-2', className)}>
      <StackProgress subTickets={subTickets} />
      <StackTree subTickets={subTickets} onOpen={onOpen} />
      <SlotHint count={waitingForSlot} />
      {reason && held && <PausedPanel hold={reason} held={held.number} />}
    </div>
  )
}

/** "on #N" on a stacked run's card; it replaces "Blocked by" while the run is stacked. */
export function StackBadge({ cardNumber, on, url, label = 'on' }: { cardNumber: number; on: number; url?: string | null; label?: string }) {
  const cls = 'inline-flex items-center gap-1 rounded-full bg-brand/10 px-1.5 py-px text-xs font-medium text-brand ring-1 ring-brand/20 ring-inset hover:bg-brand/15 focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none'
  const content = <><ArrowUpFromLineIcon className="size-3" aria-hidden /> {label} #{on}</>
  return (
    <div data-testid={`stack-on-${cardNumber}`} className="flex px-3 pb-3 text-xs">
      {url ? (
        <Hint text={label === 'on' ? `Stacked on #${on}: its branch is the base of this run` : `Part of umbrella #${on}`} focusable={false}><a href={url} target="_blank" rel="noreferrer noopener" aria-label={label === 'on' ? `Stacked on #${on}` : `Umbrella #${on}`} className={cls}>
          {content}
        </a></Hint>
      ) : (
        <Hint text={label === 'on' ? `Stacked on #${on}` : `Part of umbrella #${on}`}><span className={cls}>{content}</span></Hint>
      )}
    </div>
  )
}

export const PHASE_TEXT: Record<string, string> = {
  subs: 'sub-tickets merging into the branch', pr: 'opening the final PR', checks: 'final checks', fixing: 'fixing the final checks', your_turn: 'ready for you',
  merging: 'final PR in the merge line', stuck: 'final checks need you', closing: 'closing the sub-tickets', done: 'merged',
}

/** "Run as one" on an umbrella card and on its sub-ticket cards (#830): the branch and, on the umbrella, the phase of the final stage. */
export function UmbrellaModeBadge({
  cardNumber, branch, phase, link,
}: { cardNumber: number; branch?: string | null; phase?: string | null; link?: string | null }) {
  const inRouter = useInRouterContext()
  const detail = phase ? PHASE_TEXT[phase] ?? phase : null
  const cls = 'inline-flex max-w-full min-w-0 items-center gap-1 rounded-2xl bg-brand/10 px-1.5 py-px font-medium text-brand ring-1 ring-brand/20 ring-inset'
  const text = `Run as one${branch ? ` on ${branch}` : ''}${detail ? `: ${detail}` : ''}`
  const body = (<><ArrowUpFromLineIcon className="size-3 shrink-0" aria-hidden /> <span className="min-w-0 break-words whitespace-normal" title={text}>{text}</span></>)
  return (
    <div data-testid={`umbrella-mode-${cardNumber}`} className="flex px-3 pb-3 text-xs">
      {phase === 'stuck' && link && inRouter ? (
        <Link to={link} aria-label={`${text}: open the umbrella run`} className={`${cls} underline-offset-2 hover:underline max-md:min-h-8`}>{body}</Link>
      ) : (
        <span className={cls}>{body}</span>
      )}
    </div>
  )
}

const FINAL_PR_TEXT: Record<FinalPr['state'], string> = {
  waiting_ci: 'merges when green', ci_failed: 'CI failed, fixing', needs_review: 'needs your mark', merging: 'merging',
  merged: 'merged', stuck: 'final checks need you', closed: 'closed without merging',
}

/** Run as one: the final PR of an integrated umbrella as a row: "Final PR #964 · CI 6/10 · merges when green". */
export function FinalPrRow({ pr, repo, number, yourTurn = false }: { pr: FinalPr; repo?: string | null; number: number; yourTurn?: boolean }) {
  const qc = useQueryClient()
  const retry = useMutation({
    mutationFn: () => api.retryIntegration(repo as string, number),
    onSuccess: (r) => { toast.success(r.message || 'Checking again'); void qc.invalidateQueries({ queryKey: ['repo', repo] }) },
    onError: (e) => toast.error('Could not check again', { description: e instanceof Error ? e.message : String(e) }),
  })
  const ci = pr.ci_total ? ` · CI ${pr.ci_done ?? 0}/${pr.ci_total}` : ''
  const label = <>Final PR #{pr.number}</>
  return (
    <div data-testid={`final-pr-${number}`} data-state={pr.state} className="flex flex-wrap items-center gap-x-2 gap-y-1 px-3 pb-3 text-xs">
      <span className="min-w-0 break-words">
        {pr.url ? (
          <a href={pr.url} target="_blank" rel="noreferrer noopener" aria-label={`Final PR #${pr.number} on GitHub`}
            className="inline-flex items-center font-medium text-brand underline-offset-2 hover:underline max-md:min-h-11">{label}</a>
        ) : <span className="font-medium">{label}</span>}
        {ci}{' · '}{yourTurn && pr.state === 'needs_review' ? 'waits for your decision' : FINAL_PR_TEXT[pr.state]}
      </span>
      {(pr.state === 'stuck' || pr.state === 'closed') && repo && (
        <Button size="sm" variant="outline" className="max-md:h-11" disabled={retry.isPending} onClick={() => retry.mutate()}
          data-testid={`final-pr-retry-${number}`}>
          <RefreshCwIcon aria-hidden /> Check again
        </Button>
      )}
    </div>
  )
}
