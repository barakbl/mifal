import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { useHotkey } from '@/hooks/use-hotkey'
import type { Autonomy, CloseRequest, TriagePriority, TriageTicket, WorkflowSummary } from '@/lib/api/types'
import { triageExitPath, triageTicketPath } from '@/lib/repo'
import { ActionBar } from './ActionBar'
import { AutonomyField } from '@/features/autonomy/AutonomyField'
import { BoardStep } from './BoardStep'
import { LabelsStep } from './LabelsStep'
import { actionLabels, activeBoards, boardName, draftFromTicket, PRIORITIES, suggestedOptions, type Draft, type Step, willSave } from './lib'
import { CloseDialog } from './CloseDialog'
import { useCloseTickets, useTriageAge } from './hooks'
import { PriorityStep } from './PriorityStep'
import { ShortcutHint } from './ShortcutHint'
import { Stepper } from './Stepper'
import { TicketHeader } from './TicketHeader'
import { useTriageSave } from './useTriage'

function DigitKey({ n, onPress, enabled }: { n: number; onPress: (i: number) => void; enabled: boolean }) {
  useHotkey(String(n), (e) => { if (!popupOpen(e)) onPress(n - 1) }, { enabled })
  return null
}

/** True while a button, link or radio has the focus: Enter then belongs to it. */
const controlFocused = () => {
  const el = document.activeElement as HTMLElement | null
  return !!el && el !== document.body && (['BUTTON', 'A', 'SELECT'].includes(el.tagName) || el.getAttribute('role') === 'radio')
}

/** True while a select/menu popup is open or the event comes from one: its keys belong to it. */
const popupOpen = (e?: KeyboardEvent) =>
  !!(e?.target as HTMLElement | null)?.closest?.('[role=listbox],[role=option],[role=menu],[role=dialog]') ||
  !!document.querySelector('[role=listbox]')

export interface FlowProps {
  repo: string
  repoName: string
  ticket: TriageTicket
  boards: WorkflowSummary[]
  /** the tickets after this one in the queue */
  upNext: TriageTicket[]
  /** the numbers of the queue, handed on to the next ticket */
  queue: number[] | null
  /** #623: the level picked for all in the bulk bar ("Triage selected"); null = each ticket's own suggestion */
  level?: Autonomy | null
}

