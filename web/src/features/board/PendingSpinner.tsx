import { LoaderCircleIcon } from 'lucide-react'

/** A spinner for something that is running: a PR waiting on CI, a conflict being resolved or a merge step in progress (still under reduced motion). */
export function PendingSpinner({ className }: { className?: string }) {
  return <LoaderCircleIcon className={`animate-spin motion-reduce:animate-none ${className ?? 'size-3'}`} aria-hidden />
}
