import { lazy, Suspense, useRef, useState } from 'react'
import { FileIcon, PencilIcon, UploadIcon, XIcon } from 'lucide-react'
import { api } from '@/lib/api/client'
import type { Idea } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { useDeleteFile, useUploadFile } from '../hooks'
import { Card } from './Card'
import { ImageLightbox } from './ImageLightbox'
import { MAX_FILE_BYTES, mb, tooLarge } from './touch'

const SketchDialog = lazy(() => import('./SketchDialog').then((m) => ({ default: m.SketchDialog })))

/** Files and sketch in one card: picture tiles, a sketch tile (opens the whiteboard), other files as lines and one drop zone
 *  with progress. A file over the limit is refused in the page with the reason; the server checks it too (413). */
export function FilesSection({ idea, className }: { idea: Idea; className?: string }) {
  const repo = useRepoId()
  const upload = useUploadFile(idea.id)
  const remove = useDeleteFile(idea.id)
  const input = useRef<HTMLInputElement>(null)
  const [error, setError] = useState<string | null>(null)
  const [over, setOver] = useState(false)
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null)
  const [preview, setPreview] = useState<{ src: string; name: string } | null>(null)
  const [sketch, setSketch] = useState(false)
  const files = idea.files ?? []
  const images = files.filter((f) => f.is_image)
  const others = files.filter((f) => !f.is_image)

  const send = async (list: FileList | File[]) => {
    setError(null)
    const all = Array.from(list)
    const ok = all.filter((file) => {
      if (file.size > MAX_FILE_BYTES) { setError(`${file.name}: ${tooLarge(file.size)}`); return false }
      return true
    })
    if (ok.length === 0) return
    setProgress({ done: 0, total: ok.length })
    for (const file of ok) {
      try { await upload.mutateAsync(file) } catch (e) { setError(`${file.name}: ${(e as Error).message}`) }
      setProgress((p) => (p ? { ...p, done: p.done + 1 } : p))
    }
    setProgress(null)
  }
  const tile = 'flex w-[9.25rem] flex-col overflow-hidden rounded-lg border bg-background text-left text-xs'
  const sketchTile = (
    <button type="button" data-testid="sketch-tile" aria-label={idea.has_sketch ? 'Open the sketch' : 'Open whiteboard'} onClick={() => setSketch(true)} className={cn(tile, 'outline-offset-2 hover:bg-muted/50', !idea.has_sketch && 'border-dashed')}>
      {idea.has_sketch
        ? <img src={`${api.ideaSketchUrl(repo, idea.id)}?v=${encodeURIComponent(idea.updated_at)}`} alt="Sketch of the idea" className="h-20 w-full bg-white object-contain" />
        : <span className="flex h-20 items-center justify-center bg-muted/50"><PencilIcon className="size-5 text-muted-foreground" aria-hidden /></span>}
      <span className="flex min-h-9 items-center gap-1.5 px-2 py-1.5">{idea.has_sketch ? <><PencilIcon className="size-3" aria-hidden />Sketch</> : 'Open whiteboard'}</span>
    </button>
  )

  return (
    <Card testId="idea-files" id="files-h" title="Files and sketch" sub="stored on this machine" className={className}>
      <ul className="flex flex-wrap gap-3">
        {images.map((f) => {
          const src = api.ideaFileUrl(repo, idea.id, f.id)
          return (
            <li key={f.id} data-testid="file-tile" className="group relative">
              <button type="button" aria-label={`Preview ${f.name}`} onClick={() => setPreview({ src, name: f.name })} className={cn(tile, 'outline-offset-2')}>
                <img src={src} alt="" className="h-20 w-full object-cover" />
                <span className="truncate px-2 py-1.5">{f.name}</span>
              </button>
              <button type="button" aria-label={`Remove ${f.name}`} disabled={remove.isPending} onClick={() => remove.mutate(f.id)} className="absolute top-1 right-1 inline-flex size-7 items-center justify-center rounded-full bg-background/90 shadow-xs outline-offset-2 hover:bg-background max-md:size-11 md:opacity-0 md:group-focus-within:opacity-100 md:group-hover:opacity-100">
                <XIcon className="size-3.5" aria-hidden />
              </button>
            </li>
          )
        })}
        <li>{sketchTile}</li>
      </ul>
      {others.length > 0 && (
        <ul className="mt-3 flex flex-col gap-1">
          {others.map((f) => (
            <li key={f.id} className="flex min-h-11 items-center gap-2 text-sm md:min-h-8">
              <FileIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden />
              <a href={api.ideaFileUrl(repo, idea.id, f.id)} download={f.name} className="min-w-0 truncate underline-offset-2 hover:underline">{f.name}</a>
              <span className="shrink-0 text-xs text-muted-foreground">{mb(f.size)}</span>
              <button type="button" aria-label={`Remove ${f.name}`} disabled={remove.isPending} onClick={() => remove.mutate(f.id)} className="ml-auto inline-flex size-8 shrink-0 items-center justify-center rounded-md text-muted-foreground outline-offset-2 hover:bg-muted hover:text-foreground max-md:size-11"><XIcon className="size-4" aria-hidden /></button>
            </li>
          ))}
        </ul>
      )}
      <div
        data-testid="drop-zone"
        onDragOver={(e) => { e.preventDefault(); setOver(true) }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); void send(e.dataTransfer.files) }}
        className={cn('relative mt-3 rounded-xl border border-dashed text-center', over && 'border-foreground bg-muted')}
      >
        <input ref={input} type="file" multiple className="sr-only" tabIndex={-1} aria-label="Choose files" data-testid="file-input" onChange={(e) => { if (e.target.files) void send(e.target.files); e.target.value = '' }} />
        <button type="button" disabled={progress !== null} onClick={() => input.current?.click()} className="flex min-h-11 w-full items-center justify-center gap-2 rounded-xl px-3 py-4 text-sm text-muted-foreground outline-offset-2 hover:bg-muted/40">
          <UploadIcon className="size-4 shrink-0" aria-hidden />
          <span><strong className="font-semibold text-foreground">Drop images or files</strong>, or click to attach · up to {mb(MAX_FILE_BYTES)} each</span>
        </button>
        {progress && (
          <div role="progressbar" aria-label="Uploading" aria-valuemin={0} aria-valuemax={progress.total} aria-valuenow={progress.done} className="absolute inset-x-3 bottom-1.5 h-1 overflow-hidden rounded-full bg-muted">
            <div className="h-full bg-blue-600 transition-[width]" style={{ width: `${Math.max(8, (progress.done / progress.total) * 100)}%` }} />
          </div>
        )}
      </div>
      {progress && <p role="status" className="mt-1 text-xs text-muted-foreground">Uploading {Math.min(progress.done + 1, progress.total)} of {progress.total}…</p>}
      {error && <p role="alert" data-testid="upload-error" className="mt-2 rounded-lg border border-destructive/40 bg-destructive/10 p-2 text-sm text-destructive">{error}</p>}
      {preview && <ImageLightbox src={preview.src} name={preview.name} onClose={() => setPreview(null)} />}
      {sketch && <Suspense fallback={null}><SketchDialog ideaId={idea.id} onClose={() => setSketch(false)} /></Suspense>}
    </Card>
  )
}
