// Demo data of the Challenger on the dashboard, the daily, the Inbox and Knowledge (#1203), for the tests and the screenshot
// specs: the numbers of mifal's own runs (919 runs, 62% clean pass) and the cards ch-0145, ch-0141 and ch-0139 of the design
// (docs/design/1197-*/demo/data.js). Times are relative to `now`, so a window that ends now always holds them.
import type {
  AttentionItem, ChallengeAction, ChallengeMarker, ChallengerNumbers, ChallengerOwn, ChallengerPeriod, ChallengerPoint, ChallengerScope, FactCheck,
} from '@/lib/api/types'

const DAY = 86_400_000

const period = (over: Partial<ChallengerPeriod> = {}): ChallengerPeriod => ({
  state: 'ok', merged_tickets: 702, runs: 919, clean_pass_rate: 0.62, rework_share: 0.38, cost_per_ticket_usd: 9.62,
  brain: { notes: 48, mean_bytes_per_prompt: 16_400, reasoned_share: 0.31 }, needed_help_share: 0.025, ...over,
})

const NOT_ENOUGH = (merged: number, runs: number): ChallengerPeriod => ({
  state: 'not_enough_data', merged_tickets: merged, runs, clean_pass_rate: null, rework_share: null, cost_per_ticket_usd: null,
  brain: { notes: null, mean_bytes_per_prompt: null, reasoned_share: null }, needed_help_share: null,
})

/** Seven daily points ending at `now`, rising from `from` to `to`. */
function series(now: number, from: number, to: number): ChallengerPoint[] {
  return Array.from({ length: 7 }, (_, i) => ({
    ...period({ clean_pass_rate: from + ((to - from) * i) / 6 }), start: new Date(now - (6 - i) * DAY).toISOString(),
  }))
}

const scope = (repo: string, current: ChallengerPeriod, previous: ChallengerPeriod, from: number, to: number, now: number): ChallengerScope => ({
  repo, current, previous, series: current.state === 'ok' ? series(now, from, to) : [],
})

/** `all`: every repo has numbers; `one`: the same, read for one repo; `few`: under ten merged tickets (the design's "not enough data"). */
export function challengerNumbers(now: number, kind: 'all' | 'one' | 'few' = 'all'): ChallengerNumbers {
  const few = kind === 'few'
  const scopes = few
    ? [scope('all', NOT_ENOUGH(6, 12), NOT_ENOUGH(2, 4), 0, 0, now), scope('alpha', NOT_ENOUGH(6, 12), NOT_ENOUGH(2, 4), 0, 0, now), scope('beta', NOT_ENOUGH(0, 0), NOT_ENOUGH(0, 0), 0, 0, now)]
    : [
      scope('all', period(), period({ clean_pass_rate: 0.54, runs: 880 }), 0.52, 0.62, now),
      scope('alpha', period({ clean_pass_rate: 0.61, runs: 611, merged_tickets: 460, rework_share: 0.41, cost_per_ticket_usd: 10.4 }), period({ clean_pass_rate: 0.52, runs: 570, rework_share: 0.45, cost_per_ticket_usd: 11.8 }), 0.5, 0.61, now),
      scope('beta', period({ clean_pass_rate: 0.64, runs: 308, merged_tickets: 242, rework_share: 0.3, cost_per_ticket_usd: 7.9 }), period({ clean_pass_rate: 0.6, runs: 310 }), 0.57, 0.64, now),
    ]
  return { from: new Date(now - 7 * DAY).toISOString(), to: new Date(now).toISOString(), bucket: 'day', min_tickets: 10, scopes }
}

export const OWN: ChallengerOwn = {
  days: 30, opened: 46, proven: 19, not_proven: 8, accepted: 11, dismissed: 6, own_actions: 7, undone: 1,
  hit_rate: { n: 22, k: 9, rate: 0.41, few: false }, oldest_waiting_days: 4, gains: { measured_usd_week: 61, estimated_usd_week: 118 },
}

export const OWN_EMPTY: ChallengerOwn = {
  days: 30, opened: 0, proven: 0, not_proven: 0, accepted: 0, dismissed: 0, own_actions: 0, undone: 0,
  hit_rate: { n: 0, k: 0, rate: null, few: true }, oldest_waiting_days: null, gains: { measured_usd_week: 0, estimated_usd_week: 0 },
}

export const markers = (now: number): ChallengeMarker[] => [
  { challenge_id: 118, kind: 'R1', title: 'Planner asks fewer plan questions', applied_at: new Date(now - 5 * DAY).toISOString(), status: 'worked', outcome: 'worked', metric: 'cases', direction: 'down', undone: false },
  { challenge_id: 133, kind: 'R3', title: 'Conflict runs wait for main', applied_at: new Date(now - 3 * DAY).toISOString(), status: 'pending', outcome: null, metric: 'rework_share', direction: 'down', undone: false },
]

