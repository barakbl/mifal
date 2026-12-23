import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Panel, ReactFlow, ReactFlowProvider, getNodesBounds, getViewportForBounds, useNodesState, useReactFlow, useViewportStore, type Node } from '@xyflow/react'
import { useSearchParams } from 'react-router'
import { useIsMobile } from '@/hooks/use-mobile'
import { ArrowLeftIcon, GlobeIcon, ListIcon, MaximizeIcon, MinusIcon, PlusIcon, RotateCcwIcon } from 'lucide-react'
import { cn } from '@/lib/utils'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Skeleton } from '@/components/ui/skeleton'
import { LoadError } from '@/features/settings/layout'
import { useRepoId } from '@/lib/repo'
import type { BrainMap as BrainMapData, HealthKey } from '@/lib/api/types'
import { useBrainMap, useSaveMapPositions } from '../hooks'
import { MapDecor, type NoteDecor } from './decor'
import { derivedEdges, type EdgeKind } from './edges'
import { neighbourhood, type Focus, type Hops } from './focus'
import { FocusBar } from './FocusBar'
import { NoteSheet } from './NoteSheet'
import { buildGraph, buildOverviewGraph, type MapNode } from './graph'
import { BubbleNode, OpenCircle } from './Bubble'
import { circleKey, type Circle } from './overview'
import { HealthStrip } from './HealthStrip'
import { NO_FILTERS, filtersOn, healthMap, passes, type Filters } from './health'
import { FilterChips, MapToolbar, PlainBar, type KnowledgeView } from './MapToolbar'
import { searchNotes } from './search'
import { ArrowDefs, LinkEdge } from './LinkEdge'
import { ClusterNode, NoteNode, OpenNote, SelectedNote } from './NoteNode'
import { NotePanel } from './NotePanel'
import { frameOf } from './layout'
import { CLUSTERS, CLUSTER_LABEL, ZOOM_LEVEL, clusterColor, clusterOf, levelLabel, repoOf, type MapLevel } from './style'
import './map.css'

const NODE_TYPES = { note: NoteNode, cluster: ClusterNode, bubble: BubbleNode }
const EDGE_TYPES = { link: LinkEdge }
const FIT = { padding: '10%', maxZoom: 1, minZoom: 0.02 } as const
/** Opening a cluster: its boxes at a zoom the titles can be read at (a big cluster runs off the screen: pan). */
/** The circles: room under them for the health lines, and on a phone for the crumb above and the zoom bar below. */
const overviewFit = () => ({
  padding: window.matchMedia('(max-width: 767px)').matches ? { top: '56px', right: '12px', bottom: '128px', left: '12px' } as const : { top: '8%', right: '6%', bottom: '14%', left: '6%' } as const,
  maxZoom: 1, minZoom: 0.02,
})
const OPEN_FIT = { padding: 0.12, maxZoom: 1, minZoom: 0.65, duration: 300 } as const

type FitRequest = Parameters<ReturnType<typeof useReactFlow>['fitView']>[0]
/** What the canvas does on the next change of level: where the camera goes once the new boxes are there. */
type PendingFit = { current: FitRequest | null }

function Controls({ level, onIn, onOut, onFit, onReset, canReset }: { level: MapLevel; onIn: () => void; onOut: () => void; onFit: () => void; onReset: () => void; canReset: boolean }) {
  const label = useViewportStore((s) => levelLabel(level, s.transform[2]))
  const btn = 'size-9 shrink-0 max-md:size-11'
  return (
    <Panel position="bottom-right" className="flex items-center gap-0.5 rounded-xl border bg-card p-1 shadow-sm" data-testid="map-controls">
      <Button variant="ghost" size="icon" className={btn} aria-label="Zoom out" title="Zoom out" onClick={onOut}><MinusIcon /></Button>
      <span data-testid="map-zoom-label" className="min-w-14 px-1 text-center text-xs tabular-nums text-muted-foreground">{label}</span>
      <Button variant="ghost" size="icon" className={btn} aria-label="Zoom in" title="Zoom in" onClick={onIn}><PlusIcon /></Button>
      <Button variant="ghost" size="icon" className={btn} aria-label="Fit to screen" title="Fit to screen" data-testid="map-fit" onClick={onFit}><MaximizeIcon /></Button>
      <Button variant="ghost" size="icon" className={btn} aria-label="Reset layout" title="Reset layout" data-testid="map-reset" disabled={!canReset} onClick={onReset}><RotateCcwIcon /></Button>
    </Panel>
  )
}

