import { createStore, type StoreApi } from 'zustand/vanilla'
import type {
  Factory, FactoryEdge, FactoryNode, NodeType, Outcome, Position,
} from '@/lib/api/types'
import {
  copySelection, pasteInto, type ClipboardPayload, type PasteResult,
} from './clipboard'
import { canConnect, freeOutcomes, type ConnectionCheck } from './connection'
import { genEdgeId, newNode } from './ids'

const MAX_HISTORY = 100
export const TEXT_COALESCE_MS = 1000

export interface Selection {
  nodes: string[]
  edges: string[]
}

export type NodePatch = Partial<{
  name: string
  position: Position
  trigger_label: string
  agent: string | null
  model: string | null
  check_id: number | null
  final_label: string | null
  /** start node only: where PR-feedback runs begin (null = default) */
  feedback_target: string | null
}>

export type EdgePatch = Partial<Pick<FactoryEdge, 'label' | 'max_retries' | 'outcome'>>

interface CommitOpts {
  /** Edits sharing a key coalesce into one history entry */
  key?: string
  /** Coalescing window (ms since last edit with this key). Undefined = until endGesture() */
  windowMs?: number
  selection?: Selection
}

export interface EditorState {
  factory: Factory
  savedJson: string
  dirty: boolean
  /** increments on every factory change (incl. undo/redo) */
  rev: number
  selection: Selection
  past: Factory[]
  future: Factory[]
  gesture: { key: string; at: number } | null

  // selection
  setSelection: (sel: Selection) => void
  selectNode: (id: string, additive?: boolean) => void
  selectEdge: (id: string) => void
  selectAll: () => void
  clearSelection: () => void

  // mutations
  addNode: (type: NodeType, position: Position, opts?: { select?: boolean }) => string
  updateNode: (id: string, patch: NodePatch, opts?: { coalesce?: boolean }) => void
  moveNodes: (positions: Record<string, Position>) => void
  applyPositions: (positions: Record<string, Position>) => void
  deleteNodes: (ids: string[]) => void
  deleteEdges: (ids: string[]) => void
  deleteSelection: () => void
  connect: (
    source: string, outcome: Outcome | null | undefined, target: string,
    extra?: Partial<Pick<FactoryEdge, 'label' | 'max_retries'>>,
  ) => ConnectionCheck & { edgeId?: string }
  reconnect: (edgeId: string, change: { source?: string; target?: string; outcome?: Outcome }) => ConnectionCheck
  updateEdge: (id: string, patch: EdgePatch, opts?: { coalesce?: boolean }) => ConnectionCheck
  updateMeta: (patch: Partial<Pick<Factory, 'description'>>) => void
  duplicateSelection: () => PasteResult | null
  copySelection: () => ClipboardPayload | null
  paste: (payload: ClipboardPayload, offset?: Position) => PasteResult | null
  endGesture: () => void

  // history
  undo: () => boolean
  redo: () => boolean
  canUndo: () => boolean
  canRedo: () => boolean

  // lifecycle
  load: (factory: Factory) => void
  /** Replace content (e.g. draft restore). Keeps saved baseline; resets history. */
  replaceFactory: (factory: Factory) => void
  /** Mark current (or given) content as the saved baseline. */
  markSaved: (factory?: Factory) => void
}

const ser = (f: Factory) => JSON.stringify(f)

function prune(sel: Selection, f: Factory): Selection {
  const n = new Set(f.nodes.map((x) => x.id))
  const e = new Set(f.edges.map((x) => x.id))
  const nodes = sel.nodes.filter((id) => n.has(id))
  const edges = sel.edges.filter((id) => e.has(id))
  return nodes.length === sel.nodes.length && edges.length === sel.edges.length ? sel : { nodes, edges }
}

export type EditorStore = StoreApi<EditorState>

