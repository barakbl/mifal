import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ChevronRightIcon, TriangleAlertIcon } from 'lucide-react'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Switch } from '@/components/ui/switch'
import { api, qk } from '@/lib/api/client'
import type { ManagerCatalogEntry, ManagerDefaults, ManagerLevel } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { describedBy, NumberField, SettingRow, useFieldIds } from './fields'
import type { FormErrors, FormValues } from './forms'
import { SectionCard } from './layout'
import { MODEL_PRESETS } from './model'
import { EFFORTS, INHERIT, LEVELS, levelKey, MANAGER_NUMS, type ManagerNum, type ManagerScope } from './managerForm'

const CUSTOM = 'custom'
const GROUPS = ['Run', 'CI & merge', 'Board', 'Follow-up', 'Questions'] as const
const LEVEL_LABEL: Record<ManagerLevel, string> = { off: 'Off', suggest: 'Suggest', auto: 'Auto' }

/** A select whose options only exist while it is open; 44 px tall on mobile. */
function PickSelect({ id, testId, value, items, onChange, className, describedby }: {
  id: string; testId: string; value: string; items: { value: string; label: string }[]; onChange: (v: string) => void
  className?: string; describedby?: string
}) {
  return (
    <Select value={value} items={items} onValueChange={(v) => onChange(v as string)}>
      <SelectTrigger id={id} data-testid={testId} aria-describedby={describedby} className={cn('h-11 w-full md:h-9', className)}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent alignItemWithTrigger={false}>
        {items.map((m) => <SelectItem key={m.value} value={m.value} className="min-h-11 md:min-h-0">{m.label}</SelectItem>)}
      </SelectContent>
    </Select>
  )
}

interface Props {
  scope: ManagerScope
  values: FormValues
  set: (k: string, v: string) => void
  errors: FormErrors
  /** repo scope: the global defaults a field inherits */
  inherited?: ManagerDefaults
}

/** "Inherited from global (x)" next to a per-repo field that is empty. */
function InheritedNote({ field, text }: { field: string; text: string }) {
  return <span data-testid={`mgr-inherited-${field}`} className="text-xs text-muted-foreground">Inherited from global ({text})</span>
}

function SwitchRow({ field, label, help, scope, values, set, inherited, testId }: {
  field: 'enabled' | 'paused' | 'digest'; label: string; help: string; testId: string; inherited?: boolean
} & Pick<Props, 'scope' | 'values' | 'set'>) {
  const f = useFieldIds()
  const key = `mgr_${field}`
  const value = values[key] ?? (scope === 'repo' ? INHERIT : 'off')
  return (
    <SettingRow label={label} htmlFor={f.id} descId={f.descId} testId={testId} help={help}>
      {scope === 'global' ? (
        <div className="flex h-10 items-center gap-2.5 md:h-9">
          <Switch
            id={f.id}
            data-testid={`settings-mgr-${field}`}
            aria-label={label}
            aria-describedby={describedBy(f.descId, true, false)}
            checked={value === 'on'}
            onCheckedChange={(on) => set(key, on ? 'on' : 'off')}
          />
          <span className="text-sm text-muted-foreground">{value === 'on' ? 'On' : 'Off'}</span>
        </div>
      ) : (
        <div className="space-y-1.5">
          <PickSelect
            id={f.id}
            testId={`settings-mgr-${field}`}
            describedby={describedBy(f.descId, true, false)}
            value={value}
            items={[{ value: INHERIT, label: `Inherit (${inherited ? 'on' : 'off'})` }, { value: 'on', label: 'On' }, { value: 'off', label: 'Off' }]}
            onChange={(v) => set(key, v)}
          />
          {value === INHERIT && <InheritedNote field={field} text={inherited ? 'on' : 'off'} />}
        </div>
      )}
    </SettingRow>
  )
}

