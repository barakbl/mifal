import { cn } from '@/lib/utils'

/** Illustrative mini workflow graph: start → agent → check → end, with a fail loop. */
export function WorkflowGlyph({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 240 96" fill="none" aria-hidden="true" className={cn('h-24 w-60', className)}>
      <g strokeWidth="1.75" strokeLinecap="round">
        <path d="M34 48h32" className="stroke-edge-done" />
        <path d="M94 48h32" className="stroke-edge-done" />
        <path d="M154 48h14" className="stroke-edge-pass" />
        <path d="M168 48h6" className="stroke-edge-pass" />
        <path d="M140 62c0 22-46 22-46 8V62" className="stroke-edge-fail" strokeDasharray="3 4" />
      </g>
      <g>
        <rect x="8" y="34" width="26" height="28" rx="8" className="fill-card stroke-node-start" strokeWidth="1.75" />
        <circle cx="21" cy="48" r="4" className="fill-node-start" />
        <rect x="66" y="34" width="28" height="28" rx="8" className="fill-card stroke-node-agent" strokeWidth="1.75" />
        <circle cx="80" cy="48" r="4" className="fill-node-agent" />
        <rect x="126" y="34" width="28" height="28" rx="8" className="fill-card stroke-node-check" strokeWidth="1.75" />
        <circle cx="140" cy="48" r="4" className="fill-node-check" />
        <rect x="174" y="34" width="28" height="28" rx="8" className="fill-card stroke-node-end" strokeWidth="1.75" />
        <circle cx="188" cy="48" r="4" className="fill-node-end" />
      </g>
    </svg>
  )
}
