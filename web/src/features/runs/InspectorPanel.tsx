// The umbrella run, the flight inspector (#828): the cross-ticket map, the journal, the notes it sent (with Undo) and
// what it chose not to act on.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CheckIcon, MessageSquareIcon, PauseCircleIcon, RadarIcon, RefreshCwIcon, Undo2Icon, XIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { MarkdownPreview } from '@/features/editor/inspector/MarkdownPreview'
import { api, qk } from '@/lib/api/client'
import type { InspectorNote, InspectorSuggestion, InspectorView, RunRecord } from '@/lib/api/types'
import { PHASE_TEXT } from '@/features/board/stack'
import { useRepoId } from '@/lib/repo'

function errMsg(e: unknown): string {
  return e instanceof Error ? e.message : String(e)
}

function stateOf(n: InspectorNote, view: InspectorView): { label: string; tone: string } {
  const undone = n.event_id != null && view.actions.some((a) => a.id === n.event_id && a.undone != null)
  if (n.state === 'hidden' || undone) return { label: 'Undone', tone: 'bg-muted text-muted-foreground' }
  if (n.state === 'pending') return { label: 'Suggested', tone: 'bg-status-warn/15 text-status-warn-text' }
  return { label: 'Sent', tone: 'bg-status-ok/15 text-status-ok-text' }
}

const SUGGESTION_STATE: Record<InspectorSuggestion['state'], { label: string; tone: string }> = {
  waiting: { label: 'Needs your decision', tone: 'bg-status-warn/15 text-status-warn-text' },
  approved: { label: 'Approved', tone: 'bg-status-ok/15 text-status-ok-text' },
  dismissed: { label: 'Dismissed', tone: 'bg-muted text-muted-foreground' },
}

