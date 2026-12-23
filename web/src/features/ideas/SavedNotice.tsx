import { useState } from 'react'
import { CheckIcon, XIcon } from 'lucide-react'
import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import type { IdeaCreated } from '@/lib/api/types'
import { repoPath, useOptionalRepoId } from '@/lib/repo'
import { tagColor } from './lib'
import './ideas.css'

interface Props {
  created: IdeaCreated
  onTags: (id: number, tags: string[]) => void
  /** closes the notice (the X, and "Open idea" too) */
  onClose?: () => void
  className?: string
}

/** "Saved to Spark." with the colored tags the server suggested (each chip toggles that tag on the new idea), Open idea and
 *  close. Used under the capture box and inside the quick-add popover. */
export function SavedNotice({ created, onTags, onClose, className }: Props) {
  const repo = useOptionalRepoId()
  const [selected, setSelected] = useState(created.idea.tags)
  const toggle = (tag: string) => {
    const next = selected.includes(tag) ? selected.filter((t) => t !== tag) : [...selected, tag]
    setSelected(next)
    onTags(created.idea.id, next)
  }
  return (
    <div role="status" data-testid="idea-saved" className={cn('flex flex-wrap items-center gap-2 text-sm', className)}>
      <span className="inline-flex items-center gap-1.5 font-medium"><CheckIcon className="size-4 text-emerald-600 dark:text-emerald-400" aria-hidden />Saved to Spark.</span>
      {created.suggested_tags.length > 0 ? (
        <>
          <span className="text-muted-foreground">Suggested tags:</span>
          {created.suggested_tags.map((t) => (
            <button
              key={t}
              type="button"
              data-color={tagColor(t)}
              aria-pressed={selected.includes(t)}
              onClick={() => toggle(t)}
              className="tag-chip inline-flex h-7 items-center rounded-full px-2.5 text-xs outline-offset-2 max-md:h-11 max-md:px-4"
            >
              #{t}
            </button>
          ))}
        </>
      ) : (
        <span className="text-muted-foreground">No tags suggested.</span>
      )}
      <span className="ml-auto flex items-center gap-1">
        {repo && (
          <Button render={<Link to={repoPath(repo, `/ideas/${created.idea.id}`)} onClick={onClose} />} variant="outline" size="sm" className="max-md:h-11">Open idea</Button>
        )}
        {onClose && (
          <Button type="button" variant="ghost" size="sm" aria-label="Close" className="size-8 max-md:size-11" onClick={onClose}><XIcon aria-hidden /></Button>
        )}
      </span>
    </div>
  )
}
