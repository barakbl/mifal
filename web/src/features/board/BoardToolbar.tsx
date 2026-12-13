import { Hint } from '@/components/hint'
import { useState } from 'react'
import { GitBranchIcon, GitMergeIcon, ListChecksIcon, LoaderCircleIcon, PencilIcon, RefreshCwIcon } from 'lucide-react'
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
      <span className="max-sm:sr-only">{connected ? 'Live' : 'Reconnecting…'}</span>
    </span>
  )
}

export function BoardToolbar({ board, summary, onSendBack }: { board: Board; summary?: WorkflowSummary; onSendBack?: (n: number) => void }) {
  const sync = useSyncNow()
  const [mergeOpen, setMergeOpen] = useState(false)
  const repo = useRepoId()
  const now = useNow(true, 15_000)
  const untriaged = useTriageCount(repo)
  const workflow = board.workflow
  const version = board.workflow_version ?? summary?.meta.active_version ?? null
  return (
    <div className="flex items-center gap-2 sm:gap-3" data-testid="board-toolbar">
      <h1 className="flex min-w-0 items-center gap-1.5 font-mono text-sm font-semibold tracking-tight">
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
                className="inline-flex h-6 max-w-40 shrink-0 items-center gap-1 rounded-full bg-muted px-2 text-xs font-medium text-foreground/80 ring-1 ring-border outline-none ring-inset hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring max-sm:max-w-28"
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
        <span className="hidden text-xs text-muted-foreground tabular-nums md:inline" data-testid="synced-at">
          Synced {formatRelative(board.synced_at, now)}
        </span>
      )}
      <Hint focusable={false} text={untriaged > 0 ? `${untriaged} to triage: tickets with no board wait on the Triage page` : 'Triage'}>
      <Link
        to={`/triage?repo=${encodeURIComponent(repo)}`}
        data-testid="board-triage"
        aria-label={untriaged > 0 ? `${untriaged} to triage` : 'Triage'}
        className={cn(buttonVariants({ variant: 'outline', size: 'sm' }), 'relative h-8 max-md:size-11 max-md:px-0')}
      >
        <ListChecksIcon aria-hidden />
        {/* the tickets with no board wait on the Triage page, not in a Backlog (#522): the chip says how many */}
        <span data-testid={untriaged > 0 ? 'board-triage-chip' : undefined} className="max-md:sr-only">{untriaged > 0 ? `${untriaged > 99 ? '99+' : untriaged} to triage` : 'Triage'}</span>
        {untriaged > 0 && (
          <span data-testid="board-triage-count" aria-hidden className="inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-brand px-1 text-[10px] font-semibold tabular-nums leading-none text-brand-foreground max-md:absolute max-md:-top-1.5 max-md:-right-1.5 md:hidden">
            {untriaged > 99 ? '99+' : untriaged}
          </span>
        )}
      </Link>
      </Hint>
      {workflow && <AutonomyDefaultControl workflow={workflow} />}
      {workflow && board.prod_verify && <ProdVerifyControl workflow={workflow} mode={board.prod_verify_mode ?? 'off'} />}
      <ManagerControl />
      {workflow && board.merge_enabled && (
        <Button
          variant="outline"
          size="sm"
          data-testid="board-merge"
          aria-label="Merge manager"
          onClick={() => setMergeOpen(true)}
          className="h-8 max-md:size-11 max-md:px-0"
        >
          <GitMergeIcon />
          <span className="max-md:sr-only">Merge</span>
        </Button>
      )}
      <Button
        variant="outline"
        size="sm"
        data-testid="board-sync"
        aria-label="Sync with GitHub"
        disabled={sync.isPending}
        onClick={() => sync.mutate()}
        className="h-8 max-md:size-11 max-md:px-0"
      >
        {sync.isPending ? <LoaderCircleIcon className="animate-spin" /> : <RefreshCwIcon />}
        <span className="max-md:sr-only">Sync</span>
      </Button>
      {workflow && board.merge_enabled && <MergeDialog open={mergeOpen} onOpenChange={setMergeOpen} workflow={workflow} cards={board.cards} onSendBack={onSendBack} />}
    </div>
  )
}
