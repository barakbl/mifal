import { LightbulbIcon } from 'lucide-react'
import { Link, useNavigate } from 'react-router'
import { toast } from 'sonner'
import { Hint } from '@/components/hint'
import { Button } from '@/components/ui/button'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { useCreateIdea } from './hooks'

export const MAX_IDEA_TEXT = 2000

/** The idea text, cut to the server's limit with an ellipsis. */
export function ideaText(text: string): string {
  const t = text.trim()
  return t.length > MAX_IDEA_TEXT ? `${t.slice(0, MAX_IDEA_TEXT - 1)}…` : t
}

/** "Save as idea" on a follow-up, a reviewer finding or a chat answer: one click saves it (source "run"), a toast offers
 *  to open it, and the button becomes a link so it is not saved twice. No dialog. */
export function SaveAsIdeaButton({ text, detail, label = 'Save as idea', className }: { text: string; detail: string; label?: string; className?: string }) {
  const repo = useRepoId()
  const navigate = useNavigate()
  const create = useCreateIdea()
  const saved = create.data?.idea
  if (!text.trim()) return null
  if (saved) {
    return (
      <Button render={<Link to={repoPath(repo, `/ideas/${saved.id}`)} data-testid="saved-idea" />} variant="ghost" size="sm" className={cn('max-md:h-11', className)}>
        <LightbulbIcon aria-hidden />Idea #{saved.id}
      </Button>
    )
  }
  const save = () =>
    create.mutate(
      { text: ideaText(text), source_kind: 'run', source_detail: detail },
      {
        onSuccess: ({ idea }) => toast.success(`Saved as idea #${idea.id}`, { action: { label: 'Open', onClick: () => navigate(repoPath(repo, `/ideas/${idea.id}`)) } }),
        onError: (e) => toast.error(`Could not save the idea: ${e.message}`),
      },
    )
  return (
    <Hint text="Keep this on the Ideas page">
      <Button type="button" variant="ghost" size="sm" className={cn('max-md:h-11', className)} disabled={create.isPending} onClick={save} data-testid="save-as-idea">
        <LightbulbIcon aria-hidden />{create.isPending ? 'Saving…' : label}
      </Button>
    </Hint>
  )
}
