import { Hint } from '@/components/hint'
import { useId, useState, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { AlertTriangle, ArrowRight, Cable, Copy, CopyPlus, Loader2, Minus, Plus, Trash2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Switch } from '@/components/ui/switch'
import { Textarea } from '@/components/ui/textarea'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { api, qk } from '@/lib/api/client'
import { CHECK_KINDS, EFFORTS, RESEARCH_DEFAULT_MODEL, SMOKE_SUITES, type CheckKind, type Effort, type Outcome, type SmokeSuite } from '@/lib/api/types'
import type { WorkflowEdge, WorkflowNode } from '../model/graph-types'
import { useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { useEditorActions } from '../actions'
import { useEditor, useEditorStoreApi, useView } from '../lib/context'
import { usePersistence } from '../persistence'
import { WorkflowTypeIcon } from '@/lib/workflow-style'
import { useWorkflowType } from '../lib/queries'
import { CHECK_KIND_LABEL, NODE_META, OUTCOME_COLOR } from '../lib/node-meta'
import { OUTCOME_LABEL } from '../model/connection'
import { useAgents, useChecks, useIssues } from '../lib/queries'
import { canConnect, explicitRole, freeOutcomes, outcomesFor, resolveRole } from '../model/connection'
import { countIssues } from '../model/validation'
import { AutonomousField } from './AutonomousField'
import { Combobox, type ComboOption } from './Combobox'
import { MarkdownPreview } from './MarkdownPreview'
import { OPUS_LABEL, SONNET_LABEL } from '@/lib/models'

export function Field({ label, htmlFor, hint, error, children }: {
  label: string
  htmlFor?: string
  hint?: ReactNode
  error?: ReactNode
  children: ReactNode
}) {
  return (
    <div className="grid gap-1.5">
      <label htmlFor={htmlFor} className="text-xs font-medium text-muted-foreground">{label}</label>
      {children}
      {error ? <p role="alert" className="text-xs text-destructive">{error}</p> : hint ? <p className="text-xs text-muted-foreground">{hint}</p> : null}
    </div>
  )
}

const inputCls = 'h-10 md:h-8'

/** Body of the inspector: used by the desktop side panel and the mobile drawer. */
export function InspectorBody() {
  const { readOnly, version } = useView()
  if (!readOnly) return <InspectorContent />
  return (
    <div data-testid="inspector-readonly" className="grid gap-3">
      <p className="rounded-lg border bg-muted/50 px-3 py-2 text-xs text-muted-foreground">
        Read-only: this is v{version}. Restore it to the draft to edit.
      </p>
      {/* a disabled fieldset disables every native control inside; pointer-events covers custom triggers */}
      <fieldset disabled className="m-0 min-w-0 border-0 p-0 [&_button]:pointer-events-none [&_[role=combobox]]:pointer-events-none">
        <InspectorContent />
      </fieldset>
    </div>
  )
}

function InspectorContent() {
  const selection = useEditor((s) => s.selection)
  const graph = useEditor((s) => s.graph)
  const total = selection.nodes.length + selection.edges.length
  if (total === 0) return <GraphInfo />
  if (total > 1) return <MultiSelection />
  if (selection.nodes.length === 1) {
    const node = graph.nodes.find((n) => n.id === selection.nodes[0])
    return node ? <NodeInspector key={node.id} node={node} /> : <GraphInfo />
  }
  const edge = graph.edges.find((e) => e.id === selection.edges[0])
  return edge ? <EdgeInspector key={edge.id} edge={edge} /> : <GraphInfo />
}

function SectionTitle({ children }: { children: ReactNode }) {
  return <h3 className="text-xs font-medium text-muted-foreground">{children}</h3>
}

function Header({ icon, title, subtitle, children }: { icon: ReactNode; title: string; subtitle?: string; children?: ReactNode }) {
  return (
    <header className="flex items-center gap-3">
      {icon}
      <div className="min-w-0 flex-1">
        <h2 className="truncate text-sm font-semibold">{title}</h2>
        {subtitle && <p className="truncate font-mono text-[11px] text-muted-foreground">{subtitle}</p>}
      </div>
      {children}
    </header>
  )
}

/* ---------------- nothing selected ---------------- */

function GraphInfo() {
  const graph = useEditor((s) => s.graph)
  const p = usePersistence()
  const type = useWorkflowType(p.meta.type)
  const { issues } = useIssues()
  const c = countIssues(issues)
  const count = (t: string) => graph.nodes.filter((n) => n.type === t).length
  return (
    <div className="grid grid-cols-1 gap-5">
      <Header
        icon={<WorkflowTypeIcon type={type} tile />}
        title={p.meta.name}
        subtitle="Select a node or connection to edit it"
      >
        <Button
          variant="ghost"
          size="sm"
          data-testid="inspector-edit-details"
          className="h-10 md:h-8"
          onClick={() => p.setDetailsOpen(true)}
        >
          Edit details
        </Button>
      </Header>
      <p data-testid="inspector-description" className="text-sm text-muted-foreground">{p.meta.description}</p>
      <section className="grid grid-cols-1 gap-2">
        <SectionTitle>Overview</SectionTitle>
        <dl className="grid grid-cols-2 gap-2 text-sm">
          {([['Nodes', graph.nodes.length], ['Connections', graph.edges.length], ['Agents', count('agent')], ['Checks', count('check')]] as const).map(([k, v]) => (
            <div key={k} className="rounded-lg border bg-card px-3 py-2">
              <dt className="text-xs text-muted-foreground">{k}</dt>
              <dd className="text-base font-semibold tabular-nums">{v}</dd>
            </div>
          ))}
        </dl>
        <p className="text-xs text-muted-foreground">
          {c.errors + c.warnings === 0 ? 'No problems found.' : `${c.errors} error${c.errors === 1 ? '' : 's'} and ${c.warnings} warning${c.warnings === 1 ? '' : 's'}.`}
        </p>
      </section>
    </div>
  )
}

/* ---------------- multi ---------------- */

function MultiSelection() {
  const sel = useEditor((s) => s.selection)
  const actions = useEditorActions()
  const label = `${sel.nodes.length ? `${sel.nodes.length} node${sel.nodes.length === 1 ? '' : 's'}` : ''}${sel.nodes.length && sel.edges.length ? ' and ' : ''}${sel.edges.length ? `${sel.edges.length} connection${sel.edges.length === 1 ? '' : 's'}` : ''}`
  return (
    <div className="grid grid-cols-1 gap-4">
      <Header icon={<span className="grid size-8 place-items-center rounded-lg bg-muted text-sm font-semibold">{sel.nodes.length + sel.edges.length}</span>} title={`${label} selected`} />
      <div className="grid grid-cols-1 gap-2">
        <Button variant="outline" className="h-10 justify-start md:h-8" onClick={() => actions.duplicate()} disabled={!sel.nodes.length}><CopyPlus /> Duplicate</Button>
        <Button variant="outline" className="h-10 justify-start md:h-8" onClick={() => void actions.copy()} disabled={!sel.nodes.length}><Copy /> Copy</Button>
        <Button variant="destructive" className="h-10 justify-start md:h-8" onClick={() => actions.deleteSelection()}><Trash2 /> Delete</Button>
      </div>
    </div>
  )
}

/* ---------------- node ---------------- */

function NodeInspector({ node }: { node: WorkflowNode }) {
  const store = useEditorStoreApi()
  const actions = useEditorActions()
  const meta = NODE_META[node.type]
  const { index } = useIssues()
  const nameIssue = index.nodes.get(node.id)?.find((i) => i.code === 'empty-name' || i.code === 'duplicate-name')
  const nid = useId()
  const patch = (p: Parameters<ReturnType<typeof store.getState>['updateNode']>[1]) =>
    store.getState().updateNode(node.id, p, { coalesce: true })

  return (
    <div className="grid grid-cols-1 gap-5">
      <Header
        icon={<span className={cn('grid size-8 place-items-center rounded-lg', meta.tile)}><meta.icon className="size-4" /></span>}
        title={`${meta.label} node`}
        subtitle={node.id}
      >
        <Button variant="ghost" size="icon" aria-label="Delete node" className="size-10 text-muted-foreground hover:text-destructive md:size-8" onClick={() => actions.deleteNode(node.id)}>
          <Trash2 />
        </Button>
      </Header>

      <Field label="Name" htmlFor={`${nid}-name`} error={nameIssue?.message}>
        <Input
          id={`${nid}-name`}
          data-testid="inspector-name"
          value={node.name}
          aria-invalid={!!nameIssue}
          onChange={(e) => patch({ name: e.target.value })}
          className={inputCls}
          autoComplete="off"
        />
      </Field>

      {node.type === 'start' && (
        <>
          <Field label="Trigger label" htmlFor={`${nid}-trigger`} hint="Issues carrying this GitHub label enter the workflow.">
            <Input id={`${nid}-trigger`} data-testid="inspector-trigger-label" value={node.trigger_label} onChange={(e) => patch({ trigger_label: e.target.value })} className={cn(inputCls, 'font-mono text-[13px]')} autoComplete="off" spellCheck={false} />
          </Field>
          <FeedbackTargetField node={node} patch={patch} id={`${nid}-feedback`} />
        </>
      )}
      {node.type === 'end' && (
        <Field label="Final label" htmlFor={`${nid}-final`} hint="Applied to the issue when it reaches this node.">
          <Input id={`${nid}-final`} data-testid="inspector-final-label" value={node.final_label ?? ''} placeholder="mifal:done" onChange={(e) => patch({ final_label: e.target.value || null })} className={cn(inputCls, 'font-mono text-[13px]')} autoComplete="off" spellCheck={false} />
        </Field>
      )}
      {node.type === 'agent' && <AgentFields node={node} patch={patch} idPrefix={nid} />}
      {node.type === 'check' && (node.check_kind === 'ci' ? <CiFields node={node} patch={patch} idPrefix={nid} /> : <CheckFields node={node} patch={patch} />)}
      {node.type === 'check' && <AutonomousField node={node} patch={patch} />}
      {node.type === 'join' && <JoinSettings node={node} patch={patch} idPrefix={nid} />}
      {node.type === 'join' && <JoinInputs node={node} />}
      {node.type === 'research' && <ResearchFields node={node} patch={patch} idPrefix={nid} />}
      {node.type === 'review' && <ReviewFields node={node} patch={patch} idPrefix={nid} />}
      {node.type === 'studio' && <StudioFields node={node} patch={patch} idPrefix={nid} />}
      {node.type === 'prod_verify' && <ProdVerifyFields node={node} patch={patch} idPrefix={nid} />}

      {node.type !== 'end' && node.type !== 'prod_verify' && <Connections node={node} />}
    </div>
  )
}

const FEEDBACK_DEFAULT = '__default__'

/** Where a PR "changes requested" review re-enters the graph (StartNode.feedback_target). */
function FeedbackTargetField({ node, patch, id }: { node: Extract<WorkflowNode, { type: 'start' }>; patch: (p: { feedback_target?: string | null }) => void; id: string }) {
  const graph = useEditor((s) => s.graph)
  const { index } = useIssues()
  const candidates = graph.nodes.filter((n) => n.type === 'agent' || n.type === 'check')
  const current = node.feedback_target ?? null
  const invalid = (index.nodes.get(node.id) ?? []).find((i) => i.code === 'feedback-target')
  const items = [
    { value: FEEDBACK_DEFAULT, label: 'Default (second agent)' },
    ...candidates.map((n) => ({ value: n.id, label: n.name || 'Unnamed' })),
    // keep a dangling value visible so the user can see what is wrong
    ...(current && !candidates.some((n) => n.id === current) ? [{ value: current, label: graph.nodes.find((n) => n.id === current)?.name ?? `Missing node (${current})` }] : []),
  ]
  return (
    <Field
      label="PR feedback starts at"
      htmlFor={id}
      error={invalid?.message}
      hint="When someone requests changes on a mifal PR, a new run starts at this node with the review comments."
    >
      <Select
        value={current ?? FEEDBACK_DEFAULT}
        items={items}
        onValueChange={(v) => patch({ feedback_target: v === FEEDBACK_DEFAULT ? null : (v as string) })}
      >
        <SelectTrigger id={id} data-testid="inspector-feedback-target" aria-invalid={!!invalid || undefined} className="h-10 w-full md:h-8">
          <SelectValue />
        </SelectTrigger>
        <SelectContent alignItemWithTrigger={false}>
          {items.map((i) => (
            <SelectItem key={i.value} value={i.value} className="min-h-11 md:min-h-0">{i.label}</SelectItem>
          ))}
        </SelectContent>
      </Select>
    </Field>
  )
}

const RUN_ON_DEFAULT = '__default__'
/** Same prefixes as `_PANEL_FILES` in server/src/mifal/runtime/review_panel.py for the reviewers that follow the panel rule. */
const PANEL_BY_DEFAULT_PREFIXES = ['agent-reviewer', 'agent-security']
const followsPanelRule = (agent: string | null) => !!agent && PANEL_BY_DEFAULT_PREFIXES.some((p) => agent.startsWith(p))
const runOnItems = (agent: string | null) => [
  { value: RUN_ON_DEFAULT, label: followsPanelRule(agent) ? 'Default (panel rule)' : 'Default (every change)' },
  { value: 'every', label: 'Every change' },
  { value: 'panel', label: 'Changes the panel rule selects' },
]

function AgentFields({ node, patch, idPrefix }: { node: Extract<WorkflowNode, { type: 'agent' }>; patch: (p: { agent?: string | null; model?: string | null; effort?: Effort | null; allow_curl?: boolean; paths?: string[] | null; run_on?: 'every' | 'panel' | null; in_autonomous?: 'ticket' | 'gate' | null }) => void; idPrefix: string }) {
  const { readOnly } = useView()
  const repo = useRepoId()
  const agents = useAgents()
  // explorer agents only run in the fixed explore pipeline, never in a workflow
  const options = (agents.data ?? [])
    .filter((a) => a.role !== 'explorer' || a.file === node.agent)
    .map((a) => ({ value: a.file, label: a.name, description: a.description || a.file, chip: a.role ?? undefined }))
  const selected = agents.data?.find((a) => a.file === node.agent)
  const detail = useQuery({
    queryKey: qk.agent(repo, node.agent ?? ''),
    queryFn: () => api.getAgent(repo, node.agent!),
    enabled: !!node.agent,
    staleTime: 30_000,
    retry: false,
  })
  const unknown = !!node.agent && !!agents.data && !selected
  const role = useEditor((st) => (node.agent ? explicitRole(node, st.agents) : null))
  const isReviewer = useEditor((st) => resolveRole(st.graph, node, st.agents) === 'reviewer')
  const runOn = runOnItems(node.agent)
  return (
    <>
      <Field label="Agent" error={unknown ? `${node.agent} was not found in .mifal/agents.` : undefined}>
        <Combobox
          testId="inspector-agent-select"
          value={node.agent}
          options={options}
          loading={agents.isLoading}
          placeholder="Choose an agent…"
          searchPlaceholder="Search agents…"
          emptyText={agents.isError ? 'Could not load agents.' : 'No agents found in .mifal/agents.'}
          fallbackLabel={node.agent ?? undefined}
          invalid={!node.agent || unknown}
          onChange={(file) => patch({ agent: file })}
        />
      </Field>
      <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,8.5rem)] items-start gap-3">
        <Field label="Model override" htmlFor={`${idPrefix}-model`}>
          <Input id={`${idPrefix}-model`} data-testid="inspector-model" value={node.model ?? ''} placeholder={selected?.model ?? 'default'} onChange={(e) => patch({ model: e.target.value || null })} className={cn(inputCls, 'font-mono text-[13px]')} autoComplete="off" spellCheck={false} />
        </Field>
        <Field label="Effort" htmlFor={`${idPrefix}-effort`}>
          <EffortSelect id={`${idPrefix}-effort`} testId="inspector-effort" value={node.effort ?? null} onChange={(v) => patch({ effort: v })} />
        </Field>
      </div>
      <p className="-mt-3 text-xs text-muted-foreground">
        {selected?.model ? `Empty model uses ${selected.model}.` : 'Empty model uses the agent’s default.'} Default effort comes from the agent file, then the Settings default.
      </p>
      {detail.data?.newer_builtin && (
        <p data-testid="agent-newer-builtin" className="-mt-3 text-xs text-muted-foreground">
          You edited this file. A newer built-in version exists.
        </p>
      )}
      <PathsField value={node.paths ?? null} onChange={(paths) => patch({ paths })} id={`${idPrefix}-paths`} resetKey={node.id} />
      {role === 'planner' && (
        <p data-testid="planner-help" className="rounded-lg border border-node-agent/25 bg-node-agent/6 p-2.5 text-xs leading-relaxed">
          This agent is a Planner. It can finish with <span className="font-mono">done</span>, ask a{' '}
          <span className="font-mono">research</span> swarm questions, or <span className="font-mono">ask</span> a
          person. Connect those outcomes to a Research or User review node.
        </p>
      )}
      {role === 'coder' && (
        <p className="text-xs text-muted-foreground">
          A Coder can also end with <span className="font-mono">no changes</span> when it changed nothing, for example to ask for verification.
        </p>
      )}
      {isReviewer && (
        <div className="flex items-start gap-3 rounded-lg border bg-card p-3">
          <div className="min-w-0 flex-1">
            <label id={`${idPrefix}-curl-label`} htmlFor={`${idPrefix}-curl`} className="text-sm font-medium">Allow read-only web access (curl GET)</label>
            <p className="mt-0.5 text-xs text-muted-foreground">Reviewers can fetch live pages and APIs with GET. Off by default.</p>
          </div>
          <Switch
            id={`${idPrefix}-curl`}
            data-testid="inspector-allow-curl"
            aria-labelledby={`${idPrefix}-curl-label`}
            checked={node.allow_curl ?? false}
            disabled={readOnly}
            onCheckedChange={(v) => patch({ allow_curl: v })}
            className="mt-0.5"
          />
        </div>
      )}
      {isReviewer && (
        <Field label="Run on" htmlFor={`${idPrefix}-run-on`} hint={<>The panel rule skips a reviewer on a small, low-risk change outside the app.<br />A ticket label <code className="font-mono">review:&lt;name&gt;</code> always runs it.</>}>
          <Select
            value={node.run_on ?? RUN_ON_DEFAULT}
            items={runOn}
            onValueChange={(v) => patch({ run_on: v === RUN_ON_DEFAULT ? null : (v as 'every' | 'panel') })}
          >
            <SelectTrigger id={`${idPrefix}-run-on`} data-testid="inspector-run-on" className="h-10 w-full md:h-8" disabled={readOnly}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent alignItemWithTrigger={false}>
              {runOn.map((i) => (
                <SelectItem key={i.value} value={i.value} className="min-h-11 md:min-h-0">{i.label}</SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>
      )}
      {isReviewer && <AutonomousField node={node} patch={patch} />}
      {node.agent && (
        <section className="grid gap-1.5" aria-label="Prompt preview">
          <SectionTitle>Prompt</SectionTitle>
          <div className="max-h-64 overflow-auto rounded-lg border bg-card p-3" data-testid="agent-preview">
            {detail.isLoading ? <PreviewLoading /> : detail.isError ? <p className="text-xs text-muted-foreground">Could not load this agent’s prompt.</p> : <MarkdownPreview source={detail.data!.content} />}
          </div>
        </section>
      )}
    </>
  )
}

/** "Run only when these paths change": comma or line separated globs; empty = always run. Keeps its own text so
 *  typing a separator is not eaten by the parse. */
function PathsField({ value, onChange, id, resetKey }: { value: string[] | null; onChange: (v: string[] | null) => void; id: string; resetKey: string }) {
  const [text, setText] = useState((value ?? []).join(', '))
  const [key, setKey] = useState(resetKey)
  if (key !== resetKey) {
    setKey(resetKey)
    setText((value ?? []).join(', '))
  }
  return (
    <Field label="Run only when these paths change" htmlFor={id} hint="Git-style globs, comma separated, e.g. web/**. Empty = always run. When no changed file matches, the step is skipped and counts as approved.">
      <Input
        id={id}
        data-testid="inspector-paths"
        value={text}
        placeholder="e.g. web/**, docs/**"
        onChange={(e) => {
          setText(e.target.value)
          const list = e.target.value.split(/[,\n]/).map((x) => x.trim()).filter(Boolean)
          onChange(list.length ? list : null)
        }}
        className={cn(inputCls, 'font-mono text-[13px]')}
        autoComplete="off"
        spellCheck={false}
      />
    </Field>
  )
}

function PreviewLoading() {
  return <p className="flex items-center gap-2 text-xs text-muted-foreground"><Loader2 className="size-3.5 animate-spin" /> Loading…</p>
}

/** Minutes input: keeps what the user types and clamps to 1–240 only on blur, so '0' is not rewritten while typing. */
function WaitInput({ id, value, disabled, resetKey, onChange }: { id: string; value: number | null; disabled: boolean; resetKey: string; onChange: (v: number | null) => void }) {
  const [text, setText] = useState(value == null ? '' : String(value))
  const [key, setKey] = useState(resetKey)
  const [focused, setFocused] = useState(false)
  const shown = text === '' ? null : Number(text)
  if (key !== resetKey || (!focused && value !== shown)) {
    setKey(resetKey)
    setText(value == null ? '' : String(value))
  }
  return (
    <Input
      id={id}
      data-testid="inspector-ci-wait"
      onFocus={() => setFocused(true)}
      type="number"
      min={1}
      max={240}
      inputMode="numeric"
      value={text}
      disabled={disabled}
      placeholder="Board rule"
      onChange={(e) => {
        setText(e.target.value)
        const n = Number(e.target.value)
        if (e.target.value === '') onChange(null)
        else if (Number.isFinite(n) && n >= 1 && n <= 240) onChange(Math.round(n))
      }}
      onBlur={() => {
        setFocused(false)
        if (text === '') return
        const n = Math.min(240, Math.max(1, Math.round(Number(text)) || 1))
        setText(String(n))
        onChange(n)
      }}
      className={inputCls}
    />
  )
}

/** Settings of the GitHub CI check (#393): how long to wait, and whether a known flaky failure is re-run once. */
function CiFields({ node, patch, idPrefix }: {
  node: Extract<WorkflowNode, { type: 'check' }>
  patch: (p: { wait_max_min?: number | null; rerun_flaky?: boolean }) => void
  idPrefix: string
}) {
  const { readOnly } = useView()
  return (
    <>
      <p data-testid="ci-note" className="rounded-lg border bg-muted/40 px-3 py-2 text-xs text-muted-foreground">
        Pushes the branch, opens the pull request as a draft when there is none, and waits for the repo’s GitHub checks on that commit. A green run is <strong>pass</strong>; a red run is <strong>fail</strong>, with the failing tests, so connect fail to the Coder.
      </p>
      <Field label="Wait at most (minutes)" htmlFor={`${idPrefix}-ci-wait`} hint="1 to 240. Empty = the board’s “checks max wait” rule.">
        <WaitInput
          id={`${idPrefix}-ci-wait`}
          data-testid="inspector-ci-wait"
          value={node.wait_max_min ?? null}
          disabled={readOnly}
          resetKey={node.id}
          onChange={(v) => patch({ wait_max_min: v })}
        />
      </Field>
      <div className="flex items-start gap-3 rounded-lg border bg-card p-3">
        <div className="min-w-0 flex-1">
          <label id={`${idPrefix}-ci-flaky-label`} htmlFor={`${idPrefix}-ci-flaky`} className="text-sm font-medium">Re-run flaky failures once</label>
          <p className="mt-0.5 text-xs text-muted-foreground">When only known flaky tests failed, or no test failed (setup, timeout, runner), the failed jobs run again once per commit.</p>
        </div>
        <Switch
          id={`${idPrefix}-ci-flaky`}
          data-testid="inspector-ci-rerun-flaky"
          aria-labelledby={`${idPrefix}-ci-flaky-label`}
          checked={node.rerun_flaky ?? true}
          disabled={readOnly}
          onCheckedChange={(v) => patch({ rerun_flaky: v })}
          className="mt-0.5"
        />
      </div>
    </>
  )
}

const KIND_PREFIX = 'kind:'
const KIND_GROUP = "Repo's check (follows the profile)"
const SCRIPT_GROUP = 'Specific script'

function CheckFields({ node, patch }: { node: Extract<WorkflowNode, { type: 'check' }>; patch: (p: { check_id?: number | null; check_kind?: CheckKind | null }) => void }) {
  const repo = useRepoId()
  const checks = useChecks()
  const kind = node.check_kind ?? null
  const kindOptions: ComboOption[] = CHECK_KINDS.map((k) => ({
    value: KIND_PREFIX + k, label: CHECK_KIND_LABEL[k], description: 'Follows the repo profile', group: KIND_GROUP,
  }))
  const scriptOptions: ComboOption[] = (checks.data ?? []).map((c) => ({
    value: String(c.id), label: c.path, description: c.missing ? 'File missing on disk' : `Check #${c.id}`, warn: c.missing, mono: true, group: SCRIPT_GROUP,
  }))
  const options = [...kindOptions, ...scriptOptions]
  const value = kind ? KIND_PREFIX + kind : node.check_id == null ? null : String(node.check_id)
  const selected = kind ? undefined : checks.data?.find((c) => c.id === node.check_id)
  const detail = useQuery({
    queryKey: qk.check(repo, node.check_id ?? -1),
    queryFn: () => api.getCheck(repo, node.check_id!),
    enabled: node.check_id != null && !kind,
    staleTime: 30_000,
    retry: false,
  })
  const missing = !kind && (!!selected?.missing || (detail.isSuccess && detail.data.content == null) || (!!checks.data && node.check_id != null && !selected))
  return (
    <>
      <Field label="Check">
        <Combobox
          testId="inspector-check-select"
          value={value}
          options={options}
          loading={checks.isLoading}
          placeholder="Choose a check…"
          searchPlaceholder="Search checks…"
          emptyText={checks.isError ? 'Could not load checks.' : 'No matches.'}
          fallbackLabel={node.check_id != null ? `#${node.check_id}` : undefined}
          invalid={(node.check_id == null && !kind) || missing}
          onChange={(v) => (v.startsWith(KIND_PREFIX) ? patch({ check_kind: v.slice(KIND_PREFIX.length) as CheckKind, check_id: null }) : patch({ check_id: Number(v), check_kind: null }))}
        />
      </Field>
      {kind && (
        <p data-testid="check-kind-note" className="rounded-lg border bg-muted/40 px-3 py-2 text-xs text-muted-foreground">
          Runs the repo’s {CHECK_KIND_LABEL[kind].toLowerCase()} command from its profile, so it keeps working when the repo changes. If the profile has none, a generic check for the stack is used.
        </p>
      )}
      {missing && node.check_id != null && (
        <p role="alert" data-testid="check-missing-warning" className="flex items-start gap-2 rounded-lg border border-node-check/40 bg-node-check/10 p-2.5 text-xs">
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-node-check" />
          <span>The script for this check is missing on disk. Restore the file or pick another check before saving.</span>
        </p>
      )}
      {node.check_id != null && !kind && !missing && (
        <section className="grid gap-1.5" aria-label="Script preview">
          <SectionTitle>Script</SectionTitle>
          <pre data-testid="check-preview" className="max-h-64 overflow-auto rounded-lg border bg-muted/50 p-3 font-mono text-[11.5px] leading-snug">
            {detail.isLoading ? 'Loading…' : detail.isError ? 'Could not load this script.' : detail.data!.content}
          </pre>
        </section>
      )}
    </>
  )
}

type StudioPatch = { build_model?: string | null; build_effort?: Effort | null; apply_model?: string | null; apply_effort?: Effort | null }

/** Design studio step: model and effort of the first build (Build) and of Apply changes (Changes). */
function StudioFields({ node, patch, idPrefix }: { node: Extract<WorkflowNode, { type: 'studio' }>; patch: (p: StudioPatch) => void; idPrefix: string }) {
  const groups = [
    { key: 'build', label: 'Build (first version of an option)', placeholder: `${OPUS_LABEL} (Designer file, then default)` },
    { key: 'apply', label: 'Changes (Apply changes, later versions)', placeholder: SONNET_LABEL },
  ] as const
  return (
    <>
      {groups.map((g) => (
        <div key={g.key} className="grid gap-2" data-testid={`inspector-studio-${g.key}`}>
          <p className="text-xs font-medium">{g.label}</p>
          <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,8.5rem)] items-start gap-3">
            <Field label="Model" htmlFor={`${idPrefix}-${g.key}-model`}>
              <Input
                id={`${idPrefix}-${g.key}-model`} data-testid={`inspector-studio-${g.key}-model`} value={node[`${g.key}_model`] ?? ''}
                placeholder={g.placeholder} onChange={(e) => patch({ [`${g.key}_model`]: e.target.value || null })}
                className={cn(inputCls, 'font-mono text-[13px]')} autoComplete="off" spellCheck={false}
              />
            </Field>
            <Field label="Effort" htmlFor={`${idPrefix}-${g.key}-effort`}>
              <EffortSelect
                id={`${idPrefix}-${g.key}-effort`} testId={`inspector-studio-${g.key}-effort`} value={node[`${g.key}_effort`] ?? null}
                inheritLabel="Default" onChange={(v) => patch({ [`${g.key}_effort`]: v })}
              />
            </Field>
          </div>
        </div>
      ))}
      <p className="-mt-3 text-xs text-muted-foreground">
        Defaults: Build runs {OPUS_LABEL} at high effort, Changes run {SONNET_LABEL} at the model’s own effort. Build reads this step, then the
        Designer agent file, then the default; Changes read this step, then the default. The Settings default effort does not apply.
        A job reads the active workflow version when it starts.
      </p>
    </>
  )
}

const EFFORT_INHERIT = '__inherit__'

function EffortSelect({ id, testId, value, onChange, inheritLabel = 'Default (inherit)' }: {
  id: string
  testId: string
  value: Effort | null
  onChange: (v: Effort | null) => void
  /** label of the "not set" option (the persona file's effort, then the Settings default) */
  inheritLabel?: string
}) {
  const items = [{ value: EFFORT_INHERIT, label: inheritLabel }, ...EFFORTS.map((e) => ({ value: e, label: e }))]
  return (
    <Select value={value ?? EFFORT_INHERIT} items={items} onValueChange={(v) => onChange(v === EFFORT_INHERIT ? null : (v as Effort))}>
      <SelectTrigger id={id} data-testid={testId} className="h-10 w-full md:h-8">
        <SelectValue />
      </SelectTrigger>
      <SelectContent alignItemWithTrigger={false}>
        {items.map((i) => (
          <SelectItem key={i.value} value={i.value} className="min-h-11 md:min-h-0">{i.label}</SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}

/** − [n] + control clamped to [min, max]. */
function Stepper({ id, testId, label, value, min, max, onChange }: {
  id: string
  testId: string
  label: string
  value: number
  min: number
  max: number
  onChange: (v: number) => void
}) {
  const clamp = (n: number) => Math.min(max, Math.max(min, Math.round(n)))
  return (
    <div className="flex items-center gap-1.5">
      <Button type="button" variant="outline" size="icon" aria-label={`Decrease ${label}`} data-testid={`${testId}-dec`} className="size-10 shrink-0 md:size-8" disabled={value <= min} onClick={() => onChange(clamp(value - 1))}>
        <Minus />
      </Button>
      <Input
        id={id}
        data-testid={testId}
        type="number"
        inputMode="numeric"
        min={min}
        max={max}
        step={1}
        value={value}
        onChange={(e) => {
          const n = Number(e.target.value)
          if (e.target.value !== '' && Number.isFinite(n)) onChange(clamp(n))
        }}
        className={cn(inputCls, 'min-w-0 text-center tabular-nums')}
      />
      <Button type="button" variant="outline" size="icon" aria-label={`Increase ${label}`} data-testid={`${testId}-inc`} className="size-10 shrink-0 md:size-8" disabled={value >= max} onClick={() => onChange(clamp(value + 1))}>
        <Plus />
      </Button>
    </div>
  )
}

const BUILTIN_RESEARCHER = '__builtin__'

function ResearchFields({ node, patch, idPrefix }: {
  node: Extract<WorkflowNode, { type: 'research' }>
  patch: (p: { agent?: string | null; model?: string | null; effort?: Effort | null; max_agents?: number; max_rounds?: number; allow_curl?: boolean }) => void
  idPrefix: string
}) {
  const { readOnly } = useView()
  const agents = useAgents()
  const options = [
    { value: BUILTIN_RESEARCHER, label: 'Built-in researcher', description: 'Use mifal’s default researcher instructions' },
    ...(agents.data ?? [])
      .filter((a) => a.role === 'researcher' || a.file === node.agent)
      .map((a) => ({ value: a.file, label: a.name, description: a.description || a.file, chip: a.role ?? undefined })),
  ]
  const unknown = !!node.agent && !!agents.data && !agents.data.some((a) => a.file === node.agent)
  return (
    <>
      <p data-testid="research-help" className="rounded-lg border border-node-research/30 bg-node-research/8 p-2.5 text-xs leading-relaxed">
        The Planner sends its research questions here. One researcher answers each question in parallel, and the
        findings go to the next node, normally back to the Planner.
      </p>
      <Field label="Researcher agent" error={unknown ? `${node.agent} was not found in .mifal/agents.` : undefined} hint="Optional persona file with role researcher.">
        <Combobox
          testId="inspector-research-agent"
          value={node.agent ?? BUILTIN_RESEARCHER}
          options={options}
          loading={agents.isLoading}
          placeholder="Built-in researcher"
          searchPlaceholder="Search agents…"
          emptyText={agents.isError ? 'Could not load agents.' : 'No researcher agents found.'}
          fallbackLabel={node.agent ?? undefined}
          invalid={unknown}
          onChange={(file) => patch({ agent: file === BUILTIN_RESEARCHER ? null : file })}
        />
      </Field>
      <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,8.5rem)] items-start gap-3">
        <Field label="Model" htmlFor={`${idPrefix}-model`}>
          <Input id={`${idPrefix}-model`} data-testid="inspector-research-model" value={node.model ?? ''} placeholder={RESEARCH_DEFAULT_MODEL} onChange={(e) => patch({ model: e.target.value || null })} className={cn(inputCls, 'font-mono text-[13px]')} autoComplete="off" spellCheck={false} />
        </Field>
        <Field label="Effort" htmlFor={`${idPrefix}-effort`}>
          <EffortSelect id={`${idPrefix}-effort`} testId="inspector-research-effort" value={node.effort ?? null} onChange={(v) => patch({ effort: v })} />
        </Field>
      </div>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Max agents" htmlFor={`${idPrefix}-agents`} hint="1 to 10 parallel researchers.">
          <Stepper id={`${idPrefix}-agents`} testId="inspector-max-agents" label="max agents" value={node.max_agents} min={1} max={10} onChange={(v) => patch({ max_agents: v })} />
        </Field>
        <Field label="Max rounds" htmlFor={`${idPrefix}-rounds`} hint="1 to 5 research rounds per run.">
          <Stepper id={`${idPrefix}-rounds`} testId="inspector-max-rounds" label="max rounds" value={node.max_rounds} min={1} max={5} onChange={(v) => patch({ max_rounds: v })} />
        </Field>
      </div>
      <div className="flex items-start gap-3 rounded-lg border bg-card p-3">
        <div className="min-w-0 flex-1">
          <label id={`${idPrefix}-curl-label`} className="text-sm font-medium">Allow curl (HTTP probes)</label>
          <p className="mt-0.5 text-xs text-muted-foreground">Lets researchers run curl (GET and HEAD). Off by default.</p>
        </div>
        <Switch
          data-testid="inspector-allow-curl"
          aria-labelledby={`${idPrefix}-curl-label`}
          checked={node.allow_curl}
          disabled={readOnly}
          onCheckedChange={(v) => patch({ allow_curl: v })}
          className="mt-0.5"
        />
      </div>
    </>
  )
}

function ReviewFields({ node, patch, idPrefix }: {
  node: Extract<WorkflowNode, { type: 'review' }>
  patch: (p: { instructions?: string | null }) => void
  idPrefix: string
}) {
  return (
    <>
      <p data-testid="review-help" className="rounded-lg border border-node-review/30 bg-node-review/8 p-2.5 text-xs leading-relaxed">
        The run pauses here until someone answers in mifal or replies on the GitHub issue. Reached from a Planner{' '}
        <span className="font-mono">ask</span> it shows the questions; from a Coder{' '}
        <span className="font-mono">no changes</span> it shows the report. Other runs keep going meanwhile.
      </p>
      <Field label="Instructions (optional)" htmlFor={`${idPrefix}-instructions`} hint="Markdown shown to whoever answers.">
        <Textarea
          id={`${idPrefix}-instructions`}
          data-testid="inspector-review-instructions"
          value={node.instructions ?? ''}
          placeholder="e.g. Answer each question briefly, or reply “skip”."
          rows={4}
          onChange={(e) => patch({ instructions: e.target.value || null })}
          autoComplete="off"
        />
      </Field>
      {node.instructions?.trim() && (
        <section className="grid gap-1.5" aria-label="Instructions preview">
          <SectionTitle>Preview</SectionTitle>
          <div className="max-h-48 overflow-auto rounded-lg border bg-card p-3" data-testid="review-instructions-preview">
            <MarkdownPreview source={node.instructions} />
          </div>
        </section>
      )}
    </>
  )
}

const SUITE_LABEL: Record<SmokeSuite, { label: string; hint: string }> = {
  api: { label: 'API checks', hint: 'smoke/api.yaml' },
  flows: { label: 'Browser flows', hint: 'smoke/flows/*.spec.ts' },
  ticket: { label: 'Ticket test', hint: 'smoke/tickets/<number>.spec.ts' },
}

/** Prod verify (the After merge section): what the verify run does after a PR is merged. */
function ProdVerifyFields({ node, patch, idPrefix }: {
  node: Extract<WorkflowNode, { type: 'prod_verify' }>
  patch: (p: { suites?: SmokeSuite[]; wait_s?: number }) => void
  idPrefix: string
}) {
  const { readOnly } = useView()
  const all = node.suites.length === 0
  const toggle = (suite: SmokeSuite, on: boolean) => {
    const current = all ? SMOKE_SUITES : node.suites
    const next = SMOKE_SUITES.filter((s) => (s === suite ? on : current.includes(s)))
    if (next.length === 0) return // at least one suite stays on: an empty list means "all"
    patch({ suites: next.length === SMOKE_SUITES.length ? [] : next })
  }
  return (
    <>
      <p data-testid="prod-verify-help" className="rounded-lg border border-node-prod/30 bg-node-prod/8 p-2.5 text-xs leading-relaxed">
        After the merge stage merges a PR, a verify run deploys the merged commit with <span className="font-mono">.mifal/prod/deploy.sh</span>,
        smoke-tests prod, and only then is the task Done. It needs <span className="font-mono">.mifal/prod/</span> in the repo and the board’s
        Prod verify setting set to Ask or Auto. This node has no connections.
      </p>
      <fieldset className="grid gap-1.5" data-testid="inspector-suites">
        <legend className="mb-1 text-xs font-medium text-muted-foreground">Smoke suites to run</legend>
        {SMOKE_SUITES.map((suite) => {
          const checked = all || node.suites.includes(suite)
          return (
            <label key={suite} className="flex min-h-11 cursor-pointer items-center gap-3 rounded-lg border bg-card px-3 py-2 md:min-h-0">
              <input
                type="checkbox"
                data-testid={`inspector-suite-${suite}`}
                className="size-4 accent-[var(--node-prod)]"
                checked={checked}
                disabled={readOnly}
                onChange={(e) => toggle(suite, e.target.checked)}
              />
              <span className="min-w-0">
                <span className="block text-sm font-medium">{SUITE_LABEL[suite].label}</span>
                <span className="block font-mono text-[11px] text-muted-foreground">{SUITE_LABEL[suite].hint}</span>
              </span>
            </label>
          )
        })}
        <p className="text-xs text-muted-foreground">
          {all ? 'All suites run.' : 'Only the checked suites run. At least one stays on.'}
        </p>
      </fieldset>
      <Field label="Extra wait after the deploy (seconds)" htmlFor={`${idPrefix}-wait`} hint="Time for the new release to warm up before the smoke tests start. 0 to 3600.">
        <Input
          id={`${idPrefix}-wait`}
          data-testid="inspector-wait-s"
          type="number"
          inputMode="numeric"
          min={0}
          max={3600}
          value={node.wait_s}
          disabled={readOnly}
          onChange={(e) => patch({ wait_s: Math.min(3600, Math.max(0, Math.round(Number(e.target.value) || 0))) })}
          className={inputCls}
        />
      </Field>
      <Field label="When the verify fails" htmlFor={`${idPrefix}-policy`} hint="A failed verify moves the task to Failed. Rollback options come in a later release.">
        <Input id={`${idPrefix}-policy`} data-testid="inspector-failure-policy" value="Move the task to Failed" disabled readOnly className={inputCls} />
      </Field>
    </>
  )
}

function JoinSettings({ node, patch, idPrefix }: { node: Extract<WorkflowNode, { type: 'join' }>; patch: (p: { lean_review_rounds?: boolean; check_blocking_findings?: boolean }) => void; idPrefix: string }) {
  const { readOnly } = useView()
  return (
    <div className="grid gap-2">
      <div className="flex items-start gap-3 rounded-lg border bg-card p-3">
        <div className="min-w-0 flex-1">
          <label id={`${idPrefix}-lean-label`} htmlFor={`${idPrefix}-lean`} className="text-sm font-medium">Keep approvals, one fix round</label>
          <p className="mt-0.5 text-xs text-muted-foreground">In a fix round only reviewers that asked for changes run again. After one fix round the run delivers, and open should-fix items are listed on the PR.</p>
        </div>
        <Switch
          id={`${idPrefix}-lean`}
          data-testid="inspector-lean-review-rounds"
          aria-labelledby={`${idPrefix}-lean-label`}
          checked={node.lean_review_rounds ?? true}
          disabled={readOnly}
          onCheckedChange={(v) => patch({ lean_review_rounds: v })}
          className="mt-0.5"
        />
      </div>
      <div className="flex items-start gap-3 rounded-lg border bg-card p-3">
        <div className="min-w-0 flex-1">
          <label id={`${idPrefix}-check-label`} htmlFor={`${idPrefix}-check`} className="text-sm font-medium">Check blocking findings before a fix round</label>
          <p className="mt-0.5 text-xs text-muted-foreground">One short read-only step checks each blocking finding against the code. A finding it cannot confirm is not sent to the Coder. Duplicate findings are always merged.</p>
        </div>
        <Switch
          id={`${idPrefix}-check`}
          data-testid="inspector-check-findings"
          aria-labelledby={`${idPrefix}-check-label`}
          checked={node.check_blocking_findings ?? true}
          disabled={readOnly}
          onCheckedChange={(v) => patch({ check_blocking_findings: v })}
          className="mt-0.5"
        />
      </div>
    </div>
  )
}

function JoinInputs({ node }: { node: WorkflowNode }) {
  const graph = useEditor((s) => s.graph)
  const store = useEditorStoreApi()
  const inputs = graph.edges.filter((e) => e.target === node.id)
  return (
    <section className="grid grid-cols-1 gap-2" aria-label="Waits for">
      <SectionTitle>Waits for</SectionTitle>
      <p className="text-xs text-muted-foreground">
        Continues once every branch below has finished: <span className="font-mono">pass</span> if all approved,{' '}
        <span className="font-mono">fail</span> if any requested changes.
      </p>
      {inputs.length === 0 ? (
        <p className="rounded-lg border border-dashed px-2.5 py-2 text-sm text-muted-foreground">No incoming branches yet.</p>
      ) : (
        <ul className="grid gap-1.5">
          {inputs.map((e) => {
            const src = graph.nodes.find((n) => n.id === e.source)
            return (
              <li key={e.id} className="flex items-center gap-2 rounded-lg border bg-card px-2.5 py-1.5 text-sm">
                {src && (() => { const I = NODE_META[src.type].icon; return <I className={cn('size-3.5 shrink-0', NODE_META[src.type].text)} aria-hidden /> })()}
                <button type="button" className="min-w-0 flex-1 truncate rounded text-left outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring" onClick={() => store.getState().selectEdge(e.id)}>
                  {src?.name ?? 'Unknown'}
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}

function Connections({ node }: { node: WorkflowNode }) {
  const graph = useEditor((s) => s.graph)
  const actions = useEditorActions()
  const store = useEditorStoreApi()
  const agents = useEditor((s) => s.agents)
  const free = freeOutcomes(graph, node.id, undefined, agents)
  const outcomes = outcomesFor(node, graph, agents)
  return (
    <section className="grid grid-cols-1 gap-2" aria-label="Connections">
      <SectionTitle>Next steps</SectionTitle>
      <ul className="grid gap-1.5">
        {outcomes.flatMap((o) => {
          const edges = graph.edges.filter((x) => x.source === node.id && x.outcome === o)
          const parallel = edges.length > 1
          const row = (e: (typeof edges)[number] | undefined, i: number) => {
            const target = e && graph.nodes.find((n) => n.id === e.target)
            return (
              <li key={`${o}-${e?.id ?? 'none'}`} className="flex items-center gap-2 rounded-lg border bg-card px-2.5 py-1.5 text-sm">
                <span className="size-2 shrink-0 rounded-full" style={{ background: OUTCOME_COLOR[o] }} aria-hidden />
                <span className="font-mono text-xs">{OUTCOME_LABEL[o]}</span>
                <ArrowRight className="size-3.5 text-muted-foreground" aria-hidden />
                {target ? (
                  <button type="button" className="min-w-0 flex-1 truncate rounded text-left outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring" onClick={() => e && store.getState().selectEdge(e.id)}>
                    {target.name}
                  </button>
                ) : (
                  <span className="flex-1 text-muted-foreground">Not connected</span>
                )}
                {parallel && i === 0 && (
                  <Hint text={"These branches run at the same time"}><span className="shrink-0 rounded-md bg-muted px-1.5 py-0.5 text-[10.5px] font-medium text-muted-foreground">
                    {edges.length} in parallel
                  </span></Hint>
                )}
              </li>
            )
          }
          return edges.length ? edges.map(row) : [row(undefined, 0)]
        })}
      </ul>
      <Button
        data-testid="connect-to-button"
        variant="outline"
        className="h-10 justify-center md:h-8"
        disabled={free.length === 0}
        onClick={() => actions.openConnect(node.id)}
      >
        <Cable /> Connect to…
      </Button>
    </section>
  )
}

/* ---------------- edge ---------------- */

function EdgeInspector({ edge }: { edge: WorkflowEdge }) {
  const store = useEditorStoreApi()
  const graph = useEditor((s) => s.graph)
  const actions = useEditorActions()
  const id = useId()
  const src = graph.nodes.find((n) => n.id === edge.source)
  const tgt = graph.nodes.find((n) => n.id === edge.target)
  const agents = useEditor((s) => s.agents)
  const options: Outcome[] = src ? outcomesFor(src, graph, agents).filter((o) => o === edge.outcome || canConnect(graph, edge.source, o, edge.target, edge.id, agents).ok) : [edge.outcome]
  const isLoop = !!src && !!tgt && tgt.position.x <= src.position.x
  return (
    <div className="grid grid-cols-1 gap-5">
      <Header
        icon={<span className="grid size-8 place-items-center rounded-lg bg-muted"><ArrowRight className="size-4" /></span>}
        title="Connection"
        subtitle={edge.id}
      >
        <Button variant="ghost" size="icon" aria-label="Delete connection" className="size-10 text-muted-foreground hover:text-destructive md:size-8" onClick={() => actions.deleteSelection()}>
          <Trash2 />
        </Button>
      </Header>
      <p className="flex items-center gap-2 rounded-lg border bg-card px-3 py-2 text-sm">
        <span className="min-w-0 truncate font-medium">{src?.name ?? '?'}</span>
        <ArrowRight className="size-3.5 shrink-0 text-muted-foreground" aria-hidden />
        <span className="min-w-0 truncate font-medium">{tgt?.name ?? '?'}</span>
      </p>

      <Field label="Outcome">
        <div role="radiogroup" aria-label="Outcome" data-testid="inspector-outcome" className="flex flex-wrap gap-1.5">
          {options.map((o) => (
            <button
              key={o}
              type="button"
              role="radio"
              aria-checked={edge.outcome === o}
              data-testid={`inspector-outcome-${o}`}
              disabled={options.length === 1}
              onClick={() => store.getState().updateEdge(edge.id, { outcome: o })}
              className={cn(
                'flex h-10 min-w-24 flex-1 items-center justify-center gap-2 rounded-lg border px-3 font-mono text-xs outline-none transition-colors md:h-8',
                'focus-visible:ring-3 focus-visible:ring-ring/50',
                edge.outcome === o ? 'border-foreground/40 bg-muted font-medium' : 'hover:bg-muted/60',
                options.length === 1 && 'cursor-default',
              )}
            >
              <span className="size-2 rounded-full" style={{ background: OUTCOME_COLOR[o] }} aria-hidden />
              {OUTCOME_LABEL[o]}
            </button>
          ))}
        </div>
      </Field>

      <Field label="GitHub label" htmlFor={`${id}-label`} hint="Applied to the issue when this connection is taken.">
        <Input id={`${id}-label`} data-testid="inspector-edge-label" value={edge.label ?? ''} placeholder="e.g. mifal:fixing" onChange={(e) => store.getState().updateEdge(edge.id, { label: e.target.value || null }, { coalesce: true })} className={cn(inputCls, 'font-mono text-[13px]')} autoComplete="off" spellCheck={false} />
      </Field>
      <Field label="Max retries" htmlFor={`${id}-retries`} hint={isLoop ? 'Stop following this loop after this many passes.' : 'Only meaningful on loops, such as a fail connection back to an earlier node.'}>
        <Input
          id={`${id}-retries`}
          data-testid="inspector-edge-retries"
          type="number"
          inputMode="numeric"
          min={0}
          step={1}
          value={edge.max_retries ?? ''}
          placeholder="No limit"
          onChange={(e) => {
            const v = e.target.value
            const n = v === '' ? null : Math.max(0, Math.floor(Number(v)))
            store.getState().updateEdge(edge.id, { max_retries: n != null && Number.isFinite(n) ? n : null }, { coalesce: true })
          }}
          className={inputCls}
        />
      </Field>
    </div>
  )
}
