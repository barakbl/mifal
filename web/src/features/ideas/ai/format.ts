import type { AiEstimates, GrillDepth } from '@/lib/api/types'

/** Dollars as a person reads them: two decimals, and "<$0.01" for a call that cost less than a cent. */
export const usd = (n: number) => (n > 0 && n < 0.01 ? '<$0.01' : `$${n.toFixed(2)}`)
export const approx = (n: number) => `~${usd(n)}`

/** Used until the server's estimates arrive, so a start button never shows without a cost
 *  (the same numbers as server/src/mifal/idea_ai.py ESTIMATES). */
export const DEFAULT_ESTIMATES: AiEstimates = {
  grill_quick: 0.4, grill_normal: 1.2, grill_deep: 2.8, review: 0.5, chat: 0.1, ask: 0.15,
  questions: { quick: 5, normal: 10, deep: 20 },
}

export const DEPTHS: { id: GrillDepth; label: string; blurb: string }[] = [
  { id: 'quick', label: 'Quick', blurb: 'One round on what everything else hangs off.' },
  { id: 'normal', label: 'Normal', blurb: 'Two rounds, with a look at the repo for facts.' },
  { id: 'deep', label: 'Deep', blurb: 'Keeps asking until the open decisions are closed.' },
]

export const grillEstimate = (e: AiEstimates, d: GrillDepth) => e[`grill_${d}`]

export const NO_COST_CAP = 'Runs only when you click. There is no spending cap: each answer shows what it cost.'
