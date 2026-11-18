import {
  ArrowRightIcon, ExternalLinkIcon, GitPullRequestIcon, InboxIcon, MoreHorizontalIcon, PlayIcon, RotateCcwIcon,
  SquareArrowOutUpRightIcon, StepForwardIcon, XIcon, type LucideIcon,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import type { BoardCard, BoardColumn } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { useBoardCtx } from './context'
import { availableActions, type CardAction } from './lib'

export const ACTION_META: Record<CardAction, { label: string; icon: LucideIcon; destructive?: boolean }> = {
  send_ready: { label: 'Send to Ready', icon: ArrowRightIcon },
  move_backlog: { label: 'Move to Backlog', icon: InboxIcon },
  cancel_run: { label: 'Cancel run', icon: XIcon, destructive: true },
  retry_scratch: { label: 'Retry from scratch', icon: RotateCcwIcon },
  resume: { label: 'Resume from failed step', icon: StepForwardIcon },
  open_run: { label: 'Open run', icon: PlayIcon },
  open_pr: { label: 'Open pull request', icon: GitPullRequestIcon },
  open_github: { label: 'Open on GitHub', icon: ExternalLinkIcon },
}

/** The ⋯ menu on a card: every action that is valid for the card's current state. */
export function CardMenu({ card, column, className }: { card: BoardCard; column: BoardColumn | undefined; className?: string }) {
  const { runAction } = useBoardCtx()
  const actions = availableActions(card, column)
  const primary = actions.filter((a) => !['open_github', 'open_pr', 'open_run'].includes(a))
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
            className={cn(
              'text-muted-foreground max-md:size-11 md:[@media(hover:hover)]:opacity-0 md:[@media(hover:hover)]:group-focus-within/card:opacity-100 md:[@media(hover:hover)]:group-hover/card:opacity-100 md:[@media(hover:hover)]:data-popup-open:opacity-100',
              className,
            )}
          />
        }
      >
        <MoreHorizontalIcon />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-52 max-md:[&_[data-slot=dropdown-menu-item]]:min-h-11">
        {primary.map((a) => {
          const m = ACTION_META[a]
          return (
            <DropdownMenuItem key={a} variant={m.destructive ? 'destructive' : 'default'} data-testid={`action-${a}`} onClick={() => runAction(a, card.number)}>
              <m.icon /> {m.label}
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
