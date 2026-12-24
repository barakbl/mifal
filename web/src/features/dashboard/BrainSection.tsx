import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import { api, qk } from '@/lib/api/client'
import type { BrainNumber, BrainStatKey, BrainStats } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { BrainChart } from './BrainChart'
import { BRAIN_LABEL, brainListPath, byKey, codeLabel, sinceLabel } from './brainLib'
import { PanelEmpty, PanelShell } from './PanelShell'

interface Props {
  /** the dashboard's window (ms) */
  from: number
  to: number
  /** the repos the filter names; none = every repo */
  repos: string[]
  repoOptions: { id: string; name: string }[]
  tz?: string
}

interface Ctx {
  from: string
  nums: Map<BrainStatKey, BrainNumber>
  path: (key: BrainStatKey) => string | null
}

/** One number that opens its list. "not recorded" (never 0) when the source did not exist for the whole window. */
function Figure({ k, ctx, label, of }: { k: BrainStatKey; ctx: Ctx; label?: string; of?: BrainStatKey }) {
  const n = ctx.nums.get(k)
  if (!n) return null
  const total = of ? ctx.nums.get(of) : undefined
  const to = ctx.path(k)
  const unknown = n.count == null
  const value = unknown ? 'not recorded' : total && total.count != null ? `${n.count} of ${total.count}` : String(n.count)
  const since = !unknown && n.recorded_since && Date.parse(n.recorded_since) > Date.parse(ctx.from) ? sinceLabel(n.recorded_since) : null
  const ofTo = of ? ctx.path(of) : null
  const linkCls = 'rounded-md outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring pointer-coarse:inline-flex pointer-coarse:items-center pointer-coarse:justify-center pointer-coarse:min-h-11 pointer-coarse:min-w-11'
  const split = !unknown && of && total && total.count != null && ofTo && to
  const body = (
    <>
      <span className={cn('tabular-nums', unknown ? 'text-sm text-muted-foreground' : 'text-lg font-semibold')} data-testid={`brain-value-${k}`}>{split ? (
        <>
          <Link to={to} className={linkCls} aria-label={`${n.count}: ${label ?? BRAIN_LABEL[k]}. Open the list`}>{n.count}</Link>{' of '}
          <Link to={ofTo} className={linkCls} aria-label={`${total.count}: ${BRAIN_LABEL[of]}. Open the list`}>{total.count}</Link>
        </>
      ) : value}</span>
      <span className="text-xs text-muted-foreground">{label ?? BRAIN_LABEL[k]}</span>
    </>
  )
  return (
    <div className="flex min-w-0 flex-col gap-0.5" data-testid={`brain-${k}`}>
      {split ? <div className="flex flex-col gap-0.5">{body}</div> : to && !unknown ? (
        <Link to={to} className="flex flex-col gap-0.5 rounded-md outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring" aria-label={`${value}: ${label ?? BRAIN_LABEL[k]}. Open the list`}>{body}</Link>
      ) : <div className="flex flex-col gap-0.5">{body}</div>}
      {since && <span className="text-[11px] text-muted-foreground" data-testid={`brain-since-${k}`}>recorded since {since}</span>}
      {n.reasons.length > 0 && !unknown && (
        <span className="text-[11px] text-muted-foreground" data-testid={`brain-reasons-${k}`}>
          {n.reasons.map((r) => `${codeLabel(r.code)} ${r.count}`).join(' · ')}
        </span>
      )}
    </div>
  )
}

function Total({ k, ctx, text, cls }: { k: BrainStatKey; ctx: Ctx; text: string; cls?: string }) {
  const to = ctx.nums.get(k)?.count == null ? null : ctx.path(k)
  const strong = <strong className={cn('tabular-nums', cls)}>{text}</strong>
  return to ? <Link to={to} className="rounded-md hover:underline focus-visible:ring-2 focus-visible:ring-ring pointer-coarse:inline-flex pointer-coarse:items-center pointer-coarse:justify-center pointer-coarse:min-h-11 pointer-coarse:min-w-11" aria-label={`${text}: ${BRAIN_LABEL[k]}. Open the list`}>{strong}</Link> : strong
}

function Row({ title, hint, children, testid }: { title: string; hint?: string; children: React.ReactNode; testid: string }) {
  return (
    <div data-testid={testid} className="flex flex-col gap-2 border-t pt-3 first:border-t-0 first:pt-0">
      <h3 className="text-sm font-semibold">{title}{hint && <span className="ml-2 text-xs font-normal text-muted-foreground">{hint}</span>}</h3>
      <div className="grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-3 lg:grid-cols-4">{children}</div>
    </div>
  )
}

