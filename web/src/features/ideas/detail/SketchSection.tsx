import { lazy, Suspense, useState } from 'react'
import { PencilRulerIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { api } from '@/lib/api/client'
import type { Idea } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'
import { SECTION_BTN } from './touch'

const SketchDialog = lazy(() => import('./SketchDialog').then((m) => ({ default: m.SketchDialog })))

/** The sketch of the idea: its thumbnail and a button that opens the whiteboard. */
export function SketchSection({ idea, className }: { idea: Idea; className?: string }) {
  const repo = useRepoId()
  const [open, setOpen] = useState(false)
  return (
    <section data-testid="idea-sketch" aria-labelledby="sketch-h" className={className}>
      <h2 id="sketch-h" className="mb-2 text-base font-semibold">Sketch</h2>
      {idea.has_sketch ? (
        <button type="button" aria-label="Open the sketch" onClick={() => setOpen(true)} className="block w-full overflow-hidden rounded-xl border bg-white outline-offset-2">
          <img src={`${api.ideaSketchUrl(repo, idea.id)}?v=${encodeURIComponent(idea.updated_at)}`} alt="Sketch of the idea" className="max-h-56 w-full object-contain" />
        </button>
      ) : (
        <p className="rounded-lg border border-dashed p-3 text-sm text-muted-foreground">No sketch yet. Draw a flow or a layout; Claude can add shapes to it too.</p>
      )}
      <Button type="button" variant="outline" className={`${SECTION_BTN} mt-2`} onClick={() => setOpen(true)}>
        <PencilRulerIcon aria-hidden />{idea.has_sketch ? 'Open whiteboard' : 'Draw a sketch'}
      </Button>
      {open && <Suspense fallback={null}><SketchDialog ideaId={idea.id} onClose={() => setOpen(false)} /></Suspense>}
    </section>
  )
}
