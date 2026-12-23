import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import type { Idea } from '@/lib/api/types'
import { useAddNote } from '../hooks'
import { noteColor, SOURCE_LABEL } from '../lib'
import '../ideas.css'
import { SECTION_BTN } from './touch'
import { Card, type CSSProperties } from './Card'

/** "15 Dec, 08:14": the date of a note, in the order people write it. */
export function noteDate(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  return d.toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false })
}

/** Notes are kept as written: small paper notes in the idea's color with date and source, newest last, and a one-line box
 *  to add one. Never edited. */
export function NotesSection({ idea, className }: { idea: Idea; className?: string }) {
  const [text, setText] = useState('')
  const add = useAddNote(idea.id)
  const color = noteColor(idea.tags)
  const submit = () => {
    if (!text.trim() || add.isPending) return
    add.mutate(text, { onSuccess: () => setText('') })
  }
  return (
    <Card testId="idea-notes" id="notes-h" title="Notes" sub="kept as written" className={className}>
      <ol className="mb-3 grid grid-cols-[repeat(auto-fill,minmax(10.5rem,1fr))] gap-3">
        {idea.notes.map((n, i) => (
          <li key={n.id} data-color={color} data-testid="idea-note" style={{ '--tilt': `${i % 2 ? 0.5 : -0.4}deg` } as CSSProperties} className="paper flex min-h-28 flex-col gap-3 rounded-[2px_2px_14px_2px] p-3 text-sm shadow-[0_1px_1px_color-mix(in_srgb,var(--foreground)_12%,transparent),0_8px_12px_-8px_color-mix(in_srgb,var(--foreground)_35%,transparent)]">
            <p className="break-words whitespace-pre-wrap">{n.text}</p>
            <p className="mt-auto text-xs text-[var(--ink)]">{noteDate(n.created_at)} · {SOURCE_LABEL[n.via] ?? n.via}</p>
          </li>
        ))}
      </ol>
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); submit() }}>
        <Input value={text} onChange={(e) => setText(e.target.value)} placeholder="Add a note…" aria-label="Add a note" maxLength={2000} className="h-11 flex-1 text-base md:h-9 md:text-sm" />
        <Button type="submit" variant="outline" className={SECTION_BTN} disabled={!text.trim() || add.isPending}>Add</Button>
      </form>
      {add.error && <p role="alert" className="mt-2 text-sm text-destructive">{add.error.message}</p>}
    </Card>
  )
}
