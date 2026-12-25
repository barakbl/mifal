import { useLayoutEffect, useRef } from 'react'
import { useLocation, useParams } from 'react-router'
import { SiteHeader } from '@/components/site-header'
import { Skeleton } from '@/components/ui/skeleton'
import { isFeatureOff } from '@/features/challenger/hooks'
import { usePageTitle } from '@/hooks/use-page-title'
import { useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { ErrorBox } from './ErrorBox'
import { ExperimentList, rowId } from './ExperimentList'
import { ExperimentPane } from './ExperimentPane'
import { useExperiments } from './hooks'
import { LabOff } from './LabOff'
import { NewExperimentPane } from './NewExperimentPane'
import PrintPage from './PrintPage'
import { isPrintView } from './print'
import { useLabToggle } from './toggle'
import { VerdictGuide } from './VerdictGuide'

/**
 * The Lab: a list of experiments beside a reading pane (list, then page, on a phone). One route, `lab/:id?`, where `id` is empty (the
 * list and the verdict guide), `new` (the wizard's address) or an experiment's number, so the list stays mounted while the pane changes.
 */
export default function LabPage() {
  const { pathname, search } = useLocation()
  return isPrintView(pathname, search) ? <PrintPage /> : <LabScreen />
}

function LabScreen() {
  const repo = useRepoId()
  const toggle = useLabToggle()
  usePageTitle(['Lab'])
  if (toggle.state === 'loading') {
    return (
      <div className="min-h-dvh">
        <SiteHeader />
        <main aria-busy="true" aria-label="Loading the Lab" className="mx-auto grid max-w-[50rem] gap-3 px-4 py-8 sm:px-6" data-testid="lab-busy">
          <Skeleton className="h-7 w-1/2" /><Skeleton className="h-4 w-full" /><Skeleton className="h-4 w-2/3" />
        </main>
      </div>
    )
  }
  if (toggle.state === 'error') {
    return (
      <div className="min-h-dvh">
        <SiteHeader />
        <main className="mx-auto max-w-[50rem] px-4 py-8 sm:px-6">
          <ErrorBox title="The Lab could not be opened." message={toggle.error.message} onRetry={toggle.retry} retrying={toggle.retrying} />
        </main>
      </div>
    )
  }
  if (toggle.state === 'off') return <LabOff />
  return <Panes repo={repo} />
}

function Panes({ repo }: { repo: string }) {
  const id = useParams().id ?? ''
  const q = useExperiments(repo, true)
  const titleRef = useRef<HTMLHeadingElement>(null) // "Lab" in the list pane
  const paneTitleRef = useRef<HTMLHeadingElement>(null)
  const opened = useRef<{ id: string; scroll: number } | null>(null)
  const before = useRef(id)
  const listScroll = useRef(0)

  // The list's scroll, kept while the list is on screen: when a row opens, the list is hidden and the browser clamps `scrollY` to the
  // shorter page, so it cannot be read then. The listener goes away with the list, before the clamp's (asynchronous) scroll event.
  useLayoutEffect(() => {
    if (id !== '') return
    const onScroll = () => { listScroll.current = window.scrollY }
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => window.removeEventListener('scroll', onScroll)
  }, [id])

  // Opening a row remembers it and the scroll, and the reading title takes the focus; going back to the list gives the scroll and the
  // focus back to that row (or to the "Lab" title when the row is not there). Not on the first render: a direct visit keeps the browser's.
  useLayoutEffect(() => {
    const prev = before.current
    before.current = id
    if (prev === id) return
    if (prev === '' && id !== '') {
      opened.current = { id, scroll: listScroll.current }
      if (!window.matchMedia('(min-width: 768px)').matches) window.scrollTo(0, 0)
      paneTitleRef.current?.focus({ preventScroll: true })
    } else if (id === '') {
      const row = opened.current ? document.getElementById(rowId(Number(opened.current.id))) : null
      if (opened.current) {
        window.scrollTo(0, opened.current.scroll)
        listScroll.current = opened.current.scroll
      }
      ;(row ?? titleRef.current)?.focus({ preventScroll: true })
      opened.current = null
    } else if (prev !== '') {
      // from one experiment to another (a link inside the pane): the list keeps the row that was opened first; the pages are long
      window.scrollTo(0, 0)
      paneTitleRef.current?.focus({ preventScroll: true })
    }
  }, [id])

  if (q.isError && isFeatureOff(q.error) && !q.data) return <LabOff />

  const item = /^\d+$/.test(id) ? q.data?.items.find((e) => e.id === Number(id)) : undefined
  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto max-w-[100rem] md:grid md:grid-cols-[clamp(280px,31vw,380px)_minmax(0,1fr)]" data-testid="lab-page">
        <section
          aria-label="Experiments"
          data-testid="lab-list-pane"
          className={cn(
            'min-w-0 pb-4 md:sticky md:top-[calc(3.5rem+var(--safe-top))] md:h-[calc(100dvh-var(--banner-h,0px)-57px-var(--safe-top)-var(--safe-bottom))] md:self-start md:overflow-y-auto md:border-r md:pb-8',
            id !== '' && 'max-md:hidden',
          )}
        >
          <ExperimentList
            repo={repo}
            data={q.data}
            pending={q.isPending}
            error={q.error}
            onRetry={() => void q.refetch()}
            retrying={q.isFetching}
            openId={/^\d+$/.test(id) ? Number(id) : null}
            titleRef={titleRef}
          />
        </section>
        <section aria-label="Reading pane" data-testid="lab-reading-pane" className={cn('min-w-0', id === '' && 'max-md:hidden')}>
          {id === '' ? <VerdictGuide /> : id === 'new' ? <NewExperimentPane ref={paneTitleRef} repo={repo} /> : (
            <ExperimentPane key={id} ref={paneTitleRef} repo={repo} id={id} item={item} items={q.data?.items} />
          )}
        </section>
      </main>
    </div>
  )
}
