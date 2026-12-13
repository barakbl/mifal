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
      {baseline.source === 'ci' ? "main's CI" : `On ${base || 'main'}`} (<code className="font-mono">{baseline.base_sha.slice(0, 7)}</code>):{' '}
      <span className={cn('font-medium', baseline.status === 'fail' && 'text-status-warn-text', baseline.status === 'pass' && 'text-status-ok-text')}>{BASELINE_LABEL[baseline.status]}</span>
      {baseline.summary && <span className="text-muted-foreground"> · {baseline.summary}</span>}
      {baseline.timed_out && <span data-testid="baseline-timed-out" className="text-status-warn-text"> · stopped at its time limit, the failures count as the branch's</span>}
    </p>
  )
}

/** The tests the run breaks (yours to fix) and the ones the base already fails, with the base commit. */
export function TestSplit({ step, base }: { step: StepRecord; base: string | null }) {
  const news = step.new_failed_tests ?? []
  const old = step.base_failed_tests ?? []
  if (!news.length && !old.length) return null
  const sha = step.baseline?.base_sha.slice(0, 7)
  return (
    <div data-testid="test-split" className="space-y-1.5 text-xs">
      {news.length > 0 && (
        <div data-testid="new-failures">
          <p className="font-medium text-status-warn-text">New failures ({news.length})</p>
          <ul className="list-disc pl-4 font-mono text-[11px] break-all text-muted-foreground">{news.map((t) => <li key={t}>{t}</li>)}</ul>
        </div>
      )}
      {old.length > 0 && (
        <div data-testid="base-failures">
          <p className="font-medium text-muted-foreground">
            Already failing on {base || 'main'}{sha ? <> (<code className="font-mono">{sha}</code>)</> : null} ({old.length})
          </p>
          <ul className="list-disc pl-4 font-mono text-[11px] break-all text-muted-foreground">{old.map((t) => <li key={t}>{t}</li>)}</ul>
        </div>
      )}
    </div>
  )
}

/** The test files the check did not run because the Coder already passed them on this exact code (#395). */
export function ReusedTests({ step }: { step: StepRecord }) {
  const reused = step.reused_tests ?? []
  if (!reused.length) return null
  const tree = reused[0].tree.slice(0, 7)
  return (
    <div data-testid="reused-tests" className="space-y-1 text-xs">
      <p className="font-medium text-muted-foreground">
        Already passed in the Coder&apos;s run on this code (<code className="font-mono">{tree}</code>) ({reused.length})
      </p>
      <ul className="list-disc break-all pl-4 font-mono text-[11px] text-muted-foreground">
        {reused.map((t) => <li key={t.file}>{t.file} <span className="font-sans">(session {t.session})</span></li>)}
      </ul>
    </div>
  )
}

/** The GitHub CI step (#393): where it waits, whether the failed jobs were re-run, and the known flaky tests it saw. */
function CiStepInfo({ step }: { step: StepRecord }) {
  const [done = 0, total = 0] = step.ci_checks ?? []
  const flaky = step.ci_flaky ?? []
  return (
    <div className="space-y-1.5" data-testid="check-info">
      <div className="flex flex-wrap items-center gap-1.5">
        <CheckSourceChip step={step} />
        {step.ci_reran && (
          <span data-testid="ci-reran" className="inline-flex h-[18px] items-center rounded-full bg-status-warn/12 px-1.5 text-[10.5px] font-medium text-status-warn-text">
            Re-ran the failed jobs
          </span>
        )}
      </div>
      {step.status === 'running' && (
        <p data-testid="ci-waiting" className="rounded-md bg-muted/60 px-2.5 py-1.5 text-xs text-muted-foreground">
          {total > 0 ? `Waiting for CI, ${done} of ${total}` : 'Waiting for CI to start'}
        </p>
      )}
      {flaky.length > 0 && (
        <p data-testid="ci-flaky" className="rounded-md bg-muted/60 px-2.5 py-1.5 text-xs text-muted-foreground">
          Known flaky: <span className="font-mono">{flaky.join(', ')}</span>
        </p>
      )}
    </div>
  )
}

/** Block shown at the top of a check step's detail panel. */
export function CheckStepInfo({ step, base }: { step: StepRecord; base: string | null }) {
  if (step.check_kind === 'ci') return <CiStepInfo step={step} />
  const source = checkSourceText(step)
  if (!source && !step.failure_category && !step.baseline && step.status !== 'skipped' && !step.reused_tests?.length) return null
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
      <TestSplit step={step} base={base} />
      <ReusedTests step={step} />
    </div>
  )
}
