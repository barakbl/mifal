import { AlertTriangleIcon, Loader2Icon, SparklesIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import type { SurpriseBoard, SurpriseRound } from '@/lib/api/types'
import { useAutoFocus } from '@/hooks/use-mobile'
import { SurpriseCard, type Done } from './SurpriseCard'
import { roundCost } from './lib'

export interface SurpriseDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** step one asks for the focus and shows the price; step two is the round */
  step: 'start' | 'round'
  focus: string
  onFocus: (focus: string) => void
  estimateUsd?: number
  onStart: () => void
  onNewRound: () => void
  pending: boolean
  error: Error | null
  round: SurpriseRound | undefined
  boards: readonly SurpriseBoard[] | undefined
  repo: string
  slug: string | null
  results?: Record<string, Done>
  onResult?: (id: string, d: Done) => void
  onRetry: () => void
  onMore: () => void
}

function Thinking() {
  return (
    <div data-testid="surprise-thinking" role="status" aria-live="polite" className="mx-auto flex max-w-md flex-col gap-4 py-10">
      <p className="text-center text-sm text-muted-foreground">This takes a minute. Nothing is saved until you pick a card.</p>
      <div className="flex items-start gap-3 rounded-xl border bg-card p-3">
        <Loader2Icon className="mt-0.5 size-4 shrink-0 animate-spin" aria-hidden />
        <div>
          <p className="text-sm font-medium">Proposing three features, then a critic checks each card…</p>
          <p className="text-xs text-muted-foreground">reading the code, docs, tickets and notes; then risk, the good, the bad and the ugly</p>
        </div>
      </div>
      <p className="text-center text-xs text-muted-foreground">Closing now still costs this round.</p>
    </div>
  )
}

function Panel({ icon, title, children, testId }: { icon: React.ReactNode; title: string; children: React.ReactNode; testId: string }) {
  return (
    <div data-testid={testId} className="mx-auto flex max-w-md flex-col items-center gap-3 py-12 text-center">
      {icon}
      <h3 className="text-lg font-semibold">{title}</h3>
      {children}
    </div>
  )
}

/** The Surprise me modal: a wide one on desktop, a full-screen sheet on a phone. It shows what the round is doing
 *  (thinking, three cards, nothing new, failed); closing while it thinks ends the wait and the late answer is ignored; a finished round stays. */