const fact = (id: number, subject: string, result: FactCheck['last_result']): FactCheck => ({
  id, subject_kind: 'note', subject, author: 'challenger', last_result: result, last_at: '2026-12-20T09:00:00Z', last_output: '', created_at: '2026-12-17T09:00:00Z',
  approval: 'approved', proves: '', answered_by: null, answered_at: null,
})

export const NOTE_IDS = { holds: 'repos/acme/widgets/tests/poll-with-deadline', flipped: 'repos/acme/widgets/deploy/restart-vm', running: 'repos/acme/widgets/runs/merge-checks-timeout', none: 'repos/acme/widgets/style/advice' } as const

export const FACT_CHECKS: FactCheck[] = [fact(1, NOTE_IDS.holds, 'holds'), fact(2, NOTE_IDS.flipped, 'flipped'), fact(3, NOTE_IDS.running, null), fact(4, NOTE_IDS.holds, 'holds')]

/** The note retired by ch-0139 on `now - 3 days`; its Inbox notice ends 7 days after. */
export const retiredAction = (now: number, over: Partial<ChallengeAction> = {}): ChallengeAction => ({
  id: 9, at: new Date(now - 3 * DAY).toISOString(), action: 'retire_note', note: 'repos/acme/widgets/deploy/eifo-restart-vm', title: 'eifo deploys need the VM restarted',
  why: 'Its fact check flipped: deploy.sh has no restart since the rolling deploy.', challenge_id: 139, undone: false, undoable: true,
  undo_until: new Date(now + 4 * DAY).toISOString(), ...over,
})

const base = { repo: 'alpha', repo_name: 'alpha', workflow: null, issue_number: null, run_seq: null, link: '/r/alpha/challenger' } as const

export const inboxYourCall = (now: number): AttentionItem => ({
  ...base, id: 'c145', kind: 'challenge', title: '', since: new Date(now - 4 * DAY).toISOString(), action: 'review_challenge',
  summary: 'Do web tickets need a second code round because the plan skips the type file? (mifal challenger show 145)',
  challenger: {
    look: 'your_call', challenge_id: 145, action_id: null, target: 'run', title: 'Do web tickets need a second code round because the plan skips the type file?',
    claim: 'Planner names the matching type file in every web plan.', evidence_level: 1, evidence_count: 3, cost_amount: 38.4, cost_unit: '$ a week',
    cases: [], case_count: 0, why: '', undo_until: null,
  },
})

export const inboxFactCheck = (now: number): AttentionItem => ({
  ...base, id: 'fact_check:alpha:7', kind: 'challenge', title: '', since: new Date(now - DAY).toISOString(), action: 'review_challenge',
  summary: 'A fact check waits for your answer: The merge check timeout is still 1200 seconds.', link: '/r/alpha/challenger/145',
  challenger: {
    look: 'fact_check_approval', challenge_id: 145, action_id: 7, target: 'run', title: 'Do web tickets need a second code round because the plan skips the type file?',
    claim: '', evidence_level: 2, evidence_count: 3, cost_amount: null, cost_unit: '', cases: [], case_count: 0, why: '', undo_until: null,
  },
})

export const inboxOwner = (now: number): AttentionItem => ({
  ...base, id: 'c141', kind: 'challenge', title: '', since: new Date(now - 2 * DAY).toISOString(), action: 'review_challenge',
  summary: 'Do you send plans back for wording more than for what they do? (mifal challenger show 141)',
  challenger: {
    look: 'owner', challenge_id: 141, action_id: null, target: 'owner', title: 'Do you send plans back for wording more than for what they do?', claim: '',
    evidence_level: 1, evidence_count: 2, cost_amount: 1.12, cost_unit: '$ a round', cases: ['1102', '1110', '1118', '1124'], case_count: 4, why: '', undo_until: null,
  },
})

export const inboxRetired = (now: number): AttentionItem => {
  const a = retiredAction(now)
  return {
    ...base, id: 'a9', kind: 'challenger_action', title: '', since: a.at, action: 'undo_challenger_action', summary: `The Challenger retired a note: ${a.title}`,
    challenger: { look: 'retired_note', challenge_id: 139, action_id: a.id, target: '', title: a.title, claim: '', evidence_level: 2, evidence_count: 0, cost_amount: null, cost_unit: '', cases: [], case_count: 0, why: a.why, undo_until: a.undo_until },
  }
}