interface CanvasProps {
  map: BrainMapData; kinds: ReadonlySet<EdgeKind>; focus: Focus | null; onNote: (id: string) => void
  level: MapLevel; onLevel: (l: MapLevel) => void; drill: string | null; onDrill: (repo: string | null) => void
  pending: PendingFit; onHub: (id: string) => void
  /** floats under the crumb at the top left */
  overlay?: ReactNode
}

function Canvas({ map, kinds, focus, onNote, level, onLevel, drill, onDrill, pending, onHub, overlay }: CanvasProps) {
  const whole = map.scope === 'whole'
  const derived = useMemo(() => derivedEdges(map, kinds), [map, kinds])
  const graph = useMemo(() => buildGraph(map, derived, focus), [map, derived, focus])
  const overview = useMemo(() => buildOverviewGraph(map, drill), [map, drill])
  const view = level === 'clusters' ? overview : graph
  const [nodes, setNodes, onNodesChange] = useNodesState<MapNode>(view.nodes)
  const rf = useReactFlow()
  const save = useSaveMapPositions()
  const width = useViewportStore((s) => s.width)
  const height = useViewportStore((s) => s.height)
  // edge toggles only change the edges: the boxes (and where they were dragged to) stay
  const latest = useRef(view.nodes)
  latest.current = view.nodes
  useEffect(() => { setNodes(latest.current) }, [map, level, drill, setNodes])
  // the camera goes where the change of level asked for once the new boxes are in the canvas
  useEffect(() => {
    const p = pending.current
    if (!p) return
    pending.current = null
    void rf.fitView(p)
  }, [nodes, pending, rf])

  // the zoom that fits the circles: zooming in past `TO_NOTES` times it opens the boxes
  const fitZoom = useMemo(() => {
    if (!width || !height || overview.nodes.length === 0) return 1
    const fit = overviewFit()
    return getViewportForBounds(getNodesBounds(overview.nodes), width, height, fit.minZoom, fit.maxZoom, fit.padding).zoom
  }, [overview, width, height])

  // the zoom that fits every box: zooming out past `TO_CLUSTERS` times it goes back to the circles
  const notesFit = useMemo(() => {
    if (!width || !height || graph.nodes.length === 0) return 1
    return getViewportForBounds(getNodesBounds(graph.nodes), width, height, FIT.minZoom, FIT.maxZoom, FIT.padding).zoom
  }, [graph, width, height])

  const idsOf = useCallback((c: Circle) => {
    const inRepo = (n: BrainMapData['notes'][number]) => drill === null || repoOf(n) === drill
    const whole = map.scope === 'whole' && drill === null
    return map.notes.filter((n) => inRepo(n) && !n.is_hub && circleKey(n, whole) === c.key).map((n) => ({ id: n.id }))
  }, [map, drill])
  const openCircle = useCallback((c: Circle) => {
    if (c.kind === 'repo' && !c.middle) { pending.current = { ...overviewFit(), duration: 0 }; onDrill(c.repo ?? null); return }
    if (c.kind === 'hub') { const hub = map.notes.find((n) => n.is_hub && (drill === null || repoOf(n) === drill)); if (hub) onHub(hub.id); return }
    const ids = idsOf(c)
    if (ids.length === 0) return
    const frame = !whole && c.kind === 'cluster' ? [{ id: `cluster:${c.cluster}` }] : []
    pending.current = { ...OPEN_FIT, nodes: [...frame, ...ids] }
    onLevel('notes')
  }, [map, drill, whole, idsOf, onDrill, onHub, onLevel, pending])
  const toClusters = useCallback(() => {
    pending.current = { ...overviewFit(), duration: 0 }
    if (level === 'clusters') void rf.fitView(pending.current)
    else onLevel('clusters')
  }, [level, onLevel, pending, rf])
  /** the circle nearest to the middle of what is on screen */
  const nearest = useCallback(() => {
    const vp = rf.getViewport()
    const cx = (width / 2 - vp.x) / vp.zoom
    const cy = (height / 2 - vp.y) / vp.zoom
    let best: Circle | null = null
    let bestD = Infinity
    for (const n of overview.nodes) {
      if (n.type !== 'bubble') continue
      const c = n.data.circle
      const d = Math.hypot(c.x - cx, c.y - cy)
      if (!c.middle && c.kind !== 'hub' && d < bestD) { best = c; bestD = d }
    }
    return best
  }, [overview, rf, width, height])
  const zoomInto = useCallback(() => { const c = nearest(); if (c) openCircle(c) }, [nearest, openCircle])

  const onMoveEnd = useCallback((event: unknown, vp: { zoom: number }) => {
    if (!event) return // a fit or a button: those decide the level themselves
    if (level === 'clusters' && vp.zoom >= fitZoom * ZOOM_LEVEL.TO_NOTES) zoomInto()
    else if (level === 'notes' && vp.zoom < notesFit * ZOOM_LEVEL.TO_CLUSTERS) toClusters()
  }, [level, fitZoom, notesFit, zoomInto, toClusters])

  // the frame of the dragged box's type follows it while it moves
  const onDrag = useCallback((_e: unknown, node: Node, dragged: Node[]) => {
    if (whole) return
    const moved = new Map<string, { x: number; y: number }>(dragged.map((d) => [d.id, d.position]))
    moved.set(node.id, node.position)
    setNodes((cur) => {
      const clusters = new Set<string>()
      for (const n of cur) if (n.type === 'note' && moved.has(n.id)) { const c = clusterOf(n.data.note); if (c !== 'hub') clusters.add(c) }
      if (clusters.size === 0) return cur
      return cur.map((f) => {
        if (f.type !== 'cluster' || !f.id.startsWith('cluster:')) return f
        const c = f.id.slice('cluster:'.length)
        if (!clusters.has(c)) return f
        const rects = cur
          .filter((n) => n.type === 'note' && clusterOf(n.data.note) === c)
          .map((n) => ({ ...(moved.get(n.id) ?? n.position), w: n.width ?? 0, h: n.height ?? 0 }))
        const r = frameOf(rects)
        return { ...f, position: { x: r.x, y: r.y }, width: r.w, height: r.h }
      })
    })
  }, [whole, setNodes])

  const onDragStop = useCallback((_e: unknown, _n: Node, dragged: Node[]) => {
    const positions: Record<string, { x: number; y: number }> = {}
    for (const n of dragged) if (n.type === 'note') positions[n.id] = { x: Math.round(n.position.x), y: Math.round(n.position.y) }
    if (Object.keys(positions).length) save.mutate(positions)
  }, [save])

  const saved = Object.keys(map.positions)
  const reset = () => {
    save.mutate(Object.fromEntries(saved.map((id) => [id, null])), { onSuccess: () => { void rf.fitView({ ...FIT, duration: 200 }) } })
  }
  const onIn = () => { if (level === 'clusters') zoomInto(); else void rf.zoomIn({ duration: 120 }) }
  // out from the view that fits every box (or past `TO_CLUSTERS` of it) is the circles
  const onOut = () => { if (level === 'notes' && (rf.getZoom() <= notesFit * 1.05 || rf.getZoom() / 1.2 < notesFit * ZOOM_LEVEL.TO_CLUSTERS)) toClusters(); else void rf.zoomOut({ duration: 120 }) }
  // fit: all the boxes when the boxes are open, else the circles
  const onFit = () => { if (level === 'notes') void rf.fitView({ ...FIT, duration: 200 }); else toClusters() }
  return (
    <OpenCircle.Provider value={openCircle}>
      <ReactFlow
        nodes={nodes}
        edges={view.edges}
        onNodesChange={onNodesChange}
        nodeTypes={NODE_TYPES}
        edgeTypes={EDGE_TYPES}
        onNodeDrag={onDrag}
        onNodeDragStop={onDragStop}
        onNodeClick={(_e, n) => { if (n.type === 'note') onNote(n.id) }}
        onMoveEnd={onMoveEnd}
        nodesDraggable={level === 'notes' && !whole}
        zoomOnPinch
        panOnDrag
        preventScrolling
        onInit={() => { void rf.fitView({ ...overviewFit(), duration: 0 }) }}
        minZoom={0.02}
        maxZoom={2}
        onlyRenderVisibleElements
        nodesConnectable={false}
        nodesFocusable
        elementsSelectable={false}
        deleteKeyCode={null}
        proOptions={{ hideAttribution: true }}
        aria-label="Brain map"
      >
        <Crumb map={map} level={level} drill={drill} onDrill={onDrill} onClusters={toClusters} overlay={overlay} />
        <LegendButton map={map} whole={whole} />
        {level === 'clusters' && (
          <Panel position="bottom-center" className="pointer-events-none rounded-full bg-background/80 px-3 py-1 text-center text-xs text-muted-foreground max-md:hidden" data-testid="map-hint">
            {whole && drill === null ? 'Tap a repo to open its clusters' : 'Tap a cluster to zoom into its notes · scroll to zoom'}
          </Panel>
        )}
        <Controls level={level} onIn={onIn} onOut={onOut} onFit={onFit} onReset={reset} canReset={saved.length > 0 && level === 'notes'} />
      </ReactFlow>
    </OpenCircle.Provider>
  )
}

