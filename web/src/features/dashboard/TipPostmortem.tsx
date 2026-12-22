import { useRef, useState } from 'react'
import { LoaderCircleIcon, RotateCwIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import type { Postmortem, PostmortemRule, TipReport, TipVerdictKey } from '@/lib/api/types'
import { formatCost } from '@/lib/format-run'
import { useRuleActions, useTipReport, useWritePostmortem } from './tipHooks'
import { PanelEmpty, PanelShell } from './PanelShell'
import { MAX_RULES, VERDICT_LABEL } from './tipLib'
import { TipRules } from './TipRules'
import { TipVerdictList } from './TipVerdictList'

interface Props {
  repo: string
  from?: string
  to?: string
  tz?: string
}

const day = (iso: string) => iso.slice(0, 10)

function RuleCard({ repo, pm, index, rule, full }: { repo: string; pm: Postmortem; index: number; rule: PostmortemRule; full: boolean }) {
  const { decide } = useRuleActions(repo)
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState(rule.text)
  const pending = decide.isPending
  const open = rule.state === 'proposed'
  return (
    <li data-testid="pm-rule" data-state={rule.state} className="min-w-0 rounded-lg border bg-background/40 p-3">
      {editing ? (
        <>
          <label htmlFor={`rule-${pm.id}-${index}`} className="sr-only">The rule, as the Planner will read it</label>
          <textarea id={`rule-${pm.id}-${index}`} data-testid="pm-rule-text" rows={3} maxLength={400} value={text} onChange={(e) => setText(e.target.value)} className="w-full rounded-md border bg-background p-2 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring" />
        </>
      ) : (
        <p className="break-words text-sm font-medium" data-testid="pm-rule-label">{rule.text}</p>
      )}
      {rule.pattern && <p className="text-xs text-muted-foreground">From the pattern: {rule.pattern}</p>}
      <p className="mt-1 text-xs" data-testid="pm-rule-numbers">
        Covers {rule.covers_wrong} of the {rule.total_wrong} wrong tips ({rule.wrong_tickets.join(', ')}). {rule.would_flip} right {rule.would_flip === 1 ? 'tip has' : 'tips have'} the same trait and would now be called wrong{rule.right_tickets.length > 0 && <> ({rule.right_tickets.join(', ')})</>}.
      </p>
      {open ? (
        <div className="mt-2 flex flex-wrap gap-2">
          <Button type="button" size="sm" data-testid="pm-rule-accept" className="max-md:min-h-11" disabled={pending || full || !text.trim()} onClick={() => decide.mutate({ id: pm.id, index, action: 'accept', text: text.trim() })}>
            {pending && <LoaderCircleIcon aria-hidden className="animate-spin" />}Accept
          </Button>
          <Button type="button" size="sm" variant="outline" data-testid="pm-rule-edit" className="max-md:min-h-11" disabled={pending} aria-pressed={editing} onClick={() => setEditing(!editing)}>{editing ? 'Stop editing' : 'Edit'}</Button>
          <Button type="button" size="sm" variant="ghost" data-testid="pm-rule-reject" className="max-md:min-h-11" disabled={pending} onClick={() => decide.mutate({ id: pm.id, index, action: 'reject' })}>Reject</Button>
          {full && <p className="w-full text-xs text-muted-foreground" data-testid="pm-rule-full">The repo has {MAX_RULES} rules: remove one to accept another.</p>}
        </div>
      ) : (
        <p className="mt-1 text-xs font-medium" data-testid="pm-rule-state">{rule.state === 'accepted' ? 'Accepted: the Planner reads it.' : 'Rejected.'}</p>
      )}
      {decide.error && <p role="alert" className="mt-1 text-sm text-status-fail-text" data-testid="pm-rule-error">{decide.error instanceof Error ? decide.error.message : 'Could not save your decision.'}</p>}
    </li>
  )
}

/** A written post-mortem: the four questions. The numbers of the first answer are code's; patterns and rules were checked against the runs. */
export function PostmortemView({ repo, pm, rulesFull }: { repo: string; pm: Postmortem; rulesFull: boolean }) {
  return (
    <article data-testid="postmortem" aria-label={`Post-mortem of ${day(pm.from)} to ${day(pm.to)}`} className="space-y-3 rounded-lg border p-3">
      <p className="text-xs text-muted-foreground" data-testid="pm-meta">
        {day(pm.from)} to {day(pm.to)} · {pm.runs} {pm.runs === 1 ? 'run' : 'runs'} · cost {formatCost(pm.cost_usd)} (estimated {formatCost(pm.estimate_usd)})
      </p>
      <section aria-label="Did high effort help?">
        <h4 className="text-sm font-medium">1. Did high effort help?</h4>
        <p className="text-sm" data-testid="pm-answer-1">{pm.answer_1}</p>
      </section>
      <section aria-label="Where were the tips wrong?">
        <h4 className="text-sm font-medium">2. Where were the tips wrong?</h4>
        {pm.patterns.length === 0 ? <p className="text-sm text-muted-foreground" data-testid="pm-no-patterns">No pattern is backed by 3 or more runs.</p> : (
          <ul className="list-disc space-y-1 pl-5 text-sm">
            {pm.patterns.map((p, i) => (
              <li key={i} data-testid="pm-pattern">{p.text} <span className="text-xs text-muted-foreground">({VERDICT_LABEL[p.verdict]}: {p.tickets.join(', ')})</span></li>
            ))}
          </ul>
        )}
        {pm.dropped_patterns > 0 && (
          <p className="mt-1 text-xs text-muted-foreground" data-testid="pm-dropped">
            {pm.dropped_patterns} {pm.dropped_patterns === 1 ? 'pattern was' : 'patterns were'} dropped: they did not name 3 runs that exist and fit.
          </p>
        )}
      </section>
      <section aria-label="What should the Planner learn?">
        <h4 className="text-sm font-medium">3. What should the Planner learn?</h4>
        {pm.rules.length === 0 ? <p className="text-sm text-muted-foreground" data-testid="pm-no-rules">No rule to propose.</p> : (
          <ul className="space-y-2">{pm.rules.map((r, i) => <RuleCard key={i} repo={repo} pm={pm} index={i} rule={r} full={rulesFull} />)}</ul>
        )}
        {pm.dropped_rules > 0 && <p className="mt-1 text-xs text-muted-foreground" data-testid="pm-dropped-rules">{pm.dropped_rules} proposed {pm.dropped_rules === 1 ? 'rule was' : 'rules were'} dropped: its pattern or its runs did not check out.</p>}
      </section>
      <section aria-label="What next?">
        <h4 className="text-sm font-medium">4. What next?</h4>
        <p className="text-sm" data-testid="pm-next">{pm.next_text}</p>
      </section>
    </article>
  )
}

function Counts({ report }: { report: TipReport }) {
  return (
    <ul className="flex flex-wrap gap-2 text-xs" data-testid="tip-counts" aria-label="Verdicts">
      {(Object.keys(VERDICT_LABEL) as TipVerdictKey[]).map((k) => (
        <li key={k} className="rounded-full border px-2 py-0.5 tabular-nums"><span data-testid={`tip-count-${k}`}>{report.counts[k] ?? 0}</span> {VERDICT_LABEL[k]}</li>
      ))}
    </ul>
  )
}

function Write({ repo, report, from, to, tz }: { repo: string; report: TipReport; from?: string; to?: string; tz?: string }) {
  const write = useWritePostmortem(repo, { from, to, tz })
  const busy = write.isPending || report.running
  const failed = write.isError
  const cost = formatCost(report.estimate_usd)
  const done = write.data
  const guard = useRef(false)
  return (
    <div className="flex flex-col gap-2" data-testid="pm-write">
      <div className="flex flex-wrap items-center gap-3">
        <Button
          type="button"
          data-testid="pm-write-button"
          className="max-md:min-h-11 max-sm:w-full"
          disabled={busy || report.rows.length === 0}
          aria-busy={busy || undefined}
          onClick={() => {
            if (guard.current) return
            guard.current = true
            write.mutate(undefined, { onSettled: () => { guard.current = false } })
          }}
        >
          {busy ? <LoaderCircleIcon aria-hidden className="animate-spin" /> : failed ? <RotateCwIcon aria-hidden /> : null}
          {busy ? 'Writing the post-mortem…' : failed ? `Try again (about ${cost})` : `Write post-mortem (about ${cost})`}
        </Button>
        <p className="text-xs text-muted-foreground" data-testid="pm-cost-line" role="status">
          {busy ? `One Sonnet call, estimated at ${cost}. It can take a minute.` : done ? `It cost ${formatCost(done.cost_usd)}; the estimate was ${formatCost(done.estimate_usd)}.` : 'One Sonnet call for the dates above. Nothing runs by itself.'}
        </p>
      </div>
      {failed && (
        <p role="alert" data-testid="pm-failed" className="text-sm text-status-fail-text">{write.error instanceof Error ? write.error.message : 'The post-mortem failed.'}</p>
      )}
    </div>
  )
}

/** "Tip post-mortem" (#1309): a verdict on each Planner tip, the owner's corrections, a post-mortem written on a click, and the rules the owner accepts. */
export function TipPostmortem({ repo, from, to, tz }: Props) {
  const q = useTipReport(repo, { from, to, tz })
  const [openId, setOpenId] = useState<string | null>(null)
  const report = q.data
  const list = report?.postmortems ?? []
  const shown = list.find((p) => p.id === openId) ?? list[0]
  return (
    <PanelShell testid="tip-postmortem-panel" title="Tip post-mortem" hint="Was each Planner tip right? A verdict by rule for every run with a tip; you can correct it. A post-mortem is written only when you press the button.">
      {q.isPending ? (
        <div data-testid="tip-loading" aria-busy="true" aria-label="Loading the verdicts" className="space-y-2"><Skeleton className="h-5 w-2/3" /><Skeleton className="h-20" /><Skeleton className="h-20" /></div>
      ) : q.isError || !report ? (
        <div role="alert" data-testid="tip-error" className="flex flex-wrap items-center gap-3 text-sm text-status-fail-text">
          <span>Could not read the verdicts{q.error instanceof Error ? `: ${q.error.message}` : '.'}</span>
          <Button type="button" size="sm" variant="outline" className="max-md:min-h-11" onClick={() => void q.refetch()}><RotateCwIcon aria-hidden />Try again</Button>
        </div>
      ) : (
        <div className="space-y-4">
          {report.rows.length === 0 ? (
            <PanelEmpty testid="tip-empty">No finished run with a Planner tip in these dates yet.</PanelEmpty>
          ) : (
            <>
              <Counts report={report} />
              <TipVerdictList repo={repo} rows={report.rows} />
            </>
          )}
          <Write repo={repo} report={report} from={from} to={to} tz={tz} />
          {list.length > 1 && (
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <label htmlFor="pm-open" className="text-muted-foreground">Earlier post-mortems</label>
              <select id="pm-open" data-testid="pm-open" className="h-9 min-w-0 rounded-md border bg-background px-2 text-sm max-md:h-11" value={shown?.id ?? ''} onChange={(e) => setOpenId(e.target.value)}>
                {list.map((p) => <option key={p.id} value={p.id}>{day(p.created_at)} · {day(p.from)} to {day(p.to)} · {formatCost(p.cost_usd)}</option>)}
              </select>
            </div>
          )}
          {shown && <PostmortemView key={shown.id} repo={repo} pm={shown} rulesFull={report.rules.length >= MAX_RULES} />}
          <TipRules repo={repo} rules={report.rules} effects={report.rule_effects} />
        </div>
      )}
    </PanelShell>
  )
}
