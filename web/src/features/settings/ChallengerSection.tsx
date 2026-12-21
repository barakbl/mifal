import { useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Switch } from '@/components/ui/switch'
import { useFeatures } from '@/features/toggles/useFeature'
import { api, qk } from '@/lib/api/client'
import { EFFORTS } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { CHALLENGER_TOGGLE } from './challengerForm'
import { controlCls, describedBy, NumberField, SettingRow, useFieldIds } from './fields'
import type { FormErrors, FormValues } from './forms'
import { SectionCard } from './layout'
import { ChallengeThis } from '@/features/challenger/ChallengeThis'
import { useRepos } from '@/lib/repo'
import { MODEL_PRESETS } from './model'

interface Props { values: FormValues; set: (k: string, v: string) => void; errors: FormErrors }

function Num({ field, label, help, unit, testId, values, set, errors, decimal }: Props & { field: string; label: string; help: string; unit?: string; testId: string; decimal?: boolean }) {
  const f = useFieldIds()
  const err = errors[field]
  return (
    <SettingRow label={label} htmlFor={f.id} descId={f.descId} help={help} error={err} testId={testId}>
      <NumberField id={f.id} value={values[field] ?? ''} onChange={(v) => set(field, v)} unit={unit} invalid={!!err} inputMode={decimal ? 'decimal' : 'numeric'} describedby={describedBy(f.descId, true, !!err)} testId={`${testId}-input`} />
    </SettingRow>
  )
}

/** The Challenger's section of the global settings: the on/off toggle (saved at once) and the budget and limits (saved with the form). */
export function ChallengerSection({ values, set, errors }: Props) {
  const lastRepo = useRepos().data?.last_repo ?? null
  const qc = useQueryClient()
  const features = useFeatures()
  const on = features.data?.toggles.find((t) => t.name === CHALLENGER_TOGGLE)?.state === 'on'
  const toggle = useMutation({
    mutationFn: (state: 'on' | 'off') => api.setFeature(CHALLENGER_TOGGLE, { state }),
    onSuccess: (_, state) => {
      void qc.invalidateQueries({ queryKey: qk.features() })
      toast.success(state === 'on' ? 'Challenger turned on' : 'Challenger turned off')
    },
    onError: (e: Error) => toast.error('Could not change the Challenger', { description: e.message }),
  })
  const sw = useFieldIds()
  const model = useFieldIds()
  const effort = useFieldIds()
  const current = values.ch_model ?? ''
  const models = [
    ...MODEL_PRESETS.map((m) => ({ value: m.value as string, label: m.label })),
    ...(current && !MODEL_PRESETS.some((m) => m.value === current) ? [{ value: current, label: current }] : []),
  ]
  const efforts = EFFORTS.map((e) => ({ value: e as string, label: e }))
  const disabled = !on
  return (
    <SectionCard id="challenger" title="Challenger" description="Doubts finished work and shows what should change. The Challenger never changes its own budget or limits.">
      <SettingRow
        label="Challenger" htmlFor={sw.id} descId={sw.descId} testId="settings-challenger-switch"
        help={on
          ? 'On. It looks at each run after it ends, and writes fact checks. It never touches a run in flight.'
          : 'Off. No looks and no fact checks. Scorecards are still made for each finished run (no model, free), so the dashboard keeps its numbers.'}
      >
        <Switch
          id={sw.id} data-testid="settings-challenger-on" checked={on} disabled={features.isPending || toggle.isPending}
          aria-describedby={describedBy(sw.descId, true, false)} aria-label="Challenger on or off"
          onCheckedChange={(v) => toggle.mutate(v ? 'on' : 'off')}
        />
      </SettingRow>
      <div className={cn(disabled && 'opacity-60')} data-testid="settings-challenger-fields" data-disabled={disabled || undefined}>
        <Num field="ch_cap" label="Weekly cap" unit="USD" decimal testId="settings-challenger-cap" values={values} set={set} errors={errors}
          help="At the cap paid work stops until next week; free work goes on. $25 to start." />
        <Num field="ch_look_max" label="Most one look may cost" unit="USD" decimal testId="settings-challenger-look-max" values={values} set={set} errors={errors}
          help="A look costs at most this, and never more than the weekly cap." />
        <SettingRow label="Model" htmlFor={model.id} descId={model.descId} testId="settings-challenger-model" help="Used for looks and for writing fact checks." error={errors.ch_model}>
          <Select value={current} items={models} onValueChange={(v) => set('ch_model', v as string)}>
            <SelectTrigger id={model.id} data-testid="settings-challenger-model-select" aria-describedby={describedBy(model.descId, true, !!errors.ch_model)} className={cn('w-full', controlCls)}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent alignItemWithTrigger={false}>
              {models.map((m) => <SelectItem key={m.value} value={m.value} className="min-h-11 md:min-h-0">{m.label}</SelectItem>)}
            </SelectContent>
          </Select>
        </SettingRow>
        {lastRepo && (
          <div className="flex justify-end py-1" data-testid="settings-challenger-model-challenge">
            <ChallengeThis repo={lastRepo} className="max-md:h-11" target={{ subject: `Model ${current || 'default'} for looks`, title: 'Challenge this model', suggestion: `Is ${current || 'the default model'} worth its price for looks and fact checks?` }} />
          </div>
        )}
        <SettingRow label="Effort" htmlFor={effort.id} descId={effort.descId} testId="settings-challenger-effort">
          <Select value={values.ch_effort ?? 'high'} items={efforts} onValueChange={(v) => set('ch_effort', v as string)}>
            <SelectTrigger id={effort.id} data-testid="settings-challenger-effort-select" className={cn('w-full capitalize', controlCls)}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent alignItemWithTrigger={false}>
              {efforts.map((m) => <SelectItem key={m.value} value={m.value} className="min-h-11 capitalize md:min-h-0">{m.label}</SelectItem>)}
            </SelectContent>
          </Select>
        </SettingRow>
        <Num field="ch_own" label="Own actions a week" unit="a week" testId="settings-challenger-own" values={values} set={set} errors={errors}
          help="Notes it may retire, switch, queue or fact-check by itself, each with Undo." />
        <Num field="ch_cards" label="Owner cards open" unit="cards" testId="settings-challenger-cards" values={values} set={set} errors={errors}
          help="Cards about you open at once; the rest wait in line." />
      </div>
    </SectionCard>
  )
}
