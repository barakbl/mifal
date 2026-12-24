import { PlusIcon } from 'lucide-react'
import { forwardRef, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import { Button, buttonVariants } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import type { LabList, LabListItem } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { ErrorBox } from './ErrorBox'
import { costLine, chipOf, ENDED_SHOWN, formatLabDate, groupExperiments, statusLine, type Group } from './lib'
import { StateChip } from './StateChip'

const BUTTON = 'h-9 max-md:h-11 pointer-coarse:h-11'

export const rowId = (id: number) => `experiment-${id}`

/** The pane's title and, unless the list is empty, the "New experiment" button. */
export const ListHeader = forwardRef<HTMLHeadingElement, { repo: string; button?: boolean }>(function ListHeader({ repo, button = true }, ref) {
  return (
    <div className="flex items-center justify-between gap-3 px-4 pt-4 pb-3">
      <h1 ref={ref} tabIndex={-1} className="text-xl font-semibold tracking-tight outline-none">Lab</h1>
      {button && (
        <Link id="new-experiment" data-action="new-experiment" to={repoPath(repo, '/lab/new')} className={cn(buttonVariants({ variant: 'outline' }), BUTTON, 'px-3')}>
          <PlusIcon aria-hidden /> New experiment
        </Link>
      )}
    </div>
  )
})

const BONES = [['85%', '38%'], ['68%', '34%'], ['76%', '40%'], ['85%', '34%'], ['68%', '38%'], ['76%', '34%']]

/** Six rows of two grey bones, long then short, split by lines (R70). */
export function ListLoading() {
  return (
    <div aria-busy="true" aria-label="Loading experiments" data-testid="lab-loading" className="border-t">
      {BONES.map(([long, short], i) => (
        <div key={i} className="grid gap-2 border-b px-4 py-4">
          <Skeleton className="h-3.5" style={{ width: long }} />
          <Skeleton className="h-3.5" style={{ width: short }} />
        </div>
      ))}
    </div>
  )
}

/** Nothing yet: what the Lab is for and one primary button to the wizard's address (R72, R55). */
export function ListEmpty({ repo }: { repo: string }) {
  return (
    <div className="grid gap-3 px-4 pt-3" data-testid="lab-empty">
      <h2 className="font-semibold">No experiments yet</h2>
      <p>The Lab answers questions like: does the Planner work better with more effort? Both settings plan the same tickets, and you read which one named the right files.</p>
      <p>A good first one is the self-check. It shows whether the Lab can be trusted.</p>
      <Link id="first-experiment" data-action="first-experiment" to={repoPath(repo, '/lab/new')} className={cn(buttonVariants(), BUTTON, 'w-fit px-4 max-md:px-4')}>Write the first draft</Link>
    </div>
  )
}

/** The row of an experiment: flat, split by a line; the number, the state, the date, the question cut after three lines, the status and the cost. */
function Row({ repo, e, open }: { repo: string; e: LabListItem; open: boolean }) {
  const chip = chipOf(e)
  return (
    <li className="border-b">
      <Link
        id={rowId(e.id)}
        data-action="open-experiment"
        to={repoPath(repo, `/lab/${e.id}`)}
        aria-current={open ? 'page' : undefined}
        className={cn('block px-4 py-3 outline-none transition-colors hover:bg-muted/60 focus-visible:bg-muted focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:ring-inset', open && 'bg-brand/10 hover:bg-brand/10')}
      >
        <span className="flex items-center gap-2">
          <span className="text-sm text-muted-foreground tabular-nums">{e.id}</span>
          <StateChip label={chip.label} kind={chip.kind} />
          <span className="ml-auto text-[13px] text-muted-foreground tabular-nums">{formatLabDate(e.updated)}</span>
        </span>
        <span className="mt-1.5 line-clamp-3 text-[15px] leading-snug font-medium break-words">{e.question || `Experiment ${e.id}`}</span>
        <span className="mt-1.5 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5 text-[13px]">
          <span>{statusLine(e)}</span>
          <span className="text-muted-foreground tabular-nums">{costLine(e)}</span>
        </span>
      </Link>
    </li>
  )
}

function GroupBlock({ repo, g, openId, shown, onMore }: { repo: string; g: Group; openId: number | null; shown: number; onMore?: () => void }) {
  const visible = g.items.slice(0, shown)
  const hidden = g.items.length - visible.length
  return (
    <section aria-labelledby={`lab-group-${g.key}`} data-testid={`lab-group-${g.key}`}>
      <h2 id={`lab-group-${g.key}`} className="px-4 pt-5 pb-2 text-sm font-semibold">
        {g.title} <span className="font-normal text-muted-foreground">{g.items.length}</span>
      </h2>
      <ul className="border-t">
        {visible.map((e) => <Row key={e.id} repo={repo} e={e} open={e.id === openId} />)}
      </ul>
      {hidden > 0 && onMore && (
        <div className="px-4 py-4">
          <Button type="button" variant="outline" onClick={onMore} className={cn(BUTTON, 'w-full')} data-testid="show-more-ended">
            Show {Math.min(ENDED_SHOWN, hidden)} more of {hidden}
          </Button>
        </div>
      )}
    </section>
  )
}

/** The groups under the header: the chance sentence from the server, then Waits for you, Running now, Drafts and Ended. */
export function ExperimentGroups({ repo, data, openId }: { repo: string; data: LabList; openId: number | null }) {
  const groups = groupExperiments(data.items)
  const [endedShown, setEndedShown] = useState(ENDED_SHOWN)
  const focusAfter = useRef<number | null>(null)
  // "Show more" moves focus to the first new row, so a keyboard user continues where the list grew
  useEffect(() => {
    if (focusAfter.current == null) return
    document.getElementById(rowId(focusAfter.current))?.focus()
    focusAfter.current = null
  }, [endedShown])
  const showMore = (g: Group) => {
    focusAfter.current = g.items[endedShown]?.id ?? null
    setEndedShown((n) => n + ENDED_SHOWN)
  }
  return (
    <div>
      <p className="px-4 pb-1 text-sm" data-testid="lab-chance">
        {data.count.chance_text ? <>{data.count.chance_text} </> : null}
        <span className="text-muted-foreground">A Trial compares two settings on the same tickets.</span>
      </p>
      {groups.map((g) => (
        <GroupBlock key={g.key} repo={repo} g={g} openId={openId} shown={g.key === 'ended' ? endedShown : g.items.length} onMore={g.key === 'ended' ? () => showMore(g) : undefined} />
      ))}
    </div>
  )
}

/** The whole list pane content, for each of its states. */
export function ExperimentList({ repo, data, pending, error, onRetry, retrying, openId, titleRef }: {
  repo: string; data: LabList | undefined; pending: boolean; error: Error | null; onRetry: () => void; retrying: boolean; openId: number | null
  titleRef: React.Ref<HTMLHeadingElement>
}) {
  if (data && data.items.length === 0) {
    return (<><ListHeader ref={titleRef} repo={repo} button={false} /><ListEmpty repo={repo} /></>)
  }
  return (
    <>
      <ListHeader ref={titleRef} repo={repo} />
      {data ? <ExperimentGroups repo={repo} data={data} openId={openId} /> : pending ? <ListLoading /> : (
        <div className="px-4 pt-1"><ErrorBox title="The experiments could not be loaded." message={error?.message ?? ''} onRetry={onRetry} retrying={retrying} /></div>
      )}
    </>
  )
}
