import { useState } from 'react'
import { BookOpenIcon, ExternalLinkIcon, LightbulbIcon, PlusIcon, TicketIcon, XIcon } from 'lucide-react'
import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import type { Idea, IdeaLinkKind } from '@/lib/api/types'
import { repoPath, useCurrentRepo, useRepoId } from '@/lib/repo'
import { useAddLink, useDeleteLink } from '../hooks'
import { useAutoFocus } from '@/hooks/use-mobile'
import { Card } from './Card'
import { SECTION_BTN } from './touch'

const KINDS: { id: IdeaLinkKind; label: string; placeholder: string }[] = [
  { id: 'url', label: 'URL', placeholder: 'https://…' },
  { id: 'ticket', label: 'Ticket', placeholder: '123' },
  { id: 'brain', label: 'Brain note', placeholder: 'repos/owner/name/gotchas/note' },
  { id: 'idea', label: 'Idea', placeholder: '7' },
]
const ICON = { url: ExternalLinkIcon, ticket: TicketIcon, brain: BookOpenIcon, idea: LightbulbIcon }

/** Links of the idea to a URL, a ticket, a brain note or another idea. Ticket and idea links open in the app or on GitHub. */
export function LinksSection({ idea, className }: { idea: Idea; className?: string }) {
  const autoFocusOk = useAutoFocus()
  const repo = useRepoId()
  const slug = useCurrentRepo()?.github ?? undefined
  const add = useAddLink(idea.id)
  const del = useDeleteLink(idea.id)
  const [kind, setKind] = useState<IdeaLinkKind>('url')
  const [target, setTarget] = useState('')
  const [adding, setAdding] = useState(false)
  const links = idea.links ?? []
  const spec = KINDS.find((k) => k.id === kind)!
  const submit = () => { if (target.trim()) add.mutate({ kind, target }, { onSuccess: () => { setTarget(''); setAdding(false) } }) }

  const label = (k: IdeaLinkKind, t: string) => (k === 'ticket' || k === 'idea' ? `${k === 'ticket' ? 'Ticket' : 'Idea'} #${t}` : t)
  const inner = (k: IdeaLinkKind, t: string) => {
    const Icon = ICON[k]
    return <><Icon className="size-4 shrink-0" aria-hidden /><span className="min-w-0 truncate">{label(k, t)}</span></>
  }
  const meta = (k: IdeaLinkKind, tg: string) => (k === 'ticket' ? `#${tg}` : k === 'idea' ? `idea ${tg}` : tg.replace(/^https?:\/\//, ''))
  return (
    <Card
      testId="idea-links"
      id="links-h"
      title="Links"
      className={className}
      action={<Button type="button" variant="ghost" className={SECTION_BTN} aria-expanded={adding} onClick={() => setAdding((a) => !a)}><PlusIcon aria-hidden />Link</Button>}
    >
      {links.length > 0 ? (
        <ul className="mb-1 flex flex-col">
          {links.map((l) => (
            <li key={l.id} className="flex items-center gap-1 text-sm">
              {l.kind === 'idea' ? (
                <Link to={repoPath(repo, `/ideas/${l.target}`)} className="flex min-h-11 min-w-0 flex-1 items-center gap-2 text-blue-600 underline-offset-2 hover:underline md:min-h-9 dark:text-blue-400">{inner(l.kind, l.target)}</Link>
              ) : l.kind === 'url' || (l.kind === 'ticket' && slug) ? (
                <a href={l.kind === 'url' ? l.target : `https://github.com/${slug}/issues/${l.target}`} target="_blank" rel="noreferrer noopener" className="flex min-h-11 min-w-0 flex-1 items-center gap-2 text-blue-600 underline-offset-2 hover:underline md:min-h-9 dark:text-blue-400">{inner(l.kind, l.target)}</a>
              ) : (
                <span className="flex min-h-11 min-w-0 flex-1 items-center gap-2 md:min-h-9">{inner(l.kind, l.target)}</span>
              )}
              <span className="hidden max-w-[40%] shrink-0 truncate text-xs text-muted-foreground sm:block">{meta(l.kind, l.target)}</span>
              <Button type="button" variant="ghost" className="size-11 md:size-8" aria-label={`Remove link ${label(l.kind, l.target)}`} disabled={del.isPending} onClick={() => del.mutate(l.id)}><XIcon aria-hidden /></Button>
            </li>
          ))}
        </ul>
      ) : !adding && <p className="text-sm text-muted-foreground">URLs, tickets, brain notes and other ideas you link show here.</p>}
      {adding && (
        <form className="flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); submit() }}>
          <select aria-label="Kind of link" value={kind} onChange={(e) => setKind(e.target.value as IdeaLinkKind)} className="h-11 rounded-lg border bg-background px-2 text-base md:h-9 md:text-sm">
            {KINDS.map((k) => <option key={k.id} value={k.id}>{k.label}</option>)}
          </select>
          <Input autoFocus={autoFocusOk} value={target} onChange={(e) => setTarget(e.target.value)} placeholder={spec.placeholder} aria-label="Link target" className="h-11 min-w-0 flex-1 basis-40 md:h-9" />
          <Button type="submit" variant="outline" className={SECTION_BTN} disabled={!target.trim() || add.isPending}>Add link</Button>
        </form>
      )}
      {add.error && <p role="alert" className="mt-1 text-sm text-destructive">{add.error.message}</p>}
    </Card>
  )
}
