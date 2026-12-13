import { cn } from '@/lib/utils'
import { useAutoFocus } from '@/hooks/use-mobile'
import type { BrainRefusal, BrainRefusalCode } from '@/lib/api/types'

export const REFUSAL_LABEL: Record<BrainRefusalCode, string> = {
  wrong: 'Wrong',
  trivial: 'Trivial',
  duplicate: 'Duplicate',
  out_of_date: 'Out of date',
  other: 'Other',
}

const CODES = Object.keys(REFUSAL_LABEL) as BrainRefusalCode[]

/** A reason is ready when a code is picked, and "Other" has a line of text. */
export const refusalReady = (r: BrainRefusal | undefined): r is BrainRefusal => !!r && (r.code !== 'other' || r.text.trim() !== '')

/** One click on why a note is refused. "Other" asks for a line of text. */
export function ReasonPicker({ id, value, onChange, label = 'Why not?' }: {
  id: string; value: BrainRefusal | undefined; onChange: (v: BrainRefusal) => void; label?: string
}) {
  const autoFocusOk = useAutoFocus()
  return (
    <div className="mt-3" data-testid="reason-picker">
      <p id={`${id}-label`} className="text-xs font-medium">
        {label} <span className="font-normal text-muted-foreground">The librarian reads this next time.</span>
      </p>
      <div role="radiogroup" aria-labelledby={`${id}-label`} className="mt-1.5 flex flex-wrap gap-1.5">
        {CODES.map((code) => {
          const on = value?.code === code
          return (
            <button
              key={code} type="button" role="radio" aria-checked={on} data-testid={`reason-${code}`}
              onClick={() => onChange({ code, text: value?.code === code ? value.text : '' })}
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
          type="text" value={value.text} maxLength={300} aria-label="Why not? (a line of text)" data-testid="reason-text" autoFocus={autoFocusOk}
          onChange={(e) => onChange({ code: 'other', text: e.target.value })} placeholder="What is wrong with it?"
          className="mt-2 block h-9 w-full rounded-lg border bg-background px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring max-md:h-11"
        />
      )}
    </div>
  )
}
