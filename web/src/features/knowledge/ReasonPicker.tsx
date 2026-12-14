import { useEffect, useRef, useState } from 'react'
import { cn } from '@/lib/utils'
import { useAutoFocus } from '@/hooks/use-mobile'
import type { BrainRefusal } from '@/lib/api/types'
import { REFUSAL_CODES, REFUSAL_LABEL } from './lib'

/** One click on why a note is refused. "Other" asks for a line of text. */
export function ReasonPicker({ id, value, onChange, label = 'Why not?', autoFocusFirst = false }: {
  id: string; value: BrainRefusal | undefined; onChange: (v: BrainRefusal) => void; label?: string
  /** move focus to the first chip when the picker appears (the owner just asked for it) */
  autoFocusFirst?: boolean
}) {
  const autoFocusOk = useAutoFocus()
  const refs = useRef<(HTMLButtonElement | null)[]>([])
  useEffect(() => { if (autoFocusFirst) refs.current[0]?.focus() }, [autoFocusFirst])
  const tabbable = Math.max(0, REFUSAL_CODES.findIndex((c) => c === value?.code))
  // arrowing onto "Other" must not jump into its text field: that would end the arrow navigation
  const [byKey, setByKey] = useState(false)
  const move = (to: number) => {
    setByKey(true)
    const n = (to + REFUSAL_CODES.length) % REFUSAL_CODES.length
    onChange({ code: REFUSAL_CODES[n], text: value?.code === REFUSAL_CODES[n] ? value.text : '' })
    refs.current[n]?.focus()
  }
  return (
    <div className="mt-3" data-testid="reason-picker">
      <p id={`${id}-label`} className="text-xs font-medium">
        {label} <span className="font-normal text-muted-foreground">The librarian reads this next time.</span>
      </p>
      <div role="radiogroup" aria-labelledby={`${id}-label`} className="mt-1.5 flex flex-wrap gap-1.5">
        {REFUSAL_CODES.map((code, i) => {
          const on = value?.code === code
          return (
            <button
              key={code} ref={(el) => { refs.current[i] = el }} type="button" tabIndex={i === tabbable ? 0 : -1} role="radio" aria-checked={on} data-testid={`reason-${code}`}
              onClick={() => { setByKey(false); onChange({ code, text: value?.code === code ? value.text : '' }) }}
              onKeyDown={(e) => {
                if (e.key === 'ArrowRight' || e.key === 'ArrowDown') { e.preventDefault(); move(i + 1) }
                else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') { e.preventDefault(); move(i - 1) }
              }}
              className={cn(
                'inline-flex h-8 items-center rounded-full border px-3 text-xs font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring max-md:h-11 max-md:px-4 max-md:text-sm',
                on ? 'border-foreground bg-foreground text-background' : 'bg-background hover:bg-muted',
              )}
            >
              {REFUSAL_LABEL[code]}
            </button>
          )
        })}
      </div>
      {value?.code === 'other' && (
        <input
          type="text" value={value.text} maxLength={300} aria-label="Why not? (a line of text)" data-testid="reason-text" autoFocus={autoFocusOk && !byKey}
          onChange={(e) => onChange({ code: 'other', text: e.target.value })} placeholder="What is wrong with it?"
          className="mt-2 block h-9 w-full rounded-lg border bg-background px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring max-md:h-11"
        />
      )}
    </div>
  )
}
