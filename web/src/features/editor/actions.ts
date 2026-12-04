import { useMemo, useRef } from 'react'
import { useReactFlow } from '@xyflow/react'
import { toast } from 'sonner'
import type { NodeType, Position } from '@/lib/api/types'
import { useEditorStoreApi } from './lib/context'
import { suggestName } from './model/ids'
import { useIsMobile, useReducedMotion } from './lib/hooks'
import { useEditorUi } from './lib/ui-store'
import {
  getMemoryClipboard, nextPasteOffset, parseClipboard, readClipboardPayload, setMemoryClipboard,
  writeSystemClipboard, type ClipboardPayload,
} from './model/clipboard'
import { computeLayout, nodeHeightFor } from './model/layout'
import { FIT_PADDING, NODE_WIDTH, snapPos } from './model/mapping'

/** Imperative editor operations shared by keyboard, toolbar, palette, context menu and ⌘K. */
export function useEditorActions() {
  const store = useEditorStoreApi()
  const rf = useReactFlow()
  const isMobile = useIsMobile()
  const reduced = useReducedMotion()
  const live = useRef({ isMobile, reduced, rf })
  live.current = { isMobile, reduced, rf }

  return useMemo(() => {
    const ui = () => useEditorUi.getState()
    const st = () => store.getState()

    /** First spot at or below `p` where a new card of `type` does not overlap an existing card. */
    const freeSpot = (p: Position, type: NodeType): Position => {
      const nodes = st().graph.nodes
      const h = nodeHeightFor(type)
      const overlaps = (q: Position) =>
        nodes.some((n) => Math.abs(n.position.x - q.x) < NODE_WIDTH + 16 && n.position.y < q.y + h + 16 && q.y < n.position.y + nodeHeightFor(n.type) + 16)
      let pos = snapPos(p)
      for (let i = 0; i < 40 && overlaps(pos); i++) pos = snapPos({ x: pos.x, y: pos.y + 48 })
      return pos
    }

    const fitView = (duration?: number) => {
      const { rf, reduced } = live.current
      rf.fitView({ padding: FIT_PADDING, maxZoom: 1, duration: reduced ? 0 : (duration ?? 300) })
    }

    const a = {
      /** Adds a node; `center` is the node's desired center in flow coordinates (defaults to viewport center). */
      addNode(type: NodeType, center?: Position): string | null {
        if (type === 'start' && st().graph.nodes.some((n) => n.type === 'start')) {
          toast.info('This workflow already has a Start node.')
          return null
        }
        if (type === 'prod_verify' && st().graph.nodes.some((n) => n.type === 'prod_verify')) {
          toast.info('This workflow already has a Prod verify node.')
          return null
        }
        const end = type === 'prod_verify' ? st().graph.nodes.find((n) => n.type === 'end') : undefined
        // the After merge section sits below the End node
        const c = center ?? (end ? { x: end.position.x + NODE_WIDTH / 2, y: end.position.y + nodeHeightFor('end') + 170 } : ui().canvas?.viewportCenter() ?? { x: 0, y: 0 })
        const pos = freeSpot({ x: c.x - NODE_WIDTH / 2, y: c.y - nodeHeightFor(type) / 2 }, type)
        const id = st().addNode(type, pos)
        if (live.current.isMobile) ui().set({ inspectorOpen: true })
        return id
      },
      /** Adds the GitHub CI check (#393): a check node of kind `ci`, which waits for the PR's checks. */
      addCiNode(center?: Position): string | null {
        const id = a.addNode('check', center)
        if (id) {
          const others = st().graph.nodes.filter((n) => n.id !== id).map((n) => n.name)
          st().updateNode(id, { check_kind: 'ci', check_id: null, name: suggestName('GitHub CI', others) })
        }
        return id
      },
      deleteSelection() {
        const { selection } = st()
        if (!selection.nodes.length && !selection.edges.length) return
        st().deleteSelection()
        ui().set({ inspectorOpen: false, nodeSheetId: null })
      },
      deleteNode(id: string) {
        st().deleteNodes([id])
        ui().set({ inspectorOpen: false })
      },
      duplicate() {
        const r = st().duplicateSelection()
        if (!r) toast.info('Select one or more nodes to duplicate.')
        return r
      },
      async copy() {
        const payload = st().copySelection()
        if (!payload) return false
        await writeSystemClipboard(payload)
        toast.success(`Copied ${payload.nodes.length} node${payload.nodes.length === 1 ? '' : 's'}`)
        return true
      },
      /** Called with a clipboard payload from a paste event, or reads the clipboard. */
      async paste(payload?: ClipboardPayload | null) {
        const p = payload ?? (await readClipboardPayload())
        if (!p) {
          toast.info('Nothing to paste.')
          return null
        }
        const r = st().paste(p, nextPasteOffset())
        if (r?.skippedStart) toast.info('Start node skipped: this workflow already has one.')
        return r
      },
      pasteFromText(text: string | null | undefined) {
        return a.paste(parseClipboard(text) ?? getMemoryClipboard())
      },
      /** copy event helper: sync, sets clipboard data and memory */
      copyToEvent(e: ClipboardEvent): boolean {
        const payload = st().copySelection()
        if (!payload) return false
        setMemoryClipboard(payload)
        e.clipboardData?.setData('text/plain', JSON.stringify(payload))
        e.preventDefault()
        return true
      },
      selectAll: () => st().selectAll(),
      clearSelection: () => st().clearSelection(),
      undo: () => st().undo(),
      redo: () => st().redo(),
      fitView,
      centerOn(target: { nodeId?: string; edgeId?: string }) {
        ui().canvas?.centerOn(target)
      },
      focusIssue(issue: { nodeId?: string; edgeId?: string }) {
        if (issue.nodeId) {
          st().selectNode(issue.nodeId)
          // on mobile the canvas reveals the node above the inspector drawer instead (see Canvas)
          if (!live.current.isMobile) a.centerOn({ nodeId: issue.nodeId })
        } else if (issue.edgeId) {
          st().selectEdge(issue.edgeId)
          a.centerOn({ edgeId: issue.edgeId })
        }
        if (live.current.isMobile && (issue.nodeId || issue.edgeId)) ui().set({ inspectorOpen: true, validationOpen: false })
      },
      async autoLayout() {
        const f = st().graph
        if (!f.nodes.length) return
        const { rf, reduced } = live.current
        const measured = new Map(rf.getNodes().map((n) => [n.id, n.measured]))
        const target = await computeLayout(f, {
          nodeSize: (id) => {
            const m = measured.get(id)
            return m?.width && m?.height ? { width: m.width, height: m.height } : undefined
          },
        })
        // fit once the new positions have been rendered into React Flow's node lookup
        const fitAfterRender = (d: number) => requestAnimationFrame(() => requestAnimationFrame(() => fitView(d)))
        if (reduced) {
          st().applyPositions(target)
          fitAfterRender(0)
          return
        }
        const from = Object.fromEntries(f.nodes.map((n) => [n.id, n.position]))
        const DURATION = 380
        const t0 = performance.now()
        await new Promise<void>((resolve) => {
          const tick = (now: number) => {
            const t = Math.min(1, (now - t0) / DURATION)
            const e = 1 - Math.pow(1 - t, 3)
            const cur: Record<string, Position> = {}
            for (const id of Object.keys(target)) {
              const p0 = from[id]
              cur[id] = { x: p0.x + (target[id].x - p0.x) * e, y: p0.y + (target[id].y - p0.y) * e }
            }
            ui().set({ layoutOverride: cur })
            if (t < 1) requestAnimationFrame(tick)
            else resolve()
          }
          requestAnimationFrame(tick)
        })
        st().applyPositions(target)
        ui().set({ layoutOverride: null })
        fitAfterRender(400)
      },
      toggleMinimap: () => ui().set({ minimap: !ui().minimap }),
      showShortcuts: () => ui().set({ shortcutsOpen: true }),
      openConnect: (nodeId: string) => ui().set({ connectFrom: nodeId, nodeSheetId: null }),
    }
    return a
  }, [store])
}

export type EditorActions = ReturnType<typeof useEditorActions>
