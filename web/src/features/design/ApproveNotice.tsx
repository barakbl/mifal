// What the Approve step says before its cards (#1410): the option was not reviewed yet (run the review first: it checks every
// screen and takes the screenshots), the screenshots are being taken, or there are none, or the review is running. Each part
// has the button that fixes it; Approve all says why it is off.
import { Loader2Icon, ScanEyeIcon, ImageIcon, TriangleAlertIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { DisabledReason } from '@/components/hint'
import { type ApproveNotice as Notice, startWhy } from './approveModel'
import { useStartReview, useTakeShots } from './hooks'
import { REVIEW_CAP_USD } from './versions'

export function RunReviewButton({ number, option, version, why, variant = 'default' }: {
  number: number; option: string; version: string; why: string | null; variant?: 'default' | 'outline'
}) {
  const start = useStartReview(number, option, version)
  const off = why ?? (start.isPending ? 'Starting the review…' : null)
  return (
    <DisabledReason reason={off}>
      <Button size="sm" variant={variant} className="max-md:h-11" data-testid="notice-run-review" disabled={off !== null} onClick={() => start.mutate()}>
        <ScanEyeIcon /> Run review · up to ${REVIEW_CAP_USD}
      </Button>
    </DisabledReason>
  )
}

export function TakeShotsButton({ number, option, version, why }: { number: number; option: string; version: string; why: string | null }) {
  const take = useTakeShots(number, option, version)
  const off = why ?? (take.isPending ? 'Starting…' : null)
  return (
    <DisabledReason reason={off}>
      <Button size="sm" variant="outline" className="max-md:h-11" data-testid="notice-take-shots" disabled={off !== null} onClick={() => take.mutate()}>
        <ImageIcon /> Take screenshots
      </Button>
    </DisabledReason>
  )
}

export function ApproveNotice({ number, option, version, label, notice, editable, lockedReason, paused, ticked, approveWhy, onApproveWithout }: {
  number: number; option: string
  /** the newest version: the review and the screenshots are of it */
  version: string
  /** "Option C" */
  label: string
  notice: Notice
  editable: boolean; lockedReason: string | null; paused: boolean
  /** how many screens Approve all would approve */
  ticked: number
  /** why Approve all (and so Approve without a review) is off */
  approveWhy: string | null
  onApproveWithout: () => void
}) {
  if (notice.reviewRunning) {
    return (
      <div role="status" data-testid="approve-notice" className="flex items-center gap-2.5 rounded-xl border border-brand/30 bg-brand/5 p-3 text-sm">
        <Loader2Icon className="size-4 shrink-0 animate-spin text-brand" aria-hidden />
        <p data-testid="notice-review-running" className="min-w-0 flex-1">The review is running. Approve all turns on when it ends.</p>
      </div>
    )
  }
  const why = startWhy(editable, lockedReason, paused)
  const shotsWhy = editable ? null : lockedReason
  return (
    <div data-testid="approve-notice" className="space-y-3 rounded-xl border border-status-warn/40 bg-status-warn/10 p-3 text-sm">
      {notice.unreviewed && (
        <div className="space-y-2">
          <p data-testid="notice-unreviewed" className="flex items-start gap-2 [overflow-wrap:anywhere]">
            <ScanEyeIcon className="mt-0.5 size-4 shrink-0" aria-hidden />
            <span>{label} was not reviewed yet. Run the review first: it checks every screen and takes the screenshots.</span>
          </p>
          {notice.reviewError && <p role="alert" data-testid="notice-review-error" className="break-words text-xs text-status-fail-text [overflow-wrap:anywhere]">The last review did not finish: {notice.reviewError}</p>}
          <div className="flex flex-wrap items-center gap-2">
            <RunReviewButton number={number} option={option} version={version} why={why} />
            <DisabledReason reason={approveWhy}>
              <Button size="sm" variant="ghost" className="max-md:h-11" data-testid="notice-approve-without" disabled={approveWhy !== null} onClick={onApproveWithout}>
                Approve without a review ({ticked})
              </Button>
            </DisabledReason>
          </div>
        </div>
      )}
      {notice.shots === 'taking' && (
        <p role="status" data-testid="notice-shots-taking" className="flex items-center gap-2">
          <Loader2Icon className="size-4 shrink-0 animate-spin text-brand" aria-hidden /> Taking the screenshots, about a minute. Approve all turns on when they are there.
        </p>
      )}
      {notice.shots === 'missing' && (
        <div className="space-y-2">
          <p data-testid="notice-shots-missing" className="flex items-start gap-2 [overflow-wrap:anywhere]">
            <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden /> <span className="min-w-0">{notice.shotsReason}</span>
          </p>
          <div className="flex flex-wrap items-center gap-2">
            {!notice.unreviewed && <RunReviewButton number={number} option={option} version={version} why={why} />}
            <TakeShotsButton number={number} option={option} version={version} why={shotsWhy} />
          </div>
        </div>
      )}
    </div>
  )
}
