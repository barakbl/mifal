import { CheckIcon, HourglassIcon, LoaderCircleIcon, ScaleIcon, Undo2Icon } from 'lucide-react'
import { useId, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { useAutoFocus } from '@/hooks/use-mobile'
import { CostChip, EvidenceChip } from '@/features/challenger/ChallengeChips'
import { chId, dayLabel } from '@/features/challenger/lib'
import { api, qk } from '@/lib/api/client'
import type { AttentionChallenger, AttentionItem } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { waitingLabel } from './lib'

const btn = 'w-full sm:w-auto'
const errText = (e: unknown) => (e instanceof Error && e.message ? e.message : 'The server refused.')

/** "Dismiss…": a reason is required; with an owner card it becomes a ruling. */
function DismissForm({ item, ch, onClose }: { item: AttentionItem; ch: AttentionChallenger; onClose: () => void }) {
  const qc = useQueryClient()
  const field = useId()
  const autoFocusOk = useAutoFocus()
  const [reason, setReason] = useState('')
  const dismiss = useMutation({
    mutationFn: () => api.dismissChallenge(item.repo, ch.challenge_id ?? 0, reason.trim()),
    onSuccess: () => {
      toast.success('Dismissed', { description: ch.look === 'owner' ? 'Your reason is now a ruling.' : undefined })
      void qc.invalidateQueries({ queryKey: qk.attention })
      void qc.invalidateQueries({ queryKey: ['repo', item.repo, 'challenges'] })
    },
  })
  return (
    <form
      className="flex flex-col gap-2" data-testid="challenger-dismiss-form"
      onSubmit={(e) => { e.preventDefault(); if (reason.trim()) dismiss.mutate() }}
    >
      <label htmlFor={field} className="text-xs text-muted-foreground">Why? A dismissal needs a reason.</label>
      <Input id={field} autoFocus={autoFocusOk} data-testid="challenger-dismiss-reason" value={reason} onChange={(e) => setReason(e.target.value)} disabled={dismiss.isPending} aria-invalid={dismiss.isError || undefined} />
      {dismiss.isError && <p role="alert" data-testid="inbox-error" className="text-sm text-status-fail-text">{errText(dismiss.error)}</p>}
      <div className="flex flex-col gap-2 sm:flex-row">
        <Button type="submit" size="sm" className={btn} disabled={dismiss.isPending || !reason.trim()}>
          {dismiss.isPending && <LoaderCircleIcon aria-hidden className="animate-spin" />}Dismiss
        </Button>
        <Button type="button" size="sm" variant="ghost" className={btn} onClick={onClose} disabled={dismiss.isPending}>Cancel</Button>
      </div>
    </form>
  )
}

/** A retired note: Undo puts it back; a refusal (undone already, the note changed since) shows its reason on the row. */
function RetiredNote({ item, ch }: { item: AttentionItem; ch: AttentionChallenger }) {
  const qc = useQueryClient()
  const undo = useMutation({
    mutationFn: () => api.undoChallengeAction(item.repo, ch.action_id ?? 0),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: qk.attention })
      void qc.invalidateQueries({ queryKey: ['repo', item.repo, 'brain'] })
      void qc.invalidateQueries({ queryKey: qk.challengeActions(item.repo) })
    },
  })
  if (undo.isSuccess) {
    return (
      <p role="status" data-testid="inbox-result" className="inline-flex items-center gap-1.5 text-sm font-medium text-status-ok-text">
        <CheckIcon aria-hidden className="size-4" />Undone. The note “{ch.title}” is back.
      </p>
    )
  }
  return (
    <>
      <h3 className="text-sm font-medium break-words" data-testid="inbox-title">“{ch.title}”</h3>
      {ch.why && <p className="text-sm break-words text-muted-foreground" data-testid="inbox-summary">{ch.why}</p>}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <Button type="button" size="sm" variant="outline" className={btn} data-testid="inbox-undo" disabled={undo.isPending} aria-busy={undo.isPending || undefined} aria-label={`Undo: put “${ch.title}” back`} onClick={() => undo.mutate()}>
          {undo.isPending ? <LoaderCircleIcon aria-hidden className="animate-spin" /> : <Undo2Icon aria-hidden />}Undo
        </Button>
        {ch.undo_until && <span className="text-xs text-muted-foreground" data-testid="inbox-until">until {dayLabel(ch.undo_until)}</span>}
      </div>
      {undo.isError && <p role="alert" data-testid="inbox-error" className="text-sm text-status-fail-text">{errText(undo.error)}</p>}
    </>
  )
}

/** A change that did not work: take it back, or open its card. */
function DidNotWork({ item, ch }: { item: AttentionItem; ch: AttentionChallenger }) {
  const qc = useQueryClient()
  const undo = useMutation({
    mutationFn: () => api.undoChallenge(item.repo, ch.challenge_id ?? 0),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: qk.attention })
      void qc.invalidateQueries({ queryKey: ['repo', item.repo, 'challenges'] })
    },
  })
  return (
    <>
      <h3 className="text-sm font-medium break-words" data-testid="inbox-title">{ch.title}</h3>
      <p className="text-sm text-muted-foreground" data-testid="inbox-summary">The change did not help. Take it back, or leave it as it is.</p>
      <div className="flex flex-col gap-2 sm:flex-row">
        <Button type="button" size="sm" variant="outline" className={btn} data-testid="inbox-undo" disabled={undo.isPending} onClick={() => undo.mutate()}>
          {undo.isPending ? <LoaderCircleIcon aria-hidden className="animate-spin" /> : <Undo2Icon aria-hidden />}Undo
        </Button>
        <Button size="sm" variant="ghost" className={btn} nativeButton={false} render={<Link to={`${repoPath(item.repo, '/challenger')}?open=${ch.challenge_id}`} data-testid="inbox-action" />}>Open the card</Button>
      </div>
      {undo.isError && <p role="alert" data-testid="inbox-error" className="text-sm text-status-fail-text">{errText(undo.error)}</p>}
    </>
  )
}

