import '@excalidraw/excalidraw/index.css'
import { useEffect, useRef, useState, type MutableRefObject } from 'react'
import { CaptureUpdateAction, convertToExcalidrawElements, Excalidraw, exportToBlob } from '@excalidraw/excalidraw'
import type { ExcalidrawImperativeAPI } from '@excalidraw/excalidraw/types'
import { useTheme } from 'next-themes'
import type { BoardOp } from '@/lib/api/types'
import { botOpsToSkeletons, MAX_B64, type SceneElement } from './whiteboard-model'

// the editor's fonts ship with the app (see vite.config.ts) so the board works offline
;(window as unknown as { EXCALIDRAW_ASSET_PATH?: string }).EXCALIDRAW_ASSET_PATH = '/excalidraw-assets/'

/** What the owner can ask of the board. */
export interface WhiteboardHandle {
  /** a PNG of the board as base64 (longest side at most 1024 px), or null when it is empty */
  exportPng: () => Promise<string | null>
}

export interface WhiteboardProps {
  /** called with the live (not deleted) elements whenever the scene changes */
  onChange: (elements: readonly SceneElement[]) => void
  /** shapes the bot draws: a new `id` applies `ops` once, as one undo step */
  botOps?: { id: number; ops: BoardOp[] } | null
  handleRef?: MutableRefObject<WhiteboardHandle | null>
  /** elements the board opens with (a saved sketch); read once, when the board mounts */
  initialElements?: readonly object[]
}

const SIDES = [1024, 768, 512] // longest side to try, largest first

/** The shared whiteboard (Excalidraw): pen, shapes, text, pictures, undo and redo, and a way for the bot to draw. */
export default function Whiteboard({ onChange, botOps, handleRef, initialElements }: WhiteboardProps) {
  const api = useRef<ExcalidrawImperativeAPI | null>(null)
  const applied = useRef(0)
  const lastSignature = useRef('')
  const { resolvedTheme } = useTheme()
  const [count, setCount] = useState(0)
  const box_ = useRef<HTMLDivElement>(null)
  const pendingScroll = useRef<readonly object[] | null>(null)
  const latestOps = useRef(botOps)
  useEffect(() => { latestOps.current = botOps })

  const apply = (batch: { id: number; ops: BoardOp[] }) => {
    const a = api.current
    if (!a || batch.id === applied.current) return
    applied.current = batch.id
    const current = a.getSceneElements()
    const added = convertToExcalidrawElements(botOpsToSkeletons(batch.ops, current as unknown as SceneElement[], `bot${batch.id}`) as never)
    if (!added.length) return
    a.updateScene({ elements: [...current, ...added], captureUpdate: CaptureUpdateAction.IMMEDIATELY })
    pendingScroll.current = added as unknown as readonly object[]
    flushScroll()
  }

  // a hidden board (display none) has no size: wait until it is shown before fitting the view to the new shapes
  const flushScroll = () => {
    const a = api.current
    const box = box_.current
    const target = pendingScroll.current
    if (!a || !box || !target || box.offsetWidth === 0 || box.offsetHeight === 0) return
    pendingScroll.current = null
    const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
    a.scrollToContent(target as never, { fitToViewport: true, viewportZoomFactor: 0.8, animate: !reduce })
  }

  useEffect(() => {
    const box = box_.current
    if (!box || typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(() => flushScroll())
    ro.observe(box)
    return () => ro.disconnect()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    if (botOps) apply(botOps)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [botOps])

  useEffect(() => {
    if (!handleRef) return
    handleRef.current = {
      exportPng: async () => {
        const a = api.current
        const elements = a?.getSceneElements().filter((e) => !e.isDeleted) ?? []
        if (!a || !elements.length) return null
        // a dense scene or a pasted photo can be big: retry smaller until it fits what the server accepts
        for (const side of SIDES) {
          const blob = await exportToBlob({
            elements, files: a.getFiles(), mimeType: 'image/png',
            appState: { exportBackground: true, exportWithDarkMode: false, viewBackgroundColor: '#ffffff' },
            getDimensions: (w: number, h: number) => {
              const scale = Math.min(1, side / Math.max(w, h))
              return { width: Math.round(w * scale), height: Math.round(h * scale), scale }
            },
          })
          const b64 = await blobToBase64(blob)
          if (b64.length <= MAX_B64) return b64
        }
        return null
      },
    }
    return () => { handleRef.current = null }
  }, [handleRef])

  return (
    <div ref={box_} className="h-full min-h-72 w-full" data-testid="whiteboard" data-count={count}>
      <Excalidraw
        excalidrawAPI={(a) => {
          api.current = a
          // ops that were there when the board mounted: apply once the editor has set its scene up (an update sent
          // from inside this callback is lost)
          requestAnimationFrame(() => { if (latestOps.current) apply(latestOps.current) })
        }}
        theme={resolvedTheme === 'dark' ? 'dark' : 'light'}
        initialData={initialElements?.length ? ({ elements: initialElements } as never) : undefined}
        onChange={(els) => {
          const live = els.filter((e) => !e.isDeleted)
          // Excalidraw also reports pointer and view changes: pass on only real changes to the elements
          const signature = live.map((e) => `${e.id}:${e.version}`).join()
          if (signature === lastSignature.current) return
          lastSignature.current = signature
          setCount(live.length)
          onChange(live as unknown as SceneElement[])
        }}
        UIOptions={{
          canvasActions: {
            loadScene: false, export: false, saveToActiveFile: false, saveAsImage: false, toggleTheme: false,
          },
        }}
        autoFocus={false}
      />
    </div>
  )
}

function blobToBase64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result).split(',', 2)[1] ?? '')
    reader.onerror = () => reject(reader.error ?? new Error('could not read the board image'))
    reader.readAsDataURL(blob)
  })
}
