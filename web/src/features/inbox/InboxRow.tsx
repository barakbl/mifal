import { BookOpenIcon, ChartNoAxesGanttIcon, CheckIcon, CircleAlertIcon, CircleHelpIcon, CompassIcon, FlaskConicalIcon, GitPullRequestArrowIcon, GlobeIcon, HourglassIcon, ShieldCheckIcon, LoaderCircleIcon, MessageSquareIcon, OctagonXIcon, PackageIcon, PauseIcon, SettingsIcon, WrenchIcon, type LucideIcon } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Hint } from '@/components/hint'
import { Input } from '@/components/ui/input'
import { useAutoFocus } from '@/hooks/use-mobile'
import { api, qk } from '@/lib/api/client'
import type { AttentionAction, AttentionItem, AttentionKind, PlannerQuestion } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { isShaped, QuestionCard } from '@/features/review/QuestionText'
import { StepTimeButtons } from '@/features/review/StepTimePanel'
import { ReviewCard, type SendBackBody } from '@/features/review/card/ReviewCard'
import { ChallengerRow } from './ChallengerRow'
import { LabRow } from './LabRow'
import { ManagerChat } from './ManagerChat'
import { KIND_LABEL, waitingLabel } from './lib'
import { isOneClick, type ManagerOp, type RowState } from './useAttentionAction'

/** Icon and status text colour per kind (the `-text` tokens keep 4.5:1 in light and dark). */
const KIND_LOOK: Record<AttentionKind, { icon: LucideIcon; cls: string }> = {
  question: { icon: CircleHelpIcon, cls: 'text-brand' },
  environment: { icon: WrenchIcon, cls: 'text-status-warn-text' },
  merge_failed: { icon: CircleAlertIcon, cls: 'text-status-fail-text' },
  run_failed: { icon: CircleAlertIcon, cls: 'text-status-fail-text' },
  needs_review: { icon: GitPullRequestArrowIcon, cls: 'text-brand' },
  brain: { icon: BookOpenIcon, cls: 'text-brand' },
  prod: { icon: PackageIcon, cls: 'text-status-fail-text' },
  setup: { icon: SettingsIcon, cls: 'text-status-warn-text' },
  base_red: { icon: CircleAlertIcon, cls: 'text-status-fail-text' },
  usage_limit: { icon: PauseIcon, cls: 'text-status-warn-text' },
  manager: { icon: CompassIcon, cls: 'text-brand' },
  brain_recurring: { icon: BookOpenIcon, cls: 'text-status-warn-text' },
  stub: { icon: CircleAlertIcon, cls: 'text-status-warn-text' },
  web_access: { icon: GlobeIcon, cls: 'text-status-warn-text' },
  more_time: { icon: HourglassIcon, cls: 'text-status-warn-text' },
  umbrella_stuck: { icon: CircleAlertIcon, cls: 'text-status-fail-text' },
  umbrella_turn: { icon: CircleAlertIcon, cls: 'text-brand' },
  design_check: { icon: CircleAlertIcon, cls: 'text-status-warn-text' },
  author_ok: { icon: CircleAlertIcon, cls: 'text-status-warn-text' },
  challenge: { icon: CircleHelpIcon, cls: 'text-brand' },
  challenger_action: { icon: CircleHelpIcon, cls: 'text-brand' },
  tip_compare: { icon: ChartNoAxesGanttIcon, cls: 'text-brand' },
  lab: { icon: FlaskConicalIcon, cls: 'text-brand' },
  net_result: { icon: ShieldCheckIcon, cls: 'text-brand' },
  agents_killed: { icon: OctagonXIcon, cls: 'text-status-warn-text' },
}

const ACTION_LABEL: Record<AttentionAction, string> = {
  answer: 'Answer',
  fix_environment: 'Fix environment',
  retry_merge: 'Retry merge',
  retry_run: 'Retry run',
  mark_reviewed: 'Mark reviewed',
  approve_brain: 'Review changes',
  fix_deploy: 'Open run',
  fix_setup: 'Open settings',
  rerun_base: 'Open board',
  check_machine: 'Check the machine',
  wait: 'Open board',
  open_board: 'Open board',
  manager_apply: 'Apply',
  stub_orphaned: 'Decide',
  allow_host: 'Answer',
  review_challenge: 'Review',
  undo_challenger_action: 'Open',
  more_time: 'Give more time',
  review_experiment: 'Review and sign',
  read_verdict: 'Read the verdict',
  verify_repo: 'Verify repo',
}

