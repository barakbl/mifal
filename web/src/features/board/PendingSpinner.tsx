import { LoaderCircleIcon } from 'lucide-react'
import type { MergeOutcomeKind } from '@/lib/api/types'

/** A spinner for a PR waiting on CI or a conflict being resolved (still under reduced motion), nothing for the other outcomes. */
export function PendingSpinner({ outcome, className }: { outcome: MergeOutcomeKind; className?: string }) {
  if (outcome !== 'pending' && outcome !== 'resolving') return null
  return <LoaderCircleIcon className={`animate-spin motion-reduce:animate-none ${className ?? 'size-3'}`} aria-hidden />
}
