import type { LabExperimentDetail, LabFileMatchCheck, LabResult } from '@/lib/api/types'
import { sideName } from './lib'
import { RangeChart } from './RangeChart'
import { countsParts, measureView, minutes, money, percent, resultWords, valueText } from './result'

/** The numbers of one side that the table reads: the server's result has them, and so has the averages of a stopped Trial. */
interface SideNumbers { mean_measure?: number | null; mean_file_match?: number | null; mean_cost_usd?: number | null; mean_minutes?: number | null; cost_usd?: number | null; mean_seconds?: number | null }

/** The table of the two sides: right-aligned numbers, headed A and B with each setting's name. A stopped Trial gives its own averages. */
const seconds = (v: number | null | undefined): string => (v == null ? '-' : `${v.toFixed(2)} s`)

export function SideTable({ e, sides }: { e: LabExperimentDetail; sides: { a?: SideNumbers; b?: SideNumbers } | undefined }) {
  const a = sides?.a
  const b = sides?.b
  if (!a || !b) return null
  const m = measureView(e.measure)
  const rows: [string, string, string][] = e.own ? [
    // a bring-your-own test (#1465): the score and the time of the command; no file match, no cost
    [`Score, average (${m.unit})`, valueText(a.mean_measure, m), valueText(b.mean_measure, m)],
    ['Time of one command', seconds(a.mean_seconds), seconds(b.mean_seconds)],
  ] : [
    // the main measure first when it is not file match (#1460); file match is then a side measure that still shows
    ...(m.fileMatch ? [] : [[`${m.name}, average`, valueText(a.mean_measure, m), valueText(b.mean_measure, m)] as [string, string, string]]),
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

/** The file match of both sides next to a verdict about cost, minutes or turns (#1461), with a sentence when the cheaper side was worse at it: a cheap bad plan must not look like a win. */
export function FileMatchCheck({ check }: { check: LabFileMatchCheck | null | undefined }) {
  if (!check) return null
  return (
    <div data-testid="file-match-check" className="grid gap-1">
      <p>File match: A <b>{percent(check.a)}</b>, B <b>{percent(check.b)}</b>.</p>
      {check.text ? <p role="note" data-testid="file-match-warning" className="font-medium">{check.text} A cheap bad plan is no win.</p> : null}
    </div>
  )
}

/** The open Verdict step of an ended experiment: the verdict, its reason, the chart, the counts, the table and the limit of the measure.
 *  What follows (the decision, the ticket rows) is the timeline's. */
export function VerdictResult({ e, r }: { e: LabExperimentDetail; r: LabResult }) {
  const selfCheck = !!e.self_check
  const words = resultWords(e, r)
  const counts = countsParts(e, r)
  const limit = e.limit_note || r.limit_note
  return (
    <div data-testid="verdict-result" data-verdict={r.verdict} className="grid gap-5">
      <div className="grid gap-2">
        <p data-testid="verdict-name" className="text-[28px] leading-tight font-semibold">{words.title}</p>
        <p data-testid="verdict-reason" className="text-lg">{words.reason}</p>
        <p data-testid="verdict-meaning" className="text-muted-foreground">{words.meaning}</p>
        <FileMatchCheck check={r.file_match_check} />
      </div>
      <RangeChart result={r} minDifference={e.min_difference} selfCheck={selfCheck} measure={e.measure} />
      {counts ? (
        <p data-testid="verdict-counts">
          {counts.who} was <b>better on {counts.better}</b>, <b>equal on {counts.equal}</b> and <b>worse on {counts.worse}</b> of {counts.of} {e.own ? 'cases' : 'tickets'}.
        </p>
      ) : null}
      <SideTable e={e} sides={r.sides} />
      {limit ? <p data-testid="verdict-limit" className="text-sm text-muted-foreground">{limit}</p> : null}
    </div>
  )
}
