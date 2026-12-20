import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import type { Idea } from '@/lib/api/types'
import { ago } from '../IdeaCard'
import { useAddNote } from '../hooks'
import { SECTION_BTN } from './touch'

/** Notes are kept as written: a list, newest last, and a box to add one. Never edited. */
export function NotesSection({ idea, className }: { idea: Idea; className?: string }) {
  const [text, setText] = useState('')
  const add = useAddNote(idea.id)
  const submit = () => {
    if (!text.trim()) return
    add.mutate(text, { onSuccess: () => setText('') })
  }
  return (
    <section data-testid="idea-notes" aria-labelledby="notes-h" className={className}>
      <h2 id="notes-h" className="mb-2 text-base font-semibold">Notes <span className="text-sm font-normal text-muted-foreground">{idea.notes.length}</span></h2>
      <ol className="flex flex-col gap-2">
        {idea.notes.map((n) => (
          <li key={n.id} className="rounded-lg border bg-card p-3 text-sm">
            <p className="break-words whitespace-pre-wrap">{n.text}</p>
            <p className="mt-1 text-xs text-muted-foreground">{n.via} · {ago(n.created_at)} ago</p>
          </li>
        ))}
      </ol>
      <div className="mt-2 flex flex-col gap-2">
        <Textarea value={text} onChange={(e) => setText(e.target.value)} rows={2} placeholder="Add a note…" aria-label="Add a note" maxLength={2000} className="text-base md:text-sm" />
        {add.error && <p role="alert" className="text-sm text-destructive">{add.error.message}</p>}
        <Button type="button" variant="outline" className={`${SECTION_BTN} self-start`} disabled={!text.trim() || add.isPending} onClick={submit}>Add note</Button>
      </div>
    </section>
  )
}
