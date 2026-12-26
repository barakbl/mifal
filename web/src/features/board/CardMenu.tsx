import {
  ArrowRightIcon, ArrowRightLeftIcon, CpuIcon, ExternalLinkIcon, GitPullRequestIcon, InboxIcon, MessageSquareReplyIcon, MoreHorizontalIcon, PlayIcon, RotateCcwIcon, SendIcon,
  ArrowDownIcon, ArrowUpIcon, ArrowUpToLineIcon, CircleCheckBigIcon, GitMergeIcon, ScanSearchIcon, SquareArrowOutUpRightIcon, StepForwardIcon, Trash2Icon, Undo2Icon, XIcon, type LucideIcon,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuSub, DropdownMenuSubContent,
  DropdownMenuSubTrigger, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { isActive, useTypeMap, useWorkflows } from '@/features/workflows/hooks'
import { WorkflowTypeIcon } from '@/lib/workflow-style'
import type { BoardCard, BoardColumn } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { useOneMoreRound } from '@/features/runs/hooks'
import { useBoardCtx } from './context'
import { availableActions, sendBackBlock, type CardAction } from './lib'

export const ACTION_META: Record<CardAction, { label: string; icon: LucideIcon; destructive?: boolean; hint?: string }> = {
  answer: { label: 'Answer…', icon: MessageSquareReplyIcon },
  send_ready: { label: 'Send to Ready', icon: ArrowRightIcon },
  read_and_start: { label: 'Read and start', icon: ArrowRightIcon, hint: 'Shows who wrote it and what it says, then starts it' },
  move_backlog: { label: 'Move to Backlog', icon: InboxIcon },
  back_to_triage: { label: 'Back to Triage', icon: Undo2Icon, hint: 'Removes the board; the ticket goes to the Triage page' },
  move_workflow: { label: 'Move to workflow…', icon: ArrowRightLeftIcon },
  cancel_run: { label: 'Cancel run', icon: XIcon, destructive: true },
  rerun_reviews: { label: 'Rerun reviews', icon: ScanSearchIcon },
  retry_scratch: { label: 'Retry from scratch', icon: RotateCcwIcon },
  resume: { label: 'Resume from failed step', icon: StepForwardIcon },
  retry_merge: { label: 'Retry merge', icon: GitMergeIcon },
  rebase_onto_base: { label: 'Rebase onto main…', icon: ArrowUpToLineIcon, hint: 'Drops the commits it carries from a merged ticket' },
  send_back: { label: 'Send back to Coder…', icon: SendIcon },
  one_more_round: { label: 'One more round', icon: SendIcon, hint: 'Sends it back to the Coder with the findings left, on the same PR' },
  move_up: { label: 'Move up', icon: ArrowUpIcon },
  move_down: { label: 'Move down', icon: ArrowDownIcon },
  move_top: { label: 'Move to top of line', icon: ArrowUpToLineIcon },
  mark_ready: { label: 'Mark PR ready for review', icon: GitPullRequestIcon },
  mark_reviewed: { label: 'Mark as reviewed', icon: CircleCheckBigIcon },
  unmark_reviewed: { label: 'Remove reviewed mark', icon: XIcon },
  close_failed: { label: 'Close task…', icon: Trash2Icon, destructive: true },
  model: { label: 'Model & effort…', icon: CpuIcon },
  open_run: { label: 'Open run', icon: PlayIcon },
  open_pr: { label: 'Open pull request', icon: GitPullRequestIcon },
  open_github: { label: 'Open on GitHub', icon: ExternalLinkIcon },
}

/** "Move to workflow…": a submenu of the other active workflows of this repo. */
function MoveToWorkflow({ number }: { number: number }) {
  const { actions, workflow } = useBoardCtx()
  const types = useTypeMap()
  const others = (useWorkflows().data ?? []).filter((w) => isActive(w) && w.meta.id !== workflow)
  const m = ACTION_META.move_workflow
  if (others.length === 0) {
    return (
      <DropdownMenuItem disabled data-testid="action-move_workflow">
        <m.icon /> {m.label}
        <span className="ml-auto text-xs text-muted-foreground">No other active</span>
      </DropdownMenuItem>
    )
  }
  return (
    <DropdownMenuSub>
      <DropdownMenuSubTrigger data-testid="action-move_workflow" className="max-md:min-h-11">
        <m.icon /> {m.label}
      </DropdownMenuSubTrigger>
      <DropdownMenuSubContent className="w-52 max-md:[&_[data-slot=dropdown-menu-item]]:min-h-11">
        {others.map((w) => (
          <DropdownMenuItem key={w.meta.id} data-testid={`move-to-${w.meta.id}`} onClick={() => void actions.claimTo(number, w.meta.id, w.meta.name)}>
            <WorkflowTypeIcon type={types.get(w.meta.type)} />
            <span className="truncate">{w.meta.name}</span>
          </DropdownMenuItem>
        ))}
      </DropdownMenuSubContent>
    </DropdownMenuSub>
  )
}

/** "One more round": only when the server says the failed run has an open PR to send back on. */
function OneMoreRoundItem({ number }: { number: number }) {
  const { runAction } = useBoardCtx()
  const q = useOneMoreRound(number, true)
  const m = ACTION_META.one_more_round
  if (!q.data?.available) return null
  return (
    <DropdownMenuItem data-testid="action-one_more_round" onClick={() => runAction('one_more_round', number)}>
      <m.icon /> {m.label}
    </DropdownMenuItem>
  )
}

/** The ⋯ menu on a card: every action that is valid for the card's current state. */
export function CardMenu({ card, column, className }: { card: BoardCard; column: BoardColumn | undefined; className?: string }) {
  const { runAction, merge, lineMoves } = useBoardCtx()
  const actions = availableActions(card, column, { merge })
  const primary = actions.filter((a) => !['open_github', 'open_pr', 'open_run'].includes(a))
  const moves = lineMoves?.(card.number)
  const links = actions.filter((a) => ['open_run', 'open_pr', 'open_github'].includes(a))
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        render={
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label={`Actions for #${card.number}`}
            data-testid={`card-menu-${card.number}`}
            data-overlay-control
            className={cn(
              'text-muted-foreground md:[@media(hover:hover)]:opacity-0 md:[@media(hover:hover)]:group-focus-within/card:opacity-100 md:[@media(hover:hover)]:group-hover/card:opacity-100 md:[@media(hover:hover)]:data-popup-open:opacity-100',
              className,
            )}
          />
        }
      >
        <MoreHorizontalIcon />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-52 max-md:[&_[data-slot=dropdown-menu-item]]:min-h-11">
        {primary.map((a) => {
          if (a === 'move_workflow') return <MoveToWorkflow key={a} number={card.number} />
          if (a === 'one_more_round') return <OneMoreRoundItem key={a} number={card.number} />
          const m = ACTION_META[a]
          const blocked = a === 'send_back' ? sendBackBlock(card) : null
          if ((a === 'move_up' || a === 'move_down' || a === 'move_top') && moves && !moves[a === 'move_up' ? 'up' : a === 'move_down' ? 'down' : 'top']) {
            return (
              <DropdownMenuItem key={a} disabled data-testid={`action-${a}`}>
                <m.icon /> {m.label}
                <span className="ml-auto text-xs text-muted-foreground" data-testid={`action-${a}-reason`}>{a === 'move_down' ? 'Already last' : 'Already first'}</span>
              </DropdownMenuItem>
            )
          }
          if (blocked) {
            return (
              <DropdownMenuItem key={a} disabled data-testid={`action-${a}`}>
                <m.icon /> {m.label}
                <span className="ml-auto min-w-0 text-right text-xs break-words whitespace-normal text-muted-foreground" data-testid="action-send_back-reason">{blocked}</span>
              </DropdownMenuItem>
            )
          }
          return (
            <DropdownMenuItem key={a} variant={m.destructive ? 'destructive' : 'default'} data-testid={`action-${a}`} onClick={() => runAction(a, card.number)}>
              <m.icon />
              {m.hint ? (
                <span className="flex min-w-0 flex-col">
                  <span>{m.label}</span>
                  <span className="text-xs whitespace-normal text-muted-foreground" data-testid={`action-${a}-hint`}>{m.hint}</span>
                </span>
              ) : m.label}
            </DropdownMenuItem>
          )
        })}
        {primary.length > 0 && links.length > 0 && <DropdownMenuSeparator />}
        {links.map((a) => {
          const m = ACTION_META[a]
          return (
            <DropdownMenuItem key={a} data-testid={`action-${a}`} onClick={() => runAction(a, card.number)}>
              <m.icon /> {m.label}
              {a !== 'open_run' && <SquareArrowOutUpRightIcon className="ml-auto size-3 text-muted-foreground" />}
            </DropdownMenuItem>
          )
        })}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
