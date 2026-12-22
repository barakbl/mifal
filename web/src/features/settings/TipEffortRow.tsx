import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { cn } from '@/lib/utils'
import { controlCls, describedBy, SettingRow, useFieldIds } from './fields'
import { INHERIT, type FormValues } from './forms'
import { OverrideBadge, ResetButton } from './rows'

const HELP = 'Off: as today. On: the Coder runs at high effort on a ticket the Planner calls hard (tip opus, or effort high, xhigh or max). Compare: half of the hard tickets run at high and the other half stay as they are (the ticket number decides), so the dashboard can show whether high helps. Only the effort changes, never the model, and your own choice for a ticket always wins.'

/** "Use the Planner's effort tip" (#1308): Off / On / Compare. Per repo (`inheritLabel`) it adds "Inherit (global: X)". */
export function TipEffortRow({ values, set, inheritLabel }: {
  values: FormValues
  set: (k: string, v: string) => void
  inheritLabel?: string
}) {
  const f = useFieldIds()
  const items = [
    ...(inheritLabel ? [{ value: INHERIT, label: inheritLabel }] : []),
    { value: 'off', label: 'Off' },
    { value: 'on', label: 'On' },
    { value: 'compare', label: 'Compare' },
  ]
  const value = values.tip_effort ?? (inheritLabel ? INHERIT : 'off')
  const overridden = !!inheritLabel && value !== INHERIT
  return (
    <SettingRow
      label="Use the Planner's effort tip"
      htmlFor={f.id}
      descId={f.descId}
      testId="row-tip-effort"
      badge={!!inheritLabel && <OverrideBadge overridden={overridden} />}
      help={HELP}
    >
      <div className="flex items-center gap-1.5">
        <div className="min-w-0 flex-1">
          <Select value={value} items={items} onValueChange={(v) => set('tip_effort', v as string)}>
            <SelectTrigger id={f.id} data-testid="settings-tip-effort" aria-describedby={describedBy(f.descId, true, false)} className={cn('w-full', controlCls)}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent alignItemWithTrigger={false}>
              {items.map((m) => <SelectItem key={m.value} value={m.value} className="min-h-11 md:min-h-0">{m.label}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>
        {overridden && <ResetButton label="the effort tip" onClick={() => set('tip_effort', INHERIT)} />}
      </div>
    </SettingRow>
  )
}
