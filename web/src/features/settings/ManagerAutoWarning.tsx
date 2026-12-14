import { TriangleAlertIcon } from 'lucide-react'
import type { RepoSettings } from '@/lib/api/types'

type Levels = NonNullable<RepoSettings['manager']>['levels']

/** Actions the board manager may apply by itself only when the owner sets them to `auto` (docs/manager.md). */
export const RISKY_AUTO_ACTIONS = ['close_issue', 'cancel_run', 'change_setting'] as const

export function riskyAutoActions(levels: Levels): string[] {
  return RISKY_AUTO_ACTIONS.filter((name) => levels?.[name] === 'auto')
}

/** A warning above the settings while the manager may close issues, cancel runs or change settings by itself. */
export function ManagerAutoWarning({ levels }: { levels: Levels }) {
  const risky = riskyAutoActions(levels)
  if (risky.length === 0) return null
  return (
    <div data-testid="manager-auto-warning" role="status" className="flex items-start gap-2.5 rounded-xl border bg-status-warn/8 px-4 py-3 text-sm">
      <TriangleAlertIcon className="mt-0.5 size-4 shrink-0 text-status-warn-text" aria-hidden />
      <p>
        The board manager applies <span className="font-mono">{risky.join(', ')}</span> by itself, without asking. Closing, cancelling and changing settings are
        not always easy to take back. Undo in the board toolbar covers only the most recent automatic action, for 24 hours, and does not restore a
        closed issue’s local run history. Set the action back to suggest to stay in control.
      </p>
    </div>
  )
}
