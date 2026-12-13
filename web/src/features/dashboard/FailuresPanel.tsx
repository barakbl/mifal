import { Link } from 'react-router'
import { useAttention } from '@/features/inbox/useAttention'
import type { DashFailureReason } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { formatPct, reasonShares } from './lib/series'
import { PanelEmpty, PanelShell } from './PanelShell'

interface Props {
  reasons: DashFailureReason[]
  activeReason: string
  onReason: (reason: string) => void
}

/** One line instead of the old "Needs you" list: the count and the way to the Inbox. */
function InboxLine() {
  const { data } = useAttention()
  const n = data?.counts.total ?? null // null while unknown: no "Nothing needs you" before the list arrives
  return (
    <p data-testid="dashboard-inbox-line" className="mb-4 text-sm text-muted-foreground">
      {n === null ? null : n === 0 ? 'Nothing needs you. ' : <><span className="font-medium text-foreground tabular-nums">{n}</span> {n === 1 ? 'thing needs' : 'things need'} you. </>}
      <Link to="/inbox" className="rounded-sm font-medium text-foreground underline underline-offset-2 outline-none focus-visible:ring-3 focus-visible:ring-ring/50 touch-target-inline">Open the Inbox</Link>
    </p>
  )
}

export function FailuresPanel({ reasons, activeReason, onReason }: Props) {
  const shares = reasonShares(reasons)
  return (
    <PanelShell testid="failures-panel" title="Failures" hint="Why runs fail." className="md:col-span-2 xl:col-span-2">
      <InboxLine />
      <div className="grid min-w-0 gap-5">
        <div className="min-w-0">
          <h3 className="mb-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">Failure reasons</h3>
          {activeReason && (
            <p data-testid="reason-hint" className="mb-2 text-xs text-muted-foreground">
              Showing only <span className="font-mono text-foreground">{activeReason}</span>. Click it again to clear.
            </p>
          )}
          {shares.length === 0 ? (
            <PanelEmpty testid="reasons-empty">No failures in this window.</PanelEmpty>
          ) : (
            <ul className="flex flex-col gap-1">
              {shares.map((r) => (
                <li key={r.reason}>
                  <button
                    type="button"
                    data-testid="reason-row"
                    data-reason={r.reason}
                    aria-pressed={activeReason === r.reason}
                    aria-label={`${r.reason}: ${r.count} ${r.count === 1 ? 'failure' : 'failures'}, ${formatPct(r.pct)}. Filter by this reason`}
                    onClick={() => onReason(activeReason === r.reason ? '' : r.reason)}
                    className={cn('w-full rounded-lg px-2 py-1.5 text-left outline-none transition-colors hover:bg-muted/60 focus-visible:ring-2 focus-visible:ring-ring max-md:min-h-11', activeReason === r.reason && 'bg-muted ring-1 ring-border')}
                  >
                    <span className="flex items-baseline justify-between gap-3 text-sm">
                      <span className="min-w-0 truncate font-mono text-xs">{r.reason}</span>
                      <span className="shrink-0 tabular-nums text-xs text-muted-foreground"><span className="font-medium text-foreground">{r.count}</span> · {formatPct(r.pct)}</span>
                    </span>
                    <span aria-hidden className="mt-1 block h-1.5 overflow-hidden rounded-full bg-muted">
                      <span className="block h-full rounded-full bg-status-fail" style={{ width: `${Math.max(r.pct, 2)}%` }} />
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </PanelShell>
  )
}
