import type { ReactNode } from 'react'
import { ListFilterIcon, SearchIcon } from 'lucide-react'
import { Input } from '@/components/ui/input'
import { useIsMobile } from '@/hooks/use-mobile'
import { cn } from '@/lib/utils'
import type { Idea, IdeaStatus } from '@/lib/api/types'
import { STATUSES, tagColor, tagCounts, type Filters, type GroupBy } from './lib'
import './ideas.css'

interface Props {
  filters: Filters
  onFilters: (f: Filters) => void
  by: GroupBy
  onBy: (by: GroupBy) => void
  open: boolean
  onOpen: (open: boolean) => void
  ideas: Idea[]
  starterTags: string[]
  /** the Ask box, which sits next to the search field (inside Filters on a phone) */
  ask?: ReactNode
}

function GroupBySelect({ by, onBy, className }: { by: GroupBy; onBy: (by: GroupBy) => void; className?: string }) {
  return (
    <label className={cn('flex items-center gap-2 text-sm text-muted-foreground', className)}>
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
  )
}

/** Search (and Ask) first; then the colored tag chips with counts, always on a desktop, with Group by at their end. On a phone
 *  the chips, status, Ask and Group by are behind the Filters button, which has its own icon. */
export function Toolbar({ filters, onFilters, by, onBy, open, onOpen, ideas, starterTags, ask }: Props) {
  const mobile = useIsMobile()
  const active = filters.tags.length + (filters.status !== 'all' ? 1 : 0)
  const set = (patch: Partial<Filters>) => onFilters({ ...filters, ...patch })
  const toggleTag = (t: string) => set({ tags: filters.tags.includes(t) ? filters.tags.filter((x) => x !== t) : [...filters.tags, t] })
  const clear = () => onFilters({ ...filters, tags: [], status: 'all' })
  const chips = (
    <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Tags">
      {tagCounts(ideas, starterTags).map(({ tag, count }) => (
        <button
          key={tag}
          type="button"
          data-color={tagColor(tag)}
          aria-pressed={filters.tags.includes(tag)}
          data-testid={`tag-chip-${tag}`}
          onClick={() => toggleTag(tag)}
          className="tag-chip inline-flex h-8 items-center gap-1 rounded-full px-3 text-sm outline-offset-2 max-md:h-11 max-md:px-4"
        >
          #{tag}<span className="text-xs opacity-70">{count}</span>
        </button>
      ))}
      {active > 0 && (
        <button type="button" onClick={clear} className="px-1 text-sm text-blue-600 underline-offset-2 hover:underline max-md:min-h-11 dark:text-blue-400">Clear</button>
      )}
    </div>
  )
  const status = (
    <label className="flex items-center gap-2 text-sm text-muted-foreground">
      Status
      <select
        value={filters.status}
        onChange={(e) => set({ status: e.target.value as IdeaStatus | 'all' })}
        className="h-11 rounded-lg border bg-background px-2 text-base text-foreground md:h-9 md:text-sm"
      >
        <option value="all">Any</option>
        {STATUSES.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
      </select>
    </label>
  )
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
        {!mobile && ask}
        {mobile && (
          <button
            type="button"
            data-testid="filters-button"
            aria-expanded={open}
            aria-controls="ideas-filters"
            aria-label={active ? `Filters: tags, status (${active} on)` : 'Filters: tags, status'}
            onClick={() => onOpen(!open)}
            className={cn('inline-flex h-11 shrink-0 items-center gap-1.5 rounded-lg border bg-background px-3 text-sm font-medium outline-offset-2 hover:bg-muted', open && 'bg-muted')}
          >
            <ListFilterIcon className="size-4" aria-hidden />
            <span>Filters</span>
            {active > 0 && <span className="text-xs font-normal text-muted-foreground">· {active}</span>}
          </button>
        )}
      </div>
      {mobile ? (
        open && (
          <div id="ideas-filters" data-testid="ideas-filters" className="flex flex-col gap-3 rounded-xl border bg-card p-3">
            {ask}
            {chips}
            <div className="flex flex-wrap items-center gap-3">{status}<GroupBySelect by={by} onBy={onBy} className="flex-1" /></div>
          </div>
        )
      ) : (
        <div data-testid="ideas-filters" className="flex flex-wrap items-center gap-x-4 gap-y-2">
          {chips}
          <div className="ml-auto flex items-center gap-4">{status}<GroupBySelect by={by} onBy={onBy} /></div>
        </div>
      )}
    </div>
  )
}
