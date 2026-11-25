import '@excalidraw/excalidraw/index.css'
import { useEffect, useRef, useState, type MutableRefObject } from 'react'
import { CaptureUpdateAction, convertToExcalidrawElements, Excalidraw, exportToBlob } from '@excalidraw/excalidraw'
import type { ExcalidrawImperativeAPI } from '@excalidraw/excalidraw/types'
import { useTheme } from 'next-themes'
import type { BoardOp } from '@/lib/api/types'
import { botOpsToSkeletons, type SceneElement } from './whiteboard-model'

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
}

const MAX_SIDE = 1024

/** The shared whiteboard (Excalidraw): pen, shapes, text, pictures, undo and redo, and a way for the bot to draw. */
export default function Whiteboard({ onChange, botOps, handleRef }: WhiteboardProps) {
  const api = useRef<ExcalidrawImperativeAPI | null>(null)
  const applied = useRef(0)
  const lastSignature = useRef('')
  const { resolvedTheme } = useTheme()
  const [count, setCount] = useState(0)

  const apply = (batch: { id: number; ops: BoardOp[] }) => {
    const a = api.current
    if (!a || batch.id === applied.current) return
    applied.current = batch.id
    const current = a.getSceneElements()
    const added = convertToExcalidrawElements(botOpsToSkeletons(batch.ops, current as unknown as SceneElement[], `bot${batch.id}`) as never)
    if (!added.length) return
    a.updateScene({ elements: [...current, ...added], captureUpdate: CaptureUpdateAction.IMMEDIATELY })
    a.scrollToContent(added, { fitToViewport: true, viewportZoomFactor: 0.8, animate: true })
  }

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
        const blob = await exportToBlob({
          elements, files: a.getFiles(), mimeType: 'image/png',
          appState: { exportBackground: true, exportWithDarkMode: false, viewBackgroundColor: '#ffffff' },
          getDimensions: (w: number, h: number) => {
            const scale = Math.min(1, MAX_SIDE / Math.max(w, h))
            return { width: Math.round(w * scale), height: Math.round(h * scale), scale }
          },
        })
        return await blobToBase64(blob)
      },
    }
    return () => { handleRef.current = null }
  }, [handleRef])

  return (
    <div className="h-full min-h-72 w-full" data-testid="whiteboard" data-count={count}>
      <Excalidraw
        excalidrawAPI={(a) => {
          api.current = a
          if (botOps) apply(botOps)
        }}
        theme={resolvedTheme === 'dark' ? 'dark' : 'light'}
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
