// The first-run tour (#950): a dim backdrop, a ring around the part being explained and a card with Back / Next / Skip.
// A "Tour" button in the header starts it; it is highlighted until the tour was finished or skipped once.
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { CompassIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { TOUR } from './tourSteps'

export function TourButton({ highlighted, onClick }: { highlighted: boolean; onClick: () => void }) {
  return (
    <Button
      variant="outline" className={cn('relative max-md:h-11', highlighted && 'ring-2 ring-brand')} data-testid="tour-button" data-highlighted={highlighted} onClick={onClick}
    >
      <CompassIcon /> Tour
      {highlighted && <span data-testid="tour-dot" aria-label="New: take the tour" className="absolute -right-1 -top-1 size-2.5 rounded-full bg-brand" />}
    </Button>
  )
}

interface Box { top: number; left: number; width: number; height: number }

function targetOf(id: string): HTMLElement | null {
  for (const el of document.querySelectorAll<HTMLElement>(`[data-tour="${id}"]`)) {
    if (el.getBoundingClientRect().width > 0) return el
  }
  return null
}

export function Tour({ open, onClose }: { open: boolean; onClose: (how: 'done' | 'skipped') => void }) {
  const [n, setN] = useState(0)
  const [box, setBox] = useState<Box | null>(null)
  const card = useRef<HTMLDivElement>(null)
  const step = TOUR[n]
  const last = n === TOUR.length - 1
  useEffect(() => { if (open) setN(0) }, [open])
  // find the part, bring it into view and follow it when the window changes
  useLayoutEffect(() => {
    if (!open) return
    const measure = () => {
      const el = targetOf(step.id)
      if (!el) { setBox(null); return }
      const r = el.getBoundingClientRect()
      setBox({ top: r.top, left: r.left, width: r.width, height: r.height })
    }
    targetOf(step.id)?.scrollIntoView?.({ block: 'center' })
    measure()
    window.addEventListener('resize', measure)
    window.addEventListener('scroll', measure, true)
    return () => { window.removeEventListener('resize', measure); window.removeEventListener('scroll', measure, true) }
  }, [open, step.id])
  // focus the card on each step; Escape skips; Tab stays inside the card
  useEffect(() => {
    if (!open) return
    card.current?.querySelector<HTMLElement>('[data-tour-primary]')?.focus()
  }, [open, n])
  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') { e.preventDefault(); onClose('skipped'); return }
      if (e.key !== 'Tab' || !card.current) return
      const items = [...card.current.querySelectorAll<HTMLElement>('button')]
      if (items.length === 0) return
      const first = items[0]
      const lastEl = items[items.length - 1]
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); lastEl.focus() }
      else if (!e.shiftKey && document.activeElement === lastEl) { e.preventDefault(); first.focus() }
      else if (!card.current.contains(document.activeElement)) { e.preventDefault(); first.focus() }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [open, onClose])
  if (!open) return null
  const phone = window.matchMedia?.('(max-width: 767px)').matches ?? false
  const pad = 6
  // desktop: below the part when there is room, else above; always inside the window. Phone: a card at the bottom.
  const cardStyle: React.CSSProperties = phone || !box ? {} : (() => {
    const w = 340
    const below = box.top + box.height + 12 + 190 < window.innerHeight
    return {
      top: below ? box.top + box.height + 12 : Math.max(8, box.top - 12 - 190),
      left: Math.min(Math.max(8, box.left), Math.max(8, window.innerWidth - w - 8)),
    }
  })()
  return (
    <div data-testid="tour" className="fixed inset-0 z-[100]">
      <div aria-hidden className={cn('absolute inset-0', !box && 'bg-black/50')} onClick={() => onClose('skipped')} />
      {box && (
        <div
          aria-hidden data-testid="tour-ring" className="pointer-events-none absolute rounded-xl ring-2 ring-brand shadow-[0_0_0_9999px_rgba(0,0,0,0.5)]"
          style={{ top: box.top - pad, left: box.left - pad, width: box.width + pad * 2, height: box.height + pad * 2 }}
        />
      )}
      <div
        ref={card} role="dialog" aria-modal="true" aria-labelledby="tour-title" aria-describedby="tour-text" data-testid="tour-card"
        className={cn(
          'absolute w-[340px] max-w-[calc(100vw-1rem)] space-y-2.5 rounded-xl border bg-popover p-4 text-popover-foreground shadow-xl',
          (phone || !box) && 'inset-x-2 bottom-2 w-auto max-w-none md:inset-auto md:left-1/2 md:top-1/3 md:w-[340px] md:-translate-x-1/2',
        )}
        style={cardStyle}
      >
        <div className="flex items-center justify-between">
          <span className="text-xs text-muted-foreground" data-testid="tour-count">{n + 1} of {TOUR.length}</span>
          <div className="flex gap-1" aria-hidden>
            {TOUR.map((t, i) => <i key={t.id} className={cn('size-1.5 rounded-full', i === n ? 'bg-brand' : 'bg-muted-foreground/30')} />)}
          </div>
        </div>
        <h2 id="tour-title" className="text-base font-semibold" data-testid="tour-title">{step.title}</h2>
        <p id="tour-text" className="text-sm text-muted-foreground">{step.text}</p>
        <div className="flex items-center justify-between gap-2">
          <Button variant="ghost" size="sm" className="max-md:h-11" data-testid="tour-skip" onClick={() => onClose('skipped')}>Skip tour</Button>
          <div className="flex gap-2">
            {n > 0 && <Button variant="outline" size="sm" className="max-md:h-11" data-testid="tour-back" onClick={() => setN(n - 1)}>Back</Button>}
            {last
              ? <Button size="sm" className="max-md:h-11" data-testid="tour-done" data-tour-primary onClick={() => onClose('done')}>Done</Button>
              : <Button size="sm" className="max-md:h-11" data-testid="tour-next" data-tour-primary onClick={() => setN(n + 1)}>Next</Button>}
          </div>
        </div>
      </div>
    </div>
  )
}
