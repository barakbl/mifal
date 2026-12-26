// #1501: what the Finish window does for each thing the finish gate can block on. The server tags every blocker with a kind
// (`FinishGate.items`); this table is the way out for each one, so the window never ends in a dead end. A test goes through
// the kinds (and `finish.test.tsx` checks the table against the server's list), so a new kind cannot be forgotten.
import type { GateBlockerKind } from '@/lib/api/types'
import { FIX, type FocusTarget } from './studioSteps'

export interface GateFix {
  /** the row of the window that fixes it right there (null: only the generic row with a button) */
  row: 'job' | 'questions' | 'apply' | 'screens' | 'shots' | null
  /** the button of the generic row */
  button: string
  /** the place the button opens */
  target: FocusTarget
  /** the item is a wait (a job or the screenshots are running) */
  wait?: boolean
}

export const GATE_FIXES: Record<GateBlockerKind, GateFix> = {
  not_built: { row: null, button: 'Open Build', target: { step: 'build' } },
  unapproved: { row: 'screens', button: 'Open the screens', target: FIX.screens },
  apply: { row: 'apply', button: 'Open the changes', target: FIX.changes },
  review_running: { row: 'job', button: 'Open the screens', target: FIX.screens, wait: true },
  missing_shots: { row: 'shots', button: 'Open the screens', target: FIX.shots },
  docs_too_big: { row: null, button: 'Open the brief', target: FIX.brief },
  too_many_states: { row: null, button: 'Open the brief', target: FIX.brief },
  requirement_shots: { row: null, button: 'Open the screens', target: FIX.shots },
  shots_gone: { row: null, button: 'Open the screens', target: FIX.screens },
  shots_running: { row: 'job', button: 'Open the screens', target: FIX.screens, wait: true },
  job_running: { row: 'job', button: 'Open Build', target: { step: 'build' }, wait: true },
  surface: { row: 'questions', button: 'Open the questions', target: FIX.questions },
  questions: { row: 'questions', button: 'Open the questions', target: FIX.questions },
}
