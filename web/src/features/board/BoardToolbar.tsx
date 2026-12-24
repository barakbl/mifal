import { Hint } from '@/components/hint'
import { useEffect, useRef, useState } from 'react'
import { EllipsisIcon, GitBranchIcon, GitMergeIcon, ListChecksIcon, LoaderCircleIcon, PencilIcon, RefreshCwIcon } from 'lucide-react'
import { Link } from 'react-router'
import { Button, buttonVariants } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { AutonomyDefaultControl } from '@/features/autonomy/AutonomyDefaultControl'
import { useTriageCount } from '@/features/triage/hooks'
import { useSyncNow } from '@/hooks/use-runtime'
import { useLiveStatus } from '@/lib/api/events'
import type { Board, WorkflowSummary } from '@/lib/api/types'
import { formatRelative, useNow } from '@/lib/format-run'
import { useRepoId, workflowEditorPath } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { ManagerControl } from './ManagerControl'
import { ProdVerifyControl } from './prodVerify'
import { MergeDialog } from './MergeDialog'

function LiveIndicator() {
  const connected = useLiveStatus((s) => s.connected)
  return (
    <span
      data-testid="live-indicator"
      data-connected={connected}
      role="status"
      className={cn('inline-flex items-center gap-1.5 text-xs', connected ? 'text-muted-foreground' : 'text-status-warn-text')}
    >
      <span aria-hidden className={cn('size-1.5 rounded-full', connected ? 'bg-status-ok' : 'bg-status-warn motion-safe:animate-pulse')} />
      <span className="compact-bar:sr-only">{connected ? 'Live' : 'Reconnecting…'}</span>
    </span>
  )
}

