import type { ReactNode } from 'react'
import { friendlyModel } from '@/lib/models'
import { cn } from '@/lib/utils'

// The fields of the wizard (#1423). Every control has the id `f-<name>`, so an error can name it and the focus can go to it; its hint
// and its error are tied to it with aria-describedby. There is no disabled look on purpose (design review): only the buttons dim.

const CONTROL = 'block w-full rounded-lg border bg-background px-3 py-2 text-base outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 md:text-sm pointer-coarse:min-h-11'

interface Aria { id: string; 'aria-invalid': boolean | undefined; 'aria-describedby': string | undefined; className: string }

/** The label, hint and error around one control; `children` gets the props the control needs. */
function Field({ name, label, hint, error, optional, children, className }: {
  name: string; label: string; hint?: string; error?: string; optional?: boolean; className?: string; children: (aria: Aria) => ReactNode
}) {
  const hintId = `h-${name}`
  const errorId = `e-${name}`
  const describedby = [hint ? hintId : '', error ? errorId : ''].filter(Boolean).join(' ') || undefined
  return (
    <div className={cn('grid min-w-0 content-start gap-1', className)}>
      <label htmlFor={`f-${name}`} className="text-sm font-semibold">
        {label}{optional ? <span className="font-normal text-muted-foreground"> (optional)</span> : null}
      </label>
      {hint ? <p id={hintId} className="text-sm text-muted-foreground">{hint}</p> : null}
      {children({ id: `f-${name}`, 'aria-invalid': error ? true : undefined, 'aria-describedby': describedby, className: cn(CONTROL, error ? 'border-destructive focus-visible:border-destructive focus-visible:ring-destructive/30' : 'border-input') })}
      {error ? <p id={errorId} className="text-sm text-destructive">{error}</p> : null}
    </div>
  )
}

export function TextAreaField({ name, label, value, onChange, rows, hint, error, optional }: {
  name: string; label: string; value: string; onChange: (v: string) => void; rows: number; hint?: string; error?: string; optional?: boolean
}) {
  return (
    <Field name={name} label={label} hint={hint} error={error} optional={optional}>
      {(aria) => <textarea {...aria} name={name} rows={rows} value={value} onChange={(e) => onChange(e.target.value)} className={cn(aria.className, 'resize-y')} />}
    </Field>
  )
}

export function SelectField({ name, label, value, onChange, options, error }: {
  name: string; label: string; value: string; onChange: (v: string) => void; options: readonly { value: string; label: string }[]; error?: string
}) {
  const all = options.some((o) => o.value === value) ? options : [...options, { value, label: friendlyModel(value) || value }] // a value of the draft that the list lacks
  return (
    <Field name={name} label={label} error={error}>
      {(aria) => (
        <select {...aria} name={name} value={value} onChange={(e) => onChange(e.target.value)}>
          {all.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
        </select>
      )}
    </Field>
  )
}

export function TextField({ name, label, value, onChange, hint, error, placeholder }: {
  name: string; label: string; value: string; onChange: (v: string) => void; hint?: string; error?: string; placeholder?: string
}) {
  return (
    <Field name={name} label={label} hint={hint} error={error}>
      {(aria) => <input {...aria} name={name} type="text" autoComplete="off" spellCheck={false} placeholder={placeholder} value={value} onChange={(e) => onChange(e.target.value)} />}
    </Field>
  )
}

/** A text file read in the browser: the server never reads a path, it gets the text and the name (#1461). */
export function FileField({ name, label, fileName, onFile, error }: {
  name: string; label: string; fileName: string; onFile: (text: string, name: string) => void; error?: string
}) {
  return (
    <Field name={name} label={label} hint={fileName ? `Chosen: ${fileName}` : 'A text file with the instructions, at most 32 KB.'} error={error}>
      {(aria) => (
        <input
          {...aria} name={name} type="file" accept=".md,.txt,text/*"
          onChange={(e) => {
            const file = e.target.files?.[0]
            if (file) void file.text().then((text) => onFile(text, file.name))
          }}
        />
      )}
    </Field>
  )
}

export function NumberField({ name, label, value, onChange, hint, error, before, after, disabled }: {
  name: string; label: string; value: string; onChange: (v: string) => void; hint?: string; error?: string; before?: string; after?: string; disabled?: boolean
}) {
  return (
    <Field name={name} label={label} hint={hint} error={error}>
      {(aria) => (
        <div className="flex items-center gap-2">
          {before ? <span aria-hidden className="text-sm font-medium">{before}</span> : null}
          <input {...aria} name={name} type="text" inputMode="decimal" autoComplete="off" value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)} className={cn(aria.className, 'w-28')} />
          {after ? <span className="text-sm text-muted-foreground">{after}</span> : null}
        </div>
      )}
    </Field>
  )
}

/** Radio cards: the chosen one has the brand border and tint (the app's own accent, as in the kickoff choices). */
export function RadioCards({ name, legend, value, onChange, options, row, disabledValue, error }: {
  name: string
  legend: string
  value: string
  onChange: (v: string) => void
  options: readonly { value: string; title: string; text?: string }[]
  /** side by side (short titles) instead of stacked */
  row?: boolean
  /** the one value the owner cannot pick (the server cannot change the kind of a draft) */
  disabledValue?: string
  /** what is wrong with the choice (#1422: none made); tied to every radio with aria-describedby */
  error?: string
}) {
  return (
    <fieldset className="grid min-w-0 gap-2" aria-describedby={error ? `e-${name}` : undefined}>
      <legend className="mb-1 text-sm font-semibold">{legend}</legend>
      <div className={cn('grid gap-2', row && 'grid-cols-2')}>
        {options.map((o) => (
          <label
            key={o.value}
            className={cn(
              'flex cursor-pointer items-start gap-3 rounded-lg border p-3 has-[:focus-visible]:ring-3 has-[:focus-visible]:ring-ring/40 max-md:min-h-11',
              value === o.value && 'border-brand bg-brand/5', disabledValue === o.value && 'cursor-not-allowed opacity-60',
            )}
          >
            <input
              type="radio"
              name={name}
              id={`f-${name}-${o.value}`}
              value={o.value}
              checked={value === o.value}
              disabled={disabledValue === o.value}
              onChange={() => onChange(o.value)}
              aria-invalid={error ? true : undefined}
              aria-describedby={error ? `e-${name}` : undefined}
              className="mt-0.5 size-4 shrink-0 accent-[var(--brand)]"
            />
            <span className="min-w-0 text-sm">
              <span className="font-medium">{o.title}</span>
              {o.text ? <span className="mt-0.5 block text-sm text-muted-foreground">{o.text}</span> : null}
            </span>
          </label>
        ))}
      </div>
      {error ? <p id={`e-${name}`} className="text-sm text-destructive">{error}</p> : null}
    </fieldset>
  )
}
