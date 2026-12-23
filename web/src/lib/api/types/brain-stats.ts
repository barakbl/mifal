// The Brain section of the dashboard (#1357, server/src/mifal/schemas/brain_stats.py).

export type BrainStatKey =
  | 'notes.start' | 'notes.end'
  | 'entered.total' | 'entered.owner' | 'entered.judge' | 'entered.evidence' | 'entered.not_recorded'
  | 'left.total' | 'left.recheck' | 'left.use' | 'left.challenger' | 'left.owner' | 'left.not_recorded'
  | 'not_let_in.owner' | 'not_let_in.judge' | 'not_let_in.evidence' | 'not_let_in.expired'
  | 'waiting.owner' | 'waiting.second_run'
  | 'help.reached' | 'help.unused' | 'help.failures' | 'help.with_note' | 'help.missed'
  | 'judge.let_in' | 'judge.let_in_wrong' | 'judge.dropped' | 'judge.dropped_overruled'

export interface BrainNumber {
  key: BrainStatKey
  /** null = not recorded: the source did not exist yet for the whole window */
  count: number | null
  recorded_since: string | null
  reasons: { code: string; count: number }[]
}

export interface BrainWeek { week: string; entered: number; left: number; notes: number }

export interface BrainItem {
  repo: string | null
  id: string
  title: string
  at: string | null
  reason: string | null
  /** the note is in the merged vault now */
  exists: boolean
}

export interface BrainStats {
  from: string
  to: string
  empty: boolean
  totals: { start: number; entered: number; left: number; end: number }
  numbers: BrainNumber[]
  weeks: BrainWeek[]
  too_few_failures: boolean
  judge_shown: boolean
  items?: BrainItem[] | null
}

export interface BrainStatsParams { from?: string; to?: string; tz?: string; repo?: string[]; list?: BrainStatKey }
