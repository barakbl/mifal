import type { ReactNode } from 'react'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { cn } from '@/lib/utils'
import { controlCls, SettingRow, useFieldIds } from './fields'
import { INHERIT, type FormValues } from './forms'
import { OverrideBadge, ResetButton } from './rows'

/** The sentence the server answers a 409 with when both tips are on Compare (`settings.tip_conflict`, #1350). */
export const TIP_CONFLICT = "Only one comparison at a time: the effort tip and the model tip can't both be on Compare, or nobody can tell which one helped. Set one of them to Off or On."

/** The value in force for a tip row: its own, or the global one when it inherits (or has no value yet). */
export const effectiveTip = (value: string | undefined, inherited: string): string => (!value || value === INHERIT ? inherited : value)

/** Off / On / Compare for one tip. Per repo (`inheritLabel`) it adds "Inherit (global: X)". `otherCompare`: the other tip is
 * on Compare in force, so this one can't be: its Compare item (and Inherit, when the global value is Compare) is disabled
 * and the row says why. */
export function TipRow({ field, label, resetLabel, help, testId, selectTestId, values, set, inheritLabel, inheritedValue, otherCompare }: {
  field: 'tip_effort' | 'tip_model' | 'planner_boost'
  label: string
  resetLabel: string
  help: ReactNode
  testId: string
  selectTestId: string
  values: FormValues
  set: (k: string, v: string) => void
  inheritLabel?: string
  /** the global value, what Inherit gives */
  inheritedValue?: string
  otherCompare?: boolean
}) {
  const f = useFieldIds()
  const items = [
    ...(inheritLabel ? [{ value: INHERIT, label: inheritLabel, disabled: !!otherCompare && inheritedValue === 'compare' }] : []),
    { value: 'off', label: 'Off', disabled: false },
    { value: 'on', label: 'On', disabled: false },
    { value: 'compare', label: 'Compare', disabled: !!otherCompare },
  ]
  const value = values[field] ?? (inheritLabel ? INHERIT : 'off')
  const overridden = !!inheritLabel && value !== INHERIT
  const note = otherCompare ? `${f.descId}-conflict` : ''
  return (
    <SettingRow
      label={label}
      htmlFor={f.id}
      descId={f.descId}
      testId={testId}
      badge={!!inheritLabel && <OverrideBadge overridden={overridden} />}
      help={help}
    >
      <div className="flex items-center gap-1.5">
        <div className="min-w-0 flex-1">
          <Select value={value} items={items} onValueChange={(v) => set(field, v as string)}>
            <SelectTrigger id={f.id} data-testid={selectTestId} aria-describedby={[`${f.descId}-help`, note].filter(Boolean).join(' ')} className={cn('w-full', controlCls)}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent alignItemWithTrigger={false}>
              {items.map((m) => <SelectItem key={m.value} value={m.value} disabled={m.disabled} className="min-h-11 md:min-h-0">{m.label}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>
        {overridden && <ResetButton label={resetLabel} onClick={() => set(field, INHERIT)} />}
      </div>
      {otherCompare && <p id={note} data-testid={`${testId}-conflict`} className="mt-1.5 text-xs leading-relaxed text-muted-foreground">{TIP_CONFLICT}</p>}
    </SettingRow>
  )
}
