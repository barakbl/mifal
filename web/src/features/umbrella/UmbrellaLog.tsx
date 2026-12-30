// The log of automatic decisions, newest first: the first 20, then "Show all" (#1535).
import { useMemo, useState } from 'react'
import { useUmbrellaLog } from './hooks'
import { newestFirst, usd } from './lib'

const SHOWN = 20

function when(at: string): string {
  const d = new Date(at)
  return Number.isNaN(d.getTime()) ? at : d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}

export function UmbrellaLog({ n }: { n: number }) {
  const q = useUmbrellaLog(n)
  const [all, setAll] = useState(false)
  const rows = useMemo(() => newestFirst(q.data?.entries ?? []), [q.data])
  if (q.isError && !q.data) return <p role="alert" className="text-sm text-status-fail-text">The log could not be read: {(q.error as Error).message}</p>
  if (!q.data || rows.length === 0) return null
  const shown = all ? rows : rows.slice(0, SHOWN)
  return (
    <section aria-labelledby="umbrella-log-h" className="space-y-2" data-testid="umbrella-log">
      <h2 id="umbrella-log-h" className="text-sm font-semibold">Log <span className="font-normal text-muted-foreground">newest first</span></h2>
      <ol className="divide-y rounded-lg border bg-card">
        {shown.map((e, i) => (
          <li key={e.id ?? `${e.at}-${i}`} className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 px-3 py-2 text-sm" data-testid="umbrella-log-row" data-kind={e.kind}>
            <time dateTime={e.at} className="font-mono text-xs text-muted-foreground tabular-nums">{when(e.at)}</time>
            <span className="min-w-0 break-words">
              {e.ticket != null && <span className="font-medium">#{e.ticket} </span>}
              {e.text}
              {e.usd != null && e.kind !== 'start' && <span className="text-muted-foreground"> ({usd(e.usd)})</span>}
            </span>
          </li>
        ))}
      </ol>
      {rows.length > SHOWN && (
        <button type="button" className="min-h-11 text-sm font-medium underline-offset-2 hover:underline focus-visible:underline md:min-h-0" onClick={() => setAll((v) => !v)} data-testid="log-show-all">
          {all ? 'Show fewer' : `Show all ${rows.length}`}
        </button>
      )}
    </section>
  )
}
