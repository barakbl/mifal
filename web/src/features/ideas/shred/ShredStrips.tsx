import { useEffect, type CSSProperties } from 'react'
import type { Idea } from '@/lib/api/types'
import { NoteFace } from '../Note'
import { noteColor, tilt } from '../lib'

export const STRIPS = 8
export const STRIPS_MS = 1000

export interface Fx { key: number; idea: Idea; rect: { left: number; top: number; width: number; height: number } }

/** The note cut into vertical strips that fall for about a second. It is drawn fixed at the note's last place (so the column's
 *  scroll does not clip it), is not read by a screen reader and takes no click. The page does not render it for reduced motion. */
export function ShredStrips({ fx, onDone }: { fx: Fx; onDone: (key: number) => void }) {
  useEffect(() => {
    const t = setTimeout(() => onDone(fx.key), STRIPS_MS + 400)
    return () => clearTimeout(t)
  }, [fx.key, onDone])
  const { idea, rect } = fx
  return (
    <div
      data-testid="shred-strips"
      aria-hidden="true"
      className="shred-layer"
      style={{ left: rect.left, top: rect.top, width: rect.width, height: rect.height }}
    >
      {Array.from({ length: STRIPS }, (_, i) => {
        const from = (i / STRIPS) * 100
        const to = 100 - ((i + 1) / STRIPS) * 100
        return (
          <div
            key={i}
            data-color={noteColor(idea.tags)}
            className="note paper shred-strip"
            style={{
              '--tilt': `${tilt(idea.id)}deg`,
              '--rot': `${(i % 2 ? 1 : -1) * (6 + ((i * 7) % 9))}deg`,
              '--dx': `${(i - STRIPS / 2) * 3}px`,
              '--delay': `${i * 45}ms`,
              transformOrigin: `${((i + 0.5) / STRIPS) * 100}% 50%`, // each strip turns around its own middle
              clipPath: `inset(0 ${to}% 0 ${from}%)`,
            } as CSSProperties}
          >
            <NoteFace idea={idea} />
          </div>
        )
      })}
    </div>
  )
}
