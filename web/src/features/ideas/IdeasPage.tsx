import { useCallback, useMemo, useState, type CSSProperties } from 'react'
import { useNavigate } from 'react-router'
import { SparklesIcon, Volume2Icon, VolumeXIcon } from 'lucide-react'
import { SiteHeader } from '@/components/site-header'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { Hint } from '@/components/hint'
import { LoadError } from '@/features/settings/layout'
import { useIsMobile } from '@/hooks/use-mobile'
import { usePageTitle } from '@/hooks/use-page-title'
import type { Idea, IdeaCreated } from '@/lib/api/types'
import { repoPath, useCurrentRepo, useOptionalRepoId } from '@/lib/repo'
import { AskAnswer, AskBox } from './ai/AskPanel'
import { useAsk } from './ai/hooks'
import { Board } from './Board'
import { CaptureBox } from './CaptureBox'
import { useCreateIdea, useIdeas, usePatchIdea } from './hooks'
import { filterIdeas, groupIdeas, haystack, NO_FILTERS, STATUSES, tilt, UNDO_MS, type Filters, type GroupBy } from './lib'
import { SavedNotice } from './SavedNotice'
import { ShredStrips } from './shred/ShredStrips'
import { useShredFlow } from './shred/useShredFlow'
import { SurpriseButton, SurpriseWindow, useSurprise } from './surprise/SurpriseButton'
import { Toolbar } from './Toolbar'
import { TriageDialog } from './triage/TriageDialog'
import { useMoveIdea } from './useMove'
import './ideas.css'

const EMPTY_STARTERS: string[] = []
export { UNDO_MS }

const HINT_MATURITY = 'Drag a note to move it. Keyboard: focus a note, then Alt + ← / →. Dropping on In work opens Move to Triage.'

