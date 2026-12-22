import { Link } from 'react-router'
import { Badge } from '@/components/ui/badge'
import type { SkillChatType } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { useSkillRules } from './hooks'
import { resolveState } from './resolve'

/** "TL;DR on" in a chat where the TL;DR skill is on: replies end with a summary, and the chip links to where to turn it off.
 * Nothing while the rules load, when they fail, or when it is off. (`GET /skills/active` hides this skill, so it is worked out from the rules.) */
export function TldrChip({ repo, chat, className }: { repo: string; chat: SkillChatType; className?: string }) {
  const rules = useSkillRules()
  if (!rules.data || resolveState(rules.data, 'tldr', { repo, chat }).state !== 'on') return null
  return (
    <div className={cn('flex', className)}>
      <Badge variant="secondary" render={<Link to={`/skills?repo=${encodeURIComponent(repo)}`} target="_blank" rel="noopener" />} data-testid="tldr-chip" className="max-md:h-11 max-md:px-3 max-md:text-sm" aria-label="TL;DR on. Replies end with a TL;DR. Open Skills to turn it off. Opens in a new tab.">
        TL;DR on
      </Badge>
    </div>
  )
}
