// Phase 6: what a check step adds on top of pass/fail: where it ran from, why it failed, and how main fared.
import type { CheckSource, StepFailureCategory, StepRecord } from '@/lib/api/types'
import { CHECK_KIND_LABEL } from '@/features/editor/lib/node-meta'
import { cn } from '@/lib/utils'

export const CHECK_SOURCE_LABEL: Record<CheckSource, string> = { profile: 'profile', generic: 'generic', pinned: 'pinned script' }

/** "Environment" (warning) or "Already failing on <base>" (muted info). Nothing for plain code failures. */
export function FailureCategoryBadge({ category, base }: { category: StepFailureCategory | null | undefined; base: string | null }) {
  if (category !== 'environment' && category !== 'preexisting') return null
  const env = category === 'environment'
  return (
    <span
      data-testid="failure-category"
      data-category={category}
      className={cn(
        'inline-flex h-[18px] shrink-0 items-center rounded-full px-1.5 text-[10.5px] font-medium ring-1 ring-inset',
        env ? 'bg-status-warn/15 text-status-warn-text ring-status-warn/30' : 'bg-muted text-muted-foreground ring-border',
      )}
    >
      {env ? 'Environment' : `Already failing on ${base || 'main'}`}
    </span>
  )
}

/** "Test · profile": the kind the node asked for and where its command came from. */
export function checkSourceText(step: Pick<StepRecord, 'check_kind' | 'check_source'>): string | null {
  const kind = step.check_kind ? CHECK_KIND_LABEL[step.check_kind] : null
  const source = step.check_source ? CHECK_SOURCE_LABEL[step.check_source] : null
  return [kind, source].filter(Boolean).join(' · ') || null
}

export function CheckSourceChip({ step, className }: { step: Pick<StepRecord, 'check_kind' | 'check_source'>; className?: string }) {
  const text = checkSourceText(step)
  if (!text) return null
  return (
    <span data-testid="check-source" className={cn('inline-flex h-[18px] shrink-0 items-center rounded-full bg-muted px-1.5 text-[10.5px] font-medium text-muted-foreground', className)}>
      {text}
    </span>
  )
}

const BASELINE_LABEL = { pass: 'passed', fail: 'failed', unavailable: 'unavailable' } as const

/** "On main (abc1234): failed" */
export function BaselineLine({ baseline, base }: { baseline: NonNullable<StepRecord['baseline']>; base: string | null }) {
  return (
    <p data-testid="baseline-line" className="text-xs text-muted-foreground">
      On {base || 'main'} (<code className="font-mono">{baseline.base_sha.slice(0, 7)}</code>):{' '}
      <span className={cn('font-medium', baseline.status === 'fail' && 'text-status-warn-text', baseline.status === 'pass' && 'text-status-ok-text')}>{BASELINE_LABEL[baseline.status]}</span>
      {baseline.summary && <span className="text-muted-foreground"> · {baseline.summary}</span>}
    </p>
  )
}

/** Block shown at the top of a check step's detail panel. */
export function CheckStepInfo({ step, base }: { step: StepRecord; base: string | null }) {
  const source = checkSourceText(step)
  if (!source && !step.failure_category && !step.baseline && step.status !== 'skipped') return null
  return (
    <div className="space-y-1.5" data-testid="check-info">
      {(source || step.failure_category === 'environment' || step.failure_category === 'preexisting') && (
        <div className="flex flex-wrap items-center gap-1.5">
          <CheckSourceChip step={step} />
          <FailureCategoryBadge category={step.failure_category} base={base} />
        </div>
      )}
      {step.status === 'skipped' && (
        <p data-testid="check-skipped" className="rounded-md bg-muted/60 px-2.5 py-1.5 text-xs text-muted-foreground">
          Skipped{step.summary ? `: ${step.summary}` : '. This repo has no command for this check.'}
        </p>
      )}
      {step.baseline && <BaselineLine baseline={step.baseline} base={base} />}
    </div>
  )
}
