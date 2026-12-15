// The per-screen review badge (#948): reviewed, changed since the last review, or clean. The titles are the design's words.
import { CheckIcon, EyeIcon, RefreshCwIcon } from 'lucide-react'
import { Hint } from '@/components/hint'
import { Badge } from '@/components/ui/badge'
import type { ReviewBadgeName } from '@/lib/api/types'
import { cn } from '@/lib/utils'

const BADGE: Record<ReviewBadgeName, { text: string; title: string; tone: string; icon: typeof EyeIcon }> = {
  reviewed: { text: 'Reviewed', title: 'Reviewed: the last review looked at this screen and nothing changed since', tone: 'text-brand', icon: EyeIcon },
  changed: {
    text: 'Changed since review', title: 'Changed since the last review: the next automatic review will look at it again',
    tone: 'text-status-warn-text', icon: RefreshCwIcon,
  },
  clean: { text: 'Clean', title: 'Clean: the review found nothing to change here', tone: 'text-status-ok-text', icon: CheckIcon },
}

export function ReviewBadge({ review, className }: { review: ReviewBadgeName | null | undefined; className?: string }) {
  if (!review) return null
  const b = BADGE[review]
  const Icon = b.icon
  return (
    <Hint text={b.title}>
      <Badge variant="outline" data-testid="review-badge" data-review={review} className={cn('gap-1', b.tone, className)}>
        <Icon aria-hidden /> {b.text}
      </Badge>
    </Hint>
  )
}
