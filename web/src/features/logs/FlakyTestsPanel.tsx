import { useQuery } from '@tanstack/react-query'
import { FlaskConicalIcon } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useLocation } from 'react-router'
import { Hint } from '@/components/hint'
import { Skeleton } from '@/components/ui/skeleton'
import { LoadError } from '@/features/settings/layout'
import { api, qk } from '@/lib/api/client'
import type { FlakyState, FlakyTest } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'

const STATE_CLS: Record<FlakyState, string> = {
  active: 'bg-amber-500/15 text-amber-700 dark:text-amber-300',
  quarantined: 'bg-destructive/10 text-destructive',
  unproven: 'bg-amber-500/15 text-amber-700 dark:text-amber-300',
  dormant: 'bg-muted text-muted-foreground',
  fixed: 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300',
}

const STATE_LABEL: Record<FlakyState, string> = { active: 'active', quarantined: 'quarantined', unproven: 'fix not proven', dormant: 'dormant', fixed: 'fixed' }

const TABS: { state: FlakyState; label: string }[] = [
  { state: 'active', label: 'Active' },
  { state: 'quarantined', label: 'Quarantined' },
  { state: 'unproven', label: 'Fix not proven' },
  { state: 'dormant', label: 'Dormant' },
  { state: 'fixed', label: 'Fixed' },
]

