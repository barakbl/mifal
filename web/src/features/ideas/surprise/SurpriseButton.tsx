import { useRef, useState } from 'react'
import { SparklesIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { useCurrentRepo, useRepoId } from '@/lib/repo'
import { useSuggest, useSurpriseEstimate } from './hooks'
import { roundCost } from './lib'
import type { SurpriseRound } from '@/lib/api/types'
import { SurpriseDialog } from './SurpriseDialog'
import type { Done } from './SurpriseCard'

/** The Surprise me button of the Ideas page: an optional focus box, the expected cost and the click that starts a round.
 *  Nothing runs until the click. */
export function SurpriseButton() {
  const repo = useRepoId()
  const slug = useCurrentRepo()?.github ?? null
  const estimate = useSurpriseEstimate()
  const suggest = useSuggest()
  const [open, setOpen] = useState(false)
  const [focus, setFocus] = useState('')
  // The last finished round stays across a close, so a paid round is not lost; "Surprise me" starts a new one.
  const [shown, setShown] = useState<SurpriseRound | undefined>(undefined)
  const [results, setResults] = useState<Record<string, Done>>({})
  const token = useRef(0)
  const run = (more: boolean) => {
    const mine = ++token.current
    suggest.mutate({ focus: focus.trim(), more }, {
      onSuccess: (r) => { if (mine === token.current) setShown(r) }, // a pending answer of a closed dialog is dropped
    })
  }
  const start = () => { suggest.reset(); setShown(undefined); setResults({}); setOpen(true); run(false) }
  const onOpenChange = (next: boolean) => {
    setOpen(next)
    if (!next && suggest.isPending) { token.current++; suggest.reset() }
  }
  return (
    <div data-testid="surprise" className="flex flex-col gap-1.5 md:items-end">
      <form className="flex flex-col gap-2 md:flex-row md:items-center" onSubmit={(e) => { e.preventDefault(); start() }}>
        <Input
          value={focus}
          onChange={(e) => setFocus(e.target.value)}
          aria-label="Focus (optional)"
          placeholder="something for onboarding"
          maxLength={300}
          className="max-md:h-11 md:w-64"
        />
        <Button type="submit" className="max-md:h-11" disabled={suggest.isPending}><SparklesIcon aria-hidden /> Surprise me</Button>
      </form>
      <p data-testid="surprise-cost" className="text-xs text-muted-foreground">
        {estimate.data ? `~${roundCost(estimate.data.cost_usd)} · ` : ''}runs only when you click
      </p>
      {shown && !open && (
        <Button type="button" variant="link" className="h-auto self-start p-0 text-xs md:self-end" onClick={() => setOpen(true)}>Show last round</Button>
      )}
      <SurpriseDialog
        open={open}
        onOpenChange={onOpenChange}
        pending={suggest.isPending}
        error={suggest.error}
        round={shown}
        results={results}
        onResult={(id, d) => setResults((r) => ({ ...r, [id]: d }))}
        boards={estimate.data?.boards}
        repo={repo}
        slug={slug}
        onRetry={() => run(false)}
        onMore={() => run(true)}
      />
    </div>
  )
}
