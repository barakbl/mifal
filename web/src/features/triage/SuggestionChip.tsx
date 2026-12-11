import { Hint } from '@/components/hint'
import { CircleHelpIcon, SparklesIcon } from 'lucide-react'
import { Popover, PopoverContent, PopoverDescription, PopoverHeader, PopoverTitle, PopoverTrigger } from '@/components/ui/popover'
import type { TriageSuggestion } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { pct, UNSURE_THRESHOLD } from './lib'

const CHIP = 'inline-flex h-6 max-w-full min-w-0 items-center gap-1 rounded-full px-2 text-xs font-medium ring-1 ring-inset'

/** The board Haiku suggested and how sure it was; or, with no stored suggestion, a compact chip that says why. */
export function SuggestionChip({ suggestion, className }: { suggestion: TriageSuggestion | null; className?: string }) {
  if (suggestion) {
    return (
      <Hint text={`${suggestion.board}: ${pct(suggestion.confidence)} sure`}><span data-testid="suggestion-chip" className={cn(CHIP, 'bg-brand/10 text-foreground ring-brand/30', className)}>
        <SparklesIcon className="size-3 shrink-0 text-brand" aria-hidden />
        <span className="truncate">{suggestion.board}</span>
        <span className="shrink-0 text-muted-foreground tabular-nums">{pct(suggestion.confidence)}</span>
      </span></Hint>
    )
  }
  return (
    <Popover>
      <PopoverTrigger
        data-testid="no-suggestion-chip"
        aria-label="No suggestion: why?"
        className={cn(CHIP, 'cursor-help bg-muted text-muted-foreground ring-border outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring max-md:h-8', className)}
      >
        <CircleHelpIcon className="size-3 shrink-0" aria-hidden />
        <span className="truncate">No suggestion</span>
      </PopoverTrigger>
      <PopoverContent align="end">
        <PopoverHeader>
          <PopoverTitle>No suggestion</PopoverTitle>
          <PopoverDescription>
            Haiku was unavailable or too slow, or was less than {pct(UNSURE_THRESHOLD)} sure of a board, so nothing was stored. Pick the board yourself.
          </PopoverDescription>
        </PopoverHeader>
      </PopoverContent>
    </Popover>
  )
}
