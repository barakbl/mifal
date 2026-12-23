// #693: what the two safety net steps show on a run: "Net first" (building the area net, or ready and frozen) and the
// "Safety net check" (passed with the scenarios it ran, a scenario broke, a new surface has no scenario, a behavior change).
import { CheckCircle2Icon, ClockIcon, LockIcon, ShieldAlertIcon, ShieldCheckIcon } from 'lucide-react'
import { Link } from 'react-router'
import type { CheckRunResult, StepRecord } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'

export interface NetStepDetails {
  state?: 'building' | 'blocked' | 'ready'
  net?: number
  files?: string[]
  affected?: string[]
  broken?: string[]
  new_surfaces?: string[]
  behavior_changes?: { scenario: string; reason: string }[]
  unexplained?: string[]
  frozen_violations?: string[]
  fallback?: string
}

type Tone = 'ok' | 'warn' | 'fail'
const TONE: Record<Tone, string> = {
  ok: 'border-status-ok/30 bg-status-ok/8 text-status-ok-text',
  warn: 'border-status-warn/30 bg-status-warn/8 text-status-warn-text',
  fail: 'border-status-fail/35 bg-status-fail/8 text-status-fail-text',
}

function Banner({ tone, testId, icon, title, children }: { tone: Tone; testId: string; icon: React.ReactNode; title: string; children?: React.ReactNode }) {
  return (
    <div data-testid={testId} role={tone === 'fail' ? 'alert' : 'status'} className={cn('flex gap-2.5 rounded-lg border px-3 py-2.5 text-xs', TONE[tone])}>
      <span className="mt-0.5 shrink-0 [&_svg]:size-4" aria-hidden>{icon}</span>
      <div className="min-w-0 space-y-1">
        <p className="text-[13px] font-semibold">{title}</p>
        {children && <div className="space-y-1 text-foreground/80">{children}</div>}
      </div>
    </div>
  )
}

function Names({ items, testId }: { items: string[]; testId: string }) {
  return (
    <ul data-testid={testId} className="space-y-0.5">
      {items.map((x) => <li key={x} className="break-all font-mono text-[11px]">{x}</li>)}
    </ul>
  )
}

/** "Net #N" opens that net in the run's own repo. The repo hook lives here: the other branches render without a repo. */
function NetLink({ net }: { net: number }) {
  const repo = useRepoId()
  return <Link to={repoPath(repo, `/net/${net}`)} className="font-medium underline underline-offset-2 touch-target-inline" data-testid="net-first-link">Net #{net}</Link>
}

function NetFirstInfo({ step, d }: { step: StepRecord; d: NetStepDetails }) {
  if (d.state === 'ready') {
    return (
      <Banner tone="ok" testId="net-first-ready" icon={<LockIcon />} title="Net ready · Coder started · net frozen">
        <p>{d.net ? `Net #${d.net} pins the files of this refactor. ` : ''}The net may not change for this ticket.</p>
        {d.files && d.files.length > 0 && <Names items={d.files} testId="net-first-files" />}
      </Banner>
    )
  }
  if (d.state === 'building' && d.net) {
    return (
      <Banner tone="warn" testId="net-first-building" icon={<ClockIcon />} title="Building the area net">
        <p>
          <NetLink net={d.net} /> is being built for these files.
        </p>
        {d.files && d.files.length > 0 && <Names items={d.files} testId="net-first-files" />}
        <p>Answer the Planner questions once the net is ready; the Planner then plans again and the Coder starts. A refactor never runs unprotected.</p>
      </Banner>
    )
  }
  if (step.status === 'failed') {
    return (
      <Banner tone="fail" testId="net-first-blocked" icon={<ShieldAlertIcon />} title="Net first stopped">
        <p>{step.summary ?? 'The area net is not ready.'}</p>
      </Banner>
    )
  }
  return null
}

