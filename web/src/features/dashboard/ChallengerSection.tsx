import { useQueries, useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import { isFeatureOff } from '@/features/challenger/hooks'
import { api, qk } from '@/lib/api/client'
import type { ChallengeMarker, ChallengerScope } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { ChallengerChart } from './ChallengerChart'
import { NumberTiles, OwnNumbers, pct, pointsChange } from './ChallengerTiles'
import { PanelEmpty, PanelShell } from './PanelShell'
import { ChallengerMark } from '@/features/challenger/ChallengerMark'

const DAY = 86_400_000

interface Props {
  /** the dashboard's window (ms) */
  from: number
  to: number
  /** the repos the filter names; none = every repo */
  repos: string[]
  repoOptions: { id: string; name: string }[]
  tz?: string
}

function Lead({ scope, days }: { scope: ChallengerScope; days: number }) {
  const cur = scope.current
  const change = pointsChange(cur.clean_pass_rate, scope.previous.state === 'ok' ? scope.previous.clean_pass_rate : null)
  return (
    <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1" data-testid="challenger-lead">
      <span className="text-4xl font-semibold tabular-nums" data-testid="lead-value">{pct(cur.clean_pass_rate)}</span>
      <span className="text-sm"><strong>Clean pass rate</strong> <span className="text-muted-foreground">last {days} {days === 1 ? 'day' : 'days'} · {cur.runs} runs</span></span>
      {change != null && (
        <span data-testid="lead-change" className={cn('rounded-full border px-2 py-0.5 text-xs font-medium tabular-nums', change > 0 ? 'text-status-ok-text' : change < 0 ? 'text-status-fail-text' : 'text-muted-foreground')}>
          {change > 0 ? '+' : ''}{change} pts vs the period before
        </span>
      )}
    </div>
  )
}

function RepoTable({ scopes, names }: { scopes: ChallengerScope[]; names: Map<string, string> }) {
  const rows = scopes.filter((s) => s.repo !== 'all')
  if (rows.length < 2) return null
  return (
    <div className="overflow-x-auto" data-testid="challenger-repos">
      <table className="w-full text-xs max-sm:block">
        <caption className="sr-only">The numbers of each repo</caption>
        <thead className="max-sm:sr-only">
          <tr className="text-left text-muted-foreground">
            <th scope="col" className="py-1 pr-3 font-medium">Repo</th>
            <th scope="col" className="py-1 pr-3 text-right font-medium">Runs</th>
            <th scope="col" className="py-1 pr-3 text-right font-medium">Clean pass</th>
            <th scope="col" className="py-1 pr-3 text-right font-medium">Rework share</th>
            <th scope="col" className="py-1 text-right font-medium">Cost per merged</th>
          </tr>
        </thead>
        <tbody className="max-sm:block">
          {rows.map((s) => (
            <tr key={s.repo} data-testid={`challenger-repo-${s.repo}`} className="border-t max-sm:grid max-sm:grid-cols-2 max-sm:gap-x-3 max-sm:py-2">
              <th scope="row" className="py-1.5 pr-3 text-left font-medium max-sm:col-span-2">{names.get(s.repo) ?? s.repo}</th>
              <td className="py-1.5 pr-3 text-right tabular-nums max-sm:text-left"><span className="sm:hidden text-muted-foreground">Runs </span>{s.current.runs}</td>
              <td className="py-1.5 pr-3 text-right tabular-nums max-sm:text-left"><span className="sm:hidden text-muted-foreground">Clean pass </span>{pct(s.current.clean_pass_rate)}</td>
              <td className="py-1.5 pr-3 text-right tabular-nums max-sm:text-left"><span className="sm:hidden text-muted-foreground">Rework </span>{pct(s.current.rework_share)}</td>
              <td className="py-1.5 text-right tabular-nums max-sm:text-left"><span className="sm:hidden text-muted-foreground">Per merged </span>{s.current.cost_per_ticket_usd == null ? '—' : `$${s.current.cost_per_ticket_usd.toFixed(2)}`}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** The Challenger's section of the dashboard (#1203, docs/dashboard.md "Challenger numbers"): the clean pass rate with the
 *  changes it caused, the other four numbers, and the Challenger's own record. Nothing while its toggle is off. */
export function ChallengerSection({ from, to, repos, repoOptions, tz }: Props) {
  const selected = repos.length ? repos : repoOptions.map((r) => r.id)
  // a day per point up to a month, else a week; a bucket with under ten merged tickets has no point
  const bucket: 'day' | 'week' = to - from <= 31 * DAY ? 'day' : 'week'
  const params = { from: new Date(from).toISOString(), to: new Date(to).toISOString(), repo: repos.length ? repos : undefined, tz, bucket }
  const numbers = useQuery({ queryKey: qk.challengerNumbers(params), queryFn: () => api.getChallengerNumbers(params), staleTime: 30_000 })
  const own = useQuery({ queryKey: qk.challengerOwn({ repo: repos }), queryFn: () => api.getChallengerOwn({ repo: repos.length ? repos : undefined }), staleTime: 30_000 })
  const markerQs = useQueries({
    queries: selected.map((repo) => ({ queryKey: qk.challengeMarkers(repo), queryFn: () => api.getChallengeMarkers(repo), staleTime: 60_000 })),
  })
  if (isFeatureOff(numbers.error) || isFeatureOff(own.error)) return null
  const names = new Map(repoOptions.map((r) => [r.id, r.name]))
  const markers: ChallengeMarker[] = markerQs.flatMap((q) => q.data ?? [])
  const scope = numbers.data?.scopes.find((s) => s.repo === (selected.length === 1 ? selected[0] : 'all'))
  const days = Math.max(1, Math.round((to - from) / DAY))
  const board = selected[0]
  return (
    <PanelShell
      title="Challenger" hint="How good the work is, not only whether it ended green" testid="challenger-section" className="min-w-0"
      action={board ? (
        <Button variant="outline" size="sm" nativeButton={false} render={<Link to={repoPath(board, '/challenger')} data-testid="challenger-board-link" />}>
          <ChallengerMark aria-hidden /> Open the board
        </Button>
      ) : undefined}
    >
      <div className="flex flex-col gap-5">
        {numbers.isError ? (
          <PanelEmpty testid="challenger-error">
            <span role="alert">Could not load the Challenger&apos;s numbers. </span>
            <Button type="button" size="sm" variant="outline" className="ml-2" onClick={() => void numbers.refetch()} disabled={numbers.isFetching}>Retry</Button>
          </PanelEmpty>
        ) : numbers.isPending || !scope ? (
          <div className="h-40 animate-pulse rounded-lg bg-muted/50" aria-busy="true" aria-label="Loading" data-testid="challenger-loading" />
        ) : scope.current.state === 'not_enough_data' ? (
          <div data-testid="challenger-not-enough" className="flex flex-col gap-2 rounded-lg border border-dashed p-4">
            <span className="text-3xl font-semibold text-muted-foreground" aria-hidden>—</span>
            <p className="text-sm"><strong>Not enough data yet.</strong> {scope.current.merged_tickets} of {numbers.data.min_tickets} merged tickets so far. The numbers show from {numbers.data.min_tickets}.</p>
            <div className="h-1.5 max-w-xs overflow-hidden rounded-full bg-muted" role="progressbar" aria-valuemin={0} aria-valuemax={numbers.data.min_tickets} aria-valuenow={scope.current.merged_tickets} aria-label="Merged tickets so far">
              <div className="h-full bg-brand" style={{ width: `${Math.min(100, (scope.current.merged_tickets / numbers.data.min_tickets) * 100)}%` }} />
            </div>
          </div>
        ) : (
          <>
            <Lead scope={scope} days={days} />
            <ChallengerChart series={scope.series} markers={markers} from={from} to={to} />
            <p className="-mt-3 flex flex-wrap gap-x-4 text-xs text-muted-foreground" data-testid="challenger-legend">
              <span>Clean pass rate</span>
              <span>◆ change applied from a challenge</span>
            </p>
            <NumberTiles cur={scope.current} prev={scope.previous} />
            {numbers.data && selected.length !== 1 && <RepoTable scopes={numbers.data.scopes} names={names} />}
          </>
        )}
        <div>
          <h3 className="mb-2 flex items-center gap-2 text-sm font-semibold"><ChallengerMark className="size-4 text-brand" aria-hidden />The Challenger&apos;s own numbers</h3>
          {own.isError ? (
            <PanelEmpty testid="challenger-own-error">
              <span role="alert">Could not load the Challenger&apos;s own numbers. </span>
              <Button type="button" size="sm" variant="outline" className="ml-2" onClick={() => void own.refetch()} disabled={own.isFetching}>Retry</Button>
            </PanelEmpty>
          ) : own.data ? <OwnNumbers own={own.data} /> : <div className="h-24 animate-pulse rounded-lg bg-muted/50" aria-busy="true" aria-label="Loading" />}
        </div>
      </div>
    </PanelShell>
  )
}
