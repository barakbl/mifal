import { memo, useEffect, useRef, useState } from 'react'
import { useLocation } from 'react-router'
import { RotateCcwIcon } from 'lucide-react'
import { Skeleton } from '@/components/ui/skeleton'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { MarkdownPreview } from '@/features/editor/inspector/MarkdownPreview'
import type { CoderTip, ModelChange, ContextReport, DecisionChange, StepRecord, PlannerBoostRecord, TipEffortRecord, TipModelRecord } from '@/lib/api/types'
import { formatTokenSummary, totalTokens } from '@/lib/format-run'
import { cn } from '@/lib/utils'
import { CheckResultView } from './CheckResultView'
import { CheckStepInfo } from './CheckInfo'
import { ContextTab, ContextWarnings } from './ContextTab'
import { sectionOffset } from './lib/context'
import { CodeBlock, CopyButton, SectionLabel } from './common'
import { DiffView } from './DiffView'
import { NetStepInfo } from './NetStepInfo'
import { useStepContext, useStepDetail, useStepFile } from './hooks'
import { onDiffFocus, pendingDiffFocus } from './lib/diffFocus'
import { availableTabs, defaultTab, reasonTitle, stepIdFromHash, type StepTab } from './lib/model'
import { FindingsCheckView } from './FindingsCheckView'
import { RepairView } from './RepairView'
import { SmokeView } from './SmokeView'
import { isPhoneReviewer, PhoneShotsPanel } from './PhoneShots'
import { ModelChangeLine, CoderTipLine, PlannerBoostLine, PlannerView, ResearchView, ReviewStepView } from './StepSections'
import { TraceView } from './TraceView'
import { VerdictView } from './VerdictView'

const TAB_LABEL: Record<StepTab, string> = {
  output: 'Output', trace: 'Trace', diff: 'Diff', verdict: 'Verdict', result: 'Result', log: 'Log', prompt: 'Prompt', smoke: 'Smoke', context: 'Context',
}

function FileText({ ticket, seq, step, name, children }: { ticket: string; seq: number; step: string; name: string; children: (text: string) => React.ReactNode }) {
  const q = useStepFile(ticket, seq, step, name)
  if (q.isPending) return <Skeleton className="h-24 w-full" aria-label="Loading" />
  if (q.isError) return <p className="text-sm text-muted-foreground">Not available.</p>
  return <>{children(q.data)}</>
}

function LogView({ ticket, seq, step, files }: { ticket: string; seq: number; step: string; files: StepRecord['files'] }) {
  const parts = [
    files.stdout ? { name: 'stdout.log', label: 'stdout' } : null,
    files.stderr ? { name: 'stderr.log', label: 'stderr' } : null,
  ].filter((x): x is { name: string; label: string } => x != null)
  return (
    <div className="space-y-4">
      {parts.map((p) => (
        <section key={p.name} className="space-y-1.5">
          <div className="flex items-center justify-between">
            <SectionLabel>{p.label}</SectionLabel>
          </div>
          <FileText ticket={ticket} seq={seq} step={step} name={p.name}>
            {(t) => (
              <div className="relative">
                <CopyButton text={t} label={`Copy ${p.label}`} className="absolute top-1 right-3 z-[1] bg-muted/80" />
                {t.trim() ? <CodeBlock maxHeight="max-h-96">{t}</CodeBlock> : <p className="rounded-md bg-muted/50 px-3 py-2 text-xs text-muted-foreground italic">Empty</p>}
              </div>
            )}
          </FileText>
        </section>
      ))}
    </div>
  )
}

export interface PromptJump { title: string; share: number }

/** The prompt text; `jump` scrolls to the heading that carries the section's title (else to its share of the text) and marks it (a click on a section of the Context tab). */
function PromptPane({ text, jump }: { text: string; jump: PromptJump | null }) {
  const ref = useRef<HTMLDivElement>(null)
  const [marked, setMarked] = useState(false)
  useEffect(() => {
    const box = ref.current
    if (!jump || !box) return
    const want = jump.title.trim().toLowerCase()
    const heads = Array.from(box.querySelectorAll<HTMLElement>('h1,h2,h3,h4,h5,h6'))
    const hit = heads.find((h) => (h.textContent ?? '').trim().toLowerCase() === want) ?? heads.find((h) => (h.textContent ?? '').toLowerCase().includes(want))
    if (hit) {
      box.scrollTop = hit.offsetTop - box.offsetTop
      hit.classList.add('bg-status-warn/15', 'rounded')
      setMarked(true)
      const t = setTimeout(() => hit.classList.remove('bg-status-warn/15', 'rounded'), 2500)
      return () => { clearTimeout(t); hit.classList.remove('bg-status-warn/15', 'rounded') }
    }
    box.scrollTop = jump.share * box.scrollHeight
    setMarked(false)
  }, [jump, text])
  return (
    <div className="relative space-y-1.5">
      {jump && <p className="text-xs text-muted-foreground" data-testid="prompt-jump-note">Jumped to {jump.title}{marked ? '' : ' (about where it starts)'}</p>}
      <CopyButton text={text} label="Copy prompt" className="absolute top-1.5 right-3 z-[1]" />
      <div ref={ref} tabIndex={0} data-testid="prompt-scroller" className={cn('relative max-h-[28rem] overflow-y-auto rounded-lg border bg-card px-3 py-2.5 outline-none focus-visible:ring-2 focus-visible:ring-ring/50')}>
        <MarkdownPreview source={text} />
      </div>
    </div>
  )
}

