import { SiteHeader } from '@/components/site-header'
import { LoadError, PageHeader } from '@/features/settings/layout'
import { useSearchParams } from 'react-router'
import { BrainHistory } from './BrainHistory'
import { BrainReview } from './BrainReview'
import { BrainMapView } from './map/BrainMap'
import type { KnowledgeView } from './map/MapToolbar'
import { ImpactView } from './ImpactView'
import { ProfileCard } from './ProfileCard'
import { RetiredByChallenger } from './RetiredByChallenger'
import { Segmented } from './Segmented'
import { usePageTitle } from '@/hooks/use-page-title'
import { useOptionalRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'

type View = KnowledgeView

export default function KnowledgePage() {
  usePageTitle(['Knowledge', useOptionalRepoId()])
  const [params, setParams] = useSearchParams()
  const raw = params.get('view')
  const view: View = raw === 'map' || raw === 'impact' ? raw : 'notes'
  const setView = (v: View) => setParams((p) => {
    const next = new URLSearchParams(p)
    if (v !== 'notes') next.set('view', v)
    else next.delete('view')
    return next
  }, { replace: true })
  if (raw === 'history') {
    // the rows behind a number of the dashboard's Brain section (#1357): its own page, with a way back
    return (
      <div className="min-h-dvh">
        <SiteHeader />
        <main className="mx-auto min-w-0 max-w-4xl px-4 py-8 sm:px-6 sm:py-10"><BrainHistory params={params} /></main>
      </div>
    )
  }
  if (view === 'map') {
    // the map fills the window under one toolbar; on a phone it ends above the tab bar
    return (
      <div className="flex h-[calc(100dvh-var(--banner-h,0px))] flex-col overflow-hidden max-md:h-[calc(100dvh-var(--banner-h,0px)-3.5rem-var(--safe-bottom))]">
        <div className="max-md:hidden"><SiteHeader /></div>
        <main className="min-h-0 min-w-0 flex-1"><BrainMapView view={view} onView={setView} /></main>
      </div>
    )
  }
  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className={cn('mx-auto min-w-0 px-4 py-8 sm:px-6 sm:py-10', 'max-w-4xl')}>
        <PageHeader title="Knowledge" description="How this repo runs, and what agents have learned about working in it." />
        <Segmented
          value={view}
          onChange={setView}
          label="Knowledge view"
          testId="knowledge-view"
          className="mb-6"
          options={[{ value: 'notes', label: 'Notes' }, { value: 'map', label: 'Map' }, { value: 'impact', label: 'Impact' }]}
        />
        {view === 'impact' ? <ImpactView /> : (
          <div className="grid min-w-0 grid-cols-[minmax(0,1fr)] gap-8 md:gap-10 md:pointer-coarse:gap-6">
            <ProfileCard />
            <BrainReview
              renderError={(error, retry, retrying) => (
                <LoadError title="Couldn’t load the brain" error={error} onRetry={retry} retrying={retrying} testId="knowledge-error" />
              )}
            />
            <RetiredByChallenger />
          </div>
        )}
      </main>
    </div>
  )
}
