// The finished autonomous umbrella of the homepage's screenshot (site-proof.ts): invented tickets, promises and amounts.
import type { UmbrellaLog, UmbrellaResult } from '../src/lib/api/types'

export const UMBRELLA_ISSUE = 40
const HOUR = 3600 * 1000
const at = (hours: number) => new Date(Date.now() - hours * HOUR).toISOString()

const ticket = (number: number, title: string, estimate_usd: number, spent_usd: number, run_seq = 1): UmbrellaResult['tickets'][number] =>
  ({ number, title, state: 'merged', doing: '', run_seq, estimate_usd, spent_usd })

export function umbrellaResult(): UmbrellaResult {
  return {
    phase: 'your_turn', now: 'Your turn: the result is below', reason: 'green', summary: '', failure: '', round: 2, commit: 'a1b2c3d',
    can_approve: true, approve_blocked: '', spent_usd: 47.2, expected_usd: 47.2, limit_usd: 100,
    promises: { total: 24, met: 22, built: 0, person: 2, unchecked: 0, checked_at: 'round 2' },
    started_at: at(8), ended_at: at(0.3), pr: 49, pr_url: 'https://github.com/acme/orbit/pull/49',
    not_met: [], problems: [], base_red: [], set_aside: [], not_built: [], remarks: [], remarks_nice: 0, review_seq: null, last_check: null,
    person: [
      { id: 'C23', text: 'Moving an orbit feels instant on a phone', check: 'open an orbit on your phone, press Move, pick a folder' },
      { id: 'C24', text: 'The Move button is easy to find', check: 'open any orbit and look for the button' },
    ],
    contract_changes: [{ id: 'change:1', promise: 'C9', old_text: 'A folder holds up to 100 orbits', new_text: 'A folder holds up to 500 orbits', why: 'The store has no limit of 100.', dropped: false }],
    decided: [
      { id: 'decision:1', ticket: 43, text: 'Asked where the Move button goes. The pick is the toolbar of the orbit page.', yours: false },
      { id: 'decision:2', ticket: 45, text: 'Started a second try with a stronger model.', yours: false },
    ],
    tickets: [
      ticket(41, 'Contract: orbits can be sorted into folders', 5, 4.1), ticket(42, 'Folders in the store and the API', 8, 8.9),
      ticket(43, 'A Move button, with a keyboard shortcut', 7, 6.2), ticket(44, 'Folders in the side menu, also on a phone', 7, 7.4),
      ticket(45, 'Move many orbits at once', 9, 13.3, 2), ticket(46, 'Fix: the count of a folder is wrong after a move', 4, 3.2),
    ],
  }
}

export const umbrellaLog = (): UmbrellaLog => ({
  autonomous: true, limit_usd: 100, spent_usd: 47.2, estimates: [],
  entries: [
    { id: 'e1', at: at(8), kind: 'start', text: 'Started: orbits can be sorted into folders. Limit $100.', ticket: null, usd: 100 },
    { id: 'e2', at: at(7.2), kind: 'contract', text: '24 promises, 2 of them for you to look at', ticket: 41, usd: null },
    { id: 'e3', at: at(5), kind: 'decided', text: 'Asked where the Move button goes. The pick is the toolbar of the orbit page.', ticket: 43, usd: null },
    { id: 'e4', at: at(3.1), kind: 'estimate', text: '+$4, cost more than expected: $13 spent against $9', ticket: 45, usd: 4 },
    { id: 'e5', at: at(1.6), kind: 'gate', text: 'Round 1: 21 of 22 promises met, 1 fix ticket opened', ticket: 46, usd: null },
    { id: 'e6', at: at(0.3), kind: 'gate', text: 'Round 2: everything is green', ticket: null, usd: null },
  ],
})
