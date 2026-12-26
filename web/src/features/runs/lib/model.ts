// Pure derivations for the run view: error reasons, timeline rows, outcome chips, Gantt geometry, flow chips.
import type {
  ResearchAgentRecord, ResearchItem, BoardColumn, WorkflowEdge, WorkflowGraph, WorkflowNode, StepNodeType, RunDetail, RunError, RunRecord, StepRecord, StepStatus,
  BoardCard, MergeStageRecord, Board, CoderTip, PlannerBoostRecord, TipEffortRecord, TipModelRecord,
} from '@/lib/api/types'
import { MERGE_OUTCOME, mergeBadge } from '@/features/board/merge'

// ---------------------------------------------------------------- error reasons

const LIMIT_NAMES: Record<string, string> = {
  agent_timeout: 'Agent time',
  agent_turns: 'Agent turn',
  check_timeout: 'Check time',
  run_cost: 'Run cost',
  run_duration: 'Run duration',
}

/** Plain-language title for a run/step error reason. */
export function reasonTitle(reason: string): string {
  if (reason.startsWith('limit:')) {
    const key = reason.slice('limit:'.length)
    return `${LIMIT_NAMES[key] ?? key.replace(/_/g, ' ')} limit reached`
  }
  switch (reason) {
    case 'retries_exhausted': return 'Retries exhausted'
    case 'step_error': return 'A step failed'
    case 'killed_outside': return 'An agent was stopped from outside, twice'
    case 'invalid_output': return 'An agent returned no usable output'
    case 'cancelled': return 'Cancelled'
    case 'no_changes': return 'The agents made no changes'
    case 'git_error': return 'Git operation failed'
    case 'github_error': return 'GitHub request failed'
    case 'interrupted': return 'Interrupted by a restart'
    case 'invalid_workflow':
    case 'invalid_factory': // runs recorded before workflows (phase 3)
      return 'The workflow is invalid'
    case 'no_active_workflow':
    case 'no_active_factory':
      return 'No active workflow'
    default: return reason.replace(/[_:]/g, ' ').replace(/^./, (c) => c.toUpperCase())
  }
}

export function describeError(e: RunError): { title: string; message: string; step: string | null } {
  return { title: reasonTitle(e.reason), message: e.message, step: e.step }
}

// ---------------------------------------------------------------- step helpers

export const stepHash = (id: string) => `step-${id}`
export const stepIdFromHash = (hash: string): string | null => {
  const m = /^#?step-([0-9]{2,3}-[a-z0-9-]+)$/.exec(hash)
  return m ? m[1] : null
}
export const isInstant = (s: StepRecord) => s.node_type === 'start' || s.node_type === 'join' || s.node_type === 'end'
export const isActiveStatus = (s: StepStatus) => s === 'running'
/** A run parked at a User review is not live (nothing executes), but it is not finished either. */
export const isRunWaiting = (status: RunRecord['status']) => status === 'waiting'
export const isRunLive = (status: RunRecord['status']) => status === 'running' || status === 'queued'

/** Tabs available for a step, derived from the files it wrote. */
export type StepTab = 'output' | 'trace' | 'diff' | 'verdict' | 'result' | 'log' | 'prompt' | 'smoke' | 'context'
export function availableTabs(step: StepRecord): StepTab[] {
  const f = step.files
  const tabs: StepTab[] = []
  if (f.output) tabs.push('output')
  if (f.verdict) tabs.push('verdict')
  if (f.result) tabs.push('result')
  // a running agent streams its trace before the record lists the file (older runtimes set it only at the end)
  if (f.trace || (step.status === 'running' && step.node_type === 'agent')) tabs.push('trace')
  if (f.smoke) tabs.push('smoke')
  if (f.diff) tabs.push('diff')
  if (f.stdout || f.stderr) tabs.push('log')
  // #714: an agent step that sent a prompt has a Context tab (older runs show "No context data for this run")
  if (f.prompt && step.node_type === 'agent') tabs.push('context')
  if (f.prompt) tabs.push('prompt')
  return tabs
}

/** The initial tab for a step: the most informative one. */
export function defaultTab(step: StepRecord, tabs: StepTab[]): StepTab | null {
  const order: StepTab[] =
    step.status === 'running' ? ['trace', 'output'] : step.verdict ? ['verdict', 'output'] : step.node_type === 'check' ? ['result', 'log'] : step.files.smoke ? ['smoke'] : ['output', 'diff']
  return order.find((t) => tabs.includes(t)) ?? tabs[0] ?? null
}

