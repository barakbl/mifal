import { SiteHeader } from '@/components/site-header'
import { Skeleton } from '@/components/ui/skeleton'
import { useFeature } from '@/features/toggles/useFeature'
import GroupedFollowUps from './GroupedFollowUps'
import { WithFollowUpsChat } from './FollowUpsChat'
import LegacyFollowUps from './LegacyFollowUps'
import { usePageTitle } from '@/hooks/use-page-title'
import { useOptionalRepoId } from '@/lib/repo'

/** The Follow-ups page. The grouped page is behind mifal's toggle `mifal-156-followups-grouped` and the chat panel
 *  behind `mifal-157-followups-chat` (the Toggles page, "mifal (this server)"); off, still loading, or when the
 *  toggles cannot be read, it is the flat list. */
export default function FollowUpsPage() {
  usePageTitle(['Follow-ups', useOptionalRepoId()])
  const grouped = useFeature('mifal-156-followups-grouped')
  const chat = useFeature('mifal-157-followups-chat') === true
  if (grouped === null) {
    return (
      <div className="min-h-dvh">
        <SiteHeader />
        <main className="mx-auto max-w-4xl px-4 py-8 max-md:pb-[calc(9rem+env(safe-area-inset-bottom))] sm:px-6 sm:py-10">
          <div className="space-y-2" aria-busy="true" aria-label="Loading follow-ups">
            {[0, 1, 2].map((i) => <Skeleton key={i} className="h-24 w-full rounded-xl" />)}
          </div>
        </main>
      </div>
    )
  }
  const page = grouped ? <GroupedFollowUps /> : <LegacyFollowUps />
  return chat ? <WithFollowUpsChat>{page}</WithFollowUpsChat> : page
}
