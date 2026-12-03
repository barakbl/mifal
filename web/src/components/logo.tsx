import { cn } from '@/lib/utils'

/** Small mark: three linked nodes with a return loop — a workflow graph in miniature. */
export function LogoMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" aria-hidden="true" className={cn('size-5', className)}>
      <rect x="1" y="1" width="22" height="22" rx="6.5" className="fill-foreground" />
      <path
        d="M6.5 15.5h4.2c1 0 1.8-.8 1.8-1.8V10.3c0-1 .8-1.8 1.8-1.8h3.2"
        className="stroke-background"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
      <circle cx="6.5" cy="15.5" r="1.7" className="fill-background" />
      <circle cx="17.5" cy="8.5" r="2.1" className="fill-brand" />
    </svg>
  )
}

export function Logo({ className }: { className?: string }) {
  return (
    <span className={cn('inline-flex items-center gap-2 select-none', className)}>
      <LogoMark />
      <span className="font-mono text-[15px] leading-none font-semibold tracking-tight">mifal</span>
    </span>
  )
}
