import { CalendarRangeIcon, ChevronDownIcon, SearchIcon, SlidersHorizontalIcon, XIcon } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Sheet, SheetContent, SheetDescription, SheetFooter, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { cn } from '@/lib/utils'
import {
  KIND_OPTIONS, STATUS_OPTIONS, WINDOWS, activeFilterCount, boardOptions, narrowBoards, type BoardOption, type DashFilters,
} from './lib/filters'

export interface RepoOption { id: string; name: string }
interface Props {
  filters: DashFilters
  repos: RepoOption[]
  boards: BoardOption[]
  mobile: boolean
  onChange: (patch: Partial<DashFilters>, opts?: { replace?: boolean }) => void
  onReset: () => void
}

const FIELD = 'h-8 rounded-lg border border-border bg-background px-2.5 text-sm outline-none transition-colors hover:bg-muted focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 dark:border-input dark:bg-input/30 max-md:h-11'
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)

/** `datetime-local` wants local "YYYY-MM-DDTHH:mm". */
const toLocalInput = (iso: string | null) => {
  const d = iso ? new Date(iso) : new Date()
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`
}

function WindowPicker({ filters, onChange }: Pick<Props, 'filters' | 'onChange'>) {
  const [open, setOpen] = useState(false)
  const [from, setFrom] = useState(() => toLocalInput(filters.from ?? new Date(Date.now() - 86_400_000).toISOString()))
  const [to, setTo] = useState(() => toLocalInput(filters.to))
  const valid = from && to && new Date(from).getTime() < new Date(to).getTime()
  return (
    <div className="flex items-center gap-1.5">
      <ToggleGroup
        aria-label="Time window"
        data-testid="window-group"
        value={filters.win === 'custom' ? [] : [filters.win]}
        onValueChange={(v) => { if (v[0]) onChange({ win: v[0] as DashFilters['win'], from: null, to: null }) }}
        spacing={0}
        className="rounded-lg border bg-muted/40 p-0.5 max-md:w-full"
      >
        {WINDOWS.map((w) => (
          <ToggleGroupItem
            key={w.key}
            value={w.key}
            data-testid={`window-${w.key}`}
            className="h-7 min-w-9 pointer-coarse:min-w-11 flex-1 rounded-md px-2.5 text-xs tabular-nums text-muted-foreground aria-pressed:bg-background aria-pressed:text-foreground aria-pressed:shadow-sm max-md:h-10"
          >
            {w.label}
          </ToggleGroupItem>
        ))}
      </ToggleGroup>
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger render={<Button variant={filters.win === 'custom' ? 'secondary' : 'outline'} className="max-md:h-11" data-testid="window-custom" aria-pressed={filters.win === 'custom'} />}>
          <CalendarRangeIcon /> Custom
        </PopoverTrigger>
        <PopoverContent align="start" className="w-72 gap-3">
          <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">From (local time)
            <input type="datetime-local" value={from} onChange={(e) => setFrom(e.target.value)} className={FIELD} data-testid="custom-from" />
          </label>
          <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">To (local time)
            <input type="datetime-local" value={to} onChange={(e) => setTo(e.target.value)} className={FIELD} data-testid="custom-to" />
          </label>
          {!valid && <p role="alert" className="text-xs text-status-fail-text">From must be before To.</p>}
          <Button
            disabled={!valid}
            onClick={() => {
              onChange({ win: 'custom', from: new Date(from).toISOString(), to: new Date(to).toISOString() })
              setOpen(false)
            }}
          >
            Apply range
          </Button>
        </PopoverContent>
      </Popover>
    </div>
  )
}

function MultiSelect({ label, options, value, onChange, testid }: { label: string; options: { id: string; name: string }[]; value: string[]; onChange: (v: string[]) => void; testid: string }) {
  return (
    <Popover>
      <PopoverTrigger render={<Button variant="outline" className="max-md:h-11 max-md:w-full max-md:justify-between" data-testid={testid} />}>
        {label}{value.length > 0 && <span className="rounded-full bg-brand/15 px-1.5 text-[11px] font-semibold text-brand tabular-nums">{value.length}</span>}
        <ChevronDownIcon className="text-muted-foreground" />
      </PopoverTrigger>
      <PopoverContent align="start" className="max-h-72 w-64 gap-0.5 overflow-y-auto p-1.5">
        {options.length === 0 ? (
          <p className="px-2 py-3 text-sm text-muted-foreground">Nothing to choose from.</p>
        ) : options.map((o) => (
          <label key={o.id} className="flex min-h-9 cursor-pointer items-center gap-2.5 rounded-md px-2 text-sm hover:bg-muted has-focus-visible:ring-2 has-focus-visible:ring-ring">
            <input
              type="checkbox"
              className="size-4 accent-brand"
              checked={value.includes(o.id)}
              onChange={(e) => onChange(e.target.checked ? [...value, o.id] : value.filter((x) => x !== o.id))}
            />
            <span className="truncate">{o.name}</span>
          </label>
        ))}
      </PopoverContent>
    </Popover>
  )
}

const ANY = '__any'

function FilterSelect({ label, value, options, onChange, testid }: { label: string; value: string; options: readonly string[]; onChange: (v: string) => void; testid: string }) {
  const items = [{ value: ANY, label: `${label}: any` }, ...options.map((o) => ({ value: o, label: cap(o) }))]
  return (
    <Select value={value || ANY} items={items} onValueChange={(v) => onChange(v === ANY ? '' : (v as string))}>
      <SelectTrigger aria-label={label} data-testid={testid} className={cn('max-md:h-11 max-md:w-full', !value && 'text-muted-foreground')}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent alignItemWithTrigger={false}>
        {items.map((i) => <SelectItem key={i.value} value={i.value} className="min-h-11 md:min-h-0">{i.label}</SelectItem>)}
      </SelectContent>
    </Select>
  )
}

function SearchBox({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const [text, setText] = useState(value)
  const [seen, setSeen] = useState(value)
  if (seen !== value) { setSeen(value); setText(value) }
  // debounced; replaces the history entry so the back button isn't flooded with keystrokes
  useEffect(() => {
    if (text === value) return
    const t = setTimeout(() => onChange(text), 300)
    return () => clearTimeout(t)
  }, [text, value, onChange])
  return (
    <div className="relative min-w-0 md:w-56">
      <SearchIcon aria-hidden className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground" />
      <input
        type="search"
        aria-label="Search tickets by number or title"
        data-testid="filter-search"
        placeholder="Ticket # or title"
        value={text}
        onChange={(e) => setText(e.target.value)}
        className={cn(FIELD, 'w-full pl-8')}
      />
    </div>
  )
}

function Chip({ label, onRemove, testid }: { label: string; onRemove: () => void; testid: string }) {
  return (
    <span data-testid={testid} className="inline-flex h-7 max-w-full items-center gap-1 rounded-full bg-muted pl-2.5 pr-1 text-xs font-medium">
      <span className="truncate">{label}</span>
      <button type="button" aria-label={`Remove filter ${label}`} onClick={onRemove} className="grid size-5 shrink-0 place-items-center rounded-full outline-none hover:bg-foreground/10 focus-visible:ring-2 focus-visible:ring-ring">
        <XIcon aria-hidden className="size-3" />
      </button>
    </span>
  )
}

function Chips({ filters, repos, boards, onChange }: Pick<Props, 'filters' | 'repos' | 'boards' | 'onChange'>) {
  const rn = (id: string) => repos.find((r) => r.id === id)?.name ?? id
  const bn = (id: string) => boards.find((b) => b.id === id)?.name ?? id
  const chips = [
    ...filters.repos.map((id) => ({ k: `repo-${id}`, label: `Repo: ${rn(id)}`, rm: () => onChange({ repos: filters.repos.filter((x) => x !== id), boards: narrowBoards(filters.boards, boards, filters.repos.filter((x) => x !== id)) }) })),
    ...filters.boards.map((id) => ({ k: `board-${id}`, label: `Board: ${bn(id)}`, rm: () => onChange({ boards: filters.boards.filter((x) => x !== id) }) })),
    ...(filters.status ? [{ k: 'status', label: `Status: ${filters.status}`, rm: () => onChange({ status: '' }) }] : []),
    ...(filters.kind ? [{ k: 'kind', label: `Kind: ${filters.kind}`, rm: () => onChange({ kind: '' }) }] : []),
    ...(filters.reason ? [{ k: `reason-${filters.reason}`, label: `Reason: ${filters.reason}`, rm: () => onChange({ reason: '' }) }] : []),
    ...(filters.q ? [{ k: 'q', label: `Search: ${filters.q}`, rm: () => onChange({ q: '' }) }] : []),
  ]
  if (!chips.length) return null
  return (
    <ul aria-label="Active filters" data-testid="filter-chips" className="flex flex-wrap items-center gap-1.5">
      {chips.map((c) => <li key={c.k} className="max-w-full"><Chip testid={`chip-${c.k}`} label={c.label} onRemove={c.rm} /></li>)}
    </ul>
  )
}

function Fields({ filters, repos, boards, onChange }: Pick<Props, 'filters' | 'repos' | 'boards' | 'onChange'>) {
  return (
    <>
      <MultiSelect
        label="Repos"
        testid="filter-repos"
        options={repos}
        value={filters.repos}
        onChange={(v) => onChange({ repos: v, boards: narrowBoards(filters.boards, boards, v) })}
      />
      <MultiSelect label="Boards" testid="filter-boards" options={boardOptions(boards, filters.repos)} value={filters.boards} onChange={(v) => onChange({ boards: v })} />
      <FilterSelect label="Status" testid="filter-status" value={filters.status} options={STATUS_OPTIONS} onChange={(v) => onChange({ status: v })} />
      <FilterSelect label="Kind" testid="filter-kind" value={filters.kind} options={KIND_OPTIONS} onChange={(v) => onChange({ kind: v })} />
      <SearchBox value={filters.q} onChange={(q) => onChange({ q }, { replace: true })} />
    </>
  )
}

export function FilterBar(p: Props) {
  const [sheet, setSheet] = useState(false)
  const count = activeFilterCount(p.filters)
  return (
    <div data-testid="filter-bar" className="flex flex-col gap-2.5">
      {p.mobile ? (
        <div className="flex items-center gap-2">
          <Button variant="outline" className="h-11 flex-1 justify-center" data-testid="open-filters" onClick={() => setSheet(true)}>
            <SlidersHorizontalIcon /> Filters
            {count > 0 && <span className="rounded-full bg-brand/15 px-1.5 text-[11px] font-semibold text-brand tabular-nums">{count}</span>}
          </Button>
          <div className="flex-[2]"><SearchBox value={p.filters.q} onChange={(q) => p.onChange({ q }, { replace: true })} /></div>
        </div>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          <WindowPicker filters={p.filters} onChange={p.onChange} />
          <span aria-hidden className="mx-1 hidden h-5 w-px bg-border lg:block" />
          <Fields {...p} />
          {count > 0 && <Button variant="ghost" onClick={p.onReset}>Reset</Button>}
        </div>
      )}
      {p.mobile && (
        <p data-testid="window-caption" className="text-xs text-muted-foreground tabular-nums">
          {p.filters.win === 'custom' && p.filters.from && p.filters.to
            ? `${new Date(p.filters.from).toLocaleString()} – ${new Date(p.filters.to).toLocaleString()}`
            : `Window: ${WINDOWS.find((w) => w.key === p.filters.win)?.label ?? ''}`}
        </p>
      )}
      <Chips filters={p.filters} repos={p.repos} boards={p.boards} onChange={p.onChange} />
      {p.mobile && (
        <Sheet open={sheet} onOpenChange={setSheet}>
          <SheetContent side="bottom" className="max-h-[85dvh] gap-0 rounded-t-xl" data-testid="filters-sheet">
            <SheetHeader><SheetTitle>Filters</SheetTitle><SheetDescription>Narrow the dashboard. Changes apply right away.</SheetDescription></SheetHeader>
            <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto px-4 pb-2">
              <WindowPicker filters={p.filters} onChange={p.onChange} />
              <MultiSelect label="Repos" testid="filter-repos" options={p.repos} value={p.filters.repos} onChange={(v) => p.onChange({ repos: v, boards: narrowBoards(p.filters.boards, p.boards, v) })} />
              <MultiSelect label="Boards" testid="filter-boards" options={boardOptions(p.boards, p.filters.repos)} value={p.filters.boards} onChange={(v) => p.onChange({ boards: v })} />
              <FilterSelect label="Status" testid="filter-status" value={p.filters.status} options={STATUS_OPTIONS} onChange={(v) => p.onChange({ status: v })} />
              <FilterSelect label="Kind" testid="filter-kind" value={p.filters.kind} options={KIND_OPTIONS} onChange={(v) => p.onChange({ kind: v })} />
            </div>
            <SheetFooter className="flex-row gap-2 pb-[max(1rem,env(safe-area-inset-bottom))]">
              <Button variant="outline" className="h-11 flex-1" onClick={p.onReset} disabled={count === 0}>Reset</Button>
              <Button className="h-11 flex-1" onClick={() => setSheet(false)}>Done</Button>
            </SheetFooter>
          </SheetContent>
        </Sheet>
      )}
    </div>
  )
}
