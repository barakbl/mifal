import { useState } from 'react'
import { EllipsisIcon, FileTextIcon } from 'lucide-react'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { cn } from '@/lib/utils'
import { PublishReportDialog } from './PublishReportDialog'

/** The menu of an assistant message with its one item, "Publish as page" (docs/publish.md, "Chat reports"). */
export function PublishPageButton({ repo, markdown, className }: { repo: string; markdown: string; className?: string }) {
  const [open, setOpen] = useState(false)
  if (!markdown.trim()) return null
  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger
          aria-label="Message actions"
          data-testid="message-actions"
          className={cn('inline-flex size-11 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground md:size-7', className)}
        >
          <EllipsisIcon className="size-4" aria-hidden />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start">
          <DropdownMenuItem data-testid="publish-as-page" className="max-md:min-h-11" onClick={() => setOpen(true)}>
            <FileTextIcon aria-hidden /> Publish as page
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <PublishReportDialog repo={repo} markdown={markdown} open={open} onOpenChange={setOpen} />
    </>
  )
}
