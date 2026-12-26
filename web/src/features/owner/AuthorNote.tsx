// "Written by @name, not you" (docs/security.md): shown where a ticket of another author appears (the card, Triage, the
// sheet and the move to Ready). A bot is named as a bot. Nothing is shown for the owner's own tickets.
import { BotIcon, UserRoundIcon } from 'lucide-react'
import type { WrittenBy } from '@/lib/api/types'
import { cn } from '@/lib/utils'

export const authorNoteText = (w: WrittenBy) => (w.bot ? `Written by the bot @${w.login}, not you` : `Written by @${w.login}, not you`)

export function AuthorNote({ writtenBy, className }: { writtenBy: WrittenBy | null | undefined; className?: string }) {
  if (!writtenBy) return null
  const Icon = writtenBy.bot ? BotIcon : UserRoundIcon
  return (
    <p data-testid="author-note" className={cn('flex min-w-0 items-start gap-1.5 text-xs font-medium text-status-warn-text', className)}>
      <Icon className="mt-px size-3.5 shrink-0" aria-hidden />
      <span className="min-w-0 break-words">{authorNoteText(writtenBy)}</span>
    </p>
  )
}
