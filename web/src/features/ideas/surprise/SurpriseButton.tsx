import { useRef, useState } from 'react'
import { SparklesIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { useCurrentRepo, useRepoId } from '@/lib/repo'
import { useSuggest, useSurpriseEstimate } from './hooks'
import type { SurpriseRound } from '@/lib/api/types'
import { SurpriseDialog } from './SurpriseDialog'
import type { Done } from './SurpriseCard'

export type SurpriseStep = 'start' | 'round'

/** The state of Surprise me, kept by the Ideas page so the button by the title and the "No idea yet?" button of an empty
 *  board open the same window. Nothing runs until the click on its start button (step one: focus and price). */
export function useSurprise() {
  const repo = useRepoId()
  const slug = useCurrentRepo()?.github ?? null
  const estimate = useSurpriseEstimate()
  const suggest = useSuggest()
  const [open, setOpen] = useState(false)
  const [step, setStep] = useState<SurpriseStep>('start')
  const [focus, setFocus] = useState('')
  // The last finished round stays across a close, so a paid round is not lost; "New round" goes back to step one.
  const [shown, setShown] = useState<SurpriseRound | undefined>(undefined)
  const [results, setResults] = useState<Record<string, Done>>({})
  const token = useRef(0)
  const run = (more: boolean) => {
    const mine = ++token.current
    suggest.mutate({ focus: focus.trim(), more }, {
      onSuccess: (r) => { if (mine === token.current) setShown(r) }, // a pending answer of a closed dialog is dropped
    })
  }
  return {
    repo, slug, estimate: estimate.data, suggest, open, step, focus, shown, results,
    setFocus,
    setResult: (id: string, d: Done) => setResults((r) => ({ ...r, [id]: d })),
    /** open the window: on step one, or on the last round when there is one */
    openStart: () => { setStep(shown || suggest.isPending ? 'round' : 'start'); setOpen(true) },
    start: () => { suggest.reset(); setShown(undefined); setResults({}); setStep('round'); run(false) },
    newRound: () => { suggest.reset(); setShown(undefined); setResults({}); setStep('start') },
    retry: () => run(false),
    more: () => run(true),
    onOpenChange: (next: boolean) => {
      setOpen(next)
      if (!next && suggest.isPending) { token.current++; suggest.reset(); setStep('start') }
    },
  }
}

export type Surprise = ReturnType<typeof useSurprise>

/** The one violet Surprise me button by the page title. */
export function SurpriseButton({ surprise, className }: { surprise: Surprise; className?: string }) {
  return (
    <Button
      type="button"
      data-testid="surprise-open"
      onClick={surprise.openStart}
      className={cn('h-11 border border-violet-300 bg-violet-100 text-violet-950 hover:bg-violet-200 max-md:w-full md:h-10 dark:border-violet-500/40 dark:bg-violet-500/20 dark:text-violet-100 dark:hover:bg-violet-500/30', className)}
    >
      <SparklesIcon aria-hidden /> Surprise me
    </Button>
  )
}

/** The window of Surprise me: step one (focus box and price), then thinking and the three cards. */
export function SurpriseWindow({ surprise: s }: { surprise: Surprise }) {
  return (
    <SurpriseDialog
      open={s.open}
      onOpenChange={s.onOpenChange}
      step={s.step}
      focus={s.focus}
      onFocus={s.setFocus}
      estimateUsd={s.estimate?.cost_usd}
      pending={s.suggest.isPending}
      error={s.suggest.error}
      round={s.shown}
      results={s.results}
      onResult={s.setResult}
      boards={s.estimate?.boards}
      repo={s.repo}
      slug={s.slug}
      onStart={s.start}
      onNewRound={s.newRound}
      onRetry={s.retry}
      onMore={s.more}
    />
  )
}
