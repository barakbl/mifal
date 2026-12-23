import { describe, expect, it } from 'vitest'
import { buildFailedRun, buildRun, at } from '../fixtures'
import {
  availableTabs, axisTicks, buildFlow, buildTimeline, defaultExpanded, defaultTab, describeError, outcomeChip, reasonTitle,
  estimateRerunCost, formatCoderTip, formatPlannerBoost, lastCoderRun, outcomeLine, stepHash, stepIdFromHash, mergeHeaderState, groupSummary,
} from './model'

const run = buildRun()
const steps = run.record.steps
const byId = (id: string) => steps.find((s) => s.id === id)!

describe('reasonTitle', () => {
  it.each([
    ['retries_exhausted', 'Retries exhausted'],
    ['limit:run_cost', 'Run cost limit reached'],
    ['limit:agent_timeout', 'Agent time limit reached'],
    ['limit:something_new', 'something new limit reached'],
    ['no_changes', 'The agents made no changes'],
    ['cancelled', 'Cancelled'],
    ['weird_thing', 'Weird thing'],
  ])('%s -> %s', (reason, title) => expect(reasonTitle(reason)).toBe(title))

  it('describeError keeps message and step', () => {
    expect(describeError({ reason: 'git_error', message: 'push rejected', step: '13-end' })).toEqual({ title: 'Git operation failed', message: 'push rejected', step: '13-end' })
  })
})

describe('step hash', () => {
  it('round-trips', () => {
    expect(stepHash('04-coder')).toBe('step-04-coder')
    expect(stepIdFromHash('#step-04-coder')).toBe('04-coder')
    expect(stepIdFromHash('#nope')).toBeNull()
  })
})

describe('outcomeChip', () => {
  it('shows the failing edge with a retry counter', () => {
    const chip = outcomeChip(byId('04-run-tests'), steps, run.workflow)
    expect(chip).toEqual({ tone: 'fail', text: 'fail → Coder (1/3)' })
  })
  it('shows pass → next node', () => {
    expect(outcomeChip(byId('06-run-tests'), steps, run.workflow)).toEqual({ tone: 'pass', text: 'pass → Lint' })
  })
  it('join fail points back to the coder', () => {
    expect(outcomeChip(byId('12-all-reviews'), steps, run.workflow)?.text).toBe('fail → Coder (1/3)')
  })
  it('has no chip for agents, running steps or start', () => {
    expect(outcomeChip(byId('03-coder'), steps, run.workflow)).toBeNull()
    expect(outcomeChip(byId('13-coder'), steps, run.workflow)).toBeNull()
    expect(outcomeChip(byId('01-start'), steps, run.workflow)).toBeNull()
  })
})

describe('buildTimeline', () => {
  const now = Date.parse(at(380))
  const tl = buildTimeline(run, now)
  it('keeps step order', () => {
    expect(tl.rows.map((r) => r.step.index)).toEqual(steps.map((s) => s.index))
  })
  it('marks the four parallel reviewers as one group', () => {
    const g = tl.rows.filter((r) => r.groupPos !== 'only')
    expect(g.map((r) => r.step.node_id)).toEqual(['r-sec', 'r-arch', 'r-test', 'r-style'])
    expect(g.map((r) => r.groupPos)).toEqual(['first', 'mid', 'mid', 'last'])
    expect(g.every((r) => r.groupSize === 4)).toBe(true)
  })
  it('positions overlapping bars on the same axis', () => {
    const [a, b] = tl.rows.filter((r) => r.groupPos !== 'only')
    expect(a.left).toBeCloseTo(b.left, 0)
    expect(a.left + a.width).toBeGreaterThan(b.left)
    for (const r of tl.rows) {
      expect(r.left).toBeGreaterThanOrEqual(0)
      expect(r.left + r.width).toBeLessThanOrEqual(100.0001)
    }
  })
  it('grows the running bar as time passes', () => {
    const w1 = buildTimeline(run, Date.parse(at(380))).rows.at(-1)!
    const w2 = buildTimeline(run, Date.parse(at(420))).rows.at(-1)!
    expect(w1.running).toBe(true)
    expect(w2.width * buildTimeline(run, Date.parse(at(420))).totalMs).toBeGreaterThan(w1.width * tl.totalMs)
  })
  it('summarises the join', () => {
    expect(tl.rows.find((r) => r.step.node_type === 'join')?.joinText).toBe('3 of 4 approved')
  })
  it('axis ticks start at 0 and are monotonic', () => {
    expect(tl.axis[0]).toEqual({ pct: 0, label: '0' })
    expect(axisTicks(400_000).length).toBeLessThanOrEqual(8)
  })
})

