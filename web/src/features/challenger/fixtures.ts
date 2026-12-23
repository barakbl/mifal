// Demo data for the tests and the screenshot specs: the numbers of mifal's own runs from 22 Nov to 20 Dec 2026
// (919 runs), the same cards the design's demo shows (docs/design/1197-*/demo/data.js).
import type { Challenge, ChallengeBudget, ChallengeEvidence } from '@/lib/api/types'

const ev = (type: string, ref: string, fact: string): ChallengeEvidence => ({ type, ref, fact })

type Seed = Partial<Challenge> & Pick<Challenge, 'id' | 'target' | 'title' | 'state'>

function card(s: Seed): Challenge {
  return {
    kind: 'R1', subject: '', pattern_key: `p-${s.id}`, claim: '', evidence: [], evidence_level: 1, proposal_kind: 'none', proposal_text: '', trade: '',
    ugly: 'The pattern may come from a few large tickets.', cost_amount: null, cost_unit: '', outcome: null, linked_ticket: null, linked_fact_checks: [],
    created_at: '2026-12-16T08:12:00Z', updated_at: '2026-12-16T09:40:00Z',
    plain: { summary: 'The pattern shows in the data. Check whether it is real.', gain: 'Fewer repeated rounds, so tickets cost less.', risk: 'The pattern may come from a few large tickets.' },
    ...s,
  }
}

export const NEW_CARD = card({
  id: 147, target: 'brain', state: 'new', title: 'Does the note "poll with a deadline, never sleep" change what agents write?',
  evidence: [ev('note', 'tests/poll-with-deadline.md', 'Read by 212 runs; 0 of them wrote a time.sleep in a test.')],
  cost_amount: 3.1, cost_unit: '$ a week', ugly: 'The zero without the note may come from CLAUDE.md, which every run reads.', created_at: '2026-12-19T10:00:00Z', updated_at: '2026-12-19T10:00:00Z',
})

export const TESTING_CARD = card({
  id: 148, target: 'brain', state: 'testing', title: 'Is the note "merge checks time out after 20 minutes" still true?',
  evidence: [ev('note', 'runs/merge-checks-timeout.md', 'Read by 31 runs; the code it cites changed on 17 Dec.')], evidence_level: 2,
  linked_fact_checks: ['grep -n "MERGE_CHECK_TIMEOUT_S" server/src/mifal/merge_stage.py  (expects 1200, last result: running)'],
  cost_amount: 0.9, cost_unit: '$ a week', ugly: 'If the check reads the wrong constant, runs lose a warning that still holds.', created_at: '2026-12-18T09:00:00Z', updated_at: '2026-12-20T13:58:00Z',
  fact_check: { id: 7, result: 'running', at: '2026-12-20T13:58:00Z' },
})

export const YOUR_CALL_CARD = card({
  id: 145, target: 'run', state: 'your_call', title: 'Do web tickets need a second code round because the plan skips the type file?',
  evidence: [
    ev('run', '1171/1', '41% of 87 web runs had rework, against 24% of the other 832 runs.'),
    ev('run', '1166/1', 'In 29 of 36 web reworks the first failed check was tsc on web/src/lib/api/types.'),
    ev('run', '1158/1', 'The plans of those 29 runs never named a file under web/src/lib/api/types.'),
  ],
  proposal_kind: 'ticket_draft', proposal_text: 'Planner names the matching type file in every web plan.',
  cost_amount: 38.4, cost_unit: '$ a week', ugly: 'Plans get longer for every web ticket, also for the 59% that already passed clean.',
  waiting_since: '2026-12-16T10:00:00Z',
})

export const OWNER_CARD = card({
  id: 141, target: 'owner', state: 'your_call', title: 'Do you send plans back for wording more than for what they do?',
  evidence: [ev('run', '1102/1', '4 of your 11 plan send-backs in 30 days asked only for wording.'), ev('run', '1110/1', 'After the reword, none of the 4 plans changed a step.')],
  proposal_kind: 'setting_change', proposal_text: 'Answer wording notes in the ticket, not by sending the plan back.',
  cost_amount: 1.12, cost_unit: '$ a round', ugly: 'You may be right each time: the wording is what makes a ticket readable outside the repo.',
  waiting_since: '2026-12-18T10:00:00Z',
})

