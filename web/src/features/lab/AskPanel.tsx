import { ExternalLinkIcon, LoaderCircleIcon } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Button } from '@/components/ui/button'
import { useCreateIssue } from '@/hooks/use-runtime'
import { createdNotPlacedOf } from '@/lib/api/created-not-placed'
import type { LabAsk, LabAskResult } from '@/lib/api/types'
import { formatCost } from '@/lib/format-run'
import { friendlyModel } from '@/lib/models'
import { ErrorBox } from './ErrorBox'
import { effortName } from './lib'
import { TextAreaField } from './WizardFields'

const BTN = 'h-9 px-3 max-md:h-11 pointer-coarse:h-11'
const BOX = 'grid gap-3 rounded-lg border bg-muted/50 p-4'
export const ASK_MAX = 1000

const TITLE_OF: Record<NonNullable<LabAsk['code']>, string> = {
  agent_failed: 'The question could not be answered.',
  draft_refused: 'mifal could not make a valid draft from the question.',
  cost_limit: 'The question reached its cost limit.',
  usage_limit: 'The Claude usage limit is reached.',
  cancelled: 'The question was cancelled.',
}

/** What one question cost, said the same on every answer (#1462, d5): it counts in no experiment's budget. */
export function AskCost({ ask }: { ask: Pick<LabAsk, 'cost_usd' | 'max_usd'> }) {
  return <p data-testid="ask-cost" className="text-sm text-muted-foreground">This question cost {formatCost(ask.cost_usd)} of at most {formatCost(ask.max_usd)}. It counts in no experiment's budget.</p>
}

export interface AskPanelProps {
  repo: string
  /** the question in the address: its data, once read */
  ask: LabAsk | undefined
  /** the address names a question that mifal does not know any more (mifal was restarted) */
  gone: boolean
  /** a question is in the address and nothing was read yet, or it is still running */
  busy: boolean
  loadError: Error | null
  question: string
  onQuestion: (v: string) => void
  onAsk: () => void
  starting: boolean
  startError: Error | null
  onCancel: () => void
  cancelling: boolean
  /** back to an empty question: the address loses the question */
  onClear: () => void
  /** the plan fills the form (a missing block's nearest test) */
  onUse: () => void
  /** the form cannot hold the plan: it is shown as facts and saved as it is */
  facts: boolean
  onSavePlan: () => void
  savingPlan: boolean
  savePlanError: Error | null
}

/**
 * The first step's way in (#1462): one question in plain words, and mifal drafts the test, says which block is missing, or says why it
 * cannot be tested. While a question runs this replaces the fields; the form below stays what it was.
 */
export function AskPanel(p: AskPanelProps) {
  const ask = p.ask
  if (p.gone) {
    return (
      <div className={BOX} data-testid="ask-gone">
        <ErrorBox title="This question is gone." hint="mifal was restarted, so it forgot the question. Ask it again." message="" />
        <div><Button id="ask-again" type="button" variant="outline" onClick={p.onClear} className={BTN}>Ask again</Button></div>
      </div>
    )
  }
  if (p.busy) return <Waiting {...p} />
  if (ask && ask.state === 'done' && ask.result) {
    const r = ask.result
    if (r.answer === 'cannot_test') return <Cannot ask={ask} r={r} onClear={p.onClear} />
    if (r.answer === 'missing_block') return <Missing {...p} ask={ask} r={r} />
    // a draft that fills the form is shown by the form itself; one the form cannot hold is shown here as facts
    return p.facts ? <PlanFacts {...p} ask={ask} r={r} /> : null
  }
  return (
    <>
      {ask && (ask.state === 'failed' || ask.state === 'cancelled') ? <Failed ask={ask} /> : null}
      <AskForm {...p} />
    </>
  )
}

