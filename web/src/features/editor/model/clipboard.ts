import type { Factory, FactoryEdge, FactoryNode, Position } from '@/lib/api/types'
import { copyName, genEdgeId, genNodeId } from './ids'

export const CLIPBOARD_KIND = 'mifal.clipboard'

export interface ClipboardPayload {
  kind: typeof CLIPBOARD_KIND
  version: 1
  nodes: FactoryNode[]
  edges: FactoryEdge[]
}

/** Snapshot the given nodes plus the edges that connect two of them. */
export function copySelection(factory: Factory, nodeIds: Iterable<string>): ClipboardPayload | null {
  const ids = new Set(nodeIds)
  const nodes = factory.nodes.filter((n) => ids.has(n.id))
  if (!nodes.length) return null
  const edges = factory.edges.filter((e) => ids.has(e.source) && ids.has(e.target))
  return structuredClone({ kind: CLIPBOARD_KIND, version: 1, nodes, edges })
}

export function serializeClipboard(p: ClipboardPayload): string {
  return JSON.stringify(p)
}

export function parseClipboard(text: string | null | undefined): ClipboardPayload | null {
  if (!text || text.length > 5_000_000) return null
  try {
    const j = JSON.parse(text)
    if (!j || j.kind !== CLIPBOARD_KIND || !Array.isArray(j.nodes) || !Array.isArray(j.edges)) return null
    const nodes = (j.nodes as FactoryNode[]).filter(
      (n) => n && typeof n.id === 'string' && ['start', 'agent', 'check', 'join', 'end'].includes(n.type) && n.position,
    )
    if (!nodes.length) return null
    const ids = new Set(nodes.map((n) => n.id))
    const edges = (j.edges as FactoryEdge[]).filter((e) => e && ids.has(e.source) && ids.has(e.target))
    return { kind: CLIPBOARD_KIND, version: 1, nodes, edges }
  } catch {
    return null
  }
}

export interface PasteResult {
  factory: Factory
  nodeIds: string[]
  edgeIds: string[]
  /** start nodes skipped because the factory already has one */
  skippedStart: boolean
}

/**
 * Insert payload into factory with regenerated ids and unique names; positions shift by `offset`.
 * Start nodes are skipped when the target already has one (and edges touching them are dropped).
 */
export function pasteInto(factory: Factory, payload: ClipboardPayload, offset: Position = { x: 32, y: 32 }): PasteResult {
  const hasStart = factory.nodes.some((n) => n.type === 'start')
  const nodes = payload.nodes.filter((n) => !(n.type === 'start' && hasStart))
  const skippedStart = nodes.length !== payload.nodes.length
  const takenIds = new Set([...factory.nodes.map((n) => n.id), ...factory.edges.map((e) => e.id)])
  const names = factory.nodes.map((n) => n.name)
  const idMap = new Map<string, string>()
  const newNodes: FactoryNode[] = []
  let startUsed = false
  for (const n of nodes) {
    if (n.type === 'start') {
      if (startUsed) continue
      startUsed = true
    }
    const id = genNodeId(takenIds)
    takenIds.add(id)
    idMap.set(n.id, id)
    const name = copyName(n.name, names)
    names.push(name)
    newNodes.push({ ...structuredClone(n), id, name, position: { x: n.position.x + offset.x, y: n.position.y + offset.y } })
  }
  // a pasted Start keeps its PR-feedback target only when the target was pasted too (ids are remapped)
  for (let i = 0; i < newNodes.length; i++) {
    const n = newNodes[i]
    if (n.type === 'start' && n.feedback_target) {
      newNodes[i] = { ...n, feedback_target: idMap.get(n.feedback_target) ?? null }
    }
  }
  const newEdges: FactoryEdge[] = []
  for (const e of payload.edges) {
    const s = idMap.get(e.source)
    const t = idMap.get(e.target)
    if (!s || !t) continue
    const id = genEdgeId(takenIds)
    takenIds.add(id)
    newEdges.push({ ...e, id, source: s, target: t })
  }
  return {
    factory: { ...factory, nodes: [...factory.nodes, ...newNodes], edges: [...factory.edges, ...newEdges] },
    nodeIds: newNodes.map((n) => n.id),
    edgeIds: newEdges.map((e) => e.id),
    skippedStart,
  }
}

/* ---- in-memory fallback + system clipboard glue ---- */

let memory: ClipboardPayload | null = null
let pasteCount = 0

export function setMemoryClipboard(p: ClipboardPayload | null) {
  memory = p
  pasteCount = 0
}
export function getMemoryClipboard(): ClipboardPayload | null {
  return memory
}
export function nextPasteOffset(): Position {
  pasteCount += 1
  return { x: 32 * pasteCount, y: 32 * pasteCount }
}

export async function writeSystemClipboard(p: ClipboardPayload): Promise<boolean> {
  setMemoryClipboard(p)
  try {
    await navigator.clipboard.writeText(serializeClipboard(p))
    return true
  } catch {
    return false
  }
}

/** Reads the system clipboard (may prompt); falls back to memory. */
export async function readClipboardPayload(): Promise<ClipboardPayload | null> {
  try {
    const text = await navigator.clipboard.readText()
    const parsed = parseClipboard(text)
    if (parsed) return parsed
  } catch {
    /* permission denied or unavailable */
  }
  return memory
}
