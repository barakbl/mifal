import { BookOpenIcon, CheckIcon, CircleAlertIcon, CircleHelpIcon, CompassIcon, GitPullRequestArrowIcon, HourglassIcon, LoaderCircleIcon, MessageSquareIcon, PackageIcon, PauseIcon, SettingsIcon, WrenchIcon, type LucideIcon } from 'lucide-react'
import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { api, qk } from '@/lib/api/client'
import type { AttentionAction, AttentionItem, AttentionKind } from '@/lib/api/types'
import { cn } from '@/lib/utils'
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
  brain: { icon: BookOpenIcon, cls: 'text-foreground' },
  prod: { icon: PackageIcon, cls: 'text-status-fail-text' },
  setup: { icon: SettingsIcon, cls: 'text-status-warn-text' },
  base_red: { icon: CircleAlertIcon, cls: 'text-status-fail-text' },
  usage_limit: { icon: PauseIcon, cls: 'text-status-warn-text' },
  manager: { icon: CompassIcon, cls: 'text-brand' },
  stub: { icon: CircleAlertIcon, cls: 'text-status-warn-text' },
  web_access: { icon: CircleAlertIcon, cls: 'text-status-warn-text' },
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
  wait: 'Open board',
  open_board: 'Open board',
  manager_apply: 'Apply',
  stub_orphaned: 'Decide',
  allow_host: 'Answer',
}

