// Structured sections of the step panel: planner (risk, next, questions, plan), research swarm, user review.
import { useState } from 'react'
import { ArrowRightIcon, CheckIcon, ChevronRightIcon, ExternalLinkIcon, FlaskConicalIcon, HandIcon, XIcon } from 'lucide-react'
import { StatusDot, StatusIcon, STATUS_META } from '@/components/run-status'
import { Skeleton } from '@/components/ui/skeleton'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { MarkdownPreview } from '@/features/editor/inspector/MarkdownPreview'
import { ReviewAnswers, ReviewForm } from '@/features/review/ReviewForm'
import { recommendedOption } from '@/features/review/QuestionOptions'
import { isShaped, QuestionCard } from '@/features/review/QuestionText'
import { RiskBadge } from '@/features/review/RiskBadge'
import { RISK_LABEL, RISK_STYLE } from '@/features/review/lib'
import type { CoderTip, ModelChange, Decision, DecisionChange, PlannerOutput, ResearchAgentRecord, ResearchFinding, ResearchItem, StepDetail, StepRecord, PlannerBoostRecord, TipEffortRecord, TipModelRecord } from '@/lib/api/types'
import { formatCost, formatDuration } from '@/lib/format-run'
import { cn } from '@/lib/utils'
import { CodeBlock, CopyButton, SectionLabel } from './common'
import { useStepFile } from './hooks'
import { settingText } from '@/features/modelpicker/lib'
import { formatCoderTip, formatPlannerBoost, researchAgents } from './lib/model'
import { TraceView } from './TraceView'
import { settledLabel } from './lib/decisions'

// ---------------------------------------------------------------- planner

const NEXT_LABEL: Record<PlannerOutput['next'], string> = { code: 'code', research: 'research', ask: 'ask you', deep: 'deep research' }

