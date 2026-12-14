// Phase 6: what a check step adds on top of pass/fail: where it ran from, why it failed, and how main fared.
import type { CheckSource, StepFailureCategory, StepRecord } from '@/lib/api/types'
import { CHECK_KIND_LABEL } from '@/features/editor/lib/node-meta'
import { cn } from '@/lib/utils'
import { useState, type ReactNode } from 'react'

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
      {baseline.timed_out && <span data-testid="baseline-timed-out" className="text-status-warn-text"> · stopped at its time limit (Settings → Baseline timeout), the failures count as the branch's</span>}
    </p>
  )
}

/** Shows the first `shown` items; a button opens the rest in a scrolling box. */
function CappedList({ items, render, shown = 10, label, className }: { items: string[]; render: (item: string) => ReactNode; shown?: number; label: string; className?: string }) {
  const [open, setOpen] = useState(false)
  const capped = items.length > shown
  const list = open || !capped ? items : items.slice(0, shown)
  return (
    <>
      <ul className={cn('list-disc pl-4 break-all text-muted-foreground', className, open && capped && 'max-h-64 overflow-auto')}>
        {list.map((t) => <li key={t}>{render(t)}</li>)}
      </ul>
      {capped && (
        <button type="button" aria-expanded={open} onClick={() => setOpen((v) => !v)} className="mt-1 min-h-11 text-xs font-medium text-primary underline-offset-2 hover:underline sm:min-h-0">
          {open ? `Show first ${shown} only` : `Show all ${items.length} ${label}`}
        </button>
      )}
    </>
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
          <CappedList items={news} render={(t) => t} label="failures" className="font-mono text-[11px]" />
        </div>
      )}
      {old.length > 0 && (
        <div data-testid="base-failures">
          <p className="font-medium text-muted-foreground">
            Already failing on {base || 'main'}{sha ? <> (<code className="font-mono">{sha}</code>)</> : null}: {old.length}
          </p>
          <CappedList items={old} render={(t) => t} label="failures" className="font-mono text-[11px]" />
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
  const session = new Map(reused.map((t) => [t.file, t.session]))
  return (
    <div data-testid="reused-tests" className="space-y-1 text-xs">
      <p className="font-medium text-muted-foreground">
        Already passed in the Coder&apos;s run on this code (<code className="font-mono">{tree}</code>): {reused.length} {reused.length === 1 ? 'file' : 'files'}
      </p>
      <CappedList
        items={reused.map((t) => t.file)} label="files" className="font-mono text-[11px]"
        render={(f) => <>{f} <span className="font-sans">(session {session.get(f)})</span></>}
      />
    </div>
  )
}

const CI_RERAN_TEXT = { pass: 'Re-ran the failed jobs, then passed', fail: 'Re-ran the failed jobs, still failing' } as const

/** The GitHub CI step (#393): where it waits, whether the failed jobs were re-run, and the known flaky tests it saw. */
function CiStepInfo({ step, base, prUrl }: { step: StepRecord; base: string | null; prUrl: string | null }) {
  const [done = 0, total = 0] = step.ci_checks ?? []
  const flaky = step.ci_flaky ?? []
  const head = step.ci_heads?.length ? step.ci_heads[step.ci_heads.length - 1].slice(0, 7) : null
  const rerun = step.status === 'running' ? 'Re-ran the failed jobs' : CI_RERAN_TEXT[step.outcome as 'pass' | 'fail'] ?? 'Re-ran the failed jobs'
  const showRow = step.ci_reran || step.failure_category === 'environment' || step.failure_category === 'preexisting' || head || prUrl
  return (
    <div className="space-y-1.5" data-testid="check-info">
      {showRow && (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <FailureCategoryBadge category={step.failure_category} base={base} />
          {step.ci_reran && (
            <span data-testid="ci-reran" className="inline-flex h-[18px] items-center rounded-full bg-status-warn/12 px-1.5 text-[10.5px] font-medium text-status-warn-text">
              {rerun}
            </span>
          )}
          {head && <span className="text-xs text-muted-foreground">Head <code data-testid="ci-head" className="font-mono">{head}</code></span>}
          {prUrl && (
            <a data-testid="ci-link" href={`${prUrl}/checks`} target="_blank" rel="noreferrer" className="inline-flex min-h-11 items-center text-xs font-medium text-primary underline-offset-2 hover:underline sm:min-h-0">
              Open the GitHub checks
            </a>
          )}
        </div>
      )}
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
export function CheckStepInfo({ step, base, prUrl = null }: { step: StepRecord; base: string | null; prUrl?: string | null }) {
  if (step.check_kind === 'ci') return <CiStepInfo step={step} base={base} prUrl={prUrl} />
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
