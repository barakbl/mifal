import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { InboxList } from './InboxList'
import { sortAttention } from './lib'
import { useAttention } from './useAttention'

const HOME_ROWS = 5

/** The home page's top section: the first five rows of the inbox and a link to all of them. Nothing at 0; a note with Retry on error. */
export function InboxSection() {
  const q = useAttention()
  if (q.isPending) return <Skeleton data-testid="inbox-section-loading" className="h-24 rounded-xl" />
  if (q.isError && !q.data) {
    return (
      <p data-testid="inbox-section-error" role="alert" className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-xl border bg-card p-3 text-sm text-status-fail-text">
        Could not load what needs you.
        <Button type="button" variant="outline" size="sm" onClick={() => void q.refetch()}>Retry</Button>
        <Link to="/inbox" className="rounded-sm font-medium text-foreground underline underline-offset-2 outline-none focus-visible:ring-3 focus-visible:ring-ring/50">Open the inbox</Link>
      </p>
    )
  }
  if (!q.data || q.data.items.length === 0) return null
  const items = sortAttention(q.data.items)
  const total = q.data.counts.total
  return (
    <section data-testid="inbox-section" aria-label="Needs you" className="flex flex-col gap-3">
      <div className="flex items-baseline justify-between gap-3">
        <h2 className="text-base font-semibold tracking-tight">Needs you</h2>
        <Link to="/inbox" data-testid="inbox-see-all" className="rounded-sm text-sm font-medium text-foreground underline underline-offset-2 outline-none focus-visible:ring-3 focus-visible:ring-ring/50 max-md:py-2 touch-target-inline">
          See all ({total})
        </Link>
      </div>
      <InboxList items={items} limit={HOME_ROWS} />
    </section>
  )
}
