import type { LabExperimentDetail } from '@/lib/api/types'
import { RepeatAction } from './DecisionBlock'
import { ScreenOnly } from './print'
import { countedRows, leftOutRows } from './result'
import { FileMatchCheck, SideTable } from './VerdictResult'


/** Who stopped it: the Lab itself (a failed ticket limit, a missing pool) or the owner. */
const byTheLab = (e: LabExperimentDetail) => e.events?.some((ev) => ev.to_state === 'stopped' && ev.who === 'lab') ?? false

/** "You stopped it after 6 of 20 tickets (5 counted, 1 left out), so there is no verdict." */
function stoppedSentence(e: LabExperimentDetail): string {
  const rows = e.ticket_rows ?? []
  const counted = countedRows(rows).length
  const out = leftOutRows(rows).length
  const T = e.own ? 'case' : 'ticket'
  const who = byTheLab(e) ? 'The Lab' : 'You'
  let when: string
  if (!e.locked_at) when = 'before it started'
  else if (rows.length === 0) when = `before any ${T} was counted`
  else {
    const of = e.tickets ? ` of ${e.tickets}` : ''
    when = `after ${rows.length}${of} ${T}s (${counted} counted, ${out === 0 ? 'none left out' : `${out} left out`})`
  }
  return `${who} stopped it ${when}, so there is no verdict.`
}

/**
 * The Verdict step of a stopped experiment (#1422, R18, R104): "No verdict" and why. No chart, no choices and no decision button; only
 * what was counted so far and Repeat. A Trial that counted a ticket still shows the averages of what it had.
 */
export function StoppedResult({ repo, e }: { repo: string; e: LabExperimentDetail }) {
  const limit = e.limit_note
  const reason = e.stop_reason.trim()
  const lab = byTheLab(e)
  return (
    <div data-testid="verdict-result" data-verdict="none" className="grid gap-5">
      <div className="grid gap-2">
        <p data-testid="verdict-name" className="text-[28px] leading-tight font-semibold">No verdict</p>
        <p data-testid="verdict-reason" className="text-lg">{stoppedSentence(e)}</p>
      </div>
      {reason ? (
        <div data-testid="stop-reason" className="grid gap-0.5">
          <p className="text-sm text-muted-foreground">{lab ? 'Why it stopped' : 'Why you stopped it'}</p>
          <p className="text-lg whitespace-pre-line [overflow-wrap:anywhere]">{reason}</p>
        </div>
      ) : null}
      <FileMatchCheck check={e.file_match_check} />
      <SideTable e={e} sides={e.stopped_sides ?? undefined} />
      {e.stopped_sides && limit ? <p data-testid="verdict-limit" className="text-sm text-muted-foreground">{limit}</p> : null}
      {e.mode === 'trial' && !e.own ? (
        <ScreenOnly>
          <section className="grid gap-3 border-t pt-5" data-testid="stopped-repeat">
            <RepeatAction repo={repo} id={e.id} />
          </section>
        </ScreenOnly>
      ) : null}
    </div>
  )
}