/** One ticket. Keyed by its number by the page, so every ticket starts from its own draft. */
export function TriageFlow({ repo, repoName, ticket, boards, upNext, queue, level = null }: FlowProps) {
  const navigate = useNavigate()
  const age = useTriageAge()
  const exit = triageExitPath(repo, age)
  const save = useTriageSave(repo)
  const [step, setStep] = useState<Step>('board')
  const [draft, setDraft] = useState<Draft>(() => ({ ...draftFromTicket(ticket), ...(level ? { autonomy: level } : {}) }))
  const alertRef = useRef<HTMLDivElement>(null)
  const [closeOpen, setCloseOpen] = useState(false)
  const [closeError, setCloseError] = useState<string | null>(null)
  const closer = useCloseTickets()
  const next = upNext[0]
  const saving = save.isPending
  const options = useMemo(() => suggestedOptions(ticket.suggestion), [ticket.suggestion])
  const active = useMemo(() => activeBoards(boards), [boards])
  const label = draft.board ? boardName(boards, draft.board) : null

  useEffect(() => {
    if (save.isError) alertRef.current?.focus()
  }, [save.isError])

  const goNext = () => navigate(next ? triageTicketPath(repo, next.number) : exit, next ? { state: { queue, age, ...(level ? { level } : {}) } } : undefined)

  const doClose = (body: CloseRequest) => {
    setCloseError(null)
    closer.mutate({ tickets: [{ repo, number: ticket.number }], body }, {
      onSuccess: (out) => {
        if (out.failed.length) { setCloseError(out.failed[0].message); return }
        setCloseOpen(false)
        toast.success(`Closed #${ticket.number}`, { description: 'You can undo it from Recently triaged.' })
        goNext()
      },
    })
  }

  const doSave = (ready = false) => {
    if (!draft.board || saving) return
    const board = draft.board
    save.mutate(
      { number: ticket.number, body: { board, priority: draft.priority, labels: draft.labels, ...(draft.autonomy ? { autonomy: draft.autonomy } : {}), ...(ready ? { ready } : {}) } },
      {
        onSuccess: (res) => {
          if (res.ready_error) toast.warning(`Triaged #${ticket.number} to ${boardName(boards, board)}, but it did not move to Ready`, { description: `${res.ready_error}. It is in Backlog; start it from the board.` })
          else if (ready) toast.success(`Triaged #${ticket.number} and moved it to Ready`, { description: "It can't be undone: a run has started." })
          else toast.success(`Triaged #${ticket.number} to ${boardName(boards, board)}`, { description: 'You can undo it from Recently triaged.' })
          if (next) navigate(triageTicketPath(repo, next.number), { state: { queue, age, ...(level ? { level } : {}) } })
          else navigate(exit)
        },
      },
    )
  }

  const accepting = step === 'board' && !!ticket.suggestion && draft.board === ticket.suggestion.board
  const labels = actionLabels(step, { accepting, isLast: !next })
  const primary = () => (step === 'priority' ? setStep('labels') : doSave())
  const secondary = () => { if (step !== 'priority') doSave(true) }
  const canPrimary = step === 'priority' || !!draft.board

  const pick = (i: number) => {
    if (step === 'priority') {
      const p = PRIORITIES[i]
      if (p) setDraft((d) => ({ ...d, priority: p }))
    } else if (step === 'labels') {
      const l = ticket.labels[i]
      if (l) setDraft((d) => ({ ...d, labels: d.labels.includes(l) ? d.labels.filter((x) => x !== l) : [...d.labels, l] }))
    } else {
      const id = ticket.suggestion ? options[i]?.id : active.length <= 6 ? active[i]?.meta.id : undefined
      if (id) setDraft((d) => ({ ...d, board: id }))
    }
  }
  const keys = !saving && !closeOpen
  useHotkey('enter', (e) => { if (!popupOpen(e) && !controlFocused() && canPrimary) primary() }, { enabled: keys, preventDefault: false })
  useHotkey('shift+enter', (e) => { if (!popupOpen(e) && !controlFocused() && canPrimary) secondary() }, { enabled: keys, preventDefault: false })
  useHotkey('s', (e) => { if (!popupOpen(e)) goNext() }, { enabled: keys })
  useHotkey('x', (e) => { if (!popupOpen(e)) setCloseOpen(true) }, { enabled: keys })
  useHotkey('escape', (e) => { if (!popupOpen(e)) navigate(exit) }, { enabled: keys, preventDefault: false })

  const values: Record<Step, string> = {
    board: label ?? 'Not chosen',
    priority: draft.priority,
    labels: draft.labels.length ? draft.labels.join(', ') : 'None',
  }
  const position = queue ? `${queue.indexOf(ticket.number) + 1} of ${queue.length}` : null

  return (
    <>
      {Array.from({ length: 9 }, (_, i) => <DigitKey key={i} n={i + 1} onPress={pick} enabled={keys} />)}
      <div className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-4">
        <div className="flex items-center justify-between text-sm text-muted-foreground">
          <span>Triage{position && queue && queue.includes(ticket.number) ? ` · ${position}` : ''}</span>
          <span>{upNext.length > 0 ? `${upNext.length} more after this` : 'Last one'}</span>
        </div>
        <TicketHeader ticket={ticket} repoName={repoName} />
        {/* only this row is sticky: just under the app top bar (h-14), so it never covers the ticket header */}
        <div className="sticky top-[calc(3.5rem+var(--safe-top))] z-20 -mx-4 border-b bg-background/95 px-4 py-2 backdrop-blur sm:-mx-6 sm:px-6">
          <Stepper step={step} values={values} onPick={setStep} />
        </div>
        {save.isError && (
          <div
            ref={alertRef} role="alert" tabIndex={-1} data-testid="triage-error"
            className="flex flex-col gap-2 rounded-lg border border-destructive bg-destructive/5 p-3 text-sm outline-none sm:flex-row sm:items-center sm:justify-between"
          >
            <div>
              <p className="font-medium text-destructive">Triage not saved</p>
              <p className="break-words text-muted-foreground">{save.error instanceof Error && save.error.message ? save.error.message : 'The server refused.'} Your choices are kept.</p>
            </div>
            <Button type="button" variant="outline" size="sm" onClick={() => doSave(save.variables?.body.ready ?? false)} className="max-md:h-11 max-md:px-4">Retry</Button>
          </div>
        )}
        <div className="flex flex-col gap-4 pb-2">
          {step === 'board' && <BoardStep suggestion={ticket.suggestion} boards={boards} board={draft.board} onPick={(board) => setDraft((d) => ({ ...d, board }))} />}
          {step === 'board' && (
            <AutonomyField
              board={draft.board} value={draft.autonomy ?? null} onChange={(autonomy) => setDraft((d) => ({ ...d, autonomy }))}
              suggested={ticket.suggestion?.autonomy ?? null} reason={ticket.suggestion?.autonomy_reason ?? ''}
            />
          )}
          {step === 'priority' && <PriorityStep priority={draft.priority} onPick={(priority: TriagePriority) => setDraft((d) => ({ ...d, priority }))} />}
          {step === 'labels' && <LabelsStep repo={repo} labels={draft.labels} suggested={ticket.labels} onPrimary={() => { if (canPrimary) primary() }} onSecondary={() => { if (canPrimary) secondary() }} onChange={(l) => setDraft((d) => ({ ...d, labels: l }))} />}
          <ShortcutHint step={step} />
        </div>
      </div>
      <CloseDialog
        open={closeOpen} title={String(ticket.number)} count={1} pending={closer.isPending} error={closeError}
        onConfirm={doClose} onCancel={() => setCloseOpen(false)}
      />
      <ActionBar
        labels={labels}
        summary={willSave(label, draft)}
        saving={saving}
        canPrimary={canPrimary}
        canBack={step !== 'board'}
        onPrimary={primary}
        onSecondary={secondary}
        onSkip={goNext}
        onClose={() => { setCloseError(null); setCloseOpen(true) }}
        onCustomise={() => setStep('priority')}
        onBack={() => setStep(step === 'labels' ? 'priority' : 'board')}
      />
    </>
  )
}