function AskForm({ question, onQuestion, onAsk, starting, startError }: AskPanelProps) {
  const [error, setError] = useState('')
  function submit(e: FormEvent) {
    e.preventDefault()
    if (starting) return
    const q = question.trim()
    if (!q) return setError('Write what you want to find out.')
    if (q.length > ASK_MAX) return setError(`Use at most ${ASK_MAX} characters.`)
    setError('')
    onAsk()
  }
  return (
    <div className="grid gap-3" data-testid="ask-form">
      <form noValidate onSubmit={submit} className="grid gap-3">
        <TextAreaField
          name="ask" label="What do you want to find out?" rows={2} value={question} onChange={(v) => { setError(''); onQuestion(v) }}
          hint="Ask in your own words, for example: do brain notes help the Planner? One question costs at most $0.50." error={error}
        />
        {startError ? <ErrorBox title="The question was not asked." hint="Nothing was spent." message={startError.message} /> : null}
        <div>
          <Button id="ask-submit" type="submit" disabled={starting} className={BTN}>
            {starting ? <><LoaderCircleIcon aria-hidden className="animate-spin" />Asking</> : 'Draft the test'}
          </Button>
        </div>
      </form>
      <p className="text-sm text-muted-foreground" data-testid="ask-or">Or fill in the form yourself:</p>
    </div>
  )
}

function Waiting({ ask, question, onCancel, cancelling, loadError }: AskPanelProps) {
  return (
    <div className={BOX} data-testid="ask-waiting">
      <p className="text-sm text-muted-foreground">Your question</p>
      <p className="[overflow-wrap:anywhere]">{ask?.question ?? question}</p>
      <p role="status" className="flex items-center gap-2 font-semibold"><LoaderCircleIcon aria-hidden className="size-4 shrink-0 animate-spin" />mifal is drafting the test</p>
      <p className="text-sm text-muted-foreground">This can take a minute or two. You can leave this page and come back.</p>
      {loadError ? <p className="text-sm text-muted-foreground">The answer could not be read just now. mifal tries again by itself.</p> : null}
      <div><Button id="ask-cancel" type="button" variant="outline" onClick={onCancel} disabled={cancelling} className={BTN}>{cancelling ? 'Cancelling' : 'Cancel'}</Button></div>
    </div>
  )
}

function Failed({ ask }: { ask: LabAsk }) {
  const code = ask.code ?? (ask.state === 'cancelled' ? 'cancelled' : 'agent_failed')
  const hint = ask.state === 'cancelled' ? `Part of the ${formatCost(ask.max_usd)} may already be spent. It counts in no experiment's budget.` : `Nothing was saved. The question may cost at most ${formatCost(ask.max_usd)}, and it counts in no experiment's budget.`
  return <ErrorBox className="mb-3" title={TITLE_OF[code]} hint={hint} message={ask.error} />
}

function Cannot({ ask, r, onClear }: { ask: LabAsk; r: LabAskResult; onClear: () => void }) {
  return (
    <div className={BOX} data-testid="ask-cannot">
      <p className="text-sm text-muted-foreground">Your question</p>
      <p className="[overflow-wrap:anywhere]">{ask.question}</p>
      <h4 className="font-semibold">This cannot be tested.</h4>
      <p className="[overflow-wrap:anywhere]">{r.reason}</p>
      <p className="text-muted-foreground [overflow-wrap:anywhere]">{r.explore_note}</p>
      <AskCost ask={ask} />
      <div><Button id="ask-else" type="button" variant="outline" onClick={onClear} className={BTN}>Ask something else</Button></div>
    </div>
  )
}

const modelEffort = (s: { model: string | null; effort: string | null } | undefined) => (s ? [s.model ? friendlyModel(s.model) : '', s.effort ? effortName(s.effort) : ''].filter(Boolean).join(', ') : '')

/** One side of the change in words: the setting that differs (notes, turns, instructions), else the model and the effort. */
function sideWords(plan: Record<string, unknown>, which: 'a' | 'b', side: { model: string | null; effort: string | null } | undefined): string {
  const change = (plan.change ?? {}) as { field?: string; a?: unknown; b?: unknown }
  const v = change[which]
  switch (change.field) {
    case 'planner_brain_notes': return v === true ? 'with the brain notes' : v === false ? 'without the brain notes' : ''
    case 'planner_turns': return typeof v === 'number' ? `at most ${v} turns` : ''
    case 'planner_instructions': {
      const o = (typeof v === 'object' && v !== null ? v : {}) as { source?: string; ref?: string; name?: string }
      return o.source === 'today' ? "today's instructions" : o.source === 'commit' ? `the instructions of commit ${String(o.ref ?? '').slice(0, 10)}` : `the instructions in ${o.name || 'a given text'}`
    }
    default: return modelEffort(side)
  }
}

