import type { BrainNumber, BrainStatKey } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'

/** What each list is called, on the dashboard and as the title of the list on the Knowledge page. */
export const BRAIN_LABEL: Record<BrainStatKey, string> = {
  'notes.start': 'Notes at the start',
  'notes.end': 'Notes at the end',
  'entered.total': 'Notes that got in',
  'entered.owner': 'Approved by you',
  'entered.judge': 'Let in by the judge',
  'entered.evidence': 'Let in by the evidence check',
  'entered.not_recorded': 'Let in, by whom not recorded',
  'left.total': 'Notes that left',
  'left.recheck': 'Retired by the re-check',
  'left.use': 'Retired for no use',
  'left.challenger': 'Retired by the Challenger',
  'left.owner': 'Removed by you',
  'left.not_recorded': 'Left, why not recorded',
  'not_let_in.owner': 'Refused by you',
  'not_let_in.judge': 'Dropped by the judge',
  'not_let_in.evidence': 'Dropped for missing evidence',
  'not_let_in.expired': 'Candidates that expired',
  'waiting.owner': 'Waiting for you',
  'waiting.second_run': 'Waiting for a second run',
  'help.reached': 'Notes that reached a prompt for a reason',
  'help.unused': 'Notes nobody used in 30 days',
  'help.failures': 'Failures a note warns about',
  'help.with_note': 'Failures with the note in the prompt',
  'help.missed': 'Failures where the note was missed',
  'judge.let_in': 'Notes the judge let in',
  'judge.let_in_wrong': 'Let in by the judge, later removed or retired as wrong',
  'judge.dropped': 'Notes the judge dropped',
  'judge.dropped_overruled': 'Dropped by the judge, let in by you anyway',
}

export interface BrainLinkWindow { from: string; to: string; tz?: string; repos: string[] }

/** The Knowledge page that lists the rows behind a number. It carries the resolved window, so the list and the count match. */
export function brainListPath(key: BrainStatKey, win: BrainLinkWindow, firstRepo: string | undefined): string | null {
  const repo = win.repos.length === 1 ? win.repos[0] : win.repos[0] ?? firstRepo
  if (!repo) return null
  const qs = new URLSearchParams({ view: 'history', list: key, from: win.from, to: win.to })
  if (win.tz) qs.set('tz', win.tz)
  if (win.repos.length) qs.set('repos', win.repos.join(','))
  return `${repoPath(repo, '/knowledge')}?${qs.toString()}`
}

export const byKey = (numbers: BrainNumber[]): Map<BrainStatKey, BrainNumber> => new Map(numbers.map((n) => [n.key, n]))

export const sinceLabel = (iso: string | null): string | null =>
  iso ? new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }) : null

/** "refused by you", "wrong"… from a code like `no_evidence` */
export const codeLabel = (code: string): string => code.replace(/_/g, ' ')
