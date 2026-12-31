// Answers of the umbrella routes for tests and screenshots (#1535). One umbrella, #1522, in four situations.
import type { StartChecks, UmbrellaLog, UmbrellaResult } from '@/lib/api/types'

export const UMBRELLA = 1522

const tickets: UmbrellaResult['tickets'] = [
  { number: 1523, title: 'Contract: notes can be moved between folders', state: 'merged', doing: '', run_seq: 1, estimate_usd: 5, spent_usd: 4.2 },
  { number: 1524, title: 'Move a note in the store', state: 'merged', doing: '', run_seq: 1, estimate_usd: 8, spent_usd: 9.6 },
  { number: 1525, title: 'A Move button on the note page, with a keyboard shortcut', state: 'open', doing: 'running', run_seq: 2, estimate_usd: 8, spent_usd: 3.1 },
  { number: 1526, title: 'Folders in the mobile menu', state: 'set_aside', doing: '', run_seq: 3, estimate_usd: 6, spent_usd: 11.4 },
  { number: 1527, title: 'Move many notes at once', state: 'open', doing: 'waiting', run_seq: null, estimate_usd: 9, spent_usd: 0 },
]

const base: UmbrellaResult = {
  phase: 'subs', now: 'Work: 1 running, 2 not merged yet', reason: null, summary: '', failure: '', round: 0, commit: null,
  can_approve: false, approve_blocked: 'it is not your turn', spent_usd: 28.3, expected_usd: 61, limit_usd: 150,
  promises: { total: 43, met: 12, built: 19, person: 2, unchecked: 0, checked_at: 'the start' },
  started_at: '2026-12-27T08:00:00+00:00', ended_at: null, pr: null, pr_url: null,
  not_met: [], person: [], problems: [], contract_changes: [], decided: [], set_aside: [], not_built: [], base_red: [], tickets,
  remarks: [], remarks_nice: 0, review_seq: null, last_check: null, lanes: [],
}

/** #1585: two lanes, one with its own review and a final review, one that was not reviewed */
export const lanesOf = (): UmbrellaResult['lanes'] => [
  { key: 'posts', number: 1530, title: 'Posts and comments lane', run_seq: 1, steps: 3, duration_ms: 5_400_000, cost_usd: 12.4, coder_rounds: 4, review: { blocking: 2, smaller: 3 }, final: { blocking: 1, smaller: 0 } },
  { key: 'media', number: 1531, title: 'Pictures lane', run_seq: null, steps: 2, duration_ms: 0, cost_usd: 0, coder_rounds: 0, review: null, final: null },
]

export type Scenario = 'running' | 'everything_met' | 'some_not_met' | 'limit' | 'ready_with_remarks'

