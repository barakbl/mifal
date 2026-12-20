import { useState, type ReactNode } from 'react'
import { CheckIcon, CopyIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import type { AgentRole } from '@/lib/api/types'
import { cn } from '@/lib/utils'

export async function copyText(text: string, what = 'Copied') {
  try {
    await navigator.clipboard.writeText(text)
    toast.success(what)
    return true
  } catch {
    toast.error('Could not copy to the clipboard')
    return false
  }
}

export function CopyButton({
  text, label = 'Copy', className, size = 'icon-xs', children,
}: { text: string | (() => string); label?: string; className?: string; size?: 'icon-xs' | 'icon-sm' | 'xs' | 'sm'; children?: ReactNode }) {
  const [done, setDone] = useState(false)
  const Icon = done ? CheckIcon : CopyIcon
  return (
    <Button
      type="button"
      variant="ghost"
      size={size}
      aria-label={label}
      title={label}
      className={cn('text-muted-foreground', className)}
      onClick={async (e) => {
        e.stopPropagation()
        const ok = await copyText(typeof text === 'function' ? text() : text)
        if (ok) {
          setDone(true)
          window.setTimeout(() => setDone(false), 1500)
        }
      }}
    >
      <Icon className={done ? 'text-status-ok-text' : undefined} />
      {children}
    </Button>
  )
}

export function Tip({ label, children }: { label: ReactNode; children: React.ReactElement }) {
  return (
    <Tooltip>
      <TooltipTrigger render={children} />
      <TooltipContent>{label}</TooltipContent>
    </Tooltip>
  )
}

const ROLE_STYLE: Record<AgentRole, string> = {
  planner: 'bg-node-end/12 text-foreground/80',
  coder: 'bg-node-agent/12 text-node-agent',
  reviewer: 'bg-node-join/12 text-node-join',
  explorer: 'bg-node-start/12 text-node-start',
  researcher: 'bg-node-research/12 text-node-research',
  repairer: 'bg-status-warn/15 text-status-warn-text',
  retro: 'bg-muted text-muted-foreground',
  checker: 'bg-muted text-muted-foreground',
  librarian: 'bg-muted text-muted-foreground',
  orchestrator: 'bg-muted text-muted-foreground',
  manager: 'bg-muted text-muted-foreground',
  challenger: 'bg-muted text-muted-foreground',
}
export function RoleChip({ role }: { role: AgentRole }) {
  return (
    <span className={cn('inline-flex h-[18px] items-center rounded-full px-1.5 text-[10.5px] font-medium capitalize', ROLE_STYLE[role])}>
      {role}
    </span>
  )
}

export function SectionLabel({ children, className }: { children: ReactNode; className?: string }) {
  return <h4 className={cn('text-[11px] font-medium tracking-wide text-muted-foreground uppercase', className)}>{children}</h4>
}

/** Scrollable mono block for logs, prompts, tool output. */
export function CodeBlock({ children, className, maxHeight = 'max-h-80' }: { children: string; className?: string; maxHeight?: string }) {
  return (
    <pre
      tabIndex={0}
      className={cn(
        'overflow-auto rounded-md bg-muted/70 px-3 py-2 font-mono text-[11.5px] leading-relaxed whitespace-pre text-foreground/90 ring-1 ring-foreground/5 outline-none focus-visible:ring-ring/50',
        maxHeight, className,
      )}
    >
      {children}
    </pre>
  )
}

export function prefersReducedMotion() {
  return typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
}

export function scrollToMerge() {
  document.getElementById('merge')?.scrollIntoView({ behavior: prefersReducedMotion() ? 'auto' : 'smooth', block: 'start' })
}

export function scrollToStep(stepId: string) {
  const el = document.getElementById(`step-${stepId}`)
  el?.scrollIntoView({ behavior: prefersReducedMotion() ? 'auto' : 'smooth', block: 'start' })
}
