import { Hint } from '@/components/hint'
import { useQuery } from '@tanstack/react-query'
import { CircleAlertIcon, CircleCheckIcon, CircleDashedIcon, LoaderCircleIcon, MinusCircleIcon, ScrollTextIcon, type LucideIcon } from 'lucide-react'
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { api } from '@/lib/api/client'
import { useStepProgress } from '@/lib/api/stepProgress'
import type { MergeStageRecord, MergeStageStep, StepProgressData } from '@/lib/api/types'
import { formatCost, formatDuration, formatTokenSummary, useNow } from '@/lib/format-run'
import { useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { StepProgress } from './StepProgress'

const STEP_ICON: Record<MergeStageStep['status'], LucideIcon> = {
  running: LoaderCircleIcon, succeeded: CircleCheckIcon, failed: CircleAlertIcon, skipped: MinusCircleIcon,
}
const STEP_TONE: Record<MergeStageStep['status'], string> = {
  running: 'text-status-active-text', succeeded: 'text-status-ok-text', failed: 'text-status-fail-text', skipped: 'text-muted-foreground',
}
const STAGE_TITLE: Record<MergeStageRecord['status'], string> = { running: 'Merging', succeeded: 'Merged', failed: 'Merge failed' }

const clock = (iso: string | null) => (iso ? new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }) : '—')
const span = (a: string | null, b: string | null) => (a ? formatDuration((b ? Date.parse(b) : Date.now()) - Date.parse(a)) : '—')

/** "1" -> "1"; "2-1" (round 1 of the second rebase) -> "1 (rebase 2)". */
export function traceLabel(label: string): string {
  const [rebase, round] = label.split('-')
  return round ? `${round} (rebase ${rebase})` : label
}

/** The Coder's trace of one conflict round: loaded when asked for (a compact list of what it did). */
function ConflictTrace({ ticket, seq, stage, round, kind = 'resolve' }: { ticket: string; seq: number; stage: MergeStageRecord; round: string; kind?: 'resolve' | 'fix' }) {
  const repo = useRepoId()
  const [open, setOpen] = useState(false)
  const q = useQuery({
    enabled: open,
    queryKey: ['merge-trace', kind, repo, ticket, seq, stage.n, round],
    queryFn: () => (kind === 'fix' ? api.getMergeFixTrace : api.getMergeResolveTrace)(repo, ticket, seq, stage.n, /^\d+$/.test(round) ? Number(round) : round),
    refetchInterval: stage.status === 'running' ? 3000 : false,
  })
  return (
    <div data-testid="merge-trace">
      <Button size="xs" variant="outline" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <ScrollTextIcon /> {kind === 'fix' ? 'Fix trace' : 'Conflict trace'} {traceLabel(round)}
      </Button>
      {open && (
        <div className="mt-2 max-h-72 overflow-auto rounded-md border bg-muted/30 p-2 font-mono text-[11px] leading-relaxed">
          {q.isPending ? <span className="text-muted-foreground">Loading…</span>
            : q.isError ? <span className="text-status-fail-text">Could not load the trace.</span>
            : q.data.entries.length === 0 ? <span className="text-muted-foreground">The trace is empty.</span>
            : q.data.entries.map((e) => (
              <div key={e.seq} className={cn('whitespace-pre-wrap break-words', e.is_error && 'text-status-fail-text')}>
                <span className="text-muted-foreground">{e.kind}{e.tool ? ` ${e.tool}` : ''}</span> <Hint text={e.text ?? ''}><span>{(e.text ?? '').slice(0, 400)}{(e.text ?? '').length > 400 ? '…' : ''}</span></Hint>
              </div>
            ))}
        </div>
      )}
    </div>
  )
}

/** #303: counts of the merge stage's Tests step, like a test check's (only while the stage runs its tests). */
function MergeTestsProgress({ ticket, seq, step, seed }: { ticket: string; seq: number; step: MergeStageStep; seed?: StepProgressData | null }) {
  const progress = useStepProgress(ticket, seq, 'merge-tests', seed)
  const now = useNow(true)
  if (!progress) return null
  return (
    <div className="order-last w-full pl-[22px]">
      <StepProgress compact label="Merge tests" startedAt={step.started_at} now={now} estimateMs={null} progress={progress} />
    </div>
  )
}

