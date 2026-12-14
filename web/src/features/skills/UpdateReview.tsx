import { Skeleton } from '@/components/ui/skeleton'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { LoadError } from '@/features/settings/layout'
import type { SkillFileDiff, SkillUpdatePreview } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { TriangleAlertIcon } from 'lucide-react'
import { type Ref, useMemo } from 'react'
import { useApplySkillUpdate, useSkillUpdatePreview } from './hooks'
import { sideBySide, type SideRow } from './lineDiff'

const STATUS_TEXT = { added: 'Added', removed: 'Removed', changed: 'Changed' } as const

function Cell({ side, tone }: { side: SideRow['left']; tone: 'del' | 'add' | 'same' }) {
  return (
    <div className={cn('flex min-w-0 gap-2 px-2', tone === 'del' && 'bg-red-500/10', tone === 'add' && 'bg-status-ok/10', !side && 'bg-muted/30')}>
      <span aria-hidden className="w-7 shrink-0 select-none text-right text-muted-foreground/70">{side?.n ?? ''}</span>
      <span aria-hidden className="w-3 shrink-0 select-none font-bold">{side && tone === 'del' ? '−' : side && tone === 'add' ? '+' : ''}</span>
      {side && tone !== 'same' && <span className="sr-only">{tone === 'del' ? 'Removed: ' : 'Added: '}</span>}
      <span className="min-w-0 whitespace-pre-wrap break-all">{side?.text ?? ''}</span>
    </div>
  )
}

/** One changed file, old text on the left and new on the right (stacked on a phone). */
export function FileDiff({ file }: { file: SkillFileDiff }) {
  const rows = useMemo(() => (file.binary ? [] : sideBySide(file.old ?? '', file.new ?? '')), [file.binary, file.old, file.new])
  return (
    <details open={file.status !== 'changed' || rows.length < 80} className="rounded-lg border" data-testid="update-file" data-path={file.path}>
      <summary className="flex min-h-11 cursor-pointer items-center gap-2 px-3 py-2 text-sm md:min-h-0">
        <span className="min-w-0 flex-1 truncate font-mono text-xs">{file.path}</span>
        <Badge variant="outline" data-testid="update-file-status">{STATUS_TEXT[file.status]}</Badge>
      </summary>
      {file.binary ? (
        <p className="border-t px-3 py-2 text-sm text-muted-foreground">A binary file: its content is not shown.</p>
      ) : (
        <div className="border-t">
          <div className="hidden grid-cols-2 border-b bg-muted/40 px-2 py-1 text-xs font-medium text-muted-foreground md:grid">
            <span className="px-2">Current</span><span className="px-2">New</span>
          </div>
          <div className="max-h-96 overflow-auto font-mono text-xs leading-5" data-testid="update-diff">
            {rows.map((r, i) => (
              <div key={i} data-kind={r.kind} className="grid md:grid-cols-2">
                <div className={cn(r.kind === 'add' && 'max-md:hidden')}><Cell side={r.left} tone={r.kind === 'same' ? 'same' : 'del'} /></div>
                <div className={cn((r.kind === 'del' || r.kind === 'same') && 'max-md:hidden')}><Cell side={r.right} tone={r.kind === 'same' ? 'same' : 'add'} /></div>
              </div>
            ))}
          </div>
          {file.truncated && <p className="border-t px-3 py-1.5 text-xs text-muted-foreground">Long file: only the first 200 KB is shown.</p>}
        </div>
      )}
    </details>
  )
}

export function UpdateSummary({ preview }: { preview: SkillUpdatePreview }) {
  const fresh = new Set(preview.new_risks)
  return (
    <section aria-labelledby="update-summary-h" className="space-y-2" data-testid="update-summary">
      <h3 id="update-summary-h" className="text-sm font-medium">Fresh summary of the new version</h3>
      <p className="text-sm text-muted-foreground">{preview.purpose || 'No summary.'}</p>
      <div className="flex flex-wrap gap-1.5">
        {preview.risks.length === 0 ? <span className="text-sm text-muted-foreground">No risk flags.</span> : preview.risks.map((r) => (
          fresh.has(r) ? (
            <Badge key={r} data-testid="update-risk-new" className="max-w-full gap-1 border-red-500/50 bg-red-500/15 text-red-700 dark:text-red-300">
              <TriangleAlertIcon aria-hidden className="size-3 shrink-0" /><span className="truncate">New: {r}</span>
            </Badge>
          ) : (
            <Badge key={r} variant="outline" data-testid="update-risk" className="max-w-full gap-1 text-muted-foreground"><span className="truncate">{r}</span></Badge>
          )
        ))}
      </div>
    </section>
  )
}

/** The review of an update: every changed file side by side, the new summary with the new risk flags highlighted,
 * then Update (saves a new version; chats keep the approved one until it is approved) or Cancel. */
export function UpdateReview({ skillId, label, onClose, headingRef }: { skillId: string; label: string; onClose: () => void; headingRef?: Ref<HTMLHeadingElement> }) {
  const q = useSkillUpdatePreview(skillId)
  const apply = useApplySkillUpdate(skillId)
  return (
    <div className="space-y-4" data-testid="update-review">
      <div>
        <h3 ref={headingRef} tabIndex={-1} className="text-base font-semibold outline-none">Update {label}</h3>
        <p className="text-sm text-muted-foreground">Review what changed. Updating saves a new version; chats keep using the approved version until you approve the new one.</p>
      </div>
      {q.isError ? (
        <LoadError title="Could not load the update" error={q.error} onRetry={() => void q.refetch()} retrying={q.isFetching} testId="update-error" />
      ) : q.isPending ? (
        <div className="space-y-2" aria-busy="true" aria-label="Loading the update"><Skeleton className="h-16 w-full" /><Skeleton className="h-40 w-full" /></div>
      ) : (
        <>
          <UpdateSummary preview={q.data} />
          <section aria-labelledby="update-files-h" className="space-y-2">
            <h3 id="update-files-h" className="text-sm font-medium">Changed files ({q.data.files.length})</h3>
            {q.data.files.length === 0 && <p className="text-sm text-muted-foreground" data-testid="update-no-files">No file changes.</p>}
            {q.data.files.map((f) => <FileDiff key={f.path} file={f} />)}
          </section>
        </>
      )}
      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button type="button" variant="outline" className="max-md:h-11" onClick={onClose}>Cancel</Button>
        <Button
          type="button" className="max-md:h-11" data-testid="update-apply"
          disabled={!q.data || apply.isPending}
          onClick={() => q.data && apply.mutate(q.data.pin, { onSuccess: onClose })}
        >
          {apply.isPending ? 'Updating…' : 'Update'}
        </Button>
      </div>
    </div>
  )
}
