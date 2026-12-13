import { useState } from 'react'
import { useNavigate } from 'react-router'
import { Hint } from '@/components/hint'
import { api } from '@/lib/api/client'
import type { EntryHit } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'

export const ID_RE = /^[0-9a-f]{12}$/

/** In-app location of a looked-up entry: a log line → the Logs page filtered to it, a run event → its run,
 *  a trace entry → its step on the run page (`?tr=` opens the trace tab and highlights the entry). */
export function entryPath(repo: string, hit: Pick<EntryHit, 'kind' | 'id' | 'where'>): string {
  const w = hit.where
  if (hit.kind === 'log' || w.ticket == null || w.seq == null) return `${repoPath(repo, '/logs')}?id=${hit.id}`
  const base = repoPath(repo, `/runs/${encodeURIComponent(w.ticket)}/${w.seq}`)
  return hit.kind === 'ev' || !w.step ? base : `${base}?tr=${hit.id}#step-${w.step}`
}

export const REF_CLS = 'rounded bg-muted px-1.5 py-1 font-mono max-sm:inline-flex max-sm:min-h-9 max-sm:items-center outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50 disabled:opacity-60'

/** A `kind:id` reference that resolves through `/entries/{ref}` and opens the entry where it lives. */
export function RefLink({ refId, className, testId = 'ref-link' }: { refId: string; className?: string; testId?: string }) {
  const repo = useRepoId()
  const navigate = useNavigate()
  const [state, setState] = useState<'idle' | 'busy' | 'missing'>('idle')
  const go = async () => {
    setState('busy')
    try {
      navigate(entryPath(repo, await api.getEntry(repo, refId)))
      setState('idle')
    } catch {
      setState('missing')
    }
  }
  return (
    <Hint text={state === 'missing' ? 'Entry not found' : 'Open this entry'} focusable={false}>
      <button
        type="button" data-testid={testId} disabled={state === 'busy'} onClick={() => void go()}
        className={cn(REF_CLS, state === 'missing' && 'line-through', className)}
      >
        {refId}{state === 'missing' && <span className="sr-only"> (entry not found)</span>}
      </button>
    </Hint>
  )
}
