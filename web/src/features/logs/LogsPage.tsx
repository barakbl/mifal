import { useState } from 'react'
import { Hint } from '@/components/hint'
import { useSearchParams } from 'react-router'
import { RotateCwIcon, ScrollTextIcon } from 'lucide-react'
import { SiteHeader } from '@/components/site-header'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { LoadError, PageHeader } from '@/features/settings/layout'
import type { LogEntry, LogLevel } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { FlakyTestsPanel } from './FlakyTestsPanel'
import { TestTimePanel } from './TestTimePanel'
import { useLogs } from './hooks'
import { ID_RE, REF_CLS, RefLink } from './RefLink'
import { usePageTitle } from '@/hooks/use-page-title'

const LEVELS: LogLevel[] = ['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL']

const LEVEL_CLS: Record<string, string> = {
  DEBUG: 'bg-muted text-muted-foreground',
  INFO: 'bg-sky-500/10 text-sky-700 dark:text-sky-300',
  WARNING: 'bg-amber-500/15 text-amber-700 dark:text-amber-300',
  ERROR: 'bg-destructive/10 text-destructive',
  CRITICAL: 'bg-destructive text-white',
}

function time(ts: string): string {
  const d = new Date(ts)
  return Number.isNaN(d.getTime()) ? ts : d.toLocaleString(undefined, { hour12: false, month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

function Row({ e, onId }: { e: LogEntry; onId: (id: string) => void }) {
  return (
    <li data-testid="log-row" id={e.id ? `log-${e.id}` : undefined} className="px-3 py-2.5 font-mono text-xs sm:px-4">
      <div className="flex flex-col gap-1 sm:flex-row sm:items-baseline sm:gap-3">
        <div className="flex shrink-0 items-center gap-2">
          <span className={cn('inline-flex w-[4.5rem] justify-center rounded px-1.5 py-0.5 text-[10px] font-semibold', LEVEL_CLS[e.level] ?? LEVEL_CLS.DEBUG)}>{e.level}</span>
          <time dateTime={e.ts} className="text-muted-foreground">{time(e.ts)}</time>
        </div>
        <div className="min-w-0 flex-1">
          <p className="break-words whitespace-pre-wrap">{e.message}</p>
          <p className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] text-muted-foreground">
            <span className="truncate">{e.logger}</span>
            {e.id && (
              <Hint text="Show only this line" focusable={false}><button type="button" data-testid="log-id" onClick={() => onId(e.id!)} className={REF_CLS}>
                log:{e.id}
              </button></Hint>
            )}
            {(e.refs ?? []).map((r) => r.startsWith('log:')
              ? <Hint text="Show lines that reference this" focusable={false}><button key={r} type="button" data-testid="log-ref" onClick={() => onId(r.slice(4))} className={REF_CLS}>{r}</button></Hint>
              : <RefLink key={r} refId={r} testId="log-ref" />)}
          </p>
          {e.exc && (
            <details className="mt-1.5">
              <summary className="cursor-pointer text-muted-foreground select-none">Traceback</summary>
              <pre className="mt-1 overflow-x-auto rounded-md bg-muted p-2 text-[11px] leading-relaxed">{e.exc}</pre>
            </details>
          )}
        </div>
      </div>
    </li>
  )
}

function Skeletons() {
  return (
    <div className="space-y-2" aria-busy="true" aria-label="Loading logs">
      {[0, 1, 2, 3, 4].map((i) => <Skeleton key={i} className="h-10 w-full" />)}
    </div>
  )
}

export default function LogsPage() {
  usePageTitle(['Logs'])
  const [level, setLevel] = useState<LogLevel | ''>('')
  const [q, setQ] = useState('')
  const [auto, setAuto] = useState(false)
  const [params, setParams] = useSearchParams()
  const id = params.get('id') ?? ''
  const setId = (v: string) => setParams(ID_RE.test(v) ? { id: v } : {})
  const query = useLogs({ level: level || undefined, q: q.trim() || undefined, id: id || undefined }, auto)
  const entries = query.data?.entries ?? []
  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto max-w-5xl px-4 py-8 sm:px-6 sm:py-10">
        <PageHeader title="Logs" description="Server logs for this repo, newest first." />
        <FlakyTestsPanel />
        <TestTimePanel />
        {id && (
          <p className="mb-3 flex items-center gap-2 text-sm" data-testid="logs-id-filter">
            Showing <span className="font-mono">log:{id}</span> and lines that reference it (level and search filters still apply).
            <Button type="button" variant="outline" size="xs" onClick={() => setId('')}>Clear</Button>
          </p>
        )}
        <div className="mb-4 flex flex-wrap items-center gap-2">
          <Input
            type="search" aria-label="Search logs" placeholder="Search logs" value={q} data-testid="logs-search"
            onChange={(e) => setQ(e.target.value)} className="max-md:h-11 min-w-0 flex-1 basis-48"
          />
          <select
            aria-label="Minimum level" value={level} data-testid="logs-level"
            onChange={(e) => setLevel(e.target.value as LogLevel | '')}
            className="h-8 rounded-lg border border-input bg-transparent px-2.5 text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50 max-md:h-11"
          >
            <option value="">All levels</option>
            {LEVELS.map((l) => <option key={l} value={l}>{l[0] + l.slice(1).toLowerCase()}+</option>)}
          </select>
          <label className="flex items-center gap-2 text-sm text-muted-foreground max-md:h-11">
            <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} data-testid="logs-auto" /> Auto-refresh
          </label>
          <Button type="button" variant="outline" className="max-md:h-11" data-testid="logs-refresh" onClick={() => void query.refetch()} disabled={query.isFetching}>
            <RotateCwIcon className={query.isFetching ? 'animate-spin' : ''} /> Refresh
          </Button>
        </div>
        {query.isPending ? (
          <Skeletons />
        ) : query.isError ? (
          <LoadError title="Couldn’t load the logs" error={query.error as Error} onRetry={() => void query.refetch()} retrying={query.isFetching} testId="logs-error" />
        ) : entries.length === 0 ? (
          <div data-testid="logs-empty" className="flex flex-col items-center rounded-xl border border-dashed bg-card/50 px-6 py-12 text-center">
            <div aria-hidden className="mb-3 grid size-10 place-items-center rounded-full bg-muted text-muted-foreground"><ScrollTextIcon className="size-5" /></div>
            <h3 className="text-sm font-semibold">{level || q ? 'No matching log lines' : 'No logs yet'}</h3>
            <p className="mt-1 max-w-sm text-sm text-balance text-muted-foreground">{level || q ? 'Try a lower level or a different search.' : 'Server activity for this repo shows up here.'}</p>
          </div>
        ) : (
          <>
            <ul data-testid="logs-list" className="divide-y overflow-hidden rounded-xl border bg-card">{entries.map((e, i) => <Row key={`${e.ts}-${i}`} e={e} onId={setId} />)}</ul>
            {query.data?.truncated && <p className="mt-3 text-center text-xs text-muted-foreground">Showing the newest {entries.length} lines. Narrow the search to see older ones.</p>}
          </>
        )}
      </main>
    </div>
  )
}