// ---------------------------------------------------------------- outcome chips

export interface OutcomeChip {
  tone: 'pass' | 'fail' | 'done'
  /** "pass", "fail → Coder (1/3)" */
  text: string
}

/** Steps started from `step` (matched on `parents`, which may hold step ids or node ids). */
function childrenOf(step: StepRecord, steps: StepRecord[]): StepRecord[] {
  return steps.filter((s) => s.index > step.index && (s.parents.includes(step.id) || s.parents.includes(step.node_id)))
}

export function outcomeChip(step: StepRecord, steps: StepRecord[], graph: WorkflowGraph | null): OutcomeChip | null {
  if (!step.outcome || step.node_type === 'start' || step.node_type === 'end') return null
  if (step.status === 'running' || step.status === 'pending') return null
  const tone: OutcomeChip['tone'] = step.outcome === 'pass' || step.outcome === 'fail' ? step.outcome : 'done'
  if (step.outcome === 'done') return null // agents: the summary tells the story
  const kids = childrenOf(step, steps).filter((k) => k.via_edge)
  const first = kids[0]
  let text: string = step.outcome
  if (first) {
    text += ` → ${first.node_name}`
    if (kids.length > 1) text += ` +${kids.length - 1}`
    const edge: WorkflowEdge | undefined = graph?.edges.find((e) => e.id === first.via_edge)
    if (edge?.max_retries != null) {
      const n = steps.filter((s) => s.via_edge === edge.id && s.index <= first.index).length
      text += ` (${n}/${edge.max_retries})`
    }
  }
  return { tone, text }
}

/** "3 of 4 approved" for a join step. */
export function joinSummary(step: StepRecord, steps: StepRecord[]): string | null {
  if (step.node_type !== 'join') return null
  const parents = steps.filter((s) => step.parents.includes(s.id) || (step.parents.includes(s.node_id) && s.index < step.index))
  if (parents.length === 0) return null
  const approved = parents.filter((s) => s.verdict === 'approve' || (s.verdict == null && s.status === 'succeeded')).length
  return `${approved} of ${parents.length} approved`
}

// ---------------------------------------------------------------- timeline rows + gantt

export type GroupPos = 'only' | 'first' | 'mid' | 'last'
export interface TimelineRow {
  step: StepRecord
  chip: OutcomeChip | null
  joinText: string | null
  groupPos: GroupPos
  groupSize: number
  /** percentages of the axis */
  left: number
  width: number
  running: boolean
}
export interface AxisTick { pct: number; label: string }
export interface Timeline { rows: TimelineRow[]; axis: AxisTick[]; totalMs: number }

const TICK_STEPS_S = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200]

export function fmtTick(sec: number): string {
  if (sec === 0) return '0'
  if (sec < 60) return `${sec}s`
  if (sec < 3600) return sec % 60 === 0 ? `${sec / 60}m` : `${Math.floor(sec / 60)}m${sec % 60}s`
  return sec % 3600 === 0 ? `${sec / 3600}h` : `${Math.floor(sec / 3600)}h${Math.round((sec % 3600) / 60)}m`
}

export function axisTicks(totalMs: number): AxisTick[] {
  const totalS = totalMs / 1000
  const step = TICK_STEPS_S.find((s) => totalS / s <= 6) ?? 7200
  const ticks: AxisTick[] = []
  for (let t = 0; t <= totalS; t += step) ticks.push({ pct: (t / totalS) * 100, label: fmtTick(t) })
  return ticks
}

const ms = (iso: string | null | undefined) => (iso ? Date.parse(iso) : NaN)

export function runAxisStart(r: RunRecord): number {
  const candidates = [ms(r.started_at), ...r.steps.map((s) => ms(s.started_at))].filter((n) => !Number.isNaN(n))
  return candidates.length ? Math.min(...candidates) : ms(r.created_at)
}

