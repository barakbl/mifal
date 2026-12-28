import type { ReactNode } from 'react'
import { formatCost } from '@/lib/format-run'
import type { LabExperimentDetail } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { OwnPlan } from './OwnPlan'
import { estimateLine, estimateSideLine, looksLine, minDifferenceLine, sameOnBothLine, sideName, ticketsLine } from './lib'

const NOT_YET = 'Not filled in yet'

/** One fact of the plan: a small label over the value, a `<dt>` and a `<dd>`. */
export function Fact({ label, children, note, className }: { label: string; children: ReactNode; note?: ReactNode; className?: string }) {
  return (
    <div className={className}>
      <dt className="text-sm text-muted-foreground">{label}</dt>
      <dd className="text-base">{children}</dd>
      {note ? <dd className="text-sm text-muted-foreground">{note}</dd> : null}
    </div>
  )
}

const text = (s: string) => (s.trim() ? <span className="whitespace-pre-line">{s}</span> : <span className="text-muted-foreground">{NOT_YET}</span>)

/** What is known already, where it was read, and what else could explain the result (R32). */
export function Known({ e }: { e: LabExperimentDetail }) {
  return (
    <dl className="grid gap-4">
      <Fact label="What is known already" note={e.background_refs.length ? `Read: ${e.background_refs.join(', ')}` : null}>{text(e.background)}</Fact>
      {e.other_explanations.trim() ? <Fact label="What else could explain the result">{text(e.other_explanations)}</Fact> : null}
    </dl>
  )
}

/** We expect (H1) and what it means if the change does nothing (H0). */
export function Hypotheses({ e }: { e: LabExperimentDetail }) {
  if (e.mode === 'explore') return null
  return (
    <>
      <Fact label="We expect">{text(e.h1)}</Fact>
      <Fact label="If the change does nothing">{text(e.h0)}</Fact>
    </>
  )
}

/** The two sides: A with an outlined letter badge ("As it is now"), B with a filled dark one ("The change") (R78). */
function Card({ letter, caption, value }: { letter: 'A' | 'B'; caption: string; value: string }) {
  return (
    <div data-side={letter} className="flex min-w-0 items-start gap-2.5 rounded-lg border bg-card p-3 max-sm:p-2.5">
      <span aria-hidden className={cn('grid size-6 shrink-0 place-items-center rounded-md border border-foreground text-xs font-bold', letter === 'B' && 'bg-foreground text-background')}>{letter}</span>
      <span className="min-w-0">
        <span className="block text-sm leading-tight text-muted-foreground">{caption}</span>
        <span className="block font-semibold break-words">{value || NOT_YET}</span>
      </span>
    </div>
  )
}

/** The one change, A against B, and what both sides share. A self-check says its two sides are equal instead. */
export function TheChange({ e }: { e: LabExperimentDetail }) {
  if (e.mode === 'explore') return null
  if (e.self_check) {
    return (
      <Fact label="The one change">
        Nothing. Both sides are the same on purpose, so the Lab must find no difference between them. If it does, it cannot be trusted.
      </Fact>
    )
  }
  if (!e.change) return <Fact label="The one change">{text('')}</Fact>
  if (e.own) {
    return (
      <div>
        <dt className="text-sm text-muted-foreground">The one change: your two commands</dt>
        <dd className="mt-2"><OwnPlan e={e} /></dd>
      </div>
    )
  }
  return (
    <div>
      <dt className="text-sm text-muted-foreground">The one change</dt>
      <dd className="mt-1 grid grid-cols-2 gap-3 max-sm:gap-2">
        <Card letter="A" caption="As it is now" value={sideName(e.change, e.sides, 'a')} />
        <Card letter="B" caption="The change" value={sideName(e.change, e.sides, 'b')} />
      </dd>
      <dd className="mt-2 text-sm text-muted-foreground">{sameOnBothLine(e.change, e.sides)}</dd>
    </div>
  )
}

/** Tickets, looks, the smallest difference with the file-match explanation, and the estimate with its source (R33, R34, R44). */
export function Numbers({ e }: { e: LabExperimentDetail }) {
  const est = e.estimate
  const ready = e.tickets != null && e.tickets > 0 && !!e.change
  const measure = (e.main_measure || 'file_match') === 'file_match'
  return (
    <>
      {e.mode === 'trial' ? (
        <>
          <Fact label={e.own ? 'Cases' : 'Tickets'}>{e.own ? (e.tickets == null ? text('') : `${e.tickets}, each run once per command`) : ticketsLine(e.tickets) || text('')}</Fact>
          <Fact label="Looks at the result">{(e.own ? looksLine(e.looks, e.tickets).replace(/tickets?$/, 'cases') : looksLine(e.looks, e.tickets)) || text('')}</Fact>
          <Fact
            label="Smallest difference worth having"
            note={measure && !e.own && e.min_difference != null ? 'File match is how well the files named in the plan fit the files that were merged. 100 % is a perfect fit.' : null}
          >
            {e.min_difference != null ? minDifferenceLine(e.min_difference, e.main_measure, e.measure?.unit) : <span className="text-muted-foreground">{e.state === 'draft' ? NOT_YET : 'None was set'}</span>}
          </Fact>
        </>
      ) : null}
      {e.mode === 'trial' && !e.own && (est || e.state === 'draft') ? (
        <div>
          <dt className="text-sm text-muted-foreground">Estimate</dt>
          {!ready ? (
            <dd className="text-base text-muted-foreground">Comes when the number of tickets and the change are filled in</dd>
          ) : est ? (
            <>
              <dd className="text-base" data-testid="lab-estimate">{estimateLine(est)}</dd>
              {est.usd != null ? (
                <>
                  <dd className="text-sm text-muted-foreground">{estimateSideLine('A', est.sides.a)}</dd>
                  <dd className="text-sm text-muted-foreground">{estimateSideLine('B', est.sides.b)}</dd>
                </>
              ) : null}
            </>
          ) : null}
        </div>
      ) : null}
    </>
  )
}

/** The most the experiment may spend. */
export function MostItMaySpend({ e }: { e: LabExperimentDetail }) {
  return <Fact label="Most it may spend">{e.budget_usd == null ? text('') : formatCost(e.budget_usd)}</Fact>
}

/** The Plan step: the change, what is expected, the numbers and the most it may spend. */
export function PlanFacts({ e }: { e: LabExperimentDetail }) {
  return (
    <dl className="grid gap-4">
      <TheChange e={e} />
      <Hypotheses e={e} />
      <Numbers e={e} />
      <MostItMaySpend e={e} />
    </dl>
  )
}
