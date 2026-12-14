import { Hint } from '@/components/hint'
import { ChevronRightIcon, GitBranchIcon, HardDriveIcon, LockIcon, TriangleAlertIcon } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import type { Skill, SkillUpdateStatus } from '@/lib/api/types'
import { SkillIcon } from './SkillIcon'

/** "owner/repo/path", the folder on this machine, or "Built in". */
export function sourceText(s: Pick<Skill, 'source_kind' | 'source'>): string {
  if (s.source_kind === 'builtin') return 'Built in'
  if (s.source_kind === 'github') return [s.source.repo, s.source.path].filter(Boolean).join('/')
  return s.source.path ?? 'This machine'
}

export function SourceBadge({ skill }: { skill: Pick<Skill, 'source_kind' | 'source'> }) {
  const Icon = skill.source_kind === 'github' ? GitBranchIcon : skill.source_kind === 'builtin' ? LockIcon : HardDriveIcon
  const text = sourceText(skill)
  return (
    <Hint text={text}><span className="inline-flex min-w-0 items-center gap-1 text-xs text-muted-foreground">
      <Icon aria-hidden className="size-3 shrink-0" />
      <span className="truncate">{skill.source_kind === 'github' ? text : skill.source_kind === 'builtin' ? 'Built in' : 'This machine'}</span>
    </span></Hint>
  )
}

export function RiskBadges({ risks, max = 3 }: { risks: string[]; max?: number }) {
  if (risks.length === 0) return null
  return (
    <>
      {risks.slice(0, max).map((r) => (
        <Badge key={r} variant="outline" data-testid="skill-risk" className="max-w-full gap-1 border-status-warn/40 text-status-warn-text">
          <TriangleAlertIcon aria-hidden className="size-3 shrink-0" />
          <span className="truncate">{r}</span>
        </Badge>
      ))}
      {risks.length > max && <Hint text={risks.slice(max).join(', ')}><Badge variant="outline">+{risks.length - max}</Badge></Hint>}
    </>
  )
}

/** `updates`: the last manual update check per skill id (empty while the skill_updates setting is off). */
/** `onReview`: opens the skill straight on its update review (the "Update available" badge). */
export function SkillList({ skills, onOpen, onReview, updates = {}, updatesOn = false }: { skills: Skill[]; onOpen: (id: string) => void; onReview?: (id: string) => void; updates?: Record<string, SkillUpdateStatus>; updatesOn?: boolean }) {
  return (
    <ul className="space-y-2" data-testid="skill-list">
      {skills.map((s) => (
        <li key={s.id} className="rounded-xl border bg-card transition-colors focus-within:ring-3 focus-within:ring-ring/50">
          <button
            type="button"
            data-testid="skill-row"
            onClick={() => onOpen(s.id)}
            className="flex w-full items-start gap-3 rounded-xl p-4 text-left outline-none transition-colors hover:bg-muted/50 max-md:min-h-11"
          >
            <span className="mt-0.5 grid size-9 shrink-0 place-items-center rounded-lg bg-muted text-foreground">
              <SkillIcon name={s.icon} className="size-5" />
            </span>
            <span className="min-w-0 flex-1">
              <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <span className="font-medium break-words">{s.label}</span>
                <Badge variant="secondary" data-testid="skill-version">{s.builtin ? 'Built in' : `v${s.current_version}`}</Badge>
                {s.active
                  ? <Badge variant="outline" data-testid="skill-active" className="border-status-ok/40 text-status-ok-text">Active</Badge>
                  : <Badge variant="outline" data-testid="skill-inactive" className="text-muted-foreground">Inactive</Badge>}
                {updates[s.id]?.status === 'available' && <Badge data-testid="skill-update-available">Update available</Badge>}
                {updates[s.id]?.status === 'error' && <Hint focusable={false} text={updates[s.id]?.error ?? undefined}><Badge variant="outline" data-testid="skill-update-error" className="border-status-warn/40 text-status-warn-text">Check failed</Badge></Hint>}
                {updatesOn && s.approved_version != null && !s.builtin && s.approved_version !== s.current_version && <Badge variant="outline" data-testid="skill-needs-approval">Needs approval</Badge>}
              </span>
              {s.purpose && <span className="mt-1 line-clamp-2 block text-sm text-muted-foreground">{s.purpose}</span>}
              <span className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1.5">
                <SourceBadge skill={s} />
                <RiskBadges risks={s.risks} />
              </span>
            </span>
            <ChevronRightIcon aria-hidden className="mt-2 size-4 shrink-0 text-muted-foreground" />
          </button>
          {onReview && updates[s.id]?.status === 'available' && (
            <div className="px-4 pb-3 pl-16">
              <Button type="button" size="sm" variant="outline" className="max-md:h-11" data-testid="skill-list-review" aria-label={`Review update for ${s.label}`} onClick={() => onReview(s.id)}>
                Review update
              </Button>
            </div>
          )}
        </li>
      ))}
    </ul>
  )
}
