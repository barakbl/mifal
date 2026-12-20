import { useState } from 'react'
import { BookOpenIcon, ExternalLinkIcon, LightbulbIcon, TicketIcon, XIcon } from 'lucide-react'
import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import type { Idea, IdeaLinkKind } from '@/lib/api/types'
import { repoPath, useCurrentRepo, useRepoId } from '@/lib/repo'
import { useAddLink, useDeleteLink } from '../hooks'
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
  const repo = useRepoId()
  const slug = useCurrentRepo()?.github ?? undefined
  const add = useAddLink(idea.id)
  const del = useDeleteLink(idea.id)
  const [kind, setKind] = useState<IdeaLinkKind>('url')
  const [target, setTarget] = useState('')
  const links = idea.links ?? []
  const spec = KINDS.find((k) => k.id === kind)!
  const submit = () => { if (target.trim()) add.mutate({ kind, target }, { onSuccess: () => setTarget('') }) }

  const label = (k: IdeaLinkKind, t: string) => (k === 'ticket' || k === 'idea' ? `${k === 'ticket' ? 'Ticket' : 'Idea'} #${t}` : t)
  const inner = (k: IdeaLinkKind, t: string) => {
    const Icon = ICON[k]
    return <><Icon className="size-4 shrink-0" aria-hidden /><span className="min-w-0 truncate">{label(k, t)}</span></>
  }
  return (
    <section data-testid="idea-links" aria-labelledby="links-h" className={className}>
      <h2 id="links-h" className="mb-2 text-base font-semibold">Links <span className="text-sm font-normal text-muted-foreground">{links.length}</span></h2>
      {links.length > 0 && (
        <ul className="mb-2 flex flex-col gap-1">
          {links.map((l) => (
            <li key={l.id} className="flex items-center gap-1 rounded-lg border bg-card text-sm">
              {l.kind === 'idea' ? (
                <Link to={repoPath(repo, `/ideas/${l.target}`)} className="flex min-h-11 min-w-0 flex-1 items-center gap-2 px-3 underline-offset-2 hover:underline">{inner(l.kind, l.target)}</Link>
              ) : l.kind === 'url' || (l.kind === 'ticket' && slug) ? (
                <a href={l.kind === 'url' ? l.target : `https://github.com/${slug}/issues/${l.target}`} target="_blank" rel="noreferrer noopener" className="flex min-h-11 min-w-0 flex-1 items-center gap-2 px-3 underline-offset-2 hover:underline">{inner(l.kind, l.target)}</a>
              ) : (
                <span className="flex min-h-11 min-w-0 flex-1 items-center gap-2 px-3">{inner(l.kind, l.target)}</span>
              )}
              <Button type="button" variant="ghost" className="size-11" aria-label={`Remove link ${label(l.kind, l.target)}`} disabled={del.isPending} onClick={() => del.mutate(l.id)}><XIcon aria-hidden /></Button>
            </li>
          ))}
        </ul>
      )}
      <form className="flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); submit() }}>
        <select aria-label="Kind of link" value={kind} onChange={(e) => setKind(e.target.value as IdeaLinkKind)} className="h-11 rounded-lg border bg-background px-2 text-base md:h-9 md:text-sm">
          {KINDS.map((k) => <option key={k.id} value={k.id}>{k.label}</option>)}
        </select>
        <Input value={target} onChange={(e) => setTarget(e.target.value)} placeholder={spec.placeholder} aria-label="Link target" className="h-11 min-w-0 flex-1 basis-40 md:h-9" />
        <Button type="submit" variant="outline" className={SECTION_BTN} disabled={!target.trim() || add.isPending}>Add link</Button>
      </form>
      {add.error && <p role="alert" className="mt-1 text-sm text-destructive">{add.error.message}</p>}
    </section>
  )
}
