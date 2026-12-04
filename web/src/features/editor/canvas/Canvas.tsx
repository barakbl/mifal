import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  Background, BackgroundVariant, Controls, MiniMap, ReactFlow, ViewportPortal, useNodesInitialized, useReactFlow,
  type Connection, type OnNodesChange, type OnEdgesChange, type Edge,
} from '@xyflow/react'
import { toast } from 'sonner'
import type { NodeType, Position } from '@/lib/api/types'
import { useEditorActions } from '../actions'
import { OutcomeEdge } from '../edges/OutcomeEdge'
import { diffMarks, withGhosts } from '../lib/diff'
import { useEditor, useEditorStoreApi, useView } from '../lib/context'
import { useIsMobile } from '../lib/hooks'
import { NODE_META, NODE_TYPES, PALETTE_CI } from '../lib/node-meta'
import { useIssues, useSyncAgentRoles } from '../lib/queries'
import { useEditorUi } from '../lib/ui-store'
import { canConnect } from '../model/connection'
import { FIT_PADDING, GRID, NODE_WIDTH, toFlowEdges, toFlowNodes, type FlowEdge, type FlowNode } from '../model/mapping'
import { nodeHeightFor } from '../model/layout'
import { WorkflowNodeCard } from '../nodes/WorkflowNodeCard'
import { CanvasContextMenu } from './CanvasContextMenu'
import { computeGuides, type Guide } from './guides'
import '../editor.css'

const nodeTypes = { workflow: WorkflowNodeCard }
const edgeTypes = { outcome: OutcomeEdge }
export const PALETTE_MIME = 'application/x-mifal-node'
/**
 * The initial view fits the whole graph. Only when that would need a zoom below MIN_FIT_ZOOM (a long flow on a phone)
 * does it open at READABLE_ZOOM instead, anchored where the flow starts; ⇧1 still fits everything.
 */
const MIN_FIT_ZOOM = 0.18
const READABLE_ZOOM = 0.7

