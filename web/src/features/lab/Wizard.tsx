import { LoaderCircleIcon } from 'lucide-react'
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type FormEvent, type Ref } from 'react'
import { useLocation, useNavigate, useSearchParams } from 'react-router'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { HttpError } from '@/lib/api/client'
import type { LabExperimentDetail } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { formatCost } from '@/lib/format-run'
import { AskPanel, MissingTicket } from './AskPanel'
import { BackToList, PANE, PANE_TITLE } from './ExperimentPane'
import { ErrorBox } from './ErrorBox'
import { useAsk, useCancelAsk, useLabBlocks, useSaveDraft, useStartAsk } from './hooks'
import { StepShell, Timeline } from './Timeline'
import {
  BUDGET_HINT, blank, check, choicesOf, dropAskId, dropKept, firstBad, formOfAnswer, fromDraft, keptBasis, keptKey, minUnit, RATIO, readAskId, readKept, sidesFor, stepsOf, summary, TICKETS_HINT, TITLES, toBody, whyOf, withMeasure, withoutWhy, writeAskId, writeKept,
  type Choices, type Repeat, type StepId, type WizardForm,
} from './wizardRules'
import { FileField, NumberField, RadioCards, SelectField, TextAreaField, TextField } from './WizardFields'
import type { LabAsk } from '@/lib/api/types'

const BTN = 'h-9 px-3 max-md:h-11 pointer-coarse:h-11'
const NOTICE = 'mt-4 flex items-center justify-between gap-3 rounded-lg border bg-muted/50 p-3 text-sm'

interface Errors { step: number; list: Record<string, string> }

/**
 * The four-step wizard that writes or edits a draft (#1423, R54, R58). The step is in the address (`?step=N`), one history entry per
 * step, so the browser's Back moves one step. The typed text is kept in the tab while the owner is away; "Start over" drops it and can
 * be undone until the first edit of the fresh form.
 */