function TextField({ field, label, help, scope, values, set, errors, inherited }: {
  field: 'model' | 'escalation_model' | 'review_model'; label: string; help: string; inherited?: string
} & Omit<Props, 'inherited'>) {
  const f = useFieldIds()
  const key = `mgr_${field}`
  const err = errors[key]
  const value = values[key] ?? ''
  const isPreset = MODEL_PRESETS.some((m) => m.value === value)
  // a typed id that is not a known model, or an empty global value, starts in "Custom model id…"
  const [custom, setCustom] = useState(() => (value === '' ? scope === 'global' : !isPreset))
  const showCustom = custom || (value !== '' && !isPreset)
  const items = [
    ...(scope === 'repo' ? [{ value: INHERIT, label: `Inherit (${inherited ?? '…'})` }] : []),
    ...MODEL_PRESETS.map((m) => ({ value: m.value as string, label: m.label })),
    { value: CUSTOM, label: 'Custom model id…' },
  ]
  const selected = showCustom ? CUSTOM : value === '' ? INHERIT : value
  const pick = (v: string) => {
    if (v === CUSTOM) { setCustom(true); if (isPreset) set(key, ''); return }
    setCustom(false)
    set(key, v === INHERIT ? '' : v)
  }
  return (
    <SettingRow label={label} htmlFor={f.id} descId={f.descId} error={err} testId={`row-mgr-${field}`} help={help}>
      <div className="space-y-1.5">
        <PickSelect id={f.id} testId={`settings-mgr-${field}-select`} describedby={describedBy(f.descId, true, !!err)} value={selected} items={items} onChange={pick} />
        {showCustom && (
          <Input
            data-testid={`settings-mgr-${field}`}
            aria-label={`${label}: custom model id`}
            autoComplete="off"
            spellCheck={false}
            value={value}
            placeholder={scope === 'repo' ? inherited : 'model id'}
            aria-invalid={!!err || undefined}
            aria-describedby={describedBy(f.descId, true, !!err)}
            className="h-11 font-mono md:h-9"
            onChange={(e) => set(key, e.target.value)}
          />
        )}
        {scope === 'repo' && value.trim() === '' && <InheritedNote field={field} text={inherited ?? '…'} />}
      </div>
    </SettingRow>
  )
}

function EffortField({ field, label, help, scope, values, set, inherited }: {
  field: 'effort' | 'escalation_effort' | 'review_effort'; label: string; help: string; inherited?: string
} & Omit<Props, 'inherited' | 'errors'>) {
  const f = useFieldIds()
  const key = `mgr_${field}`
  const value = values[key] ?? ''
  const items = [
    ...(scope === 'repo' ? [{ value: INHERIT, label: `Inherit (${inherited ?? '…'})` }] : []),
    ...EFFORTS.map((e) => ({ value: e as string, label: e[0].toUpperCase() + e.slice(1) })),
  ]
  return (
    <SettingRow label={label} htmlFor={f.id} descId={f.descId} testId={`row-mgr-${field}`} help={help}>
      <PickSelect
        id={f.id}
        testId={`settings-mgr-${field}`}
        describedby={describedBy(f.descId, true, false)}
        value={value === '' ? INHERIT : value}
        items={items}
        onChange={(v) => set(key, v === INHERIT ? '' : v)}
      />
    </SettingRow>
  )
}

function NumField({ spec, scope, values, set, errors, inherited }: { spec: ManagerNum; inherited?: number } & Omit<Props, 'inherited'>) {
  const f = useFieldIds()
  const key = `mgr_${spec.key}`
  const err = errors[key]
  const value = values[key] ?? ''
  return (
    <SettingRow label={spec.label} htmlFor={f.id} descId={f.descId} error={err} testId={`row-mgr-${spec.key}`} help={spec.help}>
      <div className="space-y-1.5">
        <NumberField
          id={f.id}
          testId={`settings-mgr-${spec.key}`}
          inputMode={spec.int ? 'numeric' : 'decimal'}
          value={value}
          onChange={(v) => set(key, v)}
          unit={spec.unit}
          placeholder={scope === 'repo' && inherited != null ? String(inherited) : undefined}
          invalid={!!err}
          describedby={describedBy(f.descId, true, !!err)}
        />
        {scope === 'repo' && value.trim() === '' && <InheritedNote field={spec.key} text={`${inherited ?? '…'} ${spec.unit}`} />}
      </div>
    </SettingRow>
  )
}

