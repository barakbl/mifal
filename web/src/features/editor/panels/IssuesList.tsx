import { AlertCircleIcon, ChevronRightIcon, TriangleAlertIcon } from 'lucide-react'
import type { ValidationIssue } from '@/lib/api/types'
import { cn } from '@/lib/utils'

/** Activation/validation issues from a 422. With `onPick`, issues that point at a node or edge are clickable. */
export function IssuesList({ issues, onPick, className }: {
  issues: ValidationIssue[]
  onPick?: (issue: ValidationIssue) => void
  className?: string
}) {
  const errors = issues.filter((i) => i.severity === 'error').length
  return (
    <div className={className}>
      <p className="mb-2 text-xs text-muted-foreground tabular-nums">
        {errors} error{errors === 1 ? '' : 's'}
        {issues.length > errors && `, ${issues.length - errors} warning${issues.length - errors === 1 ? '' : 's'}`}
      </p>
      <ul className="max-h-[min(40dvh,18rem)] divide-y overflow-y-auto rounded-lg border bg-background">
        {issues.map((i, idx) => {
          const clickable = !!onPick && !!(i.node_id || i.edge_id)
          const Icon = i.severity === 'error' ? AlertCircleIcon : TriangleAlertIcon
          const body = (
            <>
              <Icon
                aria-label={i.severity === 'error' ? 'Error' : 'Warning'}
                className={cn('mt-0.5 size-4 shrink-0', i.severity === 'error' ? 'text-destructive' : 'text-status-warn-text')}
              />
              <span className="min-w-0 flex-1 text-sm leading-snug">{i.message}</span>
              {clickable && <ChevronRightIcon className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />}
            </>
          )
          return (
            <li key={`${i.code}-${i.node_id}-${i.edge_id}-${idx}`}>
              {clickable ? (
                <button
                  type="button"
                  data-testid="activation-issue"
                  data-severity={i.severity}
                  onClick={() => onPick!(i)}
                  className="flex min-h-11 w-full items-start gap-2.5 px-3 py-2.5 text-left outline-none hover:bg-muted focus-visible:bg-muted"
                >
                  {body}
                </button>
              ) : (
                <div data-testid="activation-issue" data-severity={i.severity} className="flex items-start gap-2.5 px-3 py-2.5">
                  {body}
                </div>
              )}
            </li>
          )
        })}
      </ul>
    </div>
  )
}
