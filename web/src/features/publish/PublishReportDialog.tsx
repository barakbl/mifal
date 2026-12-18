import { useId, useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { DownloadIcon, GlobeIcon, LoaderCircleIcon } from 'lucide-react'
import { toast } from 'sonner'
import { ResponsiveModal } from '@/components/responsive-modal'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { api, qk } from '@/lib/api/client'
import type { PublishCreated } from '@/lib/api/types'
import { defaultReportTitle, previewLines } from './reportText'

function ReportForm({ repo, markdown, onClose }: { repo: string; markdown: string; onClose: () => void }) {
  const uid = useId()
  const [title, setTitle] = useState(() => defaultReportTitle(markdown))
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState<PublishCreated | null>(null)
  const settings = useQuery({ queryKey: qk.publishSettings(repo), queryFn: () => api.getPublishSettings(repo) })
  const site = settings.data?.effective_mode === 'site'
  const cleanTitle = title.trim()

  const publish = useMutation({
    mutationFn: () => api.publishReport(repo, cleanTitle, markdown),
    onSuccess: (res) => { setDone(res); toast.success('Publishing the page') },
    onError: (e: Error) => setError(e.message),
  })
  const download = useMutation({
    mutationFn: () => api.downloadReport(repo, cleanTitle, markdown),
    onSuccess: ({ blob, filename }) => {
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = filename
      document.body.appendChild(a)
      a.click()
      a.remove()
      URL.revokeObjectURL(url)
      onClose()
    },
    onError: (e: Error) => setError(e.message),
  })
  const busy = publish.isPending || download.isPending

  if (done) {
    return (
      <div className="grid grid-cols-1 gap-4" data-testid="report-done">
        <p className="text-sm">
          Publishing <code className="break-all font-mono text-[13px]">{done.target}</code> as ticket #{done.issue}.
          {done.url && <> It will be at <a href={done.url} target="_blank" rel="noreferrer" className="break-all underline underline-offset-2">{done.url}</a> once it is merged.</>}
        </p>
        <Button type="button" className="max-md:h-11" onClick={onClose}>Close</Button>
      </div>
    )
  }

  return (
    <form noValidate className="grid min-w-0 grid-cols-1 gap-4" data-testid="report-form" onSubmit={(e) => e.preventDefault()}>
      <div className="grid grid-cols-1 gap-1.5">
        <label htmlFor={`${uid}-title`} className="text-sm font-medium">Title</label>
        <Input id={`${uid}-title`} data-testid="report-title" value={title} maxLength={200} autoComplete="off" onChange={(e) => setTitle(e.target.value)} className="h-11 text-[15px] md:h-9 md:text-sm" />
      </div>
      <div className="grid grid-cols-1 gap-1.5">
        <p className="text-sm font-medium">The first lines of the page</p>
        <pre data-testid="report-preview" className="max-h-40 min-w-0 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-muted p-3 text-xs">{previewLines(markdown)}</pre>
        <p className="text-xs text-muted-foreground">Publishing makes the whole message public. The publish guard scans it for secrets, but read it first.</p>
      </div>
      {settings.isError && <p role="alert" className="text-sm text-status-fail-text">Could not read the publish settings.</p>}
      {settings.data && !site && <p data-testid="report-reason" className="text-sm text-muted-foreground">{settings.data.reason}</p>}
      {error && <p role="alert" className="break-words rounded-lg border border-status-fail/30 bg-status-fail/8 p-3 text-sm text-status-fail-text">{error}</p>}
      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button type="button" variant="outline" data-testid="report-download" className="max-md:h-11" disabled={!cleanTitle || busy} onClick={() => { setError(null); download.mutate() }}>
          {download.isPending ? <LoaderCircleIcon className="animate-spin" /> : <DownloadIcon />} Download HTML
        </Button>
        <Button type="button" data-testid="report-publish" className="max-md:h-11" disabled={!cleanTitle || !site || busy} onClick={() => { setError(null); publish.mutate() }}>
          {publish.isPending ? <LoaderCircleIcon className="animate-spin" /> : <GlobeIcon />} Publish to the site
        </Button>
      </div>
    </form>
  )
}

export function PublishReportDialog({ repo, markdown, open, onOpenChange }: { repo: string; markdown: string; open: boolean; onOpenChange: (open: boolean) => void }) {
  return (
    <ResponsiveModal open={open} onOpenChange={onOpenChange} title="Publish as page" description="One HTML page made from this message, with no script and no network.">
      {open && <ReportForm repo={repo} markdown={markdown} onClose={() => onOpenChange(false)} />}
    </ResponsiveModal>
  )
}