export const APPLIED_OWNER_CARD = card({
  id: 137, target: 'run', state: 'applied', title: 'Does the flaky-test hunt rerun tests that are already fixed?',
  evidence: [ev('run', '1150/1', '14 of 31 hunted tests had a fix merged after the failure.')],
  proposal_kind: 'ticket_draft', proposal_text: 'Skip a flaky test whose fix merged after the failure.', linked_ticket: 1194,
  trade: 'About $15 a week less in reruns.', cost_amount: 15.8, cost_unit: '$ a week', ugly: 'A fix that did not really fix it is skipped too, until it fails again.',
  created_at: '2026-12-10T09:00:00Z', updated_at: '2026-12-15T09:00:00Z',
  effect: {
    text: 'the cost per merged ticket down 15% within 14 days', metric: 'S1', direction: 'down', size: 0.15, window_days: 14,
    applied_at: '2026-12-15T09:00:00Z', due_at: '2026-12-29T09:00:00Z', status: 'pending',
  },
})

export const DONE_BY_CHALLENGER_CARD = card({
  id: 139, target: 'brain', state: 'applied', title: 'Is "eifo deploys need the VM restarted" still true?',
  evidence: [ev('note', 'deploy/eifo-restart-vm.md', 'deploy.sh has had no restart step since the rolling deploy.')], evidence_level: 2,
  proposal_kind: 'own_action', proposal_text: 'Retired the note. Undo brings it back.', linked_fact_checks: ['grep -c restart deploy.sh  (expects 0, last result: 0)'],
  cost_amount: 0.8, cost_unit: '$ a week', ugly: 'If the rolling deploy is ever turned off, the restart is needed again and no note says so.', updated_at: '2026-12-18T09:00:00Z',
  fact_check: { id: 9, result: 'flipped', at: '2026-12-18T08:40:00Z' },
})

const closed = (id: number, target: Challenge['target'], title: string, outcome: Challenge['outcome'], usd: number, ugly: string) =>
  card({ id, target, title, state: 'closed', outcome, cost_amount: usd, cost_unit: '$ a week', ugly, updated_at: '2026-12-12T09:00:00Z' })

export const CLOSED_CARDS: Challenge[] = [
  closed(133, 'run', 'Do conflict feedback runs start before main settles?', 'worked', 6.2, 'Every conflict run now starts 3 minutes later, even alone.'),
  closed(130, 'setup', 'Would Haiku 5.5 do the plan check as well as Sonnet 5.5?', 'did_not_work', 9, 'The 4 it missed were the plans with the most steps.'),
  closed(128, 'brain', 'Is the note on Hebrew titles in eifo read by runs that never touch titles?', 'dismissed', 2.4, 'A run that adds a title field without knowing it is a title would miss it.'),
  closed(126, 'run', 'Do Friday runs fail more often than the rest of the week?', 'not_proven', 0.5, 'Four more Fridays could still show a real gap.'),
]

/** Real cards look like these (#1312): no cost known, 75 pieces of evidence, a question of 195 characters. */
export const NO_COST_CARD = card({ id: 151, target: 'run', state: 'new', title: 'Did #1190 need four review rounds?', evidence: [ev('run', '1190/1', 'Four review rounds on one ticket.')], created_at: '2026-12-20T09:00:00Z', updated_at: '2026-12-20T09:00:00Z' })

export const MANY_EVIDENCE_CARD = card({
  id: 152, target: 'run', state: 'your_call', title: 'Do web tickets need a second code round because the plan skips the type file?',
  evidence: Array.from({ length: 75 }, (_, i) => ev('run', `${1100 + i}/1`, `Web run #${1100 + i} failed tsc in round 1 on web/src/lib/api/types.`)),
  evidence_level: 1, proposal_kind: 'ticket_draft', proposal_text: 'Planner names the matching type file in every web plan.', waiting_since: '2026-12-17T10:00:00Z',
})

export const LONG_QUESTION = 'Why did three merge runs in a row wait on a required check that the workflow file no longer defines, and was the wait in the merge stage, in GitHub, or in how mifal reads the required checks now?'
export const LONG_QUESTION_CARD = card({ id: 150, target: 'run', state: 'new', title: LONG_QUESTION, evidence: [ev('run', '1183/1', 'Waited 20 minutes for a check no workflow defines.')], created_at: '2026-12-20T08:00:00Z', updated_at: '2026-12-20T08:00:00Z' })

export const FEW: Challenge[] = [YOUR_CALL_CARD, OWNER_CARD, TESTING_CARD, NEW_CARD, DONE_BY_CHALLENGER_CARD, APPLIED_OWNER_CARD, ...CLOSED_CARDS]