export function Canvas() {
  const store = useEditorStoreApi()
  const rf = useReactFlow<FlowNode, FlowEdge>()
  const actions = useEditorActions()
  const isMobile = useIsMobile()
  const graph = useEditor((s) => s.graph)
  const selection = useEditor((s) => s.selection)
  const minimap = useEditorUi((s) => s.minimap)
  const layoutOverride = useEditorUi((s) => s.layoutOverride)
  const { index } = useIssues()
  useSyncAgentRoles()
  const { readOnly, diff } = useView()
  const wrapRef = useRef<HTMLDivElement>(null)
  const [measured, setMeasured] = useState<ReadonlyMap<string, { width: number; height: number }>>(new Map())
  const [guides, setGuides] = useState<Guide[]>([])

  const marks = useMemo(() => (diff ? diffMarks(diff) : null), [diff])
  const baseGraph = useMemo(() => {
    const g = layoutOverride
      ? { ...graph, nodes: graph.nodes.map((n) => (layoutOverride[n.id] ? { ...n, position: layoutOverride[n.id] } : n)) }
      : graph
    // compare view: also draw what the base version has and this one lacks, as ghosts
    return diff ? withGhosts(g, diff) : g
  }, [graph, layoutOverride, diff])
  const selNodes = useMemo(() => new Set(selection.nodes), [selection.nodes])
  const selEdges = useMemo(() => new Set(selection.edges), [selection.edges])
  const nodes = useMemo(() => toFlowNodes(baseGraph, selNodes, index.nodes, measured, marks?.nodes), [baseGraph, selNodes, index.nodes, measured, marks])
  const edges = useMemo(() => toFlowEdges(baseGraph, selEdges, index.edges, marks?.edges), [baseGraph, selEdges, index.edges, marks])

  // fit once the first real measurements are in (the built-in fitView can run before they land)
  const initialized = useNodesInitialized()
  const fitted = useRef(false)
  useEffect(() => {
    if (initialized && !fitted.current) {
      const t = window.setTimeout(() => {
        fitted.current = true // set here, so a re-run that cancels this timer still fits
        void rf.fitView({ padding: FIT_PADDING, maxZoom: 1, minZoom: 0.1, duration: 0 }).then(() => {
          if (rf.getZoom() >= MIN_FIT_ZOOM) return
          const r = wrapRef.current?.getBoundingClientRect()
          if (!r) return
          const b = rf.getNodesBounds(rf.getNodes())
          const pad = isMobile ? 24 : 56
          void rf.setViewport({ x: pad - b.x * READABLE_ZOOM, y: r.height / 2 - (b.y + b.height / 2) * READABLE_ZOOM, zoom: READABLE_ZOOM })
        })
      }, 60)
      return () => window.clearTimeout(t)
    }
  }, [initialized, rf, isMobile])

  // Mobile: the inspector drawer covers the lower ~58% of the screen. When it opens on a node, pan that node into
  // the strip above the drawer so the user can see what they are editing.
  const inspectorOpen = useEditorUi((s) => s.inspectorOpen)
  const soleNode = selection.nodes.length === 1 && !selection.edges.length ? selection.nodes[0] : null
  useEffect(() => {
    if (!isMobile || !inspectorOpen || !soleNode) return
    const t = window.setTimeout(() => {
      const n = rf.getNode(soleNode)
      const r = wrapRef.current?.getBoundingClientRect()
      if (!n || !r) return
      const { x, y, zoom } = rf.getViewport()
      const w = (n.measured?.width ?? NODE_WIDTH) * zoom
      const h = (n.measured?.height ?? nodeHeightFor(n.data.node.type)) * zoom
      const sx = n.position.x * zoom + x
      const sy = n.position.y * zoom + y
      const visibleH = Math.max(h + 24, window.innerHeight * 0.42 - r.top) // canvas px above the drawer
      const dy = sy >= 12 && sy + h <= visibleH - 12 ? 0 : (visibleH - h) / 2 - sy
      const dx = sx >= 12 && sx + w <= r.width - 12 ? 0 : (r.width - w) / 2 - sx
      if (dx || dy) {
        const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
        void rf.setViewport({ x: x + dx, y: y + dy, zoom }, { duration: reduce ? 0 : 200 })
      }
    }, 60)
    return () => window.clearTimeout(t)
  }, [isMobile, inspectorOpen, soleNode, rf])

  // register imperative canvas API for jump-to / fit / viewport center
  useEffect(() => {
    const set = useEditorUi.getState().set
    set({
      canvas: {
        fitView: (o) => rf.fitView({ padding: FIT_PADDING, maxZoom: 1, duration: o?.duration ?? 300 }),
        viewportCenter: () => {
          const r = wrapRef.current?.getBoundingClientRect()
          return r
            ? rf.screenToFlowPosition({ x: r.left + r.width / 2, y: r.top + r.height / 2 })
            : { x: 0, y: 0 }
        },
        centerOn: ({ nodeId, edgeId }) => {
          const f = store.getState().graph
          let target: Position | null = null
          if (nodeId) {
            const n = f.nodes.find((x) => x.id === nodeId)
            const m = rf.getNode(nodeId)?.measured
            if (n) target = { x: n.position.x + (m?.width ?? NODE_WIDTH) / 2, y: n.position.y + (m?.height ?? nodeHeightFor(n.type)) / 2 }
          } else if (edgeId) {
            const e = f.edges.find((x) => x.id === edgeId)
            const s = f.nodes.find((x) => x.id === e?.source)
            const t = f.nodes.find((x) => x.id === e?.target)
            if (s && t) target = { x: (s.position.x + t.position.x) / 2 + NODE_WIDTH / 2, y: (s.position.y + t.position.y) / 2 + 40 }
          }
          if (!target) return
          const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
          rf.setCenter(target.x, target.y, { zoom: Math.max(rf.getZoom(), 0.85), duration: reduce ? 0 : 350 })
        },
      },
    })
    return () => set({ canvas: null })
  }, [rf, store])

  const onNodesChange: OnNodesChange<FlowNode> = useCallback(
    (changes) => {
      const s = store.getState()
      let dims: Map<string, { width: number; height: number }> | null = null
      const moves: Record<string, Position> = {}
      let moveEnded = false
      let selNodesNext: Set<string> | null = null
      for (const c of changes) {
        if (c.type === 'dimensions' && c.dimensions) {
          dims ??= new Map()
          dims.set(c.id, c.dimensions as { width: number; height: number })
        } else if (c.type === 'position') {
          if (c.position) moves[c.id] = c.position
          if (c.dragging === false) moveEnded = true
        } else if (c.type === 'select') {
          selNodesNext ??= new Set(s.selection.nodes)
          if (c.selected) selNodesNext.add(c.id)
          else selNodesNext.delete(c.id)
        }
      }
      if (dims) {
        setMeasured((prev) => {
          let changed = false
          const next = new Map(prev)
          for (const [id, d] of dims!) {
            const p = prev.get(id)
            if (!p || p.width !== d.width || p.height !== d.height) {
              next.set(id, { width: d.width, height: d.height })
              changed = true
            }
          }
          return changed ? next : prev
        })
      }
      if (Object.keys(moves).length) s.moveNodes(moves)
      if (moveEnded) s.endGesture()
      if (selNodesNext) s.setSelection({ nodes: [...selNodesNext], edges: s.selection.edges })
    },
    [store],
  )

  const onEdgesChange: OnEdgesChange<FlowEdge> = useCallback(
    (changes) => {
      const s = store.getState()
      let next: Set<string> | null = null
      for (const c of changes) {
        if (c.type === 'select') {
          next ??= new Set(s.selection.edges)
          if (c.selected) next.add(c.id)
          else next.delete(c.id)
        }
      }
      if (next) s.setSelection({ nodes: s.selection.nodes, edges: [...next] })
    },
    [store],
  )

  const onConnect = useCallback(
    (c: Connection) => {
      const r = store.getState().connect(c.source, c.sourceHandle as never, c.target)
      if (!r.ok) toast.error(r.reason)
    },
    [store],
  )

  const isValidConnection = useCallback(
    (c: Connection | Edge) => {
      const f = store.getState().graph
      const handle = (c as Connection).sourceHandle
      return canConnect(f, c.source, handle as never, c.target, undefined, store.getState().agents).ok
    },
    [store],
  )

  const onReconnect = useCallback(
    (old: FlowEdge, c: Connection) => {
      const r = store.getState().reconnect(old.id, { source: c.source, target: c.target, outcome: c.sourceHandle as never })
      if (!r.ok) toast.error(r.reason)
    },
    [store],
  )

  // ---- drag: alignment guides ----
  const onNodeDrag = useCallback(
    (_: unknown, __: unknown, dragged: FlowNode[]) => {
      const ids = new Set(dragged.map((n) => n.id))
      const sizeOf = (id: string, type: string) => {
        const m = rf.getNode(id)?.measured
        return { width: m?.width ?? NODE_WIDTH, height: m?.height ?? nodeHeightFor(type) }
      }
      const boxes = (list: { id: string; type: string; position: Position }[]) =>
        list.map((n) => ({ ...n.position, ...sizeOf(n.id, n.type) }))
      const others = store.getState().graph.nodes.filter((n) => !ids.has(n.id))
      const moving = dragged.map((n) => ({ id: n.id, type: n.data.node.type, position: n.position }))
      setGuides(computeGuides(boxes(moving), boxes(others)))
    },
    [rf, store],
  )
  const onDragStop = useCallback(() => {
    setGuides([])
    store.getState().endGesture()
  }, [store])

  // ---- palette drop ----
  const onDragOver = (e: React.DragEvent) => {
    if (e.dataTransfer.types.includes(PALETTE_MIME)) {
      e.preventDefault()
      e.dataTransfer.dropEffect = 'copy'
    }
  }
  const onDrop = (e: React.DragEvent) => {
    if (readOnly) return
    const type = e.dataTransfer.getData(PALETTE_MIME) as NodeType | typeof PALETTE_CI
    if (type !== PALETTE_CI && !NODE_TYPES.includes(type)) return
    e.preventDefault()
    const at = rf.screenToFlowPosition({ x: e.clientX, y: e.clientY })
    if (type === PALETTE_CI) actions.addCiNode(at)
    else actions.addNode(type, at)
  }

  // ---- context menu ----
  const openMenu = (e: React.MouseEvent | MouseEvent, kind: 'node' | 'edge' | 'pane', id?: string) => {
    if (isMobile || readOnly) return
    e.preventDefault()
    const flow = rf.screenToFlowPosition({ x: e.clientX, y: e.clientY })
    const s = store.getState()
    if (kind === 'node' && id && !s.selection.nodes.includes(id)) s.selectNode(id)
    if (kind === 'edge' && id && !s.selection.edges.includes(id)) s.selectEdge(id)
    useEditorUi.getState().set({ contextMenu: { x: e.clientX, y: e.clientY, kind, id, flow } })
  }

  return (
    <div ref={wrapRef} data-testid="editor-canvas" className="relative size-full" onDragOver={onDragOver} onDrop={onDrop}>
      <ReactFlow<FlowNode, FlowEdge>
        className="mifal-flow"
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        edgeTypes={edgeTypes}
        onNodesChange={onNodesChange}
        onEdgesChange={onEdgesChange}
        nodesDraggable={!readOnly}
        nodesConnectable={!readOnly}
        edgesReconnectable={!readOnly}
        onConnect={onConnect}
        onReconnect={onReconnect}
        isValidConnection={isValidConnection}
        onNodeDrag={onNodeDrag}
        onNodeDragStop={onDragStop}
        onSelectionDragStop={onDragStop}
        onNodeClick={() => isMobile && useEditorUi.getState().set({ inspectorOpen: true })}
        onEdgeClick={() => isMobile && useEditorUi.getState().set({ inspectorOpen: true })}
        onPaneClick={() => {
          useEditorUi.getState().set({ contextMenu: null, inspectorOpen: false })
        }}
        onNodeContextMenu={(e, n) => openMenu(e, 'node', n.id)}
        onEdgeContextMenu={(e, ed) => openMenu(e, 'edge', ed.id)}
        onPaneContextMenu={(e) => openMenu(e as React.MouseEvent, 'pane')}
        onMoveStart={() => useEditorUi.getState().set({ contextMenu: null })}
        fitViewOptions={{ padding: FIT_PADDING, maxZoom: 1 }}
        minZoom={0.15}
        maxZoom={2}
        snapToGrid
        snapGrid={[GRID, GRID]}
        deleteKeyCode={null}
        selectionKeyCode="Shift"
        multiSelectionKeyCode={['Meta', 'Control']}
        zoomOnDoubleClick={false}
        nodeDragThreshold={4}
        connectionRadius={isMobile ? 36 : 24}
        elevateEdgesOnSelect
        proOptions={{ hideAttribution: true }}
        aria-label={readOnly ? 'Workflow graph (read-only)' : 'Workflow graph'}
      >
        <Background variant={BackgroundVariant.Dots} gap={GRID} size={1.3} color="var(--muted-foreground)" style={{ opacity: 0.28 }} />
        <Controls showInteractive={false} position="bottom-left" aria-label="Canvas controls" />
        {minimap && !isMobile && (
          <MiniMap
            className="max-lg:hidden"
            pannable
            zoomable
            position="bottom-right"
            ariaLabel="Minimap"
            nodeColor={(n) => NODE_META[(n as FlowNode).data.node.type].cssVar}
            nodeStrokeWidth={0}
            nodeBorderRadius={4}
          />
        )}
        <ViewportPortal>
          {guides.map((g, i) => (
            <div
              key={i}
              aria-hidden
              className="pointer-events-none absolute bg-node-agent/70"
              style={
                g.axis === 'v'
                  ? { left: g.pos, top: g.from, width: 1, height: g.to - g.from }
                  : { top: g.pos, left: g.from, height: 1, width: g.to - g.from }
              }
            />
          ))}
        </ViewportPortal>
      </ReactFlow>
      <CanvasContextMenu />
      {graph.nodes.length === 0 && !readOnly && <EmptyHint />}
    </div>
  )
}

function EmptyHint() {
  const isMobile = useIsMobile()
  return (
    <div className="pointer-events-none absolute inset-0 grid place-items-center p-6">
      <div className="max-w-xs text-center">
        <p className="text-sm font-medium">This workflow is empty</p>
        <p className="mt-1 text-sm text-muted-foreground">
          {/* the palette only shows from lg; below that the + button adds nodes */}
          <span className="lg:hidden">{isMobile ? 'Tap' : 'Use'} + to add a Start node, then build the flow.</span>
          <span className="hidden lg:inline">Drag a node from the palette, or click one to add it. Start with a Start node.</span>
        </p>
      </div>
    </div>
  )
}
