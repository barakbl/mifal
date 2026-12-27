import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useLocation } from 'react-router'
import { SearchXIcon, TriangleAlertIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty'
import { Skeleton } from '@/components/ui/skeleton'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { HttpError } from '@/lib/api/client'
import { ActivityFeed } from './ActivityFeed'
import { ChallengerView } from './ChallengerView'
import { scrollToMerge, scrollToStep } from './common'
import { ContextSummary } from './ContextSummary'
import { DecisionsHold } from './DecisionsHold'
import { FlowStrip } from './FlowStrip'
import { useRun, useRunBoard, useRunList } from './hooks'
import { MergeSection } from './MergeSection'
import { buildFlow, buildMergeStages, defaultExpanded, mergeHeaderState, stepHash, stepIdFromHash } from './lib/model'
import { AutonomousPage } from '@/features/umbrella/AutonomousPage'
import { RunChat } from './RunChat'
import { ResearchDocument } from './ResearchDocument'
import { RunHeader } from './RunHeader'
import { StackStrip } from './StackStrip'
import { WebAccessBanner } from './WebAccessBanner'
import { StepTimeBanner } from './StepTimeBanner'
import { FixProofNote } from './FixProofNote'
import { WhereToLook } from './WhereToLook'
import { Timeline } from './Timeline'

export function RunSkeleton() {
  return (
    <div className="space-y-5" aria-busy="true" aria-label="Loading run" data-testid="run-skeleton">
      <div className="space-y-2.5">
        <Skeleton className="h-7 w-3/4" />
        <div className="flex gap-2"><Skeleton className="h-6 w-24 rounded-full" /><Skeleton className="h-6 w-20 rounded-full" /></div>
        <Skeleton className="h-4 w-2/3" />
      </div>
      <Skeleton className="h-9 w-full" />
      <div className="space-y-2">{[0, 1, 2, 3, 4].map((i) => <Skeleton key={i} className="h-14 w-full" />)}</div>
    </div>
  )
}

function setHash(id: string | null) {
  try {
    const url = window.location.pathname + window.location.search + (id ? `#${stepHash(id)}` : '')
    window.history.replaceState(window.history.state, '', url)
  } catch { /* ignore */ }
}

export interface RunViewProps {
  ticket: string
  seq: number
  /** switch to another run of the same ticket (sheet: update ?run=, page: navigate) */
  onSelectSeq: (seq: number) => void
}

/** Keyed by run so expansion state never leaks between runs. */
export function RunView(props: RunViewProps) {
  return <RunViewInner key={`${props.ticket}/${props.seq}`} {...props} />
}

function RunViewInner({ ticket, seq, onSelectSeq }: RunViewProps) {
  const run = useRun(ticket, seq)
  const runs = useRunList(ticket)
  const detail = run.data
  // null = follow the defaults (running step, failed step); once the user toggles, the set is theirs
  const [explicit, setExplicit] = useState<Set<string> | null>(() => {
    const id = stepIdFromHash(window.location.hash)
    return id ? new Set([id]) : null
  })
  const pendingScroll = useRef<string | null>(stepIdFromHash(window.location.hash))
  const [tab, setTab] = useState<'timeline' | 'activity'>('timeline')

  const derived = useMemo(() => (detail ? new Set(defaultExpanded(detail.record)) : new Set<string>()), [detail])
  const expanded = explicit ?? derived

  const toggle = useCallback((id: string) => {
    setExplicit((cur) => {
      const base = new Set(cur ?? derived)
      if (base.has(id)) { base.delete(id); setHash(null) } else { base.add(id); setHash(id) }
      return base
    })
  }, [derived])

  const goto = useCallback((id: string) => {
    setTab('timeline')
    setExplicit((cur) => new Set([...(cur ?? derived), id]))
    setHash(id)
    window.setTimeout(() => scrollToStep(id), 30)
  }, [derived])

  // deep link: scroll once the rows exist
  useEffect(() => {
    if (detail && pendingScroll.current) {
      const id = pendingScroll.current
      pendingScroll.current = null
      window.setTimeout(() => scrollToStep(id), 50)
    }
  }, [detail])

  const loc = useLocation()
  useEffect(() => {
    const onHash = (hash: string) => {
      const id = stepIdFromHash(hash)
      if (id) { setTab('timeline'); setExplicit((cur) => new Set([...(cur ?? derived), id])); window.setTimeout(() => scrollToStep(id), 30) }
    }
    const listener = () => onHash(window.location.hash)
    window.addEventListener('hashchange', listener)
    return () => window.removeEventListener('hashchange', listener)
  }, [derived])
  // router navigations (e.g. a ref link in the Activity feed) use pushState and fire no hashchange
  useEffect(() => {
    const id = stepIdFromHash(loc.hash)
    if (id) { setTab('timeline'); setExplicit((cur) => new Set([...(cur ?? derived), id])); window.setTimeout(() => scrollToStep(id), 30) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loc.key, loc.hash])

  // a link to `#merge` (the dashboard's merge segments) scrolls to the Merge section once it exists
  const hasMerge = (detail?.merge_stages?.length ?? 0) > 0
  useEffect(() => {
    if (hasMerge && loc.hash === '#merge') window.setTimeout(() => document.getElementById('merge')?.scrollIntoView({ block: 'start' }), 50)
  }, [hasMerge, loc.hash])

  const flow = useMemo(() => (detail ? buildFlow(detail.columns, detail.record.steps, detail.workflow) : []), [detail])
  const board = useRunBoard(detail?.record.workflow_id, detail?.record.kind)
  const stages = useMemo(() => {
    if (!detail) return []
    const merge = mergeHeaderState(detail.record, detail.merge_stages, board.data)
    const verifySeq = board.data?.cards.find((c) => c.number === Number(detail.record.ticket))?.verify?.seq
    return buildMergeStages(detail.record, merge, board.data).map((s) => (s.id === 'verify' ? { ...s, canOpen: verifySeq != null } : s.id === 'merge' ? { ...s, canOpen: hasMerge } : s))
  }, [detail, board.data, hasMerge])
  const gotoStage = useCallback((id: 'merge' | 'verify') => {
    if (id === 'merge') { scrollToMerge(); return }
    const seq = board.data?.cards.find((c) => c.number === Number(detail?.record.ticket))?.verify?.seq
    if (seq != null) onSelectSeq(seq)
  }, [board.data, detail, onSelectSeq])

  if (run.isPending) return <RunSkeleton />
  if (run.isError && !detail) {
    const notFound = run.error instanceof HttpError && run.error.status === 404
    return (
      <Empty className="min-h-72 border" data-testid={notFound ? 'run-not-found' : 'run-error'}>
        <EmptyHeader>
          <EmptyMedia variant="icon">{notFound ? <SearchXIcon /> : <TriangleAlertIcon />}</EmptyMedia>
          <EmptyTitle>{notFound ? 'Run not found' : 'Could not load the run'}</EmptyTitle>
          <EmptyDescription>
            {notFound ? `There is no run ${seq} for ${ticket === 'explore' ? 'the explorer' : `issue #${ticket}`}. It may have been deleted.` : (run.error as Error).message}
          </EmptyDescription>
        </EmptyHeader>
        {!notFound && <Button variant="outline" size="sm" onClick={() => void run.refetch()}>Retry</Button>}
      </Empty>
    )
  }
  if (!detail) return <RunSkeleton />
  const r = detail.record
  const isResearch = r.status === 'succeeded' && !!detail.workflow?.nodes.some((n) => n.type === 'end' && n.deliver === false)

  const autonomousPage = r.kind === 'umbrella' && detail.autonomous_seq === seq
  // another run of an autonomous umbrella (a gate review, a fix run): one line to its page
  const toPage = detail.autonomous_seq != null && detail.autonomous_seq !== seq ? detail.autonomous_seq : null
  return (
    <div className="@container space-y-5" data-testid="run-view" data-run-status={r.status}>
      {autonomousPage && <AutonomousPage n={Number(ticket)} />}
      {toPage != null && (
        <p className="rounded-lg border bg-card px-3 py-2 text-sm" data-testid="to-umbrella-page">
          This ticket is an autonomous umbrella. <button type="button" className="min-h-11 font-medium underline underline-offset-2 md:min-h-0" onClick={() => onSelectSeq(toPage)}>Open its page</button>
        </p>
      )}
      <div className="space-y-5 @lg:grid @lg:grid-cols-[minmax(0,1fr)_26.25rem] @lg:items-start @lg:gap-5 @lg:space-y-0" data-testid="run-summary-grid">
        <RunHeader detail={detail} runs={runs.data ?? []} onSelectSeq={onSelectSeq} onGotoStep={goto} />
        {r.kind !== 'explore' && r.kind !== 'umbrella' && <ChallengerView ticket={ticket} seq={seq} status={r.status} />}
      </div>
      <WebAccessBanner record={r} />
      <StepTimeBanner record={r} />
      <StackStrip stack={detail.stack} ticket={ticket} />
      <ContextSummary ticket={ticket} seq={seq} onGotoStep={goto} />
      <WhereToLook block={r.where_to_look} onGotoStep={goto} />
      <FixProofNote record={r} />
      {isResearch && <ResearchDocument ticket={ticket} seq={seq} />}
      {r.kind !== 'explore' && r.kind !== 'umbrella' && <RunChat ticket={ticket} seq={seq} onSelectSeq={onSelectSeq} research={isResearch} />}
      {r.kind !== 'explore' && r.kind !== 'umbrella' && <DecisionsHold ticket={ticket} seq={seq} steps={r.steps} onSelectSeq={onSelectSeq} />}
      <FlowStrip columns={flow} status={r.status} onSelect={goto} stages={stages} onStage={gotoStage}
        stagesPending={r.kind === 'issue' && !!r.workflow_id && r.status !== 'failed' && r.status !== 'cancelled' && board.isLoading} />
      <Tabs value={tab} onValueChange={(v) => setTab(v as 'timeline' | 'activity')}>
        <TabsList variant="line" className="h-8 border-b w-full justify-start rounded-none pb-0.5" aria-label="Run sections">
          <TabsTrigger value="timeline" className="flex-none px-3">Timeline<span className="font-mono text-[10px] text-muted-foreground">{r.steps.length}</span></TabsTrigger>
          <TabsTrigger value="activity" className="flex-none px-3">Activity</TabsTrigger>
        </TabsList>
        <TabsContent value="timeline" className="pt-3">
          {r.status === 'queued' && r.steps.length === 0 ? (
            <p className="rounded-lg border border-dashed py-10 text-center text-sm text-muted-foreground">This run is queued. Steps appear here as soon as it starts.</p>
          ) : (
            <Timeline detail={detail} expanded={expanded} onToggle={toggle} />
          )}
        </TabsContent>
        <TabsContent value="activity" className="pt-4">
          <ActivityFeed ticket={ticket} seq={seq} />
        </TabsContent>
      </Tabs>
      {detail.merge_stages && detail.merge_stages.length > 0 ? (
        <MergeSection ticket={ticket} seq={seq} stages={detail.merge_stages} testsProgress={detail.step_progress?.['merge-tests']} />
      ) : stages.some((s) => s.id === 'merge') && (
        <section id="merge" data-testid="merge-shell" className="scroll-mt-4 rounded-lg border border-dashed px-4 py-3 text-sm text-muted-foreground">
          Waiting for the merge manager. Merge steps appear here once it starts.
        </section>
      )}
    </div>
  )
}