function Body({ data, ctx }: { data: BrainStats; ctx: Ctx }) {
  const tooFew = data.too_few_failures
  const failures = ctx.nums.get('help.failures')?.count ?? 0
  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm" data-testid="brain-totals">
        <Total k="notes.start" ctx={ctx} text={String(data.totals.start)} /> notes at the start, <Total k="entered.total" ctx={ctx} text={`+${data.totals.entered}`} cls="text-status-ok-text" /> got in, <Total k="left.total" ctx={ctx} text={`−${data.totals.left}`} cls="text-status-fail-text" /> left, <Total k="notes.end" ctx={ctx} text={String(data.totals.end)} /> at the end.
      </p>
      <Row title="Got in" testid="brain-entered">
        <Figure k="entered.total" ctx={ctx} label="all notes that got in" />
        <Figure k="entered.owner" ctx={ctx} />
        <Figure k="entered.judge" ctx={ctx} />
        <Figure k="entered.evidence" ctx={ctx} />
        {(ctx.nums.get('entered.not_recorded')?.count ?? 0) > 0 && <Figure k="entered.not_recorded" ctx={ctx} />}
      </Row>
      <Row title="Not let in" testid="brain-refused">
        <Figure k="not_let_in.owner" ctx={ctx} />
        {data.judge_shown && <Figure k="not_let_in.judge" ctx={ctx} />}
        <Figure k="not_let_in.evidence" ctx={ctx} />
        <Figure k="not_let_in.expired" ctx={ctx} />
      </Row>
      <Row title="Left" testid="brain-left">
        <Figure k="left.total" ctx={ctx} label="all notes that left" />
        <Figure k="left.recheck" ctx={ctx} />
        <Figure k="left.use" ctx={ctx} />
        <Figure k="left.challenger" ctx={ctx} />
        <Figure k="left.owner" ctx={ctx} />
        {(ctx.nums.get('left.not_recorded')?.count ?? 0) > 0 && <Figure k="left.not_recorded" ctx={ctx} />}
      </Row>
      <Row title="Waiting now" hint="not limited to the time range" testid="brain-waiting">
        <Figure k="waiting.owner" ctx={ctx} />
        <Figure k="waiting.second_run" ctx={ctx} />
      </Row>
      {data.weeks.length > 0 && <BrainChart weeks={data.weeks} />}
      <Row title="Do the notes help?" hint="from the Impact measure" testid="brain-help">
        <Figure k="help.reached" ctx={ctx} />
        <Figure k="help.unused" ctx={ctx} />
        {tooFew ? (
          <div className="col-span-2 flex flex-col gap-0.5 sm:col-span-2" data-testid="brain-too-few">
            <span className="text-sm text-muted-foreground">too few to tell</span>
            <span className="text-xs text-muted-foreground">Failures a note warns about: {failures} (the numbers show from 20).</span>
          </div>
        ) : (
          <>
            <Figure k="help.failures" ctx={ctx} />
            <Figure k="help.with_note" ctx={ctx} label="with the note in the prompt" />
            <Figure k="help.missed" ctx={ctx} label="the note was missed" />
          </>
        )}
      </Row>
      {data.judge_shown && (
        <Row title="Is the judge right?" testid="brain-judge">
          <Figure k="judge.let_in_wrong" of="judge.let_in" ctx={ctx} label="it let in, later removed or retired as wrong (within 60 days)" />
          <Figure k="judge.dropped_overruled" of="judge.dropped" ctx={ctx} label="it dropped, you let in anyway" />
        </Row>
      )}
    </div>
  )
}

/** The Brain section of the dashboard (#1357, docs/dashboard.md "Brain"): what got in, what was refused, what left and
 *  what waits, whether the notes help and whether the judge is right. One request; only the repo and time filters apply. */
export function BrainSection({ from, to, repos, repoOptions, tz }: Props) {
  const params = { from: new Date(from).toISOString(), to: new Date(to).toISOString(), repo: repos.length ? repos : undefined, tz }
  const q = useQuery({ queryKey: qk.dashboardBrain(params), queryFn: () => api.getDashboardBrain(params), staleTime: 30_000, placeholderData: keepPreviousData })
  const data = q.data
  const ctx: Ctx | null = data ? {
    from: data.from,
    nums: byKey(data.numbers),
    path: (key) => brainListPath(key, { from: data.from, to: data.to, tz, repos }, repoOptions[0]?.id),
  } : null
  return (
    <PanelShell title="Brain" hint="What got in, what was refused, what left, and whether the judge is right" testid="brain-section" className="min-w-0">
      <div className="flex flex-col gap-3">
        <p className="text-xs text-muted-foreground" data-testid="brain-filter-hint">Only the repo and time range filters apply here.</p>
        {q.isError && !data ? (
          <PanelEmpty testid="brain-error">
            <span role="alert">Could not load the brain numbers. </span>
            <Button type="button" size="sm" variant="outline" className="ml-2" onClick={() => void q.refetch()} disabled={q.isFetching}>Retry</Button>
          </PanelEmpty>
        ) : !data || !ctx ? (
          <div className="h-40 animate-pulse rounded-lg bg-muted/50" aria-busy="true" aria-label="Loading" data-testid="brain-loading" />
        ) : data.empty ? (
          <p className="rounded-lg border border-dashed p-4 text-sm text-muted-foreground" data-testid="brain-empty">
            The brain is empty: no notes yet, none refused and none waiting, so there is nothing to count.
          </p>
        ) : <Body data={data} ctx={ctx} />}
      </div>
    </PanelShell>
  )
}
