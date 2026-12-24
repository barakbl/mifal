// "Publish" (docs/design-studio.md, "Published demos"): one version of the demo to the site (anyone with the link can open it) or as a ZIP.
// A bottom sheet on a phone. "Publish to the site" is off, with the reason, when the repo's effective mode is `download`.
import { DownloadIcon, GlobeIcon, Loader2Icon, TriangleAlertIcon } from 'lucide-react'
import { useEffect, useState } from 'react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { useDesign, useDownloadZip, usePublished, usePublishSettings, usePublishSite, publishedOf } from './hooks'
import { PublishStatus } from './PublishStatus'
import { optionLabel } from './options'
import { sortVersions, VERSION_SELECT_CLASS } from './versions'

const errorText = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback)

export const PUBLIC_WARNING = 'Anyone with the link can open it.'

export function PublishDialog({ open, onOpenChange, number, option, version }: {
  open: boolean; onOpenChange: (o: boolean) => void; number: number
  /** the option and version shown now: the dialog starts with them */
  option: string; version: string
}) {
  const [opt, setOpt] = useState(option)
  const [ver, setVer] = useState(version)
  useEffect(() => { if (open) { setOpt(option); setVer(version) } }, [open, option, version])

  const design = useDesign(number, open)
  const settings = usePublishSettings(open)
  const published = usePublished(number, open)
  const site = usePublishSite(number)
  const zip = useDownloadZip(number)

  const options = (design.data?.options ?? []).filter((o) => o.versions.length > 0)
  const versions = sortVersions(options.find((o) => o.id === opt)?.versions ?? []).reverse()
  const chosen = versions.includes(ver) ? ver : versions[0]
  const entry = publishedOf(published.data?.published, opt, chosen ?? '')
  const folder = published.data?.folder_url ?? null
  const url = entry?.url ?? (folder && chosen ? `${folder}${opt}/${chosen.replace(/^v/, '')}/` : null)
  const download = settings.data?.effective_mode === 'download'
  const busy = site.isPending || entry?.state === 'publishing' || entry?.removing === true
  const loading = design.isPending || settings.isPending
  const error = design.isError ? errorText(design.error, 'Could not load the design') : settings.isError ? errorText(settings.error, 'Could not load the publish settings') : null

  const pickOption = (id: string) => {
    setOpt(id)
    const vs = sortVersions(options.find((o) => o.id === id)?.versions ?? [])
    setVer(vs.includes(ver) ? ver : vs[vs.length - 1] ?? '')
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        data-testid="publish-dialog"
        className="max-md:top-auto max-md:bottom-0 max-md:left-0 max-md:w-full max-md:max-h-[90dvh] max-md:max-w-none max-md:translate-x-0 max-md:translate-y-0 max-md:overflow-y-auto max-md:rounded-b-none max-md:rounded-t-2xl max-md:pb-[max(1rem,var(--safe-bottom))] sm:max-w-md"
      >
        <DialogHeader>
          <DialogTitle>Publish a demo version</DialogTitle>
          <DialogDescription>Let testers play with a version before the design is finished. Every published version stays until you unpublish it.</DialogDescription>
        </DialogHeader>
        {loading ? (
          <div data-testid="publish-loading" role="status" aria-busy="true" className="flex items-center gap-2 py-6 text-sm text-muted-foreground">
            <Loader2Icon className="size-4 animate-spin motion-reduce:animate-none" aria-hidden /> Loading…
          </div>
        ) : error ? (
          <p role="alert" data-testid="publish-error" className="text-sm text-status-fail-text">{error}</p>
        ) : options.length === 0 ? (
          <p data-testid="publish-empty" className="rounded-lg border border-dashed p-4 text-center text-sm text-muted-foreground">No version is built yet. Build an option first.</p>
        ) : (
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-3">
              <label className="flex min-w-0 flex-col gap-1 text-sm font-medium">
                Option
                <select data-testid="publish-option" value={opt} onChange={(e) => pickOption(e.target.value)} className={VERSION_SELECT_CLASS}>
                  {options.map((o) => <option key={o.id} value={o.id}>{optionLabel({ id: o.id, name: '' })}</option>)}
                </select>
              </label>
              <label className="flex min-w-0 flex-col gap-1 text-sm font-medium">
                Version
                <select data-testid="publish-version" value={chosen ?? ''} onChange={(e) => setVer(e.target.value)} className={VERSION_SELECT_CLASS}>
                  {versions.map((v) => <option key={v} value={v}>{v}</option>)}
                </select>
              </label>
            </div>

            <section aria-label="Publish to the site" className="space-y-2 rounded-lg border p-3">
              <h3 className="flex items-center gap-2 text-sm font-semibold"><GlobeIcon className="size-4" aria-hidden /> Publish to the site</h3>
              {download ? (
                <p data-testid="publish-site-reason" className="text-sm text-muted-foreground">{settings.data?.reason ?? 'Publishing to a site is not available for this repo.'}</p>
              ) : (
                <>
                  {url && !entry && <p data-testid="publish-url" className="text-xs text-muted-foreground [overflow-wrap:anywhere]">It will be at {url}</p>}
                  <p data-testid="publish-warning" className="flex items-start gap-2 text-sm font-medium">
                    <TriangleAlertIcon className="mt-0.5 size-4 shrink-0 text-status-warn-text" aria-hidden /> <span>This is public. {PUBLIC_WARNING}</span>
                  </p>
                </>
              )}
              {entry && <PublishStatus entry={entry} label={chosen} />}
              {site.isError && <p role="alert" data-testid="publish-site-error" className="text-sm text-status-fail-text">{errorText(site.error, 'Could not start the publish')}</p>}
              <Button
                className="w-full max-md:h-11" data-testid="publish-site" disabled={download || busy || !chosen || entry?.state === 'live'}
                onClick={() => chosen && site.mutate({ option: opt, version: chosen })}
              >
                {site.isPending ? <Loader2Icon className="animate-spin motion-reduce:animate-none" /> : <GlobeIcon />}
                {entry?.state === 'live' ? 'Published' : entry?.state === 'failed' ? 'Publish again' : 'Publish to the site'}
              </Button>
            </section>

            <section aria-label="Download ZIP" className="space-y-2 rounded-lg border p-3">
              <h3 className="flex items-center gap-2 text-sm font-semibold"><DownloadIcon className="size-4" aria-hidden /> Download ZIP</h3>
              <p className="text-sm text-muted-foreground">The same files in one ZIP. Open <code>index.html</code> from the unzipped folder: no server needed.</p>
              {zip.isError && <p role="alert" data-testid="publish-zip-error" className="text-sm text-status-fail-text">{errorText(zip.error, 'Could not build the ZIP')}</p>}
              <Button
                variant="outline" className="w-full max-md:h-11" data-testid="publish-zip" disabled={!chosen || zip.isPending}
                onClick={() => chosen && zip.mutate({ option: opt, version: chosen }, { onSuccess: (name) => toast.success('ZIP downloaded', { description: name }) })}
              >
                {zip.isPending ? <Loader2Icon className="animate-spin motion-reduce:animate-none" /> : <DownloadIcon />} Download ZIP
              </Button>
            </section>
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}
