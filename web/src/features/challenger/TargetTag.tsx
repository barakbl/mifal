import { AlignLeftIcon, BrainIcon, SettingsIcon, UserIcon, type LucideIcon } from 'lucide-react'
import type { ChallengeTarget } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { TARGET_LABEL } from './lib'

export const TARGET_ICON: Record<ChallengeTarget, LucideIcon> = { brain: BrainIcon, run: AlignLeftIcon, setup: SettingsIcon, owner: UserIcon }

/** The target of a card: its icon and name; an owner card says "You" and "about you" (#1312 D7). */
export function TargetTag({ target, className }: { target: ChallengeTarget; className?: string }) {
  const Icon = TARGET_ICON[target]
  return (
    <span className={cn('inline-flex min-w-0 items-center gap-1.5 text-xs font-medium text-muted-foreground', className)} data-testid="card-target">
      <Icon className="size-3.5 shrink-0" aria-hidden />
      <span className="text-foreground/80">{TARGET_LABEL[target]}</span>
      {target === 'owner' && <span className="font-normal">· about you</span>}
    </span>
  )
}