/** One pause or re-plan the inspector suggests (#829): the reason, the evidence, the affected ticket, Approve / Dismiss. */
function SuggestionCard({
  s, busy, onApprove, onDismiss, onUndo, readOnly = false,
}: { s: InspectorSuggestion; busy: boolean; onApprove: () => void; onDismiss: () => void; onUndo: () => void; readOnly?: boolean }) {
  const st = s.undone ? { label: 'Undone', tone: 'bg-muted text-muted-foreground' } : SUGGESTION_STATE[s.state]
  const Icon = s.kind === 'pause' ? PauseCircleIcon : RefreshCwIcon
  const what = s.kind === 'pause' ? 'Pause' : s.kind === 'replan' ? 'Send back for a new plan' : 'Run this umbrella as one'
  return (
    <li data-testid="inspector-suggestion" data-state={s.state} className="space-y-1.5 rounded-md border bg-background px-3 py-2">
      <div className="flex flex-wrap items-center gap-2">
        <Icon className="size-3.5 shrink-0 text-muted-foreground" aria-hidden />
        <span className="font-medium">{s.kind === 'run_as_one' ? what : `${what}: #${s.sibling}`}</span>
        {s.source != null && <span className="text-xs text-muted-foreground">after a change in #{s.source}</span>}
        <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${st.tone}`}>{st.label}</span>
      </div>
      <p className="break-words" data-testid="inspector-suggestion-reason">{s.reason}</p>
      {s.ci_warning && s.state === 'waiting' && (
        <p className="break-words text-xs font-medium text-status-warn-text" data-testid="inspector-suggestion-ci-warning">
          {s.ci_warning}
        </p>
      )}
      <p className="text-xs break-words text-muted-foreground" data-testid="inspector-suggestion-evidence">
        Evidence: {s.evidence.length > 0 ? s.evidence.join(', ') : 'none'}.{s.result && ` ${s.result}`}
      </p>
      {s.state === 'waiting' && !readOnly && (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" className="max-md:h-11" disabled={busy} onClick={onApprove} data-testid="inspector-approve">
            <CheckIcon aria-hidden /> Approve
          </Button>
          <Button size="sm" variant="outline" className="max-md:h-11" disabled={busy} onClick={onDismiss} data-testid="inspector-dismiss">
            <XIcon aria-hidden /> Dismiss
          </Button>
        </div>
      )}
      {s.state === 'approved' && !s.undone && s.event_id != null && (
        <Button size="sm" variant="outline" className="max-md:h-11" disabled={busy} onClick={onUndo} data-testid="inspector-suggestion-undo">
          <Undo2Icon aria-hidden /> Undo
        </Button>
      )}
    </li>
  )
}

/** `autonomous`: the umbrella asks nobody (#1535), so the panel is a closed, read-only note: no Approve, Dismiss, Send note or Check again. */
export function InspectorPanel({ record, autonomous = false }: { record: RunRecord; autonomous?: boolean }) {
  const repo = useRepoId()
  const qc = useQueryClient()
  const number = Number(record.ticket)
  const key = qk.inspector(repo, record.ticket, record.seq)
  const q = useQuery({ queryKey: key, queryFn: () => api.getInspector(repo, number), enabled: record.kind === 'umbrella' })
  const refresh = () => qc.invalidateQueries({ queryKey: key })
  const undo = useMutation({
    mutationFn: (id: number) => api.undoManagerEvent(repo, id),
    onSuccess: (r) => { toast.success(r.message || 'Note hidden'); void refresh() },
    onError: (e) => toast.error('Could not undo the note', { description: errMsg(e) }),
  })
  const send = useMutation({
    mutationFn: (id: string) => api.sendInspectorNote(repo, number, id),
    onSuccess: (r) => { toast.success(r.message || 'Note sent'); void refresh() },
    onError: (e) => toast.error('Could not send the note', { description: errMsg(e) }),
  })
  const retry = useMutation({
    mutationFn: () => api.retryIntegration(repo, number),
    onSuccess: (r) => { toast.success(r.message || 'Checking again'); void refresh(); void qc.invalidateQueries({ queryKey: ['repo', repo] }) },
    onError: (e) => toast.error('Could not retry', { description: errMsg(e) }),
  })
  const approve = useMutation({
    mutationFn: (key: string) => api.applyManagerOption(repo, key, 0),
    onSuccess: (r) => { toast.success(r.message || 'Done'); void refresh(); void qc.invalidateQueries({ queryKey: ['repo', repo] }) },
    onError: (e) => toast.error('Could not approve', { description: errMsg(e) }),
  })
  const dismiss = useMutation({
    mutationFn: (key: string) => api.dismissManagerProblem(repo, key),
    onSuccess: () => { toast.success('Dismissed: not suggested again for this cause'); void refresh(); void qc.invalidateQueries({ queryKey: ['repo', repo] }) },
    onError: (e) => toast.error('Could not dismiss', { description: errMsg(e) }),
  })
  if (record.kind !== 'umbrella') return null
  const view = q.data
  const panel = (
    <section aria-label="Umbrella inspector" data-testid="inspector" className="space-y-4 rounded-lg border bg-card px-3 py-3 text-sm sm:px-4">
      <header className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="inline-flex items-center gap-1.5 font-medium text-foreground">
          <RadarIcon className="size-4" aria-hidden /> Flight inspector
        </span>
        <span className="text-xs text-muted-foreground" data-testid="inspector-state">
          {view == null ? 'Loading…' : view.pending_events > 0 ? `${view.pending_events} sibling event(s) to read` : view.parked ? 'Parked: it wakes on a sibling event' : 'Working'}
        </span>
      </header>

      {view?.mode === 'integrated' && (
        <div data-testid="inspector-mode" className="flex flex-wrap items-center gap-2 text-xs">
          <span className="min-w-0 break-words rounded-md bg-brand/10 px-2 py-1 font-medium text-brand">
            Run as one on {view.branch ?? 'the integration branch'}: {PHASE_TEXT[view.phase ?? 'subs'] ?? view.phase}
          </span>
          {view.phase === 'stuck' && !autonomous && (
            <Button size="sm" variant="outline" className="max-md:h-11" disabled={retry.isPending} onClick={() => retry.mutate()} data-testid="inspector-retry">
              <RefreshCwIcon aria-hidden /> Check again
            </Button>
          )}
        </div>
      )}

      {q.isError && <p className="text-status-fail-text" role="alert">Could not load the inspector: {errMsg(q.error)}</p>}

      {view && (
        <>
          {(view.suggestions?.length ?? 0) > 0 && (
            <div data-testid="inspector-suggestions" className="space-y-1.5">
              <h3 className="text-[11px] font-medium tracking-wide text-muted-foreground uppercase">Pause and re-plan suggestions</h3>
              <ul className="space-y-2">
                {view.suggestions.map((s) => (
                  <SuggestionCard
                    key={s.key}
                    s={s}
                    readOnly={autonomous}
                    busy={approve.isPending || dismiss.isPending || undo.isPending}
                    onApprove={() => approve.mutate(s.key)}
                    onDismiss={() => dismiss.mutate(s.key)}
                    onUndo={() => undo.mutate(s.event_id!)}
                  />
                ))}
              </ul>
            </div>
          )}

          <div data-testid="inspector-map" className="space-y-1.5">
            <h3 className="text-[11px] font-medium tracking-wide text-muted-foreground uppercase">Cross-ticket map</h3>
            {view.map_md.trim() ? <div className="rounded-md border bg-background px-3 py-2"><MarkdownPreview source={view.map_md} /></div>
              : <p className="text-muted-foreground">The map is written when the inspector reads the sub-tickets.</p>}
          </div>

          <div data-testid="inspector-notes" className="space-y-1.5">
            <h3 className="text-[11px] font-medium tracking-wide text-muted-foreground uppercase">Notes to siblings</h3>
            {view.notes.length === 0 && <p className="text-muted-foreground">No note yet. It writes one only when the evidence names a sibling’s files, contract or plan.</p>}
            <ul className="space-y-2">
              {view.notes.map((n) => {
                const st = stateOf(n, view)
                const undoable = st.label === 'Sent' && n.event_id != null
                return (
                  <li key={n.id} data-testid="inspector-note" className="space-y-1.5 rounded-md border bg-background px-3 py-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <MessageSquareIcon className="size-3.5 shrink-0 text-muted-foreground" aria-hidden />
                      <span className="font-medium">To #{n.sibling}</span>
                      {n.source != null && <span className="text-xs text-muted-foreground">from #{n.source}</span>}
                      <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${st.tone}`}>{st.label}</span>
                      <div className="ml-auto flex gap-2">
                        {n.state === 'pending' && !autonomous && (
                          <Button size="sm" disabled={send.isPending} onClick={() => send.mutate(n.id)} data-testid="inspector-send">Send note</Button>
                        )}
                        {undoable && !autonomous && (
                          <Button size="sm" variant="outline" disabled={undo.isPending} onClick={() => undo.mutate(n.event_id!)} data-testid="inspector-undo">
                            <Undo2Icon aria-hidden /> Undo
                          </Button>
                        )}
                      </div>
                    </div>
                    <MarkdownPreview source={n.text} />
                    <p className="text-xs break-words text-muted-foreground">
                      Why: {n.why || n.cause}. Evidence: {[...n.evidence.files, n.evidence.contract, n.evidence.plan_ref].filter(Boolean).join(', ') || 'none'}.
                      {n.delivered && ` Delivered: ${n.delivered}.`}
                    </p>
                  </li>
                )
              })}
            </ul>
          </div>

          <div data-testid="inspector-skipped" className="space-y-1.5">
            <h3 className="text-[11px] font-medium tracking-wide text-muted-foreground uppercase">Chose not to act on</h3>
            {view.skipped.length === 0 ? <p className="text-muted-foreground">Nothing so far.</p> : (
              <ul className="space-y-1">
                {view.skipped.map((s, i) => (
                  <li key={`${s.at}-${i}`} className="break-words"><span className="font-medium">{s.what}</span> <span className="text-muted-foreground">{s.why}</span></li>
                ))}
              </ul>
            )}
          </div>

          <details data-testid="inspector-journal" className="space-y-1.5">
            <summary className="cursor-pointer text-[11px] font-medium tracking-wide text-muted-foreground uppercase max-md:py-1.5">Journal</summary>
            {view.journal_md.trim() ? <div className="mt-1.5 rounded-md border bg-background px-3 py-2"><MarkdownPreview source={view.journal_md} /></div>
              : <p className="mt-1.5 text-muted-foreground">Empty.</p>}
          </details>
        </>
      )}
    </section>
  )
  if (!autonomous) return panel
  return (
    <details data-testid="inspector-folded" className="rounded-lg border bg-card text-sm">
      <summary className="flex min-h-11 cursor-pointer items-center gap-2 px-3 text-muted-foreground sm:px-4">
        <RadarIcon className="size-4" aria-hidden /> Flight inspector: read only, this umbrella asks nobody
      </summary>
      <div className="p-2 sm:p-3">{panel}</div>
    </details>
  )
}
