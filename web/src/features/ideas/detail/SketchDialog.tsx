import { useEffect, useRef } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { LazyWhiteboard, type WhiteboardHandle } from '@/components/whiteboard/LazyWhiteboard'
import type { SceneElement } from '@/components/whiteboard/whiteboard-model'
import { api, qk } from '@/lib/api/client'
import { useRepoId } from '@/lib/repo'
import { SECTION_BTN } from './touch'

/** How long after the last stroke the sketch is saved, and how often the page asks whether the AI is still drawing. */
export const SAVE_DELAY_MS = 800
export const POLL_MS = 1500

/** The whiteboard of one idea in a large modal (full screen on a phone). It opens with the saved scene, saves it a moment
 *  after each change (with a PNG thumbnail), and draws what the AI queues while it works (`drawing`). */
export function SketchDialog({ ideaId, onClose }: { ideaId: number; onClose: () => void }) {
  const repo = useRepoId()
  const qc = useQueryClient()
  const sketchKey = [...qk.idea(repo, ideaId), 'sketch'] as const
  const sketch = useQuery({
    queryKey: sketchKey,
    queryFn: () => api.getIdeaSketch(repo, ideaId),
    refetchInterval: (q) => (q.state.data?.drawing ? POLL_MS : false),
    refetchOnWindowFocus: false,
  })
  const handle = useRef<WhiteboardHandle | null>(null)
  const latest = useRef<SceneElement[] | null>(null)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const loaded = useRef<readonly object[] | undefined>(undefined)
  if (sketch.data && loaded.current === undefined) loaded.current = sketch.data.scene

  const save = useMutation({
    mutationFn: async (job: { scene: SceneElement[]; png: Promise<string | null> | null }) => {
      await api.saveIdeaSketch(repo, ideaId, job.scene, job.png ? await job.png : null)
    },
    onSettled: () => qc.invalidateQueries({ queryKey: qk.idea(repo, ideaId) }),
  })
  const stop = useMutation({
    mutationFn: () => api.stopIdeaDrawing(repo, ideaId),
    onSuccess: () => qc.invalidateQueries({ queryKey: sketchKey }),
  })

  useEffect(() => () => { if (timer.current) clearTimeout(timer.current) }, [])
  // closing saves what is pending now, while the board (and its PNG export) is still there
  const saveNow = () => {
    const scene = latest.current
    if (!scene) return
    latest.current = null
    // the PNG export starts here, synchronously, so it still has the board when the dialog is closing
    save.mutate({ scene, png: scene.length ? (handle.current?.exportPng() ?? null) : null })
  }
  const close = () => {
    if (timer.current) { clearTimeout(timer.current); timer.current = null }
    saveNow()
    onClose()
  }

  const changed = (elements: readonly SceneElement[]) => {
    latest.current = [...elements]
    if (timer.current) clearTimeout(timer.current)
    timer.current = setTimeout(() => { timer.current = null; saveNow() }, SAVE_DELAY_MS)
  }

  const data = sketch.data
  const botOps = data && data.ops_id > 0 ? { id: data.ops_id, ops: data.ops } : null
  return (
    <Dialog open onOpenChange={(o) => { if (!o) close() }}>
      <DialogContent
        showCloseButton
        data-testid="sketch-dialog"
        className="flex h-[85dvh] flex-col max-md:inset-0 max-md:top-0 max-md:left-0 max-md:h-dvh max-md:max-h-none max-md:w-screen max-md:max-w-none max-md:translate-x-0 max-md:translate-y-0 max-md:rounded-none max-md:[--dialog-close-top:calc(0.5rem+var(--safe-top))] max-md:[--dialog-close-right:calc(0.5rem+var(--safe-right))] max-md:pt-[calc(1rem+var(--safe-top))] max-md:pr-[calc(1rem+var(--safe-right))] max-md:pb-[calc(1rem+var(--safe-bottom))] max-md:pl-[calc(1rem+var(--safe-left))] sm:max-w-5xl"
      >
        <DialogTitle>Sketch</DialogTitle>
        <DialogDescription className="sr-only">A whiteboard for this idea. It saves by itself.</DialogDescription>
        {data?.drawing && (
          <div role="status" data-testid="ai-drawing" className="flex items-center gap-3 rounded-lg border border-violet-300 bg-violet-50 p-2 text-sm text-violet-950 dark:bg-violet-950/40 dark:text-violet-100">
            <span className="size-2 animate-pulse rounded-full bg-violet-500" aria-hidden />
            <span className="flex-1">Claude is drawing</span>
            <Button type="button" variant="outline" className={SECTION_BTN} disabled={stop.isPending} onClick={() => stop.mutate()}>Stop</Button>
          </div>
        )}
        {sketch.error ? (
          <p role="alert" className="text-sm text-destructive">Could not load the sketch: {sketch.error.message}</p>
        ) : !data ? (
          <p className="text-sm text-muted-foreground">Loading the sketch…</p>
        ) : (
          <div className="min-h-0 flex-1">
            <LazyWhiteboard onChange={changed} botOps={botOps} handleRef={handle} initialElements={loaded.current} />
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}
