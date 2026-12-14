import { CheckIcon, CircleAlertIcon, CircleIcon, CloudUploadIcon, GitBranchIcon, GitMergeIcon, GitPullRequestArrowIcon, ChevronRightIcon, FlaskConicalIcon, LoaderCircleIcon, PauseIcon, ShieldCheckIcon, SparklesIcon, UploadIcon, WrenchIcon } from 'lucide-react'
import type { ComponentType } from 'react'
import type { BoardCard } from '@/lib/api/types'
import { useNow } from '@/lib/format-run'
import { cn } from '@/lib/utils'
import { STEP_ARIA, STEP_LABEL, inTurn, stepLabel, stepText, stepsRow, waitingText, type StepStatus } from './mergeLine'

const ICON: Record<string, ComponentType<{ className?: string; 'aria-label'?: string; role?: string }>> = {
  rebase: GitBranchIcon, resolve: SparklesIcon, tests: FlaskConicalIcon, fix: WrenchIcon, push: UploadIcon,
  ci: GitPullRequestArrowIcon, merging: GitMergeIcon, deploy: CloudUploadIcon, verify: ShieldCheckIcon, paused: PauseIcon,
}

const STATUS_CLASS: Record<StepStatus, string> = {
  done: 'text-muted-foreground',
  current: 'font-semibold text-brand',
  failed: 'font-semibold text-status-fail-text',
  skipped: 'text-muted-foreground line-through',
  todo: 'text-muted-foreground',
}

/** The card of a PR in its turn: live icon, step text, steps row. A waiting card gets its place in line. */
export function MergeStep({ card, turnSeconds, prodVerify, headStarted, ciMerge = false }: { card: BoardCard; turnSeconds?: number[]; prodVerify: boolean; headStarted?: string | null; ciMerge?: boolean }) {
  const now = useNow(true, 30_000)
  const n = card.number
  const waiting = waitingText(card, turnSeconds, now, headStarted, ciMerge)
  const active = inTurn(card)
  const step = card.merge_step ?? ''
  const Icon = ICON[step] ?? LoaderCircleIcon
  if (!active && !waiting) return null
  if (!active && waiting) {
    return (
      <span data-testid={`merge-line-${n}`} role="status" aria-live="polite" className="text-[12px] leading-[1.35] break-words text-muted-foreground">
        {waiting}
      </span>
    )
  }
  const row = stepsRow(card, prodVerify, [], ciMerge)
  return (
    <span data-testid={`merge-step-${n}`} data-step={step} className="flex flex-col gap-1">
      <span className="flex items-start gap-1.5 text-[12px] leading-[1.35] text-foreground">
        <Icon
          aria-label={STEP_ARIA[step] ?? 'Merging'}
          role="img"
          className={cn('mt-px size-3.5 shrink-0', step === 'paused' ? 'text-status-warn-text' : 'text-brand', step !== 'paused' && step !== 'merging' && 'motion-safe:animate-pulse')}
        />
        <span data-testid={`merge-step-text-${n}`} className="min-w-0 break-words tabular-nums">{stepText(card, turnSeconds, now, ciMerge)}</span>
        {/* announced when the step changes; the elapsed minutes above are not */}
        <span aria-live="polite" data-testid={`merge-step-live-${n}`} className="sr-only">{stepLabel(card, ciMerge)}. It is in its turn and cannot be moved.</span>
      </span>
      <ol data-testid={`merge-steps-${n}`} aria-label="Merge steps" className="flex flex-wrap items-center gap-x-0.5 text-[12px] leading-[1.35]">
        {row.map((s, i) => (
          <li key={s.id} data-step={s.id} data-status={s.status} aria-current={s.status === 'current' ? 'step' : undefined} className="flex items-center gap-0.5">
            {i > 0 && <ChevronRightIcon className="size-3 text-muted-foreground" aria-hidden />}
            <span className={cn('inline-flex items-center gap-0.5', STATUS_CLASS[s.status])}>
              {STEP_LABEL[s.id]}
              {s.status === 'done' && <CheckIcon className="size-3" aria-label="done" role="img" />}
              {s.status === 'current' && <CircleIcon className="size-2 fill-current" aria-label="in progress" role="img" />}
              {s.status === 'failed' && <CircleAlertIcon className="size-3" aria-label="failed" role="img" />}
              {s.status === 'skipped' && <span className="sr-only">skipped</span>}
            </span>
          </li>
        ))}
      </ol>
    </span>
  )
}
