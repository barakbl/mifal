import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router'
import { Panel, ReactFlow, ReactFlowProvider, useNodesState, useReactFlow, type Node } from '@xyflow/react'
import { MaximizeIcon, MinusIcon, PlusIcon, RotateCcwIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { LoadError } from '@/features/settings/layout'
import { useRepoId } from '@/lib/repo'
import type { BrainMap as BrainMapData, HealthKey } from '@/lib/api/types'
import { useBrainMap, useSaveMapPositions } from '../hooks'
import { MapDecor, type NoteDecor } from './decor'
import { derivedEdges, type EdgeKind } from './edges'
import { buildGraph, type MapNode } from './graph'
import { HealthStrip } from './HealthStrip'
import { NO_FILTERS, filtersOn, healthMap, passes, type Filters } from './health'
import { MapToolbar } from './MapToolbar'
import { searchNotes } from './search'
import { ArrowDefs, LinkEdge } from './LinkEdge'
import { ClusterNode, NoteNode, OpenNote, SelectedNote } from './NoteNode'
import { NotePanel } from './NotePanel'
import { CLUSTERS, CLUSTER_LABEL, clusterColor, clusterOf } from './style'
import './map.css'

const NODE_TYPES = { note: NoteNode, cluster: ClusterNode }
const EDGE_TYPES = { link: LinkEdge }
const FIT = { padding: '10%', maxZoom: 1, minZoom: 0.02 } as const

function Controls({ onReset, canReset }: { onReset: () => void; canReset: boolean }) {
  const rf = useReactFlow()
  const btn = 'size-9 bg-card shadow-sm max-md:size-11'
  return (
    <Panel position="bottom-right" className="flex flex-col gap-1.5" data-testid="map-controls">
      <Button variant="outline" size="icon" className={btn} aria-label="Zoom in" title="Zoom in" onClick={() => void rf.zoomIn({ duration: 120 })}><PlusIcon /></Button>
      <Button variant="outline" size="icon" className={btn} aria-label="Zoom out" title="Zoom out" onClick={() => void rf.zoomOut({ duration: 120 })}><MinusIcon /></Button>
      <Button variant="outline" size="icon" className={btn} aria-label="Fit to screen" title="Fit to screen" data-testid="map-fit" onClick={() => void rf.fitView({ ...FIT, duration: 200 })}><MaximizeIcon /></Button>
      <Button variant="outline" size="icon" className={btn} aria-label="Reset layout" title="Reset layout" data-testid="map-reset" disabled={!canReset} onClick={onReset}><RotateCcwIcon /></Button>
    </Panel>
  )
}

function Canvas({ map, kinds, onOpen }: { map: BrainMapData; kinds: ReadonlySet<EdgeKind>; onOpen: (id: string) => void }) {
  const derived = useMemo(() => derivedEdges(map, kinds), [map, kinds])
  const graph = useMemo(() => buildGraph(map, derived), [map, derived])
  const [nodes, setNodes, onNodesChange] = useNodesState<MapNode>(graph.nodes)
  const rf = useReactFlow()
  const save = useSaveMapPositions()
  // edge toggles only change the edges: the boxes (and where they were dragged to) stay
  const latest = useRef(graph.nodes)
  latest.current = graph.nodes
  useEffect(() => { setNodes(latest.current) }, [map, setNodes])

  const onDragStop = useCallback((_e: unknown, _n: Node, dragged: Node[]) => {
    const positions: Record<string, { x: number; y: number }> = {}
    for (const n of dragged) if (n.type === 'note') positions[n.id] = { x: Math.round(n.position.x), y: Math.round(n.position.y) }
    if (Object.keys(positions).length) save.mutate(positions)
  }, [save])

  const saved = Object.keys(map.positions)
  const reset = () => {
    save.mutate(Object.fromEntries(saved.map((id) => [id, null])), { onSuccess: () => { void rf.fitView({ ...FIT, duration: 200 }) } })
  }
  return (
    <ReactFlow
      nodes={nodes}
      edges={graph.edges}
      onNodesChange={onNodesChange}
      nodeTypes={NODE_TYPES}
      edgeTypes={EDGE_TYPES}
      onNodeDragStop={onDragStop}
      onNodeClick={(_e, n) => { if (n.type === 'note') onOpen(n.id) }}
      fitView
      fitViewOptions={FIT}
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
      <Controls onReset={reset} canReset={saved.length > 0} />
    </ReactFlow>
  )
}

/** The map once it has notes: search, filters and edge toggles over the canvas. */
function MapLoaded({ map, selected, onSelect }: { map: BrainMapData; selected: string | null; onSelect: (id: string | null) => void }) {
  const rf = useReactFlow()
  const [search, setSearch] = useState('')
  const [filters, setFilters] = useState<Filters>(NO_FILTERS)
  const [kinds, setKinds] = useState<ReadonlySet<EdgeKind>>(() => new Set<EdgeKind>(['link']))
  const [active, setActive] = useState<string | null>(null)
  const health = useMemo(() => healthMap(map), [map])
  const visible = useCallback(
    (n: (typeof map.notes)[number]) => passes(n, health.get(n.id), n.is_hub ? { ...filters, types: NO_FILTERS.types, repos: NO_FILTERS.repos } : filters),
    [filters, health, map],
  )
  const matches = useMemo(() => searchNotes(map.notes.filter((n) => !n.is_hub), search, visible), [map, search, visible])
  const decor = useMemo(() => {
    const hits = new Set(matches.map((n) => n.id))
    const searching = search.trim() !== '' && hits.size > 0
    const out = new Map<string, NoteDecor>()
    for (const n of map.notes) {
      const hit = hits.has(n.id)
      out.set(n.id, { hit, active: n.id === active, dim: !visible(n) || (searching && !hit && n.id !== active), health: health.get(n.id)! })
    }
    return out
  }, [map, matches, search, visible, health, active])
  const body = map.notes.filter((n) => !n.is_hub)
  const shown = body.filter(visible).length
  const fly = (id: string) => {
    setActive(id)
    void rf.fitView({ nodes: [{ id }], maxZoom: 1.2, duration: 300 })
  }
  const toggle = (k: EdgeKind) => setKinds((cur) => { const n = new Set(cur); if (n.has(k)) n.delete(k); else n.add(k); n.add('link'); return n })
  const hidden = filtersOn(filters) && shown === 0
  return (
    <>
      <HealthStrip
        repo={map.repo} notes={map.notes} filters={filters.health}
        onToggle={(k: HealthKey) => setFilters({ ...filters, health: flipSet(filters.health, k) })}
        onClear={() => setFilters({ ...filters, health: new Set() })}
      />
      <Legend map={map} />
      <MapToolbar
        notes={body} search={search} onSearch={(q) => { setSearch(q); setActive(null) }} matches={matches} onFly={fly}
        filters={filters} onFilters={setFilters} edges={kinds} onEdge={toggle} shown={shown} total={body.length}
      />
      <div className="relative h-[calc(100dvh-25rem)] min-h-[20rem] md:h-[calc(100dvh-17rem)] md:min-h-[26rem] overflow-hidden rounded-xl border bg-background">
        <ArrowDefs />
        <SelectedNote.Provider value={selected}>
          <OpenNote.Provider value={onSelect}>
            <MapDecor.Provider value={decor}>
              <Canvas map={map} kinds={kinds} onOpen={onSelect} />
            </MapDecor.Provider>
          </OpenNote.Provider>
        </SelectedNote.Provider>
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
    </>
  )
}

const flipSet = <T,>(set: ReadonlySet<T>, v: T): Set<T> => { const n = new Set(set); if (!n.delete(v)) n.add(v); return n }

function Legend({ map }: { map: BrainMapData }) {
  const counts = new Map<string, number>()
  for (const n of map.notes) counts.set(clusterOf(n), (counts.get(clusterOf(n)) ?? 0) + 1)
  return (
    <ul className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs text-muted-foreground" data-testid="map-legend" aria-label="Note types">
      {CLUSTERS.filter((c) => counts.has(c)).map((c) => (
        <li key={c} className="inline-flex items-center gap-1.5">
          <span className="size-2.5 rounded-full" style={{ background: clusterColor(c) }} />
          {CLUSTER_LABEL[c]} <span className="tabular-nums">{counts.get(c)}</span>
        </li>
      ))}
      <li className="text-muted-foreground/80 sm:ml-auto">Bigger box = used more · drag a box to move it</li>
    </ul>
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
export function BrainMapView() {
  const repo = useRepoId()
  const q = useBrainMap()
  const map = q.data
  const empty = map !== undefined && !map.notes.some((n) => !n.is_hub)
  const [params, setParams] = useSearchParams()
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
    <section className="brain-map grid min-w-0 gap-3" data-testid="knowledge-map">
      {map && !empty && !q.isError ? (
        <ReactFlowProvider>
          <MapLoaded key={map.repo} map={map} selected={selected} onSelect={select} />
        </ReactFlowProvider>
      ) : (
        <div className="relative h-[calc(100dvh-25rem)] min-h-[20rem] md:h-[calc(100dvh-17rem)] md:min-h-[26rem] overflow-hidden rounded-xl border bg-background">
          {q.isPending ? <MapSkeleton repo={repo} />
            : q.isError ? (
              <div className="grid h-full place-items-center p-4">
                <LoadError title="Could not load the brain map" error={q.error} onRetry={() => void q.refetch()} retrying={q.isFetching} testId="map-error" />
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
      )}
      <NotePanel noteId={map && !empty ? selected : null} onSelect={select} onClose={close} />
    </section>
  )
}
