import { useMemo, useState } from 'react'
import { CheckIcon, SparklesIcon } from 'lucide-react'
import { Input } from '@/components/ui/input'
import { Kbd } from '@/components/ui/kbd'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import type { TriageSuggestion, WorkflowSummary } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { activeBoards, boardName, confidenceWord, MIN_CONFIDENCE, otherBoards, percent, suggestedOptions } from './lib'

const CARD = 'flex min-h-14 w-full items-start gap-3 rounded-lg p-3 text-left ring-1 ring-inset outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring'

function Radio({ checked, children, onClick, testid, index }: { checked: boolean; children: React.ReactNode; onClick: () => void; testid: string; index?: number }) {
  return (
    <button
      type="button" role="radio" aria-checked={checked} data-testid={testid} onClick={onClick}
      className={cn(CARD, checked ? 'bg-accent ring-2 ring-foreground' : 'bg-card ring-border hover:bg-muted')}
    >
      <span aria-hidden className={cn('mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-full border', checked ? 'border-foreground bg-foreground text-background' : 'border-input')}>
        {checked && <CheckIcon className="size-3" />}
      </span>
      <span className="min-w-0 flex-1">{children}</span>
      {index !== undefined && <Kbd data-testid="option-key" aria-hidden className="max-md:hidden">{index + 1}</Kbd>}
    </button>
  )
}

/** The board choice: Haiku's suggestion with its reason and runner-ups, or a plain pick when it had none. Shared with the new-ticket form. */
export function BoardStep({ suggestion, boards, board, onPick, embedded = false, quiet = false }: {
  suggestion: TriageSuggestion | null; boards: WorkflowSummary[]; board: string | null; onPick: (id: string) => void
  /** inside the new-ticket form, which already has a heading: no "Pick a board" title */
  embedded?: boolean
  /** a suggestion call failed, and the caller says so: no "Haiku had no suggestion" line */
  quiet?: boolean
}) {
  const [filter, setFilter] = useState('')
  const options = useMemo(() => suggestedOptions(suggestion), [suggestion])
  const others = useMemo(() => otherBoards(boards, options), [boards, options])

  if (!suggestion) {
    const q = filter.trim().toLowerCase()
    const all = activeBoards(boards)
    const list = all.filter((b) => !q || b.meta.name.toLowerCase().includes(q) || b.meta.id.toLowerCase().includes(q))
    // the digit keys pick from the whole active list only (TriageFlow.pick), and the new-ticket form has none
    const keyed = !embedded && all.length <= 6 && !q
    return (
      <div data-testid="triage-manual" className="flex flex-col gap-3">
        {!embedded && (
          <div>
            <h2 className="text-base font-semibold">Pick a board</h2>
            <p className="mt-1 text-sm text-muted-foreground">Haiku had no suggestion for this ticket. Choose where it goes.</p>
          </div>
        )}
        {embedded && !quiet && <p className="text-sm text-muted-foreground">Haiku had no suggestion for this ticket. Choose where it goes.</p>}
        {activeBoards(boards).length > 6 && (
          <Input aria-label="Filter boards" placeholder="Filter boards" value={filter} onChange={(e) => setFilter(e.target.value)} className="h-11 md:h-9" />
        )}
        <div role="radiogroup" aria-label="Board" className="flex flex-col gap-2">
          {list.map((b, i) => (
            <Radio key={b.meta.id} index={keyed && i < 9 ? i : undefined} checked={board === b.meta.id} onClick={() => onPick(b.meta.id)} testid="triage-board-option">
              <span className="block text-sm font-medium break-words">{b.meta.name}</span>
              {b.meta.description && <span className="mt-0.5 block text-xs text-muted-foreground">{b.meta.description}</span>}
            </Radio>
          ))}
          {list.length === 0 && <p className="text-sm text-muted-foreground">{activeBoards(boards).length === 0 ? 'This repo has no active board.' : 'No board matches.'}</p>}
        </div>
      </div>
    )
  }

  const selectedOther = others.find((b) => b.meta.id === board)
  const items = others.map((b) => ({ value: b.meta.id, label: b.meta.name }))
  return (
    <div className="flex flex-col gap-3">
      <div>
        <h2 className="flex items-center gap-1.5 text-base font-semibold"><SparklesIcon className="size-4 text-muted-foreground" aria-hidden />Haiku suggests</h2>
        <p data-testid="triage-reason" className="mt-1 text-sm text-muted-foreground">{suggestion.reason || 'No reason was given.'}</p>
      </div>
      <div role="radiogroup" aria-label="Board" className="flex flex-col gap-2">
        {options.map((o, i) => (
          <Radio key={o.id} index={embedded ? undefined : i} checked={board === o.id} onClick={() => onPick(o.id)} testid={i === 0 ? 'triage-suggested' : 'triage-runner-up'}>
            <span className="flex flex-wrap items-baseline justify-between gap-x-3">
              <span className="text-sm font-medium break-words">{boardName(boards, o.id)}</span>
              <span className="text-xs text-muted-foreground tabular-nums" data-testid="triage-confidence">
                {percent(o.confidence)}{i === 0 && ` · ${confidenceWord(o.confidence)}`}
              </span>
            </span>
            {i === 0 && <span className="mt-0.5 block text-xs text-muted-foreground">Best match</span>}
            {i > 0 && <span className="mt-0.5 block text-xs text-muted-foreground">Runner-up</span>}
          </Radio>
        ))}
      </div>
      <p className="text-xs text-muted-foreground">Only boards above {Math.round(MIN_CONFIDENCE * 100)}% are listed.</p>
      {others.length > 0 && (
        <div className="flex flex-col gap-1.5">
          <label id="triage-other-label" className="text-sm font-medium">Or another board</label>
          <Select value={selectedOther?.meta.id ?? null} items={items} onValueChange={(v) => onPick(v as string)}>
            <SelectTrigger aria-labelledby="triage-other-label" data-testid="triage-other-board" className="h-11 w-full md:h-9 md:max-w-sm">
              <SelectValue placeholder="Choose a board" />
            </SelectTrigger>
            <SelectContent alignItemWithTrigger={false}>
              {others.map((b) => <SelectItem key={b.meta.id} value={b.meta.id} className="min-h-11 md:min-h-0">{b.meta.name}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>
      )}
    </div>
  )
}
