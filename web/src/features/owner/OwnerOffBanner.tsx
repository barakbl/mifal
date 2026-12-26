// A normal installation never shows this: it appears only when the owner key is turned off (MIFAL_OWNER_KEY=off, for test
// environments), because then every program on this computer can pass a gate.
import { useQuery } from '@tanstack/react-query'
import { TriangleAlertIcon } from 'lucide-react'
import { api, qk } from '@/lib/api/client'

export function OwnerOffBanner() {
  const { data } = useQuery({ queryKey: qk.owner, queryFn: api.getOwner, staleTime: 60_000, retry: false })
  if (data?.state !== 'off') return null
  return (
    <div role="status" data-testid="owner-off-banner" className="border-b bg-status-warn/10 px-4 py-2 pt-[calc(0.5rem+var(--safe-top))] text-sm sm:px-6">
      <p className="mx-auto flex max-w-6xl items-start gap-2">
        <TriangleAlertIcon className="mt-0.5 size-4 shrink-0 text-status-warn-text" aria-hidden />
        <span className="min-w-0 break-words">The owner key is turned off (<code>MIFAL_OWNER_KEY=off</code>): any program on this computer can start, approve and merge. Only use this for tests.</span>
      </p>
    </div>
  )
}
