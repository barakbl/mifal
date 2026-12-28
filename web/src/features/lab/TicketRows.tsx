import { ChevronDownIcon, ChevronUpIcon } from 'lucide-react'
import { useId, useState } from 'react'
import { Skeleton } from '@/components/ui/skeleton'
import { MarkdownPreview } from '@/features/editor/inspector/MarkdownPreview'
import { formatCost } from '@/lib/format-run'
import type { LabExperimentDetail, LabTicketRow, LabTicketSide } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { ErrorBox } from './ErrorBox'
import { useTicketPlans } from './hooks'
import { sideName } from './lib'
import { usePrint } from './print'
import { measureView, minutes, OUTCOME_WORDS, percent, rowsLine, valueText, type MeasureView } from './result'

/** B better: bold. Equal: muted. B worse: bold red (R102). */
const OUTCOME_CLASS = { better: 'font-semibold', equal: 'font-medium text-muted-foreground', worse: 'font-semibold text-destructive' } as const

/** One side of one ticket: the setting, the measure, the plan and the files it named against the merged ones. */
function PlanBox({ which, e, side, merged }: { which: 'a' | 'b'; e: LabExperimentDetail; side: LabTicketSide | null; merged: string[] }) {
  const letter = which.toUpperCase()
  const name = sideName(e.change, e.sides, which)
  const m = measureView(e.measure)
  const main = m.fileMatch ? null : m // the main measure of the Trial, when it is not file match (#1460)
  const missed = side ? merged.filter((f) => !side.hit.includes(f)) : []
  return (
    <div data-testid={`ticket-plan-${which}`} className="grid min-w-0 content-start gap-3 rounded-lg border p-3">
      <h5 className="font-semibold">
        <span className="mr-2 inline-grid size-6 place-items-center rounded-md border border-foreground align-middle text-xs font-bold" aria-hidden>{letter}</span>
        <span className="sr-only">Side </span>{which === 'a' ? 'A' : 'B'}{name ? <span className="font-normal text-muted-foreground">, {name}</span> : null}
      </h5>
      {side === null ? (
        <p className="text-muted-foreground">There is no plan for this side.</p>
      ) : (
        <>
          <p className="text-sm text-muted-foreground tabular-nums">
            {main ? `${main.name} ${valueText(side.value, main)} · ` : ''}File match {percent(side.file_match)} · {formatCost(side.cost_usd)} · {minutes(side.minutes)}
          </p>
          {side.error ? <p className="font-mono text-xs break-words text-destructive [overflow-wrap:anywhere]" role="alert">Planning failed: {side.error}</p> : null}
          {side.plan_md ? (
            <div className="max-h-[28rem] overflow-auto rounded-md bg-muted/40 p-2" tabIndex={0} role="region" aria-label={`Plan of side ${letter}`}>
              <MarkdownPreview source={side.plan_md} />
            </div>
          ) : !side.error ? <p className="text-muted-foreground">There is no plan for this side.</p> : null}
          <div className="grid gap-1 text-sm">
            <p className="font-medium">Files it named</p>
            {side.files.length === 0 ? <p className="text-muted-foreground">None.</p> : (
              <ul className="grid gap-0.5">
                {side.files.map((f) => {
                  const hit = side.hit.includes(f)
                  return (
                    <li key={f} className="flex flex-wrap items-baseline gap-x-2">
                      <code className="font-mono text-xs break-all">{f}</code>
                      <span className={cn('text-xs', hit ? 'font-medium' : 'text-muted-foreground')}>{hit ? 'merged' : 'not merged'}</span>
                    </li>
                  )
                })}
              </ul>
            )}
            {missed.length > 0 ? (
              <>
                <p className="mt-1 font-medium">Merged files it missed</p>
                <ul className="grid gap-0.5">{missed.map((f) => <li key={f}><code className="font-mono text-xs break-all">{f}</code></li>)}</ul>
              </>
            ) : null}
          </div>
        </>
      )}
    </div>
  )
}

/** The two plans of an open row. Asked for only when this mounts, that is, when the row is opened (d7). */
function OwnSide({ which, side }: { which: 'a' | 'b'; side: LabTicketSide | null }) {
  const letter = which.toUpperCase()
  const text = (s: string | null | undefined) => (s && s.trim() ? <pre tabIndex={0} className="max-h-60 overflow-auto rounded-md bg-muted/40 p-2 font-mono text-xs whitespace-pre-wrap break-words [overflow-wrap:anywhere]">{s}</pre> : null)
  return (
    <div data-testid={`ticket-plan-${which}`} className="grid min-w-0 content-start gap-2 rounded-lg border p-3">
      <h5 className="font-semibold"><span className="mr-2 inline-grid size-6 place-items-center rounded-md border border-foreground align-middle text-xs font-bold" aria-hidden>{letter}</span><span className="sr-only">Command </span>{letter}</h5>
      {side === null ? <p className="text-muted-foreground">This command did not run.</p> : (
        <>
          <p className="text-sm text-muted-foreground tabular-nums">
            {side.score == null ? 'No score' : `Score ${side.score}`} · exit {side.exit_code ?? '-'} · {side.seconds == null ? '-' : `${side.seconds.toFixed(2)} s`}
          </p>
          {side.error ? <p className="font-mono text-xs break-words text-destructive [overflow-wrap:anywhere]" role="alert">{side.error}</p> : null}
          {text(side.stdout) ? <><p className="text-sm font-medium">Output</p>{text(side.stdout)}</> : null}
          {text(side.stderr) ? <><p className="text-sm font-medium">Errors</p>{text(side.stderr)}</> : null}
        </>
      )}
    </div>
  )
}

