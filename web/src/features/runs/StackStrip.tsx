import { Hint } from '@/components/hint'
import { ArrowDownIcon, ArrowUpIcon, LayersIcon } from 'lucide-react'
import { Link } from 'react-router'
import { StackChip } from '@/features/board/stack'
import type { RunStack, StackRef } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'

function Entry({ r, repo, dir }: { r: StackRef; repo: string; dir: 'below' | 'above' }) {
  const to = r.run_seq != null ? repoPath(repo, `/runs/${r.number}/${r.run_seq}`) : null
  const body = (
    <>
      {dir === 'below' ? <ArrowDownIcon className="size-3.5 shrink-0 text-muted-foreground" aria-hidden /> : <ArrowUpIcon className="size-3.5 shrink-0 text-muted-foreground" aria-hidden />}
      <span className="font-mono text-xs text-muted-foreground">#{r.number}</span>
      {r.title && <Hint text={r.title} className="min-w-0 flex-1"><span className="min-w-0 flex-1 truncate text-sm">{r.title}</span></Hint>}
      <StackChip state={r.stack_state} />
    </>
  )
  const cls = cn('flex min-h-9 w-full items-center gap-2 rounded-md px-2 py-1 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring/50 max-md:min-h-11', to && 'hover:bg-muted/60')
  return (
    <li>
      {to ? (
        <Link to={to} data-testid={`stack-${dir}-${r.number}`} aria-label={`${dir === 'below' ? 'Stacked on' : 'Stacked above'} #${r.number}${r.title ? `, ${r.title}` : ''}`} className={cls}>{body}</Link>
      ) : (
        <span data-testid={`stack-${dir}-${r.number}`} className={cls}>{body}</span>
      )}
    </li>
  )
}

/** A stacked run's neighbours: the blocker it is stacked on (below) and the runs stacked on it (above). */
export function StackStrip({ stack, ticket }: { stack: RunStack | null | undefined; ticket: string }) {
  const repo = useRepoId()
  if (!stack || (!stack.on && stack.above.length === 0)) return null
  return (
    <section data-testid="stack-strip" aria-label="Stack" className="rounded-lg border bg-card p-2">
      <h3 className="flex items-center gap-1.5 px-2 pb-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
        <LayersIcon className="size-3.5" aria-hidden /> Stack
      </h3>
      <ul className="flex flex-col">
        {[...stack.above].reverse().map((r) => <Entry key={`a${r.number}`} r={r} repo={repo} dir="above" />)}
        <li aria-current="true" className="flex min-h-9 items-center gap-2 rounded-md bg-muted/50 px-2 py-1 text-sm font-medium max-md:min-h-11">
          <span className="font-mono text-xs text-muted-foreground">#{ticket}</span> This run
        </li>
        {stack.on && <Entry r={stack.on} repo={repo} dir="below" />}
      </ul>
    </section>
  )
}