describe('defaultExpanded', () => {
  it('expands the running step', () => expect(defaultExpanded(run.record)).toEqual(['13-coder']))
  it('expands the failed step on failed runs', () => expect(defaultExpanded(buildFailedRun().record)).toEqual(['13-coder']))
  it('expands nothing for a clean finished run', () => {
    expect(defaultExpanded(buildRun({ status: 'succeeded' }, steps.map((s) => ({ ...s, status: 'succeeded' as const }))).record)).toEqual([])
  })
})

describe('tabs', () => {
  it('lists only tabs whose files exist', () => {
    expect(availableTabs(byId('04-run-tests'))).toEqual(['result', 'log'])
    expect(availableTabs(byId('08-security-review'))).toEqual(['output', 'verdict', 'trace', 'context', 'prompt'])
    expect(availableTabs(byId('01-start'))).toEqual([])
  })
  it('picks a sensible default', () => {
    const t = (id: string) => defaultTab(byId(id), availableTabs(byId(id)))
    expect(t('13-coder')).toBe('trace')
    expect(t('08-security-review')).toBe('verdict')
    expect(t('04-run-tests')).toBe('result')
    expect(t('03-coder')).toBe('output')
  })
})

describe('buildFlow', () => {
  const flow = buildFlow(run.columns, steps, run.workflow)
  it('drops board-only columns and keeps order', () => {
    expect(flow.map((c) => c.title)).toEqual(['Planner', 'Coder', 'Run tests', 'Lint', 'All reviews · 4'])
  })
  it('uses the latest step of each node for its state', () => {
    const st = (n: string) => flow.flatMap((c) => c.nodes).find((x) => x.nodeId === n)!.state
    expect(st('coder')).toBe('running')
    expect(st('tests')).toBe('done')
    expect(st('r-arch')).toBe('warn')
    expect(st('r-sec')).toBe('done')
    expect(flow[4].group).toBe(true)
    expect(flow[4].nodes).toHaveLength(4)
  })
  it('marks pending nodes and failures', () => {
    const early = buildFlow(run.columns, steps.slice(0, 4), run.workflow)
    expect(early.flatMap((c) => c.nodes).find((n) => n.nodeId === 'lint')!.state).toBe('pending')
    expect(early.flatMap((c) => c.nodes).find((n) => n.nodeId === 'tests')!.state).toBe('failed')
  })
  it('shows research and review detours only once the run reached them', () => {
    const cols = [
      ...run.columns,
      { id: 'node:res', kind: 'node' as const, title: 'Research', node_ids: ['res'], node_type: 'research' as const, count: 0 },
      { id: 'review', kind: 'review' as const, title: 'Review', node_ids: ['ask', 'verify'], node_type: 'review' as const, count: 0 },
    ]
    const titles = (f: ReturnType<typeof buildFlow>) => f.map((c) => c.title)
    expect(titles(buildFlow(cols, steps, run.workflow))).not.toContain('Research')
    expect(titles(buildFlow(cols, steps, run.workflow))).not.toContain('Review')
    const asked = { ...steps[0], id: '09-ask', node_id: 'ask', node_type: 'review' as const, node_name: 'Planner questions', status: 'waiting' as const }
    const review = buildFlow(cols, [...steps, asked], run.workflow).find((c) => c.id === 'review')!
    expect(review.nodes.map((n) => [n.name, n.state])).toEqual([['Planner questions', 'waiting']])
  })
})

