import { useState } from 'react'
import { useAutoFocus } from '@/hooks/use-mobile'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CheckIcon, HourglassIcon, PencilIcon, SendIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { api, qk } from '@/lib/api/client'
import type { Decision, StepRecord } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { useStepDetail } from './hooks'

/** The Planner step whose decisions hold the merge: the latest one that succeeded. */
export function plannerStep(steps: StepRecord[]): StepRecord | null {
  const planners = steps.filter((s) => s.role === 'planner' && s.node_type === 'agent' && s.status === 'succeeded')
  return planners.length ? planners.reduce((a, b) => (b.index > a.index ? b : a)) : null
}

/** One decision: its choice, and Change, which opens the alternatives as buttons plus an "Other" field. */
function HeldDecision({ decision, busy, onChange }: { decision: Decision; busy: boolean; onChange: (choice: string, note: string) => void }) {
  const autoFocusOk = useAutoFocus()
  const [open, setOpen] = useState(false)
  const [choice, setChoice] = useState('')
  const [other, setOther] = useState(false)
  const [note, setNote] = useState('')
  const options = decision.alternatives.filter((a) => a !== decision.choice)
  const ready = choice.trim() !== ''
  return (
    <li className="space-y-2 px-3 py-2.5" data-testid="held-decision" data-decision-id={decision.id}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 flex-1 space-y-0.5">
          <p className="text-sm font-medium break-words">{decision.title}</p>
          <p className="text-xs break-words text-muted-foreground">Planned: {decision.choice}</p>
          {decision.reason && <p className="text-xs break-words text-muted-foreground">{decision.reason}</p>}
        </div>
        <Button
          type="button" variant="outline" size="sm" className="max-md:h-11" aria-expanded={open} disabled={busy}
          data-testid={`change-${decision.id}`} onClick={() => setOpen((v) => !v)}
        >
          <PencilIcon /> Change
        </Button>
      </div>
      {open && (
        <div className="space-y-2" data-testid={`change-panel-${decision.id}`}>
          <div className="flex flex-col gap-2" role="group" aria-label={`Alternatives to ${decision.title}`}>
            {options.map((a, i) => (
              <button
                key={a} type="button" aria-pressed={!other && choice === a} data-testid={`alt-${decision.id}-${i}`}
                onClick={() => { setOther(false); setChoice(a) }}
                className={cn(
                  'min-h-11 w-full rounded-lg px-3 py-2 text-left text-sm break-words ring-1 ring-inset outline-none focus-visible:ring-2 focus-visible:ring-ring',
                  !other && choice === a ? 'bg-accent font-medium ring-2 ring-foreground' : 'bg-card ring-border hover:bg-muted',
                )}
              >
                {a}
              </button>
            ))}
            <button
              type="button" aria-pressed={other} data-testid={`alt-${decision.id}-other`}
              onClick={() => { setOther(true); setChoice('') }}
              className={cn(
                'min-h-11 w-full rounded-lg px-3 py-2 text-left text-sm font-medium ring-1 ring-inset outline-none focus-visible:ring-2 focus-visible:ring-ring',
                other ? 'bg-accent ring-2 ring-foreground' : 'bg-card ring-border hover:bg-muted',
              )}
            >
              Other
            </button>
          </div>
          {other && (
            <Textarea
              autoFocus={autoFocusOk} value={choice} onChange={(e) => setChoice(e.target.value)} placeholder="Your choice"
              aria-label="Your choice" data-testid={`other-${decision.id}`} className="max-h-40 min-h-16 bg-background md:text-sm"
            />
          )}
          <Textarea
            value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note for the Planner (optional)"
            aria-label="Note" data-testid={`note-${decision.id}`} className="max-h-40 min-h-14 bg-background md:text-sm"
          />
          <Button
            type="button" className="w-full max-md:h-11 sm:w-auto" disabled={!ready || busy}
            data-testid={`send-change-${decision.id}`} onClick={() => onChange(choice.trim(), note.trim())}
          >
            <SendIcon /> Send back with this choice
          </Button>
        </div>
      )}
    </li>
  )
}

