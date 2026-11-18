import { CircleCheckIcon, ClockIcon, CopyIcon, ExternalLinkIcon, MoreHorizontalIcon, PowerIcon, Trash2Icon, WorkflowIcon } from 'lucide-react'
import { Link, useNavigate } from 'react-router'
import { toast } from 'sonner'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import type { FactorySummary } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { relativeTime } from './format'
import { openDuplicateFactory } from './NewFactoryDialog'

export function FactoryCard({ factory, active = false, activating = false, onDelete, onActivate }: {
  factory: FactorySummary
  active?: boolean
  activating?: boolean
  onDelete: (name: string) => void
  onActivate?: (name: string) => void
}) {
  const navigate = useNavigate()
  const repo = useRepoId()
  const href = repoPath(repo, `/f/${encodeURIComponent(factory.name)}`)
  const copyName = async () => {
    try {
      await navigator.clipboard.writeText(factory.name)
      toast.success('Name copied')
    } catch {
      toast.error('Could not copy name')
    }
  }
  return (
    <article
      data-testid="factory-card"
      data-name={factory.name}
      data-active={active || undefined}
      className={cn('group/card relative flex min-h-36 flex-col gap-3 rounded-xl border bg-card p-4 shadow-[var(--shadow-card)] transition-[box-shadow,border-color] duration-200 hover:border-foreground/20 hover:shadow-[var(--shadow-card-hover)] has-[a:focus-visible]:ring-3 has-[a:focus-visible]:ring-ring/40', active && 'border-status-ok/40')}
    >
      <div className="flex items-start gap-2">
        <h3 className="min-w-0 flex-1 truncate font-mono text-[15px] leading-6 font-semibold tracking-tight">
          <Link
            to={href}
            className="outline-none after:absolute after:inset-0 after:rounded-xl after:content-['']"
            title={factory.name}
          >
            {factory.name}
          </Link>
        </h3>
        {active && (
          <span
            data-testid="active-badge"
            className="inline-flex h-5 shrink-0 items-center gap-1 rounded-full bg-status-ok/12 px-2 text-xs font-medium text-status-ok ring-1 ring-inset ring-status-ok/25"
          >
            <CircleCheckIcon className="size-3" aria-hidden /> Active
          </span>
        )}
        <DropdownMenu>
          <DropdownMenuTrigger
            render={
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label={`Actions for ${factory.name}`}
                data-testid="factory-card-menu"
                className="relative z-10 -mt-0.5 -mr-1.5 text-muted-foreground max-md:size-11 max-md:-mt-2.5 max-md:-mr-3"
              />
            }
          >
            <MoreHorizontalIcon />
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-44 max-md:[&_[data-slot=dropdown-menu-item]]:min-h-11">
            <DropdownMenuItem onClick={() => navigate(href)}>
              <ExternalLinkIcon /> Open
            </DropdownMenuItem>
            {!active && onActivate && (
              <DropdownMenuItem disabled={activating} onClick={() => onActivate(factory.name)}>
                <PowerIcon /> Set as active
              </DropdownMenuItem>
            )}
            <DropdownMenuItem onClick={() => openDuplicateFactory(factory.name)}>
              <CopyIcon /> Duplicate…
            </DropdownMenuItem>
            <DropdownMenuItem onClick={copyName}>
              <CopyIcon /> Copy name
            </DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem variant="destructive" onClick={() => onDelete(factory.name)}>
              <Trash2Icon /> Delete…
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>

      <p className="line-clamp-2 min-h-10 text-sm leading-5 text-muted-foreground">
        {factory.description || <span className="opacity-60">No description</span>}
      </p>

      <div className="mt-auto flex items-center gap-3 text-xs text-muted-foreground tabular-nums">
        <span className="inline-flex items-center gap-1.5">
          <WorkflowIcon className="size-3.5" />
          {factory.node_count} {factory.node_count === 1 ? 'node' : 'nodes'}
        </span>
        <span className="inline-flex items-center gap-1.5">
          <ClockIcon className="size-3.5" />
          <time dateTime={factory.updated_at}>{relativeTime(factory.updated_at)}</time>
        </span>
        {factory.has_draft && (
          <Badge variant="outline" className="ml-auto border-warning/40 bg-warning/10 text-foreground">
            Draft
          </Badge>
        )}
      </div>
    </article>
  )
}
