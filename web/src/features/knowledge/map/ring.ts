export interface Dim { w: number; h: number }
export interface Point { x: number; y: number }

/** how far a rectangle reaches from its centre along a direction */
const reach = (w: number, h: number, a: number) => Math.min(w / 2 / (Math.abs(Math.cos(a)) || 1e-9), h / 2 / (Math.abs(Math.sin(a)) || 1e-9))

/** The centres of rectangles on a ring around the origin (a `hub` rectangle sits in the middle): the nearest ring that
 *  clears the hub, then pushed out until no two rectangles touch. */
export function placeOnRing(dims: Dim[], gap: number, hub?: Dim): Point[] {
  const k = dims.length
  const angles = dims.map((_, i) => -Math.PI / 2 + (2 * Math.PI * i) / k)
  let ring = 0
  dims.forEach((d, i) => { ring = Math.max(ring, (hub ? reach(hub.w, hub.h, angles[i]) : 0) + reach(d.w, d.h, angles[i]) + gap) })
  const centres = (r: number): Point[] => dims.map((_, i) => (k === 1 ? { x: r, y: 0 } : { x: Math.cos(angles[i]) * r, y: Math.sin(angles[i]) * r }))
  const clear = (r: number) => {
    const c = centres(r)
    const rects = dims.map((d, i) => ({ x: c[i].x - d.w / 2 - gap / 2, y: c[i].y - d.h / 2 - gap / 2, w: d.w + gap, h: d.h + gap }))
    if (hub) rects.push({ x: -hub.w / 2 - gap / 2, y: -hub.h / 2 - gap / 2, w: hub.w + gap, h: hub.h + gap })
    return rects.every((a, i) => rects.every((b, j) => i >= j || a.x + a.w <= b.x || b.x + b.w <= a.x || a.y + a.h <= b.y || b.y + b.h <= a.y))
  }
  for (let i = 0; i < 200 && !clear(ring); i++) ring *= 1.05
  return centres(ring)
}
