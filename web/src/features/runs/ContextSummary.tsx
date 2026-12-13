import { AlertTriangleIcon, GaugeIcon } from 'lucide-react'
import { useRunContext } from './hooks'
import { formatK } from './lib/context'

/** The run page's summary of context (#714): each agent step's peak context, the largest step, a warning chip. */
export function ContextSummary({ ticket, seq, onGotoStep }: { ticket: string; seq: number; onGotoStep: (stepId: string) => void }) {
  const q = useRunContext(ticket, seq)
  const d = q.data
  if (!d || d.steps.length === 0) return null
  const largest = d.steps.find((s) => s.step_id === d.largest)
  return (
    <section aria-label="Context per step" data-testid="run-context" className="space-y-1.5 rounded-lg border bg-card px-3 py-2.5">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
        <span className="inline-flex items-center gap-1 font-medium"><GaugeIcon className="size-3.5" aria-hidden />Context size per step</span>
        {largest && (
          <span className="text-muted-foreground">
            largest: <button type="button" onClick={() => onGotoStep(largest.step_id)} className="rounded font-medium text-foreground underline outline-none focus-visible:ring-2 focus-visible:ring-ring" data-testid="run-context-largest">{largest.node_name}</button> context size {formatK(largest.peak_tokens)}
          </span>
        )}
        {d.warnings > 0 && (
          <span data-testid="run-context-warnings" className="inline-flex items-center gap-1 rounded-full border border-status-warn/35 bg-status-warn/8 px-2 py-0.5 text-[11px] text-status-warn-text">
            <AlertTriangleIcon className="size-3" aria-hidden />{d.warnings} {d.warnings === 1 ? 'warning' : 'warnings'}
          </span>
        )}
      </div>
      <ul className="flex flex-wrap gap-1.5">
        {d.steps.map((s) => (
          <li key={s.step_id}>
            <button
              type="button"
              onClick={() => onGotoStep(s.step_id)}
              data-testid="run-context-step"
              className="inline-flex items-center gap-1.5 rounded-md border px-2 py-1 text-[11px] outline-none hover:bg-muted/60 focus-visible:ring-2 focus-visible:ring-ring max-sm:min-h-11"
              aria-label={`${s.node_name}: context size starts at ${s.start_tokens.toLocaleString()} and peaks at ${s.peak_tokens.toLocaleString()} per turn`}
            >
              <span className="font-medium">{s.node_name}</span>
              <span className="tabular-nums text-muted-foreground">{formatK(s.start_tokens)} → {formatK(s.peak_tokens)} per turn</span>
              {s.warnings.length > 0 && <AlertTriangleIcon className="size-3 text-status-warn-text" aria-label="Has warnings" />}
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}