export function createEditorStore(initial: Factory, now: () => number = Date.now): EditorStore {
  return createStore<EditorState>()((set, get) => {
    const commit = (next: Factory, opts: CommitOpts = {}) => {
      const s = get()
      if (next === s.factory) return
      const g = s.gesture
      const coalesce = !!(
        opts.key && g && g.key === opts.key && (opts.windowMs == null || now() - g.at <= opts.windowMs)
      )
      const past = coalesce ? s.past : [...s.past, s.factory].slice(-MAX_HISTORY)
      set({
        factory: next,
        past,
        future: [],
        gesture: opts.key ? { key: opts.key, at: now() } : null,
        rev: s.rev + 1,
        dirty: ser(next) !== s.savedJson,
        selection: prune(opts.selection ?? s.selection, next),
      })
    }

    const mapNode = (id: string, fn: (n: FactoryNode) => FactoryNode): Factory => {
      const f = get().factory
      return { ...f, nodes: f.nodes.map((n) => (n.id === id ? fn(n) : n)) }
    }

    const travel = (from: 'past' | 'future'): boolean => {
      const s = get()
      const stack = s[from]
      if (!stack.length) return false
      const target = stack[stack.length - 1]
      const rest = stack.slice(0, -1)
      const other = [...(from === 'past' ? s.future : s.past), s.factory].slice(-MAX_HISTORY)
      set({
        factory: target,
        past: from === 'past' ? rest : other,
        future: from === 'past' ? other : rest,
        gesture: null,
        rev: s.rev + 1,
        dirty: ser(target) !== s.savedJson,
        selection: prune(s.selection, target),
      })
      return true
    }

    return {
      factory: initial,
      savedJson: ser(initial),
      dirty: false,
      rev: 0,
      selection: { nodes: [], edges: [] },
      past: [],
      future: [],
      gesture: null,

      setSelection: (sel) => {
        const cur = get().selection
        const same =
          cur.nodes.length === sel.nodes.length && cur.edges.length === sel.edges.length &&
          cur.nodes.every((id, i) => id === sel.nodes[i]) && cur.edges.every((id, i) => id === sel.edges[i])
        if (!same) set({ selection: sel })
      },
      selectNode: (id, additive) => {
        const cur = get().selection
        if (additive) {
          const nodes = cur.nodes.includes(id) ? cur.nodes.filter((x) => x !== id) : [...cur.nodes, id]
          set({ selection: { nodes, edges: cur.edges } })
        } else get().setSelection({ nodes: [id], edges: [] })
      },
      selectEdge: (id) => get().setSelection({ nodes: [], edges: [id] }),
      selectAll: () => {
        const f = get().factory
        get().setSelection({ nodes: f.nodes.map((n) => n.id), edges: f.edges.map((e) => e.id) })
      },
      clearSelection: () => get().setSelection({ nodes: [], edges: [] }),

      addNode: (type, position, opts) => {
        const f = get().factory
        const node = newNode(type, f, position)
        commit(
          { ...f, nodes: [...f.nodes, node] },
          { selection: opts?.select === false ? undefined : { nodes: [node.id], edges: [] } },
        )
        return node.id
      },

      updateNode: (id, patch, opts) => {
        const f = get().factory
        const cur = f.nodes.find((n) => n.id === id)
        if (!cur) return
        const changed = Object.entries(patch).some(
          ([k, v]) => (k in cur || (k === 'feedback_target' && cur.type === 'start')) && JSON.stringify((cur as unknown as Record<string, unknown>)[k]) !== JSON.stringify(v),
        )
        if (!changed) return
        const next = mapNode(id, (n) => {
          const out = { ...n } as Record<string, unknown>
          for (const [k, v] of Object.entries(patch)) if (k in n || (k === 'feedback_target' && n.type === 'start')) out[k] = v
          return out as unknown as FactoryNode
        })
        commit(next, opts?.coalesce ? { key: `text:${id}:${Object.keys(patch).join(',')}`, windowMs: TEXT_COALESCE_MS } : {})
      },

      moveNodes: (positions) => {
        const f = get().factory
        const ids = Object.keys(positions).sort()
        let changed = false
        const nodes = f.nodes.map((n) => {
          const p = positions[n.id]
          if (p && (p.x !== n.position.x || p.y !== n.position.y)) {
            changed = true
            return { ...n, position: p }
          }
          return n
        })
        if (changed) commit({ ...f, nodes }, { key: `drag:${ids.join(',')}` })
      },

      applyPositions: (positions) => {
        const f = get().factory
        let changed = false
        const nodes = f.nodes.map((n) => {
          const p = positions[n.id]
          if (p && (p.x !== n.position.x || p.y !== n.position.y)) {
            changed = true
            return { ...n, position: p }
          }
          return n
        })
        if (changed) commit({ ...f, nodes })
      },

      deleteNodes: (ids) => {
        const f = get().factory
        const del = new Set(ids)
        if (!f.nodes.some((n) => del.has(n.id))) return
        commit({
          ...f,
          nodes: f.nodes.filter((n) => !del.has(n.id)),
          edges: f.edges.filter((e) => !del.has(e.source) && !del.has(e.target)),
        })
      },

      deleteEdges: (ids) => {
        const f = get().factory
        const del = new Set(ids)
        if (!f.edges.some((e) => del.has(e.id))) return
        commit({ ...f, edges: f.edges.filter((e) => !del.has(e.id)) })
      },

      deleteSelection: () => {
        const { selection, factory: f } = get()
        const dn = new Set(selection.nodes)
        const de = new Set(selection.edges)
        if (!dn.size && !de.size) return
        commit({
          ...f,
          nodes: f.nodes.filter((n) => !dn.has(n.id)),
          edges: f.edges.filter((e) => !de.has(e.id) && !dn.has(e.source) && !dn.has(e.target)),
        })
      },

      connect: (source, outcomeIn, target, extra) => {
        const f = get().factory
        // default: the first outcome with no connection yet, else the first one (parallel fan-out)
        const all = freeOutcomes(f, source)
        const used = new Set(f.edges.filter((e) => e.source === source).map((e) => e.outcome))
        const outcome = outcomeIn ?? all.find((o) => !used.has(o)) ?? all[0]
        const check = canConnect(f, source, outcome, target)
        if (!check.ok) return check
        const edge: FactoryEdge = {
          id: genEdgeId(f.edges.map((e) => e.id)),
          source, target, outcome: outcome!,
          label: extra?.label ?? null,
          max_retries: extra?.max_retries ?? null,
        }
        commit({ ...f, edges: [...f.edges, edge] }, { selection: { nodes: [], edges: [edge.id] } })
        return { ok: true, edgeId: edge.id }
      },

      reconnect: (edgeId, change) => {
        const f = get().factory
        const cur = f.edges.find((e) => e.id === edgeId)
        if (!cur) return { ok: false, reason: 'Unknown connection' }
        const source = change.source ?? cur.source
        const target = change.target ?? cur.target
        const outcome = change.outcome ?? cur.outcome
        const check = canConnect(f, source, outcome, target, edgeId)
        if (!check.ok) return check
        commit({ ...f, edges: f.edges.map((e) => (e.id === edgeId ? { ...e, source, target, outcome } : e)) })
        return { ok: true }
      },

      updateEdge: (id, patch, opts) => {
        const f = get().factory
        const cur = f.edges.find((e) => e.id === id)
        if (!cur) return { ok: false, reason: 'Unknown connection' }
        if (patch.outcome && patch.outcome !== cur.outcome) {
          const check = canConnect(f, cur.source, patch.outcome, cur.target, id)
          if (!check.ok) return check
        }
        const next = { ...cur, ...patch }
        if (JSON.stringify(next) === JSON.stringify(cur)) return { ok: true }
        commit(
          { ...f, edges: f.edges.map((e) => (e.id === id ? next : e)) },
          opts?.coalesce ? { key: `text:${id}:${Object.keys(patch).join(',')}`, windowMs: TEXT_COALESCE_MS } : {},
        )
        return { ok: true }
      },

      updateMeta: (patch) => {
        const f = get().factory
        if (patch.description === undefined || patch.description === f.description) return
        commit({ ...f, description: patch.description }, { key: 'text:meta:description', windowMs: TEXT_COALESCE_MS })
      },

      copySelection: () => copySelection(get().factory, get().selection.nodes),

      paste: (payload, offset) => {
        const res = pasteInto(get().factory, payload, offset)
        if (!res.nodeIds.length) return null
        commit(res.factory, { selection: { nodes: res.nodeIds, edges: res.edgeIds } })
        return res
      },

      duplicateSelection: () => {
        const payload = copySelection(get().factory, get().selection.nodes)
        return payload ? get().paste(payload, { x: 32, y: 32 }) : null
      },

      endGesture: () => {
        if (get().gesture) set({ gesture: null })
      },

      undo: () => travel('past'),
      redo: () => travel('future'),
      canUndo: () => get().past.length > 0,
      canRedo: () => get().future.length > 0,

      load: (factory) =>
        set({
          factory, savedJson: ser(factory), dirty: false, rev: 0,
          selection: { nodes: [], edges: [] }, past: [], future: [], gesture: null,
        }),
      replaceFactory: (factory) =>
        set((s) => ({
          factory, past: [], future: [], gesture: null, rev: s.rev + 1,
          dirty: ser(factory) !== s.savedJson, selection: { nodes: [], edges: [] },
        })),
      markSaved: (factory) => {
        const s = get()
        const base = factory ?? s.factory
        set({ savedJson: ser(base), dirty: ser(s.factory) !== ser(base) })
      },
    }
  })
}
