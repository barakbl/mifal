import { LoaderCircleIcon } from 'lucide-react'
import type { MergeOutcomeKind } from '@/lib/api/types'

/** A spinner for a PR waiting on CI (still under reduced motion), nothing for the other outcomes. */
export function PendingSpinner({ outcome, className }: { outcome: MergeOutcomeKind; className?: string }) {
  if (outcome !== 'pending') return null
  return <LoaderCircleIcon className={`animate-spin motion-reduce:animate-none ${className ?? 'size-3'}`} aria-hidden />
}
