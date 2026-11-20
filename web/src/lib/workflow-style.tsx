// SHARED CONTRACT (phase 4, docs/workflows.md §3): icon + color of a workflow type.
import {
  Activity, Bell, BookOpen, Bot, ChartLine, Code, Database, FileText, FlaskConical, Gauge, GitPullRequest, Globe,
  Layers, Lock, MessageSquare, Package, Palette, Rocket, Search, Shield, Sparkles, Bug, Wrench, Zap,
  type LucideIcon,
} from 'lucide-react'
import type { WorkflowColor, WorkflowIcon, WorkflowType } from '@/lib/api/types'
import { cn } from '@/lib/utils'

export const WORKFLOW_ICON_COMPONENTS: Record<WorkflowIcon, LucideIcon> = {
  code: Code, gauge: Gauge, bug: Bug, shield: Shield, rocket: Rocket, 'book-open': BookOpen,
  'flask-conical': FlaskConical, 'chart-line': ChartLine, database: Database, globe: Globe, palette: Palette,
  wrench: Wrench, zap: Zap, 'file-text': FileText, 'message-square': MessageSquare, package: Package,
  'git-pull-request': GitPullRequest, bot: Bot, sparkles: Sparkles, layers: Layers, activity: Activity, bell: Bell,
  lock: Lock, search: Search,
}

/** Theme-aware classes per palette color: `fg` for the icon, `bg` for a soft chip/tile, `ring` for selection. */
export const WORKFLOW_COLOR_CLASSES: Record<WorkflowColor, { fg: string; bg: string; ring: string; dot: string }> = {
  slate: { fg: 'text-slate-600 dark:text-slate-300', bg: 'bg-slate-500/10', ring: 'ring-slate-500/40', dot: 'bg-slate-500' },
  blue: { fg: 'text-blue-600 dark:text-blue-400', bg: 'bg-blue-500/10', ring: 'ring-blue-500/40', dot: 'bg-blue-500' },
  green: { fg: 'text-green-600 dark:text-green-400', bg: 'bg-green-500/10', ring: 'ring-green-500/40', dot: 'bg-green-500' },
  amber: { fg: 'text-amber-600 dark:text-amber-400', bg: 'bg-amber-500/10', ring: 'ring-amber-500/40', dot: 'bg-amber-500' },
  red: { fg: 'text-red-600 dark:text-red-400', bg: 'bg-red-500/10', ring: 'ring-red-500/40', dot: 'bg-red-500' },
  violet: { fg: 'text-violet-600 dark:text-violet-400', bg: 'bg-violet-500/10', ring: 'ring-violet-500/40', dot: 'bg-violet-500' },
  pink: { fg: 'text-pink-600 dark:text-pink-400', bg: 'bg-pink-500/10', ring: 'ring-pink-500/40', dot: 'bg-pink-500' },
  teal: { fg: 'text-teal-600 dark:text-teal-400', bg: 'bg-teal-500/10', ring: 'ring-teal-500/40', dot: 'bg-teal-500' },
}

const FALLBACK: Pick<WorkflowType, 'icon' | 'color'> = { icon: 'layers', color: 'slate' }

/** The icon of a workflow type (unknown/deleted type → a neutral fallback), colored by the type. */
export function WorkflowTypeIcon({
  type, className, tile = false,
}: { type: Pick<WorkflowType, 'icon' | 'color'> | null | undefined; className?: string; tile?: boolean }) {
  const t = type ?? FALLBACK
  const Icon = WORKFLOW_ICON_COMPONENTS[t.icon] ?? Layers
  const c = WORKFLOW_COLOR_CLASSES[t.color] ?? WORKFLOW_COLOR_CLASSES.slate
  if (!tile) return <Icon aria-hidden className={cn('size-4 shrink-0', c.fg, className)} />
  return (
    <span aria-hidden className={cn('inline-flex size-7 shrink-0 items-center justify-center rounded-md', c.bg, className)}>
      <Icon className={cn('size-4', c.fg)} />
    </span>
  )
}
