// The Lab's list (docs/lab.md, docs/api/1385-lab-experiments and 1418-lab-list-facts). Verdicts, estimates and counts come from the
// server: the page shows them and never computes them.

export type LabState = 'draft' | 'waiting' | 'running' | 'paused' | 'counted' | 'decided' | 'stopped'
export type LabVerdict = 'clear' | 'leaning' | 'no_difference_seen' | 'worse' | 'not_proven'
export type LabPauseCode = '' | 'usage_limit' | 'ticket' | 'hours' | 'experiment' | 'budget' | 'no_runner'

/** Counts only, for a running or paused Trial of the Planner; null for every other experiment. */
export interface LabProgress { tickets: number; counted: number; left_out: number }

/** A row of the list: the experiment, the money booked so far and, while it runs, the tickets done. */
export interface LabListItem {
  id: number
  repo: string
  mode: 'trial' | 'explore'
  state: LabState
  version: number
  question: string
  verdict: LabVerdict | null
  /** the server's result; the page reads only `mean_difference` (its sign) to say which side a leaning verdict leans to */
  result: { mean_difference?: number | null; [k: string]: unknown } | null
  budget_usd: number | null
  pause_code: LabPauseCode
  pause_reason: string
  self_check: string
  no_wait: boolean
  created: string
  updated: string
  spent_usd: number
  progress: LabProgress | null
}

export interface LabCount {
  counted: number
  with_difference: number
  expected_false: number
  text: string
  /** the Trials counted and the false results to expect by chance, in plain words; empty when no Trial was counted */
  chance_text: string
}

export interface LabList { items: LabListItem[]; count: LabCount }
