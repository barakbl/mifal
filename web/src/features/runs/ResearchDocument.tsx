import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ChevronDownIcon, ChevronUpIcon, FileTextIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { api, qk } from '@/lib/api/client'
import { MarkdownPreview } from '@/features/editor/inspector/MarkdownPreview'
import { useRepoId } from '@/lib/repo'

/** The research document of a finished deep-research run. The chat below it turns the research into tickets. */
export function ResearchDocument({ ticket, seq }: { ticket: string; seq: number }) {
  const repo = useRepoId()
  const [open, setOpen] = useState(true)
  const doc = useQuery({ queryKey: qk.research(repo, ticket, seq), queryFn: () => api.getResearch(repo, ticket, seq), staleTime: 60_000, retry: false })
  return (
    <section className="rounded-xl border bg-card" data-testid="research-document" aria-label="Research document">
      <header className="flex items-center gap-2 px-3 py-2">
        <FileTextIcon className="size-4 text-muted-foreground" aria-hidden />
        <h2 className="text-sm font-medium">Research document</h2>
        <Button
          variant="ghost" size="icon-sm" className="ml-auto" onClick={() => setOpen((o) => !o)}
          aria-expanded={open} aria-label={open ? 'Collapse the research document' : 'Expand the research document'}
        >
          {open ? <ChevronUpIcon /> : <ChevronDownIcon />}
        </Button>
      </header>
      {open && (
        <div className="max-h-[min(36rem,70dvh)] overflow-y-auto border-t px-4 py-3">
          {doc.isPending && <Skeleton className="h-24 w-full" />}
          {doc.isError && <p className="text-sm text-muted-foreground" role="alert">There is no research document for this run.</p>}
          {doc.data && <MarkdownPreview source={doc.data} />}
        </div>
      )}
    </section>
  )
}
