import { useEffect, useRef, useState, type ReactNode } from 'react'
import { useBlocker } from 'react-router'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowDownIcon, ArrowUpIcon, LoaderCircleIcon, PlusIcon, Trash2Icon } from 'lucide-react'
import { toast } from 'sonner'
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { RISK_STYLE } from '@/features/review/lib'
import { api, qk } from '@/lib/api/client'
import type { RiskLevel, RiskMode, RiskPathRule, RiskPreview, RiskRules } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { SectionCard } from './layout'

const MAX_RULES = 100
const PREVIEW_SHOWN = 20
const MERGE_DESC = 'Tests after a rebase, and risk scored from each PR’s diff. The effective level is the stricter of the Planner’s level and the diff’s.'
const LEVELS: RiskLevel[] = ['low', 'medium', 'high']
const MODES: { value: RiskMode; label: string; help: string }[] = [
  { value: 'off', label: 'Off', help: 'The diff is not scored.' },
  { value: 'observe', label: 'Observe', help: 'The diff risk is scored and shown. The merge rules keep using the Planner’s level.' },
  { value: 'enforce', label: 'Enforce', help: 'The merge rules use the stricter of the Planner’s level and the diff’s.' },
]

export interface RulesErrors { glob: Record<number, string>; thresholds?: string; count?: string }

/** The same checks the server makes, so a bad rule shows its message before the save. */
export function validateRules(rules: RiskRules): RulesErrors {
  const errors: RulesErrors = { glob: {} }
  rules.paths.forEach((p, i) => {
    const g = p.glob.trim()
    if (!g) errors.glob[i] = 'Enter a glob, like src/**'
    else if (g.startsWith('/')) errors.glob[i] = 'Relative to the repo root: drop the leading /'
    else if (g.includes('\\')) errors.glob[i] = 'Use / in a glob, no backslashes'
    else if (g.length > 200) errors.glob[i] = 'At most 200 characters'
  })
  const { medium_lines: m, high_lines: h } = rules
  if (!Number.isInteger(m) || !Number.isInteger(h) || m < 1 || h < 1) errors.thresholds = 'Enter whole numbers of 1 or more'
  else if (m > h) errors.thresholds = 'The medium threshold must not be above the high threshold'
  if (rules.paths.length > MAX_RULES) errors.count = `At most ${MAX_RULES} rules`
  return errors
}

export const hasErrors = (e: RulesErrors) => Object.keys(e.glob).length > 0 || !!e.thresholds || !!e.count

function LevelBadge({ level, testId }: { level: RiskLevel | null; testId?: string }) {
  if (!level) return <span className="text-xs text-muted-foreground">–</span>
  return (
    <span data-testid={testId} className={cn('inline-flex h-[18px] items-center rounded-full px-1.5 text-[11px] font-medium capitalize ring-1 ring-inset', RISK_STYLE[level].badge)}>
      {level}
    </span>
  )
}

const selectClass = 'h-11 rounded-lg border border-input bg-background px-2.5 text-sm text-foreground outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 sm:h-9'

function RuleRow({ rule, index, last, error, onChange, onMove, onRemove }: {
  rule: RiskPathRule; index: number; last: boolean; error?: string
  onChange: (r: RiskPathRule) => void; onMove: (d: -1 | 1) => void; onRemove: () => void
}) {
  return (
    <li data-testid={`risk-rule-${index}`} className="space-y-1">
      <div className="flex flex-wrap items-center gap-2 sm:flex-nowrap">
        <Input
          data-testid={`risk-glob-${index}`}
          aria-label={`Glob of rule ${index + 1}`}
          aria-invalid={!!error}
          value={rule.glob}
          placeholder="src/**"
          autoComplete="off"
          spellCheck={false}
          className="h-11 min-w-0 flex-1 basis-full font-mono sm:h-9 sm:basis-0"
          onChange={(e) => onChange({ ...rule, glob: e.target.value })}
        />
        <select
          data-testid={`risk-level-${index}`}
          aria-label={`Level of rule ${index + 1}`}
          value={rule.level}
          className={cn(selectClass, 'min-w-0 flex-1 capitalize sm:flex-none')}
          onChange={(e) => onChange({ ...rule, level: e.target.value as RiskLevel })}
        >
          {LEVELS.map((l) => <option key={l} value={l}>{l}</option>)}
        </select>
        <Button type="button" variant="outline" size="icon" aria-label={`Move rule ${index + 1} up`} data-testid={`risk-up-${index}`} className="max-md:size-11" disabled={index === 0} onClick={() => onMove(-1)}>
          <ArrowUpIcon aria-hidden />
        </Button>
        <Button type="button" variant="outline" size="icon" aria-label={`Move rule ${index + 1} down`} data-testid={`risk-down-${index}`} className="max-md:size-11" disabled={last} onClick={() => onMove(1)}>
          <ArrowDownIcon aria-hidden />
        </Button>
        <Button type="button" variant="outline" size="icon" aria-label={`Remove rule ${index + 1}`} data-testid={`risk-remove-${index}`} className="max-md:size-11" onClick={onRemove}>
          <Trash2Icon aria-hidden />
        </Button>
      </div>
      {error && <p role="alert" data-testid={`risk-glob-error-${index}`} className="text-xs text-destructive">{error}</p>}
    </li>
  )
}

