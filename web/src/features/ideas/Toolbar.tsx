import type { ReactNode } from 'react'
import { ListFilterIcon, SearchIcon } from 'lucide-react'
import { Input } from '@/components/ui/input'
import { cn } from '@/lib/utils'
import type { IdeaStatus } from '@/lib/api/types'
import { STATUSES, tagCounts, type Filters, type GroupBy } from './lib'
import type { Idea } from '@/lib/api/types'

interface Props {
  filters: Filters
  onFilters: (f: Filters) => void
  by: GroupBy
  onBy: (by: GroupBy) => void
  open: boolean
  onOpen: (open: boolean) => void
  ideas: Idea[]
  starterTags: string[]
  /** the Ask box, which sits next to the search field (below it on a phone) */
  ask?: ReactNode
}

/** Search, the Filters button (its own icon, not the magnifier; it says tags are in there), the group-by control and the
 *  Filters panel: tags, status and closed ideas. */
export function Toolbar({ filters, onFilters, by, onBy, open, onOpen, ideas, starterTags, ask }: Props) {
  const active = filters.tags.length + (filters.status !== 'all' ? 1 : 0) + (filters.showClosed ? 1 : 0)
  const set = (patch: Partial<Filters>) => onFilters({ ...filters, ...patch })
  const toggleTag = (t: string) => set({ tags: filters.tags.includes(t) ? filters.tags.filter((x) => x !== t) : [...filters.tags, t] })
  return (
    <div className="flex flex-col gap-3" data-testid="ideas-toolbar">
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-0 flex-1 basis-48">
          <SearchIcon className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
          <Input
            type="search"
            value={filters.q}
            onChange={(e) => set({ q: e.target.value })}
            placeholder="Search notes, briefs and tags"
            aria-label="Search ideas"
            className="h-11 pl-9 md:h-9"
          />
        </div>
        {ask}
        <button
          type="button"
          data-testid="filters-button"
          aria-expanded={open}
          aria-controls="ideas-filters"
          aria-label={active ? `Filters: tags, status (${active} on)` : 'Filters: tags, status'}
          onClick={() => onOpen(!open)}
          className={cn('inline-flex h-11 shrink-0 items-center gap-1.5 rounded-lg border bg-background px-3 text-sm font-medium outline-offset-2 hover:bg-muted md:h-9', open && 'bg-muted')}
        >
          <ListFilterIcon className="size-4" aria-hidden />
          <span>Filters</span>
          <span className="text-xs font-normal text-muted-foreground">{active ? `· ${active}` : 'tags'}</span>
        </button>
        <label className="flex items-center gap-2 text-sm text-muted-foreground max-md:w-full md:ml-auto">
          Group by
          <select
            value={by}
            onChange={(e) => onBy(e.target.value as GroupBy)}
            className="h-11 rounded-lg border bg-background px-2 text-base text-foreground outline-offset-2 max-md:flex-1 md:h-9 md:text-sm"
          >
            <option value="maturity">Maturity</option>
            <option value="status">Status</option>
            <option value="tag">Tag</option>
          </select>
        </label>
      </div>
      {open && (
        <div id="ideas-filters" data-testid="ideas-filters" className="flex flex-col gap-3 rounded-xl border bg-card p-3">
          <div>
            <p className="mb-1.5 text-xs font-medium text-muted-foreground">Tags</p>
            <div className="flex flex-wrap gap-1.5">
              {tagCounts(ideas, starterTags).map(({ tag, count }) => (
                <button
                  key={tag}
                  type="button"
                  aria-pressed={filters.tags.includes(tag)}
                  onClick={() => toggleTag(tag)}
                  className="inline-flex h-8 items-center gap-1 rounded-full border px-3 text-sm outline-offset-2 hover:bg-muted aria-pressed:border-foreground aria-pressed:bg-foreground aria-pressed:text-background max-md:h-11 max-md:px-4"
                >
                  #{tag}<span className="text-xs opacity-70">{count}</span>
                </button>
              ))}
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-4">
            <label className="flex items-center gap-2 text-sm">
              Status
              <select
                value={filters.status}
                onChange={(e) => set({ status: e.target.value as IdeaStatus | 'all' })}
                className="h-9 rounded-lg border bg-background px-2 text-sm max-md:h-11"
              >
                <option value="all">Any</option>
                {STATUSES.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
              </select>
            </label>
            <label className="flex items-center gap-2 text-sm max-md:min-h-11">
              <input type="checkbox" checked={filters.showClosed} onChange={(e) => set({ showClosed: e.target.checked })} className="size-4" />
              Show closed
            </label>
            {active > 0 && (
              <button type="button" onClick={() => onFilters({ ...filters, tags: [], status: 'all', showClosed: false })} className="text-sm text-muted-foreground underline underline-offset-2 max-md:min-h-11">
                Clear filters
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
