import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { Textarea } from '@/components/ui/textarea'
import { useIsMobile } from '@/hooks/use-mobile'
import { api } from '@/lib/api/client'
import { repoPath, useOptionalRepoId } from '@/lib/repo'
import { isFeatureOff, useChallengeBudget } from './hooks'
import { lookKey, noteLookGoesOn, startLook, useLookEntry, watchLook } from './lookStore'
import { cardRef, usd } from './lib'
import { ChallengerMark } from './ChallengerMark'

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

function Form({ target, repo, onDone, mobile, lookId }: { target: ChallengeThisTarget; repo: string; onDone: () => void; mobile: boolean; lookId: string }) {
  const [question, setQuestion] = useState(target.suggestion)
  const qc = useQueryClient()
  const entry = useLookEntry(lookId)
  const [seen] = useState(() => (entry && entry.status !== 'pending' ? entry.id : 0)) // an answer shown before this form opened is old news
  const look = entry && !(entry.status !== 'pending' && entry.id === seen) ? entry : undefined
  const pending = look?.status === 'pending'
  const budget = useChallengeBudget(repo)
  const settings = useQuery({ queryKey: ['global-settings'], queryFn: () => api.getGlobalSettings(), staleTime: 60_000 })
  const lookMax = settings.data?.challenger?.look_max_usd
  const runs = useQuery({ queryKey: ['repo', repo, 'runs', 'for-look'], queryFn: () => api.listRuns(repo), enabled: !target.run, staleTime: 60_000 })
  const newest = runs.data?.find((r) => r.finished_at != null)
  const runRef = target.run ?? (newest ? `${newest.ticket}/${newest.seq}` : undefined)
  const left = budget.data ? Math.max(0, budget.data.cap_usd - budget.data.spent_usd) : null
  const atCap = budget.data?.blocked != null
  useEffect(() => { watchLook(lookId, 1); return () => watchLook(lookId, -1) }, [lookId])
  const made = look?.status === 'done' && (look.result?.outcome === 'card' || look.result?.outcome === 'joined') && look.result.challenge_id != null
  useEffect(() => { if (made) onDone() }, [made, onDone]) // the toast (from the store) carries the answer
  const start = () => {
    if (!runRef || !question.trim() || pending) return
    startLook(qc, repo, lookId, { run: runRef, question: question.trim(), subject: target.subject })
  }
  const result = look?.result
  const failed = result && (result.outcome === 'failed' || result.outcome === 'dropped' || result.outcome === 'note')
  return (
    <div className="grid gap-4" data-testid="challenge-this-form">
      <div className="grid gap-1.5">
        <label htmlFor="ct-question" className="text-sm font-medium">Your doubt, as a question</label>
        <Textarea id="ct-question" rows={3} maxLength={2000} value={question} onChange={(e) => setQuestion(e.target.value)} data-testid="ct-question" aria-describedby="ct-empty" />
        {!question.trim() && <p id="ct-empty" role="status" className="text-sm text-muted-foreground" data-testid="ct-empty">Ask a question: the card title is your doubt.</p>}
      </div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
        <dt className="text-muted-foreground">Target</dt><dd data-testid="ct-target">{target.subject}</dd>
        <dt className="text-muted-foreground">Evidence</dt>
        <dd>{runRef ? `Run ${runRef} and its scorecard` : runs.isPending ? 'Finding the newest finished run…' : 'No finished run to look at yet'}</dd>
        <dt className="text-muted-foreground">Cost</dt>
        <dd data-testid="ct-cost">{lookMax != null ? `A look costs at most ${usd(lookMax)}` : 'A look costs a little'}{left != null && ` · ${usd(left)} left this week`}</dd>
      </dl>
      {atCap && <p role="alert" className="text-sm text-status-warn-text" data-testid="ct-cap">{budget.data?.blocked?.message}</p>}
      {look?.status === 'error' && <p role="alert" className="text-sm text-destructive" data-testid="ct-error">{look.error}</p>}
      {failed && <p role="alert" className="text-sm text-destructive" data-testid="ct-result">{result?.reason || 'The look made no card.'}</p>}
      {result?.outcome === 'joined' && result.challenge_id != null && (
        <p className="text-sm" data-testid="ct-joined">Joined <Link to={repoPath(repo, `/challenger/${result.challenge_id}`)} className="text-brand underline">{cardRef(result.challenge_id)}</Link>.</p>
      )}
      <div className={mobile ? 'grid gap-2' : 'flex justify-end gap-2'}>
        <Button type="button" variant="ghost" onClick={onDone} className="max-md:h-11">Cancel</Button>
        <Button type="button" onClick={start} disabled={pending || !runRef || !question.trim() || atCap} data-testid="ct-start" className="max-md:h-11">
          {pending ? 'Looking…' : 'Make the card'}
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

interface ChallengeThisProps { target: ChallengeThisTarget; className?: string; label?: ReactNode; repo?: string | null; icon?: ReactNode }

function ChallengeThisFor({ repo, target, className, label = 'Challenge this', icon }: ChallengeThisProps & { repo: string }) {
  const mobile = useIsMobile()
  const [open, setOpen] = useState(false)
  const title = target.title ?? 'Challenge this'
  const budget = useChallengeBudget(repo)
  const lookId = lookKey(repo, target.run ?? '', target.subject)
  const close = useCallback(() => { setOpen(false); noteLookGoesOn(lookId) }, [lookId])
  if (budget.isError && isFeatureOff(budget.error)) return null // the Challenger is off: no looks
  const change = (o: boolean) => { if (o) setOpen(true); else close() }
  const body = <Form key={String(open)} target={target} repo={repo} mobile={mobile} onDone={close} lookId={lookId} />
  return (
    <>
      <Button type="button" variant="outline" size="sm" onClick={() => setOpen(true)} className={className} data-testid="challenge-this">
        {icon ?? <ChallengerMark aria-hidden />} {label}
      </Button>
      {mobile ? (
        <Sheet open={open} onOpenChange={change}>
          <SheetContent side="bottom" className="max-h-[90dvh] overflow-y-auto" data-testid="challenge-this-sheet">
            <SheetHeader><SheetTitle>{title}</SheetTitle><SheetDescription>The Challenger doubts it and makes a card if the data agrees.</SheetDescription></SheetHeader>
            <div className="px-4 pb-4">{open && body}</div>
          </SheetContent>
        </Sheet>
      ) : (
        <Dialog open={open} onOpenChange={change}>
          <DialogContent className="sm:max-w-[460px]" data-testid="challenge-this-dialog">
            <DialogHeader><DialogTitle>{title}</DialogTitle><DialogDescription>The Challenger doubts it and makes a card if the data agrees.</DialogDescription></DialogHeader>
            {open && body}
          </DialogContent>
        </Dialog>
      )}
    </>
  )
}
