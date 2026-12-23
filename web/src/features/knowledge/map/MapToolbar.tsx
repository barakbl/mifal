import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { ArrowLeftIcon, ChevronDownIcon, ListFilterIcon, SearchIcon, SlidersHorizontalIcon, XIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { useIsMobile } from '@/hooks/use-mobile'
import { Switch } from '@/components/ui/switch'
import type { BrainMapNote } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { DERIVED_KINDS, EDGE_HINT, EDGE_LABEL, type EdgeKind } from './edges'
import { HEALTH, filtersOn, type Filters, type HealthKey } from './health'
import { splitMatch } from './search'
import { Segmented } from '../Segmented'
import { CLUSTER_LABEL, CLUSTERS, clusterColor, clusterOf, type Cluster } from './style'

const MAX_RESULTS = 8

export type KnowledgeView = 'notes' | 'map' | 'impact'
const VIEWS: { value: KnowledgeView; label: string }[] = [{ value: 'notes', label: 'Notes' }, { value: 'map', label: 'Map' }, { value: 'impact', label: 'Impact' }]
const ICON_BTN = 'size-11 shrink-0'

/** The phone's top bar (design 867): the way back, "Knowledge · Map" over the repo, and the tools as icons. The title is a menu: Notes, Map, Impact. */
export function PhoneBar({ view, onView, repo, children }: { view: KnowledgeView; onView: (v: KnowledgeView) => void; repo: string; children?: ReactNode }) {
  const [menu, setMenu] = useState(false)
  return (
    <div className="flex h-14 shrink-0 items-center gap-1 border-b bg-background px-1.5" data-testid="map-topbar">
      <Button variant="ghost" size="icon" className={ICON_BTN} aria-label="Back to Notes" data-testid="map-back-notes" onClick={() => onView('notes')}><ArrowLeftIcon /></Button>
      <Popover open={menu} onOpenChange={setMenu}>
        <PopoverTrigger render={<button type="button" data-testid="map-title" aria-label={`Knowledge view: ${VIEWS.find((v) => v.value === view)?.label}. Change`} className="flex min-h-11 min-w-0 flex-1 flex-col items-start justify-center rounded-md px-1.5 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring" />}>
          <span className="flex items-center gap-1 text-sm font-semibold leading-tight">Knowledge · {VIEWS.find((v) => v.value === view)?.label}<ChevronDownIcon className="size-3.5 text-muted-foreground" /></span>
          <span className="max-w-full truncate text-xs leading-tight text-muted-foreground" data-testid="map-topbar-repo">{repo}</span>
        </PopoverTrigger>
        <PopoverContent align="start" className="w-48 gap-0.5 p-1.5" aria-label="Knowledge view">
          {VIEWS.map((v) => (
            <button key={v.value} type="button" data-testid={`map-view-${v.value}`} aria-current={v.value === view || undefined} onClick={() => { setMenu(false); onView(v.value) }}
              className={cn('flex min-h-11 items-center rounded-md px-3 text-left text-sm hover:bg-muted', v.value === view && 'bg-muted font-medium')}>{v.label}</button>
          ))}
        </PopoverContent>
      </Popover>
      {children}
    </div>
  )
}

/** What the map shows while it loads, fails or is empty: just the way to the other views. */
export function PlainBar({ view, onView, repo }: { view: KnowledgeView; onView: (v: KnowledgeView) => void; repo: string }) {
  const phone = useIsMobile()
  if (phone) return <PhoneBar view={view} onView={onView} repo={repo} />
  return (
    <div className="flex h-12 shrink-0 items-center border-b bg-background px-4" data-testid="map-toolbar">
      <ViewSwitch view={view} onView={onView} />
    </div>
  )
}

function ViewSwitch({ view, onView }: { view: KnowledgeView; onView: (v: KnowledgeView) => void }) {
  return <Segmented value={view} onChange={onView} label="Knowledge view" testId="knowledge-view" className="shrink-0" options={VIEWS} />
}

/** A little sample of how the kind is drawn on the map (the same dash and weight as the line). */
export function LineSample({ kind }: { kind: EdgeKind }) {
  const s = {
    link: { stroke: 'var(--muted-foreground)', width: 1.5, dash: undefined, cap: 'butt' },
    source: { stroke: 'var(--map-edge-source)', width: 1.75, dash: '7 5', cap: 'butt' },
    paths: { stroke: 'var(--map-edge-paths)', width: 2.6, dash: '0.1 5', cap: 'round' },
    together: { stroke: 'var(--map-edge-together)', width: 4, dash: undefined, cap: 'round' },
  }[kind]
  return (
    <svg width="28" height="8" viewBox="0 0 28 8" aria-hidden className="shrink-0" data-testid={`line-sample-${kind}`}>
      <path d="M1 4H27" fill="none" stroke={s.stroke} strokeWidth={s.width} strokeDasharray={s.dash} strokeLinecap={s.cap as 'butt'} />
    </svg>
  )
}

function EdgeChips({ edges, onToggle }: { edges: ReadonlySet<EdgeKind>; onToggle: (k: EdgeKind) => void }) {
  return (
    <div role="group" aria-label="Edges" data-testid="map-edges" className="flex shrink-0 items-center gap-1.5 max-lg:hidden">
      <span className="text-xs text-muted-foreground">Edges</span>
      {(['link', ...DERIVED_KINDS] as const).map((k) => {
        const on = edges.has(k)
        return (
          <button
            key={k}
            type="button"
            aria-pressed={on}
            aria-disabled={k === 'link' || undefined}
            data-testid={`edge-chip-${k}`}
            onClick={() => k !== 'link' && onToggle(k)}
            className={cn(
              'inline-flex h-8 items-center gap-2 rounded-full border px-3 text-xs font-medium transition-colors focus-visible:outline-2 focus-visible:outline-ring',
              on ? 'border-foreground/30 bg-secondary text-foreground' : 'bg-card text-muted-foreground hover:bg-muted',
              k === 'link' && 'cursor-default',
            )}
          >
            <LineSample kind={k} />
            {EDGE_LABEL[k]}
          </button>
        )
      })}
    </div>
  )
}

/** Under lg the chips would not fit: the same switches in a popover. */
function EdgesPopover({ edges, onToggle }: { edges: ReadonlySet<EdgeKind>; onToggle: (k: EdgeKind) => void }) {
  const on = DERIVED_KINDS.filter((k) => edges.has(k)).length
  return (
    <Popover>
      <PopoverTrigger render={<Button variant="ghost" size="icon" className={cn(ICON_BTN, 'relative lg:hidden')} aria-label={on > 0 ? `Edges (${on} more on)` : 'Edges'} data-testid="map-edges-menu" />}>
        <SlidersHorizontalIcon />{on > 0 && <span className="absolute right-1 top-1 grid min-w-4 place-items-center rounded-full bg-primary px-1 text-[10px] font-medium tabular-nums text-primary-foreground">{on}</span>}
      </PopoverTrigger>
      <PopoverContent align="end" className="w-72 max-w-[calc(100vw-1.5rem)] gap-1 p-2" aria-label="Edges">
        {(['link', ...DERIVED_KINDS] as const).map((k) => (
          <label key={k} className="flex min-h-11 items-center gap-3 rounded-md px-2 text-sm">
            <LineSample kind={k} />
            <span className="flex-1">{EDGE_LABEL[k]}<span className="block text-xs text-muted-foreground">{EDGE_HINT[k]}</span></span>
            <Switch checked={edges.has(k)} disabled={k === 'link'} onCheckedChange={() => onToggle(k)} aria-label={EDGE_LABEL[k]} />
          </label>
        ))}
      </PopoverContent>
    </Popover>
  )
}

function Check({ label, checked, onChange, lead }: { label: string; checked: boolean; onChange: () => void; lead?: ReactNode }) {
  return (
    <label className="flex min-h-9 cursor-pointer items-center gap-2 rounded-md px-1.5 text-sm hover:bg-muted max-md:min-h-11">
      <input type="checkbox" checked={checked} onChange={onChange} className="size-4 accent-[var(--primary)]" />
      {lead}
      <span>{label}</span>
    </label>
  )
}

const flip = <T,>(set: ReadonlySet<T>, v: T): Set<T> => { const n = new Set(set); if (n.has(v)) n.delete(v); else n.add(v); return n }

function WholeSwitch({ whole, onWhole, className }: { whole: boolean; onWhole: (on: boolean) => void; className?: string }) {
  return (
    <label className={cn('flex min-h-9 cursor-pointer items-center gap-2 text-sm max-md:min-h-11', className)}>
      <Switch checked={whole} onCheckedChange={onWhole} aria-label="Whole brain" data-testid="map-whole" />
      <span>Whole brain</span>
    </label>
  )
}

function FiltersPopover({ notes, filters, onChange, shown, total, phone, whole, onWhole }: { notes: BrainMapNote[]; filters: Filters; onChange: (f: Filters) => void; shown: number; total: number; phone: boolean; whole: boolean; onWhole: (on: boolean) => void }) {
  const types = CLUSTERS.filter((c) => c !== 'hub' && notes.some((n) => clusterOf(n) === c))
  const repos = [...new Set(notes.flatMap((n) => n.repos))].sort()
  const count = filters.types.size + filters.health.size + filters.repos.size
  return (
    <Popover>
      <PopoverTrigger
        render={phone
          ? <Button variant="ghost" size="icon" className={cn(ICON_BTN, 'relative')} data-testid="map-filters" aria-label={count ? `Filters (${count} active)` : 'Filters'} />
          : <Button variant={count ? 'secondary' : 'outline'} size="sm" className="h-9 gap-1.5" data-testid="map-filters" aria-label={count ? `Filters (${count} active)` : 'Filters'} />}
      >
        <ListFilterIcon />
        {phone ? (count > 0 && <span className="absolute right-1 top-1 grid min-w-4 place-items-center rounded-full bg-primary px-1 text-[10px] font-medium tabular-nums text-primary-foreground">{count}</span>) : <>Filters{count > 0 && <span className="tabular-nums">{count}</span>}</>}
      </PopoverTrigger>
      <PopoverContent align="start" className="max-h-[min(70dvh,var(--available-height,70dvh))] w-80 max-w-[calc(100vw-1.5rem)] gap-3 overflow-y-auto p-3" aria-label="Filters">
        {phone && <WholeSwitch whole={whole} onWhole={onWhole} className="border-b pb-2" />}
        <section>
          <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Type</h3>
          {types.map((c: Cluster) => (
            <Check key={c} label={CLUSTER_LABEL[c]} checked={filters.types.has(c)} onChange={() => onChange({ ...filters, types: flip(filters.types, c) })}
              lead={<span className="size-2.5 rounded-full" style={{ background: clusterColor(c) }} />} />
          ))}
        </section>
        <section>
          <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Health <span className="font-normal normal-case">· any of</span></h3>
          {HEALTH.map((h) => (
            <Check key={h.key} label={h.long} checked={filters.health.has(h.key)} onChange={() => onChange({ ...filters, health: flip<HealthKey>(filters.health, h.key) })} />
          ))}
        </section>
        <section>
          <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Repo</h3>
          {repos.length > 1
            ? repos.map((r) => <Check key={r} label={r} checked={filters.repos.has(r)} onChange={() => onChange({ ...filters, repos: flip(filters.repos, r) })} />)
            : <p className="text-xs text-muted-foreground">Turn on Whole brain to filter by repo.</p>}
        </section>
        <div className="flex items-center justify-between gap-2 border-t pt-2">
          <span className="text-xs text-muted-foreground" data-testid="map-showing">Showing {shown} of {total} notes</span>
          <Button variant="ghost" size="sm" disabled={!filtersOn(filters)} onClick={() => onChange({ types: new Set(), health: new Set(), repos: new Set() })}>Clear all</Button>
        </div>
      </PopoverContent>
    </Popover>
  )
}

function Chip({ label, onRemove }: { label: string; onRemove: () => void }) {
  return (
    <span className="inline-flex h-7 items-center gap-1 rounded-full border bg-secondary pl-2.5 pr-1 text-xs" data-testid="map-filter-chip">
      {label}
      <button type="button" aria-label={`Remove filter ${label}`} onClick={onRemove} className="grid size-5 place-items-center rounded-full hover:bg-muted max-md:size-6"><XIcon className="size-3" /></button>
    </span>
  )
}

export interface MapToolbarProps {
  notes: BrainMapNote[]
  search: string
  onSearch: (q: string) => void
  matches: BrainMapNote[]
  onFly: (id: string) => void
  filters: Filters
  onFilters: (f: Filters) => void
  edges: ReadonlySet<EdgeKind>
  onEdge: (k: EdgeKind) => void
  /** the Whole brain toggle: every repo as a cluster */
  whole: boolean
  onWhole: (on: boolean) => void
  shown: number
  total: number
  view: KnowledgeView
  onView: (v: KnowledgeView) => void
  /** the repo's name under the phone bar's title */
  repo: string
}

export function MapToolbar(p: MapToolbarProps) {
  const phone = useIsMobile()
  const [open, setOpen] = useState(false)
  const [idx, setIdx] = useState(0)
  const [searchOpen, setSearchOpen] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  useEffect(() => { if (phone && searchOpen) input.current?.focus() }, [phone, searchOpen]) // the search bar opens from a tap on the icon
  const listId = useId()
  const q = p.search.trim()
  const results = p.matches.slice(0, MAX_RESULTS)
  const on = filtersOn(p.filters)
  const clear = () => p.onFilters({ types: new Set(), health: new Set(), repos: new Set() })
  const fly = (id: string) => { p.onFly(id); setOpen(false) }

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null
      if (e.key !== '/' || e.metaKey || e.ctrlKey || e.altKey || t?.closest('input, textarea, select, [contenteditable]')) return
      e.preventDefault()
      if (input.current) input.current.focus()
      else setSearchOpen(true)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown' && results.length) { e.preventDefault(); setOpen(true); setIdx((i) => (i + 1) % results.length) }
    else if (e.key === 'ArrowUp' && results.length) { e.preventDefault(); setIdx((i) => (i - 1 + results.length) % results.length) }
    else if (e.key === 'Enter' && results[idx]) { e.preventDefault(); fly(results[idx].id) }
    else if (e.key === 'Escape') { if (open) { e.stopPropagation(); setOpen(false) } else if (p.search) p.onSearch('') }
  }

  const searchBox = (
        <div className="relative min-w-0 flex-1 md:min-w-40 md:max-w-sm">
          <SearchIcon className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <input
            ref={input}
            type="search"
            role="combobox"
            aria-label="Search notes"
            aria-expanded={open && !!q}
            aria-controls={listId}
            aria-autocomplete="list"
            autoComplete="off"
            placeholder="Search notes…"
            data-testid="map-search"
            value={p.search}
            onChange={(e) => { p.onSearch(e.target.value); setOpen(true); setIdx(0) }}
            onFocus={() => setOpen(true)}
            onBlur={(e) => { if (!e.relatedTarget?.closest('[data-search-panel]')) setOpen(false) }}
            onKeyDown={onKeyDown}
            className="h-9 w-full rounded-lg max-md:h-11 border bg-background pl-8 pr-3 text-base outline-none placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 md:text-sm"
          />
          {open && q && (
            <div id={listId} data-search-panel role="listbox" aria-label="Search results" className="absolute inset-x-0 top-full z-30 mt-1 overflow-hidden rounded-lg bg-popover text-sm shadow-md ring-1 ring-foreground/10">
              {results.length === 0 ? (
                <div className="grid gap-1 px-3 py-3" data-testid="map-search-empty">
                  <strong>No notes match “{p.search.trim()}”</strong>
                  <span className="text-xs text-muted-foreground">{on ? 'Filters are on: they may hide the note.' : 'Try another word.'}</span>
                  {on && <Button variant="outline" size="sm" className="mt-1 w-fit" onMouseDown={(e) => e.preventDefault()} onClick={clear}>Clear filters</Button>}
                </div>
              ) : (
                <>
                  <div className="border-b px-3 py-1.5 text-xs text-muted-foreground" data-testid="map-search-count">
                    {p.matches.length} match{p.matches.length > 1 ? 'es' : ''} · ↑↓ to move, Enter to fly
                  </div>
                  {results.map((n, i) => {
                    const [a, m, z] = splitMatch(n.title, q)
                    return (
                      <div
                        key={n.id}
                        role="option"
                        aria-selected={i === idx}
                        data-testid="map-search-item"
                        onMouseDown={(e) => e.preventDefault()}
                        onClick={() => fly(n.id)}
                        onMouseEnter={() => setIdx(i)}
                        className={cn('flex min-h-10 cursor-pointer items-center gap-2 px-3 py-1.5', i === idx && 'bg-muted')}
                      >
                        <span className="size-2.5 shrink-0 rounded-full" style={{ background: clusterColor(clusterOf(n)) }} />
                        <span className="min-w-0 flex-1 truncate">{a}{m && <mark className="rounded-sm bg-primary/20 text-inherit">{m}</mark>}{z}</span>
                        <span className="shrink-0 text-xs text-muted-foreground">{CLUSTER_LABEL[clusterOf(n)]}</span>
                      </div>
                    )
                  })}
                  {p.matches.length > MAX_RESULTS && <div className="border-t px-3 py-1.5 text-xs text-muted-foreground">+{p.matches.length - MAX_RESULTS} more highlighted on the map</div>}
                </>
              )}
            </div>
          )}
        </div>
  )
  const filtersPopover = <FiltersPopover notes={p.notes} filters={p.filters} onChange={p.onFilters} shown={p.shown} total={p.total} phone={phone} whole={p.whole} onWhole={p.onWhole} />
  if (phone) {
    return (
      <div className="relative shrink-0" data-testid="map-toolbar">
        <PhoneBar view={p.view} onView={p.onView} repo={p.repo}>
          <Button variant="ghost" size="icon" className={ICON_BTN} aria-label="Search notes" data-testid="map-search-open" onClick={() => setSearchOpen(true)}><SearchIcon /></Button>
          {filtersPopover}
          <EdgesPopover edges={p.edges} onToggle={p.onEdge} />
        </PhoneBar>
        {searchOpen && (
          <div className="absolute inset-x-0 top-0 z-30 flex h-14 items-center gap-1 border-b bg-background px-2" data-testid="map-search-bar">
            {searchBox}
            <Button variant="ghost" size="icon" className={ICON_BTN} aria-label="Close search" onClick={() => { setSearchOpen(false); setOpen(false) }}><XIcon /></Button>
          </div>
        )}
      </div>
    )
  }
  return (
    <div className="flex h-12 shrink-0 items-center gap-3 border-b bg-background px-4" data-testid="map-toolbar">
      <ViewSwitch view={p.view} onView={p.onView} />
      {searchBox}
      {filtersPopover}
      <EdgeChips edges={p.edges} onToggle={p.onEdge} />
      <EdgesPopover edges={p.edges} onToggle={p.onEdge} />
      <WholeSwitch whole={p.whole} onWhole={p.onWhole} className="ml-auto shrink-0 px-1" />
    </div>
  )
}