function ThresholdInput({ name, label, value, onChange }: { name: string; label: string; value: number; onChange: (n: number) => void }) {
  return (
    <label className="flex flex-col gap-1 text-sm">
      <span className="font-medium">{label}</span>
      <Input
        data-testid={`risk-${name}`}
        type="number"
        inputMode="numeric"
        min={1}
        value={Number.isNaN(value) ? '' : value}
        className="h-11 w-full sm:h-9 sm:w-40"
        onChange={(e) => onChange(e.target.value === '' ? Number.NaN : Number(e.target.value))}
      />
    </label>
  )
}

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value)
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms)
    return () => clearTimeout(t)
  }, [value, ms])
  return v
}

function Preview({ repo, rules, valid }: { repo: string; rules: RiskRules; valid: boolean }) {
  // 'Read from GitHub' asks the server to refresh once; the server caches the result, so later edits don't
  const refreshOnce = useRef(false)
  const [reading, setReading] = useState(false)
  const [showAll, setShowAll] = useState(false)
  const key = JSON.stringify(rules)
  const debounced = useDebounced(key, 350)
  const q = useQuery<RiskPreview>({
    queryKey: [...qk.riskRules(repo), 'preview', debounced],
    queryFn: async () => {
      const refresh = refreshOnce.current
      refreshOnce.current = false
      try {
        return await api.previewRiskRules(repo, JSON.parse(debounced) as RiskRules, refresh)
      } finally {
        setReading(false)
      }
    },
    enabled: valid,
    placeholderData: (prev) => prev,
  })
  const data = q.data
  const items = data ? (showAll ? data.items : data.items.slice(0, PREVIEW_SHOWN)) : []
  return (
    <div data-testid="risk-preview" className="space-y-3 px-4 py-4 sm:px-5">
      <div>
        <p className="text-sm font-medium">What these rules would have done</p>
        <p className="mt-0.5 text-xs text-muted-foreground">The PRs merged in the last 30 days, scored with the rules above (also before you save them).</p>
      </div>
      {!valid && <p className="text-xs text-muted-foreground">Fix the rules above to see the result.</p>}
      {valid && q.isPending && <Skeleton className="h-16 w-full" />}
      {valid && q.isError && <p role="alert" className="text-sm text-destructive">Could not score the merged PRs: {(q.error as Error).message}</p>}
      {valid && data && (
        <>
          <p data-testid="risk-preview-total" aria-live="polite" className="text-sm font-medium">
            {data.would_wait} of {data.total} merge{data.total === 1 ? '' : 's'} would have waited
            {q.isFetching && <LoaderCircleIcon className="ml-2 inline size-3.5 animate-spin text-muted-foreground" role="img" aria-label="Updating" />}
          </p>
          {data.total === 0 && <p className="text-xs text-muted-foreground">No PR was merged in the last 30 days.</p>}
          {data.missing > 0 && (
            <div data-testid="risk-preview-missing" className="flex flex-col gap-2 rounded-lg border bg-muted/40 p-3 sm:flex-row sm:items-center">
              <p className="min-w-0 flex-1 text-xs text-muted-foreground">{data.missing} PR{data.missing === 1 ? ' was' : 's were'} merged before diffs were stored. Read their file lists from GitHub (at most 100, kept afterwards).</p>
              <Button type="button" variant="outline" data-testid="risk-preview-load" className="max-md:h-11" disabled={reading} onClick={() => { refreshOnce.current = true; setReading(true); void q.refetch() }}>
                {reading && <LoaderCircleIcon className="animate-spin" />} Read from GitHub
              </Button>
            </div>
          )}
          {data.items.length > 0 && (
            <ul data-testid="risk-preview-list" className={cn('divide-y rounded-lg border', showAll && 'max-h-96 overflow-y-auto')}>
              {items.map((i) => (
                <li key={`${i.number}-${i.pr}`} data-testid={`risk-preview-item-${i.number}`} className="space-y-1 px-3 py-2.5">
                  <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                    <span className="font-mono text-xs text-muted-foreground">#{i.number}</span>
                    <span className="min-w-0 flex-1 truncate text-sm">{i.title || `PR #${i.pr}`}</span>
                    <span
                      data-testid={`risk-preview-wait-${i.number}`}
                      className={cn('rounded-full px-2 py-px text-[11px] whitespace-nowrap font-medium ring-1 ring-inset', i.would_wait ? 'bg-status-warn/12 text-status-warn-text ring-status-warn/25' : 'bg-status-ok/10 text-status-ok-text ring-status-ok/25')}
                    >
                      {i.would_wait ? 'would wait' : 'merges alone'}
                    </span>
                  </div>
                  <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
                    <span>Planner<span className="sr-only">:</span> <LevelBadge level={i.planner_level} /></span> <span>Diff<span className="sr-only">:</span> <LevelBadge level={i.diff_level} testId={`risk-preview-diff-${i.number}`} /></span>
                    {i.source === 'missing'
                      ? <span>no diff stored</span>
                      : <span className="min-w-0 break-words">
                          {i.reasons[0]?.text ?? 'nothing to flag'}
                          {i.reasons.length > 1 && <span data-testid={`risk-preview-more-${i.number}`} className="ml-1 text-muted-foreground">+{i.reasons.length - 1} more</span>}
                        </span>}
                  </div>
                  {i.source !== 'missing' && i.reasons.length > 1 && (
                    <details className="text-xs text-muted-foreground">
                      <summary className="flex min-h-11 cursor-pointer items-center sm:min-h-0">All {i.reasons.length} reasons</summary>
                      <ul className="list-disc pl-4">{i.reasons.map((r, k) => <li key={k} className="break-words">{r.text}</li>)}</ul>
                    </details>
                  )}
                </li>
              ))}
            </ul>
          )}
          {!showAll && data.items.length > PREVIEW_SHOWN && (
            <Button type="button" variant="outline" data-testid="risk-preview-all" className="max-md:h-11" onClick={() => setShowAll(true)}>
              Show all {data.items.length}
            </Button>
          )}
        </>
      )}
    </div>
  )
}

