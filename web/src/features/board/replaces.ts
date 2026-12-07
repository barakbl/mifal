import type { ReplaceFacts } from '@/lib/api/types/issues'
import { conflictReason, errorBody } from '@/features/workflows/hooks'

/** The facts of a 409 `replaces_pr` (a start that would reset a branch with an open PR), else null. */
export function replaceFacts(e: unknown): ReplaceFacts | null {
  if (conflictReason(e) !== 'replaces_pr') return null
  const body = errorBody(e)
  if (typeof body.pr !== 'number') return null
  return body as unknown as ReplaceFacts
}

/** What the dialog's two outcomes do; each caller maps them to its own API call. */
export interface ReplaceChoice { onContinue: () => void; onStartOver: () => void }