export function buildTimeline(detail: RunDetail, now: number): Timeline {
  const r = detail.record
  const t0 = runAxisStart(r)
  const live = r.status === 'running'
  const stepEnds = r.steps.map((s) => ms(s.finished_at)).filter((n) => !Number.isNaN(n))
  const end = r.finished_at ? ms(r.finished_at) : live ? now : stepEnds.length ? Math.max(...stepEnds) : t0
  const total = Math.max(1000, end - t0)
  const steps = r.steps

  const rows: TimelineRow[] = steps.map((step, i) => {
    const g = step.group
    const prevSame = g != null && steps[i - 1]?.group === g
    const nextSame = g != null && steps[i + 1]?.group === g
    let size = 1
    if (g != null) {
      let a = i
      while (a > 0 && steps[a - 1].group === g) a--
      let b = i
      while (b < steps.length - 1 && steps[b + 1].group === g) b++
      size = b - a + 1
    }
    const groupPos: GroupPos = size < 2 ? 'only' : !prevSame ? 'first' : nextSame ? 'mid' : 'last'
    const s0 = Number.isNaN(ms(step.started_at)) ? t0 : ms(step.started_at)
    const running = step.status === 'running'
    const s1 = !Number.isNaN(ms(step.finished_at)) ? ms(step.finished_at) : running ? now : s0
    const left = Math.min(100, Math.max(0, ((s0 - t0) / total) * 100))
    const width = Math.min(100 - left, Math.max(0.6, ((s1 - s0) / total) * 100))
    return {
      step, chip: outcomeChip(step, steps, detail.workflow), joinText: joinSummary(step, steps),
      groupPos, groupSize: size, left, width, running,
    }
  })
  return { rows, axis: axisTicks(total), totalMs: total }
}

// ---------------------------------------------------------------- default expansion

export function defaultExpanded(r: RunRecord): string[] {
  const running = r.steps.filter((s) => s.status === 'running')
  if (running.length) return [running[running.length - 1].id]
  const waiting = r.steps.filter((s) => s.status === 'waiting')
  if (waiting.length) return [waiting[waiting.length - 1].id]
  if (r.status === 'failed' || r.status === 'cancelled') {
    const byErr = r.error?.step ? r.steps.find((s) => s.id === r.error?.step) : undefined
    if (byErr) return [byErr.id]
    const failed = [...r.steps].reverse().find((s) => s.status === 'failed')
    if (failed) return [failed.id]
  }
  return []
}

// ---------------------------------------------------------------- flow strip

export type ChipState = 'pending' | 'running' | 'waiting' | 'done' | 'failed' | 'warn' | 'skipped'
export interface FlowNode { nodeId: string; name: string; type: StepNodeType; state: ChipState; stepId: string | null; role?: string | null }
export interface FlowColumn { id: string; title: string; group: boolean; nodes: FlowNode[] }

function nodeState(latest: StepRecord | undefined): ChipState {
  if (!latest) return 'pending'
  switch (latest.status) {
    case 'running': return 'running'
    case 'waiting': return 'waiting'
    case 'failed': case 'cancelled': case 'interrupted': return 'failed'
    case 'succeeded':
      if (latest.outcome === 'fail') return 'failed'
      if (latest.verdict === 'request_changes') return 'warn'
      return 'done'
    default: return 'pending'
  }
}

/** Detours a run may never take (research rounds, user reviews): shown in the strip only once the run reached them. */
const DETOURS = new Set<StepNodeType>(['research', 'review'])

export function buildFlow(columns: BoardColumn[], steps: StepRecord[], graph: WorkflowGraph | null): FlowColumn[] {
  const nodeById = new Map<string, WorkflowNode>((graph?.nodes ?? []).map((n) => [n.id, n]))
  const latest = new Map<string, StepRecord>()
  // a Repair step shares its check's node id but is not the check: it must not shadow the check's state
  for (const s of steps) if (s.node_type !== 'repair') latest.set(s.node_id, s)
  return columns
    .filter((c) => c.kind === 'node' || c.kind === 'group' || c.kind === 'review')
    .map((c) => ({
      id: c.id,
      title: c.title,
      group: c.kind === 'group',
      nodes: c.node_ids
        .map((id): FlowNode => {
          const n = nodeById.get(id)
          const l = latest.get(id)
          return {
            nodeId: id,
            name: n?.name ?? l?.node_name ?? id,
            type: n?.type ?? l?.node_type ?? c.node_type ?? 'agent',
            state: nodeState(l),
            stepId: l?.id ?? null,
            role: l?.role ?? null,
          }
        })
        .filter((n) => n.stepId !== null || !DETOURS.has(n.type)),
    }))
    .filter((c) => c.nodes.length > 0)
}