export function resultOf(s: Scenario): UmbrellaResult {
  if (s === 'running') {
    return { ...base, phase: 'fixing', now: 'Gate, round 2: 3 fix tickets are running', round: 2, spent_usd: 58.2, expected_usd: 97.4, pr: 99,
      promises: { total: 43, met: 31, built: 4, person: 2, unchecked: 0, checked_at: 'round 1' } }
  }
  const ended = { phase: 'your_turn', now: 'Your turn: the result is below', pr: 99, pr_url: 'https://github.com/acme/app/pull/99', ended_at: '2026-12-27T17:10:00+00:00', commit: 'a1b2c3d' }
  if (s === 'everything_met') {
    return { ...base, ...ended, reason: 'green', round: 2, can_approve: true, approve_blocked: '', spent_usd: 97.1, expected_usd: 97.1,
      promises: { total: 43, met: 41, built: 0, person: 2, unchecked: 0, checked_at: 'round 2' },
      person: [{ id: 'C40', text: 'Moving a note feels instant on a phone', check: 'open a note on your phone, press Move, pick a folder' },
        { id: 'C41', text: 'The Move button is easy to find', check: 'open any note and look for the button' }],
      decided: [{ id: 'decision:1', ticket: 1525, text: 'Asked where the button goes. The pick is the note toolbar.', yours: false }],
      tickets: tickets.map((t) => (t.state === 'set_aside' ? { ...t, state: 'merged' as const } : { ...t, state: t.state === 'open' ? 'merged' as const : t.state, doing: '' as const })) }
  }
  if (s === 'ready_with_remarks') {
    const places = ['web/src/features/notes/components/NoteFolderPicker/NoteFolderPickerSheetContent.tsx:41']
    return { ...base, ...ended, reason: 'no_progress', round: 3, can_approve: true, approve_blocked: '', spent_usd: 49, expected_usd: 49,
      promises: { total: 27, met: 25, built: 0, person: 2, unchecked: 0, checked_at: 'round 3' },
      problems: [{ id: 'step:net', kind: 'not_checked', title: 'The safety net cannot run at the gate', detail: '', state: 'not_checked' }],
      person: [{ id: 'C26', text: 'Moving a note feels instant on a phone', check: 'open a note on your phone, press Move' },
        { id: 'C27', text: 'The Move button is easy to find', check: 'open any note and look for the button' }],
      remarks: [
        { id: 'remark:00000001', text: 'A picture without a file shows as broken.', places, reviewers: ['Code review', 'UI review', 'Spec review'],
          detail: '', fix: 'Leave the picture out when the note has none.' },
        ...[2, 3, 4, 5, 6, 7, 8].map((i) => ({ id: `remark:0000000${i}`, text: `Small problem number ${i} in the folder list.`, places: [`web/src/folders/F${i}.tsx:${i * 10}`],
          reviewers: ['Code review'], detail: i === 2 ? 'The full text of the second problem, with more words.' : '', fix: i % 2 ? 'Change the label.' : '' })),
      ],
      remarks_nice: 3, review_seq: 7, last_check: { usd: 3.02, minutes: 6 },
      decided: [
        { id: 'decision:2', ticket: 1527, text: 'Asked about the folder name rules. Yours to decide: may a name have a slash?', yours: true },
        ...[1, 3, 4, 5, 6, 7, 8, 9, 10].map((i) => ({ id: `decision:${i * 10}`, ticket: 1520 + i, text: i % 2 ? 'Started the second try with a stronger model.' : 'Went on with the plan as it is.', yours: false })),
      ] }
  }
  const common = { ...base, ...ended, spent_usd: 97.1, expected_usd: 97.1,
    not_met: [
      { id: 'promise:C7', text: 'A note moved to a folder shows there at once, without a reload', state: 'not_met', why: 'assert page.locator("[data-folder=work] >> text=Plan").count() == 1\nE   assert 0 == 1', tried: [1528, 1529] },
      { id: 'promise:C12', text: 'Moving a note keeps its tags', state: 'not_met', why: 'The test could not find the tag list.', tried: [1528] },
    ],
    problems: [
      { id: 'test:server/tests/test_notes.py::test_rename', kind: 'test', title: 'A test is red: test_rename', detail: 'AssertionError: 3 != 4', state: 'not_met' },
      { id: 'review:spec', kind: 'review', title: 'The spec review did not finish', detail: 'The review run ended failed', state: 'not_checked' },
    ],
    person: [{ id: 'C40', text: 'Moving a note feels instant on a phone', check: 'open a note on your phone, press Move, pick a folder' }],
    contract_changes: [{ id: 'change:2', promise: 'C9', old_text: 'A folder can hold 100 notes', new_text: 'A folder can hold 500 notes', why: 'The store has no limit of 100.', dropped: false }],
    decided: [
      { id: 'decision:2', ticket: 1527, text: 'Asked about the folder name rules. Yours to decide: may a name have a slash?', yours: true },
      { id: 'decision:1', ticket: 1525, text: 'Asked where the button goes. The pick is the note toolbar.', yours: false },
    ],
    set_aside: [{ ticket: 1526, reason: 'It failed twice: the menu test never passed.' }],
  }
  if (s === 'limit') {
    return { ...common, reason: 'limit', round: 3, spent_usd: 150.4, expected_usd: 150.4, can_approve: false,
      approve_blocked: 'the limit is reached and the final PR has no finished review: raise the limit',
      promises: { total: 43, met: 33, built: 0, person: 2, unchecked: 6, checked_at: 'round 2' } }
  }
  return { ...common, reason: 'no_progress', round: 4, can_approve: false, approve_blocked: '2 promises are open',
    promises: { total: 43, met: 38, built: 0, person: 2, unchecked: 0, checked_at: 'round 4' } }
}

export const logOf = (): UmbrellaLog => ({
  autonomous: true, limit_usd: 150, spent_usd: 58.2, estimates: [],
  entries: [
    { id: 'e1', at: '2026-12-27T08:00:00+00:00', kind: 'start', text: 'Started: Notes can be moved between folders. Limit $150.', ticket: null, usd: 150 },
    { id: 'e2', at: '2026-12-27T09:10:00+00:00', kind: 'contract', text: 'C3 is already green at the start', ticket: 1523, usd: null },
    { id: 'e3', at: '2026-12-27T11:30:00+00:00', kind: 'decided', text: 'Asked where the button goes. The pick is the note toolbar.', ticket: 1525, usd: null },
    { id: 'e4', at: '2026-12-27T13:00:00+00:00', kind: 'set_aside', text: 'Set aside after two tries: the menu test never passed.', ticket: 1526, usd: null },
    { id: 'e5', at: '2026-12-27T15:20:00+00:00', kind: 'estimate', text: '+$5, cost more than expected: $12 spent against $5', ticket: 1524, usd: 5 },
  ],
})

export const checksOf = (red = false): StartChecks => ({
  workflow: 'default', workflow_name: 'Development',
  checks: [
    { id: 'test_command', ok: true, reason: 'The test command is known: `pytest`', next: '', tickets: [] },
    red
      ? { id: 'base_green', ok: false, reason: 'main is red at 1a2b3c4: server (1)', next: 'fix main, then start again', tickets: [] }
      : { id: 'base_green', ok: true, reason: 'main is green at 1a2b3c4', next: '', tickets: [] },
    { id: 'author_ok', ok: true, reason: 'Every ticket has your OK', next: '', tickets: [] },
  ],
})