const FRACTIONS = ['file_match', 'right_files', 'recall', 'precision']
const UNIT_WORDS: Record<string, string> = { cost_usd: 'dollars', minutes: 'minutes', turns: 'turns' }

/** The smallest difference in the unit of the main measure: points for a fraction, else the unit of the measure. */
function minWords(plan: Record<string, unknown>): string {
  const min = Number(plan.min_difference)
  if (!plan.min_difference || Number.isNaN(min)) return 'none chosen'
  const measure = String(plan.main_measure ?? '')
  if (FRACTIONS.includes(measure)) return `${Number((min * 100).toFixed(2))} points`
  if (measure === 'cost_usd') return formatCost(min)
  const [top, bottom] = measure.split('/')
  if (bottom) return `${min} ${UNIT_WORDS[top] ?? top} per ${bottom === 'hits' ? 'right file' : bottom.replace(/_/g, ' ')}`
  return `${min} ${UNIT_WORDS[measure] ?? measure}`
}

/** The plan as facts, with the reason for each part (a plan the form cannot hold, and the nearest test of a missing block). */
function PlanList({ r }: { r: LabAskResult }) {
  const plan = r.plan ?? {}
  const change = (plan.change ?? {}) as { field?: string }
  const rows: [string, string, string | undefined][] = [
    ['The question', String(plan.question ?? ''), undefined],
    ['The one change', `${String(change.field ?? '').replace(/_/g, ' ')}: A ${sideWords(plan, 'a', r.sides?.a)}. B ${sideWords(plan, 'b', r.sides?.b)}.`, r.why.blocks],
    ['What you expect', String(plan.h1 ?? ''), r.why.h1],
    ['If the change does nothing', String(plan.h0 ?? ''), r.why.h0],
    ['Smallest difference worth having', minWords(plan), r.why.min_difference],
    ['Tickets', String(plan.tickets ?? ''), r.why.tickets],
    ['Most it may spend', formatCost(plan.budget_usd as number), r.why.budget],
  ]
  return (
    <dl className="grid gap-3" data-testid="ask-plan">
      {rows.map(([k, v, why]) => (
        <div key={k} className="min-w-0">
          <dt className="text-sm text-muted-foreground">{k}</dt>
          <dd className="[overflow-wrap:anywhere]">{v}</dd>
          {why ? <dd className="text-sm text-muted-foreground [overflow-wrap:anywhere]">Why: {why}</dd> : null}
        </div>
      ))}
      {r.warnings.map((w) => <p key={w} role="note" className="text-sm [overflow-wrap:anywhere]">{w}</p>)}
    </dl>
  )
}

function PlanFacts({ ask, r, onSavePlan, savingPlan, savePlanError, onClear }: AskPanelProps & { ask: LabAsk; r: LabAskResult }) {
  return (
    <div className={BOX} data-testid="ask-facts">
      <h4 className="font-semibold">mifal drafted a test</h4>
      <p className="text-muted-foreground">The step-by-step form cannot show this plan without changing it, so it is shown here as it is. Nothing is saved yet.</p>
      <PlanList r={r} />
      <AskCost ask={ask} />
      {savePlanError ? <ErrorBox title="The draft was not saved." hint="Nothing was saved and nothing was spent." message={savePlanError.message} /> : null}
      <div className="flex flex-wrap gap-2">
        <Button id="ask-save-plan" type="button" onClick={onSavePlan} disabled={savingPlan} className={BTN}>{savingPlan ? <><LoaderCircleIcon aria-hidden className="animate-spin" />Saving draft</> : 'Save draft'}</Button>
        <Button id="ask-else" type="button" variant="outline" onClick={onClear} disabled={savingPlan} className={BTN}>Ask something else</Button>
      </div>
    </div>
  )
}

