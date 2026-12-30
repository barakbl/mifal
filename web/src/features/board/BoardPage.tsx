import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  DndContext, DragOverlay, KeyboardSensor, MouseSensor, TouchSensor, pointerWithin, rectIntersection, useSensor, useSensors,
  type Announcements, type CollisionDetection, type DragEndEvent, type DragOverEvent, type DragStartEvent,
  type KeyboardCoordinateGetter,
} from '@dnd-kit/core'
import { PowerIcon, RotateCwIcon, SearchXIcon, TriangleAlertIcon, WorkflowIcon } from 'lucide-react'
import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router'
import { toast } from 'sonner'
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter,
  AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { RebaseDialog } from './CarriedNote'
import { SiteHeader } from '@/components/site-header'
import { Button, buttonVariants } from '@/components/ui/button'
import { useWorkflowActivation } from '@/features/workflows/activation'
import { isActive, useTypeMap, useWorkflows } from '@/features/workflows/hooks'
import { usePageTitle } from '@/hooks/use-page-title'
import { useIsMobile } from '@/hooks/use-mobile'
import { HttpError, api } from '@/lib/api/client'
import type { BoardCard, WorkflowSummary } from '@/lib/api/types'
import { repoPath, setLastWorkflow, useRepoId, workflowEditorPath } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { WorkflowTypeIcon } from '@/lib/workflow-style'
import { ReviewPanel } from '@/features/review/ReviewPanel'
import { RerunReviewsConfirm } from '@/features/runs/RerunReviewsDialog'
import { BoardBanners } from './Banners'
import { headStartedAt } from './mergeLine'
import { MergeQueueStrip } from './MergeQueueStrip'
import { DeploysPausedBanner } from './prodVerify'
import { BoardColumnView, DragCtx, type DragState } from './BoardColumn'
import { BoardSkeleton } from './BoardSkeleton'
import { BoardToolbar } from './BoardToolbar'
import { BoardCtx, type BoardCtxValue, type PendingConfirm } from './context'
import { useManagerNotes } from './useManagerNotes'
import { useBoard, useBoardActions } from './hooks'
import { ReplaceDialog } from './ReplaceDialog'
import type { ReplaceChoice } from './replaces'
import type { ReplaceFacts } from '@/lib/api/types/issues'
import { canRetryMerge, useRetryMerge } from './merge'
import { SendBackDialog } from '@/features/runs/SendBackDialog'
import { BoardModelSheet } from '@/features/modelpicker/BoardModelSheet'
import { CloseTaskDialog } from './CloseTaskDialog'
import { IssueCardView } from './IssueCard'
import { IssuePreviewSheet } from './IssuePreviewSheet'
import { MobileBoard } from './MobileBoard'
import { Onboarding } from './Onboarding'
import { WorkflowTabs } from './WorkflowTabs'
import { useNets } from '@/features/net/hooks'
import {
  applyBacklogFilter, canDropOn, openSubTickets, dropRefusal, EMPTY_FILTER, groupCards, lineMovePlan, lineMoveStates, planDrop, returnToBacklogConfirm, sendBackBlock, type BacklogFilter, type CardAction,
} from './lib'

// The run view is owned elsewhere and heavy: load it when a run is opened.

/** A touch that starts on a hint (`[data-long-press]`, see components/hint.tsx) is a long-press for the hint, not the start of a drag. */
class CardTouchSensor extends TouchSensor {
  static activators: typeof TouchSensor.activators = [{
    eventName: 'onTouchStart',
    handler: (e, options) => {
      if (e.nativeEvent.target instanceof Element && e.nativeEvent.target.closest('[data-long-press]')) return false
      return TouchSensor.activators[0].handler(e, options)
    },
  }]
}

const RunSheet = lazy(() => import('@/features/runs/RunSheet').then((m) => ({ default: m.RunSheet })))

const RUN_PARAM = /^(explore|\d{1,9})\/(\d{1,6})$/

function parseRun(v: string | null): { ticket: string; seq: number } | null {
  const m = v ? RUN_PARAM.exec(v) : null
  return m ? { ticket: m[1], seq: Number(m[2]) } : null
}