const TITLES: [Challenge['target'], string][] = [
  ['run', 'Do review rounds repeat a finding the first round already raised?'], ['setup', 'Does the research step earn its cost on one-file tickets?'],
  ['brain', 'Is the note on port 8765 still the port the service listens on?'], ['run', 'Do merge runs wait on a required check no workflow defines?'],
  ['setup', 'Does the lint step fail more than it finds?'], ['brain', 'Is the note on the case-insensitive filesystem read by runs that never rename files?'],
  ['run', 'Does the second planner round change a step?'], ['owner', 'Do you move tickets to Ready before the plan questions are answered?'],
]

/** 40 challenges: the few above, then enough numbered ones across every state. */
export const FORTY: Challenge[] = [
  ...FEW,
  ...Array.from({ length: 40 - FEW.length }, (_, i) => {
    const [target, title] = TITLES[i % TITLES.length]
    const state = (['new', 'new', 'testing', 'your_call', 'closed'] as const)[i % 5]
    return card({
      id: 200 + i, target, state, title: title.replace(/\?$/, ` in runs #${1040 + i * 3} to #${1060 + i * 3}?`), outcome: state === 'closed' ? 'worked' : null,
      cost_amount: i % 4 === 3 ? null : Math.round(((i * 37) % 290) / 10 + 6) / 10 * 10, cost_unit: i % 4 === 3 ? '1 extra round in 4 runs' : '$ a week',
      created_at: `2026-12-${String(1 + (i % 19)).padStart(2, '0')}T08:00:00Z`, updated_at: `2026-12-${String(1 + (i % 19)).padStart(2, '0')}T09:00:00Z`,
    })
  }),
]

const WEEKS = [['2026-11-02', 18.2], ['2026-11-09', 21.7], ['2026-11-16', 14.9], ['2026-11-23', 23.4], ['2026-11-30', 19.6], ['2026-12-07', 25], ['2026-12-14', 0]] as const

export function budget(spent: number, blocked = false): ChallengeBudget {
  return {
    week: '2026-W51', week_starts_at: '2026-12-14T00:00:00Z', resets_at: '2026-12-21T00:00:00Z', cap_usd: 25, spent_usd: spent, reserved_usd: 0,
    remaining_usd: Math.max(0, 25 - spent), by_kind: { look: spent * 0.6, fact_check: spent * 0.3, other: spent * 0.1 },
    by_challenge: [
      { challenge_id: 145, title: 'Do web tickets need a second code round?', spent_usd: spent * 0.3 },
      { challenge_id: 143, title: 'Does the security reviewer earn its $0.84 a run?', spent_usd: spent * 0.25 },
      { challenge_id: null, title: '', spent_usd: spent * 0.1 },
    ],
    by_billing: { api: spent },
    kinds: [
      { kind: 'look', count: 14, spent_usd: spent * 0.6, share: 0.6, free: false },
      { kind: 'fact_check', count: 9, spent_usd: spent * 0.3, share: 0.3, free: false },
      { kind: 'fact_check_runs', count: 61, spent_usd: 0, share: 0, free: true },
      { kind: 'scorecards', count: 219, spent_usd: 0, share: 0, free: true },
    ],
    blocked: blocked ? { reason: 'budget_cap', message: 'error: the weekly cap of $25.00 is reached. next: wait for Monday 21 Dec, or raise the cap in Settings' } : null,
    ledger: [
      { at: '2026-12-19T09:12:00Z', kind: 'look', status: 'booked', billing: 'api', amount_usd: spent * 0.3, challenge_id: 145, title: 'Do web tickets need a second code round?', model: 'Sonnet 5.5' },
      { at: '2026-12-17T14:40:00Z', kind: 'fact_check', status: 'booked', billing: 'subscription', amount_usd: spent * 0.25, challenge_id: 143, title: 'Does the security reviewer earn its $0.84 a run?' },
      { at: '2026-12-15T08:05:00Z', kind: 'look', status: 'booked', billing: 'api', amount_usd: spent * 0.45, challenge_id: null, title: '' },
    ],
    weeks: [...WEEKS.slice(0, 6), ['2026-12-14', spent]].slice(-8).map(([w, s], i) => ({ week: `2026-W${46 + i}`, starts_at: `${w}T00:00:00Z`, spent_usd: s as number })),
  }
}

export const BUDGET_UNDER = budget(11.4)
export const BUDGET_NEAR = budget(22.1)
export const BUDGET_AT = budget(25, true)