export function SurpriseDialog({ open, onOpenChange, step, focus, onFocus, estimateUsd, onStart, onNewRound, pending, error, round, boards, repo, slug, results, onResult, onRetry, onMore }: SurpriseDialogProps) {
  const autoFocusOk = useAutoFocus()
  const close = () => onOpenChange(false)
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        data-testid="surprise-dialog"
        className="flex max-h-[90dvh] flex-col gap-0 overflow-hidden p-0 md:max-w-[min(1120px,calc(100%-2rem-var(--safe-left)-var(--safe-right)))] max-md:top-0 max-md:left-0 max-md:h-dvh max-md:max-h-none max-md:w-screen max-md:max-w-none sm:max-w-none max-md:translate-x-0 max-md:translate-y-0 max-md:rounded-none max-md:[--dialog-close-top:calc(0.5rem+var(--safe-top))] max-md:[--dialog-close-right:calc(0.5rem+var(--safe-right))] max-md:pt-(--safe-top) max-md:pr-(--safe-right) max-md:pb-(--safe-bottom) max-md:pl-(--safe-left)"
      >
        <header className="flex items-center gap-2 border-b px-4 py-3 pr-14 sm:px-5">
          <SparklesIcon className="size-4 text-amber-500" aria-hidden />
          <div className="min-w-0">
            <DialogTitle className="text-base">Surprise me</DialogTitle>
            <DialogDescription className="text-xs">Three grounded features, checked by a separate critic. Nothing is kept until you choose.</DialogDescription>
          </div>
        </header>
        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4 sm:px-5">
          {step === 'start' && !pending ? (
            <form data-testid="surprise-start" className="mx-auto flex max-w-lg flex-col gap-4 py-8" onSubmit={(e) => { e.preventDefault(); onStart() }}>
              <label className="flex flex-col gap-1.5 text-sm font-medium">
                Focus (optional)
                <Input value={focus} onChange={(e) => onFocus(e.target.value)} aria-label="Focus (optional)" placeholder="something for onboarding" maxLength={300} autoFocus={autoFocusOk} className="h-11 md:h-9" />
                <span className="text-xs font-normal text-muted-foreground">Leave it empty and the critic picks what looks most useful.</span>
              </label>
              <p data-testid="surprise-cost" className="text-sm text-muted-foreground">
                {estimateUsd != null ? `~${roundCost(estimateUsd)} · ` : ''}runs only when you click
              </p>
              <Button type="submit" className="h-11 border border-violet-300 bg-violet-100 text-violet-950 hover:bg-violet-200 md:h-10 dark:border-violet-500/40 dark:bg-violet-500/20 dark:text-violet-100 dark:hover:bg-violet-500/30">
                <SparklesIcon aria-hidden /> Surprise me
              </Button>
            </form>
          ) : pending ? <Thinking />
            : error && !round ? (
              <Panel testId="surprise-failed" icon={<AlertTriangleIcon className="size-8 text-destructive" aria-hidden />} title="That did not work">
                <p role="alert" className="text-sm break-words text-muted-foreground">{error.message}</p>
                <div className="flex w-full gap-2">
                  <Button variant="outline" className="max-md:h-11 max-md:flex-1" onClick={close}>Close</Button>
                  <Button className="max-md:h-11 max-md:flex-1" onClick={onRetry}>Try again</Button>
                </div>
              </Panel>
            ) : round?.empty ? (
              <Panel testId="surprise-empty" icon={<SparklesIcon className="size-8 text-muted-foreground" aria-hidden />} title="Nothing new to suggest">
                <p className="text-sm text-muted-foreground">{round.note || 'Everything the model found is already open, an idea or turned down.'}</p>
                <div className="flex w-full gap-2">
                  <Button variant="outline" className="max-md:h-11 max-md:flex-1" onClick={close}>Close</Button>
                  <Button className="max-md:h-11 max-md:flex-1" onClick={onRetry}>Try again</Button>
                </div>
              </Panel>
            ) : round ? (
              <div className="flex flex-col gap-4">
                {error && (
                  <div role="alert" data-testid="surprise-more-failed" className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-destructive/40 p-3 text-sm text-destructive">
                    <p className="min-w-0 break-words">{error.message} Your earlier cards are kept below.</p>
                    <Button variant="outline" className="max-md:h-11" onClick={onMore}>Try again</Button>
                  </div>
                )}
                <div data-testid="surprise-cards" className="grid gap-4 lg:grid-cols-3">
                  {round.cards.map((c) => <SurpriseCard key={c.id} card={c} repo={repo} slug={slug} boards={boards} done={results?.[c.id]} onDone={(d) => onResult?.(c.id, d)} />)}
                </div>
              </div>
            ) : null}
        </div>
        {!pending && round && !round.empty && (
          <footer className="flex items-center justify-between gap-3 border-t max-md:flex-col max-md:items-stretch bg-popover px-4 py-3 max-md:pb-[calc(0.75rem+var(--safe-bottom))] sm:px-5">
            <p data-testid="surprise-round-cost" className="min-w-0 text-xs text-muted-foreground">This round cost {roundCost(round.cost_usd)}. Another round runs only when you click.</p>
            <span className="flex gap-2 max-md:flex-col">
              <Button variant="ghost" className="max-md:h-11" onClick={onNewRound}>New round</Button>
              <Button variant="outline" className="max-md:h-11" onClick={onMore}>3 more</Button>
            </span>
          </footer>
        )}
      </DialogContent>
    </Dialog>
  )
}
