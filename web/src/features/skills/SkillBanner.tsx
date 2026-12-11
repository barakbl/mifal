import { Hint } from '@/components/hint'
import { XIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { SkillIcon } from './SkillIcon'

/** The sticky skill of a chat: "‹label› · End". The chat stays stateless, so ending only clears the client's state. */
export function SkillBanner({ label, icon, onEnd, disabled, className }: { label: string; icon?: string; onEnd: () => void; disabled?: boolean; className?: string }) {
  return (
    <div
      role="status" data-testid="skill-banner"
      className={cn('flex items-center gap-2 rounded-lg border border-primary/30 bg-primary/5 px-3 py-1.5 text-sm', className)}
    >
      <SkillIcon name={icon ?? 'sparkles'} className="text-primary" />
      <Hint text={label}><span className="min-w-0 truncate font-medium">{label}</span></Hint>
      <span aria-hidden className="text-muted-foreground">·</span>
      <Button type="button" variant="ghost" size="xs" onClick={onEnd} disabled={disabled} data-testid="skill-end" className="ml-auto max-md:min-h-11">
        <XIcon /> End
      </Button>
    </div>
  )
}
