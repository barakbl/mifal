import { Link, useMatch } from 'react-router'
import { GaugeIcon } from 'lucide-react'
import { repoPath, useRepoId } from '@/lib/repo'

/** The strip every safety net screen carries: its `default` link opens the coverage gauges (flow f1, R53). */
export function NetNav({ issue }: { issue?: number }) {
  const repo = useRepoId()
  const onSurvey = useMatch(repoPath(repo, `/net/${issue ?? 0}`)) != null
  return (
    <nav aria-label="Safety net" className="mb-4 flex flex-wrap items-center gap-x-2 text-sm" data-testid="net-nav">
      <GaugeIcon className="size-4 text-muted-foreground" aria-hidden />
      <span className="font-medium">Safety net</span>
      <span aria-hidden className="text-muted-foreground">·</span>
      <Link
        to={repoPath(repo, '/net/gauges')}
        data-action="nav"
        className="inline-flex min-h-11 items-center rounded-md px-2 text-primary underline-offset-4 hover:underline md:min-h-8"
      >
        Coverage gauges
      </Link>
      {issue ? (
        <Link
          to={repoPath(repo, `/net/${issue}`)}
          data-action="survey"
          aria-current={onSurvey ? 'page' : undefined}
          className="inline-flex min-h-11 items-center rounded-md px-2 text-primary underline-offset-4 hover:underline md:min-h-8">
          Survey
        </Link>
      ) : null}
      {issue ? (
        <Link
          to={repoPath(repo, `/net/${issue}/findings`)}
          data-action="findings"
          className="inline-flex min-h-11 items-center rounded-md px-2 text-primary underline-offset-4 hover:underline md:min-h-8"
        >
          Suspected bugs and dead code
        </Link>
      ) : null}
    </nav>
  )
}
