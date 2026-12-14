import { SiteHeader } from '@/components/site-header'
import { usePageTitle } from '@/hooks/use-page-title'
import { PageHeader } from '@/features/settings/layout'
import { useNets } from './hooks'
import { NetNav } from './NetNav'

/** `coverage-gauges-page`: only the landmark for now; the gauges themselves come with the gauges ticket of the design umbrella #684. */
export default function GaugesPage() {
  usePageTitle(['Safety net'])
  const { data: nets } = useNets()
  const issue = nets?.find((n) => n.state !== 'failed' && n.state !== 'closed')?.issue
  return (
    <div className="min-h-dvh" data-screen="coverage-gauges-page">
      <SiteHeader />
      <main className="mx-auto max-w-3xl px-4 py-8 sm:px-6 sm:py-10">
        <NetNav issue={issue} />
        <PageHeader title="Safety net" description="Coverage gauges: surface, code reach and mutation score against their targets." />
        <p className="rounded-2xl border bg-card p-6 text-sm text-muted-foreground" data-testid="gauges-pending">
          The gauges appear after the first round of the safety net.
        </p>
      </main>
    </div>
  )
}