/** What the match line says: how many ideas, what was asked for, how they are grouped. */
function matchLine(n: number, f: Filters, by: GroupBy): string {
  const parts = [`${n} ${n === 1 ? 'idea matches' : 'ideas match'}`]
  if (f.q.trim()) parts.push(`“${f.q.trim()}”`)
  if (f.tags.length) parts.push(`tagged ${f.tags.map((t) => `#${t}`).join(' ')}`)
  if (f.status !== 'all') parts.push(`status ${STATUSES.find((s) => s.id === f.status)?.label ?? f.status}`)
  if (by !== 'maturity') parts.push(`grouped by ${by}`)
  return parts.join(' · ')
}

/** The ghost note of an empty board: dashed, in the Spark column. */
function GhostNote({ onSurprise }: { onSurprise: () => void }) {
  return (
    <div data-testid="ideas-empty">
      <div data-color="yellow" style={{ '--tilt': `${tilt(1)}deg` } as CSSProperties} className="note paper note-ghost">
        <span className="tape" aria-hidden="true" />
        <h3 className="note-title">Your first idea lands here</h3>
        <p className="text-sm text-[var(--ink)]">Type one line in the box above and press Enter. Or send it to the mifal bot on Telegram, or run <code className="text-[0.85em]">mifal idea add</code>.</p>
      </div>
      <Button type="button" variant="outline" size="sm" className="mt-3 max-md:h-11" onClick={onSurprise}><SparklesIcon aria-hidden />No idea yet? Surprise me</Button>
    </div>
  )
}

/** The Ideas page: capture box, instant search (over the list already loaded, no round trip), tag chips, and the board of sticky
 *  notes in five maturity columns (design #976 option E). */
export default function IdeasPage() {
  const repo = useOptionalRepoId()
  usePageTitle(['Ideas', repo])
  const navigate = useNavigate()
  const mobile = useIsMobile()
  const slug = useCurrentRepo()?.github ?? repo
  const { data, error, isLoading, isFetching, refetch } = useIdeas()
  const patch = usePatchIdea()
  const create = useCreateIdea()
  const surprise = useSurprise()
  const [filters, setFilters] = useState<Filters>(NO_FILTERS)
  const [by, setBy] = useState<GroupBy>('maturity')
  const [panel, setPanel] = useState(false)
  const [picked, setPicked] = useState<string | null>(null)
  const [saved, setSaved] = useState<IdeaCreated | null>(null)
  const [triage, setTriage] = useState<Idea | null>(null)
  const ask = useAsk()
  const [question, setQuestion] = useState<string | null>(null)
  const runAsk = (q: string) => { setQuestion(q); ask.mutate(q) }
  const { move, step, announcement, refocus } = useMoveIdea(setTriage)
  const onShredded = useCallback((i: Idea) => setSaved((s) => (s?.idea.id === i.id ? null : s)), [])
  const { hidden, onShred, fx, endFx, soundOn, toggleSound } = useShredFlow(onShredded)
  const open = useCallback((i: Idea) => { if (repo) navigate(repoPath(repo, `/ideas/${i.id}`)) }, [navigate, repo])

  // a shredded note leaves the board, the counts and the search at once; Undo (or a failed delete) brings it back
  const all = data?.ideas
  const ideas = useMemo(() => (hidden.size && all ? all.filter((i) => !hidden.has(i.id)) : all), [all, hidden])
  const hays = useMemo(() => new Map((ideas ?? []).map((i) => [i.id, haystack(i)])), [ideas])
  const shown = useMemo(() => filterIdeas(ideas ?? [], filters, hays), [ideas, filters, hays])
  const groups = useMemo(() => groupIdeas(shown, by), [shown, by])
  const total = ideas?.length ?? 0
  const filtering = !!filters.q.trim() || filters.tags.length > 0 || filters.status !== 'all'
  const q = filters.q.trim()

  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto flex max-w-[100rem] flex-col gap-4 px-4 py-6 max-md:pb-[calc(9rem+env(safe-area-inset-bottom))] sm:px-6 sm:py-8">
        <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight md:text-3xl">Ideas</h1>
            <p className="mt-1 text-sm text-muted-foreground">
              {isLoading ? 'Loading…' : total === 0 ? `Ideas for ${slug ?? 'this repo'} · kept in mifal until you move one to Triage` : `${total} ${total === 1 ? 'idea' : 'ideas'}${slug ? ` in ${slug}` : ''} · kept in mifal until you move one to Triage`}
            </p>
          </div>
          <div className="flex items-center gap-2 max-md:w-full">
            <Hint text={soundOn ? 'Shredder sound is on' : 'Shredder sound is off'} focusable={false}>
              <Button
                type="button" variant="outline" size="icon" aria-pressed={soundOn} aria-label="Shredder sound" data-testid="shred-sound"
                className="max-md:size-11" onClick={toggleSound}
              >
                {soundOn ? <Volume2Icon aria-hidden /> : <VolumeXIcon aria-hidden />}
              </Button>
            </Hint>
            <SurpriseButton surprise={surprise} className="max-md:w-auto max-md:min-w-0 max-md:flex-1" />
          </div>
        </div>
        <CaptureBox onSaved={setSaved} />
        {saved && (
          <SavedNotice key={saved.idea.id} created={saved} onClose={() => setSaved(null)} onTags={(id, tags) => patch.mutate({ id, body: { tags } })} />
        )}
        {isLoading ? (
          <div className="space-y-2" aria-busy="true" aria-label="Loading ideas">
            {[0, 1, 2].map((i) => <Skeleton key={i} className="h-20 w-full rounded-xl" />)}
          </div>
        ) : error || !data ? (
          <LoadError title="Could not load the ideas" error={error} onRetry={() => void refetch()} retrying={isFetching} testId="ideas-error" />
        ) : (
          <>
            {total > 0 && (
              <Toolbar
                filters={filters} onFilters={setFilters} by={by} onBy={(b) => { setBy(b); setPicked(null) }} open={panel} onOpen={setPanel}
                ideas={ideas ?? []} starterTags={data.starter_tags ?? EMPTY_STARTERS}
                ask={<AskBox busy={ask.isPending} onAsk={runAsk} />}
              />
            )}
            {question && (
              <AskAnswer question={question} pending={ask.isPending} error={ask.error} data={ask.data} onRetry={() => runAsk(question)} onDismiss={() => { ask.reset(); setQuestion(null) }} />
            )}
            {filtering && (
              <p data-testid="match-line" className="text-sm text-muted-foreground">
                <span className="font-semibold text-foreground">{shown.length}</span>{matchLine(shown.length, filters, by).replace(/^\d+/, '')}{' '}
                <button type="button" onClick={() => setFilters(NO_FILTERS)} className="text-blue-600 underline-offset-2 hover:underline max-md:min-h-11 dark:text-blue-400">Clear</button>
              </p>
            )}
            {total > 0 && shown.length === 0 ? (
              <div data-testid="ideas-no-matches" className="flex flex-col items-center gap-3 rounded-xl border border-dashed px-6 py-12 text-center">
                <h2 className="text-lg font-semibold">No ideas match</h2>
                <p className="text-sm text-muted-foreground">Nothing in your notes, briefs or tags fits{q ? ` “${q}”` : ' these filters'}.</p>
                <div className="flex flex-wrap justify-center gap-2">
                  {q && (
                    <Button
                      type="button" variant="outline" className="max-md:h-11" disabled={create.isPending}
                      onClick={() => create.mutate({ text: q, source_kind: 'page' }, { onSuccess: (c) => { setFilters(NO_FILTERS); setSaved(c) } })}
                    >
                      Save “{q.length > 40 ? `${q.slice(0, 39)}…` : q}” as an idea
                    </Button>
                  )}
                  {q && <Button type="button" variant="outline" className="max-md:h-11" onClick={() => runAsk(q)}>Ask instead</Button>}
                  <Button type="button" variant="outline" className="max-md:h-11" onClick={() => setFilters(NO_FILTERS)}>{q ? 'Clear search' : 'Clear filters'}</Button>
                </div>
              </div>
            ) : (
              <Board
                groups={groups} by={by} q={q} picked={picked} onPick={setPicked} highlight={saved?.idea.id ?? null}
                onOpen={open} onMove={move} onStep={step} onShred={onShred} announcement={announcement} refocus={refocus}
                empty={total === 0} ghost={total === 0 ? <GhostNote onSurprise={surprise.openStart} /> : undefined}
              />
            )}
            {!mobile && total > 0 && shown.length > 0 && (
              <p data-testid="board-hint" className="text-xs text-muted-foreground">{by === 'maturity' ? HINT_MATURITY : 'Drag works when grouped by maturity.'}</p>
            )}
          </>
        )}
      </main>
      {fx.map((f) => <ShredStrips key={f.key} fx={f} onDone={endFx} />)}
      <SurpriseWindow surprise={surprise} />
      {triage && <TriageDialog idea={triage} open onOpenChange={(o) => { if (!o) setTriage(null) }} slug={slug ?? undefined} />}
    </div>
  )
}