export function Wizard({ repo, edit, draft, repeat = null, titleRef }: { repo: string; edit: number | null; draft: LabExperimentDetail | null; repeat?: Repeat | null; titleRef: Ref<HTMLHeadingElement> }) {
  const key = keptKey(repo, edit, repeat?.id ?? null)
  const navigate = useNavigate()
  const location = useLocation()
  const [params] = useSearchParams()
  // a replication keeps the plan of its original: only the budget is asked (an edited draft, or a repeat saved as a replication)
  const budgetOnly = (!!draft && draft.replicates !== null) || (!!repeat && repeat.replicates !== null)
  const fresh = (): WizardForm => (draft ? fromDraft(draft) ?? blank() : repeat ? { ...repeat.form } : blank())
  // The copy in the tab is used only when it was typed on the draft as it is now: a draft that changed elsewhere (the command line, an
  // agent) wins, and the copy is left out with a line that says so (#1572). A copy with no stamp cannot be shown to be current.
  const [start] = useState(() => {
    const kept = readKept(key)
    const outdated = kept !== null && !!draft && keptBasis(key) !== draft.updated
    return { form: kept && !outdated ? kept : fresh(), kept: kept !== null && !outdated, outdated }
  })
  const [form, setForm] = useState<WizardForm>(start.form)
  const [restored, setRestored] = useState(start.kept)
  const [outdated, setOutdated] = useState(start.outdated)
  const [basis, setBasis] = useState<string | null>(draft?.updated ?? null) // the draft the typed text is based on, taken at mount
  const clearedBasis = useRef<string | null>(null)
  useEffect(() => {
    if (start.outdated) dropKept(key) // not in the initializer: a render writes nothing
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, at mount
  }, [])
  const [cleared, setCleared] = useState<WizardForm | null>(null) // the form "Start over" dropped, for Undo
  const [errors, setErrors] = useState<Errors | null>(null)
  const [focusId, setFocusId] = useState<string | null>(null)
  const [target, setTarget] = useState<number | null>(null) // the step shown while the history entries behind it are rebuilt
  const dirty = useRef(false) // something was typed or a step was passed: only then the form is kept
  const arrived = useRef(false)
  // A step change is under way (its history entries are being written, or the browser is going back): a quick second click is ignored, so
  // a double click on "Next" opens one step, never skips one, and never writes a second entry for the same step.
  const moving = useRef(false)
  const undoRef = useRef<HTMLButtonElement>(null)
  const save = useSaveDraft(repo, key, edit)
  const saving = save.isPending

  // -- a question in plain words (#1462) -------------------------------------------------------------------------------------------
  // "New experiment" in the list has no `?ask=`: the tab keeps the id of the last question, so leaving the page does not lose a running or paid answer
  const mayAsk = edit === null && !repeat && !draft
  const [back] = useState(() => (mayAsk && !params.get('ask') && !params.get('step') ? readAskId(repo) : null))
  const askId = params.get('ask')
  const askQuery = useAsk(repo, askId)
  const startAsk = useStartAsk(repo)
  const cancelAsk = useCancelAsk(repo)
  const savePlan = useSaveDraft(repo, key, null)
  const [typed, setTyped] = useState('')
  const [keptTicket, setKeptTicket] = useState<{ askId: string; title: string; body: string; block: string } | null>(null) // the ticket of a missing block stays reachable after "Use this test"
  const [filled, setFilled] = useState<{ cost: number; warnings: string[]; undo: WizardForm | null } | null>(null) // the form mifal filled in, and what was there before
  const applied = useRef<string | null>(null)
  const ask: LabAsk | undefined = askId ? askQuery.data : undefined
  const gone = askId !== null && askQuery.error instanceof HttpError && askQuery.error.status === 404
  const askBusy = askId !== null && !gone && (!ask || ask.state === 'running')
  const answered = ask?.state === 'done' ? ask.result : null
  const fromAsk = useMemo(() => (answered?.plan ? formOfAnswer(answered.plan, answered.sides, answered.why) : null), [answered])
  const askParam = (id: string | null) => {
    const p = new URLSearchParams(params)
    if (id) p.set('ask', id)
    else p.delete('ask')
    void navigate({ search: `?${p}` }, { replace: true, state: location.state })
  }
  const blocks = useLabBlocks(repo) // what the sides step offers: read from the catalog, never kept in this file (#1460)
  const choices = blocks.data ? choicesOf(blocks.data) : null

  const all = stepsOf(form)
  const last = all.length - 1
  const asked = params.get('step')
  const urlAt = asked && /^\d+$/.test(asked) ? Math.max(0, Math.min(Number(asked) - 1, form.max, last)) : null
  const at = budgetOnly ? last : target ?? urlAt ?? Math.min(form.at, last)
  const depth = (location.state as { wiz?: number } | null)?.wiz ?? 0

  const search = (step: number, base: URLSearchParams = params) => {
    const p = new URLSearchParams(base)
    p.set('step', String(step + 1))
    return `?${p}`
  }
  /** Replace the entry with step 1 and push one entry per step up to `to`, so Back goes step by step. `base` is the address' parameters. */
  async function rebuild(to: number, base: URLSearchParams = params) {
    if (budgetOnly) return // one screen: no entries to build
    moving.current = true
    setTarget(to)
    try {
      await navigate({ search: search(0, base) }, { replace: true, state: { wiz: 0 } })
      for (let i = 1; i <= to; i++) await navigate({ search: search(i, base) }, { state: { wiz: i } })
    } finally {
      moving.current = false
      setTarget(null)
    }
  }

  // An address without a step is an arrival: it opens the step the owner left (kept text) or the draft's first gap, with the entries behind it
  useEffect(() => {
    if (arrived.current || asked) return
    arrived.current = true
    const base = new URLSearchParams(params)
    if (back) base.set('ask', back)
    void rebuild(params.get('ask') || back ? 0 : Math.min(start.form.at, stepsOf(start.form).length - 1), base) // a question in the address: stay on the first step, where it is shown
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, on arrival
  }, [])

  // what was typed stays in the tab, with the step it is on
  useEffect(() => {
    if (dirty.current) writeKept(key, { ...form, at }, basis)
  }, [form, at, key, basis])

  // a step change moves the focus to the step's heading; errors of another step go
  // The guard opens only once the new step is in the DOM (not when navigate() resolves: the router applies its state in a transition), and
  // never while rebuild() is still writing entries (`target`). rebuild() and a failed advance() release it themselves.
  const seen = useRef(at)
  useLayoutEffect(() => {
    if (seen.current === at) return
    seen.current = at
    if (target === null) moving.current = false
  }, [at, target])
  const was = useRef(at)
  useEffect(() => {
    if (was.current === at) return
    was.current = at
    document.getElementById('form-step')?.focus()
    setErrors((e) => (e && e.step === at ? e : null))
  }, [at])
  // the focus goes to the first bad field, once it is on screen (after this step change's heading focus)
  useEffect(() => {
    if (!focusId) return
    const el = document.getElementById(focusId)
    if (el) { el.focus(); setFocusId(null) }
  }, [focusId, at, errors])
  useEffect(() => { if (cleared) undoRef.current?.focus() }, [cleared])

  /** Put the plan mifal drafted in the form, open its last step with the earlier ones folded, and take `ask` out of the address first, because `search()` copies every parameter. */
  function fill(next: WizardForm, cost: number, warnings: string[]) {
    const undo = { ...form, at }
    dirty.current = true
    arrived.current = true
    setCleared(null)
    setRestored(false)
    setErrors(null)
    setForm(next)
    setFilled({ cost, warnings, undo })
    dropAskId(repo) // the answer is in the form now: a fresh form later does not fill itself again
    const base = new URLSearchParams(params)
    base.delete('ask')
    void rebuild(next.at, base)
  }
  useEffect(() => {
    if (!ask || !answered || answered.answer !== 'draft' || !fromAsk || applied.current === ask.id) return
    applied.current = ask.id
    fill(fromAsk, ask.cost_usd, answered.warnings)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once for each question that answered with a draft
  }, [ask, answered, fromAsk])
  function undoFill() {
    const back = filled?.undo
    if (!back) return
    setFilled(null)
    setForm(back)
    dirty.current = true
    void rebuild(Math.min(back.at, stepsOf(back).length - 1))
  }
  function startQuestion() {
    startAsk.mutate(typed.trim(), { onSuccess: (a) => { writeAskId(repo, a.id); askParam(a.id) } })
  }
  function savePlanAsIs() {
    if (!answered?.plan) return
    savePlan.mutate(answered.plan, {
      onSuccess: (d) => {
        dropAskId(repo)
        toast('Draft saved. Nothing was spent.')
        void navigate(repoPath(repo, `/lab/${d.id}`))
      },
    })
  }
  useEffect(() => {
    if (askId && mayAsk) writeAskId(repo, askId) // an address with a question (a reload, a shared link) keeps it for the next visit
  }, [askId, mayAsk, repo])
  useEffect(() => {
    if (gone) dropAskId(repo) // mifal forgot it: an old id must not come back
  }, [gone, repo])
  useEffect(() => {
    if (ask && (ask.state === 'failed' || ask.state === 'cancelled') && typed === '') setTyped(ask.question) // the question stays in the field
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, when the question ends without an answer
  }, [ask?.state])
  const showAsk = edit === null && !repeat && !draft && form.kind === 'planner'

  function update(patch: Partial<WizardForm>) {
    setCleared(null) // the first edit of the fresh form: Undo can no longer replace what was typed. No re-render of the fields: they keep their keys.
    dirty.current = true
    setFilled((c) => (c && c.undo ? { ...c, undo: null } : c)) // after an edit, Undo could no longer bring back what was typed before
    setForm((f) => ({ ...f, ...withoutWhy(f, patch) }))
  }
  function fail(step: number, list: Record<string, string>) {
    setErrors({ step, list })
    setFocusId(`f-${Object.keys(list)[0]}`)
  }
  function advance(to: number) {
    moving.current = true
    dirty.current = true
    setErrors(null)
    setForm((f) => ({ ...f, max: Math.max(f.max, to) }))
    void (async () => {
      await navigate({ search: search(at) }, { replace: true, state: { wiz: depth } })
      await navigate({ search: search(to) }, { state: { wiz: depth + 1 } })
    })().catch((e: unknown) => { moving.current = false; throw e }) // on success the step-change effect releases the guard
  }
  /** Back and Change: through the history when it has the entries, else by replacing the address; so the button and the browser agree. */
  function goTo(to: number) {
    dirty.current = true
    setErrors(null)
    const back = at - to
    if (back <= 0 || moving.current) return
    moving.current = true
    if (depth >= back) void navigate(-back)
    else void navigate({ search: search(to) }, { replace: true, state: { wiz: Math.max(0, depth - back) } })
  }
  function startOver() {
    const next = { ...fresh(), at: 0, max: 0 }
    setCleared({ ...form, at })
    clearedBasis.current = basis
    setBasis(draft?.updated ?? null) // a fresh form starts from the draft as it is now
    dropKept(key)
    dirty.current = false
    setRestored(false)
    setOutdated(false)
    setErrors(null)
    setForm(next)
    void navigate({ search: search(0) }, { replace: true, state: { wiz: 0 } })
  }
  function undo() {
    if (!cleared) return
    setForm(cleared)
    setBasis(clearedBasis.current)
    setRestored(true)
    dirty.current = true
    void rebuild(Math.min(cleared.at, stepsOf(cleared).length - 1))
    setCleared(null)
  }
  function submit(e: FormEvent) {
    e.preventDefault()
    if (saving || moving.current) return // a second press while a save runs or a step changes sends nothing
    if (all[at] === 'sides' && !choices) return // the choices are not here yet
    const own = check(all[at], form)
    if (Object.keys(own).length) return fail(at, own)
    if (at < last) return advance(at + 1)
    const bad = budgetOnly ? null : firstBad(form)
    if (bad) {
      goTo(bad.step)
      return fail(bad.step, bad.errors)
    }
    setErrors(null)
    save.mutate(toBody(form, draft, repeat?.replicates ?? null, repeat?.from ?? null), {
      onSuccess: (d) => {
        toast('Draft saved. Nothing was spent.')
        void navigate(repoPath(repo, `/lab/${d.id}`))
      },
    })
  }

  const title = repeat ? `Repeat experiment ${repeat.id}` : edit !== null ? `Edit the draft of experiment ${edit}` : 'New experiment'
  const shown = errors && errors.step === at ? errors.list : {}
  const problems = Object.keys(shown).length
  const refused = save.error instanceof HttpError && save.error.status === 409
  const readOnlySteps = budgetOnly && !!repeat // a repeat shows the steps it fills in, but does not let them change

  return (
    <div className={PANE} data-testid="lab-new">
      <BackToList repo={repo} />
      {budgetOnly ? null : <p data-testid="wizard-step-count" className="mt-2 text-sm text-muted-foreground md:mt-0">Step {at + 1} of {all.length}</p>}
      <h2 ref={titleRef} tabIndex={-1} className={PANE_TITLE}>{title}</h2>
      {repeat ? <p id="repeat-note" data-testid="repeat-note" className="mt-2">{repeat.note}</p> : null}
      <p className="mt-2 text-muted-foreground">This makes a draft. It runs only after you approve it.</p>
      {restored ? (
        <div role="status" id="restored" className={NOTICE}>
          <span>What you typed before is still here.</span>
          <Button id="start-over" type="button" variant="outline" onClick={startOver} disabled={saving} className={BTN}>Start over</Button>
        </div>
      ) : null}
      {outdated ? (
        <div role="status" id="kept-outdated" className={NOTICE}>
          <span>This draft was changed elsewhere, so the text you typed before was not used.</span>
        </div>
      ) : null}
      {cleared ? (
        <div role="status" id="form-cleared" className={NOTICE}>
          <span>Form cleared.</span>
          <Button id="undo-clear" ref={undoRef} type="button" variant="outline" onClick={undo} disabled={saving} className={BTN}>Undo</Button>
        </div>
      ) : null}
      {filled ? (
        <div role="status" id="ask-filled" data-testid="ask-filled" className={NOTICE}>
          <div className="grid gap-1">
            <span>mifal filled in the form from your question. Check it before you save. The question cost {formatCost(filled.cost)}; it counts in no experiment's budget.</span>
            {filled.warnings.map((w) => <span key={w} data-testid="ask-filled-warning" className="[overflow-wrap:anywhere]">{w}</span>)}
          </div>
          {filled.undo ? <Button id="undo-ask" type="button" variant="outline" onClick={undoFill} disabled={saving} className={BTN}>Undo</Button> : null}
        </div>
      ) : null}
      {keptTicket ? (
        <div data-testid="ask-kept-ticket" className="mb-3 grid gap-2">
          <p className="text-sm text-muted-foreground [overflow-wrap:anywhere]">The block {keptTicket.block} is still missing. The ticket for it stays here while you use the nearest test.</p>
          <MissingTicket repo={repo} askId={keptTicket.askId} ticket={{ title: keptTicket.title, body: keptTicket.body }} />
        </div>
      ) : null}
      <Timeline testId="wizard-steps">
        {(budgetOnly && (!repeat || repeat.bare) ? [last] : all.map((_, i) => i)).map((i) => {
          const id = all[i]
          if (i < at) {
            return (
              <StepShell key={id} id={id} kind="done">
                <div className="grid grid-cols-[minmax(0,1fr)_auto] items-start gap-x-3">
                  <div className="min-w-0">
                    <h3 className="text-base leading-6 font-semibold">{TITLES[id]}</h3>
                    <p data-testid={`wizard-summary-${id}`} className="text-base text-muted-foreground [overflow-wrap:anywhere]">{summary(id, form)}</p>
                    {whyOf(form, id).map((w) => <p key={w.key} data-testid={`wizard-why-${w.key}`} className="text-sm text-muted-foreground [overflow-wrap:anywhere]">Why: {w.text}</p>)}
                  </div>
                  {readOnlySteps ? null : <Button id={`change-${id}`} type="button" variant="outline" aria-label={`Change: ${TITLES[id]}`} onClick={() => goTo(i)} disabled={saving} className={BTN}>Change</Button>}
                </div>
              </StepShell>
            )
          }
          if (i > at) {
            return (
              <StepShell key={id} id={id} kind="next"><h3 className="text-base leading-6 font-semibold text-muted-foreground">{TITLES[id]}</h3></StepShell>
            )
          }
          return (
            <StepShell key={id} id={id} kind="current">
              <h3 id="form-step" tabIndex={-1} className="scroll-mt-20 text-base leading-6 font-semibold outline-none">{TITLES[id]}</h3>
              {i === 0 && showAsk ? (
                <div className="mt-3" data-testid="ask-panel">
                  <AskPanel
                    repo={repo} ask={ask} gone={gone} busy={askBusy} loadError={askBusy && askQuery.isError ? askQuery.error : null}
                    question={typed} onQuestion={setTyped} onAsk={startQuestion} starting={startAsk.isPending} startError={startAsk.isError ? startAsk.error : null}
                    onCancel={() => askId && cancelAsk.mutate(askId)} cancelling={cancelAsk.isPending} onClear={() => { startAsk.reset(); dropAskId(repo); askParam(null) }}
                    onUse={() => {
                      if (!fromAsk || !ask || !answered) return
                      if (answered.answer === 'missing_block' && answered.ticket) setKeptTicket({ askId: ask.id, ...answered.ticket, block: answered.missing?.block ?? '' })
                      fill(fromAsk, ask.cost_usd, answered.warnings)
                    }} facts={!!answered && !fromAsk}
                    onSavePlan={savePlanAsIs} savingPlan={savePlan.isPending} savePlanError={savePlan.isError ? savePlan.error : null}
                  />
                </div>
              ) : null}
              {i === 0 && showAsk && (askBusy || (answered && !(answered.answer === 'draft' && fromAsk))) ? null : <form id="wizard" noValidate onSubmit={submit} className="mt-3 grid gap-4">
                {problems ? (
                  <p id="form-problem" role="alert" className="rounded-lg border border-destructive p-4">{problems === 1 ? 'One answer needs a change.' : `${problems} answers need a change.`}</p>
                ) : save.isError && at === last ? (
                  <ErrorBox
                    title="The draft was not saved."
                    hint={refused ? (edit !== null ? 'This experiment is not a draft any more, so it cannot be changed here.' : 'The Lab refused it. Nothing was saved and nothing was spent.') : 'Everything you wrote is still here. Try to save again.'}
                    message={save.error.message}
                  />
                ) : null}
                <StepFields id={id} form={form} update={update} errors={shown} choices={choices} blocksError={blocks.isError ? blocks.error : null} onRetry={() => void blocks.refetch()} retrying={blocks.isFetching} edit={edit !== null || repeat !== null} saving={saving} repeats={budgetOnly ? draft?.replicates ?? repeat?.replicates ?? null : null} why={whyOf(form, id)} />
                <div className="flex flex-wrap gap-2">
                  <Button id={i === last ? 'save-draft' : 'next-step'} type="submit" disabled={saving || (id === 'sides' && !choices)} className={BTN}>
                    {saving ? <><LoaderCircleIcon aria-hidden className="animate-spin" />Saving draft</> : save.isError && i === last ? 'Try again' : i === last ? 'Save draft' : 'Next'}
                  </Button>
                  {i > 0 && !budgetOnly ? <Button id="previous-step" type="button" variant="outline" onClick={() => goTo(i - 1)} disabled={saving} className={BTN}>Back</Button> : null}
                </div>
              </form>}
            </StepShell>
          )
        })}
      </Timeline>
    </div>
  )
}

