import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { CheckIcon, ChevronDownIcon, ChevronUpIcon, CopyIcon, DownloadIcon, FileTextIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { api, qk } from '@/lib/api/client'
import { MarkdownPreview } from '@/features/editor/inspector/MarkdownPreview'
import { useRepoId } from '@/lib/repo'

/** The research document of a finished deep-research run. The chat below it turns the research into tickets. */
export function ResearchDocument({ ticket, seq }: { ticket: string; seq: number }) {
  const repo = useRepoId()
  const [open, setOpen] = useState(() => typeof window === 'undefined' || !window.matchMedia || !window.matchMedia('(max-width: 639px)').matches)
  const [copied, setCopied] = useState(false)
  const doc = useQuery({ queryKey: qk.research(repo, ticket, seq), queryFn: () => api.getResearch(repo, ticket, seq), staleTime: 60_000, retry: false })
  const copy = () => {
    if (!doc.data) return
    navigator.clipboard?.writeText(doc.data).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500) }, () => {})
  }
  const download = () => {
    if (!doc.data) return
    const url = URL.createObjectURL(new Blob([doc.data], { type: 'text/markdown' }))
    const a = document.createElement('a')
    a.href = url
    a.download = `research-${ticket}-${seq}.md`
    a.click()
    URL.revokeObjectURL(url)
  }
  return (
    <section className="rounded-xl border bg-card" data-testid="research-document" aria-label="Research document">
      <header className="flex items-center gap-2 px-3 py-2">
        <FileTextIcon className="size-4 text-muted-foreground" aria-hidden />
        <h2 className="text-sm font-medium">Research document</h2>
        {doc.data && (
          <>
            <Button variant="ghost" size="icon-sm" className="ml-auto" onClick={copy} aria-label="Copy the research document as Markdown">
              {copied ? <CheckIcon /> : <CopyIcon />}
            </Button>
            <Button variant="ghost" size="icon-sm" onClick={download} aria-label="Download the research document as a .md file"><DownloadIcon /></Button>
          </>
        )}
        <Button
          variant="ghost" size="icon-sm" className={doc.data ? '' : 'ml-auto'} onClick={() => setOpen((o) => !o)}
          aria-expanded={open} aria-label={open ? 'Collapse the research document' : 'Expand the research document'}
        >
          {open ? <ChevronUpIcon /> : <ChevronDownIcon />}
        </Button>
      </header>
      {open && (
        <div
          tabIndex={0} role="region" aria-label="Research document text"
          className="max-h-[min(36rem,50dvh)] min-w-0 overflow-y-auto break-words border-t px-4 py-3 [overflow-wrap:anywhere] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:max-h-[min(36rem,70dvh)]"
        >
          {doc.isPending && <Skeleton className="h-24 w-full" />}
          {doc.isError && <p className="text-sm text-muted-foreground" role="alert">There is no research document for this run.</p>}
          {doc.data && <MarkdownPreview source={doc.data} />}
        </div>
      )}
    </section>
  )
}
