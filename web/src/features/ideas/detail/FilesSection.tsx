import { useRef, useState } from 'react'
import { FileIcon, TrashIcon, UploadIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { api } from '@/lib/api/client'
import type { Idea } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { useDeleteFile, useUploadFile } from '../hooks'
import { ImageLightbox } from './ImageLightbox'
import { MAX_FILE_BYTES, mb, SECTION_BTN, tooLarge } from './touch'

/** Files of the idea: a drop zone on a desktop, an Upload button everywhere; images open in a preview. A file over the
 *  limit is refused in the page with the reason; the server checks it too (413). */
export function FilesSection({ idea, className }: { idea: Idea; className?: string }) {
  const repo = useRepoId()
  const upload = useUploadFile(idea.id)
  const remove = useDeleteFile(idea.id)
  const input = useRef<HTMLInputElement>(null)
  const [error, setError] = useState<string | null>(null)
  const [over, setOver] = useState(false)
  const [preview, setPreview] = useState<{ src: string; name: string } | null>(null)
  const files = idea.files ?? []

  const send = (list: FileList | File[]) => {
    setError(null)
    for (const file of Array.from(list)) {
      if (file.size > MAX_FILE_BYTES) { setError(`${file.name}: ${tooLarge(file.size)}`); continue }
      upload.mutate(file, { onError: (e) => setError(`${file.name}: ${e.message}`) })
    }
  }

  return (
    <section data-testid="idea-files" aria-labelledby="files-h" className={className}>
      <h2 id="files-h" className="mb-2 text-base font-semibold">Files <span className="text-sm font-normal text-muted-foreground">{files.length}</span></h2>
      <div
        data-testid="drop-zone"
        onDragOver={(e) => { e.preventDefault(); setOver(true) }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); send(e.dataTransfer.files) }}
        className={cn('flex flex-col items-start gap-2 rounded-xl border border-dashed p-3 md:items-center md:p-6 md:text-center', over && 'border-foreground bg-muted')}
      >
        <p className="text-sm text-muted-foreground max-md:hidden">Drop files here, up to {mb(MAX_FILE_BYTES)} each</p>
        <input ref={input} type="file" multiple className="sr-only" tabIndex={-1} aria-label="Choose files" data-testid="file-input" onChange={(e) => { if (e.target.files) send(e.target.files); e.target.value = '' }} />
        <Button type="button" variant="outline" className={SECTION_BTN} disabled={upload.isPending} onClick={() => input.current?.click()}>
          <UploadIcon aria-hidden />{upload.isPending ? 'Uploading…' : 'Upload a file'}
        </Button>
        <p className="text-xs text-muted-foreground md:hidden">Up to {mb(MAX_FILE_BYTES)} each</p>
      </div>
      {error && <p role="alert" data-testid="upload-error" className="mt-2 rounded-lg border border-destructive/40 bg-destructive/10 p-2 text-sm text-destructive">{error}</p>}
      {files.length > 0 && (
        <ul className="mt-2 flex flex-col gap-2">
          {files.map((f) => {
            const src = api.ideaFileUrl(repo, idea.id, f.id)
            return (
              <li key={f.id} className="flex items-center gap-2 rounded-lg border bg-card p-2 text-sm">
                {f.is_image ? (
                  <button type="button" aria-label={`Preview ${f.name}`} onClick={() => setPreview({ src, name: f.name })} className="size-11 shrink-0 overflow-hidden rounded-md border outline-offset-2">
                    <img src={src} alt="" className="size-full object-cover" />
                  </button>
                ) : <FileIcon className="size-5 shrink-0 text-muted-foreground" aria-hidden />}
                <span className="min-w-0 flex-1">
                  {f.is_image ? <span className="block truncate">{f.name}</span> : <a href={src} download={f.name} className="block truncate underline underline-offset-2">{f.name}</a>}
                  <span className="text-xs text-muted-foreground">{mb(f.size)}</span>
                </span>
                <Button type="button" variant="ghost" className="size-11 md:size-9" aria-label={`Remove ${f.name}`} disabled={remove.isPending} onClick={() => remove.mutate(f.id)}><TrashIcon aria-hidden /></Button>
              </li>
            )
          })}
        </ul>
      )}
      {preview && <ImageLightbox src={preview.src} name={preview.name} onClose={() => setPreview(null)} />}
    </section>
  )
}
