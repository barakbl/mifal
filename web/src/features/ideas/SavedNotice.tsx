import { useState } from 'react'
import { CheckIcon } from 'lucide-react'
import { toast } from 'sonner'
import { cn } from '@/lib/utils'
import type { IdeaCreated } from '@/lib/api/types'

/** "Saved" with the tags the server suggested: each chip toggles that tag on the new idea. */
export function SavedNotice({ created, onTags, className }: { created: IdeaCreated; onTags: (id: number, tags: string[]) => void; className?: string }) {
  const [selected, setSelected] = useState(created.idea.tags)
  const toggle = (tag: string) => {
    const next = selected.includes(tag) ? selected.filter((t) => t !== tag) : [...selected, tag]
    setSelected(next)
    onTags(created.idea.id, next)
  }
  return (
    <div role="status" data-testid="idea-saved" className={cn('flex flex-wrap items-center gap-2 text-sm', className)}>
      <span className="inline-flex items-center gap-1.5 font-medium"><CheckIcon className="size-4 text-emerald-600 dark:text-emerald-400" />Saved</span>
      {created.suggested_tags.length > 0 ? (
        <>
          <span className="text-muted-foreground">Suggested tags:</span>
          {created.suggested_tags.map((t) => (
            <button
              key={t}
              type="button"
              aria-pressed={selected.includes(t)}
              onClick={() => toggle(t)}
              className="inline-flex h-7 items-center rounded-full border px-2.5 text-xs outline-offset-2 hover:bg-muted aria-pressed:border-foreground/40 aria-pressed:bg-muted aria-pressed:font-medium max-md:h-11 max-md:px-4"
            >
              #{t}
            </button>
          ))}
        </>
      ) : (
        <span className="text-muted-foreground">No tags suggested.</span>
      )}
    </div>
  )
}

/** The saved toast of the header quick add (the page box shows the same notice inline). */
export function showSavedToast(created: IdeaCreated, onTags: (id: number, tags: string[]) => void): void {
  toast.custom(() => <SavedNotice created={created} onTags={onTags} className="w-full rounded-xl border bg-popover p-3 shadow-lg" />, { duration: 8000 })
}