export function BoardToolbar({ board, summary, onSendBack }: { board: Board; summary?: WorkflowSummary; onSendBack?: (n: number) => void }) {
  const sync = useSyncNow()
  const [mergeOpen, setMergeOpen] = useState(false)
  // phones: the secondary controls sit behind one "More" button instead of wrapping into several rows (#729)
  const [more, setMore] = useState(false)
  const moreButton = useRef<HTMLButtonElement>(null)
  const moreRow = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!more) return
    // focus moves into the opened row; Escape or a tap outside closes it (Escape returns focus to the button)
    moreRow.current?.querySelector<HTMLElement>('button:not([disabled]), a[href], [tabindex="0"]')?.focus()
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || e.defaultPrevented) return
      setMore(false)
      moreButton.current?.focus()
    }
    const onDown = (e: PointerEvent) => {
      const t = e.target as Element | null
      if (!t || moreRow.current?.contains(t) || moreButton.current?.contains(t)) return
      // a select list or a dialog opened from the row lives in a portal: it is not "outside"
      if (t.closest('[role="listbox"], [role="dialog"], [role="menu"], [data-slot$="-content"], [data-slot$="-popup"]')) return
      setMore(false)
    }
    document.addEventListener('keydown', onKey)
    document.addEventListener('pointerdown', onDown)
    return () => {
      document.removeEventListener('keydown', onKey)
      document.removeEventListener('pointerdown', onDown)
    }
  }, [more])
  const repo = useRepoId()
  const now = useNow(true, 15_000)
  const untriaged = useTriageCount(repo)
  const workflow = board.workflow
  const version = board.workflow_version ?? summary?.meta.active_version ?? null
  return (
    <div className="flex items-center gap-2 compact-bar:flex-wrap sm:gap-3" data-testid="board-toolbar">
      <h1 className="flex min-w-24 shrink items-center gap-1.5 font-mono text-sm font-semibold tracking-tight">
        <GitBranchIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden />
        <span className="truncate" data-testid="board-repo">{board.repo ?? 'No repository'}</span>
      </h1>
      {workflow && (
        <Tooltip>
          <TooltipTrigger
            render={
              <Link
                to={workflowEditorPath(repo, workflow)}
                data-testid="active-workflow-chip"
                className="inline-flex h-6 max-w-40 min-w-0 shrink items-center gap-1 rounded-full bg-muted px-2 text-xs font-medium text-foreground/80 ring-1 ring-border outline-none ring-inset hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring max-sm:max-w-28"
              />
            }
          >
            <PencilIcon className="size-3 shrink-0" aria-hidden />
            <span className="truncate">{summary?.meta.name ?? workflow}{version != null && <span className="ml-1 text-muted-foreground tabular-nums">v{version}</span>}</span>
          </TooltipTrigger>
          <TooltipContent>Running version{version != null ? ` v${version}` : ''}: open the workflow in the editor</TooltipContent>
        </Tooltip>
      )}
      <div className="flex-1" />
      <LiveIndicator />
      {board.synced_at && (
        <span className="hidden text-xs text-muted-foreground tabular-nums wide-bar:inline" data-testid="synced-at">
          Synced {formatRelative(board.synced_at, now)}
        </span>
      )}
      <Hint focusable={false} text={untriaged > 0 ? `${untriaged} to triage: tickets with no board wait on the Triage page` : 'Triage'}>
      <Link
        to={`/triage?repo=${encodeURIComponent(repo)}`}
        data-testid="board-triage"
        aria-label={untriaged > 0 ? `${untriaged} to triage` : 'Triage'}
        className={cn(buttonVariants({ variant: 'outline', size: 'sm' }), 'relative h-8 compact-bar:h-11 compact-bar:px-2.5')}
      >
        <ListChecksIcon aria-hidden />
        {/* the tickets with no board wait on the Triage page, not in a Backlog (#522): the chip says how many */}
        <span data-testid={untriaged > 0 ? 'board-triage-chip' : undefined} className="compact-bar:sr-only">{untriaged > 0 ? `${untriaged > 99 ? '99+' : untriaged} to triage` : 'Triage'}</span>
        {/* phones: the short word beside the icon, so the chip says what it is; the count sits on its corner */}
        <span aria-hidden className="wide-bar:hidden">Triage</span>
        {untriaged > 0 && (
          <span data-testid="board-triage-count" aria-hidden className="inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-brand px-1 text-[10px] font-semibold tabular-nums leading-none text-brand-foreground compact-bar:absolute compact-bar:-top-1.5 compact-bar:-right-1.5 wide-bar:hidden">
            {untriaged > 99 ? '99+' : untriaged}
          </span>
        )}
      </Link>
      </Hint>
      {/* the manager's Pause and Undo stay in the row on phones: they are the primary actions, not "More" */}
      <ManagerControl />
      <Button
        ref={moreButton}
        variant="outline"
        size="sm"
        data-testid="board-more"
        aria-label="More board actions"
        aria-expanded={more}
        aria-controls="board-toolbar-more"
        onClick={() => setMore((v) => !v)}
        className="size-11 px-0 wide-bar:hidden"
      >
        <EllipsisIcon />
      </Button>
      {/* desktop: the controls sit in the row (display: contents); phone: a row of their own, opened by "More".
          Always mounted, so the manager's undo toast still fires while it is closed. */}
      <div
        ref={moreRow}
        id="board-toolbar-more"
        data-testid="board-toolbar-more"
        className={cn('wide-bar:contents', more ? 'compact-bar:flex compact-bar:basis-full compact-bar:flex-wrap compact-bar:items-center compact-bar:gap-2 compact-bar:border-t compact-bar:pt-2' : 'compact-bar:hidden')}
      >
      {workflow && (
        <>
          <span className="text-xs text-muted-foreground wide-bar:hidden" data-testid="more-label-autonomy">Autonomy</span>
          <AutonomyDefaultControl workflow={workflow} />
        </>
      )}
      {workflow && board.prod_verify && <ProdVerifyControl workflow={workflow} mode={board.prod_verify_mode ?? 'off'} />}
      {workflow && board.merge_enabled && (
        <Button
          variant="outline"
          size="sm"
          data-testid="board-merge"
          aria-label="Merge manager"
          onClick={() => setMergeOpen(true)}
          className="h-8 compact-bar:h-11"
        >
          <GitMergeIcon />
          <span>Merge</span>
        </Button>
      )}
      <Button
        variant="outline"
        size="sm"
        data-testid="board-sync"
        aria-label="Sync with GitHub"
        disabled={sync.isPending}
        onClick={() => sync.mutate()}
        className="h-8 compact-bar:h-11"
      >
        {sync.isPending ? <LoaderCircleIcon className="animate-spin" /> : <RefreshCwIcon />}
        <span>Sync</span>
      </Button>
      </div>
      {workflow && board.merge_enabled && <MergeDialog open={mergeOpen} onOpenChange={setMergeOpen} workflow={workflow} cards={board.cards} onSendBack={onSendBack} ciMerge={board.tests_in === 'ci'} />}
    </div>
  )
}
