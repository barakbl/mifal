// The studio shell's step bar and Finish checklist, derived from data the page already loads (no endpoint of its own).
export type StepId = 'brief' | 'options' | 'build' | 'refine' | 'approve' | 'finish'
export type StepState = 'not-started' | 'current' | 'done'

export const STEPS: { id: StepId; title: string; blurb: string; guide: string }[] = [
  { id: 'brief', title: 'Brief', blurb: 'Check and approve', guide: 'Read the brief, answer the open questions (or leave them to the designer), then approve it.' },
  { id: 'options', title: 'Options', blurb: 'Choose directions', guide: 'Propose design directions from the brief, edit them, then build. Nothing is planned yet until you do.' },
  { id: 'build', title: 'Build', blurb: 'Build the demos', guide: 'Build the options to see each one as a demo you can click through.' },
  { id: 'refine', title: 'Refine', blurb: 'Change the demo', guide: 'Pick an option, then ask for changes on the demo and apply them.' },
  { id: 'approve', title: 'Approve', blurb: 'Approve the screens', guide: 'Approve each screen, or say why it is not needed. Screens appear once a demo is built.' },
  { id: 'finish', title: 'Finish', blurb: 'Split into tickets', guide: 'Finish turns the design into tickets. What is still missing is listed in the checklist.' },
]

export interface StudioInput {
  briefApproved: boolean
  openQuestions: number
  /** directions are planned (an options round exists) */
  planned: boolean
  /** options with at least one version */
  built: number
  /** options whose last build failed (the next-action hint) */
  failed?: number
  /** an option is picked, or the only built one is used */
  hasOption: boolean
  /** a build or apply job is running */
  busy: boolean
  /** a build job is running: an Apply does not take the Build step back (Refine shows its progress). Defaults to `busy`. */
  building?: boolean
  /** approved or not-needed screens, and all screens */
  screensDone: number
  screensTotal: number
  /** states with no screenshot and no override */
  noShot: number
  /** changes still waiting (proposed or approved, not applied) */
  openChanges: number
}

export interface StepInfo {
  id: StepId
  title: string
  blurb: string
  state: StepState
  /** what is still missing in this step (0 when nothing) */
  missing: number
  /** why a not-started step cannot be opened yet; null when it can */
  locked: string | null
}

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

/** The step bar: the first step that is not complete is current; the ones before it are done (with what is still missing). */
export function deriveSteps(i: StudioInput): StepInfo[] {
  const complete: Record<Exclude<StepId, 'finish'>, boolean> = {
    brief: i.briefApproved,
    options: i.planned,
    build: i.built > 0 && !(i.building ?? i.busy),
    refine: i.hasOption && i.openChanges === 0 && !i.busy,
    approve: i.screensTotal > 0 && i.screensDone >= i.screensTotal,
  }
  const order = STEPS.map((s) => s.id)
  const firstOpen = order.findIndex((id) => id !== 'finish' && !complete[id])
  const at = firstOpen < 0 ? order.length - 1 : firstOpen
  const missing: Record<StepId, number> = {
    brief: i.openQuestions,
    options: 0,
    build: 0,
    refine: i.openChanges,
    approve: Math.max(0, i.screensTotal - i.screensDone),
    finish: checklistItems(i).filter((c) => !c.done).length,
  }
  const lock: Record<StepId, string> = {
    brief: '',
    options: '',
    build: 'Plan the options first.',
    refine: 'Build an option first.',
    approve: 'Build and review an option first.',
    finish: '',
  }
  return STEPS.map((s, n) => {
    const state: StepState = n < at ? 'done' : n === at ? 'current' : 'not-started'
    return {
      id: s.id, title: s.title, blurb: s.blurb, state, missing: missing[s.id],
      locked: state === 'not-started' ? lock[s.id] || null : null,
    }
  })
}

export interface NextAction { step: StepId; title: string; hint: string }

