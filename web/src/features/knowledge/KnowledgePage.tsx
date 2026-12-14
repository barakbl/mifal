import { SiteHeader } from '@/components/site-header'
import { LoadError, PageHeader } from '@/features/settings/layout'
import { useSearchParams } from 'react-router'
import { BrainReview } from './BrainReview'
import { BrainMapView } from './map/BrainMap'
import { ProfileCard } from './ProfileCard'
import { Segmented } from './Segmented'
import { usePageTitle } from '@/hooks/use-page-title'
import { useOptionalRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'

type View = 'notes' | 'map'

export default function KnowledgePage() {
  usePageTitle(['Knowledge', useOptionalRepoId()])
  const [params, setParams] = useSearchParams()
  const view: View = params.get('view') === 'map' ? 'map' : 'notes'
  const setView = (v: View) => setParams((p) => {
    const next = new URLSearchParams(p)
    if (v === 'map') next.set('view', 'map')
    else next.delete('view')
    return next
  }, { replace: true })
  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className={cn('mx-auto min-w-0 px-4 py-8 sm:px-6 sm:py-10', view === 'map' ? 'max-w-[96rem]' : 'max-w-4xl')}>
        <PageHeader title="Knowledge" description="How this repo runs, and what agents have learned about working in it." />
        <Segmented
          value={view}
          onChange={setView}
          label="Knowledge view"
          testId="knowledge-view"
          className="mb-6"
          options={[{ value: 'notes', label: 'Notes' }, { value: 'map', label: 'Map' }]}
        />
        {view === 'map' ? <BrainMapView /> : (
          <div className="grid min-w-0 grid-cols-[minmax(0,1fr)] gap-8 md:gap-10">
            <ProfileCard />
            <BrainReview
              renderError={(error, retry, retrying) => (
                <LoadError title="Couldn’t load the brain" error={error} onRetry={retry} retrying={retrying} testId="knowledge-error" />
              )}
            />
          </div>
        )}
      </main>
    </div>
  )
}
