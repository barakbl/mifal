// The state of one published demo version (docs/design-studio.md, "Published demos"): publishing, live with the link and Copy link,
// being removed, or failed with the reason. Shown in the Publish dialog and in the Refine step.
import { CheckIcon, CircleAlertIcon, CopyIcon, Loader2Icon } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import type { PublishedDemo } from '@/lib/api/types'

export async function copyLink(url: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(url)
    toast.success('Link copied')
    return true
  } catch {
    toast.error('Could not copy the link', { description: 'Select it and copy by hand.' })
    return false
  }
}

export function PublishStatus({ entry, label }: { entry: PublishedDemo; label?: string }) {
  const [copied, setCopied] = useState(false)
  const what = label ?? `v${entry.version}`
  if (entry.removing) {
    return (
      <p role="status" data-testid="publish-status" data-state="removing" className="flex items-center gap-2 text-sm text-muted-foreground">
        <Loader2Icon className="size-4 animate-spin motion-reduce:animate-none" aria-hidden /> Removing {what} from the site…
      </p>
    )
  }
  if (entry.state === 'publishing') {
    return (
      <p role="status" data-testid="publish-status" data-state="publishing" className="flex items-center gap-2 text-sm text-muted-foreground">
        <Loader2Icon className="size-4 animate-spin motion-reduce:animate-none" aria-hidden /> Publishing {what}… it is live when the change merges.
      </p>
    )
  }
  if (entry.state === 'failed') {
    return (
      <p role="alert" data-testid="publish-status" data-state="failed" className="flex items-start gap-2 text-sm text-status-fail-text">
        <CircleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden />
        <span className="min-w-0 [overflow-wrap:anywhere]">Publishing {what} failed{entry.error ? `: ${entry.error}` : '.'}</span>
      </p>
    )
  }
  return (
    <div data-testid="publish-status" data-state="live" className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-sm">
      <span className="font-medium">{what} is live</span>
      {entry.url ? (
        <>
          <a href={entry.url} target="_blank" rel="noopener noreferrer" data-testid="publish-link" className="min-w-0 text-brand underline underline-offset-2 [overflow-wrap:anywhere] max-md:py-3">{entry.url}</a>
          <Button
            variant="outline" size="sm" className="max-md:h-11" data-testid="copy-link"
            onClick={() => { void copyLink(entry.url!).then((ok) => { if (ok) { setCopied(true); setTimeout(() => setCopied(false), 2000) } }) }}
          >
            {copied ? <CheckIcon /> : <CopyIcon />} {copied ? 'Copied' : 'Copy link'}
          </Button>
        </>
      ) : <span className="text-muted-foreground">The address of the site is not known: set it in the repo settings.</span>}
    </div>
  )
}