function Stage({ ticket, seq, stage, testsProgress }: { ticket: string; seq: number; stage: MergeStageRecord; testsProgress?: StepProgressData | null }) {
  const tone = stage.status === 'failed' ? 'text-status-fail-text' : stage.status === 'succeeded' ? 'text-status-ok-text' : 'text-status-active-text'
  const t = stage.tokens
  return (
    <li data-testid="merge-stage" data-status={stage.status} className="rounded-lg border bg-card p-3">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h3 className={cn('text-sm font-semibold', tone)}>Merge {stage.n} · {STAGE_TITLE[stage.status]}</h3>
        <span className="text-xs text-muted-foreground tabular-nums">PR #{stage.pr} · head {stage.head.slice(0, 7)}</span>
        <span className="text-xs text-muted-foreground tabular-nums">{clock(stage.started_at)} · {span(stage.started_at, stage.finished_at)}</span>
        <Hint text={formatTokenSummary(t)}><span className="ml-auto text-xs tabular-nums">{formatCost(stage.cost_usd)}</span></Hint>
      </div>
      {stage.test_time && (
        <p data-testid="merge-test-time" className="mt-1.5 text-xs text-status-warn-text break-words">
          {stage.test_time.added_s <= stage.test_time.budget_s && stage.test_time.slow.length > 0 ? (
            <span className="font-medium">A new test is over 5 s</span>
          ) : (
            <span className="font-medium">Adds {Math.max(0, Math.round(stage.test_time.added_s))} s of tests</span>
          )}
          {' '}(budget {stage.test_time.budget_s} s; the merge is not blocked)
          {stage.test_time.slow.length > 0 && <> · new slow tests: <span className="font-mono">{stage.test_time.slow.join(', ')}</span></>}
        </p>
      )}
      {stage.stability && stage.stability.tests.length > 0 && (
        <p data-testid="merge-stability" className="mt-1.5 text-xs text-status-warn-text break-words">
          <span className="font-medium">Not stable</span>
          {' '}(failed when run {stage.stability.runs} times without a retry; the merge is not blocked): <span className="font-mono">{stage.stability.tests.join(', ')}</span>
        </p>
      )}
      {stage.status === 'failed' && stage.summary && <p data-testid="merge-summary" className="mt-1.5 text-xs font-medium text-status-fail-text break-words">{stage.summary}</p>}
      {stage.status === 'failed' && stage.detail && (
        <pre data-testid="merge-detail" className="mt-1.5 max-h-60 overflow-auto rounded-md bg-status-fail/8 p-2 font-mono text-xs whitespace-pre-wrap break-words text-status-fail-text">{stage.detail}</pre>
      )}
      <ol className="mt-2 space-y-1">
        {stage.steps.map((s) => {
          const Icon = STEP_ICON[s.status]
          return (
            <li key={s.name} data-testid="merge-step" data-status={s.status} className="flex flex-wrap items-start gap-x-2 gap-y-0.5 text-xs sm:flex-nowrap">
              <Icon aria-hidden className={cn('mt-0.5 size-3.5 shrink-0', STEP_TONE[s.status], s.status === 'running' && 'motion-safe:animate-spin')} />
              <span className="min-w-0 flex-1 font-medium sm:w-44 sm:flex-none sm:shrink-0">{s.name}</span>
              <span className="order-last w-full min-w-0 break-words pl-[22px] text-muted-foreground sm:order-none sm:w-auto sm:flex-1 sm:pl-0">{s.detail}</span>
              <Hint text={`${clock(s.started_at)} – ${clock(s.finished_at)}`}><span className="shrink-0 tabular-nums text-muted-foreground">{span(s.started_at, s.finished_at)}</span></Hint>
              {stage.status === 'running' && s.status === 'running' && /^Tests\b/.test(s.name) && <MergeTestsProgress ticket={ticket} seq={seq} step={s} seed={testsProgress} />}
            </li>
          )
        })}
        {stage.steps.length === 0 && <li className="flex items-center gap-2 text-xs text-muted-foreground"><CircleDashedIcon aria-hidden className="size-3.5" /> No steps were recorded.</li>}
      </ol>
      {stage.resolve_dirs.length > 0 && (
        <div className="mt-2.5 flex flex-wrap gap-2">
          {stage.resolve_dirs.map((d) => {
            const m = /(resolve|fix)-(\d+(?:-\d+)?)$/.exec(d)
            return m ? <ConflictTrace key={d} ticket={ticket} seq={seq} stage={stage} round={m[2]} kind={m[1] as 'resolve' | 'fix'} /> : null
          })}
        </div>
      )}
    </li>
  )
}

/** The merge stages of the run's PR, oldest first: failed and retried ones too (docs/merge-stage.md). */
export function MergeSection({ ticket, seq, stages, testsProgress }: { ticket: string; seq: number; stages: MergeStageRecord[]; testsProgress?: StepProgressData | null }) {
  return (
    <section id="merge" aria-label="Merge" data-testid="merge-section" className="scroll-mt-20 space-y-2">
      <h2 className="text-sm font-semibold">Merge</h2>
      <ol className="space-y-2">
        {stages.map((st) => <Stage key={st.n} ticket={ticket} seq={seq} stage={st} testsProgress={testsProgress} />)}
      </ol>
    </section>
  )
}
