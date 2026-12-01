import { CircleAlertIcon, CircleSlashIcon, HourglassIcon, type LucideIcon } from 'lucide-react'
import type { DashAttention, DashFailureReason, RunStatus } from '@/lib/api/types'
import { formatRelative } from '@/lib/format-run'
import { cn } from '@/lib/utils'
import { formatPct, reasonShares } from './lib/series'
import { PanelEmpty, PanelShell } from './PanelShell'

const ATTENTION: Partial<Record<RunStatus, { label: string; icon: LucideIcon; cls: string }>> = {
  waiting: { label: 'Waiting for your review', icon: HourglassIcon, cls: 'text-brand' },
  failed: { label: 'Failed', icon: CircleAlertIcon, cls: 'text-status-fail-text' },
  interrupted: { label: 'Interrupted', icon: CircleSlashIcon, cls: 'text-status-warn-text' },
}

interface Props {
  reasons: DashFailureReason[]
  attention: DashAttention[]
  activeReason: string
  now: number
  onReason: (reason: string) => void
  onOpenRun: (a: DashAttention) => void
}

export function FailuresPanel({ reasons, attention, activeReason, now, onReason, onOpenRun }: Props) {
  const shares = reasonShares(reasons)
  return (
    <PanelShell testid="failures-panel" title="Failures & attention" hint="Why runs fail, and the runs that need you." className="md:col-span-2 xl:col-span-2">
      <div className="grid min-w-0 gap-5 lg:grid-cols-2">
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
        <div className="min-w-0">
          <h3 className="mb-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">Needs you</h3>
          {attention.length === 0 ? (
            <PanelEmpty testid="attention-empty">Nothing needs your attention.</PanelEmpty>
          ) : (
            <ul className="flex flex-col gap-1">
              {attention.map((a) => {
                const meta = ATTENTION[a.status] ?? { label: a.status, icon: CircleAlertIcon, cls: 'text-muted-foreground' }
                const Icon = meta.icon
                const name = `${a.issue_number ? `#${a.issue_number}` : a.ticket} ${a.title}`.trim()
                return (
                  <li key={`${a.repo}:${a.ticket}:${a.seq}`}>
                    <button
                      type="button"
                      data-testid="attention-item"
                      data-run={`${a.repo}:${a.ticket}:${a.seq}`}
                      aria-label={`${name}, ${a.repo_name}, ${meta.label}, ${formatRelative(a.at, now)}. Open run`}
                      onClick={() => onOpenRun(a)}
                      className="flex w-full min-w-0 items-start gap-2 rounded-lg px-2 py-1.5 text-left outline-none transition-colors hover:bg-muted/60 focus-visible:ring-2 focus-visible:ring-ring max-md:min-h-11"
                    >
                      <Icon aria-hidden className={cn('mt-0.5 size-4 shrink-0', meta.cls)} />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-sm">{name}</span>
                        <span className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-muted-foreground">
                          <span className="inline-flex h-[18px] max-w-full items-center rounded-full bg-muted px-1.5 text-[10.5px] font-medium text-foreground/80"><span className="truncate">{a.repo_name}</span></span>
                          <span className="text-foreground">{meta.label}</span>
                          {a.reason && <span className="font-mono">{a.reason}</span>}
                        </span>
                      </span>
                      <span className="shrink-0 pt-0.5 text-xs tabular-nums text-muted-foreground">{formatRelative(a.at, now)}</span>
                    </button>
                  </li>
                )
              })}
            </ul>
          )}
        </div>
      </div>
    </PanelShell>
  )
}
