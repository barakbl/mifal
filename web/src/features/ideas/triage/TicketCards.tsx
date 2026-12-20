import { useState } from 'react'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import type { IdeaTriageTicket } from '@/lib/api/types'

/** The tickets of an AI split: a numbered card each, with an editable title and text, tags and what blocks it. */
export function TicketCards({ tickets, onChange }: { tickets: IdeaTriageTicket[]; onChange: (next: IdeaTriageTicket[]) => void }) {
  const [open, setOpen] = useState<number | null>(null)
  const set = (i: number, patch: Partial<IdeaTriageTicket>) => onChange(tickets.map((t, j) => (j === i ? { ...t, ...patch } : t)))
  return (
    <ol data-testid="triage-tickets" className="flex flex-col gap-3">
      {tickets.map((t, i) => (
        <li key={i} data-testid="triage-ticket" className="flex flex-col gap-2 rounded-xl border p-3">
          <div className="flex items-start gap-2">
            <span className="mt-2 flex size-6 shrink-0 items-center justify-center rounded-full bg-muted text-xs font-semibold" aria-hidden>{i + 1}</span>
            <Input aria-label={`Title of ticket ${i + 1}`} value={t.title} maxLength={200} className="h-11 flex-1 text-base md:h-9 md:text-sm" onChange={(e) => set(i, { title: e.target.value })} />
          </div>
          <p className="flex flex-wrap gap-x-2 text-xs text-muted-foreground">
            {t.tags.map((g) => <span key={g}>#{g}</span>)}
            <span>{t.body.split('\n').filter((l) => /^\s*[-*]\s/.test(l)).length} bullets</span>
            {t.blocked_by.length > 0 && <span>blocked by {t.blocked_by.map((b) => `ticket ${b + 1}`).join(', ')}</span>}
          </p>
          <button type="button" aria-expanded={open === i} className="inline-flex min-h-11 w-fit items-center text-sm font-medium underline underline-offset-2 md:min-h-8" onClick={() => setOpen(open === i ? null : i)}>
            {open === i ? 'Hide the text' : 'Edit the text'}
          </button>
          {open === i && <Textarea aria-label={`Text of ticket ${i + 1}`} value={t.body} rows={8} className="text-base md:text-sm" onChange={(e) => set(i, { body: e.target.value })} />}
        </li>
      ))}
    </ol>
  )
}
