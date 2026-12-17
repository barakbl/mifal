import {
  BookOpenIcon, BugIcon, BrainIcon, ClipboardListIcon, CodeIcon, DatabaseIcon, FileTextIcon, FlameIcon, GitBranchIcon,
  GlobeIcon, ImageIcon, ListChecksIcon, MessageSquareIcon, PenToolIcon, RocketIcon, ScaleIcon, SearchIcon, ShieldIcon,
  SparklesIcon, TerminalIcon, WrenchIcon, ZapIcon, type LucideIcon,
} from 'lucide-react'
import { cn } from '@/lib/utils'

/** The lucide icons a skill can carry (the summary picks a kebab-case name); anything else falls back to sparkles. */
export const SKILL_ICONS: Record<string, LucideIcon> = {
  sparkles: SparklesIcon, flame: FlameIcon, 'file-text': FileTextIcon, search: SearchIcon, wrench: WrenchIcon,
  terminal: TerminalIcon, globe: GlobeIcon, code: CodeIcon, 'book-open': BookOpenIcon, 'pen-tool': PenToolIcon,
  database: DatabaseIcon, bug: BugIcon, rocket: RocketIcon, shield: ShieldIcon, 'message-square': MessageSquareIcon,
  'list-checks': ListChecksIcon, 'clipboard-list': ClipboardListIcon, image: ImageIcon, 'git-branch': GitBranchIcon,
  zap: ZapIcon, brain: BrainIcon, scale: ScaleIcon,
}

export function SkillIcon({ name, className }: { name: string; className?: string }) {
  const Icon = SKILL_ICONS[name] ?? SparklesIcon
  return <Icon aria-hidden className={cn('size-4', className)} />
}
