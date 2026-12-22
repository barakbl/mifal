import { InboxIcon } from 'lucide-react'
import { Link } from 'react-router'
import { buttonVariants } from '@/components/ui/button'
import type { RecentTriage } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { useRepoName } from './hooks'
import { RecentRow } from './RecentRow'
import { UNDO_MINUTES } from './lib'

/** Recently triaged tickets; the first-use empty state when there are none (of `repo`, when the page is filtered on one).
 * `fetchedAt` is when the list arrived. */
export function RecentList({ items, now, fetchedAt, limit, repo }: { items: RecentTriage[]; now: number; fetchedAt: number; limit?: number; repo?: string | null }) {
  const repoName = useRepoName()
  if (items.length === 0) {
    return (
      <div data-testid="recent-empty" className="flex flex-col items-center rounded-2xl border border-dashed px-6 py-12 text-center">
        <div className="mb-4 grid size-11 place-items-center rounded-full bg-muted text-muted-foreground"><InboxIcon className="size-5" aria-hidden /></div>
        <h2 className="text-base font-semibold break-words">{repo ? `Nothing triaged in ${repoName(repo)} yet` : 'Nothing triaged yet'}</h2>
        <p className="mt-1 max-w-sm text-sm text-muted-foreground">Issues you triage show up here. You can undo a triage for {UNDO_MINUTES} minutes after it.</p>
        <div className="mt-5 flex flex-wrap items-center justify-center gap-2">
          <Link to={repo ? `/triage?repo=${encodeURIComponent(repo)}` : '/triage'} className={cn(buttonVariants({ variant: 'default' }), 'max-md:h-11')} data-testid="recent-go-list">Go to the triage list</Link>
          {repo && <Link to="/triage/recent" className={cn(buttonVariants({ variant: 'outline' }), 'max-md:h-11')} data-testid="recent-all-repos">Show all repos</Link>}
        </div>
      </div>
    )
  }
  return (
    <ul data-testid="recent-list" className="divide-y overflow-hidden rounded-xl border bg-card">
      {(limit ? items.slice(0, limit) : items).map((r) => (
        <RecentRow key={`${r.repo}#${r.number}`} item={r} repoName={repoName(r.repo)} now={now} fetchedAt={fetchedAt} />
      ))}
    </ul>
  )
}