/** The planner's questions with their options; the recommended one is marked. A plain-text question is just text. */
function QuestionList({ questions }: { questions: PlannerOutput['questions'] }) {
  return (
    <ol className="space-y-1.5" aria-label="Questions for you" data-testid="planner-questions">
      {questions.map((q, i) => {
        const text = typeof q === 'string' ? q : q.question
        const options = typeof q === 'string' ? [] : q.options
        const rec = typeof q === 'string' ? null : recommendedOption(q)
        if (typeof q !== 'string' && isShaped(q)) { // #1474: the same parts in the same order everywhere
          return (
            <li key={i} className="rounded-lg border bg-card px-3 py-2.5 text-sm" data-testid={`planner-question-${i}`}>
              <QuestionCard item={q} number={i + 1} />
            </li>
          )
        }
        return (
          <li key={i} className="flex gap-2 rounded-lg border bg-card px-3 py-2 text-sm">
            <span className="mt-px font-mono text-xs text-muted-foreground tabular-nums">{i + 1}.</span>
            <div className="min-w-0 flex-1 space-y-1.5">
              <MarkdownPreview source={text} />
              {options.length > 0 && (
                <ul className="space-y-1" aria-label="Options" data-testid={`planner-options-${i}`}>
                  {options.map((o) => (
                    <li key={o.id} data-recommended={rec?.id === o.id || undefined} className="flex flex-wrap items-baseline gap-x-2 text-xs">
                      <span className="font-medium break-words">{o.label}</span>
                      {rec?.id === o.id && <span data-testid="planner-recommended" className="rounded-full bg-brand/10 px-1.5 py-0.5 text-[10px] font-medium text-brand">Recommended</span>}
                      {o.description && <span className="min-w-0 break-words text-muted-foreground">{o.description}</span>}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </li>
        )
      })}
    </ol>
  )
}

function NumberedList({ items, label }: { items: string[]; label: string }) {
  return (
    <ol className="space-y-1.5" aria-label={label}>
      {items.map((q, i) => (
        <li key={i} className="flex gap-2 rounded-lg border bg-card px-3 py-2 text-sm">
          <span className="mt-px font-mono text-xs text-muted-foreground tabular-nums">{i + 1}.</span>
          <div className="min-w-0 flex-1"><MarkdownPreview source={q} /></div>
        </li>
      ))}
    </ol>
  )
}

/** The plan's decisions (#621): title, choice, risk and reversible chips; a row expands to the alternatives and the reason.
 * `changes` are the Coder's departures from them (its handoff). */
export function DecisionsCard({ decisions, changes = [] }: { decisions: Decision[]; changes?: DecisionChange[] }) {
  const [open, setOpen] = useState<Set<string>>(new Set())
  if (decisions.length === 0) return null
  const byId = new Map(changes.map((c) => [c.id, c]))
  const toggle = (id: string) => setOpen((cur) => { const n = new Set(cur); if (!n.delete(id)) n.add(id); return n })
  return (
    <section className="space-y-1.5" data-testid="decisions-card">
      <SectionLabel>Decisions</SectionLabel>
      <ul className="divide-y rounded-lg border bg-card" aria-label="Decisions">
        {decisions.map((d) => {
          const expanded = open.has(d.id)
          const change = byId.get(d.id)
          const settled = settledLabel(d)
          return (
            <li key={d.id} data-testid="decision" data-decision-id={d.id}>
              <button
                type="button" aria-expanded={expanded} aria-controls={`decision-${d.id}`} onClick={() => toggle(d.id)}
                className="flex w-full min-w-0 items-start gap-2 px-3 py-2 text-left text-sm hover:bg-muted/40 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
              >
                <ChevronRightIcon className={cn('mt-0.5 size-3.5 shrink-0 text-muted-foreground transition-transform', expanded && 'rotate-90')} aria-hidden />
                <span className="min-w-0 flex-1 space-y-1">
                  <span className="block font-medium break-words">{d.title}</span>
                  <span className="block text-xs break-words text-muted-foreground">{d.choice}</span>
                  <span className="flex flex-wrap items-center gap-1.5">
                    {settled && <span data-testid="decision-settled" data-settled-by={d.settled_by} className="inline-flex min-h-[18px] max-w-full items-center rounded-full bg-primary/10 px-1.5 text-xs font-medium py-0.5 break-words text-foreground ring-1 ring-primary/25 ring-inset">{settled}</span>}
                    {d.source === 'ticket' && <span data-testid="decision-ticket" className="inline-flex h-[18px] items-center rounded-full bg-muted px-1.5 text-xs font-medium text-muted-foreground ring-1 ring-border ring-inset">from the ticket</span>}
                    <span data-testid="decision-risk" data-risk={d.risk} className={cn('inline-flex h-[18px] items-center rounded-full px-1.5 text-xs font-medium capitalize ring-1 ring-inset', RISK_STYLE[d.risk].badge)}>{RISK_LABEL[d.risk]}</span>
                    <span className="inline-flex h-[18px] items-center rounded-full bg-muted px-1.5 text-xs font-medium text-muted-foreground ring-1 ring-border ring-inset">{d.reversible ? 'Reversible' : 'Irreversible'}</span>
                    {d.kind === 'product' && <span className="inline-flex h-[18px] items-center rounded-full bg-muted px-1.5 text-xs font-medium text-muted-foreground ring-1 ring-border ring-inset">Product</span>}
                    {change && <span data-testid="decision-changed" className="inline-flex h-[18px] items-center rounded-full bg-status-warn/15 px-1.5 text-xs font-medium text-status-warn-text ring-1 ring-status-warn/30 ring-inset">Coder changed this</span>}
                  </span>
                </span>
              </button>
              {expanded && (
                <div id={`decision-${d.id}`} className="space-y-2 border-t bg-background/40 px-3 py-2 pl-8 text-xs">
                  {change && (
                    <p className="rounded-md border border-status-warn/30 bg-status-warn/8 px-2 py-1.5 break-words text-status-warn-text">
                      <span className="font-medium">The Coder chose: </span>{change.new_choice}{change.why && <> — {change.why}</>}
                    </p>
                  )}
                  {d.alternatives.length > 0 && (
                    <div>
                      <p className="font-medium text-muted-foreground">Alternatives</p>
                      <ul className="list-disc space-y-0.5 pl-4 break-words">{d.alternatives.map((a, i) => <li key={i}>{a}</li>)}</ul>
                    </div>
                  )}
                  {d.reason && (
                    <div>
                      <p className="font-medium text-muted-foreground">Reason</p>
                      <p className="break-words">{d.reason}</p>
                    </div>
                  )}
                </div>
              )}
            </li>
          )
        })}
      </ul>
    </section>
  )
}

/** #832: the Coder step where the owner's model/effort change first applied. */
export function ModelChangeLine({ change }: { change: ModelChange }) {
  const from = settingText(change.from.model, change.from.effort) || 'Default'
  const to = settingText(change.to.model, change.to.effort) || 'Default'
  return (
    <p className="text-xs text-muted-foreground" data-testid="model-change-line">
      <span className="font-medium text-foreground/90">Model changed by you: {from} → {to}</span>
      <span> · first applied at this step{change.followed_tip === true ? ' · the Planner’s tip' : ''}</span>
    </p>
  )
}

/** #827: the Planner's advice next to what ran; `why` is the reason. Advice only. */
export function CoderTipLine({ tip, ran, applied, appliedModel }: { tip: CoderTip; ran?: Pick<StepRecord, 'model' | 'effort'> | null; applied?: TipEffortRecord | null; appliedModel?: TipModelRecord | null }) {
  return (
    <p className="text-xs text-muted-foreground" data-testid="coder-tip-line">
      <span className="font-medium text-foreground/90">{formatCoderTip(tip, ran, applied, appliedModel)}</span>
      {tip.why && <span> · {tip.why}</span>}
    </p>
  )
}

/** #1382: what the Planner ran with and why, when the stronger Planner setting was on. */
export function PlannerBoostLine({ boost, step }: { boost: PlannerBoostRecord; step: Pick<StepRecord, 'model' | 'effort'> }) {
  return (
    <p className="text-xs text-muted-foreground" data-testid="planner-boost-line">
      <span className="font-medium text-foreground/90">Planner {formatPlannerBoost(boost, step)}</span>
    </p>
  )
}

export function PlannerView({ planner, decisionChanges }: { planner: PlannerOutput; decisionChanges?: DecisionChange[] }) {
  return (
    <div className="space-y-3" data-testid="planner-view">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <RiskBadge risk={planner.risk} testId="planner-risk" className="h-6 px-2 text-xs" />
        {planner.risk.note && <span className={cn('min-w-0 text-xs break-words', RISK_STYLE[planner.risk.level].text)} data-testid="planner-risk-note">{planner.risk.note}</span>}
        <span className="inline-flex items-center gap-1 text-xs text-muted-foreground" data-testid="planner-next">
          <ArrowRightIcon className="size-3" aria-hidden /> Next: <span className="font-medium text-foreground/90">{NEXT_LABEL[planner.next]}</span>
        </span>
      </div>
      {planner.coder_tip && <CoderTipLine tip={planner.coder_tip} />}
      {planner.next === 'research' && planner.research_questions.length > 0 && (
        <section className="space-y-1.5">
          <SectionLabel>Research questions</SectionLabel>
          <NumberedList items={planner.research_questions} label="Research questions" />
        </section>
      )}
      {planner.next === 'ask' && planner.questions.length > 0 && (
        <section className="space-y-1.5">
          <SectionLabel>Questions for you</SectionLabel>
          <QuestionList questions={planner.questions} />
        </section>
      )}
      <section className="space-y-1.5">
        <SectionLabel>Plan</SectionLabel>
        <div className="rounded-lg border bg-card px-3 py-2.5">
          {planner.plan_md.trim() ? <MarkdownPreview source={planner.plan_md} /> : <p className="text-sm text-muted-foreground">No plan written.</p>}
        </div>
      </section>
      <DecisionsCard decisions={planner.decisions ?? []} changes={decisionChanges} />
    </div>
  )
}

// ---------------------------------------------------------------- research

const safeUrl = (u: string) => /^https?:\/\//i.test(u)

const CONFIDENCE: Record<ResearchFinding['confidence'], string> = {
  low: 'bg-status-warn/15 text-status-warn-text ring-status-warn/30',
  medium: 'bg-muted text-muted-foreground ring-border',
  high: 'bg-status-ok/12 text-status-ok-text ring-status-ok/25',
}

function Sources({ sources }: { sources: ResearchFinding['sources'] }) {
  if (sources.length === 0) return <p className="text-xs text-muted-foreground italic">No sources cited.</p>
  return (
    <ul className="space-y-1" aria-label="Sources">
      {sources.map((s, i) => (
        <li key={`${s.url}-${i}`} className="flex min-w-0 items-start gap-1.5 text-xs">
          <ExternalLinkIcon className="mt-0.5 size-3 shrink-0 text-muted-foreground" aria-hidden />
          {safeUrl(s.url) ? (
            <a href={s.url} target="_blank" rel="noopener noreferrer" className="min-w-0 break-all text-primary underline-offset-2 hover:underline touch-target-block">{s.title || s.url}</a>
          ) : (
            <span className="min-w-0 break-all">{s.title || s.url}</span>
          )}
        </li>
      ))}
    </ul>
  )
}

function AgentFile({ ticket, seq, step, name, agent, markdown }: { ticket: string; seq: number; step: string; name: string; agent: number; markdown?: boolean }) {
  const q = useStepFile(ticket, seq, step, name, true, agent)
  if (q.isPending) return <Skeleton className="h-20 w-full" aria-label="Loading" />
  if (q.isError || !q.data.trim()) return <p className="text-sm text-muted-foreground">Not available.</p>
  return (
    <div className="relative">
      <CopyButton text={q.data} label={`Copy ${name}`} className="absolute top-1 right-2 z-[1] bg-muted/80" />
      {markdown ? (
        <div tabIndex={0} className="max-h-96 overflow-y-auto rounded-lg border bg-card px-3 py-2.5 outline-none focus-visible:ring-2 focus-visible:ring-ring/50"><MarkdownPreview source={q.data} /></div>
      ) : (
        <CodeBlock maxHeight="max-h-96">{q.data}</CodeBlock>
      )}
    </div>
  )
}

function AnswerTab({ agent, item }: { agent: ResearchAgentRecord; item: ResearchItem | undefined }) {
  const f = item?.finding
  if (f) {
    return (
      <div className="space-y-3" data-testid={`research-answer-${agent.index}`}>
        <div className="rounded-lg border bg-card px-3 py-2.5"><MarkdownPreview source={f.answer_md} /></div>
        <div className="space-y-1.5">
          <div className="flex items-center gap-2">
            <SectionLabel>Sources · {f.sources.length}</SectionLabel>
          </div>
          <Sources sources={f.sources} />
        </div>
      </div>
    )
  }
  if (agent.status === 'running') return <p className="py-2 text-sm text-muted-foreground">Researching…</p>
  if (agent.status === 'pending') return <p className="py-2 text-sm text-muted-foreground">Waiting to start.</p>
  if (agent.error) return <p role="alert" className="rounded-lg border border-status-fail/35 bg-status-fail/8 px-3 py-2 text-xs break-words">{agent.error}</p>
  return <p className="py-2 text-sm text-muted-foreground">{agent.summary || 'No answer was recorded.'}</p>
}

type AgentTabId = 'answer' | 'trace' | 'prompt' | 'output'

function AgentCard({ ticket, seq, step, agent, item, open, onToggle }: {
  ticket: string; seq: number; step: string; agent: ResearchAgentRecord; item: ResearchItem | undefined; open: boolean; onToggle: () => void
}) {
  const [tab, setTab] = useState<AgentTabId>('answer')
  const done = agent.status !== 'pending' && agent.status !== 'running'
  const f = item?.finding
  const panelId = `agent-${step}-${agent.index}`
  return (
    <li id={panelId} data-testid={`research-agent-${agent.index}`} data-status={agent.status} className="scroll-mt-4 overflow-hidden rounded-lg border bg-card">
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        aria-controls={`${panelId}-body`}
        className="flex w-full items-start gap-2 px-3 py-2 text-left outline-none hover:bg-muted/40 focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:ring-inset"
      >
        <ChevronRightIcon className={cn('mt-0.5 size-4 shrink-0 text-muted-foreground transition-transform motion-reduce:transition-none', open && 'rotate-90')} aria-hidden />
        <StatusIcon status={agent.status} className="mt-0.5" />
        <span className="min-w-0 flex-1">
          <span className="line-clamp-2 text-sm font-medium break-words"><span className="mr-1.5 font-mono text-xs text-muted-foreground tabular-nums">{agent.index}.</span>{agent.question}</span>
          <span className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-muted-foreground">
            <span>{STATUS_META[agent.status].label}</span>
            {f && <span className={cn('inline-flex h-[18px] items-center rounded-full px-1.5 text-xs font-medium ring-1 ring-inset', CONFIDENCE[f.confidence])} data-testid={`research-confidence-${agent.index}`}>{f.confidence.charAt(0).toUpperCase() + f.confidence.slice(1)} confidence</span>}
            {f && <span>{f.sources.length} source{f.sources.length === 1 ? '' : 's'}</span>}
            {agent.duration_ms != null && <span className="font-mono tabular-nums">{formatDuration(agent.duration_ms)}</span>}
            {agent.cost_usd > 0 && <span className="font-mono tabular-nums">{formatCost(agent.cost_usd)}</span>}
          </span>
        </span>
      </button>
      {open && (
        <div id={`${panelId}-body`} className="border-t bg-background/40 px-3 py-3">
          <Tabs value={tab} onValueChange={(v) => setTab(v as AgentTabId)}>
            <div className="-mx-1 overflow-x-auto px-1 pb-1">
              <TabsList variant="line" className="h-8 w-max" aria-label={`Agent ${agent.index} details`}>
                <TabsTrigger value="answer" className="flex-none px-2.5" data-testid={`agent-${agent.index}-tab-answer`}>Answer</TabsTrigger>
                <TabsTrigger value="trace" className="flex-none px-2.5" data-testid={`agent-${agent.index}-tab-trace`}>Trace</TabsTrigger>
                <TabsTrigger value="prompt" className="flex-none px-2.5" data-testid={`agent-${agent.index}-tab-prompt`}>Prompt</TabsTrigger>
                {done && <TabsTrigger value="output" className="flex-none px-2.5" data-testid={`agent-${agent.index}-tab-output`}>Output</TabsTrigger>}
              </TabsList>
            </div>
            <TabsContent value="answer" className="pt-1"><AnswerTab agent={agent} item={item} /></TabsContent>
            <TabsContent value="trace" className="pt-1">
              <TraceView ticket={ticket} seq={seq} step={step} running={agent.status === 'running'} start={agent.started_at} lineHint={0} agent={agent.index} />
            </TabsContent>
            <TabsContent value="prompt" className="pt-1"><AgentFile ticket={ticket} seq={seq} step={step} name="prompt.md" agent={agent.index} markdown /></TabsContent>
            <TabsContent value="output" className="pt-1"><AgentFile ticket={ticket} seq={seq} step={step} name="output.md" agent={agent.index} markdown /></TabsContent>
          </Tabs>
          {agent.model && (
            <p className="mt-2 font-mono text-[11px] text-muted-foreground">
              {agent.model}{agent.effort ? ` · effort ${agent.effort}` : ''}{agent.num_turns != null ? ` · ${agent.num_turns} turns` : ''}
            </p>
          )}
        </div>
      )}
    </li>
  )
}

export function ResearchView({ ticket, seq, step, items, loading }: { ticket: string; seq: number; step: StepRecord; items: ResearchItem[] | null | undefined; loading: boolean }) {
  const agents = researchAgents(step, items)
  const [open, setOpen] = useState<Set<number>>(() => new Set(agents.length <= 3 ? agents.map((a) => a.index) : []))
  const toggle = (i: number) => setOpen((cur) => {
    const next = new Set(cur)
    if (next.has(i)) next.delete(i)
    else next.add(i)
    return next
  })
  const byIndex = new Map((items ?? []).map((it) => [it.index, it]))
  if (agents.length === 0) {
    return loading ? <Skeleton className="h-16 w-full" /> : <p className="text-sm text-muted-foreground" data-testid="research-empty">{step.summary || 'No research questions.'}</p>
  }
  return (
    <div className="space-y-3" data-testid="research-view">
      <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Research agents" data-testid="research-swarm">
        <span className="mr-1 inline-flex items-center gap-1 text-xs text-muted-foreground"><FlaskConicalIcon className="size-3.5" aria-hidden /> {agents.length} agent{agents.length === 1 ? '' : 's'}</span>
        {agents.map((a) => (
          <button
            key={a.index}
            type="button"
            data-testid={`swarm-chip-${a.index}`}
            data-status={a.status}
            aria-label={`Agent ${a.index}: ${STATUS_META[a.status].label}${a.cost_usd > 0 ? `, ${formatCost(a.cost_usd)}` : ''}. Show its question`}
            onClick={() => {
              setOpen((cur) => new Set(cur).add(a.index))
              window.setTimeout(() => document.getElementById(`agent-${step.id}-${a.index}`)?.scrollIntoView?.({ block: 'nearest' }), 0)
            }}
            className="inline-flex h-7 items-center gap-1.5 rounded-full border bg-card px-2 text-xs outline-none hover:bg-muted/60 focus-visible:ring-2 focus-visible:ring-ring/50"
          >
            {a.status === 'succeeded' ? <CheckIcon className="size-3 text-status-ok-text" aria-hidden /> : a.status === 'failed' ? <XIcon className="size-3 text-status-fail-text" aria-hidden /> : <StatusDot status={a.status} />}
            <span className="font-mono tabular-nums">{a.index}</span>
            {a.cost_usd > 0 && <span className="font-mono text-muted-foreground tabular-nums">{formatCost(a.cost_usd)}</span>}
          </button>
        ))}
      </div>
      <ol className="space-y-1.5" aria-label="Research questions">
        {agents.map((a) => (
          <AgentCard key={a.index} ticket={ticket} seq={seq} step={step.id} agent={a} item={byIndex.get(a.index)} open={open.has(a.index)} onToggle={() => toggle(a.index)} />
        ))}
      </ol>
    </div>
  )
}

// ---------------------------------------------------------------- user review

export function ReviewStepView({ ticket, seq, step, detail }: { ticket: string; seq: number; step: StepRecord; detail: StepDetail | undefined }) {
  const review = detail?.review ?? step.review ?? null
  const issue = /^\d+$/.test(ticket) ? Number(ticket) : null
  if (step.status === 'waiting' && issue != null && !review?.answered_at && !review?.closed) {
    return (
      <div className="space-y-2" data-testid="review-step-waiting">
        <p className="flex items-center gap-1.5 text-xs font-medium text-brand"><HandIcon className="size-3.5" aria-hidden /> Waiting for your answer</p>
        <div className="rounded-lg border bg-card p-3">
          <ReviewForm number={issue} ticket={ticket} seq={seq} stepId={step.id} layout="inline" />
        </div>
      </div>
    )
  }
  if (!review) return detail ? null : <Skeleton className="h-16 w-full" />
  return (
    <div className="space-y-2" data-testid="review-step-answered">
      {step.status === 'waiting' && <p className="flex items-center gap-1.5 text-xs font-medium text-brand"><StatusDot status="queued" /> Answered. The run is resuming…</p>}
      <ReviewAnswers review={review} output={detail?.output} />
    </div>
  )
}