function Plans({ repo, e, row }: { repo: string; e: LabExperimentDetail; row: LabTicketRow }) {
  const q = useTicketPlans(repo, e.id, row.ticket, true)
  if (q.isPending) {
    return (
      <div aria-busy="true" aria-label="Loading the plans" data-testid="ticket-plans-loading" className="grid gap-3 md:grid-cols-2">
        {[0, 1].map((i) => <div key={i} className="grid gap-2 rounded-lg border p-3"><Skeleton className="h-4 w-1/3" /><Skeleton className="h-4 w-full" /><Skeleton className="h-4 w-2/3" /></div>)}
      </div>
    )
  }
  if (q.isError) {
    return <ErrorBox title="The plans could not be loaded." hint="Nothing was changed. Try again in a moment." message={q.error.message} onRetry={() => void q.refetch()} retrying={q.isFetching} />
  }
  const p = q.data
  const first = p.first === 'a' ? 'A' : 'B'
  if (e.own) {
    return (
      <div className="grid gap-3">
        <p className="text-sm text-muted-foreground">{p.left_out ? `Left out: ${p.left_out}` : `Command ${first} ran first.`}</p>
        <div className="grid gap-3 md:grid-cols-2"><OwnSide which="a" side={p.a} /><OwnSide which="b" side={p.b} /></div>
      </div>
    )
  }
  return (
    <div className="grid gap-3">
      <p className="text-sm text-muted-foreground">{p.left_out ? `Left out: ${p.left_out}` : `Side ${first} was planned first.`}</p>
      <div className="grid gap-3 md:grid-cols-2">
        <PlanBox which="a" e={e} side={p.a} merged={p.merged_files} />
        <PlanBox which="b" e={e} side={p.b} merged={p.merged_files} />
      </div>
    </div>
  )
}

/** What a row says: the ticket and its title, then "Left out" or both sides and the outcome. The button of the page and the print row share it. */
function RowText({ row, m, own }: { row: LabTicketRow; m: MeasureView; own?: boolean }) {
  const width = m.fraction ? 'md:w-16' : 'md:w-28'
  return (
    <span className="min-w-0 flex-1 md:flex md:items-baseline md:gap-6">
      <span className="block min-w-0 md:flex-1 [overflow-wrap:anywhere]">
        {own ? <span className="text-muted-foreground">Case </span> : <span className="tabular-nums text-muted-foreground">#{row.ticket}</span>}{row.title ? `${own ? '' : ' '}${row.title}` : ''}
      </span>
      {row.left_out || row.outcome === null ? (
        <span data-testid="ticket-left-out" className="mt-1 block text-muted-foreground md:mt-0 md:w-[15rem] md:shrink-0">Left out</span>
      ) : (
        <span className="mt-1 flex gap-4 tabular-nums md:mt-0 md:shrink-0">
          <span className={width}>A {valueText(row.a, m)}</span>
          <span className={width}>B {valueText(row.b, m)}</span>
          <span data-testid="ticket-outcome" data-outcome={row.outcome} className={cn('md:w-20', OUTCOME_CLASS[row.outcome])}>{OUTCOME_WORDS[row.outcome]}</span>
        </span>
      )}
    </span>
  )
}

function TicketRow({ repo, e, row }: { repo: string; e: LabExperimentDetail; row: LabTicketRow }) {
  const print = usePrint()
  const [open, setOpen] = useState(false)
  const panel = useId()
  const Chevron = open ? ChevronUpIcon : ChevronDownIcon
  if (print) {
    // the two plans of a ticket stay closed in the PDF; the row is its text
    return (
      <li data-testid="ticket-row" data-ticket={row.ticket} data-left-out={row.left_out ? '' : undefined} className="border-b last:border-b-0">
        <div className="flex w-full items-start gap-3 py-3 text-left"><RowText row={row} m={measureView(e.measure)} own={!!e.own} /></div>
      </li>
    )
  }
  return (
    <li data-testid="ticket-row" data-ticket={row.ticket} data-left-out={row.left_out ? '' : undefined} className="border-b last:border-b-0">
      <button
        type="button"
        id={`ticket-${row.ticket}`}
        data-action="open-ticket"
        aria-expanded={open}
        aria-controls={panel}
        onClick={() => setOpen((o) => !o)}
        className="flex min-h-11 w-full items-start gap-3 rounded-md py-3 text-left outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
      >
        <RowText row={row} m={measureView(e.measure)} own={!!e.own} />
        <Chevron aria-hidden className="mt-1 size-4 shrink-0" />
      </button>
      <div id={panel} hidden={!open} className={cn(open && 'pb-4')}>
        {open ? <Plans repo={repo} e={e} row={row} /> : null}
      </div>
    </li>
  )
}

/** "Tickets and their plans": one row per ticket of an ended Trial, counted first, then left out; a row opens both plans (R38, R103, R105). */
export function TicketRows({ repo, e }: { repo: string; e: LabExperimentDetail }) {
  const print = usePrint()
  const rows = e.ticket_rows ?? []
  if (rows.length === 0) return null
  return (
    <section className="grid gap-2 border-t pt-5" data-testid="verdict-tickets">
      <h4 className="font-semibold">{e.own ? 'Cases and their commands' : 'Tickets and their plans'}</h4>
      <p className="text-sm text-muted-foreground">{e.own ? rowsLine(rows).replace(/tickets?/g, (w) => (w === 'ticket' ? 'case' : 'cases')) : rowsLine(rows)}{print ? '' : e.own ? ' Open a case to see what both commands did.' : ' Open a ticket to compare both plans.'}</p>
      <ul className="mt-2 border-t" aria-label={e.own ? 'Cases' : 'Tickets'}>
        {rows.map((row) => <TicketRow key={row.ticket} repo={repo} e={e} row={row} />)}
      </ul>
    </section>
  )
}