/** What a rerun of the reviews will cost about: the latest reviewer step per node of the run, summed.
 * null when the run has no reviewer step (nothing to base an estimate on). */
export function estimateRerunCost(r: RunRecord): number | null {
  const latest = new Map<string, StepRecord>()
  for (const s of [...r.steps].sort((a, b) => a.index - b.index)) {
    if (s.node_type === 'agent' && s.role === 'reviewer' && (s.status === 'succeeded' || s.status === 'failed')) latest.set(s.node_id, s)
  }
  if (latest.size === 0) return null
  return [...latest.values()].reduce((sum, s) => sum + s.cost_usd, 0)
}

/** The group node of parallel steps: "5 reviewers · 2 asked for changes", the worst state, and the step to jump to. */
export function groupSummary(column: FlowColumn): { label: string; state: ChipState; target: string | null } {
  const nodes = column.nodes
  const reviewers = nodes.some((n) => n.role === 'reviewer') || /review/i.test(column.title)
  const asked = nodes.filter((n) => n.state === 'warn').length
  const label = `${nodes.length} ${reviewers ? (nodes.length === 1 ? 'reviewer' : 'reviewers') : nodes.length === 1 ? 'step' : 'steps'}`
    + (asked ? ` · ${asked} asked for changes` : '')
  const states = nodes.map((n) => n.state)
  const state = (['failed', 'waiting', 'running', 'warn', 'pending'] as ChipState[]).find((x) => states.includes(x)) ?? 'done'
  const target = [...nodes].reverse().find((n) => n.stepId)?.stepId ?? null
  return { label, state, target }
}

/** One sentence a newcomer can read first: what this run did, or where it stands.
 * `withStory`: the run story already tells how the run went and ended, so only the lead-in lines are kept. */
export function outcomeLine(r: RunRecord, withStory = false): string | null {
  const parts: string[] = []
  if (r.resume_of) parts.push(`Resumed run ${r.resume_of.seq}${r.resume_of.from_step ? ` from step ${r.resume_of.from_step}` : ''}; earlier steps were reused.`)
  if (r.kind === 'review') parts.push('Reran only the reviews on the PR branch as it was; nothing was changed or pushed.')
  if (r.kind === 'feedback' && r.feedback) parts.push(`Addressing the review from @${r.feedback.reviewer} on PR #${r.feedback.pr_number}.`)
  const loops = Object.values(r.retries).reduce((n, x) => n + x, 0)
  const loopText = loops ? `, ${loops} fix loop${loops === 1 ? '' : 's'}` : ''
  const steps = r.steps.filter((s) => s.node_type === 'agent' || s.node_type === 'check' || s.node_type === 'research').length
  if (withStory && r.kind !== 'explore') {
    // the story covers how the run went and how it ended
  } else if (r.status === 'succeeded') {
    const end = [...r.steps].reverse().find((s) => s.node_type === 'end')
    const what = end?.summary ? end.summary.charAt(0).toUpperCase() + end.summary.slice(1) : 'Finished'
    parts.push(r.kind === 'explore' ? 'Explored the repository and created an inactive workflow.' : `${what} after ${steps} step${steps === 1 ? '' : 's'}${loopText}.`)
  } else if (r.status === 'waiting') {
    parts.push('Paused: the run continues as soon as the question is answered, on GitHub or here.')
  } else if (r.status === 'interrupted') {
    parts.push('The runtime stopped while this run was in progress; it continues from where it stopped when the runtime starts again.')
  } else if (r.status === 'running' && loops) {
    parts.push(`${loops} fix loop${loops === 1 ? '' : 's'} so far.`)
  }
  return parts.length ? parts.join(' ') : null
}

// ---------------------------------------------------------------- merge as a stage of the run

export type MergeTone = 'ok' | 'warn' | 'fail' | 'info' | 'muted'
export interface MergeHeaderState {
  /** the status text: "Succeeded · merging", "Merged", … */
  label: string
  tone: MergeTone
  kind: 'merged' | 'merging' | 'review' | 'failed' | 'other'
  /** the one-line summary of a failed merge */
  summary: string | null
  /** the task's card, when the board has it (Retry merge needs its number and `merge_state`) */
  card: BoardCard | null
}