/** One Challenger item of the Inbox (#1203): "Your call", the "About you" owner card, a change that did not work, or a note it retired. */
export function ChallengerRow({ item, now }: { item: AttentionItem; now: number }) {
  const ch = item.challenger
  const [dismissing, setDismissing] = useState(false)
  if (!ch) return null
  const open = ch.look === 'requests' || ch.look === 'fact_check_approval' ? repoPath(item.repo, `/challenger/${ch.challenge_id}`) : `${repoPath(item.repo, '/challenger')}?open=${ch.challenge_id}`
  const waited = waitingLabel(item.since, now)
  const label = { your_call: 'Your call', owner: 'About you', did_not_work: 'Did not work', retired_note: 'Note retired by the Challenger', requests: 'The Challenger asks', fact_check_approval: 'Fact check to allow' }[ch.look]
  const when = ch.look === 'retired_note' && item.since ? dayLabel(item.since) : null
  return (
    <li
      tabIndex={-1} data-testid="inbox-row" data-kind={item.kind} data-id={item.id} data-look={ch.look}
      className="flex flex-col gap-2 rounded-xl border bg-card p-3 shadow-[var(--shadow-card)] outline-none focus-visible:ring-3 focus-visible:ring-ring/50 sm:p-4"
    >
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
        <ScaleIcon aria-hidden className="size-4 shrink-0 text-brand" />
        <strong data-testid="inbox-kind" className="text-sm text-foreground">{label}</strong>
        {ch.challenge_id != null && <span data-testid="inbox-number" className="font-mono">{chId(ch.challenge_id)}</span>}
        {when && <span>{when}</span>}
        <span data-testid="inbox-repo" className="inline-flex h-[18px] max-w-full items-center rounded-full bg-muted px-1.5 font-medium text-foreground/80"><span className="truncate">{item.repo_name}</span></span>
        {waited && ch.look !== 'retired_note' && <span data-testid="inbox-waiting" className="ml-auto inline-flex items-center gap-1 tabular-nums"><HourglassIcon aria-hidden className="size-3" />{waited}</span>}
      </p>
      {ch.look === 'retired_note' ? <RetiredNote item={item} ch={ch} /> : ch.look === 'did_not_work' ? <DidNotWork item={item} ch={ch} /> : (
        <>
          <h3 className="text-sm font-medium break-words" data-testid="inbox-title">{ch.title}</h3>
          {ch.look === 'owner' ? (
            <div className="flex flex-wrap items-center gap-1.5" data-testid="owner-cases">
              {ch.cases.map((t) => <span key={t} className="rounded-md border px-1.5 py-0.5 font-mono text-xs">#{t}</span>)}
              <span className="text-xs text-muted-foreground">{ch.case_count} {ch.case_count === 1 ? 'case' : 'cases'} in 30 days</span>
            </div>
          ) : ch.look === 'fact_check_approval' ? <p className="text-sm break-words text-muted-foreground" data-testid="inbox-summary">{item.summary}</p>
            : ch.claim && <p className="text-sm break-words text-muted-foreground" data-testid="inbox-summary">{ch.claim}</p>}
          {ch.look === 'owner' && <p className="text-xs text-muted-foreground">Dismiss with a reason and it becomes a ruling.</p>}
          {ch.look === 'requests' && (
            <p className="text-xs text-muted-foreground" data-testid="inbox-requests">
              {ch.request_count ?? 1} {(ch.request_count ?? 1) === 1 ? 'request waits' : 'requests wait'} for your answer: a web page or more budget for a second look.
            </p>
          )}
          {ch.look === 'your_call' && (
            <div className="flex flex-wrap items-center gap-1.5">
              <EvidenceChip level={ch.evidence_level} count={ch.evidence_count} />
              <CostChip amount={ch.cost_amount} unit={ch.cost_unit} />
            </div>
          )}
          {dismissing ? <DismissForm item={item} ch={ch} onClose={() => setDismissing(false)} /> : (
            <div className={cn('flex flex-col gap-2 sm:flex-row')}>
              <Button size="sm" className={btn} nativeButton={false} render={<Link to={open} data-testid="inbox-action" />}>
                {ch.look === 'owner' ? 'See the cases' : ch.look === 'requests' ? 'Open the card' : ch.look === 'fact_check_approval' ? 'Read the script' : 'Read and decide'}
              </Button>
              {(ch.look === 'your_call' || ch.look === 'owner') && <Button type="button" size="sm" variant="outline" className={btn} data-testid="challenger-dismiss" onClick={() => setDismissing(true)}>Dismiss…</Button>}
            </div>
          )}
        </>
      )}
    </li>
  )
}
