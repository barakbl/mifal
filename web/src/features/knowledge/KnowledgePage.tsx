import { SiteHeader } from '@/components/site-header'
import { LoadError, PageHeader } from '@/features/settings/layout'
import { BrainReview } from './BrainReview'
import { ProfileCard } from './ProfileCard'
import { usePageTitle } from '@/hooks/use-page-title'
import { useOptionalRepoId } from '@/lib/repo'

export default function KnowledgePage() {
  usePageTitle(['Knowledge', useOptionalRepoId()])
  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto min-w-0 max-w-4xl px-4 py-8 sm:px-6 sm:py-10">
        <PageHeader title="Knowledge" description="How this repo runs, and what agents have learned about working in it." />
        <div className="grid min-w-0 grid-cols-[minmax(0,1fr)] gap-8 md:gap-10">
          <ProfileCard />
          <BrainReview
            renderError={(error, retry, retrying) => (
              <LoadError title="Couldn’t load the brain" error={error} onRetry={retry} retrying={retrying} testId="knowledge-error" />
            )}
          />
        </div>
      </main>
    </div>
  )
}
