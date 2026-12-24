import type { ReactNode } from 'react'
import { formatCost } from '@/lib/format-run'
import type { LabExperimentDetail, LabListItem } from '@/lib/api/types'
import { DraftApproval, WaitingApproval } from './ApprovalStep'
import { comparisonLine, costLine, formatLabDate, looksLine, statusLine, VERDICT_CLOSED } from './lib'
import { RunStep } from './RunStep'
import { Known, PlanFacts } from './PlanFacts'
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

/** The result of an ended or stopped experiment is the next tickets' work (#1421, #1422); until then a step says what the list knows. */
function Placeholder({ e }: { e: LabExperimentDetail }) {
  return (
    <div>
      <p>{statusLine(e)}</p>
      <p className="text-muted-foreground tabular-nums">{costLine({ ...e, spent_usd: e.budget?.spent_usd ?? 0 })}</p>
      <p className="mt-2 text-sm text-muted-foreground">Read the plan and the result with <code className="rounded bg-muted px-1 py-0.5 font-mono">mifal lab show {e.id}</code>.</p>
    </div>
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
  const signed = approved ? formatLabDate(e.locked_at ?? '') : undefined

  return (
    <Timeline>
      <Step id="question" title="Question" kind="done" date={formatLabDate(e.created)} summary="Why it was asked and what is known" defaultOpen={draft ? !!e.background.trim() : false}>
        <Known e={e} />
      </Step>
      <Step id="plan" title="Plan" kind={draft ? 'current' : 'done'} date={signed} summary={planSummary(e)} defaultOpen={draft}>
        <PlanFacts e={e} />
      </Step>
      <Step id="approval" title="Approval" kind={approvalKind} date={signed} summary={approvalSummary} defaultOpen={waiting}>
        {approval}
      </Step>
      <Step
        id="run"
        title="Run"
        kind={runKind}
        summary={draft || waiting ? 'Starts after you approve' : neverRan ? 'Never started' : live && e.progress ? `${e.progress.counted} of ${e.progress.tickets} tickets done` : statusLine(e)}
        defaultOpen={runKind === 'current'}
      >
        {runKind === 'next' ? null : live ? <RunStep repo={moves.repo} e={e} items={moves.items} onStop={moves.onStop} stopping={moves.stopping} stopError={moves.stopError} /> : <Placeholder e={e} />}
      </Step>
      <Step
        id="verdict"
        title="Verdict"
        kind={verdictKind}
        summary={live ? VERDICT_CLOSED : waiting && looks ? `Looked at ${lowerFirst(looks)}` : e.state === 'stopped' ? 'No verdict: it was stopped' : 'Comes at the end'}
        defaultOpen={verdictKind === 'current'}
      >
        {verdictKind === 'next' ? null : <Placeholder e={e} />}
      </Step>
    </Timeline>
  )
}