/** The one next action: what the current step asks for. */
export function nextAction(steps: StepInfo[], i: StudioInput): NextAction {
  const cur = steps.find((s) => s.state === 'current') ?? steps[steps.length - 1]
  switch (cur.id) {
    case 'brief': return { step: 'brief', title: 'Approve the brief', hint: 'The options are built from the approved brief.' }
    case 'options': return { step: 'options', title: 'Propose design directions', hint: 'Choose how many options to explore.' }
    case 'build': return i.busy
      ? { step: 'build', title: 'Wait for the build', hint: 'The demos are being built. You can keep reading meanwhile.' }
      : { step: 'build', title: (i.failed ?? 0) > 0 ? 'Retry the failed build' : 'Build the options', hint: 'Each direction becomes a demo you can click through.' }
    case 'refine': return i.busy
      ? { step: 'refine', title: 'Wait for the job', hint: 'A job is running. It is counted against the budget.' }
      : i.hasOption
        ? { step: 'refine', title: i.openChanges > 0 ? `Decide ${plural(i.openChanges, 'open change', 'open changes')}` : 'Refine the demo', hint: 'Request changes on the demo, then apply them.' }
        : {
          step: 'refine', title: i.built > 1 ? `Pick one of the ${i.built} built options` : 'Pick an option',
          hint: (i.failed ?? 0) > 0 ? 'Or retry the failed option first: it costs up to its build cap.' : 'Finish works on the option you pick.',
        }
    case 'approve': return {
      step: 'approve', title: i.screensTotal === 0 ? 'Wait for the screens' : `Approve ${plural(i.screensTotal - i.screensDone, 'screen', 'screens')}`,
      hint: 'Each screen needs an approval, or a reason it is not needed.',
    }
    default: return { step: 'finish', title: 'Finish the design', hint: 'Everything is in place: split it into tickets.' }
  }
}

export interface ChecklistItem { id: string; label: string; done: boolean; count: number; step: StepId; anchor?: string; pending?: boolean }

/** What is still missing before Finish; each item says where it is fixed (a step and an anchor on it). */
export function checklistItems(i: StudioInput): ChecklistItem[] {
  const q = i.openQuestions
  const c = i.openChanges
  const s = i.screensTotal - i.screensDone
  const none = i.screensTotal === 0 // no screens yet, so no states either: both rows wait, they are not broken
  return [
    { id: 'brief', label: i.briefApproved ? 'Brief approved' : 'Brief not approved', done: i.briefApproved, count: i.briefApproved ? 0 : 1, step: 'brief', anchor: 'brief' },
    { id: 'questions', label: q === 0 ? 'No open questions' : plural(q, 'open question', 'open questions'), done: q === 0, count: q, step: 'brief', anchor: 'open-questions' },
    none
      ? { id: 'screens', label: i.hasOption ? 'Screens: building' : 'Screens: after you pick an option', done: false, count: 0, step: 'refine', pending: true }
      : { id: 'screens', label: `Screens approved ${i.screensDone}/${i.screensTotal}`, done: s <= 0, count: Math.max(0, s), step: 'approve' },
    none
      ? { id: 'shots', label: 'Screenshots: after the screens exist', done: false, count: 0, step: 'refine', pending: true }
      : { id: 'shots', label: i.noShot === 0 ? 'Every state has a screenshot' : `${plural(i.noShot, 'state', 'states')} with no screenshot`, done: i.noShot === 0, count: i.noShot, step: 'refine' },
    { id: 'changes', label: c === 0 ? 'No open changes' : plural(c, 'open change', 'open changes'), done: c === 0, count: c, step: 'refine' },
  ]
}

const STEP_IDS = new Set<string>(STEPS.map((s) => s.id))
export const isStepId = (v: string | null): v is StepId => v !== null && STEP_IDS.has(v)

/** The step the shell shows: the one asked for in the URL when it may be opened (done, current or Finish), else the current one. */
export function shownStep(steps: StepInfo[], asked: string | null): StepId {
  const current = steps.find((s) => s.state === 'current')?.id ?? 'finish'
  if (!isStepId(asked)) return current
  const s = steps.find((x) => x.id === asked)
  return s && s.locked === null ? asked : current
}

/** Whether the budget is near the cap (a warning) before it is used up. */
export const NEAR_CAP = 0.8
