import type { ReactNode } from 'react'
import { formatCost } from '@/lib/format-run'
import type { LabExperimentDetail, LabListItem, LabTicketRow } from '@/lib/api/types'
import { DraftApproval, WaitingApproval } from './ApprovalStep'
import { DecisionBlock, type DecideMoves } from './DecisionBlock'
import { comparisonLine, costLine, formatLabDate, looksLine, selfCheckName, statusLine, VERDICT_CLOSED, verdictName } from './lib'
import { RunStep } from './RunStep'
import { Known, PlanFacts } from './PlanFacts'
import { leftOutRows, rowsLine, runSummary, stoppedRunSummary, ticketsLine } from './result'
import { StoppedResult } from './StoppedResult'
import { TicketRows } from './TicketRows'
import { VerdictResult } from './VerdictResult'
import { NOTHING_KNOWN } from './wizardRules'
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
  decide: DecideMoves
  onStop: (reason: string) => void
  stopping: boolean
  stopError: string
}

const lowerFirst = (s: string) => (s ? `${s[0].toLowerCase()}${s.slice(1)}` : s)

/** "High effort against medium effort, 24 tickets": the plan in one line, for a folded step. */
function planSummary(e: LabExperimentDetail): string {
  const compare = comparisonLine(e)
  return [compare, e.tickets ? `${e.tickets} ${e.own ? 'cases' : 'tickets'}` : ''].filter(Boolean).join(', ') || 'The plan'
}

/** A step with nothing of its own to show: what the list knows, and the command that reads the rest. */
function Placeholder({ e }: { e: LabExperimentDetail }) {
  return (
    <div>
      <p>{statusLine(e)}</p>
      <p className="text-muted-foreground tabular-nums">{costLine({ ...e, spent_usd: e.budget?.spent_usd ?? 0 })}</p>
      <p className="mt-2 text-sm text-muted-foreground">Read the plan and the result with <code className="rounded bg-muted px-1 py-0.5 font-mono">mifal lab show {e.id}</code>.</p>
    </div>
  )
}

/** The Run step of an ended experiment: what was counted and what it cost. A stopped one has no result: its rows say what was counted. */
function RunFacts({ e, line, left }: { e: LabExperimentDetail; line: string; left: { ticket: number; reason: string }[] }) {
  const spent = e.budget?.spent_usd
  return (
    <dl className="grid gap-2 text-sm" data-testid="run-facts">
      <div><dt className="text-muted-foreground">Tickets</dt><dd>{line}</dd></div>
      {spent != null ? <div><dt className="text-muted-foreground">Spent</dt><dd>{formatCost(spent)}{e.budget ? ` of at most ${formatCost(e.budget.limit_usd)}` : ''}</dd></div> : null}
      {left.length > 0 ? <div><dt className="text-muted-foreground">Left out</dt><dd>{left.map((t) => `#${t.ticket} ${t.reason}`).join('; ')}</dd></div> : null}
    </dl>
  )
}

const leftOf = (rows: LabTicketRow[]) => leftOutRows(rows).map((r) => ({ ticket: r.ticket, reason: r.left_out ?? '' }))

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

  const stopped = e.state === 'stopped'
  const neverRan = stopped && !approved
  const runKind: StepKind = draft || waiting || neverRan ? 'next' : e.state === 'running' || e.state === 'paused' ? 'current' : 'done'
  const verdictKind: StepKind = ended || stopped ? 'current' : 'next'
  const looks = looksLine(e.looks, e.tickets)
  const live = e.state === 'running' || e.state === 'paused'
  const result = ended && e.verdict ? e.result : null
  const rows = e.ticket_rows ?? []
  // for an ended experiment the dates are known: the lock, and the move to "counted" or "stopped"
  const lockDate = approved ? formatLabDate(e.locked_at ?? '') : ''
  const countedAt = e.events?.find((ev) => ev.to_state === 'counted')?.at
  const stoppedAt = e.events?.find((ev) => ev.to_state === 'stopped')?.at
  const runDate = result && countedAt ? formatLabDate(countedAt) : stopped && approved && stoppedAt ? formatLabDate(stoppedAt) : ''
  const verdictTitle = result && e.verdict ? (e.self_check ? selfCheckName(e.verdict) : verdictName(e.verdict, result)) : ''
  const noBackground = !e.background.trim() || e.background.trim() === NOTHING_KNOWN
  const runSummaryText = draft || waiting
    ? 'Starts after you approve'
    : neverRan ? 'Never started' : result ? runSummary(result, e.budget?.spent_usd, !!e.own) : stopped ? stoppedRunSummary(rows, e.budget?.spent_usd, !!e.own)
      : live && e.progress ? `${e.progress.counted} of ${e.progress.tickets} ${e.own ? 'cases' : 'tickets'} done` : statusLine(e)

  let runBody: ReactNode = null
  if (runKind !== 'next') {
    if (result) runBody = <RunFacts e={e} line={ticketsLine(result, !!e.own)} left={result.left_out ?? []} />
    else if (stopped) runBody = <RunFacts e={e} line={rowsLine(rows, !!e.own)} left={leftOf(rows)} />
    else if (live) runBody = <RunStep repo={moves.repo} e={e} items={moves.items} onStop={moves.onStop} stopping={moves.stopping} stopError={moves.stopError} />
    else runBody = <Placeholder e={e} />
  }

  let verdictBody: ReactNode = null
  if (verdictKind !== 'next') {
    if (stopped) {
      verdictBody = (
        <div className="grid gap-5">
          <StoppedResult repo={moves.repo} e={e} />
          <TicketRows repo={moves.repo} e={e} />
        </div>
      )
    } else if (result) {
      verdictBody = (
        <div className="grid gap-5">
          <VerdictResult e={e} r={result} />
          <DecisionBlock repo={moves.repo} e={e} decide={moves.decide} />
          <TicketRows repo={moves.repo} e={e} />
        </div>
      )
    } else verdictBody = <Placeholder e={e} />
  }

  return (
    <Timeline>
      <Step id="question" title="Question" kind="done" date={formatLabDate(e.created)} summary={noBackground ? 'Asked by you' : 'Why it was asked and what is known'} defaultOpen={draft ? !!e.background.trim() : false}>
        <Known e={e} />
      </Step>
      <Step id="plan" title="Plan" kind={draft ? 'current' : 'done'} date={lockDate} summary={planSummary(e)} defaultOpen={draft}>
        <PlanFacts e={e} />
      </Step>
      <Step id="approval" title="Approval" kind={approvalKind} date={lockDate} summary={approvalSummary} defaultOpen={waiting}>
        {approval}
      </Step>
      <Step id="run" title="Run" kind={runKind} date={runDate} summary={runSummaryText} defaultOpen={runKind === 'current'}>
        {runBody}
      </Step>
      <Step
        id="verdict"
        title="Verdict"
        kind={verdictKind}
        summary={result ? verdictTitle : live ? VERDICT_CLOSED : waiting && looks ? `Looked at ${lowerFirst(looks)}` : stopped ? 'No verdict: it was stopped' : 'Comes at the end'}
        defaultOpen={verdictKind === 'current'}
      >
        {verdictBody}
      </Step>
    </Timeline>
  )
}