/** Where the view is: the repo (or the whole brain) and the way back up. */
function Crumb({ map, level, drill, onDrill, onClusters, overlay }: { map: BrainMapData; level: MapLevel; drill: string | null; onDrill: (repo: string | null) => void; onClusters: () => void; overlay?: ReactNode }) {
  const whole = map.scope === 'whole'
  const chip = 'inline-flex h-9 items-center gap-1.5 rounded-lg border bg-card px-3 text-sm font-semibold shadow-sm max-md:h-11'
  return (
    <Panel position="top-left" className="flex max-w-[calc(100%-1.5rem)] flex-col items-start gap-1.5" data-testid="map-crumb">
      <div className="flex flex-wrap items-center gap-1.5">
      {level === 'notes' && (
        <button type="button" className={cn(chip, 'font-medium')} data-testid="map-back-clusters" onClick={onClusters}><ArrowLeftIcon className="size-4" />Clusters</button>
      )}
      {level === 'clusters' && whole && drill !== null && (
        <button type="button" className={cn(chip, 'font-medium')} data-testid="map-back-whole" onClick={() => { onDrill(null) }}><ArrowLeftIcon className="size-4" />Whole brain</button>
      )}
      <span className={chip} data-testid="map-scope">
        {whole && drill === null ? <GlobeIcon className="size-4" /> : null}
        {whole ? (drill ?? 'Whole brain') : map.repo}
      </span>
      </div>
      {overlay}
    </Panel>
  )
}