export const StepDetailPanel = memo(function StepDetailPanel({ ticket, seq, step, base = null, prUrl = null, decisionChanges, coderTip, coderRan, modelChange, tipEffort, tipModel, plannerBoost }: { ticket: string; seq: number; step: StepRecord; base?: string | null; prUrl?: string | null; decisionChanges?: DecisionChange[]; coderTip?: CoderTip | null; coderRan?: StepRecord | null; modelChange?: ModelChange | null; tipEffort?: TipEffortRecord | null; tipModel?: TipModelRecord | null; plannerBoost?: PlannerBoostRecord | null }) {
  const q = useStepDetail(ticket, seq, step.id)
  const d0 = q.data
  // structured sections replace the raw Output tab (the same text, rendered with more context)
  const isRepair = step.node_type === 'repair'
  const structured = step.node_type === 'findings_check' || step.node_type === 'research' || step.node_type === 'review' || isRepair || !!d0?.planner
  // the repair view shows its own diagnosis and script diff
  const tabs = availableTabs(step).filter((t) => !(structured && t === 'output') && !(isRepair && t === 'diff'))
  const loc = useLocation()
  // `?tr=` (a trace ref link) targets the step named in the `#step-…` hash
  const wantsTrace = (hash = loc.hash, search = loc.search) => new URLSearchParams(search).has('tr') && stepIdFromHash(hash) === step.id && tabs.includes('trace')
  const [tab, setTab] = useState<StepTab | null>(() => (wantsTrace() ? 'trace' : pendingDiffFocus(step.id) && tabs.includes('diff') ? 'diff' : defaultTab(step, tabs)))
  // a "Where to look" file link clicked while this panel is already open
  useEffect(() => onDiffFocus((f) => { if (f.step === step.id) setTab('diff') }), [step.id])
  const running = step.status === 'running'
  const [promptJump, setPromptJump] = useState<PromptJump | null>(null)
  const openSection = (report: ContextReport, sectionId: string) => {
    setPromptJump({ title: report.sections.find((x) => x.id === sectionId)?.title ?? sectionId, share: sectionOffset(report, sectionId) })
    setTab('prompt')
  }
  const ctxQ = useStepContext(ticket, seq, step.id, step.node_type === 'agent' && !!step.files.prompt, step.status)

  // a ref link clicked while this panel is already open
  useEffect(() => {
    if (wantsTrace(loc.hash, loc.search)) setTab('trace')
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loc.key, loc.hash, loc.search])

  // a step that starts without files (just began) gains tabs later: pick a default once
  useEffect(() => {
    setTab((cur) => (cur && tabs.includes(cur) ? cur : defaultTab(step, tabs)))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tabs.join(','), step.status])

  const d = q.data
  const meta: string[] = []
  if (step.model) meta.push(step.model)
  if (step.effort) meta.push(`effort ${step.effort}`)
  if (step.num_turns != null) meta.push(`${step.num_turns} turns`)
  if (totalTokens(step.tokens) > 0) meta.push(formatTokenSummary(step.tokens))
  if (step.check_path) meta.push(step.check_path)

  return (
    <div className="space-y-3" data-testid="step-detail">
      {step.status === 'interrupted' && (
        <p className="flex items-center gap-1.5 rounded-lg border border-status-warn/30 bg-status-warn/8 px-3 py-2 text-xs text-status-warn-text">
          <RotateCcwIcon className="size-3.5" aria-hidden /> Resumed after restart
        </p>
      )}
      {step.error && (
        <div role="alert" className="rounded-lg border border-status-fail/35 bg-status-fail/8 px-3 py-2 text-xs">
          <p className="font-semibold text-status-fail-text">{reasonTitle(step.error.reason)}</p>
          <p className="mt-0.5 break-words">{step.error.message}</p>
        </div>
      )}
      {(meta.length > 0 || step.commit) && (
        <p className="flex flex-wrap items-center gap-x-3 gap-y-0.5 font-mono text-[11px] text-muted-foreground">
          {meta.map((m) => <span key={m}>{m}</span>)}
          {step.commit && <span className="inline-flex items-center gap-1">commit {step.commit.slice(0, 7)}<CopyButton text={step.commit} label="Copy commit sha" size="icon-xs" className="size-4 [&_svg]:size-3" /></span>}
        </p>
      )}
      {modelChange && <ModelChangeLine change={modelChange} />}
      {step.role === 'planner' && plannerBoost && <PlannerBoostLine boost={plannerBoost} step={step} />}
      {step.role === 'coder' && coderTip && <CoderTipLine tip={coderTip} ran={step.model || step.effort ? step : coderRan} applied={tipEffort} appliedModel={tipModel} />}
      {tab !== 'context' && ctxQ.data && ctxQ.data.warnings.length > 0 && <ContextWarnings warnings={ctxQ.data.warnings} />}
      {step.node_type === 'check' && <CheckStepInfo step={step} base={base} prUrl={prUrl} />}
      {step.node_type === 'check' && (step.check_kind === 'net' || step.check_kind === 'net_first') && <NetStepInfo step={step} result={d?.result} />}
      {isRepair && <RepairView ticket={ticket} seq={seq} step={step} diffStats={d?.diff_files ?? null} />}
      {d?.findings_check && <FindingsCheckView report={d.findings_check} />}
      {isPhoneReviewer(step) && <PhoneShotsPanel ticket={ticket} seq={seq} />}
      {step.node_type === 'review' && <ReviewStepView ticket={ticket} seq={seq} step={step} detail={d} />}
      {step.node_type === 'research' && <ResearchView ticket={ticket} seq={seq} step={step} items={d?.research} loading={q.isPending} />}
      {d?.planner && <PlannerView planner={d.planner} decisionChanges={decisionChanges} />}
      {tabs.length === 0 || !tab ? (
        step.error || structured ? null : <p className="py-3 text-sm text-muted-foreground">{running ? 'Waiting for output…' : 'Nothing was recorded for this step.'}</p>
      ) : (
        <Tabs value={tab} onValueChange={(v) => { if (v !== 'prompt') setPromptJump(null); setTab(v as StepTab) }}>
          <div className="-mx-1 overflow-x-auto px-1 pb-1">
            <TabsList variant="line" className="h-8 w-max" aria-label="Step details">
              {tabs.map((t) => (
                <TabsTrigger key={t} value={t} className="flex-none px-2.5 data-active:after:opacity-100" data-testid={`tab-${t}`}>
                  {TAB_LABEL[t]}
                  {t === 'diff' && d?.diff_files && (
                    <span className="font-mono text-[10px]"><span className="text-status-ok-text">+{d.diff_files.reduce((n, f) => n + f.additions, 0)}</span> <span className="text-status-fail-text">−{d.diff_files.reduce((n, f) => n + f.deletions, 0)}</span></span>
                  )}
                </TabsTrigger>
              ))}
            </TabsList>
          </div>
          <TabsContent value="output" className="pt-1">
            {q.isPending ? <Skeleton className="h-24 w-full" /> : d?.output ? (
              <div className="rounded-lg border bg-card px-3 py-2.5"><MarkdownPreview source={d.output} /></div>
            ) : <p className="text-sm text-muted-foreground">{running ? 'The output appears when the step finishes.' : 'No output.'}</p>}
          </TabsContent>
          <TabsContent value="trace" className="pt-1">
            <TraceView ticket={ticket} seq={seq} step={step.id} running={running} start={step.started_at} lineHint={d?.trace_lines ?? 0} />
          </TabsContent>
          <TabsContent value="diff" className="pt-1">
            <DiffView ticket={ticket} seq={seq} step={step.id} stats={d?.diff_files ?? null} />
          </TabsContent>
          <TabsContent value="verdict" className="pt-1">
            {q.isPending ? <Skeleton className="h-24 w-full" /> : d?.verdict ? <VerdictView verdict={d.verdict} ticket={ticket} /> : <p className="text-sm text-muted-foreground">No verdict yet.</p>}
          </TabsContent>
          <TabsContent value="result" className="pt-1">
            {q.isPending ? <Skeleton className="h-24 w-full" /> : d?.result ? <CheckResultView result={d.result} /> : <p className="text-sm text-muted-foreground">No result yet.</p>}
          </TabsContent>
          <TabsContent value="smoke" className="pt-1">
            <SmokeView ticket={ticket} seq={seq} step={step.id} />
          </TabsContent>
          <TabsContent value="log" className="pt-1">
            <LogView ticket={ticket} seq={seq} step={step.id} files={step.files} />
          </TabsContent>
          <TabsContent value="prompt" className="pt-1">
            <FileText ticket={ticket} seq={seq} step={step.id} name="prompt.md">
              {(t) => <PromptPane text={t} jump={promptJump} />}
            </FileText>
          </TabsContent>
          <TabsContent value="context" className="pt-1">
            <ContextTab ticket={ticket} seq={seq} stepId={step.id} running={running} onOpenSection={openSection} />
          </TabsContent>
        </Tabs>
      )}
    </div>
  )
})
