import { useQuery } from '@tanstack/react-query'
import { FlaskConicalIcon } from 'lucide-react'
import { api, qk } from '@/lib/api/client'
import type { FlakyState, FlakyTest } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'

const STATE_CLS: Record<FlakyState, string> = {
  active: 'bg-amber-500/15 text-amber-700 dark:text-amber-300',
  quarantined: 'bg-destructive/10 text-destructive',
  fixed: 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300',
}

function day(ts: string): string {
  const d = new Date(ts)
  return Number.isNaN(d.getTime()) ? ts : d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

function quarantine(t: FlakyTest): string {
  if (t.days_quarantined === null) return '—'
  return t.days_quarantined === 1 ? '1 day' : `${t.days_quarantined} days`
}

function State({ t }: { t: FlakyTest }) {
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      <span className={cn('inline-flex rounded px-1.5 py-0.5 text-[11px] font-semibold capitalize', STATE_CLS[t.state])}>{t.state}</span>
      {t.overdue && <span className="text-[11px] font-medium text-destructive">over 7 days</span>}
    </span>
  )
}

const ticket = (t: FlakyTest) => (t.fix_ticket ? `#${t.fix_ticket}` : '—')

/** The flaky-test registry (docs/flaky-tests.md): every test seen to fail and then pass on the same commit. Hidden while
 * the registry is empty, so a repo without flakes sees nothing new on its Logs page. */
export function FlakyTestsPanel() {
  const repo = useRepoId()
  const query = useQuery({ queryKey: qk.flakyTests(repo), queryFn: () => api.listFlakyTests(repo), staleTime: 15_000 })
  const rows = query.data ?? []
  if (query.isError) {
    return <p data-testid="flaky-error" role="alert" className="mb-6 text-sm text-destructive">Couldn’t load the flaky tests.</p>
  }
  if (rows.length === 0) return null
  return (
    <section data-testid="flaky-panel" aria-labelledby="flaky-title" className="mb-8">
      <h2 id="flaky-title" className="mb-1 flex items-center gap-2 text-base font-semibold">
        <FlaskConicalIcon className="size-4 text-muted-foreground" aria-hidden /> Flaky tests
      </h2>
      <p className="mb-3 text-sm text-muted-foreground">
        Tests that failed and then passed on the same commit. A test that keeps failing is quarantined with a 7-day deadline; its fix ticket waits at the bottom of Ready until then.
      </p>
      <div className="hidden overflow-x-auto rounded-xl border bg-card md:block">
        <table className="w-full text-sm">
          <thead className="border-b text-left text-xs text-muted-foreground">
            <tr>
              <th scope="col" className="px-4 py-2 font-medium">Test</th>
              <th scope="col" className="px-3 py-2 font-medium">State</th>
              <th scope="col" className="px-3 py-2 text-right font-medium">Count</th>
              <th scope="col" className="px-3 py-2 font-medium">Last seen</th>
              <th scope="col" className="px-3 py-2 font-medium">In quarantine</th>
              <th scope="col" className="px-4 py-2 font-medium">Fix ticket</th>
            </tr>
          </thead>
          <tbody className="divide-y">
            {rows.map((t) => (
              <tr key={t.test_id} data-testid="flaky-row">
                <td className="max-w-[28rem] px-4 py-2 font-mono text-xs break-all">{t.test_id}</td>
                <td className="px-3 py-2"><State t={t} /></td>
                <td className="px-3 py-2 text-right tabular-nums">{t.count}</td>
                <td className="px-3 py-2 whitespace-nowrap">{day(t.last_seen)}</td>
                <td className="px-3 py-2 whitespace-nowrap">{quarantine(t)}</td>
                <td className="px-4 py-2">{ticket(t)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ul className="divide-y overflow-hidden rounded-xl border bg-card md:hidden">
        {rows.map((t) => (
          <li key={t.test_id} data-testid="flaky-card" className="flex flex-col gap-1.5 px-3 py-3">
            <span className="font-mono text-xs break-all">{t.test_id}</span>
            <State t={t} />
            <span className="text-xs text-muted-foreground">
              {t.count}× · last seen {day(t.last_seen)} · in quarantine {quarantine(t)} · fix ticket {ticket(t)}
            </span>
          </li>
        ))}
      </ul>
    </section>
  )
}
