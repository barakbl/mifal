/**
 * Pure helpers for the shared whiteboard: what the bot reads (`summarizeBoard`) and what the bot draws
 * (`botOpsToSkeletons`). No Excalidraw runtime here, so the main bundle and the unit tests stay light.
 */
import type { BoardElement, BoardOp } from '@/lib/api/types'

/** The few fields of an Excalidraw element these helpers read. */
export interface SceneElement {
  id: string
  type: string
  x: number
  y: number
  width: number
  height: number
  isDeleted?: boolean
  text?: string
  containerId?: string | null
  strokeColor?: string
  backgroundColor?: string
  startBinding?: { elementId: string } | null
  endBinding?: { elementId: string } | null
}

export const MAX_BOARD_ELEMENTS = 150
/** the server rejects a picture over 2,000,000 base64 characters; stay clear of that */
export const MAX_B64 = 1_900_000
/** the stroke colour of everything the bot draws, so the person sees what is new */
export const BOT_COLOR = '#8b5cf6'

const round = (n: number) => Math.round(n)

/**
 * The board as compact structured data. Text bound to a shape or an arrow is folded into it, freehand strokes and
 * pictures are only counted, and the list is capped (`MAX_BOARD_ELEMENTS`).
 */
export function summarizeBoard(elements: readonly SceneElement[]): BoardElement[] {
  const live = elements.filter((e) => !e.isDeleted)
  const boundText = new Map<string, string>()
  for (const e of live) {
    if (e.type === 'text' && e.containerId && e.text) boundText.set(e.containerId, e.text)
  }
  const out: BoardElement[] = []
  let strokes = 0
  let images = 0
  for (const e of live) {
    if (e.type === 'freedraw') { strokes++; continue }
    if (e.type === 'image') { images++; continue }
    if (e.type === 'text' && e.containerId) continue // folded into its container
    const item: BoardElement = {
      id: e.id, type: e.type, x: round(e.x), y: round(e.y), w: round(e.width), h: round(e.height),
    }
    const text = e.type === 'text' ? e.text : boundText.get(e.id)
    if (text) item.text = text.slice(0, 500)
    const color = e.type === 'text' ? e.strokeColor : e.backgroundColor && e.backgroundColor !== 'transparent' ? e.backgroundColor : e.strokeColor
    if (color) item.color = color
    if (e.type === 'arrow' || e.type === 'line') {
      if (e.startBinding?.elementId) item.from = e.startBinding.elementId
      if (e.endBinding?.elementId) item.to = e.endBinding.elementId
    }
    out.push(item)
  }
  const capped = out.slice(0, MAX_BOARD_ELEMENTS - 2)
  if (strokes) capped.push({ id: 'freehand', type: 'freedraw', x: 0, y: 0, w: 0, h: 0, count: strokes })
  if (images) capped.push({ id: 'pictures', type: 'image', x: 0, y: 0, w: 0, h: 0, count: images })
  return capped
}

/** True when the board holds freehand strokes or pictures, which only an image can show the bot. */
export const needsImage = (elements: readonly SceneElement[]) =>
  elements.some((e) => !e.isDeleted && (e.type === 'freedraw' || e.type === 'image'))

const CELL_W = 220
const CELL_H = 130
const COLUMNS = 3
const DEFAULT_W = 160
const DEFAULT_H = 80

/** An Excalidraw element skeleton (what `convertToExcalidrawElements` takes). */
export type Skeleton = Record<string, unknown>

/**
 * The bot's ops as element skeletons. Ops without a position go in a grid to the right of what is on the board.
 * Arrows between two ops bind to them; an arrow to an element already on the board is a plain arrow between the
 * centres. Arrows with an unknown end are dropped. `prefix` keeps the new ids apart from the person's.
 */
export function botOpsToSkeletons(ops: readonly BoardOp[], existing: readonly SceneElement[], prefix = 'bot'): Skeleton[] {
  const live = existing.filter((e) => !e.isDeleted)
  const maxX = live.length ? Math.max(...live.map((e) => e.x + e.width)) : -80
  const minY = live.length ? Math.min(...live.map((e) => e.y)) : 0
  const originX = maxX + 80
  const byExisting = new Map(live.map((e) => [e.id, e]))

  const shapes = ops.filter((o) => o.kind !== 'arrow')
  const idOf = new Map<string, string>()
  shapes.forEach((o, i) => idOf.set(o.id ?? `op${i}`, `${prefix}-${o.id ?? `op${i}`}`))
  const boxes = new Map<string, { x: number; y: number; w: number; h: number }>()

  const out: Skeleton[] = []
  let slot = 0
  shapes.forEach((o, i) => {
    const key = o.id ?? `op${i}`
    const w = o.w || (o.kind === 'text' ? 0 : DEFAULT_W)
    const h = o.h || (o.kind === 'text' ? 0 : DEFAULT_H)
    const placed = o.x != null && o.y != null
    const x = placed ? (o.x as number) : originX + (slot % COLUMNS) * CELL_W
    const y = placed ? (o.y as number) : minY + Math.floor(slot / COLUMNS) * CELL_H
    if (!placed) slot++
    const color = o.color || BOT_COLOR
    boxes.set(key, { x, y, w: w || 100, h: h || 24 })
    if (o.kind === 'text') {
      out.push({ type: 'text', id: idOf.get(key), x, y, text: o.text || ' ', strokeColor: color, fontSize: 20 })
      return
    }
    const sk: Skeleton = {
      type: o.kind === 'rect' ? 'rectangle' : o.kind, id: idOf.get(key), x, y, width: w, height: h,
      strokeColor: color, backgroundColor: 'transparent',
    }
    if (o.kind === 'rect') sk.roundness = { type: 3 }
    if (o.text) sk.label = { text: o.text, strokeColor: color, fontSize: 18 }
    out.push(sk)
  })

  for (const o of ops) {
    if (o.kind !== 'arrow' || !o.from || !o.to) continue
    const a = idOf.get(o.from)
    const b = idOf.get(o.to)
    const color = o.color || BOT_COLOR
    if (a && b) {
      out.push({ type: 'arrow', x: 0, y: 0, start: { id: a }, end: { id: b }, strokeColor: color, ...(o.text ? { label: { text: o.text } } : {}) })
      continue
    }
    const from = a ? boxes.get(o.from) : byExisting.get(o.from)
    const to = b ? boxes.get(o.to) : byExisting.get(o.to)
    if (!from || !to) continue
    const f = center(from)
    const t = center(to)
    out.push({ type: 'arrow', x: f.x, y: f.y, points: [[0, 0], [t.x - f.x, t.y - f.y]], strokeColor: color })
  }
  return out
}

function center(b: { x: number; y: number; w?: number; h?: number; width?: number; height?: number }) {
  return { x: b.x + (b.w ?? b.width ?? 0) / 2, y: b.y + (b.h ?? b.height ?? 0) / 2 }
}