type BoardLike = Pick<Board, 'merge_enabled' | 'prod_verify' | 'cards'> | null | undefined

/** The merge state of a succeeded run with a PR. null = merging is off for the board, the run has no PR, or the run is not
 * finished: the header looks as it did before the merge was part of the run. */
export function mergeHeaderState(r: RunRecord, stages: MergeStageRecord[] | undefined, board: BoardLike): MergeHeaderState | null {
  if (!board?.merge_enabled || !r.pr || r.status !== 'succeeded' || r.kind !== 'issue') return null
  const number = Number(r.ticket)
  const found = board.cards.find((c) => c.number === number)
  // the card shows the task's latest run; another run of the task reads its own stages
  const card = found && (!found.run || found.run.seq === r.seq) ? found : null
  const last = stages?.length ? stages.reduce((a, b) => (b.n > a.n ? b : a)) : null
  const merged: MergeHeaderState = { label: 'Merged', tone: 'ok', kind: 'merged', summary: null, card }
  if (r.pr.state === 'merged' || card?.merge_state === 'merged') return merged
  const failedSummary = (stage: MergeStageRecord | null) => card?.merge_summary || stage?.summary || null
  if (card?.merge_state) {
    const st = card.merge_state
    if (st === 'merging') return { label: mergeBadge({ ...card, merge_state: st }).label.startsWith('Queued') ? 'Succeeded · queued' : 'Succeeded · merging', tone: 'info', kind: 'merging', summary: null, card }
    if (st === 'needs_review') return { label: 'Succeeded · needs your review', tone: 'warn', kind: 'review', summary: null, card }
    if (st === 'merge_failed' || st === 'sha_mismatch') return { label: 'Succeeded · merge failed', tone: 'fail', kind: 'failed', summary: failedSummary(last), card }
    const m = MERGE_OUTCOME[st]
    return { label: `Succeeded · ${m.label.charAt(0).toLowerCase()}${m.label.slice(1)}`, tone: m.tone, kind: 'other', summary: null, card }
  }
  if (last) {
    if (last.status === 'running') return { label: 'Succeeded · merging', tone: 'info', kind: 'merging', summary: null, card }
    if (last.status === 'succeeded') return merged
    if (last.waiting) return { label: 'Succeeded · waiting for CI', tone: 'warn', kind: 'other', summary: null, card }
    return { label: 'Succeeded · merge failed', tone: 'fail', kind: 'failed', summary: failedSummary(last), card }
  }
  return null
}

export interface StageNode {
  id: 'merge' | 'verify'; name: string; state: ChipState; stateLabel: string
  /** false = there is nothing to open yet (no verify run): the chip is muted and a click does nothing */
  canOpen?: boolean
}

/** The Merge and Prod verify stages after Done: Merge when the board merges, Prod verify when the workflow has one. */
export function buildMergeStages(r: RunRecord, merge: MergeHeaderState | null, board: BoardLike): StageNode[] {
  if (!board?.merge_enabled || r.kind !== 'issue' || r.status === 'failed' || r.status === 'cancelled') return []
  const out: StageNode[] = []
  const finished = r.status === 'succeeded'
  let state: ChipState = 'pending'
  let label = 'waiting'
  if (finished && !r.pr) { state = 'skipped'; label = 'not needed' }
  else if (merge) {
    switch (merge.kind) {
      case 'merged': state = 'done'; label = 'done'; break
      case 'merging': state = 'running'; label = 'running'; break
      case 'failed': state = 'failed'; label = 'failed'; break
      case 'review': state = 'waiting'; label = 'needs your review'; break
      default: state = 'warn'; label = merge.label.replace('Succeeded · ', '')
    }
  }
  out.push({ id: 'merge', name: 'Merge', state, stateLabel: label })
  if (board.prod_verify) {
    const number = Number(r.ticket)
    const v = board.cards.find((c) => c.number === number)?.verify ?? null
    let vs: ChipState = 'pending'
    let vl = 'waiting'
    if (state === 'skipped') { vs = 'skipped'; vl = 'not needed' }
    else if (v) {
      if (v.status === 'running' || v.status === 'queued') { vs = 'running'; vl = 'running' }
      else if (v.status === 'waiting') { vs = 'waiting'; vl = 'waiting for your approval' }
      else if (v.status === 'succeeded') { vs = 'done'; vl = 'done' }
      else { vs = 'failed'; vl = 'failed' }
    }
    out.push({ id: 'verify', name: 'Prod verify', state: vs, stateLabel: vl })
  }
  return out
}