/** The map once it has notes: search, filters and edge toggles over the canvas. */
function MapLoaded({ map, whole, onWhole, selected, onSelect, view, onView }: { map: BrainMapData; whole: boolean; onWhole: (on: boolean) => void; selected: string | null; onSelect: (id: string | null) => void; view: KnowledgeView; onView: (v: KnowledgeView) => void }) {
  const rf = useReactFlow()
  const phone = useIsMobile()
  const [focus, setFocus] = useState<Focus | null>(null)
  const [search, setSearch] = useState('')
  const [filters, setFilters] = useState<Filters>(NO_FILTERS)
  const [kinds, setKinds] = useState<ReadonlySet<EdgeKind>>(() => new Set<EdgeKind>(['link']))
  const [active, setActive] = useState<string | null>(null)
  // the opening view is one circle per cluster; the boxes of the notes are one zoom (or one tap) in
  const [level, setLevel] = useState<MapLevel>('clusters')
  const [drill, setDrill] = useState<string | null>(null)
  const pending = useRef<FitRequest | null>(null)
  const levelRef = useRef(level)
  levelRef.current = level
  /** The camera goes to the boxes `req` names, opening the note level first when it is not open. */
  const fitNotes = useCallback((req: NonNullable<FitRequest>) => {
    if (levelRef.current === 'notes') { void rf.fitView(req); return }
    pending.current = req
    setLevel('notes')
  }, [rf])
  const health = useMemo(() => healthMap(map), [map])
  const visible = useCallback(
    (n: (typeof map.notes)[number]) => passes(n, health.get(n.id), n.is_hub ? { ...filters, types: NO_FILTERS.types, repos: NO_FILTERS.repos } : filters),
    [filters, health, map],
  )
  const matches = useMemo(() => searchNotes(map.notes.filter((n) => !n.is_hub), search, visible), [map, search, visible])
  const reach = useMemo(() => (focus ? neighbourhood(map, focus.id, focus.hops) : null), [map, focus])
  const decor = useMemo(() => {
    const hits = new Set(matches.map((n) => n.id))
    const searching = search.trim() !== '' && hits.size > 0
    const out = new Map<string, NoteDecor>()
    for (const n of map.notes) {
      const hit = hits.has(n.id)
      out.set(n.id, { hit, active: n.id === active, dim: !visible(n) || (searching && !hit && n.id !== active) || (reach !== null && !reach.ids.has(n.id)), health: health.get(n.id)!, focus: reach?.ids.has(n.id) ? (n.id === focus?.id ? 'self' : 'near') : undefined })
    }
    return out
  }, [map, matches, search, visible, health, active, reach, focus])
  const body = map.notes.filter((n) => !n.is_hub)
  const shown = body.filter(visible).length
  const fly = (id: string) => {
    setActive(id)
    fitNotes({ nodes: [{ id }], maxZoom: 1.2, duration: 300 })
  }
  const focused = focus ? map.notes.find((n) => n.id === focus.id) ?? null : null
  const exitFocus = useCallback(() => { setFocus(null); void rf.fitView({ ...FIT, duration: 250 }) }, [rf])
  const focusOn = useCallback((id: string, hops?: Hops) => {
    setFocus((cur) => ({ id, hops: hops ?? cur?.hops ?? 1 }))
  }, [])
  const onNote = (id: string) => { if (focus?.id === id && !phone) exitFocus(); else focusOn(id) }
  // the camera follows focus: the focused note and what is in its reach
  useEffect(() => {
    if (!reach || reach.ids.size === 0) return
    fitNotes({ nodes: [...reach.ids].map((id) => ({ id })), padding: 0.25, maxZoom: 1.1, duration: 300 })
  }, [reach, fitNotes])
  useEffect(() => {
    if (!focus) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape' && !e.defaultPrevented) exitFocus() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [focus, exitFocus])
  const byId = useMemo(() => new Map(map.notes.map((n) => [n.id, n])), [map])
  const sheetLinks = useMemo(() => {
    const out: typeof map.notes = []
    const inc: typeof map.notes = []
    if (focus) for (const l of map.links) {
      if (l.broken || l.src === l.dst) continue
      if (l.src === focus.id && byId.has(l.dst)) out.push(byId.get(l.dst)!)
      else if (l.dst === focus.id && byId.has(l.src)) inc.push(byId.get(l.src)!)
    }
    return { out: [...new Map(out.map((n) => [n.id, n])).values()], inc: [...new Map(inc.map((n) => [n.id, n])).values()] }
  }, [map, focus, byId])
  const toggle = (k: EdgeKind) => setKinds((cur) => { const n = new Set(cur); if (n.has(k)) n.delete(k); else n.add(k); n.add('link'); return n })
  const hidden = filtersOn(filters) && shown === 0
  const strip = (floating: boolean) => (
    <HealthStrip
      repo={whole ? 'Whole brain' : map.repo} notes={map.notes} filters={filters.health} floating={floating}
      onToggle={(k: HealthKey) => setFilters({ ...filters, health: flipSet(filters.health, k) })}
      onClear={() => setFilters({ ...filters, health: new Set() })}
    />
  )
  return (
    <>
      <MapToolbar
        notes={body} search={search} onSearch={(q) => { setSearch(q); setActive(null) }} matches={matches} onFly={fly}
        filters={filters} onFilters={setFilters} whole={whole} onWhole={onWhole} edges={kinds} onEdge={toggle} shown={shown} total={body.length}
        view={view} onView={onView} repo={whole ? 'Whole brain' : map.repo}
      />
      {phone && strip(false)}
      <div className="relative min-h-0 flex-1 overflow-hidden bg-background">
        <ArrowDefs />
        <SelectedNote.Provider value={selected}>
          <OpenNote.Provider value={onSelect}>
            <MapDecor.Provider value={decor}>
              <Canvas map={map} kinds={kinds} focus={focus} onNote={onNote} level={level} onLevel={setLevel} drill={drill} onDrill={setDrill} pending={pending} onHub={onSelect} overlay={phone ? null : strip(true)} />
            </MapDecor.Provider>
          </OpenNote.Provider>
        </SelectedNote.Provider>
        <div className="pointer-events-none absolute bottom-16 left-3 z-10 max-w-[min(32rem,calc(100%-1.5rem))] md:bottom-auto md:left-auto md:right-3 md:top-3 md:max-w-[min(36rem,40%)]">
          <div className="pointer-events-auto w-fit md:ml-auto"><FilterChips filters={filters} onFilters={setFilters} shown={shown} total={body.length} /></div>
        </div>
        {focused && !phone && reach && (
          <FocusBar note={focused} whole={whole} shown={reach.ids.size} hops={focus!.hops} onHops={(h) => focusOn(focused.id, h)} onExit={exitFocus} onOpen={() => onSelect(focused.id)} />
        )}
        {hidden && (
          <div className="pointer-events-none absolute inset-0 grid place-items-center p-4">
            <div role="status" data-testid="map-no-match" className="pointer-events-auto max-w-sm rounded-2xl border bg-card px-6 py-6 text-center shadow-md">
              <h2 className="text-base font-semibold">No notes match these filters</h2>
              <p className="mt-1 text-sm text-muted-foreground">Filters are on: they hide every note.</p>
              <Button variant="outline" size="sm" className="mt-3" onClick={() => setFilters(NO_FILTERS)}>Clear filters</Button>
            </div>
          </div>
        )}
      </div>
      {phone && (
        <NoteSheet
          note={focused} whole={whole} outgoing={sheetLinks.out} incoming={sheetLinks.inc} hops={focus?.hops ?? 1}
          onHops={(h) => focus && focusOn(focus.id, h)} onFocus={(id) => focusOn(id)} onExit={exitFocus} onOpen={() => focus && onSelect(focus.id)}
        />
      )}
    </>
  )
}

const flipSet = <T,>(set: ReadonlySet<T>, v: T): Set<T> => { const n = new Set(set); if (!n.delete(v)) n.add(v); return n }

/** The legend: what the colours are and how to read the boxes, behind a button at the bottom left of the map. */
function LegendButton({ map, whole }: { map: BrainMapData; whole: boolean }) {
  const counts = new Map<string, number>()
  for (const n of map.notes) counts.set(clusterOf(n), (counts.get(clusterOf(n)) ?? 0) + 1)
  return (
    <Panel position="bottom-left">
      <Popover>
        <PopoverTrigger render={<Button variant="outline" size="sm" className="h-9 gap-1.5 bg-card shadow-sm max-md:h-11" data-testid="map-legend-button" />}>
          <ListIcon /> Legend
        </PopoverTrigger>
        <PopoverContent side="top" align="start" className="w-72 max-w-[calc(100vw-1.5rem)] gap-2 p-3" aria-label="Legend">
          <ul className="grid gap-1.5 text-xs text-muted-foreground" data-testid="map-legend" aria-label="Note types">
            {CLUSTERS.filter((c) => counts.has(c)).map((c) => (
              <li key={c} className="inline-flex items-center gap-1.5">
                <span className="size-2.5 rounded-full" style={{ background: clusterColor(c) }} />
                {CLUSTER_LABEL[c]} <span className="tabular-nums">{counts.get(c)}</span>
              </li>
            ))}
          </ul>
          <p className="border-t pt-2 text-xs text-muted-foreground/80">
            {whole ? `${new Set(map.notes.map(repoOf)).size} clusters · bigger box = used more · tap a box to focus` : 'Bigger box = used more · drag a box to move it · click a box to focus'}
          </p>
        </PopoverContent>
      </Popover>
    </Panel>
  )
}

function MapSkeleton({ repo }: { repo: string }) {
  const spots = ['left-[8%] top-[12%] w-40', 'left-[38%] top-[8%] w-52', 'left-[62%] top-[22%] w-44', 'left-[16%] top-[52%] w-48', 'left-[44%] top-[44%] w-56', 'left-[70%] top-[60%] w-40']
  return (
    <div role="status" aria-live="polite" aria-busy="true" data-testid="map-loading" className="relative h-full overflow-hidden">
      {spots.map((s) => <Skeleton key={s} className={`absolute h-14 rounded-lg ${s}`} />)}
      <div className="absolute inset-x-0 bottom-6 mx-auto flex w-fit items-center gap-2 rounded-full border bg-card px-4 py-2 text-sm text-muted-foreground shadow-sm">
        <span className="size-3.5 animate-spin rounded-full border-2 border-muted-foreground/30 border-t-foreground" aria-hidden />
        Loading the brain map for {repo}…
      </div>
    </div>
  )
}

/** The Map tab of the Knowledge page: one repo's notes as boxes on a zoomable canvas (read-only; boxes can be moved). */
export function BrainMapView({ view, onView }: { view: KnowledgeView; onView: (v: KnowledgeView) => void }) {
  const repo = useRepoId()
  const [params, setParams] = useSearchParams()
  const scope = params.get('scope') === 'whole' ? 'whole' : 'repo'
  const setWhole = (on: boolean) => setParams((p) => {
    const next = new URLSearchParams(p)
    if (on) next.set('scope', 'whole')
    else next.delete('scope')
    return next
  }, { replace: true })
  const q = useBrainMap(true, scope)
  const map = q.data
  const empty = map !== undefined && !map.notes.some((n) => !n.is_hub)
  const selected = params.get('note')
  const select = useCallback((id: string | null) => {
    setParams((p) => {
      const next = new URLSearchParams(p)
      if (id) next.set('note', id)
      else next.delete('note')
      return next
    })
  }, [setParams])
  const close = useCallback(() => {
    const id = selected
    select(null)
    // the box that opened the panel gets the focus back
    if (id) requestAnimationFrame(() => document.querySelector<HTMLElement>(`[data-testid="map-note"][data-id="${CSS.escape(id)}"]`)?.focus())
  }, [selected, select])
  return (
    <section className="brain-map flex h-full min-h-0 min-w-0 flex-col" data-testid="knowledge-map">
      {map && !empty && !q.isError ? (
        <ReactFlowProvider>
          <MapLoaded key={`${map.repo}:${scope}`} map={map} whole={scope === 'whole'} onWhole={setWhole} selected={selected} onSelect={select} view={view} onView={onView} />
        </ReactFlowProvider>
      ) : (
        <>
        <PlainBar view={view} onView={onView} repo={map?.repo || repo} />
        <div className="relative min-h-0 flex-1 overflow-hidden bg-background">
          {q.isPending ? <MapSkeleton repo={repo} />
            : q.isError ? (
              <div className="grid h-full place-items-center p-4">
                <LoadError title="Could not load the brain map" error={q.error} onRetry={() => void q.refetch()} retrying={q.isFetching} testId="map-error" />
                {scope === 'whole' && (
                  <button type="button" data-testid="map-error-repo-only" className="mt-2 text-sm underline" onClick={() => setWhole(false)}>
                    Show this repo only
                  </button>
                )}
              </div>
            ) : (
              <div className="grid h-full place-items-center p-4">
                <div role="status" data-testid="map-empty" className="max-w-md rounded-2xl border bg-card px-6 py-10 text-center">
                  <h2 className="text-base font-semibold">No notes yet</h2>
                  <p className="mt-1 font-mono text-xs text-muted-foreground">{map?.repo || repo}</p>
                  <p className="mt-3 text-sm text-muted-foreground">
                    The librarian writes notes after runs on this repo finish, and they show up here once you approve the pending diff. The hub was created when the repo was added.
                  </p>
                </div>
              </div>
            )}
        </div>
        </>
      )}
      <NotePanel noteId={map && !empty ? selected : null} onSelect={select} onClose={close} />
    </section>
  )
}
