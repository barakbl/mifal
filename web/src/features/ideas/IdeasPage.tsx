import { useMemo, useState } from 'react'
import { LightbulbIcon } from 'lucide-react'
import { SiteHeader } from '@/components/site-header'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { LoadError } from '@/features/settings/layout'
import { usePageTitle } from '@/hooks/use-page-title'
import type { IdeaCreated } from '@/lib/api/types'
import { useCurrentRepo, useOptionalRepoId } from '@/lib/repo'
import { Board } from './Board'
import { CaptureBox } from './CaptureBox'
import { useIdeas, usePatchIdea } from './hooks'
import { filterIdeas, groupIdeas, haystack, NO_FILTERS, type Filters, type GroupBy } from './lib'
import { SavedNotice } from './SavedNotice'
import { Toolbar } from './Toolbar'

const EMPTY_STARTERS: string[] = []

/** The Ideas page: capture box, instant search (over the list already loaded, no round trip), filters, grouping. */
export default function IdeasPage() {
  const repo = useOptionalRepoId()
  usePageTitle(['Ideas', repo])
  const slug = useCurrentRepo()?.github ?? repo
  const { data, error, isLoading, isFetching, refetch } = useIdeas()
  const patch = usePatchIdea()
  const [filters, setFilters] = useState<Filters>(NO_FILTERS)
  const [by, setBy] = useState<GroupBy>('maturity')
  const [panel, setPanel] = useState(false)
  const [picked, setPicked] = useState<string | null>(null)
  const [saved, setSaved] = useState<IdeaCreated | null>(null)

  const ideas = data?.ideas
  const hays = useMemo(() => new Map((ideas ?? []).map((i) => [i.id, haystack(i)])), [ideas])
  const shown = useMemo(() => filterIdeas(ideas ?? [], filters, hays), [ideas, filters, hays])
  const groups = useMemo(() => groupIdeas(shown, by, filters.showClosed), [shown, by, filters.showClosed])
  const total = ideas?.filter((i) => i.maturity !== 'closed').length ?? 0

  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto flex max-w-[100rem] flex-col gap-4 px-4 py-6 max-md:pb-[calc(9rem+env(safe-area-inset-bottom))] sm:px-6 sm:py-8">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight md:text-3xl">Ideas</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            {isLoading ? 'Loading…' : `${total} ${total === 1 ? 'idea' : 'ideas'}${slug ? ` in ${slug}` : ''} · kept in mifal until you move one to Triage`}
          </p>
        </div>
        <CaptureBox onSaved={setSaved} />
        {saved && (
          <SavedNotice key={saved.idea.id} created={saved} onTags={(id, tags) => patch.mutate({ id, body: { tags } })} />
        )}
        {isLoading ? (
          <div className="space-y-2" aria-busy="true" aria-label="Loading ideas">
            {[0, 1, 2].map((i) => <Skeleton key={i} className="h-20 w-full rounded-xl" />)}
          </div>
        ) : error || !data ? (
          <LoadError title="Could not load the ideas" error={error} onRetry={() => void refetch()} retrying={isFetching} testId="ideas-error" />
        ) : data.ideas.length === 0 ? (
          <div data-testid="ideas-empty" className="flex flex-col items-center gap-2 rounded-xl border border-dashed px-6 py-14 text-center">
            <LightbulbIcon className="size-8 text-amber-500" aria-hidden />
            <h2 className="text-lg font-semibold">Your first idea goes in the box above</h2>
            <p className="max-w-md text-sm text-muted-foreground">One line is enough. It stays here, in mifal, and you can add notes to it any time.</p>
          </div>
        ) : (
          <>
            <Toolbar filters={filters} onFilters={setFilters} by={by} onBy={(b) => { setBy(b); setPicked(null) }} open={panel} onOpen={setPanel} ideas={data.ideas} starterTags={data.starter_tags ?? EMPTY_STARTERS} />
            {shown.length === 0 ? (
              <div data-testid="ideas-no-matches" className="flex flex-col items-center gap-3 rounded-xl border border-dashed px-6 py-12 text-center">
                <h2 className="text-lg font-semibold">No ideas match</h2>
                <p className="text-sm text-muted-foreground">Nothing in your notes, briefs or tags fits{filters.q.trim() ? ` “${filters.q.trim()}”` : ' these filters'}.</p>
                <Button variant="outline" className="max-md:h-11" onClick={() => setFilters(NO_FILTERS)}>Clear search and filters</Button>
              </div>
            ) : (
              <Board groups={groups} by={by} picked={picked} onPick={setPicked} highlight={saved?.idea.id ?? null} />
            )}
          </>
        )}
      </main>
    </div>
  )
}
