import type { Postmortem, TipReport, TipVerdictRow } from '@/lib/api/types'
import { makeEffortComparison } from './fixtures'

/** #1309: made-up verdict rows, a post-mortem and a report for the tip post-mortem tests. */
export function makeTipRow(over: Partial<TipVerdictRow> = {}): TipVerdictRow {
  return {
    ref: '12/1', ticket: '12', seq: 1, title: 'Rework the queue', started_at: '2026-12-20T10:00:00+00:00',
    tip: 'sonnet · medium', why: 'local change in one file', hard: false, ran: 'sonnet · medium', status: 'succeeded',
    rounds: [
      { n: 1, kind: 'base', text: 'the first round', counts: true },
      { n: 2, kind: 'check', text: 'Run tests: the test check failed', counts: true },
      { n: 3, kind: 'flaky', text: 'Run tests: a known flaky test', counts: false },
    ],
    counted_rounds: 2, rule_verdict: 'right', reason: 'The tip was easy and the Coder needed 2 rounds.', correction: null, verdict: 'right', rule_ids: [],
    ...over,
  }
}

export function makePostmortem(over: Partial<Postmortem> = {}): Postmortem {
  return {
    id: 'abcdef0123', from: '2026-12-01T00:00:00Z', to: '2026-12-22T00:00:00Z', created_at: '2026-12-22T09:00:00+00:00',
    estimate_usd: 0.12, cost_usd: 0.07, answer_1: 'Not enough runs yet: hard on high has 3 and hard on medium has 5; at least 20 in each are needed.',
    enough: false,
    patterns: [{ text: 'Easy tips with failing checks', verdict: 'too_low', tickets: ['1/1', '2/1', '3/1'] }],
    dropped_patterns: 2, dropped_rules: 1,
    rules: [{ text: 'Call it hard when a check keeps failing', pattern: 'Easy tips with failing checks', wrong_tickets: ['1/1', '2/1'], right_tickets: ['5/1'], covers_wrong: 2, total_wrong: 5, would_flip: 1, state: 'proposed' }],
    next: 'longer', next_text: 'Compare for longer: there is not enough to decide.', runs: 8,
    ...over,
  }
}

export function makeTipReport(over: Partial<TipReport> = {}): TipReport {
  return {
    from: '2026-12-01T00:00:00Z', to: '2026-12-22T00:00:00Z', rows: [makeTipRow()],
    counts: { too_low: 0, too_high: 0, right: 1, cant_tell: 0 }, comparison: makeEffortComparison(), estimate_usd: 0.12, running: false,
    rules: [], rule_effects: [], postmortems: [], ...over,
  }
}
