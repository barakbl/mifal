import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { DownloadIcon, GlobeIcon, TriangleAlertIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { api, qk } from '@/lib/api/client'
import type { PublishCreated } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'

export const PUBLIC_WARNING = "Anything published is public on the repo's site, and stays in git history. Shots can show names, paths or data."

/** Saves the blob as a file through a temporary link. */
function saveBlob(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}

const CHOICE = 'min-h-11 w-full justify-start gap-2 whitespace-normal text-left'

export type PublishDialogProps = {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  description: string
  /** Prefix of the data-testids: `<id>-dialog`, `-warning`, `-site`, `-zip`, `-reason`, `-done`, `-zipped`, `-error`, `-close`. */
  testId: string
  onPublish: () => Promise<PublishCreated>
  onZip: () => Promise<{ blob: Blob; name: string }>
}

/** The shared publish dialog: the site (through the publish workflow) or a ZIP, with the public warning (docs/publish.md). */
export function PublishDialog({ open, onOpenChange, title, description, testId, onPublish, onZip }: PublishDialogProps) {
  const repo = useRepoId()
  const qc = useQueryClient()
  const settings = useQuery({ queryKey: qk.publishSettings(repo), queryFn: () => api.getPublishSettings(repo), enabled: open })
  const [done, setDone] = useState<PublishCreated | null>(null)
  const [zipped, setZipped] = useState(false)
  const publish = useMutation({
    mutationFn: onPublish,
    onSuccess: (created) => {
      setDone(created)
      void qc.invalidateQueries({ queryKey: ['repo', repo] })
    },
  })
  const zip = useMutation({
    mutationFn: async () => {
      const { blob, name } = await onZip()
      saveBlob(blob, name)
    },
    onSuccess: () => setZipped(true),
  })
  const busy = publish.isPending || zip.isPending
  const download = settings.data?.effective_mode === 'download'
  const loading = settings.isPending
  const siteBlock = loading ? 'Checking the publish settings…' : download ? (settings.data?.reason ?? 'The repo publishes by download only.') : null
  const error = publish.error ?? zip.error

  /** Closing forgets the last result, so a reopened dialog offers the choices again. */
  const close = (next: boolean) => {
    if (busy) return
    if (!next) {
      setDone(null)
      setZipped(false)
      publish.reset()
      zip.reset()
    }
    onOpenChange(next)
  }

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent className="max-w-[calc(100%-2rem)] sm:max-w-md" data-testid={`${testId}-dialog`}>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        <p className="flex items-start gap-2 rounded-lg bg-status-warn/10 px-3 py-2 text-sm text-status-warn-text" data-testid={`${testId}-warning`}>
          <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden />{PUBLIC_WARNING}
        </p>
        {done ? (
          <p role="status" className="text-sm" data-testid={`${testId}-done`}>
            Publishing to <code className="font-mono break-all">{done.target}</code> in issue #{done.issue}.
            {done.url && <> It will be at <a href={done.url} target="_blank" rel="noreferrer" className="break-all underline">{done.url}</a>.</>}
          </p>
        ) : (
          <div className="flex flex-col gap-2">
            <Button
              type="button" variant="outline" className={CHOICE} disabled={busy || loading || download}
              data-testid={`${testId}-site`} onClick={() => publish.mutate()}
            >
              <GlobeIcon aria-hidden />{publish.isPending ? 'Starting…' : 'Publish to the site'}
            </Button>
            {siteBlock && <p className="text-sm text-muted-foreground" data-testid={`${testId}-reason`}>{siteBlock}</p>}
            <Button type="button" variant="outline" className={CHOICE} disabled={busy} data-testid={`${testId}-zip`} onClick={() => zip.mutate()}>
              <DownloadIcon aria-hidden />{zip.isPending ? 'Building the ZIP…' : 'Download ZIP'}
            </Button>
            {zipped && <p role="status" className="text-sm text-muted-foreground" data-testid={`${testId}-zipped`}>The ZIP is downloaded.</p>}
          </div>
        )}
        {error && <p role="alert" className="text-sm break-words text-status-fail-text" data-testid={`${testId}-error`}>{error.message}</p>}
        <DialogFooter showCloseButton={false}>
          <Button type="button" variant="outline" className="min-h-11" disabled={busy} data-testid={`${testId}-close`} onClick={() => close(false)}>
            {done ? 'Close' : 'Cancel'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
