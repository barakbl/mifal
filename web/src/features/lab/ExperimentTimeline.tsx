import type { ReactNode } from 'react'
import { formatCost } from '@/lib/format-run'
import type { LabExperimentDetail, LabListItem } from '@/lib/api/types'
import { DraftApproval, WaitingApproval } from './ApprovalStep'
import { comparisonLine, costLine, formatLabDate, looksLine, selfCheckName, statusLine, VERDICT_CLOSED, verdictName } from './lib'
import { RunStep } from './RunStep'
import { Known, PlanFacts } from './PlanFacts'
import { runSummary, ticketsLine } from './result'
import { VerdictResult } from './VerdictResult'
import { Step, Timeline, type StepKind } from './Timeline'

export interface Moves {
  repo: string
  items: LabListItem[] | undefined
  onMove: () => void
  onNotNow: () => void
  onApprove: () => void
  moving: boolean
  moveError: string
  approving: boolean
  approveError: string
  onStop: (reason: string) => void
  stopping: boolean
  stopError: string
}

const lowerFirst = (s: string) => (s ? `${s[0].toLowerCase()}${s.slice(1)}` : s)

/** "High effort against medium effort, 24 tickets": the plan in one line, for a folded step. */
function planSummary(e: LabExperimentDetail): string {
  const compare = comparisonLine(e)
  return [compare, e.tickets ? `${e.tickets} tickets` : ''].filter(Boolean).join(', ') || 'The plan'
}

/** The stopped experiment's view is #1422's work; until then a step says what the list knows. */
function Placeholder({ e }: { e: LabExperimentDetail }) {
  return (
    <div>
      <p>{statusLine(e)}</p>
      <p className="text-muted-foreground tabular-nums">{costLine({ ...e, spent_usd: e.budget?.spent_usd ?? 0 })}</p>
      <p className="mt-2 text-sm text-muted-foreground">Read the plan and the result with <code className="rounded bg-muted px-1 py-0.5 font-mono">mifal lab show {e.id}</code>.</p>
    </div>
  )
}

/** The Run step of an ended experiment: what was counted and what it cost. */
function RunFacts({ e, r }: { e: LabExperimentDetail; r: NonNullable<LabExperimentDetail['result']> }) {
  const spent = e.budget?.spent_usd
  const left = r.left_out ?? []
  return (
    <dl className="grid gap-2 text-sm" data-testid="run-facts">
      <div><dt className="text-muted-foreground">Tickets</dt><dd>{ticketsLine(r)}</dd></div>
      {spent != null ? <div><dt className="text-muted-foreground">Spent</dt><dd>{formatCost(spent)}{e.budget ? ` of at most ${formatCost(e.budget.limit_usd)}` : ''}</dd></div> : null}
      {left.length > 0 ? <div><dt className="text-muted-foreground">Left out</dt><dd>{left.map((t) => `#${t.ticket} ${t.reason}`).join('; ')}</dd></div> : null}
    </dl>
  )
}

/** The five steps of one experiment: Question, Plan, Approval, Run and Verdict. The current step is open, earlier ones are folded. */
export function ExperimentTimeline({ e, moves }: { e: LabExperimentDetail; moves: Moves }) {
  const draft = e.state === 'draft'
  const waiting = e.state === 'waiting'
  const ended = e.state === 'counted' || e.state === 'decided'
  const approved = !!e.locked_at
  const amount = e.budget_usd == null ? 'Not filled in yet' : formatCost(e.budget_usd)

  let approval: ReactNode
  let approvalKind: StepKind = 'next'
  let approvalSummary: ReactNode = null
  if (draft) {
    approval = <DraftApproval repo={moves.repo} e={e} onMove={moves.onMove} pending={moves.moving} error={moves.moveError} />
  } else if (waiting) {
    approvalKind = 'current'
    approval = <WaitingApproval e={e} items={moves.items} onNotNow={moves.onNotNow} onApprove={moves.onApprove} pending={moves.approving} error={moves.approveError} />
  } else if (approved) {
    approvalKind = 'done'
    approvalSummary = `Signed by you, up to ${amount}`
    approval = (
      <dl className="grid gap-2 text-sm">
        <div><dt className="text-muted-foreground">Signed</dt><dd>{formatLabDate(e.locked_at ?? '')}, up to {amount}</dd></div>
        {e.plan_hash ? <div><dt className="text-muted-foreground">The plan that was locked</dt><dd className="font-mono break-all">{e.plan_hash}</dd></div> : null}
      </dl>
    )
  } else {
    approvalSummary = 'Not approved'
  }

  const neverRan = e.state === 'stopped' && !approved
  const runKind: StepKind = draft || waiting || neverRan ? 'next' : e.state === 'running' || e.state === 'paused' ? 'current' : 'done'
  const verdictKind: StepKind = ended ? 'current' : 'next'
  const looks = looksLine(e.looks, e.tickets)
  const live = e.state === 'running' || e.state === 'paused'
  const result = ended && e.verdict ? e.result : null
  // for an ended experiment the dates are known: the lock, and the move to "counted"
  const lockDate = approved ? formatLabDate(e.locked_at ?? '') : ''
  const countedAt = e.events?.find((ev) => ev.to_state === 'counted')?.at
  const runDate = result && countedAt ? formatLabDate(countedAt) : ''
  const verdictTitle = result && e.verdict ? (e.self_check ? selfCheckName(e.verdict) : verdictName(e.verdict, result)) : ''

  return (
    <Timeline>
      <Step id="question" title="Question" kind="done" date={formatLabDate(e.created)} summary="Why it was asked and what is known" defaultOpen={draft ? !!e.background.trim() : false}>
        <Known e={e} />
      </Step>
      <Step id="plan" title="Plan" kind={draft ? 'current' : 'done'} date={lockDate} summary={planSummary(e)} defaultOpen={draft}>
        <PlanFacts e={e} />
      </Step>
      <Step id="approval" title="Approval" kind={approvalKind} date={lockDate} summary={approvalSummary} defaultOpen={waiting}>
        {approval}
      </Step>
      <Step
        id="run"
        title="Run"
        kind={runKind}
        date={runDate}
        summary={draft || waiting ? 'Starts after you approve' : neverRan ? 'Never started' : result ? runSummary(result, e.budget?.spent_usd) : live && e.progress ? `${e.progress.counted} of ${e.progress.tickets} tickets done` : statusLine(e)}
        defaultOpen={runKind === 'current'}
      >
        {runKind === 'next' ? null : result ? <RunFacts e={e} r={result} /> : live ? <RunStep repo={moves.repo} e={e} items={moves.items} onStop={moves.onStop} stopping={moves.stopping} stopError={moves.stopError} /> : <Placeholder e={e} />}
      </Step>
      <Step
        id="verdict"
        title="Verdict"
        kind={verdictKind}
        summary={result ? verdictTitle : live ? VERDICT_CLOSED : waiting && looks ? `Looked at ${lowerFirst(looks)}` : e.state === 'stopped' ? 'No verdict: it was stopped' : 'Comes at the end'}
        defaultOpen={verdictKind === 'current'}
      >
        {verdictKind === 'next' ? null : result ? <VerdictResult e={e} r={result} /> : <Placeholder e={e} />}
      </Step>
    </Timeline>
  )
}
