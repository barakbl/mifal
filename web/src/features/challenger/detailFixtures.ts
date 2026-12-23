// Demo data of the challenge detail, the fact checks and the rulings (#1202): the tests and the screenshot specs share it.
import type { Challenge, ChallengeDetail, FactCheckDetail, Ruling } from '@/lib/api/types'
import { APPLIED_OWNER_CARD, DONE_BY_CHALLENGER_CARD, OWNER_CARD, TESTING_CARD, YOUR_CALL_CARD } from './fixtures'

export const detail = (c: Challenge, extra: Partial<ChallengeDetail> = {}): ChallengeDetail => ({
  ...c, linked_note: null, followup: null,
  events: [{ id: 1, at: c.created_at, kind: 'opened', from_state: null, to_state: 'new', who: 'challenger', why: '', data: {} }],
  cases: c.evidence.map((e, i) => ({ id: i + 1, run_ref: e.ref, cost_usd: null, at: c.created_at })),
  ...extra,
})

export const check = (result: FactCheckDetail['last_result'], extra: Partial<FactCheckDetail> = {}): FactCheckDetail => ({
  id: 7, subject_kind: 'challenge', subject: '148', script: 'grep -n "MERGE_CHECK_TIMEOUT_S" server/src/mifal/merge_stage.py',
  expect_exit: 0, expect_contains: '1200', timeout_s: 30, author: 'challenger', last_result: result,
  last_at: result ? '2026-12-20T13:58:00Z' : null, last_output: '', files: ['server/src/mifal/merge_stage.py'], due_at: null,
  created_at: '2026-12-18T09:00:00Z', approval: 'approved', proves: '', answered_by: null, answered_at: null, history: [], ...extra,
})

export const FC_HOLDS = check('holds', { last_output: 'merge_stage.py:41: MERGE_CHECK_TIMEOUT_S = 1200' })
export const FC_FLIPPED = check('flipped', {
  last_output: 'merge_stage.py:41: MERGE_CHECK_TIMEOUT_S = 1800',
  history: [{ id: 1, at: '2026-12-20T09:14:00Z', result: 'flipped', exit_code: 0, duration_ms: 2100, output_tail: 'merge_stage.py:41: MERGE_CHECK_TIMEOUT_S = 1800', commit: '4f1c0a9' }],
})
export const FC_ERROR = check('error', { last_output: 'bash: merge_stage.py: No such file or directory' })
export const FC_TIMEOUT = check('timeout')

const TESTING_WITH_CHECK = { ...TESTING_CARD, linked_fact_checks: ['7'] }
export const TESTING_DETAIL = detail(TESTING_WITH_CHECK)
export const REVIEW_DETAIL = detail({ ...TESTING_WITH_CHECK, state: 'your_call', proposal_kind: 'own_action', proposal_text: 'Retire the note runs/merge-checks-timeout.md.' }, { linked_note: 'runs/merge-checks-timeout.md' })

export const DRAFT_TEXT = 'Name the matching type file in every web plan.\n\nThe Planner step reads the ticket, finds the web files it touches and lists the file under web/src/lib/api/types that matches each new type.\n\nDone when the plan of a web ticket names a type file, or says no type changes.'
export const DRAFT_DETAIL = detail({ ...YOUR_CALL_CARD, evidence: [...YOUR_CALL_CARD.evidence, { type: 'note', ref: 'plans/web-type-file', fact: 'Read by 40 runs.' }], proposal_text: DRAFT_TEXT, trade: 'Plans get one line longer; about 12 fewer second code rounds a month.' })
export const OWNER_DETAIL = detail({ ...OWNER_CARD, proposal_kind: 'none', proposal_text: '' })
export const SETTING_DETAIL = detail({ ...OWNER_CARD, subject: 'Plan send-backs', trade: 'Fewer round trips; plans keep wording issues you may want fixed.' })
export const NOTE_DONE_DETAIL = detail({ ...DONE_BY_CHALLENGER_CARD, linked_fact_checks: ['7'], effect: { text: 'the note is gone from 31 runs', metric: 'S2', direction: 'down', size: 1, window_days: 7, applied_at: '2026-12-18T09:00:00Z', due_at: '2026-12-27T09:00:00Z', status: 'pending' } }, { linked_note: 'deploy/eifo-restart-vm.md' })
export const APPLIED_DETAIL = detail({ ...APPLIED_OWNER_CARD, outcome: null }, { followup: { ticket: 1194, merged_at: '2026-12-17T09:00:00Z', result: null } })
export const UNDONE_DETAIL = detail({ ...NOTE_DONE_DETAIL, effect: { ...NOTE_DONE_DETAIL.effect!, undone_at: '2026-12-19T10:00:00Z' } })
export const DISMISSED_DETAIL = detail({ ...OWNER_CARD, state: 'closed', outcome: 'dismissed' })