/** Left/right jump between columns, up/down nudge (dnd-kit's default step is a tiny 25px). */
const keyboardCoordinates: KeyboardCoordinateGetter = (event, { context: { active, droppableRects, droppableContainers, collisionRect }, currentCoordinates }) => {
  if (!active || !collisionRect) return undefined
  const code = event.code
  if (code === 'ArrowUp' || code === 'ArrowDown') {
    event.preventDefault()
    return { x: currentCoordinates.x, y: currentCoordinates.y + (code === 'ArrowDown' ? 72 : -72) }
  }
  if (code !== 'ArrowLeft' && code !== 'ArrowRight') return undefined
  event.preventDefault()
  const cols = droppableContainers
    .getEnabled()
    .filter((c) => String(c.id).startsWith('col:'))
    .map((c) => ({ id: c.id, rect: droppableRects.get(c.id) }))
    .filter((c): c is { id: typeof c.id; rect: NonNullable<typeof c.rect> } => !!c.rect)
    .sort((a, b) => a.rect.left - b.rect.left)
  if (cols.length === 0) return undefined
  const cx = collisionRect.left + collisionRect.width / 2
  let cur = cols.findIndex((c) => cx >= c.rect.left && cx <= c.rect.left + c.rect.width)
  if (cur < 0) cur = 0
  const next = cols[Math.min(cols.length - 1, Math.max(0, cur + (code === 'ArrowRight' ? 1 : -1)))]
  return { x: next.rect.left + 8, y: Math.max(next.rect.top + 56, collisionRect.top) }
}

/**
 * Edge auto-scroll while dragging: sideways for the board, vertical for the column list under the pointer.
 * (dnd-kit's built-in autoscroll fights the nested scrollers here, so this is a small explicit loop.)
 */
function useEdgeAutoScroll(enabled: boolean) {
  useEffect(() => {
    if (!enabled) return
    let x = -1
    let y = -1
    let raf = 0
    const onMove = (e: PointerEvent | MouseEvent) => { x = e.clientX; y = e.clientY }
    const onTouch = (e: TouchEvent) => {
      const t = e.touches[0]
      if (t) { x = t.clientX; y = t.clientY }
    }
    const speed = (dist: number, zone: number) => 4 + 18 * Math.min(1, Math.max(0, (zone - dist) / zone))
    const tick = () => {
      if (x >= 0) {
        const sc = document.querySelector<HTMLElement>('[data-testid="board-scroller"]')
        if (sc) {
          const r = sc.getBoundingClientRect()
          const zone = Math.min(110, r.width * 0.12)
          if (x < r.left + zone) sc.scrollLeft -= speed(x - r.left, zone)
          else if (x > r.right - zone) sc.scrollLeft += speed(r.right - x, zone)
        }
        const list = document.elementsFromPoint(x, y).find((el) => el.getAttribute('data-autoscroll') === 'y')
        if (list) {
          const r = list.getBoundingClientRect()
          const zone = Math.min(72, r.height * 0.2)
          if (y < r.top + zone) list.scrollTop -= speed(y - r.top, zone)
          else if (y > r.bottom - zone) list.scrollTop += speed(r.bottom - y, zone)
        }
      }
      raf = requestAnimationFrame(tick)
    }
    window.addEventListener('pointermove', onMove)
    window.addEventListener('mousemove', onMove)
    window.addEventListener('touchmove', onTouch, { passive: true })
    raf = requestAnimationFrame(tick)
    return () => {
      cancelAnimationFrame(raf)
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('mousemove', onMove)
      window.removeEventListener('touchmove', onTouch)
    }
  }, [enabled])
}

/** Prefer a hovered card (for ordering) over the column behind it. */
const collision: CollisionDetection = (args) => {
  const hits = pointerWithin(args)
  const found = hits.length ? hits : rectIntersection(args)
  const cards = found.filter((h) => String(h.id).startsWith('over:') && h.id !== `over:${String(args.active.id).replace('card:', '')}`)
  return cards.length ? cards : found.filter((h) => String(h.id).startsWith('col:'))
}