/** A reason mifal gave for a part it filled in from a question (#1462); it goes when the owner edits that part. */
function Why({ text, name }: { text?: string; name: string }) {
  return text ? <p data-testid={`wizard-why-${name}`} className="-mt-2 text-sm text-muted-foreground [overflow-wrap:anywhere]">Why: {text}</p> : null
}

function StepFields({ id, form, update, errors, edit, saving, repeats, choices, blocksError, onRetry, retrying, why }: {
  why: { key: string; text: string }[]
  id: StepId; form: WizardForm; update: (p: Partial<WizardForm>) => void; errors: Record<string, string>; edit: boolean; saving: boolean
  /** the models, the efforts and the kinds of difference of the catalog; null while it is read or when it could not be */
  choices: Choices | null; blocksError: Error | null; onRetry: () => void; retrying: boolean
  /** the experiment a replication repeats: its plan is fixed, only the budget is asked */
  repeats: number | null
}) {
  const self = form.kind === 'self_check'
  const reason = (k: string) => why.find((w) => w.key === k)?.text
  if (id === 'kind') {
    return (
      <>
        <RadioCards
          name="kind" legend="What do you want to test?" value={form.kind} onChange={(v) => update({ kind: v as WizardForm['kind'] })}
          disabledValue={edit ? (self ? 'planner' : 'self_check') : undefined}
          options={[
            { value: 'planner', title: 'Two settings of the Planner', text: 'A Trial: both settings plan the same tickets, and the Lab compares the plans.' },
            { value: 'self_check', title: 'The Lab itself', text: 'A self-check: both sides are equal, so the Lab should find no difference.' },
          ]}
        />
        {self ? null : (
          <>
            <TextAreaField name="question" label="Your question" rows={2} value={form.question} onChange={(v) => update({ question: v })} hint="One sentence that can be answered with yes or no." error={errors.question} />
            <TextAreaField name="background" label="What do you know already?" optional rows={3} value={form.background} onChange={(v) => update({ background: v })} />
          </>
        )}
      </>
    )
  }
  if (id === 'sides') {
    if (!choices) {
      return blocksError ? (
        <ErrorBox title="The choices could not be loaded." hint="The Lab could not say what can be changed. Nothing was saved. Try again." message={blocksError.message} onRetry={onRetry} retrying={retrying} />
      ) : (
        <p role="status" data-testid="wizard-choices-loading" className="text-muted-foreground">Loading the choices</p>
      )
    }
    if (self) {
      return (
        <div className="grid gap-4 sm:grid-cols-2">
          <SelectField name="model" label="Model on both sides" value={form.model} onChange={(v) => update({ model: v })} options={choices.models} />
          <SelectField name="effort" label="Effort on both sides" value={form.effort} onChange={(v) => update({ effort: v })} options={choices.efforts} />
        </div>
      )
    }
    const own = form.field === 'model' ? choices.models : choices.efforts
    const picker = (
      <RadioCards
        name="field" legend="What is different between A and B?" row={choices.fields.length <= 2} value={form.field}
        onChange={(v) => update({ field: v as WizardForm['field'], ...sidesFor(v as WizardForm['field']) })} options={choices.fields}
      />
    )
    if (form.field === 'brain') {
      return (
        <>
          {picker}
          <p className="text-sm text-muted-foreground" data-testid="brain-sides">
            A gets the saved prompt as it was, with the brain notes. B gets the same prompt without the section &ldquo;Brain briefing&rdquo;. Tickets whose saved prompt had no notes are not used.
          </p>
        </>
      )
    }
    if (form.field === 'turns') {
      return (
        <>
          {picker}
          <div className="grid gap-4 sm:grid-cols-2">
            <NumberField name="a" label="A, most turns" value={form.a} onChange={(v) => update({ a: v })} error={errors.a} />
            <NumberField name="b" label="B, most turns" value={form.b} onChange={(v) => update({ b: v })} error={errors.b} />
          </div>
          <p className="text-sm text-muted-foreground">From 1 to 500. A Planner that runs out of turns counts as a result, not as an error.</p>
        </>
      )
    }
    if (form.field === 'instructions') {
      const source = [{ value: 'today', label: "Today's instructions" }, { value: 'commit', label: 'The instructions at a commit' }, { value: 'file', label: 'A file' }]
      return (
        <>
          {picker}
          <div className="grid gap-4 sm:grid-cols-2">
            {(['a', 'b'] as const).map((w) => (
              <div key={w} className="grid min-w-0 content-start gap-4">
                <SelectField name={w} label={w === 'a' ? 'A, as it is now' : 'B, the change'} value={form[w]} onChange={(v) => update({ [w]: v })} options={source} error={errors[w]} />
                {form[w] === 'commit' ? (
                  <TextField name={`${w}_commit`} label={`Commit of ${w.toUpperCase()}`} value={form[`${w}_commit`]} onChange={(v) => update({ [`${w}_commit`]: v })} placeholder="abc1234" error={errors[`${w}_commit`]} />
                ) : null}
                {form[w] === 'file' ? (
                  <FileField name={`${w}_file`} label={`File of ${w.toUpperCase()}`} fileName={form[`${w}_name`]} error={errors[`${w}_file`]} onFile={(text, name) => update({ [`${w}_text`]: text, [`${w}_name`]: name })} />
                ) : null}
              </div>
            ))}
          </div>
          <p className="text-sm text-muted-foreground">The text is saved with the plan, so a later edit of the agent file changes nothing.</p>
        </>
      )
    }
    return (
      <>
        {picker}
        <div className="grid gap-4 sm:grid-cols-2">
          <SelectField name="a" label="A, as it is now" value={form.a} onChange={(v) => update({ a: v })} options={own} />
          <SelectField name="b" label="B, the change" value={form.b} onChange={(v) => update({ b: v })} options={own} error={errors.b} />
        </div>
        {form.field === 'model'
          ? <SelectField name="effort" label="Effort on both sides" value={form.effort} onChange={(v) => update({ effort: v })} options={choices.efforts} />
          : <SelectField name="model" label="Model on both sides" value={form.model} onChange={(v) => update({ model: v })} options={choices.models} />}
        <Why name="blocks" text={reason('blocks')} />
      </>
    )
  }
  if (id === 'expect') {
    return (
      <>
        <TextAreaField name="h1" label="What do you expect?" rows={2} value={form.h1} onChange={(v) => update({ h1: v })} hint="Written down first, so the result cannot change your mind about it." error={errors.h1} />
        <Why name="h1" text={reason('h1')} />
        <TextAreaField name="h0" label="What if the change does nothing?" rows={2} value={form.h0} onChange={(v) => update({ h0: v })} error={errors.h0} />
        <Why name="h0" text={reason('h0')} />
        <MeasureFields form={form} update={update} choices={choices} error={errors.bottom} />
        <NumberField
          name="min_difference" label="Smallest difference worth having" after={minUnit(form)} value={form.min_difference} onChange={(v) => update({ min_difference: v })} error={errors.min_difference}
          hint={form.measure === 'file_match' ? 'In file match: how well the files named in the plan fit the files that were merged.' : 'In the unit of the measure. Lower is better for cost, minutes and turns.'}
        />
        <Why name="min_difference" text={reason('min_difference')} />
      </>
    )
  }
  return (
    <>
      {repeats !== null ? <p className="text-sm text-muted-foreground">This repeats experiment {repeats}, so its plan stays as it was. Only the most it may spend can change.</p> : null}
      <div className="grid gap-4 sm:grid-cols-2">
        {repeats !== null ? null : <NumberField name="tickets" label="Number of tickets" value={form.tickets} onChange={(v) => update({ tickets: v })} error={errors.tickets} hint={TICKETS_HINT} disabled={saving} />}
        <NumberField name="budget_usd" label="Most it may spend" before="$" value={form.budget_usd} onChange={(v) => update({ budget_usd: v })} error={errors.budget_usd} hint={BUDGET_HINT} disabled={saving} />
      </div>
      <Why name="tickets" text={reason('tickets')} />
      <Why name="budget" text={reason('budget')} />
      <p className="text-sm text-muted-foreground">The draft shows an estimate in dollars and hours. Saving it spends nothing.</p>
    </>
  )
}

