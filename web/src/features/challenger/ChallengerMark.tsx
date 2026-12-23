import type { SVGProps } from 'react'
import { cn } from '@/lib/utils'

/**
 * The one sign of the Challenger (#1312 D1): a diamond with "?" in it, the `mark` of the design's demo. It takes the place of the
 * scales in the menu, on buttons and next to titles. Drawn like a lucide icon so it sizes and colors the same way.
 */
export function ChallengerMark({ className, ...rest }: SVGProps<SVGSVGElement>) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
      strokeLinecap="round" strokeLinejoin="round" data-testid="challenger-mark" className={cn('size-4 shrink-0', className)} {...rest}
    >
      <path d="M12 2.5 21.5 12 12 21.5 2.5 12z" />
      <path d="M9.8 9.6a2.3 2.3 0 0 1 4.4.9c0 1.6-2.2 2-2.2 3.3" />
      <path d="M12 16.6h.01" />
    </svg>
  )
}

/** The sign on a tinted tile, next to a page or panel title. */
export function MarkTile({ className, size = 'md' }: { className?: string; size?: 'sm' | 'md' }) {
  return (
    <span className={cn('inline-flex shrink-0 items-center justify-center rounded-lg bg-brand/10 text-brand', size === 'md' ? 'size-10' : 'size-8', className)}>
      <ChallengerMark className={size === 'md' ? 'size-5' : 'size-4'} aria-hidden />
    </span>
  )
}