/** A workflow that has no board right now: inactive (activate it) or not there at all. */
function WorkflowUnavailable({ workflow, summary }: { workflow: string; summary: WorkflowSummary | undefined }) {
  const repo = useRepoId()
  const types = useTypeMap()
  const { activate, pending } = useWorkflowActivation(repo)
  const latest = summary?.latest_version ?? null
  return (
    <div className="m-auto flex max-w-sm flex-col items-center py-14 text-center" data-testid={summary ? 'workflow-inactive' : 'workflow-missing'}>
      <div className="mb-4 grid size-12 place-items-center rounded-full bg-muted text-muted-foreground">
        {summary ? <WorkflowTypeIcon type={types.get(summary.meta.type)} className="size-6" /> : <SearchXIcon className="size-6" aria-hidden />}
      </div>
      <h2 className="text-base font-semibold">{summary ? `${summary.meta.name} is inactive` : 'Workflow not found'}</h2>
      <p className="mt-1 text-sm text-balance text-muted-foreground">
        {summary
          ? 'An inactive workflow has no board and takes no issues. Activate a version to bring its board back.'
          : <>This repo has no workflow with the id <span className="font-mono text-foreground">{workflow}</span>. It may have been deleted or renamed.</>}
      </p>
      <div className="mt-5 flex w-full flex-col gap-2 sm:w-auto sm:flex-row">
        {summary && (
          latest != null ? (
            <Button className="max-md:h-11" data-testid="activate-latest" disabled={pending !== null} onClick={() => void activate(summary)}>
              <PowerIcon /> Activate v{latest}
            </Button>
          ) : (
            <Link to={workflowEditorPath(repo, workflow)} className={cn(buttonVariants(), 'max-md:h-11')}>Open editor</Link>
          )
        )}
        <Link to={repoPath(repo, '/workflows')} data-testid="open-workflows" className={cn(buttonVariants({ variant: summary ? 'outline' : 'default' }), 'max-md:h-11')}>
          <WorkflowIcon /> Open workflows
        </Link>
      </div>
    </div>
  )
}

export default function BoardPage() {
  const { workflow = '' } = useParams()
  // keyed: switching workflows remounts the board, so filters, sheets and half-finished drags don't leak across
  return <BoardScreen key={workflow} workflow={workflow} />
}

