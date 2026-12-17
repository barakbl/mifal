import type { GrillAnswer, GrillPickKind, GrillQuestion, GrillResearchResponse, GrillRound as WireRound } from '@/lib/api/types'

/** The id of the "Something else…" row (always last) */
export const CUSTOM = '__custom__'

export interface Pick {
  choice: string | null // an option id, CUSTOM, or null (not answered)
  custom: string
  research?: GrillResearchResponse
  useResearch: boolean // the person accepted the research (its notes go to the summary)
}
export const EMPTY: Pick = { choice: null, custom: '', useResearch: false }

/** One round: the questions the server asked and what the person picked so far */
export interface RoundState {
  n: number
  questions: GrillQuestion[]
  picks: Record<string, Pick>
  /** The server said this is the last round: after it the flow finishes by itself */
  last?: boolean
}

export const TAG_LABEL: Record<GrillPickKind, string> = { recommended: 'Recommended', runner_up: 'Runner-up', other: 'Other', custom: 'Your own' }

export const recommendedId = (q: GrillQuestion) => q.recommended?.option_id ?? null
export const runnerUpId = (q: GrillQuestion) => q.runner_up?.option_id ?? null
/** The one-line why of the recommended or runner-up option; empty for the others */
export const whyOf = (q: GrillQuestion, id: string) => (id === recommendedId(q) ? q.recommended?.why : id === runnerUpId(q) ? q.runner_up?.why : '') ?? ''

export const answered = (p: Pick) => (p.choice === CUSTOM ? p.custom.trim().length > 0 : p.choice !== null)

/** How the answer relates to the server's advice; null when the question is not answered */
export function tagOf(q: GrillQuestion, p: Pick): GrillPickKind | null {
  if (!answered(p)) return null
  if (p.choice === CUSTOM) return 'custom'
  if (p.choice === recommendedId(q)) return 'recommended'
  if (p.choice === runnerUpId(q)) return 'runner_up'
  return 'other'
}

export function toAnswer(q: GrillQuestion, p: Pick): GrillAnswer | null {
  const pick = tagOf(q, p)
  if (!pick) return null
  const option = q.options.find((o) => o.id === p.choice)
  const notes = p.useResearch ? p.research?.context_notes.trim() : ''
  const source: GrillAnswer['source'] = p.useResearch ? 'research' : option ? 'option' : 'custom'
  return { question: q.text, answer: option ? option.label : p.custom.trim(), source, pick, ...(notes ? { notes } : {}) }
}

export const answersOf = (r: RoundState): GrillAnswer[] =>
  r.questions.map((q) => toAnswer(q, r.picks[q.id] ?? EMPTY)).filter((a): a is GrillAnswer => a !== null)

/** The rounds as the server wants them: each round's questions with its answers */
export const wireRounds = (rs: RoundState[]): WireRound[] => rs.map((r) => ({ questions: r.questions, answers: answersOf(r) }))

export const allAnswers = (rounds: RoundState[]): GrillAnswer[] => rounds.flatMap(answersOf)

export const answeredCount = (r: RoundState) => answersOf(r).length

export const roundTitle = (n: number, count: number) => `Round ${n} · ${count} ${count === 1 ? 'question' : 'questions'}`
