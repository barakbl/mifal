import { Hint } from '@/components/hint'
import { Badge } from '@/components/ui/badge'
import type { SkillRuleEntry } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { type CellValue, describeRule, type Place, resolveState, ruleAt } from './resolve'

const OPTIONS: { value: CellValue; label: string }[] = [
  { value: 'on', label: 'On' },
  { value: 'off', label: 'Off' },
  { value: 'inherit', label: 'Inherit' },
]

/** On / Off / Inherit for one place, plus the resulting state; its tooltip names the rule that decided it. */
export function RuleControl({ skillId, place, rules, label, disabled, onChange }: {
  skillId: string
  place: Place
  rules: SkillRuleEntry[]
  /** what the place is called, for screen readers */
  label: string
  disabled?: boolean
  onChange: (value: CellValue) => void
}) {
  const own = ruleAt(rules, skillId, place)
  const value: CellValue = own?.state ?? 'inherit'
  const { state, source } = resolveState(rules, skillId, place)
  const tip = describeRule(state, source)
  return (
    <div className="flex items-center gap-2" data-testid="rule-cell"><Hint text={tip}>
      <div role="radiogroup" aria-label={label} className="inline-flex overflow-hidden rounded-lg border">
        {OPTIONS.map((o) => (
          <button
            key={o.value}
            type="button"
            role="radio"
            aria-checked={value === o.value}
            disabled={disabled}
            data-testid={`rule-${o.value}`}
            onClick={() => { if (value !== o.value) onChange(o.value) }}
            className={cn(
              'px-2 text-xs font-medium outline-none transition-colors focus-visible:z-10 focus-visible:ring-2 focus-visible:ring-ring/60 disabled:opacity-50',
              'h-7 max-md:h-11 max-md:px-3 max-md:text-sm',
              value === o.value ? (o.value === 'on' ? 'bg-emerald-500/20 text-emerald-800 dark:text-emerald-200' : o.value === 'off' ? 'bg-foreground text-background' : 'bg-muted text-foreground') : 'text-muted-foreground hover:bg-muted/60',
            )}
          >
            {o.label}
          </button>
        ))}
      </div>
      <Badge variant={state === 'on' ? 'default' : 'outline'} data-testid="rule-result" className={cn('shrink-0', state === 'off' && 'text-muted-foreground')}>
        <span className="sr-only">Result: </span>{state === 'on' ? 'On' : 'Off'}
        <span className="sr-only">. {tip}</span>
      </Badge>
    </Hint></div>
  )
}