/**
 * The merge hold at autonomy 3 (#622): the high-risk decisions the owner has not approved yet. Approve releases the
 * merge; Change sends a feedback run with the owner's choice (the page moves to that run). Hidden once approved.
 */
export function DecisionsHold({ ticket, seq, steps, onSelectSeq }: { ticket: string; seq: number; steps: StepRecord[]; onSelectSeq: (seq: number) => void }) {
  const repo = useRepoId()
  const qc = useQueryClient()
  const numeric = /^\d+$/.test(ticket)
  const hold = useQuery({ queryKey: qk.decisionsHold(repo, ticket, seq), queryFn: () => api.getDecisionsHold(repo, ticket, seq), enabled: numeric })
  const planner = plannerStep(steps)
  const detail = useStepDetail(ticket, seq, planner?.id ?? '', numeric && !!planner && !!hold.data && hold.data.pending > 0)
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: qk.decisionsHold(repo, ticket, seq) })
    void qc.invalidateQueries({ queryKey: ['repo', repo, 'workflow'] })
    void qc.invalidateQueries({ queryKey: qk.runsAll(repo) })
    void qc.invalidateQueries({ queryKey: qk.run(repo, ticket, seq) })
  }
  const approve = useMutation({
    mutationFn: () => api.approveDecisions(repo, ticket, seq),
    onSuccess: (h) => { qc.setQueryData(qk.decisionsHold(repo, ticket, seq), h); toast.success('Decisions approved. The merge goes on.'); refresh() },
    onError: (e: Error) => toast.error('Could not approve the decisions', { description: e.message }),
  })
  const change = useMutation({
    mutationFn: (v: { id: string; choice: string; note: string }) => api.changeDecision(repo, ticket, seq, v.id, { choice: v.choice, note: v.note }),
    onSuccess: (run) => { toast.success('Sent back with your choice'); refresh(); onSelectSeq(run.seq) },
    onError: (e: Error) => toast.error('Could not send your choice', { description: e.message }),
  })

  const h = hold.data
  if (!h || h.approved || (h.pending <= 0 && !h.unreadable)) return null
  const high = (detail.data?.planner?.decisions ?? []).filter((d) => h.ids.includes(d.id) && d.risk === 'high')
  const busy = approve.isPending || change.isPending
  return (
    <section className="space-y-3 rounded-lg border border-status-warn/30 bg-status-warn/8 p-3 sm:p-4" aria-label="Waiting for your approval" data-testid="decisions-hold">
      <div className="flex items-start gap-2">
        <HourglassIcon className="mt-0.5 size-4 shrink-0 text-status-warn-text" aria-hidden />
        <div className="min-w-0">
          <h3 className="text-sm font-semibold">Waiting for your approval</h3>
          <p className="text-xs text-muted-foreground" data-testid="decisions-hold-count">
            {h.pending > 0
              ? `The merge is held for ${h.pending} high-risk ${h.pending === 1 ? 'decision' : 'decisions'}. Approve them, or change one and the Planner re-plans.`
              : 'The merge is held until you approve the decisions.'}
          </p>
        </div>
      </div>
      {h.unreadable && (
        <p className="text-xs text-status-warn-text" data-testid="decisions-hold-unreadable">Could not read the plan, so the decisions are not listed. You can still approve.</p>
      )}
      {high.length > 0 && (
        <ul className="divide-y rounded-lg border bg-card" aria-label="High-risk decisions">
          {high.map((d) => (
            <HeldDecision key={d.id} decision={d} busy={busy} onChange={(choice, note) => change.mutate({ id: d.id, choice, note })} />
          ))}
        </ul>
      )}
      <Button className="w-full max-md:h-11 sm:w-auto" disabled={busy} onClick={() => approve.mutate()} data-testid="approve-decisions">
        <CheckIcon /> {approve.isPending ? 'Approving…' : 'Approve'}
      </Button>
    </section>
  )
}