describe('QA regressions', () => {
  it('a running agent step offers its live trace even before the record lists the file', () => {
    const running = { ...byId(steps.find((x) => x.status === 'running')!.id), files: { ...steps[0].files, trace: null, prompt: null, output: null } }
    if (running.node_type === 'agent') expect(availableTabs(running)).toContain('trace')
  })

  it('outcomeLine summarises succeeded, resumed and interrupted runs', () => {
    const r = run.record
    const end = { ...r.steps[0], id: '20-done', index: 20, node_type: 'end' as const, status: 'succeeded' as const, summary: 'opened PR #13' }
    const ok = { ...r, status: 'succeeded' as const, retries: { e_fail: 1 }, steps: [...r.steps, end], resume_of: null }
    expect(outcomeLine(ok)).toMatch(/^Opened PR #13 after \d+ steps, 1 fix loop\.$/)
    expect(outcomeLine({ ...ok, resume_of: { ticket: '42', seq: 1, from_step: '07-coder' } })).toMatch(/^Resumed run 1 from step 07-coder/)
    expect(outcomeLine({ ...r, status: 'interrupted' as const, retries: {} })).toMatch(/runtime stopped/)
  })
})

describe('estimateRerunCost', () => {
  it('sums the latest step of every reviewer node', () => {
    expect(estimateRerunCost(run.record)).toBeCloseTo(0.48, 5) // four reviewers at $0.12
  })
  it('counts a reviewer that ran twice once (its latest step)', () => {
    const first = byId('08-security-review')
    const again = { ...first, id: '14-security-review', index: 14, cost_usd: 0.3 }
    expect(estimateRerunCost(buildRun({}, [...steps, again]).record)).toBeCloseTo(0.12 * 3 + 0.3, 5)
  })
  it('is null without a reviewer step', () => {
    expect(estimateRerunCost(buildRun({}, steps.filter((s) => s.role !== 'reviewer')).record)).toBeNull()
  })
})

describe('outcomeLine of a review rerun', () => {
  it('says only the reviews ran', () => {
    expect(outcomeLine(buildRun({ kind: 'review', status: 'running' }).record)).toMatch(/Reran only the reviews/)
  })
})

describe('merge as a stage of the run', () => {
  const ok = buildRun({ status: 'succeeded', pr: { number: 9, url: 'u' } } as never).record
  const on = { merge_enabled: true, prod_verify: false, cards: [] } as never

  it('mergeHeaderState is null with merging off, no PR or an unfinished run', () => {
    expect(mergeHeaderState(ok, [], { ...(on as object), merge_enabled: false } as never)).toBeNull()
    expect(mergeHeaderState({ ...ok, pr: null }, [], on)).toBeNull()
    expect(mergeHeaderState({ ...ok, status: 'running' }, [], on)).toBeNull()
    expect(mergeHeaderState(ok, undefined, on)).toBeNull() // an old record: nothing known about the merge
  })

  it('mergeHeaderState follows the card, and a card of another run is ignored', () => {
    const card = (seq: number) => ({ cards: [{ number: 42, merge_state: 'merge_failed', merge_summary: 'S', run: { seq } }], merge_enabled: true }) as never
    expect(mergeHeaderState(ok, [], card(ok.seq))).toMatchObject({ label: 'Succeeded · merge failed', summary: 'S', kind: 'failed' })
    expect(mergeHeaderState(ok, [], card(ok.seq + 1))).toBeNull()
  })

  it('groupSummary counts reviewers that asked for changes', () => {
    const node = (id: string, state: 'done' | 'warn') => ({ nodeId: id, name: id, type: 'agent' as const, state, stepId: id, role: 'reviewer' })
    const col = { id: 'g', title: 'Reviews', group: true, nodes: [node('a', 'done'), node('b', 'warn'), node('c', 'warn')] }
    expect(groupSummary(col)).toMatchObject({ label: '3 reviewers · 2 asked for changes', state: 'warn', target: 'c' })
  })

  it('outcomeLine keeps only the lead-in lines when a story is shown', () => {
    expect(outcomeLine(ok, true)).toBeNull()
    expect(outcomeLine({ ...ok, resume_of: { ticket: '42', seq: 1, from_step: null } }, true)).toMatch(/^Resumed run 1/)
  })
})

describe('formatCoderTip', () => {
  const tip = { model: 'opus', effort: 'high', why: 'state machine' } as const
  it('shows the tip and what ran', () => {
    expect(formatCoderTip(tip, { model: 'claude-sonnet-5-5', effort: 'medium' })).toBe('Tip: opus · high, ran: sonnet · medium')
  })
  it('leaves out "ran" until the Coder has a model or effort', () => {
    expect(formatCoderTip(tip)).toBe('Tip: opus · high')
    expect(formatCoderTip(tip, { model: null, effort: null })).toBe('Tip: opus · high')
  })
  it('says when the ticket own setting or low effort left the run out (#1326)', () => {
    const ran = { model: 'claude-sonnet-5-5', effort: 'low' } as const
    const rec = { mode: 'on', hard: true, group: 'low', from: 'medium', to: 'low', reason: 'r' } as const
    expect(formatCoderTip(tip, ran, { ...rec, own_setting: true })).toBe('Tip: opus · high, ran: sonnet · low (your setting)')
    expect(formatCoderTip(tip, ran, rec)).toBe('Tip: opus · high, ran: sonnet · low (low effort: left out of the comparison)')
  })
  it('says when the tip raised the effort, or the ticket stayed in compare (#1308)', () => {
    const ran = { model: 'claude-sonnet-5-5', effort: 'high' } as const
    const raised = { mode: 'on', hard: true, group: 'high', from: 'medium', to: 'high', reason: 'raised to high by the tip' } as const
    expect(formatCoderTip(tip, ran, raised)).toBe('Tip: opus · high, ran: sonnet · high (raised by the tip)')
    const stays = { mode: 'compare', hard: true, group: 'medium', from: 'medium', to: 'medium', reason: 'compare: stays on medium' } as const
    expect(formatCoderTip(tip, { model: 'claude-sonnet-5-5', effort: 'medium' }, stays)).toBe('Tip: opus · high, ran: sonnet · medium (compare: stays on medium)')
    expect(formatCoderTip(tip, ran, { ...raised, reason: 'already at high', from: 'high' })).toBe('Tip: opus · high, ran: sonnet · high')
  })
  it('says why the Coder ran on this model (#1350)', () => {
    const ran = { model: 'claude-opus-5-5', effort: 'high' } as const
    const raised = { mode: 'on', hard: true, group: 'opus', from: 'claude-sonnet-5-5', to: 'claude-opus-5-5', reason: 'raised to opus by the tip' } as const
    expect(formatCoderTip(tip, ran, null, raised)).toBe('Tip: opus · high, ran: opus · high (raised by the tip)')
    const stays = { mode: 'compare', hard: true, group: 'sonnet', from: 'claude-sonnet-5-5', to: 'claude-sonnet-5-5', reason: 'compare: stays on sonnet' } as const
    expect(formatCoderTip(tip, { model: 'claude-sonnet-5-5', effort: 'high' }, null, stays)).toBe('Tip: opus · high, ran: sonnet · high (compare: stays on Sonnet)')
    expect(formatCoderTip(tip, ran, null, { ...raised, own_setting: true })).toBe('Tip: opus · high, ran: opus · high (your setting)')
    const effortRaised = { mode: 'on', hard: true, group: 'high', from: 'medium', to: 'high', reason: 'raised to high by the tip' } as const
    expect(formatCoderTip(tip, ran, effortRaised, raised)).toBe('Tip: opus · high, ran: opus · high (raised by the tip)')
  })
  it('picks the last Coder step that ran', () => {
    expect(lastCoderRun(steps.filter((s) => s.role !== 'coder'))).toBeNull()
  })
})

describe('formatPlannerBoost', () => {
  const to = { model: 'claude-opus-5-6', effort: 'high' as const }
  const from = { model: 'claude-sonnet-5-6', effort: 'medium' as const }
  const rec = (over: object) => ({ mode: 'compare' as const, group: 'boosted' as const, from, to, reason: 'r', ...over })

  it('says what the Planner ran with and why', () => {
    expect(formatPlannerBoost(rec({}), to)).toBe('ran: opus · high (comparison)')
    expect(formatPlannerBoost(rec({ mode: 'on' }), to)).toBe('ran: opus · high (stronger Planner)')
    expect(formatPlannerBoost(rec({ group: 'stays', to: from }), from)).toBe('ran: sonnet · medium (comparison: stays on sonnet · medium)')
    expect(formatPlannerBoost(rec({ group: 'own_setting' }), to)).toBe('ran: opus · high (your setting)')
  })

  it('falls back to the record before the step has a model, and says nothing without a record', () => {
    expect(formatPlannerBoost(rec({}), { model: null, effort: null })).toBe('ran: opus · high (comparison)')
    expect(formatPlannerBoost(null, to)).toBeNull()
    expect(formatPlannerBoost(undefined, to)).toBeNull()
  })
})