function NetCheckInfo({ step, d }: { step: StepRecord; d: NetStepDetails }) {
  const changes = d.behavior_changes ?? []
  const failed = step.status === 'failed'
  const blocks: React.ReactNode[] = []
  if (failed && (d.frozen_violations?.length ?? 0) > 0) {
    blocks.push(
      <Banner key="frozen" tone="fail" testId="net-frozen-violation" icon={<LockIcon />} title="The net is frozen for this ticket">
        <p>Back to the Coder: these net files may not change.</p>
        <Names items={d.frozen_violations ?? []} testId="net-frozen-files" />
      </Banner>,
    )
  }
  if (failed && (d.broken?.length ?? 0) > 0) {
    blocks.push(
      <Banner key="broken" tone="fail" testId="net-broken" icon={<ShieldAlertIcon />} title="A scenario broke · back to the Coder">
        <Names items={d.broken ?? []} testId="net-broken-list" />
      </Banner>,
    )
  }
  if (failed && (d.new_surfaces?.length ?? 0) > 0) {
    blocks.push(
      <Banner key="new" tone="fail" testId="net-new-surface" icon={<ShieldAlertIcon />} title="A new surface has no scenario · back to the Coder">
        <p>Add a scenario that tags it with <span className="font-mono">@surface:&lt;id&gt;</span>.</p>
        <Names items={d.new_surfaces ?? []} testId="net-new-surface-list" />
      </Banner>,
    )
  }
  if (failed && (d.unexplained?.length ?? 0) > 0) {
    blocks.push(
      <Banner key="unexplained" tone="fail" testId="net-unexplained" icon={<ShieldAlertIcon />} title="A scenario changed without a behavior-change note · back to the Coder">
        <Names items={d.unexplained ?? []} testId="net-unexplained-list" />
      </Banner>,
    )
  }
  if (!failed) {
    blocks.push(
      <Banner key="pass" tone="ok" testId="net-passed" icon={<ShieldCheckIcon />} title="Passed">
        <p>{step.summary}</p>
      </Banner>,
    )
  }
  if (changes.length > 0) {
    blocks.push(
      <Banner key="changes" tone="warn" testId="net-behavior-change" icon={<CheckCircle2Icon />} title="Behavior change noted · for the reviewers">
        <p>The Coder updated {changes.length === 1 ? 'a scenario' : `${changes.length} scenarios`} on purpose. The reviewers check each reason.</p>
        <ul className="space-y-1">
          {changes.map((c) => (
            <li key={c.scenario} data-testid="net-behavior-change-item">
              <span className="break-all font-mono text-[11px]">{c.scenario}</span>
              <span className="block">{c.reason}</span>
            </li>
          ))}
        </ul>
      </Banner>,
    )
  }
  if (failed && blocks.length === 0) {
    blocks.push(<Banner key="failed" tone="fail" testId="net-failed" icon={<ShieldAlertIcon />} title="The check failed · back to the Coder"><p>{step.summary}</p></Banner>)
  }
  const affected = d.affected ?? []
  return (
    <div className="space-y-2" data-testid="net-check-info">
      {blocks}
      {affected.length > 0 && (
        <div className="space-y-1">
          <p className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">Scenarios run ({affected.length})</p>
          <Names items={affected} testId="net-affected" />
          {d.fallback && <p data-testid="net-fallback" className="text-xs text-muted-foreground">{d.fallback}</p>}
        </div>
      )}
    </div>
  )
}

/** The result of a `net` or `net_first` step (nothing for a skipped one: the check info says why). */
export function NetStepInfo({ step, result }: { step: StepRecord; result: CheckRunResult | null | undefined }) {
  if (step.status === 'skipped' || !result) return null
  const d = (result.details ?? {}) as NetStepDetails
  return step.check_kind === 'net_first' ? <NetFirstInfo step={step} d={d} /> : <NetCheckInfo step={step} d={d} />
}

/** On the run page of a refactor ticket whose area net is ready: the net may not change for this run. */
export function NetFrozenChip() {
  return (
    <span data-testid="net-frozen-chip" className="inline-flex h-6 items-center gap-1 rounded-full bg-status-ok/12 px-2 text-xs font-medium text-status-ok-text ring-1 ring-inset ring-status-ok/25">
      <LockIcon className="size-3" aria-hidden /> Net frozen
    </span>
  )
}