/** What is counted (#1461): file match, cost, minutes or turns, or one number divided by another, for example cost per right file. */
function MeasureFields({ form, update, choices, error }: { form: WizardForm; update: (p: Partial<WizardForm>) => void; choices: Choices | null; error?: string }) {
  const measures = choices?.measures ?? [{ value: 'file_match', label: 'File match' }]
  const numbers = choices?.numbers ?? []
  const lowerOf = new Map(numbers.map((n) => [n.value, n.lower]))
  // a ratio divides a number that is better lower by one that is better higher (or the other way round), so the sides have opposite directions
  const bottoms = numbers.filter((n) => n.lower !== lowerOf.get(form.top))
  const note = form.measure === 'file_match' ? null : 'File match of both sides is shown next to the verdict, so a cheap bad plan does not look like a win.'
  return (
    <>
      <SelectField
        name="measure" label="What is counted" value={form.measure} onChange={(v) => update(withMeasure(form, { measure: v }))}
        options={[...measures, ...(numbers.length > 0 ? [{ value: RATIO, label: 'One number divided by another' }] : [])]}
      />
      {form.measure === RATIO ? (
        <div className="grid gap-4 sm:grid-cols-2">
          <SelectField
            name="top" label="Divide" value={form.top}
            onChange={(v) => update(withMeasure(form, { top: v, bottom: numbers.find((n) => n.value !== v && n.lower !== lowerOf.get(v))?.value ?? form.bottom }))} options={numbers}
          />
          <SelectField name="bottom" label="By" value={form.bottom} onChange={(v) => update(withMeasure(form, { bottom: v }))} options={bottoms} error={error} />
        </div>
      ) : null}
      {note ? <p className="text-sm text-muted-foreground" data-testid="file-match-note">{note}</p> : null}
    </>
  )
}
