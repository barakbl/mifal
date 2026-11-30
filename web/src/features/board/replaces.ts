import { conflictReason, errorBody } from '@/features/workflows/hooks'

/** The PR number of a 409 `replaces_pr` (a start that would reset a branch with an open PR), else null. */
export function replacedPr(e: unknown): number | null {
  if (conflictReason(e) !== 'replaces_pr') return null
  const pr = errorBody(e).pr
  return typeof pr === 'number' ? pr : null
}
