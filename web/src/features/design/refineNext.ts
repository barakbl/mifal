// The one line at the top of the Refine step: what to do next, in the design's words (pure, so it is tested without a page).
export interface RefineNextInput {
  /** an Apply is running, and the version it makes */
  applying: boolean
  building: boolean
  review: 'running' | 'idle'
  jobFailed: boolean
  budgetRanOut: boolean
  demoDown: boolean
  /** the previous version, offered when the demo is down */
  previous: string | null
  latest: string
  nextVersion: string
  /** approved changes (and a brief edit) that wait for Apply */
  work: number
  /** changes still to decide */
  toDecide: number
  /** applied changes of the latest version the self-check could not confirm */
  unverified: number
  /** the changes of the latest version that were applied and passed their check */
  checked: number
  pins: number
  autoReview: boolean
  /** the last review of the latest version said another round is not needed */
  notNeeded: boolean
  /** the last review found things worth changing */
  findings: number
}

export interface RefineNext { title: string; hint: string; action: 'inspect' | 'approve' | null }

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

export function refineNext(i: RefineNextInput): RefineNext {
  if (i.budgetRanOut) return { title: 'Raise the budget, then Apply again', hint: 'Nothing was lost.', action: null }
  if (i.jobFailed) return { title: 'Retry the job, or change what failed', hint: `${i.latest} is safe and still open below.`, action: null }
  if (i.demoDown) {
    return { title: 'Get the demo back', hint: `${i.previous ? `Restore ${i.previous}, or ask the designer` : 'Ask the designer'} to fix ${i.latest}. Your changes are safe.`, action: null }
  }
  if (i.applying) return { title: `Keep working while ${i.nextVersion} is made`, hint: 'New pins and chat changes go into the next round.', action: null }
  if (i.review === 'running') return { title: `Keep working while ${i.latest} is reviewed`, hint: 'Findings land in the changes list. Finish does not wait for review.', action: null }
  if (i.building) return { title: 'Wait for the job', hint: 'A job is running. It is counted against the budget.', action: null }
  if (i.unverified > 0) {
    return { title: `Look at ${plural(i.unverified, 'change', 'changes')} that ${i.unverified === 1 ? 'was' : 'were'} not verified`, hint: 'The self-check could not open its state. Check it yourself, or apply it again.', action: null }
  }
  if (i.work > 0) {
    return { title: `Apply ${plural(i.work, 'change', 'changes')}`, hint: `Makes ${i.nextVersion}${i.autoReview ? '; review runs after' : '; review is off'}.`, action: null }
  }
  if (i.findings > 0) return { title: `Decide ${plural(i.findings, 'finding', 'findings')} of the review`, hint: 'Another round is worth it if you apply them. Remove any you disagree with.', action: null }
  if (i.toDecide > 0) return { title: `Decide ${plural(i.toDecide, 'change', 'changes')}`, hint: 'Approve what should go into the next version.', action: null }
  if (i.pins === 0) return { title: 'Add your first change', hint: 'Turn on Inspect and click the demo, or ask the designer in the full screen view.', action: 'inspect' }
  if (i.checked > 0 || i.notNeeded) {
    return { title: `Approve the screens of ${i.latest}`, hint: i.checked > 0 ? `All ${plural(i.checked, 'change', 'changes')} passed their self-check.` : 'Another round is not needed.', action: 'approve' }
  }
  return { title: 'Refine the demo', hint: 'Pin comments on the demo, then Apply.', action: 'inspect' }
}
