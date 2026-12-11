import { Hint } from '@/components/hint'
import { Link } from 'react-router'
import type { WorkflowCounts } from '@/lib/api/types'
import { workflowBoardPath } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { WorkflowTypeIcon } from '@/lib/workflow-style'
import { useTypeMap } from './hooks'

const describe = (w: WorkflowCounts) =>
  `${w.name}: ${w.ready} ready, ${w.running} running${w.failed ? `, ${w.failed} failed` : ''}${w.in_review ? `, ${w.in_review} in review` : ''}${w.review ? `, ${w.review} waiting for you` : ''}`

/**
 * Per active workflow: its type icon and the number of issues in flight (Ready + running). Compact enough for a repo
 * card or a switcher row; `link` makes each chip open that workflow's board (cards stretch their own link, so the
 * chips sit above it).
 */
export function WorkflowCountChips({ repo, workflows, max = 4, link = false, names = false, className }: {
  repo: string
  workflows: WorkflowCounts[]
  max?: number
  link?: boolean
  /** show each workflow's name next to its icon (two workflows of one type are otherwise identical chips) */
  names?: boolean
  className?: string
}) {
  const types = useTypeMap()
  if (workflows.length === 0) return null
  const shown = workflows.slice(0, max)
  const hidden = workflows.length - shown.length
  const chip = 'inline-flex h-6 max-w-full min-w-0 items-center gap-1 rounded-full bg-muted/70 px-2 text-xs font-medium tabular-nums ring-1 ring-border ring-inset'
  return (
    <ul aria-label="Workflows" data-testid="workflow-counts" className={cn('flex min-w-0 flex-wrap items-center gap-1.5', className)}>
      {shown.map((w) => {
        const n = w.ready + w.running
        const body = (
          <>
            <WorkflowTypeIcon type={types.get(w.type)} className="size-3.5" />
            {names && <span aria-hidden className="max-w-28 truncate font-normal text-muted-foreground">{w.name}</span>}
            <span className={cn(n > 0 ? 'text-foreground' : 'text-muted-foreground')}>{n}</span>
            {w.review > 0 && (
              <span data-testid={`workflow-review-${w.workflow}`} aria-hidden className="inline-flex items-center gap-1 text-brand">
                <span className="size-1.5 rounded-full bg-brand" />{w.review}
              </span>
            )}
          </>
        )
        return (
          <li key={w.workflow} className="min-w-0">
            {link ? (
              <Link
                to={workflowBoardPath(repo, w.workflow)}
                title={describe(w)}
                aria-label={describe(w)}
                data-testid={`workflow-count-${w.workflow}`}
                className={cn(chip, 'relative z-10 outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring max-md:h-8')}
              >
                {body}
              </Link>
            ) : (
              <Hint text={describe(w)}><span aria-label={describe(w)} data-testid={`workflow-count-${w.workflow}`} className={chip}>{body}</span></Hint>
            )}
          </li>
        )
      })}
      {hidden > 0 && <li className="text-xs text-muted-foreground" aria-label={`${hidden} more workflows`}>+{hidden}</li>}
    </ul>
  )
}