function ActionRow({ action, scope, values, set, inheritedLevel }: {
  action: ManagerCatalogEntry; inheritedLevel: ManagerLevel
} & Pick<Props, 'scope' | 'values' | 'set'>) {
  const f = useFieldIds()
  const key = levelKey(action.name)
  const value = values[key] ?? INHERIT
  const effective = (value === INHERIT ? inheritedLevel : value) as ManagerLevel
  const warn = action.risky && effective === 'auto'
  const inheritLabel = scope === 'repo' ? `Inherit (${LEVEL_LABEL[inheritedLevel]})` : `Default (${LEVEL_LABEL[action.default_level]})`
  return (
    <li data-testid={`mgr-action-${action.name}`} className="grid gap-x-8 gap-y-2 px-4 py-3.5 sm:px-5 md:grid-cols-[minmax(0,1fr)_minmax(0,12rem)] md:items-start">
      <div className="min-w-0">
        <label htmlFor={f.id} className="font-mono text-sm font-medium break-all">{action.name}</label>
        <p className="mt-0.5 text-xs leading-relaxed text-muted-foreground">{action.description}</p>
        <p data-testid={`mgr-undo-${action.name}`} className="text-xs leading-relaxed text-muted-foreground/80">{action.undo_note}</p>
        {warn && (
          <p data-testid={`mgr-warning-${action.name}`} role="status" className="mt-1.5 flex items-start gap-1.5 text-xs text-status-warn-text">
            <TriangleAlertIcon className="mt-px size-3.5 shrink-0" aria-hidden />
            Auto: the manager does <span className="font-mono">{action.name}</span> without asking. It is not always easy to take back.
          </p>
        )}
      </div>
      <PickSelect
        id={f.id}
        testId={`mgr-level-${action.name}`}
        value={value}
        items={[{ value: INHERIT, label: inheritLabel }, ...LEVELS.map((l) => ({ value: l, label: LEVEL_LABEL[l] }))]}
        className={warn ? 'border-status-warn-text/60' : undefined}
        onChange={(v) => set(key, v)}
      />
    </li>
  )
}

