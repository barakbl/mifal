import { CheckIcon, WifiOffIcon } from 'lucide-react'
import type { DailyConnection } from './useDailyStream'
import type { DailyStatus } from '@/lib/api/types'

const ENDED: Partial<Record<DailyStatus, string>> = {
  summarizing: 'The daily has ended. The summary is being written.',
  done: 'The daily has ended and is saved.',
  summary_failed: 'The daily has ended. The summary could not be written; the transcript is kept.',
  interrupted: 'The server stopped while this daily was open. The transcript is kept.',
}

/** The one line above the transcript: reconnecting, or the daily is over. Nothing while all is well. */
export function ConnectionBanner({ connection, status }: { connection: DailyConnection; status: DailyStatus }) {
  if (connection === 'reconnecting') {
    return (
      <div role="status" data-testid="daily-banner-reconnecting" className="flex items-center gap-2 border-b bg-warning/15 px-4 py-2 text-sm">
        <WifiOffIcon className="size-4 shrink-0" aria-hidden />
        <span><span className="font-medium">Disconnected.</span> Reconnecting… your messages and the transcript are kept.</span>
      </div>
    )
  }
  if (connection === 'failed') {
    return (
      <div role="alert" data-testid="daily-banner-failed" className="flex items-center gap-2 border-b bg-destructive/10 px-4 py-2 text-sm">
        <WifiOffIcon className="size-4 shrink-0" aria-hidden />
        <span><span className="font-medium">This daily can no longer be reached.</span> It may have been removed. Go back to Daily.</span>
      </div>
    )
  }
  if (connection === 'ended' || ENDED[status]) {
    return (
      <div role="status" data-testid="daily-banner-ended" className="flex items-center gap-2 border-b bg-muted px-4 py-2 text-sm">
        <CheckIcon className="size-4 shrink-0" aria-hidden />
        <span>{ENDED[status] ?? 'The daily has ended.'}</span>
      </div>
    )
  }
  return null
}
