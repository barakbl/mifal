import { RestartButton } from '@/components/restart-button'
import { RotateCcwIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Switch } from '@/components/ui/switch'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { cn } from '@/lib/utils'
import { controlCls, describedBy, NumberField, SettingRow, useFieldIds } from './fields'
import { EFFORTS } from '@/lib/api/types'
import { INHERIT, toDisplay, WEEKDAYS, type FormErrors, type FormValues, type NumSpec } from './forms'
import { CUSTOM_MODEL, MODEL_PRESETS } from './model'

export function OverrideBadge({ overridden }: { overridden: boolean }) {
  return (
    <span
      data-testid="override-badge"
      data-overridden={overridden}
      className={cn(
        'inline-flex h-5 items-center rounded-full px-2 text-[11px] font-medium ring-1 ring-inset',
        overridden ? 'bg-brand/10 text-brand ring-brand/25' : 'bg-muted text-muted-foreground ring-border',
      )}
    >
      {overridden ? 'Overridden' : 'Inherited'}
    </span>
  )
}

export function ResetButton({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <Button type="button" variant="ghost" size="sm" data-testid="override-reset" aria-label={`Reset ${label} to inherited`} className="shrink-0 text-muted-foreground max-md:h-11 md:h-9" onClick={onClick}>
      <RotateCcwIcon /> <span className="max-sm:sr-only">Reset</span>
    </Button>
  )
}

/** A numeric setting. With `inherit` it is an override: blank = inherited (shown as the placeholder). */
export function NumRow({ spec, values, set, errors, inherit, extraHelp }: {
  spec: NumSpec
  values: FormValues
  set: (k: string, v: string) => void
  errors: FormErrors
  /** raw inherited value (override mode) */
  inherit?: number
  extraHelp?: React.ReactNode
}) {
  const f = useFieldIds()
  const err = errors[spec.key]
  const value = values[spec.key] ?? ''
  const override = inherit !== undefined
  const overridden = override && value.trim() !== ''
  const inheritedText = override ? `${toDisplay(spec, inherit)} ${spec.unit}` : null
  return (
    <SettingRow
      label={spec.label}
      htmlFor={f.id}
      descId={f.descId}
      error={err}
      testId={`row-${spec.testId}`}
      badge={override && <OverrideBadge overridden={overridden} />}
      help={<>{spec.help}{override && <> Inherited value: <span className="font-medium text-foreground">{inheritedText}</span>.</>}{extraHelp}</>}
    >
      <div className="flex items-center gap-1.5">
        <div className="min-w-0 flex-1">
          <NumberField
            id={f.id}
            testId={`settings-${spec.testId}`}
            inputMode={spec.int ? 'numeric' : 'decimal'}
            value={value}
            onChange={(v) => set(spec.key, v)}
            unit={spec.unit}
            placeholder={override ? toDisplay(spec, inherit) : undefined}
            invalid={!!err}
            describedby={describedBy(f.descId, true, !!err)}
          />
        </div>
        {overridden && <ResetButton label={spec.label.toLowerCase()} onClick={() => set(spec.key, '')} />}
      </div>
    </SettingRow>
  )
}

