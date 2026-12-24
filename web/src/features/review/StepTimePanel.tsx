import { useMutation } from '@tanstack/react-query'
import { HourglassIcon, LoaderCircleIcon, SquareIcon, TimerResetIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { api } from '@/lib/api/client'
import { useRepoId } from '@/lib/repo'
import { isNotWaiting, useInvalidateReview } from './hooks'
import { TIME_CHOICES } from './stepTime'

/** #1405: the three answers of a long step that needs time: 1 more hour, 2 more hours, Stop here. Used by the run page (the
 * step still runs and asks) and by the review of a run that waits at "More time". Only a person can press them. */
export function StepTimePanel({
  number, ticket, seq, stepId, onDone, disabled = false,
}: { number: number; ticket: string; seq: number; stepId?: string; onDone?: () => void; disabled?: boolean }) {
  const repo = useRepoId()
  const invalidate = useInvalidateReview(number, ticket, seq)
  return <StepTimeButtons repo={repo} number={number} stepId={stepId} invalidate={invalidate} onDone={onDone} disabled={disabled} />
}

/** The same buttons without a route: the Attention page lists rows of every repo, so it names the repo and what to refresh. */
export function StepTimeButtons({
  repo, number, stepId, invalidate, onDone, disabled = false,
}: { repo: string; number: number; stepId?: string; invalidate: () => void; onDone?: () => void; disabled?: boolean }) {
  const send = useMutation({
    mutationFn: (body: { choice: 'extend' | 'stop'; minutes?: number }) => api.answerStepTime(repo, number, { ...body, step_id: stepId ?? null }),
    onSuccess: (_r, body) => {
      toast.success(body.choice === 'stop' ? `Stopped #${number}` : `#${number} has ${body.minutes} more minutes`)
      invalidate()
      onDone?.()
    },
    onError: (e) => {
      if (isNotWaiting(e)) {
        toast.info('Already answered', { description: `#${number} is not asking for time any more.` })
        invalidate()
        return
      }
      toast.error('Could not send your answer', { description: e instanceof Error ? e.message : undefined })
    },
  })
  const busy = send.isPending || disabled
  return (
    <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap" data-testid="step-time-panel" role="group" aria-label="Give the step more time">
      {TIME_CHOICES.map((c) => (
        <Button key={c.id} className="min-h-11 w-full sm:w-auto" onClick={() => send.mutate({ choice: 'extend', minutes: c.minutes })} disabled={busy} data-testid={`step-time-${c.id}`}>
          {send.isPending ? <LoaderCircleIcon className="animate-spin" aria-hidden /> : c.minutes === 60 ? <HourglassIcon aria-hidden /> : <TimerResetIcon aria-hidden />} {c.label}
        </Button>
      ))}
      <Button variant="outline" className="min-h-11 w-full sm:w-auto" onClick={() => send.mutate({ choice: 'stop' })} disabled={busy} data-testid="step-time-stop">
        <SquareIcon aria-hidden /> Stop here
      </Button>
    </div>
  )
}