function BoardScreen({ workflow }: { workflow: string }) {
  const repo = useRepoId()
  const wfs = useWorkflows()
  const types = useTypeMap()
  const summary = wfs.data?.find((w) => w.meta.id === workflow)
  usePageTitle(['Board', repo, summary?.meta.name])
  const activeList = (wfs.data ?? []).filter(isActive)
  const inactive = wfs.isSuccess && (!summary || !isActive(summary))
  const { data: board, isPending, isError, error, refetch, isFetching } = useBoard(workflow, !inactive)
  // the board says the workflow is inactive/unknown (409/404) before the list does
  const gone = isError && error instanceof HttpError && (error.status === 409 || error.status === 404)
  const unavailable = inactive || gone
  const [replace, setReplace] = useState<{ facts: ReplaceFacts; choice: ReplaceChoice; number: number } | null>(null)
  const askReplace = useCallback((facts: ReplaceFacts, choice: ReplaceChoice, number: number) => setReplace({ facts, choice, number }), [])
  const actions = useBoardActions(workflow, askReplace)
  const { notes: managerNotes, undo: managerUndo, undoing: managerUndoing } = useManagerNotes(repo)
  const isMobile = useIsMobile()
  const navigate = useNavigate()
  const location = useLocation()
  const [params] = useSearchParams()
  const [filter, setFilter] = useState<BacklogFilter>(EMPTY_FILTER)
  const [confirm, setConfirm] = useState<PendingConfirm | null>(null)
  const [holdAsk, setHoldAsk] = useState<{ number: number; open: number } | null>(null)
  const [closing, setClosing] = useState<number | null>(null)
  const [rebasing, setRebasing] = useState<number | null>(null)
  const [sendingBack, setSendingBack] = useState<number | null>(null)
  const [sendNote, setSendNote] = useState<string | null>(null) // One more round: the findings left, as the note to start with
  const [modelFor, setModelFor] = useState<number | null>(null)
  const [reviewNumber, setReviewNumber] = useState<number | null>(null)
  const [activeNumber, setActiveNumber] = useState<number | null>(null)
  const [hint, setHint] = useState<DragState['hint']>(null)

  const columnsById = useMemo(() => new Map((board?.columns ?? []).map((c) => [c.id, c])), [board?.columns])
  const byColumn = useMemo(() => (board ? groupCards(board) : new Map<string, BoardCard[]>()), [board])
  const cardsByNumber = useMemo(() => new Map((board?.cards ?? []).map((c) => [c.number, c])), [board?.cards])
  const boardRef = useRef(board)
  useEffect(() => { boardRef.current = board }, [board])

  // ---- URL-synced sheets: ?run=<ticket>/<seq> and ?issue=<n> -----------------------------------------------------
  const runParam = parseRun(params.get('run'))
  const issueParam = /^\d{1,9}$/.test(params.get('issue') ?? '') ? Number(params.get('issue')) : null
  const setSheet = useCallback(
    (key: 'run' | 'issue', value: string | null, hash = '') => {
      const next = new URLSearchParams(location.search)
      next.delete('run')
      next.delete('issue')
      if (value) {
        next.set(key, value)
        navigate({ search: next.toString().replace(/%2F/gi, '/'), hash }, { state: { sheet: true } }) // pushed: Back closes it
      } else if ((location.state as { sheet?: boolean } | null)?.sheet) {
        navigate(-1)
      } else {
        navigate({ search: next.toString() }, { replace: true })
      }
    },
    [location.search, location.state, navigate],
  )
  const openRun = useCallback((ticket: string, seq: number, hash?: string) => setSheet('run', `${ticket}/${seq}`, hash), [setSheet])
  const openCard = useCallback(
    (n: number, run: { ticket: string; seq: number } | null, hash?: string) => (run ? openRun(run.ticket, run.seq, hash) : setSheet('issue', String(n))),
    [openRun, setSheet],
  )

  // ---- actions ------------------------------------------------------------------------------------------------------
  const retryMerge = useRetryMerge(workflow)
  const runAction = useCallback(
    (action: CardAction, n: number) => {
      const b = boardRef.current
      const card = b?.cards.find((c) => c.number === n)
      if (!b || !card) return
      const col = b.columns.find((c) => c.id === card.column)
      switch (action) {
        case 'send_ready': case 'read_and_start': void actions.sendToReady(n); break
        case 'move_backlog':
          if (openSubTickets(card) > 0) setHoldAsk({ number: n, open: openSubTickets(card) })
          else if (returnToBacklogConfirm(card, col)) setConfirm({ kind: 'backlog', number: n })
          else void actions.moveToBacklog(n)
          break
        case 'back_to_triage':
          if (returnToBacklogConfirm(card, col)) setConfirm({ kind: 'triage', number: n })
          else void actions.moveToTriage(n)
          break
        case 'answer': if (card.run?.review) setReviewNumber(n); break
        case 'cancel_run': setConfirm({ kind: 'cancel', number: n }); break
        case 'rerun_reviews': setConfirm({ kind: 'rerun', number: n }); break
        case 'retry_merge': void retryMerge(n); break
        case 'rebase_onto_base': setRebasing(n); break
        case 'move_up': case 'move_down': case 'move_top': {
          const move = lineMovePlan(b, card, { move: action === 'move_up' ? 'up' : action === 'move_down' ? 'down' : 'top' })
          if ('before' in move) void actions.moveInLine(n, move.before)
          else if ('refusal' in move) toast.info(`#${n} can’t go there`, { description: move.refusal })
          break
        }
        case 'send_back': if (!sendBackBlock(card)) { setSendNote(null); setSendingBack(n) } break
        case 'one_more_round':
          void api.oneMoreRound(repo, n)
            .then((info) => { if (info.available) { setSendNote(info.note); setSendingBack(n) } else toast.error('There is no open PR to send this back on') })
            .catch((e) => toast.error(e instanceof Error ? e.message : 'Could not start one more round'))
          break
        case 'mark_ready': void actions.markReady(n); break
        case 'mark_reviewed': void actions.setReviewed(n, true); break
        case 'unmark_reviewed': void actions.setReviewed(n, false); break
        case 'retry_scratch': void actions.retry(n, 'scratch'); break
        case 'close_failed': setClosing(n); break
        case 'resume': void actions.retry(n, 'resume'); break
        case 'move_workflow': break // a submenu in the card menu
        case 'model': setModelFor(n); break
        case 'open_run': if (card.run) openRun(card.run.ticket, card.run.seq); break
        case 'open_pr': if (card.run?.pr) window.open(card.run.pr.url, '_blank', 'noopener,noreferrer'); break
        case 'open_github': window.open(card.url, '_blank', 'noopener,noreferrer'); break
      }
    },
    [actions, openRun, retryMerge, repo],
  )

  const { data: nets } = useNets()
  const netMap = useMemo(() => new Map((nets ?? []).filter((n) => n.state === 'approved' || n.state === 'closed').map((n) => [n.issue, n])), [nets])
  const dnd = !isMobile
  const ctxValue = useMemo<BoardCtxValue>(
    () => ({ workflow, repo: board?.runtime.repo, columns: columnsById, actions, openCard, openRun, openReview: setReviewNumber, confirm: setConfirm, dnd, merge: !!board?.merge_enabled, turnSeconds: board?.merge_turn_seconds, prodVerify: !!board?.prod_verify, ciMerge: board?.tests_in === 'ci', mergeHeadStartedAt: headStartedAt(board?.cards ?? []), lineMoves: (n: number) => lineMoveStates(boardRef.current, n), runAction, openIssue: (n: number) => setSheet('issue', String(n)), waitingForSlot: board?.runtime.waiting_for_slot, nets: netMap, managerNotes, managerUndo, managerUndoing }),
    [workflow, board?.runtime.repo, columnsById, actions, openCard, openRun, dnd, board?.merge_enabled, board?.merge_turn_seconds, board?.prod_verify, board?.tests_in, board?.cards, runAction, setReviewNumber, setConfirm, setSheet, board?.runtime.waiting_for_slot, netMap, managerNotes, managerUndo, managerUndoing],
  )

  // ---- drag & drop ------------------------------------------------------------------------------------------------
  const sensors = useSensors(
    useSensor(MouseSensor, { activationConstraint: { distance: 6 } }),
    useSensor(CardTouchSensor, { activationConstraint: { delay: 220, tolerance: 8 } }),
    useSensor(KeyboardSensor, {
      keyboardCodes: { start: ['Space'], cancel: ['Escape'], end: ['Space', 'Enter'] },
      coordinateGetter: keyboardCoordinates,
    }),
  )
  useEdgeAutoScroll(activeNumber != null)
  const activeCard = activeNumber != null ? (cardsByNumber.get(activeNumber) ?? null) : null

  const resolveOver = useCallback(
    (overId: string | number | undefined) => {
      const id = overId == null ? '' : String(overId)
      if (id.startsWith('over:')) {
        const card = cardsByNumber.get(Number(id.slice(5)))
        return card ? { column: columnsById.get(card.column) ?? null, overCard: card } : null
      }
      if (id.startsWith('col:')) return { column: columnsById.get(id.slice(4)) ?? null, overCard: null }
      return null
    },
    [cardsByNumber, columnsById],
  )

  const onDragStart = (e: DragStartEvent) => { setActiveNumber(Number(String(e.active.id).slice(5))) }
  const onDragOver = (e: DragOverEvent) => {
    const r = resolveOver(e.over?.id)
    if (!board || !activeCard || !r?.column) return setHint(null)
    const plan = planDrop(board, activeCard, r.column, r.overCard)
    setHint(plan?.type === 'ready' || plan?.type === 'merge' ? { column: r.column.id, before: plan.before } : null)
  }
  const endDrag = () => {
    setActiveNumber(null)
    setHint(null)
  }
  const onDragEnd = (e: DragEndEvent) => {
    const card = activeCard
    endDrag()
    const r = resolveOver(e.over?.id)
    if (!board || !card || !r?.column) return
    const plan = planDrop(board, card, r.column, r.overCard)
    if (!plan) {
      if (r.column.kind === 'done' && r.column.id === card.column) {
        // a reorder of the merge line the rules refuse: say why (a no-op drop says nothing)
        const move = lineMovePlan(board, card, { over: r.overCard })
        if ('refusal' in move) toast.info(`#${card.number} can’t go there`, { description: move.refusal })
      } else if (r.column.id !== card.column && !canDropOn(board, card, r.column)) {
        toast.info(`#${card.number} can’t be moved to ${r.column.title}`, { description: dropRefusal(board, card, r.column) ?? undefined })
      }
      return
    }
    if (plan.type === 'ready') void actions.sendToReady(card.number, plan.before)
    else if (plan.type === 'merge') void actions.moveInLine(card.number, plan.before)
    else if (plan.type === 'backlog') runAction('move_backlog', card.number)
    else void actions.retry(card.number, 'scratch')
  }

  const announcements = useMemo<Announcements>(() => {
    const name = (id: string | number) => `issue ${String(id).replace('card:', '#')}`
    const where = (id: string | number | undefined) => {
      const r = resolveOver(id)
      return r?.column ? r.column.title : null
    }
    const refused = (activeId: string | number, id: string | number | undefined) => {
      const b = boardRef.current
      const r = resolveOver(id)
      const card = b?.cards.find((c) => c.number === Number(String(activeId).slice(5)))
      if (!b || !card || !r?.column || r.column.id === card.column) return ''
      const why = dropRefusal(b, card, r.column)
      return why ? ` Not allowed: ${why}.` : ''
    }
    return {
      onDragStart: ({ active }) => `Picked up ${name(active.id)}.`,
      onDragOver: ({ active, over }) => {
        const w = where(over?.id)
        return w ? `${name(active.id)} is over ${w}.${refused(active.id, over?.id)}` : `${name(active.id)} is not over a column.`
      },
      onDragEnd: ({ active, over }) => {
        const w = where(over?.id)
        return w ? `Dropped ${name(active.id)} on ${w}.` : `${name(active.id)} was dropped outside a column.`
      },
      onDragCancel: ({ active }) => `Move of ${name(active.id)} cancelled.`,
    }
  }, [resolveOver])

  const reducedMotion = typeof window !== 'undefined' && !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
  const dragState = useMemo<DragState>(() => ({ board: board ?? null, active: activeCard, hint }), [board, activeCard, hint])

  // ---- sheets ------------------------------------------------------------------------------------------------------
  const previewCard = issueParam != null ? cardsByNumber.get(issueParam) : undefined
  const previewCanSend = previewCard ? columnsById.get(previewCard.column)?.kind === 'backlog' : false

  const reviewCard = reviewNumber != null ? cardsByNumber.get(reviewNumber) : undefined
  // the card left the Review column (answered elsewhere, closed): the panel goes with it, unless it is mid-send
  const reviewRun = reviewCard?.run?.review ? reviewCard.run : null

  const confirmCard = confirm ? cardsByNumber.get(confirm.number) : undefined
  const holdCard = holdAsk ? cardsByNumber.get(holdAsk.number) : undefined
  const needsWorkflow = board?.runtime.needs_setup.includes('no_active_workflow') ?? false

  // remember the board for `/r/:repo` (browser-local)
  const known = !!summary && isActive(summary)
  useEffect(() => {
    if (known) setLastWorkflow(repo, workflow)
  }, [known, repo, workflow])

  return (
    // exactly the window minus the app banners (and the mobile tab bar), so the board's own scrollbar stays in view
    <div className="flex h-[calc(100dvh-var(--banner-h,0px)-3.5rem-var(--safe-bottom))] flex-col bg-background md:h-[calc(100dvh-var(--banner-h,0px))]">
      <SiteHeader />
      <main
        className="flex min-h-0 w-full flex-1 flex-col gap-3 px-4 pt-3 max-md:overflow-y-auto sm:px-6"
      >
        {wfs.isSuccess ? (
          <WorkflowTabs workflows={activeList} current={workflow} types={types} />
        ) : (
          <div className="h-10 shrink-0 border-b" aria-hidden />
        )}
        {unavailable ? (
          <div className="min-h-0 flex-1 overflow-y-auto"><WorkflowUnavailable workflow={workflow} summary={summary} /></div>
        ) : isPending ? (
          <>
            <div className="h-8" />
            <BoardSkeleton />
          </>
        ) : isError || !board ? (
          <div role="alert" className="m-auto flex max-w-sm flex-col items-center py-14 text-center" data-testid="board-error">
            <div className="mb-4 grid size-11 place-items-center rounded-full bg-destructive/10 text-destructive">
              <TriangleAlertIcon className="size-5" />
            </div>
            <h2 className="text-base font-semibold">Couldn’t load the board</h2>
            <p className="mt-1 text-sm text-muted-foreground">
              {(error as Error)?.message || 'The server did not respond.'} Check that the mifal server is running, then try again.
            </p>
            <Button variant="outline" className="mt-5 max-md:h-11" onClick={() => refetch()} disabled={isFetching}>
              <RotateCwIcon className={isFetching ? 'animate-spin' : ''} /> Retry
            </Button>
          </div>
        ) : (
          <BoardCtx.Provider value={ctxValue}>
            <BoardToolbar board={board} summary={summary} onSendBack={(n) => { const c = cardsByNumber.get(n); if (c && !sendBackBlock(c)) setSendingBack(n) }} />
            <BoardBanners runtime={board.runtime} quarantineOverdue={board.quarantine_overdue ?? 0} baseHealth={board.base_health} disk={board.disk} workflow={workflow} />
            {board.merge_enabled && <MergeQueueStrip cards={board.cards} turnSeconds={board.merge_turn_seconds} mobile={isMobile} ciMerge={board.tests_in === 'ci'} />}
            {board.deploys_paused && <DeploysPausedBanner />}
            {needsWorkflow ? (
              <div className="min-h-0 flex-1 overflow-y-auto"><Onboarding runtime={board.runtime} /></div>
            ) : isMobile ? (
              <MobileBoard repo={repo} workflow={workflow} board={board} byColumn={byColumn} filter={filter} onFilter={setFilter} />
            ) : (
              <DndContext
                sensors={sensors}
                collisionDetection={collision}
                onDragStart={onDragStart}
                onDragOver={onDragOver}
                onDragEnd={onDragEnd}
                onDragCancel={endDrag}
                autoScroll={false}
                accessibility={{
                  announcements,
                  screenReaderInstructions: {
                    draggable:
                      'To pick up an issue, press space. Use the arrow keys to move between columns, space to drop it, escape to cancel. Press enter to open it instead. Every move is also in the card’s actions menu.',
                  },
                }}
              >
                <DragCtx.Provider value={dragState}>
                  <div
                    className="-mx-4 min-h-0 flex-1 overflow-x-auto overscroll-x-contain px-4 pb-4 sm:-mx-6 sm:px-6"
                    data-testid="board-scroller"
                    tabIndex={-1}
                  >
                    <div className="flex h-full min-w-max gap-3">
                      {board.columns.map((c) => {
                        const all = byColumn.get(c.id) ?? []
                        const cards = c.kind === 'backlog' ? applyBacklogFilter(all, filter) : all
                        return (
                          <BoardColumnView
                            key={c.id}
                            column={c}
                            cards={cards}
                            allCards={all}
                            total={all.length}
                            columnsById={columnsById}
                            filter={c.kind === 'backlog' ? filter : undefined}
                            onFilter={c.kind === 'backlog' ? setFilter : undefined}
                            className="h-full w-72 shrink-0"
                          />
                        )
                      })}
                    </div>
                  </div>
                </DragCtx.Provider>
                <DragOverlay dropAnimation={reducedMotion ? null : undefined} zIndex={60}>
                  {activeCard ? (
                    <div className="w-72">
                      <IssueCardView card={activeCard} column={columnsById.get(activeCard.column)} overlay />
                    </div>
                  ) : null}
                </DragOverlay>
              </DndContext>
            )}

            <AlertDialog open={confirm !== null && confirm.kind !== 'rerun'} onOpenChange={(o) => !o && setConfirm(null)}>
              <AlertDialogContent data-testid="cancel-dialog">
                <AlertDialogHeader>
                  <AlertDialogTitle>{confirm?.kind === 'backlog' ? `Move #${confirm.number} to Backlog?` : confirm?.kind === 'triage' ? `Send #${confirm.number} back to Triage?` : `Cancel the run for #${confirm?.number}?`}</AlertDialogTitle>
                  <AlertDialogDescription>
                    {confirm?.kind === 'backlog' || confirm?.kind === 'triage'
                      ? ((confirmCard && returnToBacklogConfirm(confirmCard, columnsById.get(confirmCard.column))) ?? `“${confirmCard?.title ?? 'this issue'}” ${confirm.kind === 'triage' ? 'goes back to the Triage page and loses its board' : 'stays on this board, in the Backlog'}.`)
                      : `The active run stops and “${confirmCard?.title ?? 'this issue'}” moves to Failed. You can retry it later.`}
                  </AlertDialogDescription>
                </AlertDialogHeader>
                <AlertDialogFooter>
                  <AlertDialogCancel>Keep running</AlertDialogCancel>
                  <AlertDialogAction
                    variant="destructive"
                    data-testid="cancel-confirm"
                    onClick={() => {
                      if (!confirm) return
                      if (confirm.kind === 'backlog') void actions.moveToBacklog(confirm.number)
                      else if (confirm.kind === 'triage') void actions.moveToTriage(confirm.number)
                      else void actions.cancelRun(confirm.number)
                      setConfirm(null)
                    }}
                  >
                    {confirm?.kind === 'backlog' ? 'Move to Backlog' : confirm?.kind === 'triage' ? 'Back to Triage' : 'Cancel run'}
                  </AlertDialogAction>
                </AlertDialogFooter>
              </AlertDialogContent>
            </AlertDialog>

            <AlertDialog open={holdAsk !== null} onOpenChange={(o) => !o && setHoldAsk(null)}>
              <AlertDialogContent data-testid="hold-dialog">
                <AlertDialogHeader>
                  <AlertDialogTitle>Move #{holdAsk?.number} to Backlog?</AlertDialogTitle>
                  <AlertDialogDescription>
                    The umbrella has {holdAsk?.open} open sub-ticket{holdAsk?.open === 1 ? '' : 's'}. Holding them moves each one to this Backlog and cancels what is queued. Moving the umbrella to Ready queues them again.
                    {holdCard && returnToBacklogConfirm(holdCard, columnsById.get(holdCard.column)) ? ` ${returnToBacklogConfirm(holdCard, columnsById.get(holdCard.column))}` : ''}
                  </AlertDialogDescription>
                </AlertDialogHeader>
                <AlertDialogFooter>
                  <AlertDialogCancel>Cancel</AlertDialogCancel>
                  <AlertDialogAction
                    variant="outline"
                    data-testid="hold-only"
                    onClick={() => { if (holdAsk) void actions.moveToBacklog(holdAsk.number); setHoldAsk(null) }}
                  >
                    Only the umbrella
                  </AlertDialogAction>
                  <AlertDialogAction
                    data-testid="hold-subs"
                    onClick={() => { if (holdAsk) void actions.moveToBacklog(holdAsk.number, { holdSubs: true }); setHoldAsk(null) }}
                  >
                    Hold the {holdAsk?.open} sub-ticket{holdAsk?.open === 1 ? '' : 's'} too
                  </AlertDialogAction>
                </AlertDialogFooter>
              </AlertDialogContent>
            </AlertDialog>

            <ReplaceDialog
              facts={replace?.facts ?? null}
              issue={replace?.number}
              onCancel={() => setReplace(null)}
              onContinue={() => { replace?.choice.onContinue(); setReplace(null) }}
              onStartOver={() => { replace?.choice.onStartOver(); setReplace(null) }}
            />

            <BoardModelSheet number={modelFor} card={modelFor != null ? cardsByNumber.get(modelFor) : undefined} onClose={() => setModelFor(null)} />

            <SendBackDialog
              number={sendingBack}
              pr={sendingBack != null ? (cardsByNumber.get(sendingBack)?.run?.pr?.number ?? null) : null}
              failure={sendingBack != null && canRetryMerge(cardsByNumber.get(sendingBack) ?? {}) ? cardsByNumber.get(sendingBack)?.merge_detail : null}
              initialNote={sendNote}
              onClose={() => { setSendingBack(null); setSendNote(null) }}
              onOpenRun={(run) => navigate(repoPath(repo, `/runs/${sendingBack ?? ''}/${run.seq}`))}
            />

            <CloseTaskDialog
              number={closing}
              title={closing != null ? cardsByNumber.get(closing)?.title : undefined}
              onClose={() => setClosing(null)}
              onConfirm={(reason) => { if (closing != null) void actions.closeFailed(closing, reason); setClosing(null) }}
            />

            {rebasing != null && <RebaseDialog number={rebasing} open onClose={() => setRebasing(null)} />}

            {confirm?.kind === 'rerun' && confirmCard?.run && (
              <RerunReviewsConfirm
                run={confirmCard.run}
                onClose={() => setConfirm(null)}
                onConfirm={() => { void actions.rerunReviews(confirm.number); setConfirm(null) }}
              />
            )}

            {reviewNumber != null && reviewCard && reviewRun?.review && (
              <ReviewPanel
                open
                number={reviewNumber}
                ticket={reviewRun.ticket}
                seq={reviewRun.seq}
                stepId={reviewRun.review.step_id}
                commentUrl={reviewRun.review.comment_url}
                title={reviewCard.title}
                onOpenChange={(o) => !o && setReviewNumber(null)}
                onReturnToBacklog={() => actions.moveToTriage(reviewNumber)}
              />
            )}

            {issueParam != null && (
              <IssuePreviewSheet
                number={issueParam}
                open
                onOpenChange={(o) => !o && setSheet('issue', null)}
                canSend={previewCanSend}
                onSend={() => {
                  void actions.sendToReady(issueParam)
                  setSheet('issue', null)
                }}
                onBackToTriage={previewCard?.workflow_id ? () => {
                  runAction('back_to_triage', issueParam)
                  setSheet('issue', null)
                } : undefined}
                onOpenRun={(t, s) => openRun(t, s)}
              />
            )}
          </BoardCtx.Provider>
        )}
      </main>

      {runParam && (
        <Suspense fallback={null}>
          <RunSheet ticket={runParam.ticket} seq={runParam.seq} open onOpenChange={(o) => !o && setSheet('run', null)} />
        </Suspense>
      )}
    </div>
  )
}
