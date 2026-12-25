import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useCallback, useMemo } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { Button } from '@/components/ui/button'
import { SiteHeader } from '@/components/site-header'
import { TAB_BAR_PAD } from '@/components/mobile-tab-bar'
import { useIsMobile } from '@/hooks/use-mobile'
import { api, qk } from '@/lib/api/client'
import type { DashLane, DashRun, MergeStageRecord } from '@/lib/api/types'
import { useNow } from '@/lib/format-run'
import { useRepos, useOptionalRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { FilterBar, type RepoOption } from './FilterBar'
import { ActivityPanel } from './ActivityPanel'
import { BrainSection } from './BrainSection'
import { QuestionsSection } from './QuestionsSection'
import { ChallengerSection } from './ChallengerSection'
import { ContextPanel } from './ContextPanel'
import { FailuresPanel } from './FailuresPanel'
import { SpendPanel } from './SpendPanel'
import { KpiRow, KpiSkeleton } from './KpiRow'
import { ceilMinute, emptyFilters, parseFilters, parseSelection, selectionKey, toApiParams, toSearchParams, windowMs, type BoardOption, type DashFilters } from './lib/filters'
import { laneTicket } from './lib/layout'
import { dayRange } from './lib/series'
import { MobileList } from './MobileList'
import { EffortComparison } from './EffortComparison'
import { ModelComparison } from './ModelComparison'
import { PlannerComparison } from './PlannerComparison'
import { ModelTipsTable } from './ModelTipsTable'
import { TipPostmortem } from './TipPostmortem'
import { useScrollToModelTips } from './useScrollToModelTips'
import { ReviewersTable } from './ReviewersTable'
import { RunDrawer, runHref } from './RunDrawer'
import { EmptyWindow, ErrorState, PanelsSkeleton, TimelineSkeleton } from './states'
import { Timeline, TruncatedHint } from './Timeline'
import { usePageTitle } from '@/hooks/use-page-title'

/** The "now" line and the growing bars tick this often (SSE `run` events refresh the data itself). */
const TICK_MS = 5000

export default function DashboardPage() {
  usePageTitle(['Dashboard', useOptionalRepoId()])
  const [params, setParams] = useSearchParams()
  const navigate = useNavigate()
  const filters = useMemo(() => parseFilters(params), [params])
  const mobile = useIsMobile()
  const now = useNow(true, TICK_MS)

  const apiParams = useMemo(() => toApiParams(filters, now), [filters, now])
  const q = useQuery({
    queryKey: qk.dashboard(apiParams),
    queryFn: () => api.getDashboard(apiParams),
    placeholderData: keepPreviousData,
  })
  const reposQ = useRepos()

  const repoOptions: RepoOption[] = useMemo(() => (reposQ.data?.repos ?? []).map((r) => ({ id: r.id, name: r.name })), [reposQ.data])
  // the context panel is per repo: the one filtered on, or the only one there is
  const contextRepo = filters.repos.length === 1 ? filters.repos[0] : filters.repos.length === 0 && repoOptions.length === 1 ? repoOptions[0].id : null
  const boardOpts: BoardOption[] = useMemo(() => {
    const byId = new Map<string, BoardOption>()
    for (const r of reposQ.data?.repos ?? []) {
      for (const w of r.workflows ?? []) {
        const o = byId.get(w.workflow) ?? { id: w.workflow, name: w.name, repos: [] }
        o.repos.push(r.id)
        byId.set(w.workflow, o)
      }
    }
    return [...byId.values()]
  }, [reposQ.data])

  const update = useCallback(
    (patch: Partial<DashFilters>, opts?: { replace?: boolean }) => {
      // changing what is shown closes the drawer unless the patch is about the selection itself
      const next: DashFilters = { ...parseFilters(params), run: 'run' in patch ? (patch.run ?? null) : null, ...patch }
      setParams(toSearchParams(next), { replace: opts?.replace ?? 'run' in patch })
    },
    [params, setParams],
  )
  const reset = useCallback(() => update(emptyFilters()), [update])

  const data = q.data
  useScrollToModelTips(!!data)
  const sel = parseSelection(filters.run)
  const selLane = data && sel ? data.lanes.find((l) => l.repo === sel.repo && laneTicket(l) === sel.ticket) ?? null : null
  const selRun = selLane && sel ? selLane.runs.find((r) => r.seq === sel.seq) ?? null : null
  /** A merge stage opens the merge section of the run page of the run whose PR it merges. */
  const openStage = useCallback((lane: DashLane, stage: MergeStageRecord) => {
    const seq = stage.run_seq ?? lane.runs[lane.runs.length - 1]?.seq
    if (seq != null) navigate(`${runHref(lane, seq)}#merge`)
  }, [navigate])
  const select = useCallback((lane: DashLane, run: DashRun) => update({ run: selectionKey(lane.repo, laneTicket(lane), run.seq) }), [update])

  const zoomDay = useCallback(
    (date: string) => {
      const r = dayRange(date)
      if (r) update({ win: 'custom', from: r.from, to: r.to })
    },
    [update],
  )
  const addRepo = useCallback((id: string) => update({ repos: filters.repos.includes(id) ? filters.repos : [...filters.repos, id] }), [update, filters.repos])
  const addBoard = useCallback(
    (repo: string, workflow: string | null) =>
      update({
        repos: filters.repos.includes(repo) ? filters.repos : [...filters.repos, repo],
        boards: workflow && !filters.boards.includes(workflow) ? [...filters.boards, workflow] : filters.boards,
      }),
    [update, filters.repos, filters.boards],
  )

  const win = windowMs(filters, ceilMinute(now))
  const filtered = filters.repos.length + filters.boards.length > 0 || !!filters.status || !!filters.kind || !!filters.q || !!filters.reason
  const showError = q.isError && !data
  const staleError = q.isError && !!data
  const missingSel = !!data && !!sel && !selRun && !q.isFetching

  return (
    <div className={cn('min-h-dvh', TAB_BAR_PAD)}>
      <SiteHeader />
      <main className="mx-auto flex max-w-[110rem] flex-col gap-4 px-3 py-5 sm:px-6 sm:py-8">
        <div className="flex flex-wrap items-end gap-3">
          <div className="min-w-0 flex-1">
            <h1 className="text-2xl font-semibold tracking-tight">Dashboard</h1>
            <p className="mt-1 text-sm text-muted-foreground">Every ticket and run across your repos. Times are in your local time.</p>
          </div>
          <Button variant="outline" size="sm" nativeButton={false} render={<Link to={filters.repos.length === 1 ? `/time?repo=${encodeURIComponent(filters.repos[0])}` : '/time'} />}>Where the time goes</Button>
          <span aria-live="polite" className={cn('text-xs text-muted-foreground transition-opacity', q.isFetching && data ? 'opacity-100' : 'opacity-0')}>Updating…</span>
        </div>

        <FilterBar filters={filters} repos={repoOptions} boards={boardOpts} mobile={mobile} onChange={update} onReset={reset} />

        {showError ? (
          <ErrorState message={(q.error as Error)?.message ?? ''} onRetry={() => void q.refetch()} retrying={q.isFetching} />
        ) : !data ? (
          <>
            <KpiSkeleton />
            <TimelineSkeleton />
            <PanelsSkeleton />
          </>
        ) : (
          <>
            {staleError && (
              <div role="alert" data-testid="dashboard-stale" className="flex items-center gap-3 rounded-lg border border-status-warn/40 bg-status-warn/10 px-3 py-2 text-sm">
                <span className="min-w-0 flex-1">Couldn't refresh. Showing data from {new Date(q.dataUpdatedAt).toLocaleTimeString()}.</span>
                <Button size="sm" variant="outline" onClick={() => void q.refetch()} disabled={q.isFetching}>Retry</Button>
              </div>
            )}
            {missingSel && (
              <div role="status" data-testid="dashboard-missing-run" className="flex items-center gap-3 rounded-lg border bg-muted/40 px-3 py-2 text-sm">
                <span className="min-w-0 flex-1">That run is outside this view.</span>
                <Button size="sm" variant="outline" onClick={() => update({ run: null })}>Clear</Button>
              </div>
            )}
            <KpiRow data={data} />
            {data.truncated && <TruncatedHint shown={data.lanes.length} total={data.total_lanes} />}
            {data.lanes.length === 0 ? (
              <EmptyWindow
                filtered={filtered}
                canWiden={filters.win !== '30d'}
                onWiden={() => update({ win: '30d', from: null, to: null })}
                onClear={reset}
              />
            ) : mobile ? (
              <MobileList lanes={data.lanes} now={now} selected={filters.run} onSelect={select} onOpenStage={openStage} />
            ) : (
              <Timeline
                lanes={data.lanes}
                now={now}
                from={win.from}
                to={win.to}
                rolling={filters.win !== 'custom'}
                fitKey={`${filters.win}|${filters.from}|${filters.to}`}
                selected={filters.run}
                onSelect={select}
                onOpenStage={openStage}
              />
            )}
            {data.lanes.length > 0 && (
              <div data-testid="panels" className="grid min-w-0 gap-4 md:grid-cols-2 xl:grid-cols-3">
                <ActivityPanel series={data.series} onZoomDay={zoomDay} customWindow={filters.win === 'custom'} onResetWindow={() => update({ win: emptyFilters().win, from: null, to: null })} />
                <FailuresPanel
                  reasons={data.breakdowns.failure_reasons}
                  activeReason={filters.reason}
                  onReason={(reason) => update({ reason })}
                />
                <SpendPanel
                  byRole={data.breakdowns.by_role}
                  byRepo={data.breakdowns.by_repo}
                  byBoard={data.breakdowns.by_board}
                  activeRepos={filters.repos}
                  activeBoards={filters.boards}
                  onRepo={addRepo}
                  onBoard={addBoard}
                />
              </div>
            )}
            {contextRepo && data.lanes.length > 0 && <ContextPanel repo={contextRepo} />}
            {data.breakdowns.reviewers && data.lanes.length > 0 && <ReviewersTable reviewers={data.breakdowns.reviewers} />}
            {data.breakdowns.effort_comparison && data.lanes.length > 0 && <EffortComparison comparison={data.breakdowns.effort_comparison} />}
            {data.breakdowns.model_comparison && data.lanes.length > 0 && <ModelComparison comparison={data.breakdowns.model_comparison} />}
            {data.breakdowns.planner_comparison && data.lanes.length > 0 && <PlannerComparison comparison={data.breakdowns.planner_comparison} />}
            <div id="model-tips" className="flex min-w-0 scroll-mt-20 flex-col gap-4" data-testid="model-tips-section">
              {data.breakdowns.model_tips && data.breakdowns.model_tips.length > 0 && <ModelTipsTable groups={data.breakdowns.model_tips} />}
              {contextRepo && <TipPostmortem repo={contextRepo} from={apiParams.from} to={apiParams.to} tz={apiParams.tz} />}
              {!contextRepo && repoOptions.length > 1 && (
                <p className="rounded-xl border border-dashed px-4 py-3 text-sm text-muted-foreground" data-testid="tip-pick-repo">Pick one repo in the filter to see the post-mortem of its Planner tips.</p>
              )}
            </div>
            <BrainSection from={win.from} to={win.to} repos={filters.repos} repoOptions={repoOptions} tz={apiParams.tz} />
            <QuestionsSection from={win.from} to={win.to} repos={filters.repos} tz={apiParams.tz} />
            <ChallengerSection from={win.from} to={win.to} repos={filters.repos} repoOptions={repoOptions} tz={apiParams.tz} />
          </>
        )}
      </main>
      <RunDrawer
        lane={selLane}
        run={selRun}
        now={now}
        mobile={mobile}
        onClose={() => update({ run: null })}
        onSelectRun={(seq) => selLane && update({ run: selectionKey(selLane.repo, laneTicket(selLane), seq) })}
      />
    </div>
  )
}
