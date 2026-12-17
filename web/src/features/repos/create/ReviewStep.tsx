import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangleIcon, CheckIcon, ChevronLeftIcon, LoaderCircleIcon, ShieldIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { api, qk } from '@/lib/api/client'
import type { ReviewFile } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import type { RepoDraft } from './NewRepoForm'
import { fmtSize } from './lib'

export interface ReviewStepProps {
  path: string
  draft: RepoDraft
  onBack: () => void
  /** the person confirmed the list: start the job */
  onPush: () => void
  starting?: boolean
  error?: string | null
}

const note = 'flex items-start gap-2 rounded-lg border p-3 text-sm'

export function ReviewStep({ path, draft, onBack, onPush, starting, error }: ReviewStepProps) {
  const qc = useQueryClient()
  const [confirmed, setConfirmed] = useState(false)
  // files added to .gitignore this visit: the review no longer lists them, but the person sees what happened
  const [ignored, setIgnored] = useState<ReviewFile[]>([])
  const key = qk.addReview(path, draft.visibility)
  const review = useQuery({ queryKey: key, queryFn: () => api.reviewFolder(path, draft.visibility), retry: false, staleTime: 0, refetchOnWindowFocus: false })
  const ignore = useMutation({
    mutationFn: async (files: ReviewFile[]) => {
      await api.addToGitignore(path, files.map((f) => f.path))
      return { files, fresh: await api.reviewFolder(path, draft.visibility) }
    },
    onSuccess: ({ files, fresh }) => { qc.setQueryData(key, fresh); setIgnored((a) => [...a, ...files]); setConfirmed(false) },
    onError: () => toast.error('Couldn’t update .gitignore. Check the folder’s permissions.'),
  })

  const files = review.data?.files ?? []
  const open = files.filter((f) => f.secret || f.big)
  const secrets = open.filter((f) => f.secret)
  const big = open.filter((f) => f.big)
  // `files` is cut at a limit when the folder is big; `total` is the real count
  const count = review.data?.total ?? files.length
  const size = files.reduce((a, f) => a + f.size, 0)
  const pub = draft.visibility === 'public'
  const full = `${draft.owner}/${draft.name}`

  let notes: React.ReactNode = null
  if (review.data) {
    if (!open.length && !ignored.length) {
      notes = (
        <div data-testid="review-clean" className={cn(note, 'bg-muted/40')}>
          <ShieldIcon aria-hidden className="mt-0.5 size-4 shrink-0 text-brand" />
          <p><b>Nothing flagged.</b> No file looks like a secret and none is over 100 MB.</p>
        </div>
      )
    } else if (!open.length) {
      notes = (
        <div data-testid="review-ignored" role="status" className={cn(note, 'bg-muted/40')}>
          <CheckIcon aria-hidden className="mt-0.5 size-4 shrink-0 text-status-ok-text" />
          <p><b>{ignored.length} {ignored.length === 1 ? 'file' : 'files'} added to .gitignore.</b> They stay on disk; git won’t commit them.</p>
        </div>
      )
    } else {
      const parts = [
        secrets.length && `${secrets.length} ${secrets.length === 1 ? 'file looks' : 'files look'} like a secret`,
        big.length && `${big.length} ${big.length === 1 ? 'file' : 'files'} over 100 MB (GitHub refuses ${big.length === 1 ? 'it' : 'them'})`,
      ].filter(Boolean).join(' and ')
      notes = (
        <>
          {pub && (
            <div role="alert" data-testid="public-strong" className={cn(note, 'border-status-fail/40 bg-status-fail/8 text-status-fail-text')}>
              <AlertTriangleIcon aria-hidden className="mt-0.5 size-4 shrink-0" />
              <p><b>{full} will be public.</b> Anyone on the internet can read every file below, and a secret stays in the history even if you delete it later. Rotate any key that was ever pushed.</p>
            </div>
          )}
          <div role="status" data-testid="review-flags" className={cn(note, 'border-status-warn/40 bg-status-warn/10')}>
            <AlertTriangleIcon aria-hidden className="mt-0.5 size-4 shrink-0 text-status-warn-text" />
            <div className="grid min-w-0 grid-cols-1 gap-2">
              <p><b>{parts}.</b></p>
              <div>
                <Button type="button" variant="outline" size="sm" data-testid="ignore-all" disabled={ignore.isPending} onClick={() => ignore.mutate(open)} className="max-md:h-11">
                  {ignore.isPending && <LoaderCircleIcon className="animate-spin" aria-hidden />}
                  Add {open.length > 1 ? 'them' : 'it'} to .gitignore
                </Button>
              </div>
            </div>
          </div>
        </>
      )
    }
  }

  const flag = (f: ReviewFile) => (f.big ? 'big' : f.secret ? 'secret' : null)
  const row = (f: ReviewFile) => (
    <li key={f.path} data-testid="review-file" data-flag={flag(f) ?? undefined} className={cn('grid grid-cols-[1fr_auto] gap-x-3 gap-y-0.5 px-3 py-2 text-sm', flag(f) && 'bg-status-warn/10')}>
      <span className="min-w-0 font-mono text-[13px] [overflow-wrap:anywhere]">{f.path}</span>
      <span className="text-xs text-muted-foreground">{fmtSize(f.size)}</span>
      {flag(f) && (
        <span className="col-span-2 flex flex-wrap items-center gap-2 text-xs text-status-warn-text">
          <span className="flex min-w-0 items-center gap-1">
            {f.big ? <AlertTriangleIcon aria-hidden className="size-3 shrink-0" /> : <ShieldIcon aria-hidden className="size-3 shrink-0" />}
            <span className="min-w-0 [overflow-wrap:anywhere]">{[f.big && 'Over 100 MB: GitHub refuses it', f.secret && f.reason].filter(Boolean).join(' · ')}</span>
          </span>
          <button type="button" data-testid="ignore-one" disabled={ignore.isPending} onClick={() => ignore.mutate([f])} className="touch-target-inline font-medium underline underline-offset-2">
            Add to .gitignore
          </button>
        </span>
      )}
    </li>
  )

  return (
    <div data-testid="review-step" className="grid grid-cols-1 gap-4">
      <div className="min-w-0">
        <h3 className="text-sm font-semibold">Review before the push</h3>
        <p className="truncate text-xs text-muted-foreground">{full} · {draft.visibility}</p>
      </div>

      {review.isPending && (
        <div role="status" data-testid="review-loading" className="grid grid-cols-1 gap-2">
          <span className="sr-only">Reading the folder’s files…</span>
          <Skeleton className="h-12 w-full" /><Skeleton className="h-40 w-full" />
        </div>
      )}
      {review.isError && <p role="alert" data-testid="review-failed" className="text-sm text-status-fail-text">Couldn’t list this folder’s files. Go back and try again.</p>}

      {review.data && (
        <>
          {notes}
          <div className="overflow-hidden rounded-lg border" data-testid="file-list">
            <div className="flex justify-between border-b bg-muted/40 px-3 py-2 text-xs font-medium">
              <span>{count} {count === 1 ? 'file' : 'files'} to commit{review.data?.truncated ? ` (showing ${files.length})` : ''}</span><span>{review.data?.truncated ? '' : fmtSize(size)}</span>
            </div>
            <ul className="max-h-72 divide-y overflow-y-auto">{files.map(row)}</ul>
          </div>
          <label data-testid="confirm-row" className="flex min-h-11 cursor-pointer items-start gap-3 rounded-lg border p-3 text-sm has-[:focus-visible]:ring-3 has-[:focus-visible]:ring-ring/40">
            <input type="checkbox" data-testid="review-confirm" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} className="mt-0.5 size-4 shrink-0 accent-[var(--brand)]" />
            <span>
              {pub
                ? <>I checked this list and it is fine for <b>anyone</b> to read.</>
                : <>I checked this list. Commit these {count} {count === 1 ? 'file' : 'files'} and push.</>}
            </span>
          </label>
        </>
      )}

      {error && <p role="alert" data-testid="review-error" className="rounded-lg border border-status-fail/30 bg-status-fail/8 p-3 text-sm text-status-fail-text">{error}</p>}

      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button type="button" variant="outline" data-testid="review-back" className="max-md:h-11" onClick={onBack}><ChevronLeftIcon aria-hidden />Back</Button>
        <Button
          type="button"
          data-testid="push-btn"
          variant={pub ? 'destructive' : 'default'}
          disabled={!review.data || !confirmed || starting || big.length > 0}
          onClick={onPush}
          className="max-md:h-11"
        >
          {starting && <LoaderCircleIcon className="animate-spin" aria-hidden />}
          Commit and push{pub ? ' publicly' : ''}
        </Button>
      </div>
      {big.length > 0 ? <p className="-mt-2 text-xs text-muted-foreground">Add the file over 100 MB to .gitignore first: GitHub would refuse the push.</p>
        : review.data && !confirmed && <p className="-mt-2 text-xs text-muted-foreground">Tick the box above to continue.</p>}
    </div>
  )
}