/** The "Board manager" section of the global and the per-repo settings (docs/manager.md). */
export function ManagerSection({ scope, values, set, errors, inherited }: Props) {
  const catalog = useQuery({ queryKey: qk.managerCatalog, queryFn: api.getManagerCatalog, staleTime: 5 * 60_000 })
  const description = scope === 'repo'
    ? 'Watches this repo’s board for problems and suggests (or does) the fix. Leave a field to inherit the global value.'
    : 'Watches each board for problems and suggests (or does) the fix. Off by default; a repo can override all of this.'
  const common = { scope, values, set, errors }
  const advancedErrors = ['mgr_sweep_interval_s', 'mgr_stuck_factor', 'mgr_max_auto_per_cause'].filter((k) => errors[k]).length
  const [advancedOpen, setAdvancedOpen] = useState(false)
  const levelOf = (a: ManagerCatalogEntry): ManagerLevel => inherited?.levels[a.name] ?? a.default_level
  return (
    <SectionCard id="manager" title="Board manager" description={description}>
      <SwitchRow field="enabled" label="Board manager" testId="row-mgr-enabled" scope={scope} values={values} set={set} inherited={inherited?.enabled}
        help="Detects failed runs, red CI, stuck steps, questions and more, and asks an agent what to do. What it may do by itself is set per action below." />
      <SwitchRow field="paused" label="Pause" testId="row-mgr-paused" scope={scope} values={values} set={set} inherited={inherited?.paused}
        help="While paused the manager only suggests; it applies nothing by itself. The board toolbar has the same switch; resuming there clears this repo’s override." />
      <SwitchRow field="digest" label="Daily digest" testId="row-mgr-digest" scope={scope} values={values} set={set} inherited={inherited?.digest}
        help="Once a day, at the first sweep after 08:00 UTC, one inbox item (and a Telegram message) says what the manager handled alone yesterday, how many problems wait now and what it cost. Off by default." />
      <TextField field="model" label="Model" help="The model that analyses a problem." inherited={inherited?.model} {...common} />
      <TextField field="escalation_model" label="Escalation model" help="Asked when the first answer is unsure, or the owner already said no to the first." inherited={inherited?.escalation_model} {...common} />
      <EffortField field="effort" label="Effort" help="How hard the model thinks. Low rarely opens files; medium reads the code before it names a cause." inherited={inherited?.effort} scope={scope} values={values} set={set} />
      <EffortField field="escalation_effort" label="Escalation effort" help="The same for the escalation model." inherited={inherited?.escalation_effort} scope={scope} values={values} set={set} />
      <TextField field="review_model" label="Review model" help="Decides a problem whose run waits for a person (a “Not done?” park, Planner questions, any User review), after the first model has answered. Its answer is the card; the first answer is kept in the ledger." inherited={inherited?.review_model} {...common} />
      <EffortField field="review_effort" label="Review effort" help="The same for the review model." inherited={inherited?.review_effort} scope={scope} values={values} set={set} />
      <NumField spec={MANAGER_NUMS.daily_cap_usd} inherited={inherited?.daily_cap_usd} {...common} />
      <div data-testid="mgr-actions">
        <div className="px-4 pb-1 pt-4 sm:px-5">
          <h3 className="text-sm font-semibold">Actions</h3>
          <p className="text-xs text-muted-foreground">Off: never offered. Suggest: a button you click. Auto: the manager does it, logs it, and offers Undo where it can.</p>
        </div>
        {catalog.isPending ? (
          <div className="space-y-3 p-4" aria-busy="true" aria-label="Loading actions">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-11" />)}</div>
        ) : catalog.isError ? (
          <p role="alert" className="px-4 py-3 text-sm text-destructive sm:px-5">Couldn’t load the actions: {(catalog.error as Error).message}</p>
        ) : (
          GROUPS.map((group) => {
            const rows = catalog.data.filter((a) => a.group === group)
            if (rows.length === 0) return null
            return (
              <div key={group} data-testid={`mgr-group-${group}`} role="group" aria-label={group}>
                <h4 className="bg-muted/40 px-4 py-1.5 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground sm:px-5">{group}</h4>
                <ul className="divide-y">
                  {rows.map((a) => <ActionRow key={a.name} action={a} inheritedLevel={levelOf(a)} scope={scope} values={values} set={set} />)}
                </ul>
              </div>
            )
          })
        )}
      </div>
      <details data-testid="mgr-advanced" className="group" open={advancedOpen || advancedErrors > 0} onToggle={(e) => setAdvancedOpen(e.currentTarget.open)}>
        <summary className="flex min-h-11 cursor-pointer items-center gap-1.5 px-4 text-sm font-medium outline-none focus-visible:ring-3 focus-visible:ring-ring/50 sm:px-5">
          <ChevronRightIcon className="size-4 shrink-0 text-muted-foreground motion-safe:transition-transform group-open:rotate-90" aria-hidden />
          Advanced
          {advancedErrors > 0 && <span data-testid="mgr-advanced-errors" className="text-xs font-normal text-destructive">· {advancedErrors} {advancedErrors === 1 ? 'error' : 'errors'}</span>}
        </summary>
        <div className="divide-y border-t">
          <NumField spec={MANAGER_NUMS.sweep_interval_s} inherited={inherited?.sweep_interval_s} {...common} />
          <NumField spec={MANAGER_NUMS.stuck_factor} inherited={inherited?.stuck_factor} {...common} />
          <NumField spec={MANAGER_NUMS.max_auto_per_cause} inherited={inherited?.max_auto_per_cause} {...common} />
        </div>
      </details>
    </SectionCard>
  )
}