export const RULING = (id: number, extra: Partial<Ruling> = {}): Ruling => ({
  id, pattern_key: `p-${id}`, kind: 'O1', subject: 'Plan send-backs for wording', reason: 'The wording is what makes a ticket readable outside the repo.',
  created_at: '2026-12-02T09:00:00Z', case_count: 3, challenge_id: 122, revoked_at: null, revoked_by: null, ...extra,
})
export const RULINGS: Ruling[] = [RULING(7), RULING(6, { subject: 'Reviewers you add late', reason: 'I want a second pair of eyes on web changes.', challenge_id: 118, case_count: 4, created_at: '2026-11-28T09:00:00Z' })]
export const RAISED_AGAIN_CARD: Challenge = { ...OWNER_CARD, id: 160, pattern_key: 'p-7', evidence: Array.from({ length: 6 }, (_, i) => ({ type: 'run', ref: `${200 + i}/1`, fact: '2 review rounds' })) }

// #1264: a look that asks the owner for a web page and for more budget
export const LONG_URL = 'https://docs.example.org/guide/pagination/cursors-and-offsets?version=2026&section=how-to-page-through-a-long-list-of-results#the-cursor-rule'
export const REQUESTS_DETAIL = detail(YOUR_CALL_CARD, {
  requests: [
    { id: 1, challenge_id: YOUR_CALL_CARD.id, kind: 'web_page', url: LONG_URL, amount_usd: null, why: 'The run cites this guide and the facts do not say which rule applies.', state: 'open', reason: '', answered_by: null, answered_at: null, created_at: '2026-12-20T12:00:00Z' },
    { id: 2, challenge_id: YOUR_CALL_CARD.id, kind: 'budget', url: '', amount_usd: 3, why: 'The run is long; the usual limit of a look is too small to read it all.', state: 'open', reason: '', answered_by: null, answered_at: null, created_at: '2026-12-20T12:00:00Z' },
  ],
})
export const REQUESTS_ANSWERED = detail(YOUR_CALL_CARD, {
  requests: [
    { ...REQUESTS_DETAIL.requests![0], state: 'failed', reason: 'error: the page is not text (image/png). next: ask for a text page', answered_by: 'owner', answered_at: '2026-12-20T12:05:00Z' },
    { ...REQUESTS_DETAIL.requests![1], state: 'allowed', answered_by: 'owner', answered_at: '2026-12-20T12:05:00Z' },
  ],
})
export const FC_WAITING = check(null, {
  author: 'challenger', approval: 'waiting', proves: 'The merge check timeout is still 1200 seconds.',
  script: 'set -e\ngit grep -n "MERGE_CHECK_TIMEOUT_S" server/src/mifal/merge_stage.py\ngit log --oneline -3 -- server/src/mifal/merge_stage.py',
})
export const FC_DENIED = check(null, { author: 'challenger', approval: 'denied', answered_by: 'owner', answered_at: '2026-12-20T14:00:00Z' })
