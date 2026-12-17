import { EMPTY, TAG_LABEL, tagOf, toAnswer, type RoundState } from './grill-model'

/** A pick tag; the ones that went against the recommendation stand out */
function Tag({ tag }: { tag: keyof typeof TAG_LABEL }) {
  const calm = tag === 'recommended'
  return (
    <span
      data-testid="grill-tag"
      data-tag={tag}
      className={`ml-1.5 inline-block rounded-full px-1.5 align-middle text-[11px] font-medium ${calm ? 'bg-muted text-muted-foreground' : 'bg-status-warn/15 text-status-warn-text ring-1 ring-status-warn/40'}`}
    >
      {TAG_LABEL[tag]}
    </span>
  )
}

/** The questions of one round with their answers (or "Skipped") and pick tags; read-only */
export function RoundAnswers({ round }: { round: RoundState }) {
  return (
    <ul className="space-y-1.5" data-testid={`grill-round-answers-${round.n}`}>
      {round.questions.map((x) => {
        const p = round.picks[x.id] ?? EMPTY
        const a = toAnswer(x, p)
        const tag = tagOf(x, p)
        return (
          <li key={x.id} className="break-words">
            <span className="text-muted-foreground">{x.text}</span>
            <br />
            <span className={a ? 'font-medium' : 'text-muted-foreground italic'}>{a ? a.answer : 'Skipped'}</span>
            {tag && <Tag tag={tag} />}
          </li>
        )
      })}
    </ul>
  )
}

/** "Your answers" in the summary: grouped by round */
export function GrillAnswers({ rounds }: { rounds: RoundState[] }) {
  return (
    <div data-testid="grill-answers" className="space-y-2">
      {rounds.map((r) => (
        <div key={r.n} data-testid={`grill-summary-round-${r.n}`}>
          <p className="mb-1 text-xs text-muted-foreground">Round {r.n}</p>
          <RoundAnswers round={r} />
        </div>
      ))}
    </div>
  )
}
