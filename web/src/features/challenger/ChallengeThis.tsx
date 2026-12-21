import { useQuery } from '@tanstack/react-query'
import { ScaleIcon } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { Textarea } from '@/components/ui/textarea'
import { useIsMobile } from '@/hooks/use-mobile'
import { api } from '@/lib/api/client'
import { repoPath, useOptionalRepoId } from '@/lib/repo'
import { isFeatureOff, useChallengeBudget, useLook } from './hooks'
import { cardRef, usd } from './lib'

export interface ChallengeThisTarget {
  /** what is doubted: shown as "Target" and sent as `subject` */
  subject: string
  /** the run to look at; without one the newest finished run is used */
  run?: string
  /** the title of the dialog: "Challenge this run" */
  title?: string
  /** the question prefilled in the field */
  suggestion: string
}

const LOOK_MAX = 1

function Form({ target, repo, onDone, mobile }: { target: ChallengeThisTarget; repo: string; onDone: () => void; mobile: boolean }) {
  const [question, setQuestion] = useState(target.suggestion)
  const look = useLook(repo)
  const budget = useChallengeBudget(repo)
  const runs = useQuery({ queryKey: ['repo', repo, 'runs', 'for-look'], queryFn: () => api.listRuns(repo), enabled: !target.run, staleTime: 60_000 })
  const newest = runs.data?.find((r) => r.finished_at != null)
  const runRef = target.run ?? (newest ? `${newest.ticket}/${newest.seq}` : undefined)
  const left = budget.data ? Math.max(0, budget.data.cap_usd - budget.data.spent_usd) : null
  const atCap = budget.data?.blocked != null
  const start = () => {
    if (!runRef || !question.trim()) return
    look.mutate({ run: runRef, question: question.trim(), subject: target.subject }, {
      onSuccess: (r) => {
        if ((r.outcome === 'card' || r.outcome === 'joined') && r.challenge_id != null) {
          onDone()
          toast.success(r.outcome === 'joined' ? `Joined the open card ${cardRef(r.challenge_id)}` : `Card ${cardRef(r.challenge_id)} made`, {
            duration: Infinity, closeButton: true, // it stays until you open or close it: the card is the answer you asked for
            action: { label: 'Open', onClick: () => { window.location.assign(repoPath(repo, `/challenger/${r.challenge_id}`)) } },
          })
        }
      },
    })
  }
  const result = look.data
  const failed = result && (result.outcome === 'failed' || result.outcome === 'dropped' || result.outcome === 'note')
  return (
    <div className="grid gap-4" data-testid="challenge-this-form">
      <div className="grid gap-1.5">
        <label htmlFor="ct-question" className="text-sm font-medium">Your doubt, as a question</label>
        <Textarea id="ct-question" rows={3} maxLength={2000} value={question} onChange={(e) => setQuestion(e.target.value)} data-testid="ct-question" />
      </div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
        <dt className="text-muted-foreground">Target</dt><dd data-testid="ct-target">{target.subject}</dd>
        <dt className="text-muted-foreground">Evidence</dt>
        <dd>{runRef ? `Run ${runRef} and its scorecard` : runs.isPending ? 'Finding the newest finished run…' : 'No finished run to look at yet'}</dd>
        <dt className="text-muted-foreground">Cost</dt>
        <dd data-testid="ct-cost">A look costs at most {usd(LOOK_MAX)}{left != null && ` · ${usd(left)} left this week`}</dd>
      </dl>
      {atCap && <p role="alert" className="text-sm text-status-warn-text" data-testid="ct-cap">{budget.data?.blocked?.message}</p>}
      {look.isError && <p role="alert" className="text-sm text-destructive" data-testid="ct-error">{look.error.message}</p>}
      {failed && <p role="alert" className="text-sm text-destructive" data-testid="ct-result">{result?.reason || 'The look made no card.'}</p>}
      {result?.outcome === 'joined' && result.challenge_id != null && (
        <p className="text-sm" data-testid="ct-joined">Joined <Link to={repoPath(repo, `/challenger/${result.challenge_id}`)} className="text-brand underline">{cardRef(result.challenge_id)}</Link>.</p>
      )}
      <div className={mobile ? 'grid gap-2' : 'flex justify-end gap-2'}>
        <Button type="button" variant="ghost" onClick={onDone} className="max-md:h-11">Cancel</Button>
        <Button type="button" onClick={start} disabled={look.isPending || !runRef || !question.trim() || atCap} data-testid="ct-start" className="max-md:h-11">
          {look.isPending ? 'Looking…' : 'Make the card'}
        </Button>
      </div>
    </div>
  )
}

/** "Challenge this": a small outline button that opens a dialog (a bottom sheet on a phone) and starts one paid look. */
export function ChallengeThis({ repo: given, ...rest }: ChallengeThisProps) {
  const inUrl = useOptionalRepoId()
  const repo = given ?? inUrl
  return repo ? <ChallengeThisFor repo={repo} {...rest} /> : null // outside a repo there is nothing to look at
}

interface ChallengeThisProps { target: ChallengeThisTarget; className?: string; label?: ReactNode; repo?: string | null }

function ChallengeThisFor({ repo, target, className, label = 'Challenge this' }: ChallengeThisProps & { repo: string }) {
  const mobile = useIsMobile()
  const [open, setOpen] = useState(false)
  const title = target.title ?? 'Challenge this'
  const budget = useChallengeBudget(repo)
  if (budget.isError && isFeatureOff(budget.error)) return null // the Challenger is off: no looks
  const body = <Form key={String(open)} target={target} repo={repo} mobile={mobile} onDone={() => setOpen(false)} />
  return (
    <>
      <Button type="button" variant="outline" size="sm" onClick={() => setOpen(true)} className={className} data-testid="challenge-this">
        <ScaleIcon aria-hidden /> {label}
      </Button>
      {mobile ? (
        <Sheet open={open} onOpenChange={setOpen}>
          <SheetContent side="bottom" className="max-h-[90dvh] overflow-y-auto" data-testid="challenge-this-sheet">
            <SheetHeader><SheetTitle>{title}</SheetTitle><SheetDescription>The Challenger doubts it and makes a card if the data agrees.</SheetDescription></SheetHeader>
            <div className="px-4 pb-4">{open && body}</div>
          </SheetContent>
        </Sheet>
      ) : (
        <Dialog open={open} onOpenChange={setOpen}>
          <DialogContent className="sm:max-w-[460px]" data-testid="challenge-this-dialog">
            <DialogHeader><DialogTitle>{title}</DialogTitle><DialogDescription>The Challenger doubts it and makes a card if the data agrees.</DialogDescription></DialogHeader>
            {open && body}
          </DialogContent>
        </Dialog>
      )}
    </>
  )
}
