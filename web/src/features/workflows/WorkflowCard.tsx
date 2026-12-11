import { Hint } from '@/components/hint'
import { CalendarIcon, CircleCheckIcon, CopyIcon, ExternalLinkIcon, KanbanSquareIcon, MoreHorizontalIcon, PencilIcon, PowerIcon, PowerOffIcon, Trash2Icon, TriangleAlertIcon } from 'lucide-react'
import { Link, useNavigate } from 'react-router'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import type { WorkflowSummary, WorkflowType } from '@/lib/api/types'
import { workflowBoardPath, workflowEditorPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { WorkflowTypeIcon } from '@/lib/workflow-style'
import { relativeTime } from './format'
import { isActive } from './hooks'
import { openNewWorkflow } from './NewWorkflowDialog'

/** Why a workflow can't be deleted right now; null when it can. */
export function deleteBlocker(w: WorkflowSummary): string | null {
  if (isActive(w)) return 'Deactivate it first'
  const c = w.counts
  if (c.ready + c.running + c.failed + c.in_review + c.review + c.done > 0) return 'Move its claimed issues away first'
  return null
}

export function WorkflowCard({ workflow: w, type, activating, onActivate, onDeactivate, onDelete }: {
  workflow: WorkflowSummary
  type: WorkflowType | undefined
  activating: boolean
  onActivate: (w: WorkflowSummary) => void
  onDeactivate: (w: WorkflowSummary) => void
  onDelete: (w: WorkflowSummary) => void
}) {
  const navigate = useNavigate()
  const repo = useRepoId()
  const { id, name, description, active_version, created_at } = w.meta
  const active = active_version != null
  const href = workflowEditorPath(repo, id)
  const blocker = deleteBlocker(w)
  const errors = w.issues.filter((i) => i.severity === 'error').length
  const issueText = w.issues.length ? `${w.issues.length} activation ${w.issues.length === 1 ? 'issue' : 'issues'}${errors ? '' : ' (warnings)'}` : null
  const busy = w.counts.ready + w.counts.running

  return (
    <article
      data-testid="workflow-card"
      data-id={id}
      data-active={active || undefined}
      aria-label={name}
      className={cn(
        'group/card relative flex min-h-40 flex-col gap-3 rounded-xl border bg-card p-4 shadow-[var(--shadow-card)] transition-[box-shadow,border-color] duration-200 hover:border-foreground/20 hover:shadow-[var(--shadow-card-hover)] has-[a.stretch:focus-visible]:ring-3 has-[a.stretch:focus-visible]:ring-ring/40',
        active && 'border-status-ok/40',
      )}
    >
      <div className="flex items-start gap-3">
        <WorkflowTypeIcon type={type} tile className="size-9 [&_svg]:size-[18px]" />
        <div className="min-w-0 flex-1">
          <h3 className="truncate text-[15px] leading-5 font-semibold tracking-tight">
            <Link to={href} className="stretch rounded-sm outline-none after:absolute after:inset-0 after:rounded-xl after:content-['']" title={name}>
              {name}
            </Link>
          </h3>
          <p className="mt-0.5 truncate text-xs text-muted-foreground">{type?.name ?? w.meta.type}</p>
        </div>
        <DropdownMenu>
          <DropdownMenuTrigger
            render={
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label={`Actions for ${name}`}
                data-testid="workflow-card-menu"
                className="relative z-10 -mt-1 -mr-1.5 text-muted-foreground max-md:size-11 max-md:-mt-2.5 max-md:-mr-3"
              />
            }
          >
            <MoreHorizontalIcon />
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-60 max-md:[&_[data-slot=dropdown-menu-item]]:min-h-11">
            <DropdownMenuItem data-testid="menu-open-editor" onClick={() => navigate(href)}>
              <PencilIcon /> Open editor
            </DropdownMenuItem>
            {active && (
              <DropdownMenuItem data-testid="menu-open-board" onClick={() => navigate(workflowBoardPath(repo, id))}>
                <KanbanSquareIcon /> Open board
              </DropdownMenuItem>
            )}
            {active ? (
              <DropdownMenuItem data-testid="menu-deactivate" disabled={activating} onClick={() => onDeactivate(w)}>
                <PowerOffIcon /> Deactivate…
              </DropdownMenuItem>
            ) : (
              <DropdownMenuItem data-testid="menu-activate" disabled={activating || w.latest_version == null} onClick={() => onActivate(w)}>
                <PowerIcon /> {w.latest_version != null ? `Activate v${w.latest_version}` : 'Activate (publish first)'}
              </DropdownMenuItem>
            )}
            <DropdownMenuItem data-testid="menu-duplicate" onClick={() => openNewWorkflow({ source: 'copy', copyFrom: id, type: w.meta.type, name: `${name} copy`, description })}>
              <CopyIcon /> Duplicate…
            </DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem
              variant="destructive"
              data-testid="menu-delete"
              disabled={!!blocker}
              onClick={() => onDelete(w)}
              className="flex-wrap"
            >
              <Trash2Icon /> Delete…
              {blocker && <span className="w-full pl-6 text-xs font-normal text-muted-foreground">{blocker}</span>}
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>

      <p className="line-clamp-2 min-h-10 text-sm leading-5 text-muted-foreground">{description}</p>

      <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
        {active ? (
          <span data-testid="active-badge" className="inline-flex h-5 shrink-0 items-center gap-1 rounded-full bg-status-ok/12 px-2 text-xs font-medium text-status-ok-text ring-1 ring-status-ok/25 ring-inset">
            <CircleCheckIcon className="size-3" aria-hidden /> Active v{active_version}
          </span>
        ) : (
          <span data-testid="inactive-badge" className="inline-flex h-5 shrink-0 items-center rounded-full bg-muted px-2 text-xs font-medium text-muted-foreground ring-1 ring-border ring-inset">
            Inactive
          </span>
        )}
        {issueText && (
          <Tooltip>
            <TooltipTrigger
              render={
                <span
                  data-testid="issues-badge"
                  tabIndex={0}
                  className="relative z-10 inline-flex h-5 items-center gap-1 rounded-full bg-status-warn/12 px-2 text-xs font-medium text-status-warn-text ring-1 ring-status-warn/25 outline-none ring-inset focus-visible:ring-2"
                />
              }
            >
              <TriangleAlertIcon className="size-3" aria-hidden /> {issueText}
            </TooltipTrigger>
            <TooltipContent className="max-w-xs">
              <ul className="space-y-1">{w.issues.slice(0, 4).map((i, k) => <li key={k}>{i.message}</li>)}</ul>
            </TooltipContent>
          </Tooltip>
        )}
        {w.has_draft && (
          <Hint text={"Has unpublished changes"}><span data-testid="draft-dot" className="inline-flex items-center gap-1 text-xs text-muted-foreground">
            <span aria-hidden className="size-1.5 rounded-full bg-status-warn" /> Draft
          </span></Hint>
        )}
        {w.counts.review > 0 && (
          <span data-testid="card-review-chip" className="inline-flex h-5 items-center rounded-full bg-brand/10 px-2 text-[11px] font-medium text-brand ring-1 ring-brand/25 ring-inset">
            {w.counts.review} waiting for you
          </span>
        )}
        {active && busy > 0 && <span className="ml-auto text-xs text-muted-foreground tabular-nums">{w.counts.ready} ready · {w.counts.running} running</span>}
      </div>

      <div className="mt-auto flex items-center gap-3 border-t pt-2.5 text-xs text-muted-foreground tabular-nums">
        <span data-testid="latest-version" className="inline-flex items-center gap-1.5">
          {w.latest_version != null ? `Latest v${w.latest_version}` : 'No version yet'}
        </span>
        <span className="inline-flex min-w-0 items-center gap-1.5">
          <CalendarIcon className="size-3.5 shrink-0" aria-hidden />
          <time dateTime={created_at} className="truncate">Created {relativeTime(created_at)}</time>
        </span>
        {!active && w.latest_version != null && (
          <Button
            type="button"
            size="xs"
            variant="outline"
            data-testid="card-activate"
            disabled={activating}
            onClick={() => onActivate(w)}
            className="relative z-10 ml-auto max-md:h-9"
          >
            Activate v{w.latest_version}
          </Button>
        )}
        {active && (
          <Link to={workflowBoardPath(repo, id)} data-testid="card-open-board" className="relative z-10 ml-auto inline-flex items-center gap-1 rounded-sm font-medium text-foreground underline-offset-4 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring max-md:py-2">
            Board <ExternalLinkIcon className="size-3" aria-hidden />
          </Link>
        )}
      </div>
    </article>
  )
}
