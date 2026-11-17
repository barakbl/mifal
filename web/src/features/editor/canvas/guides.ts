export interface Box {
  x: number
  y: number
  width: number
  height: number
}
export interface Guide {
  axis: 'v' | 'h'
  pos: number
  from: number
  to: number
}

const THRESHOLD = 1.5

/**
 * Alignment guides between the moving selection's bounding box and every other node:
 * left/center/right edges for vertical lines, top/middle/bottom for horizontal ones.
 */
export function computeGuides(moving: Box[], others: Box[]): Guide[] {
  if (!moving.length || !others.length) return []
  const minX = Math.min(...moving.map((b) => b.x))
  const minY = Math.min(...moving.map((b) => b.y))
  const maxX = Math.max(...moving.map((b) => b.x + b.width))
  const maxY = Math.max(...moving.map((b) => b.y + b.height))
  const m: Box = { x: minX, y: minY, width: maxX - minX, height: maxY - minY }
  const guides: Guide[] = []
  const seen = new Set<string>()
  const add = (g: Guide) => {
    const k = `${g.axis}:${Math.round(g.pos * 2)}`
    if (seen.has(k)) {
      const ex = guides.find((x) => `${x.axis}:${Math.round(x.pos * 2)}` === k)!
      ex.from = Math.min(ex.from, g.from)
      ex.to = Math.max(ex.to, g.to)
    } else {
      seen.add(k)
      guides.push(g)
    }
  }
  const xs = (b: Box) => [b.x, b.x + b.width / 2, b.x + b.width]
  const ys = (b: Box) => [b.y, b.y + b.height / 2, b.y + b.height]
  for (const o of others) {
    for (const a of xs(m)) {
      for (const b of xs(o)) {
        if (Math.abs(a - b) <= THRESHOLD) {
          add({ axis: 'v', pos: b, from: Math.min(m.y, o.y) - 24, to: Math.max(m.y + m.height, o.y + o.height) + 24 })
        }
      }
    }
    for (const a of ys(m)) {
      for (const b of ys(o)) {
        if (Math.abs(a - b) <= THRESHOLD) {
          add({ axis: 'h', pos: b, from: Math.min(m.x, o.x) - 24, to: Math.max(m.x + m.width, o.x + o.width) + 24 })
        }
      }
    }
  }
  return guides
}