/** The filters that are on, as chips, with how many notes they leave: floats over the map. */
export function FilterChips({ filters, onFilters, shown, total }: { filters: Filters; onFilters: (f: Filters) => void; shown: number; total: number }) {
  const chips: { key: string; label: string; remove: () => void }[] = [
    ...[...filters.types].map((t) => ({ key: `t:${t}`, label: CLUSTER_LABEL[t as Cluster] ?? t, remove: () => onFilters({ ...filters, types: flip(filters.types, t) }) })),
    ...[...filters.health].map((h) => ({ key: `h:${h}`, label: HEALTH.find((x) => x.key === h)?.label ?? h, remove: () => onFilters({ ...filters, health: flip(filters.health, h) }) })),
    ...[...filters.repos].map((r) => ({ key: `r:${r}`, label: r, remove: () => onFilters({ ...filters, repos: flip(filters.repos, r) }) })),
  ]
  if (chips.length === 0 && !filtersOn(filters)) return null
  return (
    <div className="flex flex-wrap items-center gap-1.5 rounded-xl border bg-card/95 p-1.5 shadow-sm backdrop-blur" data-testid="map-filter-chips">
      {chips.map((c) => <Chip key={c.key} label={c.label} onRemove={c.remove} />)}
      <span className="px-1 text-xs text-muted-foreground" data-testid="map-showing-inline">Showing {shown} of {total} notes</span>
    </div>
  )
}
