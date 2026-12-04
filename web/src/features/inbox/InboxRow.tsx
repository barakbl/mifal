import { BookOpenIcon, CheckIcon, CircleAlertIcon, CircleHelpIcon, GitPullRequestArrowIcon, HourglassIcon, LoaderCircleIcon, PackageIcon, PauseIcon, SettingsIcon, WrenchIcon, type LucideIcon } from 'lucide-react'
import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import type { AttentionAction, AttentionItem, AttentionKind } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { KIND_LABEL, waitingLabel } from './lib'
import { isOneClick, type RowState } from './useAttentionAction'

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
}

export function actionLabel(item: AttentionItem): string {
  if (item.action === 'fix_deploy' && /\/settings(\/|\?|#|$)/.test(item.link)) return 'Open settings'
  return ACTION_LABEL[item.action]
}

interface Props {
  item: AttentionItem
  now: number
  state?: RowState
  onRun: (item: AttentionItem) => void
}

export function InboxRow({ item, now, state, onRun }: Props) {
  const look = KIND_LOOK[item.kind]
  const Icon = look.icon
  const waited = waitingLabel(item.since, now)
  const label = actionLabel(item)
  const pending = state?.status === 'pending'
  const btn = 'w-full sm:w-auto max-md:min-h-10'
  return (
    <li data-testid="inbox-row" data-kind={item.kind} data-id={item.id} className="flex flex-col gap-3 rounded-xl border bg-card p-3 shadow-[var(--shadow-card)] sm:flex-row sm:items-center sm:p-4">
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
      <div className="flex shrink-0 flex-col gap-1.5 sm:items-end">
        {state?.status === 'done' ? (
          <p data-testid="inbox-result" role="status" className="inline-flex items-center gap-1.5 text-sm font-medium text-status-ok-text">
            <CheckIcon aria-hidden className="size-4" />{state.message}
          </p>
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
    </li>
  )
}
