import { useId, type ReactNode } from 'react'
import { MinusIcon, PlusIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { cn } from '@/lib/utils'

export const controlCls = 'h-10 md:h-9'

/** One labelled setting: label + help on the left (desktop), control + error on the right. */
export function SettingRow({ label, help, error, htmlFor, descId, children, testId, badge }: {
  label: string
  /** shown after the label (e.g. Inherited / Overridden) */
  badge?: ReactNode
  help?: ReactNode
  error?: string
  htmlFor: string
  /** id for the element holding help + error text, used with aria-describedby */
  descId: string
  children: ReactNode
  testId?: string
}) {
  return (
    <div id={testId} data-testid={testId} className="grid gap-x-8 gap-y-2 px-4 py-4 sm:px-5 md:grid-cols-[minmax(0,1fr)_minmax(0,19rem)] md:items-start">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <label htmlFor={htmlFor} className="text-sm font-medium">{label}</label>
          {badge}
        </div>
        {help && <p id={`${descId}-help`} className="mt-0.5 text-xs leading-relaxed text-muted-foreground">{help}</p>}
      </div>
      <div className="min-w-0">
        {children}
        <p id={`${descId}-err`} role={error ? 'alert' : undefined} className={cn('text-xs text-destructive', error && 'mt-1.5')}>
          {error}
        </p>
      </div>
    </div>
  )
}

/** Value for aria-describedby on the control of a SettingRow. */
export const describedBy = (descId: string, hasHelp: boolean, hasError: boolean) =>
  [hasHelp && `${descId}-help`, hasError && `${descId}-err`].filter(Boolean).join(' ') || undefined

/** Text input holding a number, with an optional unit label inside the field. */
export function NumberField({ id, value, onChange, unit, invalid, describedby, inputMode = 'numeric', testId, placeholder }: {
  id: string
  value: string
  onChange: (v: string) => void
  unit?: string
  invalid?: boolean
  describedby?: string
  inputMode?: 'numeric' | 'decimal'
  testId?: string
  placeholder?: string
}) {
  return (
    <div className="relative">
      <Input
        id={id}
        data-testid={testId}
        type="text"
        inputMode={inputMode}
        autoComplete="off"
        value={value}
        placeholder={placeholder}
        aria-invalid={invalid || undefined}
        aria-describedby={describedby}
        onChange={(e) => onChange(e.target.value)}
        className={cn(controlCls, 'tabular-nums', unit && 'pr-16')}
      />
      {unit && (
        <span aria-hidden className="pointer-events-none absolute inset-y-0 right-3 flex items-center text-xs text-muted-foreground">
          {unit}
        </span>
      )}
    </div>
  )
}

/** [-] 3 [+] stepper bound to a numeric string. */
export function Stepper({ id, value, onChange, min, max, invalid, describedby, label, testId }: {
  id: string
  value: string
  onChange: (v: string) => void
  min: number
  max: number
  invalid?: boolean
  describedby?: string
  label: string
  testId?: string
}) {
  const n = Number(value)
  const valid = value.trim() !== '' && Number.isFinite(n)
  const step = (d: number) => onChange(String(Math.min(max, Math.max(min, (valid ? Math.round(n) : min) + d))))
  const btn = 'size-10 shrink-0 md:size-9'
  return (
    <div className="flex items-center gap-2" role="group" aria-label={label}>
      <Button type="button" variant="outline" size="icon" className={btn} aria-label={`Decrease ${label.toLowerCase()}`} disabled={valid && n <= min} onClick={() => step(-1)}>
        <MinusIcon />
      </Button>
      <Input
        id={id}
        data-testid={testId}
        type="text"
        inputMode="numeric"
        autoComplete="off"
        value={value}
        aria-invalid={invalid || undefined}
        aria-describedby={describedby}
        onChange={(e) => onChange(e.target.value)}
        className={cn(controlCls, 'w-16 text-center tabular-nums')}
      />
      <Button type="button" variant="outline" size="icon" className={btn} aria-label={`Increase ${label.toLowerCase()}`} disabled={valid && n >= max} onClick={() => step(1)}>
        <PlusIcon />
      </Button>
    </div>
  )
}

/** Stable ids for a SettingRow's control and description. */
export function useFieldIds() {
  const id = useId()
  return { id: `${id}-c`, descId: `${id}-d` }
}