function Missing({ repo, ask, r, onUse, facts, onSavePlan, savingPlan, savePlanError, onClear }: AskPanelProps & { ask: LabAsk; r: LabAskResult }) {
  const ticket = r.ticket!
  return (
    <div className="grid gap-4" data-testid="ask-missing">
      <div className={BOX}>
        <h4 className="font-semibold">Not with today's blocks.</h4>
        <p className="[overflow-wrap:anywhere]"><span className="font-medium">{r.missing?.block}</span> is missing.</p>
        <p className="text-muted-foreground [overflow-wrap:anywhere]">{r.missing?.why}</p>
        <AskCost ask={ask} />
      </div>
      <div className={BOX}>
        <h4 className="font-semibold">The nearest test that is possible</h4>
        <PlanList r={r} />
        {savePlanError ? <ErrorBox title="The draft was not saved." hint="Nothing was saved and nothing was spent." message={savePlanError.message} /> : null}
        <div className="flex flex-wrap gap-2">
          {facts
            ? <Button id="ask-save-plan" type="button" onClick={onSavePlan} disabled={savingPlan} className={BTN}>{savingPlan ? <><LoaderCircleIcon aria-hidden className="animate-spin" />Saving draft</> : 'Save draft'}</Button>
            : <Button id="ask-use" type="button" onClick={onUse} className={BTN}>Use this test</Button>}
        </div>
      </div>
      <MissingTicket repo={repo} askId={ask.id} ticket={ticket} />
      <div><Button id="ask-else" type="button" variant="outline" onClick={onClear} className={BTN}>Ask something else</Button></div>
    </div>
  )
}

const ticketKey = (repo: string, askId: string) => `mifal.lab.ask.ticket.${repo}.${askId}`
interface Opened { number: number; url: string; placed: boolean }

function readOpened(key: string): Opened | null {
  try {
    const v: unknown = JSON.parse(window.sessionStorage.getItem(key) ?? 'null')
    return v && typeof v === 'object' && typeof (v as Opened).number === 'number' ? (v as Opened) : null
  } catch {
    return null
  }
}

/** The ticket for a missing block, in full. One click opens it untriaged: it never starts a run, and once it exists there is no button to make it twice. */
export function MissingTicket({ repo, askId, ticket }: { repo: string; askId: string; ticket: { title: string; body: string } }) {
  const key = ticketKey(repo, askId)
  const [opened, setOpened] = useState<Opened | null>(() => readOpened(key))
  const create = useCreateIssue({ inlineNotPlaced: true })
  function remember(o: Opened) {
    setOpened(o)
    try { window.sessionStorage.setItem(key, JSON.stringify(o)) } catch { /* storage is closed: the page keeps it for now */ }
  }
  function open() {
    create.mutate({ title: ticket.title, body: ticket.body, start: false }, {
      onSuccess: (issue) => remember({ number: issue.number, url: issue.url, placed: true }),
      onError: (e) => {
        const placed = createdNotPlacedOf(e)
        if (placed) remember({ number: placed.number, url: placed.url, placed: false })
      },
    })
  }
  return (
    <div className={BOX} data-testid="ask-ticket">
      <h4 className="font-semibold">The ticket for the missing block</h4>
      <p className="text-sm text-muted-foreground">This is the text that goes to GitHub. Read it first: it is public if the repo is.</p>
      <p className="font-medium [overflow-wrap:anywhere]" data-testid="ask-ticket-title">{ticket.title}</p>
      <pre data-testid="ask-ticket-body" className="max-h-72 overflow-auto rounded-lg bg-background p-3 text-sm whitespace-pre-wrap [overflow-wrap:anywhere]">{ticket.body}</pre>
      {opened ? (
        <p role="status" data-testid="ask-ticket-opened">
          {opened.placed ? 'Ticket opened: ' : 'The ticket was opened, but could not be placed on a board: '}
          <a className="inline-flex items-center gap-1 font-medium underline underline-offset-4 max-md:min-h-11 pointer-coarse:min-h-11" href={opened.url} target="_blank" rel="noreferrer">#{opened.number}<ExternalLinkIcon aria-hidden className="size-3.5" /></a>
          . It waits for triage and starts no run.
        </p>
      ) : (
        <>
          {create.isError && !createdNotPlacedOf(create.error) ? <ErrorBox title="The ticket was not opened." hint="Nothing was created. Try again." message={create.error.message} /> : null}
          <div><Button id="ask-open-ticket" type="button" onClick={open} disabled={create.isPending} className={BTN}>{create.isPending ? <><LoaderCircleIcon aria-hidden className="animate-spin" />Opening the ticket</> : create.isError ? 'Try again' : 'Open a ticket for the missing block'}</Button></div>
        </>
      )}
    </div>
  )
}