// ---------------------------------------------------------------- research

/** Agents of a research step: from the step record, topped up from research.json (questions that never started). */
export function researchAgents(step: StepRecord, items: ResearchItem[] | null | undefined): ResearchAgentRecord[] {
  const byIndex = new Map<number, ResearchAgentRecord>((step.agents ?? []).map((a) => [a.index, a]))
  for (const it of items ?? []) {
    if (byIndex.has(it.index)) continue
    byIndex.set(it.index, {
      index: it.index, question: it.question, status: it.finding ? 'succeeded' : 'pending', model: null, effort: null, started_at: null,
      finished_at: null, duration_ms: null, cost_usd: 0, tokens: { input: 0, output: 0, cache_read: 0, cache_write: 0 }, num_turns: null,
      summary: '', error: null, dir: `agents/${String(it.index).padStart(2, '0')}`, sources: it.finding?.sources.length ?? 0,
    })
  }
  return [...byIndex.values()].sort((a, b) => a.index - b.index)
}


// ---------------------------------------------------------------- Coder tip (#827)

/** `opus` / `sonnet` for a model id that contains it, else the id as it is. */
export function modelFamily(model: string): string {
  const m = model.toLowerCase()
  return m.includes('opus') ? 'opus' : m.includes('sonnet') ? 'sonnet' : model
}

/** "Tip: opus · high, ran: sonnet · high (raised by the tip)"; without "ran" until a Coder step has a model or effort. */
export function formatCoderTip(tip: CoderTip, ran?: Pick<StepRecord, 'model' | 'effort'> | null, applied?: TipEffortRecord | null, appliedModel?: TipModelRecord | null): string {
  const base = `Tip: ${tip.model} · ${tip.effort}`
  const parts = ran ? [ran.model ? modelFamily(ran.model) : null, ran.effort ?? null].filter(Boolean) : []
  if (parts.length === 0) return base
  const notes = [...new Set([effortNote(applied), modelNote(appliedModel)].filter(Boolean))]
  return `${base}, ran: ${parts.join(' · ')}${notes.length ? ` (${notes.join('; ')})` : ''}`
}

function effortNote(applied?: TipEffortRecord | null): string | null {
  if (applied?.own_setting) return 'your setting'
  if (applied?.hard && applied.group === 'low') return 'low effort: left out of the comparison'
  if (applied?.hard && applied.mode === 'compare' && applied.group === 'medium') return `compare: stays on ${applied.to ?? 'medium'}`
  if (applied?.hard && applied.from !== applied.to && applied.reason.startsWith('raised')) return 'raised by the tip'
  return null
}

/** #1350: why the Coder ran on this model. */
function modelNote(applied?: TipModelRecord | null): string | null {
  if (!applied) return null
  if (applied.own_setting) return 'your setting'
  if (applied.hard && applied.mode === 'compare' && applied.group === 'sonnet') return 'compare: stays on Sonnet'
  if (applied.hard && applied.group === 'opus' && applied.reason.startsWith('raised')) return 'raised by the tip'
  return null
}

/** #1382: "ran: opus · high (comparison)" for the Planner step; null without a `planner_boost` record (the setting was off). */
export function formatPlannerBoost(boost: PlannerBoostRecord | null | undefined, step: Pick<StepRecord, 'model' | 'effort'>): string | null {
  if (!boost) return null
  const model = step.model ?? boost.to.model
  const effort = step.effort ?? boost.to.effort
  const ran = [model ? modelFamily(model) : null, effort].filter(Boolean).join(' · ') || 'default'
  const note = boost.group === 'own_setting' ? 'your setting'
    : boost.group === 'stays' ? `comparison: stays on ${boost.from.model ? modelFamily(boost.from.model) : 'default'} · ${boost.from.effort ?? 'default'}`
      : boost.mode === 'compare' ? 'comparison' : 'stronger Planner'
  return `ran: ${ran} (${note})`
}

/** The last Coder step that has a model or an effort. */
export function lastCoderRun(steps: StepRecord[]): StepRecord | null {
  return steps.filter((s) => s.role === 'coder' && (s.model || s.effort)).sort((a, b) => a.index - b.index).at(-1) ?? null
}