export function actionLabel(item: AttentionItem): string {
  if (item.action === 'fix_deploy' && /\/settings(\/|\?|#|$)/.test(item.link)) return 'Open settings'
  return ACTION_LABEL[item.action]
}

/** The review page of an item, with the draft the form starts from. */
function withDraft(link: string, draft: string): string {
  return `${link}${link.includes('?') ? '&' : '?'}draft=${encodeURIComponent(draft)}`
}

/** The manager's suggestions as buttons: the recommended one stands out, its `why` is under each button, and Dismiss
 * ignores the problem for this cause. */
function ManagerOptions({ item, pending, open, btn, onRun, onDiscuss }: { item: AttentionItem; pending: boolean; open: boolean; btn: string; onRun: Props['onRun']; onDiscuss: () => void }) {
  // an answer to a question: "Write my own" opens the review form with the recommended text in it
  const answers = (item.options ?? []).filter((o) => o.action === 'answer' && o.draft)
  const writeOwn = (answers.find((o) => o.recommended) ?? answers[0])?.draft ?? null
  return (
    <div data-testid="manager-options" className="flex flex-col gap-2">
      {(item.options ?? []).map((o) => (
        <div key={o.index} className="flex flex-col gap-1 sm:flex-row sm:items-center sm:gap-3">
          <Button
            type="button" variant={o.recommended ? 'default' : 'outline'} data-testid="manager-option" data-recommended={o.recommended ? 'true' : undefined}
            className={cn(btn, 'sm:shrink-0')} disabled={pending} onClick={() => onRun(item, { option: o.index })}
          >
            {pending && <LoaderCircleIcon aria-hidden className="animate-spin" />}
            {o.label}
          </Button>
          {o.why && <span data-testid="manager-why" className="text-xs text-muted-foreground">{o.recommended && <span className="font-medium text-brand">Recommended. </span>}{o.why}</span>}
        </div>
      ))}
      {writeOwn && (
        <Button variant="outline" className={cn(btn, 'sm:self-start')} nativeButton={false} render={<Link to={withDraft(item.link, writeOwn)} data-testid="manager-write-own" />}>
          Write my own
        </Button>
      )}
      <Button type="button" variant="ghost" data-testid="manager-dismiss" className={cn(btn, 'sm:self-start')} disabled={pending} onClick={() => onRun(item, { dismiss: true })}>
        Dismiss
      </Button>
      <Button type="button" variant="outline" data-testid="manager-discuss" className={cn(btn, 'sm:self-start')} onClick={onDiscuss} disabled={pending} aria-expanded={open}>
        <MessageSquareIcon aria-hidden /> Discuss
      </Button>
    </div>
  )
}

/** An orphaned stub (#651): turn it into a ticket, re-point it at another ticket, or drop it with a note. */
function StubOptions({ item, pending, btn, onRun }: { item: AttentionItem; pending: boolean; btn: string; onRun: Props['onRun'] }) {
  const [mode, setMode] = useState<'repoint' | 'drop' | null>(null)
  const [ticket, setTicket] = useState('')
  const [note, setNote] = useState('')
  const number = Number(ticket)
  const field = 'min-w-0 max-md:h-10 sm:w-48'
  return (
    <div data-testid="stub-options" className="flex flex-col gap-2">
      <div className="flex flex-col gap-2 sm:flex-row">
        <Button type="button" data-testid="stub-ticket" className={btn} disabled={pending} onClick={() => onRun(item, { stub: 'ticket' })}>
          {pending && <LoaderCircleIcon aria-hidden className="animate-spin" />}Turn into a ticket
        </Button>
        <Button type="button" variant="outline" data-testid="stub-repoint" className={btn} disabled={pending} aria-expanded={mode === 'repoint'} onClick={() => setMode(mode === 'repoint' ? null : 'repoint')}>
          Re-point
        </Button>
        <Button type="button" variant="outline" data-testid="stub-drop" className={btn} disabled={pending} aria-expanded={mode === 'drop'} onClick={() => setMode(mode === 'drop' ? null : 'drop')}>
          Drop
        </Button>
      </div>
      {mode === 'repoint' && (
        <form className="flex flex-col gap-2 sm:flex-row" onSubmit={(e) => { e.preventDefault(); if (Number.isInteger(number) && number > 0) onRun(item, { stub: 'repoint', ticket: number }) }}>
          <Input data-testid="stub-ticket-input" aria-label="Ticket to wait on" inputMode="numeric" placeholder="Ticket number" className={field} disabled={pending} value={ticket} onChange={(e) => setTicket(e.target.value.replace(/\D/g, ''))} />
          <Button type="submit" data-testid="stub-repoint-confirm" className={btn} disabled={pending || !(Number.isInteger(number) && number > 0)}>Wait on this ticket</Button>
        </form>
      )}
      {mode === 'drop' && (
        <form className="flex flex-col gap-2 sm:flex-row" onSubmit={(e) => { e.preventDefault(); onRun(item, { stub: 'drop', note }) }}>
          <Input data-testid="stub-note-input" aria-label="Why the stand-in is fine" placeholder="Note (why it is fine as it is)" className={cn(field, 'sm:w-auto sm:flex-1')} disabled={pending} value={note} onChange={(e) => setNote(e.target.value)} />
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
        <span className="text-xs text-muted-foreground">You picked &ldquo;{offer.label}&rdquo; {offer.count} times. You can change it in the settings.</span>
      </p>
      <Button type="button" size="sm" variant="outline" data-testid="manager-promote" className={cn(btn, 'sm:shrink-0')} disabled={promote.isPending} onClick={() => promote.mutate()}>
        {promote.isPending && <LoaderCircleIcon aria-hidden className="animate-spin" />}
        Always do this automatically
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

export function InboxRow({ item, now, state, onRun, onApplied, discussing: openProp, onDiscuss }: Props) {
  const look = KIND_LOOK[item.kind]
  const Icon = look.icon
  const waited = waitingLabel(item.since, now)
  const label = actionLabel(item)
  const pending = state?.status === 'pending'
  const btn = 'w-full sm:w-auto max-md:min-h-10'
  const suggests = item.kind === 'manager'
  const stub = item.kind === 'stub'
  const [localOpen, setLocalOpen] = useState(false)
  const discussing = onDiscuss ? !!openProp : localOpen
  const setDiscussing = (open: boolean) => (onDiscuss ? onDiscuss(open) : setLocalOpen(open))
  return (
    <li data-testid="inbox-row" data-kind={item.kind} data-id={item.id} className={cn('flex flex-col gap-3 rounded-xl border bg-card p-3 shadow-[var(--shadow-card)] sm:p-4', !suggests && !stub && 'sm:flex-row sm:items-center')}>
      <div className="flex min-w-0 flex-1 items-start gap-3">
        <Icon aria-hidden className={cn('mt-0.5 size-4 shrink-0', look.cls)} />
        <div className="min-w-0 flex-1">
          <p className="flex min-w-0 items-baseline gap-2 text-sm font-medium">
            {item.issue_number != null && <span data-testid="inbox-number" className="shrink-0 font-mono text-xs text-muted-foreground">#{item.issue_number}</span>}
            <span data-testid="inbox-title" className="min-w-0 break-words">{item.title}</span>
          </p>
          <p data-testid="inbox-summary" className="mt-0.5 text-sm text-muted-foreground">{item.summary}</p>
          <p className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
            <span data-testid="inbox-repo" className="inline-flex h-[18px] max-w-full items-center rounded-full bg-muted px-1.5 text-[10.5px] font-medium text-foreground/80"><span className="truncate">{item.repo_name}</span></span>
            <span data-testid="inbox-kind" className={cn('font-medium', look.cls)}>{KIND_LABEL[item.kind]}</span>
            {waited && (
              <span data-testid="inbox-waiting" className="inline-flex items-center gap-1 tabular-nums text-muted-foreground">
                <HourglassIcon aria-hidden className="size-3" />{waited}
              </span>
            )}
          </p>
        </div>
      </div>
      <div className={cn('flex flex-col gap-1.5', suggests || stub ? 'sm:pl-7' : 'shrink-0 sm:items-end')}>
        {state?.status === 'done' ? (
          <p data-testid="inbox-result" role="status" className="inline-flex items-center gap-1.5 text-sm font-medium text-status-ok-text">
            <CheckIcon aria-hidden className="size-4" />{state.message}
          </p>
        ) : suggests ? (
          <>
            {item.promotion && <Promotion item={item} btn={btn} />}
            <ManagerOptions item={item} pending={pending} open={discussing} btn={btn} onRun={onRun} onDiscuss={() => setDiscussing(!discussing)} />
          </>
        ) : stub ? (
          <StubOptions item={item} pending={pending} btn={btn} onRun={onRun} />
        ) : isOneClick(item) ? (
          <Button type="button" variant="outline" data-testid="inbox-action" className={btn} disabled={pending} onClick={() => onRun(item)}>
            {pending && <LoaderCircleIcon aria-hidden className="animate-spin" />}
            {label}
          </Button>
        ) : (
          <Button variant="outline" className={btn} nativeButton={false} render={<Link to={item.link} data-testid="inbox-action" />}>
            {label}
          </Button>
        )}
        {state?.status === 'error' && (
          <p data-testid="inbox-error" role="alert" className="text-sm text-status-fail-text sm:max-w-xs sm:text-right">{state.message}</p>
        )}
      </div>
      {suggests && discussing && item.problem_key && (
        <div className="sm:pl-7"><ManagerChat repo={item.repo} problemKey={item.problem_key} onApplied={(m) => onApplied?.(item, m)} onClose={() => setDiscussing(false)} /></div>
      )}
    </li>
  )
}
