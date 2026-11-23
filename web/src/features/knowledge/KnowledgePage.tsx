import { SiteHeader } from '@/components/site-header'
import { LoadError, PageHeader } from '@/features/settings/layout'
import { BrainReview } from './BrainReview'
import { ProfileCard } from './ProfileCard'

export default function KnowledgePage() {
  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto max-w-4xl px-4 py-8 sm:px-6 sm:py-10">
        <PageHeader title="Knowledge" description="How this repo runs, and what agents have learned about working in it." />
        <div className="grid gap-8 md:gap-10">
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
