import { RestartButton } from '@/components/restart-button'
import { RotateCcwIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Switch } from '@/components/ui/switch'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { cn } from '@/lib/utils'
import { controlCls, describedBy, NumberField, SettingRow, useFieldIds } from './fields'
import { EFFORTS } from '@/lib/api/types'
import { INHERIT, toDisplay, type FormErrors, type FormValues, type NumSpec } from './forms'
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

function ResetButton({ label, onClick }: { label: string; onClick: () => void }) {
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

const SKILL_BUTTONS_HELP =
  'Shows the active skills as buttons in the Run chat, New ticket and Workflow editor chats, with a sticky banner and question cards. Off keeps the plain Grill me button only (toggle mifal-139-skill-buttons).'

/** Global on/off switch of skills in the chats. */
export function SkillButtonsRow({ values, set }: { values: FormValues; set: (k: string, v: string) => void }) {
  const f = useFieldIds()
  const on = values.skill_buttons === 'on'
  return (
    <SettingRow label="Skills in chats" htmlFor={f.id} descId={f.descId} testId="row-skill-buttons" help={SKILL_BUTTONS_HELP}>
      <div className="flex h-10 items-center gap-2.5 md:h-9">
        <Switch
          id={f.id}
          data-testid="settings-skill-buttons"
          aria-label="Skills in chats"
          aria-describedby={describedBy(f.descId, true, false)}
          checked={on}
          onCheckedChange={(next) => set('skill_buttons', next ? 'on' : 'off')}
        />
        <span className="text-sm text-muted-foreground">{on ? 'On' : 'Off'}</span>
      </div>
    </SettingRow>
  )
}

const TELEGRAM_SKILLS_HELP =
  'Adds a Skills button to the Telegram menu and lets people chat with a skill there, one session per person (needs Skills in chats). Off keeps the Telegram menu as it is (toggle mifal-140-telegram-skills).'

/** Global on/off switch of skill sessions in Telegram. */
export function TelegramSkillsRow({ values, set }: { values: FormValues; set: (k: string, v: string) => void }) {
  const f = useFieldIds()
  const on = values.telegram_skills === 'on'
  return (
    <SettingRow label="Skills in Telegram" htmlFor={f.id} descId={f.descId} testId="row-telegram-skills" help={TELEGRAM_SKILLS_HELP}>
      <div className="flex h-10 items-center gap-2.5 md:h-9">
        <Switch
          id={f.id}
          data-testid="settings-telegram-skills"
          aria-label="Skills in Telegram"
          aria-describedby={describedBy(f.descId, true, false)}
          checked={on}
          onCheckedChange={(next) => set('telegram_skills', next ? 'on' : 'off')}
        />
        <span className="text-sm text-muted-foreground">{on ? 'On' : 'Off'}</span>
      </div>
    </SettingRow>
  )
}

const SKILL_UPDATES_HELP =
  'Adds a manual update check with a diff, versions with rollback, usage and cost per skill, a per-turn budget and a skills entry in the dashboard spend. Nothing checks in the background. Off hides all of it (toggle mifal-141-skill-updates).'

/** Global on/off switch of skill update checks, versions, usage and cost. */
export function SkillUpdatesRow({ values, set }: { values: FormValues; set: (k: string, v: string) => void }) {
  const f = useFieldIds()
  const on = values.skill_updates === 'on'
  return (
    <SettingRow label="Skill updates and usage" htmlFor={f.id} descId={f.descId} testId="row-skill-updates" help={SKILL_UPDATES_HELP}>
      <div className="flex h-10 items-center gap-2.5 md:h-9">
        <Switch
          id={f.id}
          data-testid="settings-skill-updates"
          aria-label="Skill updates and usage"
          aria-describedby={describedBy(f.descId, true, false)}
          checked={on}
          onCheckedChange={(next) => set('skill_updates', next ? 'on' : 'off')}
        />
        <span className="text-sm text-muted-foreground">{on ? 'On' : 'Off'}</span>
      </div>
    </SettingRow>
  )
}

const BRAIN_EVIDENCE_HELP =
  'A learning needs evidence the runtime can check and clears a bar (a failure, a repair, an answer, or a second run) before it becomes a note. Lint flags notes whose cited code is gone, and the Knowledge page shows each note\u2019s evidence and a 30-day counter. Off keeps the old behaviour (toggle mifal-153-brain-evidence).'

/** Global on/off switch of the brain's evidence rules. */
export function BrainEvidenceRow({ values, set }: { values: FormValues; set: (k: string, v: string) => void }) {
  const f = useFieldIds()
  const on = values.brain_evidence === 'on'
  return (
    <SettingRow label="Brain: evidence for learnings" htmlFor={f.id} descId={f.descId} testId="row-brain-evidence" help={BRAIN_EVIDENCE_HELP}>
      <div className="flex h-10 items-center gap-2.5 md:h-9">
        <Switch
          id={f.id}
          data-testid="settings-brain-evidence"
          aria-label="Brain: evidence for learnings"
          aria-describedby={describedBy(f.descId, true, false)}
          checked={on}
          onCheckedChange={(next) => set('brain_evidence', next ? 'on' : 'off')}
        />
        <span className="text-sm text-muted-foreground">{on ? 'On' : 'Off'}</span>
      </div>
    </SettingRow>
  )
}

const FOLLOWUPS_GROUPED_HELP =
  'The Follow-ups page groups items by ticket (or one ranked list), with filters and bulk actions. Off keeps the flat list (toggle mifal-156-followups-grouped).'

/** Global on/off switch of the redesigned Follow-ups page. */
export function FollowUpsGroupedRow({ values, set }: { values: FormValues; set: (k: string, v: string) => void }) {
  const f = useFieldIds()
  const on = values.followups_grouped === 'on'
  return (
    <SettingRow label="Follow-ups: grouped page" htmlFor={f.id} descId={f.descId} testId="row-followups-grouped" help={FOLLOWUPS_GROUPED_HELP}>
      <div className="flex h-10 items-center gap-2.5 md:h-9">
        <Switch
          id={f.id}
          data-testid="settings-followups-grouped"
          aria-label="Follow-ups: grouped page"
          aria-describedby={describedBy(f.descId, true, false)}
          checked={on}
          onCheckedChange={(next) => set('followups_grouped', next ? 'on' : 'off')}
        />
        <span className="text-sm text-muted-foreground">{on ? 'On' : 'Off'}</span>
      </div>
    </SettingRow>
  )
}

const FOLLOWUPS_CHAT_HELP =
  'A chat on the Follow-ups page with the built-in "Top 5 worth doing" skill. Needs the skill buttons setting for skills. Off hides the panel (toggle mifal-157-followups-chat).'

/** Global on/off switch of the Follow-ups chat panel. */
export function FollowUpsChatRow({ values, set }: { values: FormValues; set: (k: string, v: string) => void }) {
  const f = useFieldIds()
  const on = values.followups_chat === 'on'
  return (
    <SettingRow label="Follow-ups: chat" htmlFor={f.id} descId={f.descId} testId="row-followups-chat" help={FOLLOWUPS_CHAT_HELP}>
      <div className="flex h-10 items-center gap-2.5 md:h-9">
        <Switch
          id={f.id}
          data-testid="settings-followups-chat"
          aria-label="Follow-ups: chat"
          aria-describedby={describedBy(f.descId, true, false)}
          checked={on}
          onCheckedChange={(next) => set('followups_chat', next ? 'on' : 'off')}
        />
        <span className="text-sm text-muted-foreground">{on ? 'On' : 'Off'}</span>
      </div>
    </SettingRow>
  )
}

const SMOKE_CARD_HELP =
  'The Smoke tests card in Settings → Production: what the repo\'s smoke suite covers, a button that opens a ticket to write it, and Run smoke now. Off hides the card (toggle mifal-181-smoke-card).'

/** Global on/off switch of the Smoke tests card. */
export function SmokeCardRow({ values, set }: { values: FormValues; set: (k: string, v: string) => void }) {
  const f = useFieldIds()
  const on = values.smoke_card === 'on'
  return (
    <SettingRow label="Production: smoke tests card" htmlFor={f.id} descId={f.descId} testId="row-smoke-card" help={SMOKE_CARD_HELP}>
      <div className="flex h-10 items-center gap-2.5 md:h-9">
        <Switch
          id={f.id}
          data-testid="settings-smoke-card"
          aria-label="Production: smoke tests card"
          aria-describedby={describedBy(f.descId, true, false)}
          checked={on}
          onCheckedChange={(next) => set('smoke_card', next ? 'on' : 'off')}
        />
        <span className="text-sm text-muted-foreground">{on ? 'On' : 'Off'}</span>
      </div>
    </SettingRow>
  )
}

const UMBRELLAS_HELP =
  'Umbrella issues (an issue with sub-issues) never run. Ready on one queues its sub-tickets, it shows as Tracking, its checklist ticks as they close and it closes with a summary when all are closed. Off treats umbrellas as plain issues (toggle mifal-167-umbrellas).'

/** Global on/off switch of umbrellas. */
export function UmbrellasRow({ values, set }: { values: FormValues; set: (k: string, v: string) => void }) {
  const f = useFieldIds()
  const on = values.umbrellas === 'on'
  return (
    <SettingRow label="Umbrellas" htmlFor={f.id} descId={f.descId} testId="row-umbrellas" help={UMBRELLAS_HELP}>
      <div className="flex h-10 items-center gap-2.5 md:h-9">
        <Switch
          id={f.id}
          data-testid="settings-umbrellas"
          aria-label="Umbrellas"
          aria-describedby={describedBy(f.descId, true, false)}
          checked={on}
          onCheckedChange={(next) => set('umbrellas', next ? 'on' : 'off')}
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
        <span className={cn('text-sm', on ? 'font-medium text-status-warn' : 'text-muted-foreground')}>{on ? 'Paused' : 'Deploys allowed'}</span>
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
