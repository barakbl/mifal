// Step 1, before there is a brief: the idea, how many questions to be asked first, and how many options to build.
import { useState } from 'react'
import { Loader2Icon, SparklesIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { cn } from '@/lib/utils'
import { ABOVE_TAB_BAR } from '@/components/mobile-tab-bar'
import { DEFAULT_OPTIONS, MAX_OPTIONS } from './options'
import { pickedCount, setPickedCount } from './questions'

export type GrillChoice = 'full' | 'skip'
export const DESCRIPTION_MAX = 20000

const CHOICES: { id: GrillChoice; label: string; hint: string }[] = [
  { id: 'full', label: 'Full grill', hint: '4 to 8 questions first. Best for a new feature.' },
  { id: 'skip', label: 'Skip questions', hint: 'The designer decides each one, in the build. Answer later, up to Finish. With no screens, the coder decides instead.' },
]

export function StartForm({ number, title, onTitle, description, onDescription, prefilled, onStart, starting, onCancel, error }: {
  number: number; title: string; onTitle: (t: string) => void; description: string; onDescription: (t: string) => void
  prefilled: boolean; onStart: (grill: GrillChoice, count: number) => void; starting: boolean; onCancel?: () => void; error?: string | null
}) {
  const [grill, setGrill] = useState<GrillChoice>('full')
  const [count, setCount] = useState(() => pickedCount(number) ?? DEFAULT_OPTIONS)
  const cut = description.trim().length > DESCRIPTION_MAX
  const ready = description.trim().length > 0 && title.trim().length > 0
  const pick = (n: number) => { setCount(n); setPickedCount(number, n) }
  return (
    <section id="start-form" aria-label="Start a design" data-testid="brief-start" className="space-y-4 rounded-xl border bg-card p-3.5 max-md:mb-16 sm:p-4 lg:col-span-2">
      <div className="space-y-1.5">
        <label htmlFor="brief-title" className="text-sm font-medium">Feature</label>
        <Input id="brief-title" data-testid="brief-title" value={title} maxLength={300} onChange={(e) => onTitle(e.target.value)} className="max-md:h-11" />
      </div>
      <div className="space-y-1.5">
        <label htmlFor="brief-description" className="text-sm font-medium">What do you want to design?</label>
        {prefilled
          ? <p id="brief-prefilled" data-testid="brief-prefilled" className="text-xs text-muted-foreground">Filled in from the issue text. Edit it or replace it.</p>
          : !description.trim() && <p id="brief-hint" className="text-xs text-muted-foreground">Start with one or two sentences: who it is for and what they can do.</p>}
        <Textarea
          id="brief-description" data-testid="brief-description" rows={prefilled ? 10 : 5} value={description} onChange={(e) => onDescription(e.target.value)}
          placeholder="For example: let people save a board filter and switch to it from the header"
          aria-describedby={[prefilled ? 'brief-prefilled' : !description.trim() ? 'brief-hint' : '', cut ? 'brief-cut' : ''].filter(Boolean).join(' ') || undefined}
        />
        {cut && (
          <p id="brief-cut" role="status" className="text-xs text-status-warn-text" data-testid="brief-cut">
            Cut to the first {DESCRIPTION_MAX.toLocaleString('en-US')} characters of {description.trim().length.toLocaleString('en-US')} for the description.
            The full ticket is still sent to the grill as "The ticket as written".
          </p>
        )}
      </div>
      <div className="space-y-1.5">
        <span id="grill-label" className="text-sm font-medium">Questions before the brief</span>
        <div role="group" aria-labelledby="grill-label" className="grid gap-2 sm:grid-cols-2">
          {CHOICES.map((c) => (
            <button
              key={c.id} type="button" aria-pressed={grill === c.id} data-testid={`grill-${c.id}`} onClick={() => setGrill(c.id)}
              className={cn('flex min-h-11 flex-col items-start gap-0.5 rounded-lg border p-3 text-left text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring',
                grill === c.id ? 'border-brand bg-brand/8' : 'hover:bg-muted/50')}
            >
              <strong className="font-medium">{c.label}</strong>
              <span className="text-xs text-muted-foreground">{c.hint}</span>
            </button>
          ))}
        </div>
      </div>
      <div className="space-y-1.5">
        <span id="count-label" className="text-sm font-medium">How many design options?</span>
        <div className="flex flex-wrap items-center gap-3">
          <div role="group" aria-labelledby="count-label" className="inline-flex overflow-hidden rounded-lg border">
            {Array.from({ length: MAX_OPTIONS }, (_, i) => i + 1).map((n) => (
              <button
                key={n} type="button" aria-pressed={count === n} data-testid={`count-${n}`} onClick={() => pick(n)}
                className={cn('min-h-11 min-w-11 px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring md:min-h-9', count === n ? 'bg-primary text-primary-foreground' : 'hover:bg-muted/50')}
              >
                {n}
              </button>
            ))}
          </div>
          <span className="text-xs text-muted-foreground">Each option costs about $0.80 to build.</span>
        </div>
      </div>
      {error && <p role="alert" data-testid="brief-error-line" className="text-sm text-status-fail-text">{error}</p>}
      <div className={cn(ABOVE_TAB_BAR, 'sticky bottom-0 -mx-3.5 flex flex-wrap items-center justify-end gap-2 border-t bg-card/95 px-3.5 py-2.5 backdrop-blur sm:-mx-4 sm:px-4 md:static md:mx-0 md:border-0 md:bg-transparent md:p-0')}>
        {!description.trim() && <span data-testid="start-hint" className="mr-auto text-xs text-muted-foreground">Describe the idea to start.</span>}
        {description.trim() && !title.trim() && <span data-testid="brief-grill-hint" className="mr-auto text-xs text-muted-foreground">Name the feature to start.</span>}
        {onCancel && <Button type="button" variant="ghost" onClick={onCancel} className="max-md:min-h-11">Cancel</Button>}
        <Button type="button" disabled={!ready || starting} onClick={() => onStart(grill, count)} data-testid="start-go" className="max-md:min-h-11">
          {starting ? <Loader2Icon className="animate-spin" /> : <SparklesIcon />} {starting ? 'Writing the brief…' : 'Start brief'}
        </Button>
      </div>
    </section>
  )
}
