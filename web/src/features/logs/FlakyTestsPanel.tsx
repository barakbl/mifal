import { useQuery } from '@tanstack/react-query'
import { FlaskConicalIcon } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import { LoadError } from '@/features/settings/layout'
import { api, qk } from '@/lib/api/client'
import type { FlakyState, FlakyTest } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'

const STATE_CLS: Record<FlakyState, string> = {
  active: 'bg-amber-500/15 text-amber-700 dark:text-amber-300',
  quarantined: 'bg-destructive/10 text-destructive',
  fixed: 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300',
}

const STATE_LABEL: Record<FlakyState, string> = { active: 'flaky', quarantined: 'quarantined', fixed: 'fixed' }

function day(ts: string): string {
  const d = new Date(ts)
  return Number.isNaN(d.getTime()) ? ts : d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

function quarantine(t: FlakyTest): string {
  if (t.days_quarantined === null) return '—'
  return t.days_quarantined === 1 ? '1 day' : `${t.days_quarantined} days`
}

const SOURCE_LABEL: Record<string, string> = { check: 'Local check', repair: 'Repair', nightly: 'Nightly' }

/** Where the occurrences came from, newest first, each place once: CI (a retry, a rerun or the quarantine job), a local
 * check, or a Repair step. */
function seenIn(t: FlakyTest): string {
  const labels = t.occurrences.map((o) => SOURCE_LABEL[o.source] ?? 'CI')
  return [...new Set(labels)].join(', ') || '—'
}

/** The failure text of the newest occurrence that kept one (a retried test that passed on its retry still has it). */
function FailureText({ t }: { t: FlakyTest }) {
  const occ = t.occurrences.find((o) => o.excerpt)
  if (!occ) return null
  return (
    <details data-testid="flaky-excerpt" className="mt-1 font-sans">
      <summary className="cursor-pointer text-xs text-muted-foreground max-md:min-h-11 max-md:leading-[2.75rem]">Failure text</summary>
      <pre className="mt-1 max-h-64 overflow-auto rounded-md bg-muted p-2 text-xs break-words whitespace-pre-wrap">{occ.excerpt}</pre>
    </details>
  )
}

function State({ t }: { t: FlakyTest }) {
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      <span className={cn('inline-flex rounded px-1.5 py-0.5 text-xs font-semibold capitalize', STATE_CLS[t.state])}>{STATE_LABEL[t.state]}</span>
      {t.overdue && <span className="text-xs font-medium text-destructive">over 7 days</span>}
    </span>
  )
}

function Ticket({ t, repo }: { t: FlakyTest; repo: string }) {
  if (!t.fix_ticket) return <>—</>
  return (
    <Link to={`${repoPath(repo)}?issue=${t.fix_ticket}`} className="underline underline-offset-4">#{t.fix_ticket}</Link>
  )
}

const VISIBLE = 10

/** The flaky-test registry (docs/flaky-tests.md): every test seen to fail and then pass on the same commit. Hidden while
 * the registry is empty, so a repo without flakes sees nothing new on its Logs page. */
export function FlakyTestsPanel() {
  const repo = useRepoId()
  const query = useQuery({ queryKey: qk.flakyTests(repo), queryFn: () => api.listFlakyTests(repo), staleTime: 15_000 })
  const [all, setAll] = useState(false)
  if (query.isError) {
    return (
      <div className="mb-8">
        <LoadError title="Couldn’t load the flaky tests" error={query.error} onRetry={() => void query.refetch()}
          retrying={query.isFetching} testId="flaky-error" />
      </div>
    )
  }
  const every = query.data ?? []
  if (every.length === 0) return null
  const rows = all ? every : every.slice(0, VISIBLE)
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
              <th scope="col" className="px-3 py-2 font-medium">Seen in</th>
              <th scope="col" className="px-3 py-2 font-medium">Last seen</th>
              <th scope="col" className="px-3 py-2 font-medium">In quarantine</th>
              <th scope="col" className="px-4 py-2 font-medium">Fix ticket</th>
            </tr>
          </thead>
          <tbody className="divide-y">
            {rows.map((t) => (
              <tr key={t.test_id} data-testid="flaky-row">
                <td className="max-w-[28rem] px-4 py-2 font-mono text-xs break-all">{t.test_id}<FailureText t={t} /></td>
                <td className="px-3 py-2"><State t={t} /></td>
                <td className="px-3 py-2 text-right tabular-nums">{t.count}</td>
                <td className="px-3 py-2 whitespace-nowrap" data-testid="flaky-source">{seenIn(t)}</td>
                <td className="px-3 py-2 whitespace-nowrap">{day(t.last_seen)}</td>
                <td className="px-3 py-2 whitespace-nowrap">{quarantine(t)}</td>
                <td className="px-4 py-2"><Ticket t={t} repo={repo} /></td>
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
            <FailureText t={t} />
            <span className="text-xs text-muted-foreground">
              {t.count}× · seen in {seenIn(t)} · last seen {day(t.last_seen)} · in quarantine {quarantine(t)} · fix ticket <Ticket t={t} repo={repo} />
            </span>
          </li>
        ))}
      </ul>
      {every.length > VISIBLE && (
        <button type="button" data-testid="flaky-toggle" onClick={() => setAll((v) => !v)}
          className="mt-2 text-sm font-medium underline underline-offset-4 max-md:min-h-11">
          {all ? 'Show fewer' : `Show all ${every.length}`}
        </button>
      )}
    </section>
  )
}
