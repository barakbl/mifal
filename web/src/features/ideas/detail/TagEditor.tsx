import { useState } from 'react'
import { PlusIcon, XIcon } from 'lucide-react'
import type { Idea } from '@/lib/api/types'
import { useAutoFocus } from '@/hooks/use-mobile'
import { usePatchIdea } from '../hooks'
import { tagColor } from '../lib'
import '../ideas.css'

/** The idea's tags as colored chips: x removes one, "+ tag" adds one (free text, lower case). */
export function TagEditor({ idea }: { idea: Idea }) {
  const autoFocusOk = useAutoFocus()
  const patch = usePatchIdea()
  const [adding, setAdding] = useState(false)
  const [text, setText] = useState('')
  const save = (tags: string[]) => patch.mutate({ id: idea.id, body: { tags } })
  const add = () => {
    const t = text.trim().replace(/^#/, '').toLowerCase()
    setText('')
    setAdding(false)
    if (t && !idea.tags.includes(t)) save([...idea.tags, t])
  }
  return (
    <ul aria-label="Tags" data-testid="idea-tags" className="flex flex-wrap items-center gap-2">
      {idea.tags.map((t) => (
        <li key={t} data-color={tagColor(t)} className="tag-chip inline-flex h-8 items-center gap-1 rounded-full pr-1 pl-3 text-sm max-md:h-11">
          #{t}
          <button type="button" aria-label={`Remove tag ${t}`} onClick={() => save(idea.tags.filter((x) => x !== t))} className="inline-flex size-6 items-center justify-center rounded-full outline-offset-2 hover:bg-foreground/10 max-md:size-9">
            <XIcon className="size-3.5" aria-hidden />
          </button>
        </li>
      ))}
      <li>
        {adding ? (
          <form onSubmit={(e) => { e.preventDefault(); add() }}>
            <input
              autoFocus={autoFocusOk}
              value={text}
              maxLength={40}
              onChange={(e) => setText(e.target.value)}
              onBlur={add}
              onKeyDown={(e) => { if (e.key === 'Escape') { setText(''); setAdding(false) } }}
              aria-label="New tag"
              placeholder="tag"
              className="h-8 w-28 rounded-full border bg-background px-3 text-base outline-offset-2 max-md:h-11 md:text-sm"
            />
          </form>
        ) : (
          <button type="button" onClick={() => setAdding(true)} className="inline-flex h-8 items-center gap-1 rounded-full border border-dashed px-3 text-sm text-muted-foreground outline-offset-2 hover:text-foreground max-md:h-11">
            <PlusIcon className="size-3.5" aria-hidden />tag
          </button>
        )}
      </li>
    </ul>
  )
}