/** Model select (+ custom id). With `inheritLabel` it is an override and "inherit" is an option. */
export function ModelRow({ values, set, errors, inheritLabel }: {
  values: FormValues
  set: (k: string, v: string) => void
  errors: FormErrors
  inheritLabel?: string
}) {
  const f = useFieldIds()
  const c = useFieldIds()
  const items = [
    ...(inheritLabel ? [{ value: INHERIT, label: inheritLabel }] : []),
    ...MODEL_PRESETS.map((m) => ({ value: m.value as string, label: m.label })),
    { value: CUSTOM_MODEL, label: 'Custom model id…' },
  ]
  const err = errors.custom_model
  const overridden = !!inheritLabel && values.model_choice !== INHERIT
  return (
    <SettingRow
      label="Default model"
      htmlFor={f.id}
      descId={f.descId}
      testId="row-model"
      badge={!!inheritLabel && <OverrideBadge overridden={overridden} />}
      help="Used by agents that don’t set their own model, and by nodes without an override."
    >
      <div className="flex items-center gap-1.5">
        <div className="min-w-0 flex-1">
          <Select value={values.model_choice} items={items} onValueChange={(v) => set('model_choice', v as string)}>
            <SelectTrigger id={f.id} data-testid="settings-model" aria-describedby={describedBy(f.descId, true, false)} className={cn('w-full', controlCls)}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent alignItemWithTrigger={false}>
              {items.map((m) => <SelectItem key={m.value} value={m.value} className="min-h-11 md:min-h-0">{m.label}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>
        {overridden && <ResetButton label="model" onClick={() => set('model_choice', INHERIT)} />}
      </div>
      {values.model_choice === CUSTOM_MODEL && (
        <div className="mt-2">
          <label htmlFor={c.id} className="sr-only">Custom model id</label>
          <Input
            id={c.id}
            data-testid="settings-custom-model"
            value={values.custom_model}
            placeholder="model id"
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            aria-invalid={!!err || undefined}
            aria-describedby={err ? `${c.descId}-err` : undefined}
            onChange={(e) => set('custom_model', e.target.value)}
            className={cn(controlCls, 'font-mono text-[13px]')}
          />
          <p id={`${c.descId}-err`} role={err ? 'alert' : undefined} className={cn('text-xs text-destructive', err && 'mt-1.5')}>{err}</p>
        </div>
      )}
    </SettingRow>
  )
}

/** Default effort select. Global: "Model default" (null). Per repo (`inheritLabel`): "Inherit (global: X)". */
export function EffortRow({ values, set, inheritLabel }: {
  values: FormValues
  set: (k: string, v: string) => void
  inheritLabel?: string
}) {
  const f = useFieldIds()
  const items = [
    { value: INHERIT, label: inheritLabel ?? 'Model default' },
    ...EFFORTS.map((e) => ({ value: e as string, label: e })),
  ]
  const overridden = !!inheritLabel && values.effort_choice !== INHERIT
  return (
    <SettingRow
      label="Default effort"
      htmlFor={f.id}
      descId={f.descId}
      testId="row-effort"
      badge={!!inheritLabel && <OverrideBadge overridden={overridden} />}
      help="Used by agent nodes without their own effort. Research nodes default to high."
    >
      <div className="flex items-center gap-1.5">
        <div className="min-w-0 flex-1">
          <Select value={values.effort_choice ?? INHERIT} items={items} onValueChange={(v) => set('effort_choice', v as string)}>
            <SelectTrigger id={f.id} data-testid="settings-effort" aria-describedby={describedBy(f.descId, true, false)} className={cn('w-full capitalize', controlCls)}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent alignItemWithTrigger={false}>
              {items.map((m) => <SelectItem key={m.value} value={m.value} className="min-h-11 capitalize md:min-h-0">{m.label}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>
        {overridden && <ResetButton label="effort" onClick={() => set('effort_choice', INHERIT)} />}
      </div>
    </SettingRow>
  )
}

export function TextRow({ name, label, help, values, set, errors, placeholder, testId, mono = true }: {
  name: string
  label: string
  help: React.ReactNode
  values: FormValues
  set: (k: string, v: string) => void
  errors: FormErrors
  placeholder?: string
  testId: string
  mono?: boolean
}) {
  const f = useFieldIds()
  const err = errors[name]
  return (
    <SettingRow label={label} htmlFor={f.id} descId={f.descId} error={err} help={help}>
      <Input
        id={f.id}
        data-testid={testId}
        value={values[name] ?? ''}
        placeholder={placeholder}
        autoComplete="off"
        autoCapitalize="none"
        spellCheck={false}
        aria-invalid={!!err || undefined}
        aria-describedby={describedBy(f.descId, true, !!err)}
        onChange={(e) => set(name, e.target.value)}
        className={cn(controlCls, mono && 'font-mono text-[13px]')}
      />
    </SettingRow>
  )
}

const LEARN_HELP = 'After each run an agent reads what happened and writes what it learned into the brain. Nothing becomes a note until you approve it.'

/** "Learn from runs". Global (no `inheritLabel`): an on/off switch. Per repo: Inherit / On / Off. */
export function LearnRow({ values, set, inheritLabel }: {
  values: FormValues
  set: (k: string, v: string) => void
  /** per-repo mode: label of the "inherit" option */
  inheritLabel?: string
}) {
  const f = useFieldIds()
  const value = values.learn_from_runs ?? (inheritLabel ? INHERIT : 'on')
  if (!inheritLabel) {
    return (
      <SettingRow label="Learn from runs" htmlFor={f.id} descId={f.descId} testId="row-learn" help={LEARN_HELP}>
        <div className="flex h-10 items-center gap-2.5 md:h-9">
          <Switch
            id={f.id}
            data-testid="settings-learn"
            aria-label="Learn from runs"
            aria-describedby={describedBy(f.descId, true, false)}
            checked={value !== 'off'}
            onCheckedChange={(on) => set('learn_from_runs', on ? 'on' : 'off')}
          />
          <span className="text-sm text-muted-foreground">{value !== 'off' ? 'On' : 'Off'}</span>
        </div>
      </SettingRow>
    )
  }
  const items = [
    { value: INHERIT, label: inheritLabel },
    { value: 'on', label: 'On' },
    { value: 'off', label: 'Off' },
  ]
  const overridden = value !== INHERIT
  return (
    <SettingRow label="Learn from runs" htmlFor={f.id} descId={f.descId} testId="row-learn" badge={<OverrideBadge overridden={overridden} />} help={LEARN_HELP}>
      <div className="flex items-center gap-1.5">
        <div className="min-w-0 flex-1">
          <Select value={value} items={items} onValueChange={(v) => set('learn_from_runs', v as string)}>
            <SelectTrigger id={f.id} data-testid="settings-learn" aria-describedby={describedBy(f.descId, true, false)} className={cn('w-full', controlCls)}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent alignItemWithTrigger={false}>
              {items.map((m) => <SelectItem key={m.value} value={m.value} className="min-h-11 md:min-h-0">{m.label}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>
        {overridden && <ResetButton label="learn from runs" onClick={() => set('learn_from_runs', INHERIT)} />}
      </div>
    </SettingRow>
  )
}

const MERGE_HELP =
  'Adds a Merge button to each board: it checks the PRs of finished tasks for conflicts and merges them on GitHub, by each board’s risk rules. Also /merge and /reviewed in chat. Off hides it everywhere.'

/** Global on/off switch of the board merge manager. */
export function MergeManagerRow({ values, set }: { values: FormValues; set: (k: string, v: string) => void }) {
  const f = useFieldIds()
  const on = values.merge_manager === 'on'
  return (
    <SettingRow label="Merge manager" htmlFor={f.id} descId={f.descId} testId="row-merge-manager" help={MERGE_HELP}>
      <div className="flex h-10 items-center gap-2.5 md:h-9">
        <Switch
          id={f.id}
          data-testid="settings-merge-manager"
          aria-label="Merge manager"
          aria-describedby={describedBy(f.descId, true, false)}
          checked={on}
          onCheckedChange={(next) => set('merge_manager', next ? 'on' : 'off')}
        />
        <span className="text-sm text-muted-foreground">{on ? 'On' : 'Off'}</span>
      </div>
    </SettingRow>
  )
}

const STACK_UMBRELLAS_HELP = 'Stack an umbrella\'s sub-tickets: each starts on top of the one it depends on, so reviews run ahead of merges. Label an umbrella mifal:no-stack to opt it out.'

/** Per-repo "Stack umbrellas": Inherit (on) / On / Off. */
export function StackUmbrellasRow({ values, set }: { values: FormValues; set: (k: string, v: string) => void }) {
  const f = useFieldIds()
  const value = values.stack_umbrellas ?? INHERIT
  const items = [
    { value: INHERIT, label: 'Default (on)' },
    { value: 'on', label: 'On' },
    { value: 'off', label: 'Off' },
  ]
  const overridden = value !== INHERIT
  return (
    <SettingRow label="Stack umbrellas" htmlFor={f.id} descId={f.descId} testId="row-stack-umbrellas" badge={<OverrideBadge overridden={overridden} />} help={STACK_UMBRELLAS_HELP}>
      <div className="flex items-center gap-1.5">
        <div className="min-w-0 flex-1">
          <Select value={value} items={items} onValueChange={(v) => set('stack_umbrellas', v as string)}>
            <SelectTrigger id={f.id} data-testid="settings-stack-umbrellas" aria-describedby={describedBy(f.descId, true, false)} className={cn('w-full', controlCls)}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent alignItemWithTrigger={false}>
              {items.map((m) => <SelectItem key={m.value} value={m.value} className="min-h-11 md:min-h-0">{m.label}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>
        {overridden && <ResetButton label="stack umbrellas" onClick={() => set('stack_umbrellas', INHERIT)} />}
      </div>
    </SettingRow>
  )
}

const REUSE_AGENT_TESTS_HELP = 'The Run tests check skips the test files the Coder already ran cleanly on exactly this code. Only when CI runs the full suite; a failure in the Coder\'s run is never reused.'

/** Per-repo "Reuse the Coder's tests": Default (on) / On / Off. */
export function ReuseAgentTestsRow({ values, set }: { values: FormValues; set: (k: string, v: string) => void }) {
  const f = useFieldIds()
  const value = values.reuse_agent_tests ?? INHERIT
  const items = [
    { value: INHERIT, label: 'Default (on)' },
    { value: 'on', label: 'On' },
    { value: 'off', label: 'Off' },
  ]
  const overridden = value !== INHERIT
  return (
    <SettingRow label="Reuse the Coder's tests" htmlFor={f.id} descId={f.descId} testId="row-reuse-agent-tests" badge={<OverrideBadge overridden={overridden} />} help={REUSE_AGENT_TESTS_HELP}>
      <div className="flex items-center gap-1.5">
        <div className="min-w-0 flex-1">
          <Select value={value} items={items} onValueChange={(v) => set('reuse_agent_tests', v as string)}>
            <SelectTrigger id={f.id} data-testid="settings-reuse-agent-tests" aria-describedby={describedBy(f.descId, true, false)} className={cn('w-full', controlCls)}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent alignItemWithTrigger={false}>
              {items.map((m) => <SelectItem key={m.value} value={m.value} className="min-h-11 md:min-h-0">{m.label}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>
        {overridden && <ResetButton label="reuse the Coder's tests" onClick={() => set('reuse_agent_tests', INHERIT)} />}
      </div>
    </SettingRow>
  )
}

const ANSWER_FIRST_HELP = 'Questions come in a random order with no recommendation. You pick first, then see what mifal and your assistant would pick, and each may try once to convince you. Off: the recommended answer is first and marked.'

/** Per-repo "Answer first": Default (off) / On / Off. */
export function AnswerFirstRow({ values, set }: { values: FormValues; set: (k: string, v: string) => void }) {
  const f = useFieldIds()
  const value = values.answer_first ?? INHERIT
  const items = [
    { value: INHERIT, label: 'Default (off)' },
    { value: 'on', label: 'On' },
    { value: 'off', label: 'Off' },
  ]
  const overridden = value !== INHERIT
  return (
    <SettingRow label="Answer first" htmlFor={f.id} descId={f.descId} testId="row-answer-first" badge={<OverrideBadge overridden={overridden} />} help={ANSWER_FIRST_HELP}>
      <div className="flex items-center gap-1.5">
        <div className="min-w-0 flex-1">
          <Select value={value} items={items} onValueChange={(v) => set('answer_first', v as string)}>
            <SelectTrigger id={f.id} data-testid="settings-answer-first" aria-describedby={describedBy(f.descId, true, false)} className={cn('w-full', controlCls)}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent alignItemWithTrigger={false}>
              {items.map((m) => <SelectItem key={m.value} value={m.value} className="min-h-11 md:min-h-0">{m.label}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>
        {overridden && <ResetButton label="answer first" onClick={() => set('answer_first', INHERIT)} />}
      </div>
    </SettingRow>
  )
}

const CLEANUP_HELP = 'Once a week mifal opens one Backlog ticket from the small pending follow-ups: up to 12 effort-S items of one file or one category, highest impact first. It is not started. No new ticket while the last one is open.'

/** Per-repo "Weekly cleanup ticket": Default (on) / On / Off, and the weekday it is opened on. */
export function FollowUpCleanupRow({ values, set }: { values: FormValues; set: (k: string, v: string) => void }) {
  const f = useFieldIds()
  const value = values.follow_up_cleanup ?? INHERIT
  const day = values.follow_up_cleanup_day ?? INHERIT
  const items = [
    { value: INHERIT, label: 'Default (on)' },
    { value: 'on', label: 'On' },
    { value: 'off', label: 'Off' },
  ]
  const days = [{ value: INHERIT, label: 'Default (Monday)' }, ...WEEKDAYS]
  const overridden = value !== INHERIT || day !== INHERIT
  const off = value === 'off'
  return (
    <SettingRow label="Weekly cleanup ticket" htmlFor={f.id} descId={f.descId} testId="row-follow-up-cleanup" badge={<OverrideBadge overridden={overridden} />} help={CLEANUP_HELP}>
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
        <Select value={value} items={items} onValueChange={(v) => set('follow_up_cleanup', v as string)}>
          <SelectTrigger id={f.id} data-testid="settings-follow-up-cleanup" aria-describedby={describedBy(f.descId, true, false)} className={cn('w-full sm:w-44', controlCls)}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent alignItemWithTrigger={false}>
            {items.map((m) => <SelectItem key={m.value} value={m.value} className="min-h-11 md:min-h-0">{m.label}</SelectItem>)}
          </SelectContent>
        </Select>
        <Select value={day} items={days} disabled={off} onValueChange={(v) => set('follow_up_cleanup_day', v as string)}>
          <SelectTrigger data-testid="settings-follow-up-cleanup-day" aria-label="Weekday of the weekly cleanup ticket" aria-describedby={describedBy(f.descId, true, false)} title={off ? 'The day is ignored while the cleanup ticket is Off' : undefined} className={cn('w-full sm:w-44', controlCls)}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent alignItemWithTrigger={false}>
            {days.map((m) => <SelectItem key={m.value} value={m.value} className="min-h-11 md:min-h-0">{m.label}</SelectItem>)}
          </SelectContent>
        </Select>
        {overridden && <ResetButton label="weekly cleanup ticket" onClick={() => { set('follow_up_cleanup', INHERIT); set('follow_up_cleanup_day', INHERIT) }} />}
      </div>
      {off && <p data-testid="follow-up-cleanup-day-note" className="mt-1.5 text-xs text-muted-foreground">The day is ignored while the cleanup ticket is Off.</p>}
    </SettingRow>
  )
}

const LOCAL_TESTS_HELP =
  'What a test check runs in the worktree. “Near the change” runs the test files the change touches or imports; GitHub CI runs the full suite before a merge. Changes to shared test config, lockfiles or CI run everything. Without CI on pull requests, or when the merge does not wait for checks, “Near the change” runs everything.'

/** Per-repo "Local tests": Inherit (everything) / Everything / Near the change. */
export function LocalTestsRow({ values, set }: { values: FormValues; set: (k: string, v: string) => void }) {
  const f = useFieldIds()
  const value = values.local_tests ?? INHERIT
  const items = [
    { value: INHERIT, label: 'Default (everything)' },
    { value: 'everything', label: 'Everything' },
    { value: 'near_change', label: 'Near the change' },
  ]
  const overridden = value !== INHERIT
  return (
    <SettingRow label="Local tests" htmlFor={f.id} descId={f.descId} testId="row-local-tests" badge={<OverrideBadge overridden={overridden} />} help={LOCAL_TESTS_HELP}>
      <div className="flex items-center gap-1.5">
        <div className="min-w-0 flex-1">
          <Select value={value} items={items} onValueChange={(v) => set('local_tests', v as string)}>
            <SelectTrigger id={f.id} data-testid="settings-local-tests" aria-describedby={describedBy(f.descId, true, false)} className={cn('w-full', controlCls)}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent alignItemWithTrigger={false}>
              {items.map((m) => <SelectItem key={m.value} value={m.value} className="min-h-11 md:min-h-0">{m.label}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>
        {overridden && <ResetButton label="local tests" onClick={() => set('local_tests', INHERIT)} />}
      </div>
    </SettingRow>
  )
}

const MERGE_TESTS_HELP =
  'After a rebase. On this Mac: runs up to 20 related test files here, then pushes. In GitHub CI only: skips them; a red run goes back to the Coder.'

const MERGE_TESTS_LABELS = { ci: 'In GitHub CI only', local: 'On this Mac (targeted)' } as const
const MERGE_TESTS_EFFECTIVE = { ci: 'In GitHub CI only', local: 'On this Mac, targeted tests' } as const

/** Per-repo "Tests after a rebase": Default (computed from the repo's CI, with its reason) / On this Mac / In GitHub CI only. */
export function MergeTestsRow({ values, set, defaultValue = 'local', reason = '', testsIn = 'local' }: { values: FormValues; set: (k: string, v: string) => void; defaultValue?: 'local' | 'ci'; reason?: string; testsIn?: 'local' | 'ci' }) {
  const f = useFieldIds()
  const value = values.merge_tests ?? INHERIT
  const items = [
    { value: INHERIT, label: `Default (${defaultValue === 'ci' ? 'in GitHub CI only' : 'on this Mac'})` },
    { value: 'local', label: MERGE_TESTS_LABELS.local },
    { value: 'ci', label: MERGE_TESTS_LABELS.ci },
  ]
  const overridden = value !== INHERIT
  const followsTestsIn = !overridden && testsIn === 'ci' && defaultValue !== 'ci' // "Tests run in: GitHub CI" makes this CI too, unless set here
  const effective = overridden ? (value as 'local' | 'ci') : followsTestsIn ? 'ci' : defaultValue
  return (
    <SettingRow label="Tests after a rebase" htmlFor={f.id} descId={f.descId} testId="row-merge-tests" badge={<OverrideBadge overridden={overridden} />} help={MERGE_TESTS_HELP}>
      <div className="flex items-center gap-1.5">
        <div className="min-w-0 flex-1">
          <Select value={value} items={items} onValueChange={(v) => set('merge_tests', v as string)}>
            <SelectTrigger id={f.id} data-testid="settings-merge-tests" aria-describedby={[describedBy(f.descId, true, false), `${f.descId}-effective`].filter(Boolean).join(' ')} className={cn('w-full', controlCls)}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent alignItemWithTrigger={false}>
              {items.map((m) => <SelectItem key={m.value} value={m.value} className="min-h-11 md:min-h-0">{m.label}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>
        {overridden && <ResetButton label="tests after a rebase" onClick={() => set('merge_tests', INHERIT)} />}
      </div>
      <p id={`${f.descId}-effective`} data-testid="merge-tests-effective" className="mt-1.5 break-words text-xs text-muted-foreground">
        {overridden
          ? `${MERGE_TESTS_EFFECTIVE[effective]} (set for this repo)`
          : followsTestsIn
            ? `${MERGE_TESTS_EFFECTIVE[effective]} (follows Tests run in)`
            : `${MERGE_TESTS_EFFECTIVE[effective]} (default${reason ? `: ${reason}` : ''})`}
      </p>
      <p data-testid="merge-tests-save-note" className="mt-1 text-xs text-muted-foreground">Saved with the page (Save bar). The risk rules below have their own Save button.</p>
    </SettingRow>
  )
}

const TESTS_IN_HELP =
  'Where a ticket\'s tests run. GitHub CI: the run skips the local Tests step (guard tests only) but waits for GitHub CI alongside the reviewers, and only a green, approved PR joins the merge line; a behind PR is rebased and re-checked in its turn. A red CI goes back to the Coder. On this Mac: the Tests step runs here as before.'

const TESTS_IN_LABELS = { ci: 'GitHub CI only', local: 'On this Mac' } as const
const TESTS_IN_EFFECTIVE = { ci: 'GitHub CI only', local: 'On this Mac' } as const

/** Per-repo "Tests run in": Default (computed from the repo's CI, with its reason) / On this Mac / GitHub CI only. */
export function TestsInRow({ values, set, defaultValue = 'local', reason = '' }: { values: FormValues; set: (k: string, v: string) => void; defaultValue?: 'local' | 'ci'; reason?: string }) {
  const f = useFieldIds()
  const value = values.tests_in ?? INHERIT
  const items = [
    { value: INHERIT, label: `Default (${defaultValue === 'ci' ? 'GitHub CI only' : 'on this Mac'})` },
    { value: 'local', label: TESTS_IN_LABELS.local },
    { value: 'ci', label: TESTS_IN_LABELS.ci },
  ]
  const overridden = value !== INHERIT
  const effective = overridden ? (value as 'local' | 'ci') : defaultValue
  const noCi = effective === 'ci' && defaultValue === 'local' && reason.includes('no CI')
  return (
    <SettingRow label="Tests run in" htmlFor={f.id} descId={f.descId} testId="row-tests-in" badge={<OverrideBadge overridden={overridden} />} help={TESTS_IN_HELP}>
      <div className="flex items-center gap-1.5">
        <div className="min-w-0 flex-1">
          <Select value={value} items={items} onValueChange={(v) => set('tests_in', v as string)}>
            <SelectTrigger id={f.id} data-testid="settings-tests-in" aria-describedby={[describedBy(f.descId, true, false), `${f.descId}-effective`, noCi ? `${f.descId}-no-ci` : ''].filter(Boolean).join(' ')} className={cn('w-full', controlCls)}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent alignItemWithTrigger={false}>
              {items.map((m) => <SelectItem key={m.value} value={m.value} className="min-h-11 md:min-h-0">{m.label}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>
        {overridden && <ResetButton label="tests run in" onClick={() => set('tests_in', INHERIT)} />}
      </div>
      <p id={`${f.descId}-effective`} data-testid="tests-in-effective" className="mt-1.5 break-words text-xs text-muted-foreground">
        {overridden
          ? `${TESTS_IN_EFFECTIVE[effective]} (set for this repo)`
          : `${TESTS_IN_EFFECTIVE[effective]} (default${reason ? `: ${reason}` : ''})`}
      </p>
      {noCi && (
        <p id={`${f.descId}-no-ci`} data-testid="tests-in-no-ci-warning" className="mt-1 break-words text-xs text-muted-foreground">
          No CI was detected, so no tests run before merge.
        </p>
      )}
      <p data-testid="tests-in-save-note" className="mt-1 text-xs text-muted-foreground">Saved with the page (Save bar). The risk rules below have their own Save button.</p>
    </SettingRow>
  )
}

const BRAIN_APPROVAL_HELP =
  'Which brain notes wait for you. “Decisions, conventions and architecture” lets test how-to, environment and flaky-test notes in by themselves when their evidence checks out. “Only when the judge is not sure” has a small agent check each note against the code: good ones merge, bad ones are dropped (listed for 7 days, with “Let it in anyway”), and only the unsure ones wait. Decisions that are not your answer, notes that rest on text somebody else wrote or that go around a check, and hubs always wait.'

/** Per-repo "Ask me to approve": Default (everything) / Everything / Decisions, conventions and architecture / Only when the judge is not sure. */
export function BrainApprovalRow({ values, set }: { values: FormValues; set: (k: string, v: string) => void }) {
  const f = useFieldIds()
  const value = values.brain_approval ?? INHERIT
  const items = [
    { value: INHERIT, label: 'Default (everything)' },
    { value: 'everything', label: 'Everything' },
    { value: 'decisions', label: 'Decisions, conventions and architecture' },
    { value: 'auto', label: 'Only when the judge is not sure' },
  ]
  const overridden = value !== INHERIT
  return (
    <SettingRow label="Ask me to approve" htmlFor={f.id} descId={f.descId} testId="row-brain-approval" badge={<OverrideBadge overridden={overridden} />} help={BRAIN_APPROVAL_HELP}>
      <div className="flex items-center gap-1.5">
        <div className="min-w-0 flex-1">
          <Select value={value} items={items} onValueChange={(v) => set('brain_approval', v as string)}>
            <SelectTrigger id={f.id} data-testid="settings-brain-approval" aria-describedby={describedBy(f.descId, true, false)} className={cn('w-full', controlCls)}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent alignItemWithTrigger={false}>
              {items.map((m) => <SelectItem key={m.value} value={m.value} className="min-h-11 md:min-h-0">{m.label}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>
        {overridden && <ResetButton label="approval" onClick={() => set('brain_approval', INHERIT)} />}
      </div>
    </SettingRow>
  )
}

const LABELS_LOCKED_HELP =
  'Every hand edit of a mifal label on GitHub is put back, with a comment saying why. Adding mifal:ready still starts a run.'

/** Per-repo "Only mifal changes labels" switch (default off). */
export function LabelsLockedRow({ values, set }: { values: FormValues; set: (k: string, v: string) => void }) {
  const f = useFieldIds()
  const on = values.labels_locked === 'on'
  const overridden = (values.labels_locked ?? INHERIT) !== INHERIT
  return (
    <SettingRow label="Only mifal changes labels" htmlFor={f.id} descId={f.descId} testId="row-labels-locked" badge={<OverrideBadge overridden={overridden} />} help={LABELS_LOCKED_HELP}>
      <div className="flex h-10 items-center gap-2.5 md:h-9">
        <Switch
          id={f.id}
          data-testid="settings-labels-locked"
          aria-label="Only mifal changes labels"
          aria-describedby={describedBy(f.descId, true, false)}
          checked={on}
          onCheckedChange={(next) => set('labels_locked', next ? 'on' : 'off')}
        />
        <span className="text-sm text-muted-foreground">{on ? 'On' : 'Off'}</span>
        {overridden && <ResetButton label="only mifal changes labels" onClick={() => set('labels_locked', INHERIT)} />}
      </div>
    </SettingRow>
  )
}

const WEB_ACCESS_HELP =
  'Hosts the Planner and Coder may read without asking, GET only: no login, cookies or POST, 5 MB per response, downloads only into the step folder. Use exact hosts or *.example.org. With “Ask me for new hosts” on, any other host becomes a request you answer (Allow for this run, Always allow, or Deny); off, a fetch for another host stops the run. The list grows with every “Always allow”.'

/** Per-repo web access allowlist (#709, `web_access:` in config.yaml). */
export function WebAccessRow({ values, set, errors }: { values: FormValues; set: (k: string, v: string) => void; errors: FormErrors }) {
  const f = useFieldIds()
  const err = errors.web_domains
  return (
    <SettingRow label="Web access" htmlFor={f.id} descId={f.descId} error={err} testId="row-web-access" help={WEB_ACCESS_HELP}>
      <div className="flex flex-col gap-2">
        <Input
          id={f.id}
          data-testid="settings-web-domains"
          value={values.web_domains ?? ''}
          placeholder="example.org, *.example.org"
          autoComplete="off"
          autoCapitalize="none"
          spellCheck={false}
          aria-invalid={!!err || undefined}
          aria-describedby={describedBy(f.descId, true, !!err)}
          onChange={(e) => set('web_domains', e.target.value)}
          className={cn(controlCls, 'font-mono text-[13px]')}
        />
        <div className="flex flex-wrap items-center gap-4 text-sm">
          {(['planner', 'coder'] as const).map((role) => (
            <label key={role} className="flex min-h-9 items-center gap-2">
              <Switch
                data-testid={`settings-web-${role}`}
                aria-label={`Web access for the ${role}`}
                checked={values[`web_${role}`] !== 'off'}
                onCheckedChange={(next) => set(`web_${role}`, next ? 'on' : 'off')}
              />
              <span className="capitalize">{role}</span>
              <span className="text-sm text-muted-foreground">{values[`web_${role}`] !== 'off' ? 'On' : 'Off'}</span>
            </label>
          ))}
        </div>
      </div>
    </SettingRow>
  )
}

const WEB_ASK_HELP =
  'On: a host that is not on the list is asked for. The agent’s call waits for your answer for the hold time; with no answer the step ends, the run waits for you and resumes after you answer. Built-in: docs sites and registries (pypi.org, npmjs, crates.io, docs.rs, pkg.go.dev, MDN, readthedocs and github.com pages) need no question.'

/** #713: ask for new hosts, how long the call is held, the built-in docs list, and the hosts added through approvals. */
export function WebAskRow({ values, set, errors, added }: {
  values: FormValues; set: (k: string, v: string) => void; errors: FormErrors
  added: Array<{ host: string; at: string; ticket: string }>
}) {
  const f = useFieldIds()
  const err = errors.web_hold
  return (
    <SettingRow label="New hosts" htmlFor={f.id} descId={f.descId} error={err} testId="row-web-ask" help={WEB_ASK_HELP}>
      <div className="flex flex-col gap-3">
        <label className="flex h-10 items-center gap-2 text-sm md:h-9">
          <Switch data-testid="settings-web-ask" aria-label="Ask me for new hosts" checked={values.web_ask !== 'off'} onCheckedChange={(next) => set('web_ask', next ? 'on' : 'off')} />
          Ask me for new hosts
        </label>
        <label className="flex items-center gap-2 text-sm">
          <Input
            id={f.id}
            data-testid="settings-web-hold"
            type="number"
            inputMode="numeric"
            min={1}
            max={120}
            value={values.web_hold ?? '10'}
            disabled={values.web_ask === 'off'}
            aria-invalid={!!err || undefined}
            aria-describedby={describedBy(f.descId, true, !!err)}
            onChange={(e) => set('web_hold', e.target.value)}
            className={cn(controlCls, 'w-24')}
          />
          minutes to wait for an answer
        </label>
        <label className="flex h-10 items-center gap-2 text-sm md:h-9">
          <Switch data-testid="settings-web-builtin" aria-label="Allow docs sites and registries" checked={values.web_builtin !== 'off'} onCheckedChange={(next) => set('web_builtin', next ? 'on' : 'off')} />
          Docs sites and registries need no question
        </label>
        {added.length > 0 && (
          <div data-testid="web-added">
            <p className="mb-1 text-xs font-medium text-muted-foreground">Added through approvals</p>
            <ul className="space-y-0.5 text-sm">
              {added.map((a) => (
                <li key={a.host} className="flex flex-wrap items-baseline gap-x-2" data-testid="web-added-host">
                  <span className="font-mono text-[13px]">{a.host}</span>
                  <span className="text-xs text-muted-foreground">{a.at ? new Date(a.at).toLocaleDateString() : ''}{a.ticket ? ` · from #${a.ticket}` : ''}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </SettingRow>
  )
}

const PAUSE_DEPLOYS_HELP =
  'Kill switch for Prod verify: while on, no verify run deploys to production. Runs wait before the deploy (a deploy that is already running finishes) and every board shows a banner. Turn it off to let them go on.'

/** Global "Pause all deploys" kill switch of Prod verify (docs/prod.md). */
export function PauseDeploysRow({ values, set }: { values: FormValues; set: (k: string, v: string) => void }) {
  const f = useFieldIds()
  const on = values.pause_deploys === 'on'
  return (
    <SettingRow label="Pause all deploys" htmlFor={f.id} descId={f.descId} testId="row-pause-deploys" help={PAUSE_DEPLOYS_HELP}>
      <div className="flex h-10 items-center gap-2.5 md:h-9">
        <Switch
          id={f.id}
          data-testid="settings-pause-deploys"
          aria-label="Pause all deploys"
          aria-describedby={describedBy(f.descId, true, false)}
          checked={on}
          onCheckedChange={(next) => set('pause_deploys', next ? 'on' : 'off')}
        />
        <span className={cn('text-sm', on ? 'font-medium text-status-warn-text' : 'text-muted-foreground')}>{on ? 'Paused' : 'Deploys allowed'}</span>
      </div>
    </SettingRow>
  )
}

const SELF_UPDATE_ITEMS = [
  { value: 'off', label: 'Off' },
  { value: 'notify', label: 'Notify' },
  { value: 'auto', label: 'Automatic' },
]
const SELF_UPDATE_HELP =
  'When a PR is merged into mifal’s own main, Notify shows a banner with an Update & restart button; Automatic updates by itself once no run is running. Never touches local changes. Off with --reload. “Update & restart now” fetches main and restarts at once.'

/** Global "Self-update" mode: off | notify | auto. */
export function SelfUpdateRow({ values, set }: { values: FormValues; set: (k: string, v: string) => void }) {
  const f = useFieldIds()
  const value = values.self_update ?? 'notify'
  return (
    <SettingRow label="Self-update" htmlFor={f.id} descId={f.descId} testId="row-self-update" help={SELF_UPDATE_HELP}>
      <Select value={value} items={SELF_UPDATE_ITEMS} onValueChange={(v) => set('self_update', v as string)}>
        <SelectTrigger id={f.id} data-testid="settings-self-update" aria-describedby={describedBy(f.descId, true, false)} className={cn('w-full', controlCls)}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent alignItemWithTrigger={false}>
          {SELF_UPDATE_ITEMS.map((m) => <SelectItem key={m.value} value={m.value} className="min-h-11 md:min-h-0">{m.label}</SelectItem>)}
        </SelectContent>
      </Select>
      <div className="mt-3 grid gap-1.5"><RestartButton /><p className="text-xs text-muted-foreground">Uses the saved setting.</p></div>
    </SettingRow>
  )
}

const WALL_HELP =
  'A wall around the programs an agent starts (tests, scripts, build tools): they cannot reach mifal’s own address, mifal’s home folder (the owner key) or the login folders (~/.ssh, ~/.claude, ~/.config/gh, the keychain). Report: nothing is blocked, the tries are counted on the run page, but the programs still start inside the wall, so a tool that needs its own sandbox (a nested sandbox-exec) or more rights (sudo, on Linux) fails there. On: blocked and counted, and a step whose wall cannot start fails. Off: no wall. On Linux the count needs kernel 5.9 or newer; on an older kernel report starts no wall and On shows no number. mifal doctor says whether the wall works and counts here.'

/** Per-repo "Wall around agents' programs": Inherit (report) / Report / On / Off. */
export function WallRow({ values, set }: { values: FormValues; set: (k: string, v: string) => void }) {
  const f = useFieldIds()
  const value = values.agent_wall ?? INHERIT
  const items = [
    { value: INHERIT, label: 'Default (report)' },
    { value: 'report', label: 'Report only' },
    { value: 'on', label: 'On' },
    { value: 'off', label: 'Off' },
  ]
  const overridden = value !== INHERIT
  return (
    <SettingRow label="Wall around agents’ programs" htmlFor={f.id} descId={f.descId} testId="row-agent-wall" badge={<OverrideBadge overridden={overridden} />} help={WALL_HELP}>
      <div className="flex items-center gap-1.5">
        <div className="min-w-0 flex-1">
          <Select value={value} items={items} onValueChange={(v) => set('agent_wall', v as string)}>
            <SelectTrigger id={f.id} data-testid="settings-agent-wall" aria-describedby={describedBy(f.descId, true, false)} className={cn('w-full', controlCls)}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent alignItemWithTrigger={false}>
              {items.map((m) => <SelectItem key={m.value} value={m.value} className="min-h-11 md:min-h-0">{m.label}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>
        {overridden && <ResetButton label="wall" onClick={() => set('agent_wall', INHERIT)} />}
      </div>
    </SettingRow>
  )
}