export function MergeSection({ repo, children }: { repo: string; children?: ReactNode }) {
  const qc = useQueryClient()
  const saved = useQuery({ queryKey: qk.riskRules(repo), queryFn: () => api.getRiskRules(repo) })
  const [draft, setDraft] = useState<RiskRules | null>(null)
  const rules = draft ?? saved.data ?? null
  const save = useMutation({
    mutationFn: (r: RiskRules) => api.putRiskRules(repo, r),
    onSuccess: (r) => {
      qc.setQueryData(qk.riskRules(repo), r)
      setDraft(null)
      toast.success('Merge risk rules saved')
    },
    onError: (e: Error) => toast.error('Could not save the rules', { description: e.message }),
  })

  // reload or closing the tab with unsaved rules: ask first
  const unsaved = draft !== null && JSON.stringify(draft) !== JSON.stringify(saved.data)
  useEffect(() => {
    if (!unsaved) return
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault() }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [unsaved])

  const blocker = useBlocker(({ currentLocation, nextLocation }) => unsaved && currentLocation.pathname !== nextLocation.pathname)

  if (saved.isPending) return <SectionCard id="merge" title="Merge" description={MERGE_DESC}>{children}<div className="p-4"><Skeleton className="h-24 w-full" /></div></SectionCard>
  if (saved.isError || !rules) {
    return <SectionCard id="merge" title="Merge" description={MERGE_DESC}>{children}<p role="alert" className="px-4 py-4 text-sm text-destructive sm:px-5">Could not load the rules: {(saved.error as Error | null)?.message}</p></SectionCard>
  }

  const errors = validateRules(rules)
  const invalid = hasErrors(errors)
  const dirty = unsaved
  const edit = (patch: Partial<RiskRules>) => setDraft({ ...rules, ...patch })
  const setRule = (i: number, r: RiskPathRule) => edit({ paths: rules.paths.map((p, j) => (j === i ? r : p)) })
  const move = (i: number, d: -1 | 1) => {
    const paths = [...rules.paths]
    ;[paths[i], paths[i + d]] = [paths[i + d], paths[i]]
    edit({ paths })
  }

  return (
    <SectionCard id="merge" title="Merge" description={MERGE_DESC}>
      {children}
      <div className="space-y-2 px-4 py-4 sm:px-5">
        <p className="text-sm font-medium" id="risk-mode-label">Mode</p>
        <div role="radiogroup" aria-labelledby="risk-mode-label" className="grid gap-2 sm:grid-cols-3">
          {MODES.map((m) => (
            <label
              key={m.value}
              className={cn('flex min-h-11 cursor-pointer items-start gap-2 rounded-lg border p-3 text-sm has-[:checked]:border-ring has-[:checked]:bg-muted/50 has-[:focus-visible]:ring-3 has-[:focus-visible]:ring-ring/50')}
            >
              <input type="radio" name="risk-mode" data-testid={`risk-mode-${m.value}`} className="mt-0.5" checked={rules.mode === m.value} onChange={() => edit({ mode: m.value })} />
              <span><span className="font-medium">{m.label}</span><span className="block text-xs text-muted-foreground">{m.help}</span></span>
            </label>
          ))}
        </div>
      </div>

      <div className="space-y-3 px-4 py-4 sm:px-5">
        <div>
          <p className="text-sm font-medium">Path rules</p>
          <p className="mt-0.5 text-xs text-muted-foreground">A PR that touches a path gets at least that level. The strictest match decides. <code className="font-mono">**</code> matches any folders.</p>
        </div>
        <ul className="space-y-2">
          {rules.paths.map((p, i) => (
            <RuleRow key={i} rule={p} index={i} last={i === rules.paths.length - 1} error={errors.glob[i]} onChange={(r) => setRule(i, r)} onMove={(d) => move(i, d)} onRemove={() => edit({ paths: rules.paths.filter((_, j) => j !== i) })} />
          ))}
          {rules.paths.length === 0 && <li className="text-xs text-muted-foreground">No path rules.</li>}
        </ul>
        {errors.count && <p role="alert" className="text-xs text-destructive">{errors.count}</p>}
        <Button type="button" variant="outline" data-testid="risk-add" className="max-md:h-11" disabled={rules.paths.length >= MAX_RULES} onClick={() => edit({ paths: [...rules.paths, { glob: '', level: 'medium' }] })}>
          <PlusIcon aria-hidden /> Add a rule
        </Button>
        <p className="text-xs text-muted-foreground">Always on: a CI workflow file is high, a dependency manifest or lockfile medium, a migration high, a deleted test file medium.</p>
      </div>

      <div className="space-y-2 px-4 py-4 sm:px-5">
        <div>
          <p className="text-sm font-medium">Size</p>
          <p className="mt-0.5 text-xs text-muted-foreground">More changed lines than this raises the level. Generated files and lockfiles are not counted.</p>
        </div>
        <div className="flex flex-col gap-3 sm:flex-row">
          <ThresholdInput name="medium-lines" label="Medium above (lines)" value={rules.medium_lines} onChange={(n) => edit({ medium_lines: n })} />
          <ThresholdInput name="high-lines" label="High above (lines)" value={rules.high_lines} onChange={(n) => edit({ high_lines: n })} />
        </div>
        {errors.thresholds && <p role="alert" data-testid="risk-thresholds-error" className="text-xs text-destructive">{errors.thresholds}</p>}
      </div>

      <div className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-center sm:px-5">
        <Button type="button" data-testid="risk-save" className="max-md:h-11" disabled={!dirty || invalid || save.isPending} onClick={() => save.mutate(rules)}>
          {save.isPending && <LoaderCircleIcon className="animate-spin" />} Save rules
        </Button>
        {dirty && <Button type="button" variant="ghost" className="max-md:h-11" data-testid="risk-discard" onClick={() => setDraft(null)}>Discard</Button>}
        {dirty && <span className="text-xs text-muted-foreground">Unsaved. This section saves on its own, apart from the page’s Save bar. The list below already uses these rules.</span>}
      </div>

      <Preview repo={repo} rules={rules} valid={!invalid} />

      <AlertDialog open={blocker.state === 'blocked'} onOpenChange={(o) => !o && blocker.state === 'blocked' && blocker.reset()}>
        <AlertDialogContent data-testid="risk-leave-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Discard unsaved risk rules?</AlertDialogTitle>
            <AlertDialogDescription>The merge risk rules have not been saved. Leaving the page drops them.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid="risk-leave-stay">Keep editing</AlertDialogCancel>
            <AlertDialogAction variant="destructive" data-testid="risk-leave-confirm" onClick={() => blocker.state === 'blocked' && blocker.proceed()}>Discard and leave</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </SectionCard>
  )
}
