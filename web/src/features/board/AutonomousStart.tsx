// "Autonomous" in the Create task window (#1535): a goal, tickets (optional, the tabs of today), a limit, and the checks before
// the start. A red check says what to do. After a start the owner goes to the umbrella's page. Rendered by NewTicketDialog.
import { useState, type ReactNode } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router'
import { CircleCheckIcon, CircleXIcon, LoaderCircleIcon, PlusIcon, RefreshCwIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { ConfirmSheet } from '@/components/confirm-sheet'
import { api, HttpError, qk } from '@/lib/api/client'
import type { AutonomousStart as StartAnswer, NewTask, StartCheck } from '@/lib/api/types'
import { useCoarsePointer } from '@/features/editor/lib/hooks'
import { useAutoFocus } from '@/hooks/use-mobile'
import { MOD_LABEL } from '@/hooks/use-hotkey'
import { repoPath, useRepoId } from '@/lib/repo'
import { buildBody, type TicketTask } from './ticket-template'

export const DEFAULT_LIMIT = 150
const MAX_LIMIT = 10000

/** The tabs as the start's `new_tickets`. The client's key is random, the server keys the start by position. */
export function draftsOf(tasks: TicketTask[]): NewTask[] {
  return tasks.map((t) => ({
    key: t.id, title: t.draft.title.trim(), body: buildBody(t.draft), blocked_by: t.blockedBy, ...(t.premortem ? { premortem: t.premortem } : {}),
  }))
}

/** Why Start cannot be pressed, or '' when it can. Every ticket needs a title and one criterion, as in a normal save. */
export function startBlocked(o: { goal: string; limit: string; tasks: TicketTask[]; ticketsOpen: boolean; checks: StartCheck[] | undefined; checksError: boolean }): string {
  if (!o.goal.trim()) return 'Write the goal first.'
  const limit = Number(o.limit)
  if (!o.limit.trim() || !Number.isFinite(limit) || limit <= 0 || limit > MAX_LIMIT) return `The limit must be more than $0 and at most $${MAX_LIMIT}.`
  if (o.ticketsOpen) {
    const bad = o.tasks.findIndex((t) => !t.draft.title.trim() || !t.draft.acceptance.some((a) => a.trim()))
    if (bad >= 0) return `Ticket ${bad + 1} needs a title and one acceptance criterion, or close it.`
  }
  if (o.checksError) return 'The checks could not be read.'
  if (!o.checks) return 'Checking the repo…'
  const red = o.checks.filter((c) => !c.ok)
  if (red.length > 0) return `${red.length === 1 ? 'One check is' : `${red.length} checks are`} red: ${red[0].next || red[0].reason}.`
  return ''
}

function CheckRow({ c }: { c: StartCheck }) {
  return (
    <li data-testid={`check-${c.id}`} data-ok={c.ok} className="flex items-start gap-2 px-3 py-2 text-sm">
      {c.ok
        ? <CircleCheckIcon className="mt-0.5 size-4 shrink-0 text-status-ok-text" aria-label="Passed" />
        : <CircleXIcon className="mt-0.5 size-4 shrink-0 text-status-fail-text" aria-label="Failed" />}
      <span className="min-w-0 break-words">
        {c.reason}
        {!c.ok && c.next && <span className="mt-0.5 block font-medium text-status-fail-text">What to do: {c.next}</span>}
      </span>
    </li>
  )
}

export function AutonomousStart({
  tasks, ticketsOpen, onTicketsOpen, ticketsSlot, onCancel, goal, onGoal, limit, onLimit,
}: {
  /** the goal and the limit live in the dialog, so a close asks first and a switch to Tasks keeps them */
  goal: string
  onGoal: (v: string) => void
  limit: string
  onLimit: (v: string) => void
  tasks: TicketTask[]
  ticketsOpen: boolean
  onTicketsOpen: (open: boolean) => void
  /** today's `TaskTabs` and `TicketForm`, built by the dialog */
  ticketsSlot: ReactNode
  onCancel: () => void
}) {
  const repo = useRepoId()
  const navigate = useNavigate()
  const coarse = useCoarsePointer()
  const autoFocusOk = useAutoFocus()
  const [confirm, setConfirm] = useState(false)
  const [refusal, setRefusal] = useState<{ text: string; checks?: StartCheck[] } | null>(null)
  const checksQ = useQuery({ queryKey: qk.startChecks(repo), queryFn: () => api.getStartChecks(repo), retry: false, staleTime: 0, refetchOnWindowFocus: false })
  const checks = refusal?.checks ?? checksQ.data?.checks
  const blocked = startBlocked({ goal, limit, tasks, ticketsOpen, checks, checksError: checksQ.isError && !refusal?.checks })
  const start = useMutation<StartAnswer, Error>({
    mutationFn: () => api.startAutonomous(repo, {
      goal: goal.trim(), limit_usd: Number(limit), ...(ticketsOpen && tasks.length > 0 ? { new_tickets: draftsOf(tasks) } : {}),
    }),
    onSuccess: (r) => navigate(repoPath(repo, `/runs/${r.umbrella}/${r.run_seq ?? 1}`)),
    onError: (e) => {
      const body = e instanceof HttpError ? (e.body as { checks?: StartCheck[]; detail?: string } | null) : null
      setRefusal({ text: e.message, checks: body?.checks })
      setConfirm(false)
    },
  })
  const go = () => { setRefusal(null); start.mutate() }
  const press = () => {
    if (blocked || start.isPending) return
    if (coarse) setConfirm(true)
    else go()
  }
  return (
    <div
      className="flex min-h-0 flex-1 flex-col" data-testid="autonomous-start"
      onKeyDown={(e) => { if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); press() } }}
    >
      <div className="min-h-0 flex-1 space-y-5 overflow-y-auto p-4 sm:p-5">
        <p className="text-sm text-muted-foreground">It runs on its own and asks you nothing until the end: then you get one page to approve or send back.</p>
        <div className="space-y-1.5">
          <Label htmlFor="auto-goal">Goal</Label>
          <Textarea id="auto-goal" data-testid="auto-goal" rows={4} maxLength={4000} value={goal} onChange={(e) => onGoal(e.target.value)} disabled={start.isPending}
            placeholder="What must be true when it is done?" autoFocus={autoFocusOk} />
        </div>

        <div className="space-y-2" data-testid="auto-tickets">
          <div className="flex items-center justify-between gap-2">
            <Label>Tickets <span className="font-normal text-muted-foreground">(optional)</span></Label>
          </div>
          {ticketsOpen ? ticketsSlot : (
            <div className="space-y-1.5">
              <p className="text-sm text-muted-foreground">Without tickets the first one writes the contract and lists what is needed.</p>
              <Button type="button" variant="outline" className="max-sm:h-11" onClick={() => onTicketsOpen(true)} disabled={start.isPending} data-testid="auto-add-ticket">
                <PlusIcon aria-hidden /> Add a ticket
              </Button>
            </div>
          )}
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="auto-limit">Limit in dollars</Label>
          <Input id="auto-limit" data-testid="auto-limit" type="number" inputMode="decimal" min={1} max={MAX_LIMIT} step="1" value={limit} onChange={(e) => onLimit(e.target.value)}
            disabled={start.isPending} className="max-w-40" />
          <p className="text-xs text-muted-foreground">No new work starts at 85%. Only you can raise it.</p>
        </div>

        <section aria-labelledby="auto-checks-h" className="space-y-1.5" data-testid="auto-checks">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 id="auto-checks-h" className="text-sm font-medium">Checks before the start</h3>
            <Button type="button" variant="ghost" size="sm" className="max-sm:h-11" disabled={checksQ.isFetching} onClick={() => { setRefusal(null); void checksQ.refetch() }} data-testid="auto-checks-again">
              {checksQ.isFetching ? <LoaderCircleIcon className="animate-spin" aria-hidden /> : <RefreshCwIcon aria-hidden />} Check again
            </Button>
          </div>
          {checksQ.data && <p className="text-xs text-muted-foreground" data-testid="auto-board">It runs on the {checksQ.data.workflow_name} board.</p>}
          {checksQ.isPending && <p className="text-sm text-muted-foreground" role="status">Checking the repo…</p>}
          {checksQ.isError && !refusal?.checks && (
            <p role="alert" className="rounded-md border border-status-fail/40 bg-status-fail/10 px-3 py-2 text-sm break-words text-status-fail-text" data-testid="auto-checks-error">{(checksQ.error as Error).message}</p>
          )}
          {checks && <ul className="divide-y rounded-lg border bg-card">{checks.map((c) => <CheckRow key={c.id} c={c} />)}</ul>}
        </section>

        {refusal && !refusal.checks && (
          <p role="alert" data-testid="auto-refusal" className="rounded-md border border-status-fail/40 bg-status-fail/10 px-3 py-2 text-sm break-words text-status-fail-text">{refusal.text}</p>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2 border-t bg-muted/30 p-3 sm:p-4" data-testid="auto-footer">
        {blocked && <p className="w-full text-sm text-muted-foreground break-words" data-testid="auto-blocked">{blocked}</p>}
        <div className="ml-auto flex w-full gap-2 sm:w-auto">
          <Button type="button" variant="outline" className="max-sm:h-11 max-sm:flex-1" onClick={onCancel} disabled={start.isPending}>Cancel</Button>
          <Button type="button" className="max-sm:h-11 max-sm:flex-1" disabled={!!blocked || start.isPending} onClick={press} data-testid="auto-start">
            {start.isPending ? <LoaderCircleIcon className="animate-spin" aria-hidden /> : null}Start
            {!coarse && <kbd className="ml-1 hidden text-[10px] opacity-70 sm:inline">{MOD_LABEL}↵</kbd>}
          </Button>
        </div>
      </div>

      <ConfirmSheet
        open={confirm} title="Start autonomous?" confirmLabel="Start" pendingLabel="Starting…" pending={start.isPending} testId="auto-confirm" confirmTestId="auto-confirm-start"
        description={`It runs without asking you. The limit is $${Number(limit) || 0}.`} onCancel={() => setConfirm(false)} onConfirm={go}
      />
    </div>
  )
}