function day(ts: string): string {
  const d = new Date(ts)
  return Number.isNaN(d.getTime()) ? ts : d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

function quarantine(t: FlakyTest): string {
  if (t.days_quarantined === null) return '—'
  return t.days_quarantined === 1 ? '1 day' : `${t.days_quarantined} days`
}

const SOURCE_LABEL: Record<string, string> = { check: 'Local check', repair: 'Repair', nightly: 'Nightly', base: 'Base run' }

/** Where the occurrences came from, newest first, each place once: CI (a retry, a rerun or the quarantine job), a local
 * check, or a Repair step. */
function seenIn(t: FlakyTest): string {
  const labels = t.occurrences.map((o) => SOURCE_LABEL[o.source] ?? 'CI')
  return [...new Set(labels)].join(', ') || '—'
}

/** The source of the newest occurrence (the API lists them newest first). */
function lastSource(t: FlakyTest): string {
  const o = t.occurrences[0]
  return o ? (SOURCE_LABEL[o.source] ?? 'CI') : '—'
}

/** True when the occurrences came from more than one place, so the newest one is worth naming. */
function hasManySources(t: FlakyTest): boolean {
  return new Set(t.occurrences.map((o) => SOURCE_LABEL[o.source] ?? 'CI')).size > 1
}

/** "Last seen" of a row; a dormant one says since when it has been quiet. */
function lastSeen(t: FlakyTest): string {
  return t.state === 'dormant' ? `not seen since ${day(t.last_seen)}` : day(t.last_seen)
}

/** What made the test flaky, from the Coder of its last merged fix. Plain visible text, so it reads on a phone too. "Last cause" on
 * a row that is not fixed: the test flaked again after that fix. */
function Cause({ t }: { t: FlakyTest }) {
  if (!t.cause) return null
  return (
    <p data-testid="flaky-cause" className="mt-1 font-sans text-xs break-normal wrap-anywhere text-muted-foreground">
      <span className="font-medium text-foreground">{t.state === 'fixed' ? 'Cause' : 'Last cause'}:</span> {t.cause}
    </p>
  )
}

/** The failure text of the newest occurrence that kept one (a retried test that passed on its retry still has it). */
function FailureText({ t }: { t: FlakyTest }) {
  const occ = t.occurrences.find((o) => o.excerpt)
  if (!occ) return null
  return (
    <details data-testid="flaky-excerpt" className="mt-1 font-sans">
      <summary className="cursor-pointer rounded-sm text-xs text-muted-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring">Failure text · {SOURCE_LABEL[occ.source] ?? 'CI'} · {day(occ.date)}</summary>
      <pre className="mt-1 max-h-64 overflow-auto rounded-md bg-muted p-2 text-xs break-words whitespace-pre-wrap">{occ.excerpt}</pre>
    </details>
  )
}

/** "Seen in 2 runs (1 under load)": one run counts once, whatever the sources. The card (`long`) says the window out loud,
 * because a tooltip is out of reach on touch. */
function seenRuns(t: FlakyTest, long = false): string {
  const base = long && t.runs === 0 ? 'Not seen in a run in the last 7 days'
    : `Seen in ${t.runs} ${t.runs === 1 ? 'run' : 'runs'}${long ? ' in the last 7 days' : ''}`
  return t.load_runs > 0 ? `${base} (${t.load_runs} under load)` : base
}

/** The occurrences of a row: date, source, run and step; a load one is marked. */
function Occurrences({ t }: { t: FlakyTest }) {
  if (t.occurrences.length === 0) return null
  return (
    <details data-testid="flaky-occurrences" className="mt-1 font-sans">
      <summary className="cursor-pointer rounded-sm text-xs text-muted-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring">Occurrences ({t.occurrences.length})</summary>
      <ul className="mt-1 space-y-0.5 text-xs text-muted-foreground">
        {t.occurrences.map((o, i) => (
          <li key={`${o.date}-${o.source}-${i}`}>
            {day(o.date)} · {SOURCE_LABEL[o.source] ?? 'CI'}{o.run ? ` · run ${o.run}` : ''}{o.step ? ` · ${o.step}` : ''}{o.load ? ' · under load' : ''}{o.seed != null ? ` · seed ${o.seed} (MIFAL_TEST_SEED=${o.seed})` : ''}
          </li>
        ))}
      </ul>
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
  if (!t.fix_ticket && !t.prior_ticket) return <>—</>
  const link = (n: number) => (
    <Link to={`${repoPath(repo)}?issue=${n}`} className="underline underline-offset-4 touch-target-inline">#{n}</Link>
  )
  return (
    <>
      {t.fix_ticket ? link(t.fix_ticket) : '—'}
      {t.prior_ticket ? <span data-testid="flaky-prior" className="block text-xs text-muted-foreground">earlier attempt (not proven): {link(t.prior_ticket)}</span> : null}
    </>
  )
}

const VISIBLE = 10

/** The flaky-test registry (docs/flaky-tests.md): every test seen to fail and then pass on the same commit. Hidden while
 * the registry is empty, so a repo without flakes sees nothing new on its Logs page. */
export function FlakyTestsPanel() {
  const repo = useRepoId()
  const query = useQuery({ queryKey: qk.flakyTests(repo), queryFn: () => api.listFlakyTests(repo), staleTime: 15_000 })
  const [all, setAll] = useState(false)
  const [state, setState] = useState<FlakyState>('active')
  // the board's banners link to /logs#flaky-tests: the panel loads async, so scroll to it and focus its heading once it is there
  const { hash } = useLocation()
  const title = useRef<HTMLHeadingElement>(null)
  const ready = (query.data?.length ?? 0) > 0
  useEffect(() => {
    if (hash !== '#flaky-tests' || !ready) return
    title.current?.scrollIntoView?.({ block: 'start' })
    title.current?.focus({ preventScroll: true })
  }, [hash, ready])
  if (query.isError) {
    return (
      <div className="mb-8">
        <LoadError title="Couldn’t load the flaky tests" error={query.error} onRetry={() => void query.refetch()}
          retrying={query.isFetching} testId="flaky-error" />
      </div>
    )
  }
  if (query.isPending) {
    return (
      <section data-testid="flaky-skeleton" aria-busy="true" aria-label="Loading the flaky tests" className="mb-8">
        <Skeleton className="mb-3 h-6 w-40" />
        <Skeleton className="h-24 w-full" />
      </section>
    )
  }
  const every = query.data ?? []
  if (every.length === 0) return null
  const counts = Object.fromEntries(TABS.map((t) => [t.state, every.filter((r) => r.state === t.state).length])) as Record<FlakyState, number>
  const shown = every.filter((r) => r.state === state)
  const rows = all ? shown : shown.slice(0, VISIBLE)
  const dim = (t: FlakyTest) => (t.state === 'dormant' ? 'opacity-60' : undefined)
  return (
    <section id="flaky-tests" data-testid="flaky-panel" aria-labelledby="flaky-title" className="mb-8 scroll-mt-20">
      <h2 id="flaky-title" ref={title} tabIndex={-1} className="mb-1 outline-none flex items-center gap-2 text-base font-semibold">
        <FlaskConicalIcon className="size-4 text-muted-foreground" aria-hidden /> Flaky tests
      </h2>
      <p className="mb-3 text-sm text-muted-foreground">
        Tests that failed and then passed on the same commit. A fix that mifal could not prove (“Fix not proven”) does not make a test fixed: it turns fixed after 14 quiet days, and a new failure opens a new ticket that links the old one. A test that keeps failing is quarantined with a 7-day deadline; its fix ticket waits at the bottom of Ready until then. A test not seen for 7 days with no open fix ticket goes dormant; a new flake makes it active again.
      </p>
      <div role="group" aria-label="Show tests that are" className="mb-3 flex flex-wrap gap-2">
        {TABS.map((tab) => (
          <button key={tab.state} type="button" data-testid={`flaky-tab-${tab.state}`} aria-pressed={state === tab.state}
            onClick={() => { setState(tab.state); setAll(false) }}
            className={cn('rounded-md border px-3 py-1.5 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
              state === tab.state ? 'border-foreground bg-foreground text-background' : 'bg-card text-muted-foreground hover:text-foreground')}>
            {tab.label} ({counts[tab.state]})
          </button>
        ))}
      </div>
      {shown.length === 0 && (
        <p data-testid="flaky-empty" role="status" className="rounded-xl border bg-card px-4 py-3 text-sm text-muted-foreground">No {state} flaky tests</p>
      )}
      {shown.length > 0 && <div className="hidden overflow-x-auto rounded-xl border bg-card md:block">
        <table className="w-full text-sm">
          <thead className="border-b text-left text-xs text-muted-foreground">
            <tr>
              <th scope="col" className="px-4 py-2 font-medium">Test</th>
              <th scope="col" className="px-3 py-2 font-medium">State</th>
              <th scope="col" className="px-3 py-2 font-medium"><Hint text="Runs in the last 7 days">Seen in runs</Hint></th>
              <th scope="col" className="px-3 py-2 font-medium">Source</th>
              <th scope="col" className="px-3 py-2 font-medium">Last seen</th>
              <th scope="col" className="px-3 py-2 font-medium">In quarantine</th>
              <th scope="col" className="px-4 py-2 font-medium">Fix ticket</th>
            </tr>
          </thead>
          <tbody className="divide-y">
            {rows.map((t) => (
              <tr key={t.test_id} data-testid="flaky-row" className={dim(t)}>
                <td className="max-w-[28rem] px-4 py-2 font-mono text-xs break-all">{t.test_id}<Cause t={t} /><FailureText t={t} /><Occurrences t={t} /></td>
                <td className="px-3 py-2"><State t={t} /></td>
                <td className="px-3 py-2 whitespace-nowrap tabular-nums" data-testid="flaky-runs"><Hint text="Runs in the last 7 days">{seenRuns(t)}</Hint></td>
                <td className="px-3 py-2 min-w-32 break-words" data-testid="flaky-source">{seenIn(t)}
                  {hasManySources(t) && <span className="block text-xs text-muted-foreground" data-testid="flaky-last-source">latest: {lastSource(t)}</span>}
                </td>
                <td className="px-3 py-2 whitespace-nowrap">{lastSeen(t)}</td>
                <td className="px-3 py-2 whitespace-nowrap">{quarantine(t)}</td>
                <td className="px-4 py-2"><Ticket t={t} repo={repo} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>}
      {shown.length > 0 && <ul className="divide-y overflow-hidden rounded-xl border bg-card md:hidden">
        {rows.map((t) => (
          <li key={t.test_id} data-testid="flaky-card" className={cn('flex flex-col gap-1.5 px-3 py-3', dim(t))}>
            <span className="font-mono text-xs break-all">{t.test_id}</span>
            <Cause t={t} />
            <State t={t} />
            <FailureText t={t} />
            <Occurrences t={t} />
            <span className="text-xs text-muted-foreground">
              {seenRuns(t, true)} · seen in {seenIn(t)}{hasManySources(t) ? ` (latest: ${lastSource(t)})` : ''} · {t.state === 'dormant' ? lastSeen(t) : `last seen ${day(t.last_seen)}`} · in quarantine {quarantine(t)} · fix ticket <Ticket t={t} repo={repo} />
            </span>
          </li>
        ))}
      </ul>}
      {shown.length > VISIBLE && (
        <button type="button" data-testid="flaky-toggle" onClick={() => setAll((v) => !v)}
          className="mt-2 text-sm font-medium underline underline-offset-4">
          {all ? 'Show fewer' : `Show all ${shown.length}`}
        </button>
      )}
    </section>
  )
}