export function actionLabel(item: AttentionItem): string {
  if (item.kind === 'tip_compare') return 'Look at the result'
  if (item.action === 'fix_deploy' && /\/settings(\/|\?|#|$)/.test(item.link)) return 'Open settings'
  return ACTION_LABEL[item.action]
}

/** Longest draft carried in the URL (the review page starts from the same recommended text; a longer one is cut). */
const MAX_DRAFT = 1500

/** The review page of an item, with the draft the form starts from. */
function withDraft(link: string, draft: string): string {
  const text = draft.length > MAX_DRAFT ? draft.slice(0, MAX_DRAFT) : draft
  return `${link}${link.includes('?') ? '&' : '?'}draft=${encodeURIComponent(text)}`
}

/** The question on the run page: the Answer link opens the answer form there. */
function withAnchor(link: string): string {
  return link.includes('#') ? link : `${link}#answer`
}

/** What a button says to a screen reader: its label and the ticket it acts on, so rows with equal buttons differ. */
function nameFor(item: AttentionItem, label: string): string {
  return item.issue_number != null ? `${label} for #${item.issue_number}` : `${label}: ${item.title}`
}

/** A one-click action's hint: what it will do. */
const ACTION_HINT: Partial<Record<AttentionAction, string>> = {
  retry_run: 'Resume from the failed step',
  retry_merge: 'Run the merge again',
  verify_repo: 'Look at the repo again and try the tests of its new parts',
}

/** "10:30" out of "mifal paused until 10:30: Claude usage limit". */
function limitUntil(summary: string): string | null {
  return /until (\d{1,2}:\d{2})/.exec(summary)?.[1] ?? null
}

/** The manager's suggestions as buttons: the recommended one stands out, its `why` is under each button, and Dismiss
 * ignores the problem for this cause. */
function ManagerOptions({ item, pending, op, open, btn, onRun, onDiscuss, onSend }: { item: AttentionItem; pending: boolean; op?: ManagerOp; open: boolean; btn: string; onRun: Props['onRun']; onDiscuss: () => void; onSend: (body: SendBackBody) => Promise<void> }) {
  // an answer to a question: "Write my own" opens the review form with the recommended text in it
  const answers = (item.options ?? []).filter((o) => o.action === 'answer' && o.draft)
  const writeOwn = (answers.find((o) => o.recommended) ?? answers[0])?.draft ?? null
  // only the clicked option shows it is running; the others are just disabled
  const mine = (index: number) => pending && !!op && 'option' in op && op.option === index
  // the board manager's items show the review card (#1067); the brain's "fix the source" offer keeps plain rows
  const card = item.kind === 'manager' && (item.options ?? []).length > 0
  const rest = (
    <>
      {writeOwn && (
        <Button variant="outline" className={cn(btn, 'sm:self-start')} nativeButton={false} render={<Link to={withDraft(item.link, writeOwn)} data-testid="manager-write-own" aria-label={nameFor(item, 'Write my own')} />}>
          Write my own
        </Button>
      )}
      <Button type="button" variant="ghost" data-testid="manager-dismiss" className={cn(btn, 'sm:self-start')} disabled={pending} aria-label={nameFor(item, 'Dismiss')} aria-busy={(pending && !!op && 'dismiss' in op) || undefined} onClick={() => onRun(item, { dismiss: true })}>
        {pending && !!op && 'dismiss' in op && <LoaderCircleIcon aria-hidden className="animate-spin" />}
        Dismiss
      </Button>
      {!(item.options ?? []).length && item.link && (
        <Button variant="outline" className={cn(btn, 'sm:self-start')} nativeButton={false} render={<Link to={item.link} data-testid="manager-open-log" aria-label={nameFor(item, 'Open log')} />}>
          Open log
        </Button>
      )}
      <Button type="button" variant="outline" data-testid="manager-discuss" className={cn(btn, 'sm:self-start')} onClick={onDiscuss} aria-label={nameFor(item, 'Discuss')} aria-expanded={open}>
        <MessageSquareIcon aria-hidden /> Discuss
      </Button>
    </>
  )
  if (card) {
    return (
      <ReviewCard item={item} pending={pending} pendingOption={op && 'option' in op ? op.option : null} onOption={(index) => onRun(item, { option: index })} onSend={onSend} summaryTestId="inbox-summary">
        {rest}
      </ReviewCard>
    )
  }
  return (
    <div data-testid="manager-options" className="flex flex-col gap-2">
      {(item.options ?? []).map((o) => (
        <div key={o.index} className="flex flex-col gap-1">
        <div className="flex flex-col gap-1 sm:flex-row sm:items-center sm:gap-3">
          <Button
            type="button" variant={o.recommended ? 'default' : 'outline'} data-testid="manager-option" data-recommended={o.recommended ? 'true' : undefined}
            className={cn(btn, 'sm:shrink-0')} disabled={pending} aria-label={nameFor(item, o.label)} aria-busy={mine(o.index) || undefined} onClick={() => onRun(item, { option: o.index })}
          >
            {mine(o.index) && <LoaderCircleIcon aria-hidden className="animate-spin" />}
            {o.label}
          </Button>
          {o.unable && <span data-testid="manager-unable" className="w-fit shrink-0 rounded border border-status-fail/40 px-1.5 py-0.5 text-xs font-medium text-status-fail-text">Unable</span>}
          {o.why && <span data-testid="manager-why" className="text-xs text-muted-foreground">{o.recommended && <span className="font-medium text-brand">Recommended. </span>}{o.why}</span>}
        </div>
        {o.recommended && item.forecast && <span data-testid="manager-forecast" className="text-xs text-muted-foreground">{item.forecast}</span>}
        </div>
      ))}
      {rest}
    </div>
  )
}

/** An orphaned stub (#651): turn it into a ticket, re-point it at another ticket, or drop it with a note. */
function StubOptions({ item, pending, btn, onRun, errorId }: { item: AttentionItem; pending: boolean; btn: string; onRun: Props['onRun']; errorId: string | null }) {
  const formId = useId()
  const autoFocusOk = useAutoFocus()
  const [mode, setMode] = useState<'repoint' | 'drop' | null>(null)
  const [ticket, setTicket] = useState('')
  const [note, setNote] = useState('')
  const number = Number(ticket)
  const field = 'min-w-0 sm:w-48'
  return (
    <div data-testid="stub-options" className="flex flex-col gap-2">
      <div className="flex flex-col gap-2 sm:flex-row">
        <Button type="button" data-testid="stub-ticket" className={btn} disabled={pending} onClick={() => onRun(item, { stub: 'ticket' })}>
          {pending && <LoaderCircleIcon aria-hidden className="animate-spin" />}Turn into a ticket
        </Button>
        <Button type="button" variant="outline" data-testid="stub-repoint" className={btn} disabled={pending} aria-expanded={mode === 'repoint'} aria-controls={mode === 'repoint' ? formId : undefined} onClick={() => setMode(mode === 'repoint' ? null : 'repoint')}>
          Re-point
        </Button>
        <Button type="button" variant="outline" data-testid="stub-drop" className={btn} disabled={pending} aria-expanded={mode === 'drop'} aria-controls={mode === 'drop' ? formId : undefined} onClick={() => setMode(mode === 'drop' ? null : 'drop')}>
          Drop
        </Button>
      </div>
      {mode === 'repoint' && (
        <form id={formId} className="flex flex-col gap-2 sm:flex-row" onSubmit={(e) => { e.preventDefault(); if (Number.isInteger(number) && number > 0) onRun(item, { stub: 'repoint', ticket: number }) }}>
          <Input data-testid="stub-ticket-input" autoFocus={autoFocusOk} aria-invalid={errorId ? true : undefined} aria-describedby={errorId ?? undefined} aria-label="Ticket to wait on" inputMode="numeric" placeholder="Ticket number" className={field} disabled={pending} value={ticket} onChange={(e) => setTicket(e.target.value.replace(/\D/g, ''))} />
          <Button type="submit" data-testid="stub-repoint-confirm" className={btn} disabled={pending || !(Number.isInteger(number) && number > 0)}>Wait on this ticket</Button>
        </form>
      )}
      {mode === 'drop' && (
        <form id={formId} className="flex flex-col gap-2 sm:flex-row" onSubmit={(e) => { e.preventDefault(); onRun(item, { stub: 'drop', note }) }}>
          <Input data-testid="stub-note-input" autoFocus={autoFocusOk} aria-label="Why the stand-in is fine" placeholder="Note (why it is fine as it is)" className={cn(field, 'sm:w-auto sm:flex-1')} disabled={pending} value={note} onChange={(e) => setNote(e.target.value)} />
          <Button type="submit" data-testid="stub-drop-confirm" className={btn} disabled={pending}>Drop the stub</Button>
        </form>
      )}
    </div>
  )
}

/** "Always do this automatically for <kind>?": shown once the owner picked the same action three times. One click sets
 * the action's level to auto for this repo; the manager never does it by itself. */
function Promotion({ item, btn }: { item: AttentionItem; btn: string }) {
  const qc = useQueryClient()
  const promote = useMutation({
    mutationFn: () => api.promoteManagerAction(item.repo, item.problem_key ?? ''),
    onSuccess: (res) => {
      toast.success(res.message || 'Done')
      void qc.invalidateQueries({ queryKey: qk.attention })
    },
    onError: (e) => toast.error(e instanceof Error && e.message ? e.message : 'The server refused.'),
  })
  const offer = item.promotion
  if (!offer || !item.problem_key) return null
  return (
    <div data-testid="manager-promotion" className="flex flex-col gap-1.5 rounded-lg border border-dashed bg-muted/40 p-2.5 text-sm sm:flex-row sm:items-center sm:gap-3">
      <p className="min-w-0 flex-1">
        <span className="font-medium">{offer.text}</span>{' '}
        <span className="text-xs text-muted-foreground">You picked &ldquo;{offer.label}&rdquo; {offer.count} times. You can change it in the <Link to={`${repoPath(item.repo, '/settings')}#manager`} data-testid="manager-settings-link" className="underline underline-offset-2">settings</Link>.</span>
      </p>
      <Button type="button" size="sm" variant="outline" data-testid="manager-promote" className={cn(btn, 'sm:shrink-0')} disabled={promote.isPending} onClick={() => promote.mutate()}>
        {promote.isPending && <LoaderCircleIcon aria-hidden className="animate-spin" />}
        Make &ldquo;{offer.label}&rdquo; automatic
      </Button>
    </div>
  )
}

/** The effort comparison reminder (#1309): open the section, or dismiss it for good. */
function TipCompareActions({ item, btn }: { item: AttentionItem; btn: string }) {
  const qc = useQueryClient()
  const dismiss = useMutation({
    mutationFn: () => api.dismissTipCompare(item.repo),
    onSuccess: () => {
      toast.success('Dismissed', { description: 'The reminder does not come back.' })
      void qc.invalidateQueries({ queryKey: qk.attention })
    },
    onError: (e) => toast.error('Could not dismiss it', { description: e instanceof Error ? e.message : undefined }),
  })
  return (
    <div className="flex flex-col gap-1.5 sm:flex-row sm:items-center">
      <Button variant="outline" className={btn} nativeButton={false} render={<Link to={item.link} data-testid="inbox-action" aria-label={nameFor(item, 'Look at the result')} />}>
        Look at the result
      </Button>
      <Button type="button" variant="ghost" data-testid="tip-compare-dismiss" className={btn} disabled={dismiss.isPending} aria-busy={dismiss.isPending || undefined} aria-label={nameFor(item, 'Dismiss')} onClick={() => dismiss.mutate()}>
        {dismiss.isPending && <LoaderCircleIcon aria-hidden className="animate-spin" />}
        Dismiss
      </Button>
    </div>
  )
}

/** #1405: the three answers of a step that needs time, on the row itself, and a link to the run page for the facts. */
function TimeOptions({ item, btn }: { item: AttentionItem; btn: string }) {
  const qc = useQueryClient()
  if (item.issue_number == null) return null
  return (
    <div data-testid="time-options" className="flex flex-col gap-2">
      <StepTimeButtons repo={item.repo} number={item.issue_number} invalidate={() => void qc.invalidateQueries({ queryKey: qk.attention })} />
      <Button variant="ghost" className={cn(btn, 'sm:self-start')} nativeButton={false} render={<Link to={item.link} data-testid="inbox-action" aria-label={nameFor(item, 'Open the run')} />}>
        Open the run
      </Button>
    </div>
  )
}

interface Props {
  item: AttentionItem
  now: number
  state?: RowState
  onRun: (item: AttentionItem, op?: ManagerOp) => void
  /** an action applied from the Discuss chat: shows the result on the row (like an option click) */
  onApplied?: (item: AttentionItem, message: string) => void
  /** the Discuss chat is open; kept above the row, by problem key */
  discussing?: boolean
  onDiscuss?: (open: boolean) => void
}

function PlainRow({ item, now, state, onRun, onApplied, discussing: openProp, onDiscuss }: Props) {
  const look = KIND_LOOK[item.kind]
  const Icon = look.icon
  const waited = waitingLabel(item.since, now)
  const label = actionLabel(item)
  const pending = state?.status === 'pending'
  const pendingOp = state?.status === 'pending' ? state.op : undefined
  const btn = 'w-full sm:w-auto'
  const suggests = item.kind === 'manager' || item.kind === 'brain_recurring'
  const stub = item.kind === 'stub'
  const info = item.kind === 'usage_limit'
  const [localOpen, setLocalOpen] = useState(false)
  const discussing = onDiscuss ? !!openProp : localOpen
  const setDiscussing = (open: boolean) => (onDiscuss ? onDiscuss(open) : setLocalOpen(open))
  const errorId = useId()
  const rowRef = useRef<HTMLLIElement>(null)
  const done = state?.status === 'done'
  // the button that was clicked is gone once the result shows: keep the keyboard focus on the row
  useEffect(() => {
    const el = rowRef.current
    const active = document.activeElement
    if (done && el && (!active || active === document.body || el.contains(active))) el.focus()
  }, [done])
  // the manager's item shows its analysis inside the review card, as its first part
  const cardSummary = item.kind === 'manager' && (item.options ?? []).length > 0
  const qc = useQueryClient()
  const sendBack = async (body: SendBackBody) => {
    if (item.issue_number == null) throw new Error('This item has no ticket.')
    try {
      await api.answerReview(item.repo, item.issue_number, body)
    } catch (e) {
      toast.error(`#${item.issue_number}: could not send it back`, { description: e instanceof Error ? e.message : undefined })
      throw e
    }
    void qc.invalidateQueries({ queryKey: qk.attention })
    onApplied?.(item, `Sent #${item.issue_number} back to the Coder with ${body.model}, ${body.effort}.`)
  }
  const until = info ? limitUntil(item.summary) : null
  const asked = (item.questions ?? []).filter((q) => isShaped(q)) // #1474: a question with the new shape is read here, answered on the run page
  return (
    <li ref={rowRef} tabIndex={-1} data-testid="inbox-row" data-kind={item.kind} data-id={item.id} className={cn('flex flex-col gap-3 rounded-xl border bg-card p-3 shadow-[var(--shadow-card)] outline-none focus-visible:ring-3 focus-visible:ring-ring/50 sm:p-4', !suggests && !stub && asked.length === 0 && 'sm:flex-row sm:items-center')}>
      <div className="flex min-w-0 flex-1 items-start gap-3">
        <Icon aria-hidden className={cn('mt-0.5 size-4 shrink-0', look.cls)} />
        <div className="min-w-0 flex-1">
          <p className="flex min-w-0 items-baseline gap-2 text-sm font-medium">
            {item.issue_number != null && <span data-testid="inbox-number" className="shrink-0 font-mono text-xs text-muted-foreground">#{item.issue_number}</span>}
            <span data-testid="inbox-title" className="min-w-0 break-words">{item.title}</span>
          </p>
          {!cardSummary && <p data-testid="inbox-summary" className="mt-0.5 text-sm text-muted-foreground">{item.summary}</p>}
          <p className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
            <span data-testid="inbox-repo" className="inline-flex h-[18px] max-w-full items-center rounded-full bg-muted px-1.5 text-xs font-medium text-foreground/80"><span title={item.repo_name} className="truncate">{item.repo_name}</span></span>
            <span data-testid="inbox-kind" className={cn('font-medium', look.cls)}>{KIND_LABEL[item.kind]}</span>
            {waited && (
              <span data-testid="inbox-waiting" className="inline-flex items-center gap-1 tabular-nums text-muted-foreground">
                <HourglassIcon aria-hidden className="size-3" />{waited}
              </span>
            )}
          </p>
        </div>
      </div>
      {asked.length > 0 && !done && <AskedQuestions questions={asked} />}
      <div className={cn('flex flex-col gap-1.5', suggests || stub || asked.length > 0 ? 'sm:pl-7' : 'shrink-0 sm:items-end')}>
        {/* always mounted, so a screen reader announces the text when it appears */}
        <div role="status" aria-live="polite" className="empty:hidden">
          {state?.status === 'done' && (
            <p data-testid="inbox-result" className="inline-flex items-center gap-1.5 text-sm font-medium text-status-ok-text">
              <CheckIcon aria-hidden className="size-4" />{state.message}
            </p>
          )}
        </div>
        {done ? null : suggests ? (
          <>
            {item.promotion && <Promotion item={item} btn={btn} />}
            <ManagerOptions item={item} pending={pending} op={pendingOp} open={discussing} btn={btn} onRun={onRun} onDiscuss={() => setDiscussing(!discussing)} onSend={sendBack} />
          </>
        ) : stub ? (
          <StubOptions item={item} pending={pending} btn={btn} onRun={onRun} errorId={state?.status === 'error' ? errorId : null} />
        ) : info ? (
          <p data-testid="inbox-info" className="inline-flex items-center gap-1.5 text-sm text-muted-foreground">
            <HourglassIcon aria-hidden className="size-4" />{until ? `Waiting until ${until}` : 'Waiting for the limit to reset'}
          </p>
        ) : item.kind === 'more_time' && item.issue_number != null ? (
          <TimeOptions item={item} btn={btn} />
        ) : item.kind === 'tip_compare' ? (
          <TipCompareActions item={item} btn={btn} />
        ) : isOneClick(item) ? (
          <Hint text={ACTION_HINT[item.action]} focusable={false}>
            <Button type="button" variant="outline" data-testid="inbox-action" className={btn} disabled={pending} aria-busy={pending || undefined} aria-label={nameFor(item, label)} onClick={() => onRun(item)}>
              {pending && <LoaderCircleIcon aria-hidden className="animate-spin" />}
              {label}
            </Button>
          </Hint>
        ) : (
          <Button variant="outline" className={btn} nativeButton={false} render={<Link to={item.action === 'answer' ? withAnchor(item.link) : item.link} data-testid="inbox-action" aria-label={nameFor(item, label)} />}>
            {label}
          </Button>
        )}
        {state?.status === 'error' && (
          <p id={errorId} data-testid="inbox-error" role="alert" className="text-sm text-status-fail-text sm:max-w-xs sm:text-right">{state.message}</p>
        )}
      </div>
      {suggests && discussing && item.problem_key && (
        <div className="sm:pl-7"><ManagerChat repo={item.repo} problemKey={item.problem_key} onApplied={(m) => onApplied?.(item, m)} onClose={() => setDiscussing(false)} /></div>
      )}
    </li>
  )
}

/** #1474: the first question in full, read-only, at full width; the others are behind "Show N more questions". */
function AskedQuestions({ questions }: { questions: PlannerQuestion[] }) {
  const [more, setMore] = useState(false)
  const rest = questions.slice(1)
  const moreId = useId()
  return (
    <div className="space-y-3 sm:pl-7" data-testid="inbox-questions">
      <QuestionCard item={questions[0]} testId="inbox-question-0" className="rounded-lg border bg-background/60 p-3" />
      {rest.length > 0 && !more && (
        <Button type="button" variant="outline" className="w-full min-h-11 sm:w-auto" data-testid="inbox-questions-more" aria-expanded={false} aria-controls={moreId} onClick={() => setMore(true)}>
          Show {rest.length} more question{rest.length === 1 ? '' : 's'}
        </Button>
      )}
      {rest.length > 0 && more && (
        <div id={moreId} className="space-y-3" data-testid="inbox-questions-rest">
          {rest.map((q, i) => <QuestionCard key={q.id || i} item={q} number={i + 2} testId={`inbox-question-${i + 1}`} className="rounded-lg border bg-background/60 p-3" />)}
        </div>
      )}
    </div>
  )
}

/** A Challenger item (#1203) and a Lab item (#1424) have their own look; every other kind keeps the plain row. */
export function InboxRow(props: Props) {
  if (props.item.lab) return <LabRow item={props.item} now={props.now} />
  return props.item.challenger ? <ChallengerRow item={props.item} now={props.now} /> : <PlainRow {...props} />
}
