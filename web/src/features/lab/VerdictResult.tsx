import type { LabExperimentDetail, LabResult } from '@/lib/api/types'
import { sideName } from './lib'
import { RangeChart } from './RangeChart'
import { countsParts, minutes, money, percent, resultWords, ticketsLine } from './result'

/** The table of the two sides: right-aligned numbers, headed A and B with each setting's name. */
function SideTable({ e, r }: { e: LabExperimentDetail; r: LabResult }) {
  const a = r.sides?.a
  const b = r.sides?.b
  if (!a || !b) return null
  const rows: [string, string, string][] = [
    ['File match, average', percent(a.mean_file_match), percent(b.mean_file_match)],
    ['Cost of one plan', money(a.mean_cost_usd), money(b.mean_cost_usd)],
    ['Time for one plan', minutes(a.mean_minutes), minutes(b.mean_minutes)],
    ['Cost of all plans', money(a.cost_usd), money(b.cost_usd)],
  ]
  const head = (which: 'A' | 'B') => (
    <th scope="col" className="py-2 pl-3 text-right align-top font-normal">
      <span className="block font-semibold">{which}</span>
      <span className="block text-sm text-muted-foreground" data-testid={`side-name-${which.toLowerCase()}`}>{sideName(e.change, e.sides, which === 'A' ? 'a' : 'b')}</span>
    </th>
  )
  return (
    <table data-testid="side-table" className="w-full border-collapse text-sm tabular-nums">
      <caption className="sr-only">Both sides of the Trial, per plan and in all</caption>
      <thead>
        <tr className="border-b border-foreground"><td><span className="sr-only">Measure</span></td>{head('A')}{head('B')}</tr>
      </thead>
      <tbody>
        {rows.map(([label, x, y]) => (
          <tr key={label} className="border-b border-border">
            <th scope="row" className="py-2 pr-2 text-left align-top font-normal">{label}</th>
            <td className="py-2 pl-3 text-right align-top">{x}</td>
            <td className="py-2 pl-3 text-right align-top">{y}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

/** The open Verdict step of an ended experiment: the verdict, its reason, the chart, the counts, the table and the limit of the measure. */
export function VerdictResult({ e, r }: { e: LabExperimentDetail; r: LabResult }) {
  const selfCheck = !!e.self_check
  const words = resultWords(e, r)
  const counts = countsParts(e, r)
  const left = r.left_out ?? []
  const limit = e.limit_note || r.limit_note
  return (
    <div data-testid="verdict-result" data-verdict={r.verdict} className="grid gap-5">
      <div className="grid gap-2">
        <p data-testid="verdict-name" className="text-[28px] leading-tight font-semibold">{words.title}</p>
        <p data-testid="verdict-reason" className="text-lg">{words.reason}</p>
        <p data-testid="verdict-meaning" className="text-muted-foreground">{words.meaning}</p>
      </div>
      <RangeChart result={r} minDifference={e.min_difference} selfCheck={selfCheck} />
      {counts ? (
        <p data-testid="verdict-counts">
          {counts.who} was <b>better on {counts.better}</b>, <b>equal on {counts.equal}</b> and <b>worse on {counts.worse}</b> of {counts.of} tickets.
        </p>
      ) : null}
      <SideTable e={e} r={r} />
      {limit ? <p data-testid="verdict-limit" className="text-sm text-muted-foreground">{limit}</p> : null}
      {selfCheck ? (
        <section className="grid gap-1 border-t pt-4" data-testid="self-check-note">
          <h4 className="font-semibold">Nothing to decide</h4>
          <p className="text-muted-foreground">A self-check tests the Lab, not a setting. It is not counted as a Trial.</p>
        </section>
      ) : null}
      <section className="grid gap-2 border-t pt-4" data-testid="verdict-tickets">
        <h4 className="font-semibold">Tickets</h4>
        <p className="text-sm text-muted-foreground">{ticketsLine(r)}</p>
        {left.length > 0 ? (
          <ul className="grid gap-1 text-sm">
            {left.map((t) => <li key={t.ticket}><span className="tabular-nums">#{t.ticket}</span> {t.reason}</li>)}
          </ul>
        ) : null}
      </section>
    </div>
  )
}
