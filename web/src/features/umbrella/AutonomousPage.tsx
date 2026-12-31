// The page of an autonomous umbrella (#1535), shown first on the umbrella's own run. While it runs it only shows: nothing on it
// asks for an answer. When it is the owner's turn the result is on top, with a bar at the bottom.
import { useMemo, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { RefreshCwIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { api } from '@/lib/api/client'
import { useRepoId } from '@/lib/repo'
import { DecisionBar } from './DecisionBar'
import { useUmbrellaResult } from './hooks'
import { Lanes } from './Lanes'
import { chooseableIds, clock } from './lib'
import { Overview } from './Overview'
import { Result } from './Result'
import { Tickets } from './Tickets'
import { UmbrellaLog } from './UmbrellaLog'

function Stuck({ n, failure }: { n: number; failure: string }) {
  const repo = useRepoId()
  const qc = useQueryClient()
  const retry = useMutation({
    mutationFn: () => api.retryIntegration(repo, n),
    onSuccess: (r) => { toast.success(r.message || 'Checking again'); void qc.invalidateQueries({ queryKey: ['repo', repo] }) },
    onError: (e) => toast.error('Could not check again', { description: e instanceof Error ? e.message : String(e) }),
  })
  return (
    <section className="space-y-2 rounded-lg border border-status-fail/40 bg-status-fail/5 px-3 py-2.5" data-testid="umbrella-stuck">
      <h2 className="text-sm font-semibold">It stopped</h2>
      {failure.trim() && <pre className="max-h-48 overflow-auto rounded bg-muted p-2 font-mono text-[11px] whitespace-pre-wrap break-words">{failure.trim()}</pre>}
      <Button variant="outline" size="sm" className="max-md:h-11" disabled={retry.isPending} onClick={() => retry.mutate()} data-testid="stuck-check-again">
        <RefreshCwIcon aria-hidden /> Check again
      </Button>
    </section>
  )
}

export function AutonomousPage({ n }: { n: number }) {
  const q = useUmbrellaResult(n)
  const [chosen, setChosen] = useState<Set<string>>(new Set())
  const [words, setWords] = useState('')
  const result = q.data
  // a row that is gone after a refetch leaves the choice
  const valid = useMemo(() => (result ? chooseableIds(result) : new Set<string>()), [result])
  const picked = useMemo(() => new Set([...chosen].filter((id) => valid.has(id))), [chosen, valid])
  const toggle = (id: string) => setChosen((cur) => { const next = new Set([...cur].filter((id) => valid.has(id))); if (!next.delete(id)) next.add(id); return next })

  if (q.isPending) return <div className="space-y-3" aria-busy="true" aria-label="Loading the umbrella" data-testid="umbrella-skeleton"><Skeleton className="h-12 w-full" /><Skeleton className="h-24 w-full" /></div>
  if (!result) {
    return <p role="alert" className="rounded-lg border border-status-fail/40 bg-status-fail/10 px-3 py-2 text-sm text-status-fail-text" data-testid="umbrella-error">The umbrella could not be read: {(q.error as Error | null)?.message}</p>
  }
  const turn = result.phase === 'your_turn'
  return (
    <div className="space-y-5" data-testid="autonomous-page" data-phase={result.phase}>
      {q.isError && (
        <p role="status" data-testid="umbrella-stale" className="rounded-md border border-status-warn/40 bg-status-warn/10 px-2.5 py-1.5 text-sm break-words text-status-warn-text">
          Could not refresh. Shown as of {clock(q.dataUpdatedAt)}.
        </p>
      )}
      {turn && <Result n={n} result={result} chosen={picked} onToggle={toggle} />}
      <Overview n={n} result={result} />
      {result.phase === 'stuck' && <Stuck n={n} failure={result.failure} />}
      <Lanes lanes={result.lanes ?? []} phase={result.phase} />
      <Tickets tickets={result.tickets} />
      <UmbrellaLog n={n} />
      {turn && <DecisionBar n={n} result={result} rows={[...picked]} words={words} onWords={setWords} onSent={() => { setChosen(new Set()); setWords('') }} />}
    </div>
  )
}
