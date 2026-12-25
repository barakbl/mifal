// The one question when another author's ticket goes to Ready: who wrote it, and what it says. The text is shown as plain
// text, never as markup. Confirming repeats the call with the `text_sha` that was shown (lib/api/client/author.ts).
import { useSyncExternalStore } from 'react'
import { ConfirmSheet } from '@/components/confirm-sheet'
import { answerAuthorConfirm, currentAuthorConfirm, subscribeAuthorConfirm } from '@/lib/author-confirm'
import { authorNoteText } from './AuthorNote'

export function AuthorConfirm() {
  const pending = useSyncExternalStore(subscribeAuthorConfirm, currentAuthorConfirm)
  const tickets = pending?.tickets ?? []
  return (
    <ConfirmSheet
      open={!!pending}
      title={tickets.length > 1 ? `Start ${tickets.length} tickets written by others?` : 'Start a ticket written by someone else?'}
      description="An agent will read this text and work on it. Read it first. If it changes before a step starts, mifal asks you again."
      confirmLabel={tickets.length > 1 ? 'Start them' : 'Start it'} cancelLabel="Not now"
      testId="author-confirm" confirmTestId="author-confirm-yes" cancelTestId="author-confirm-no"
      onConfirm={() => answerAuthorConfirm(true)} onCancel={() => answerAuthorConfirm(false)}
    >
      <ul className="grid max-h-[40dvh] gap-2 overflow-y-auto" data-testid="author-confirm-list">
        {tickets.map((t) => (
          <li key={t.number} className="min-w-0 rounded-lg border bg-muted/40 p-3 text-sm">
            <p className="text-xs font-medium text-status-warn-text">{authorNoteText({ login: t.author, bot: t.bot })}</p>
            <p className="mt-1 font-medium break-words"><span className="font-mono text-xs text-muted-foreground">#{t.number}</span> {t.title}</p>
            {t.excerpt && <p className="mt-1 max-h-[30dvh] overflow-y-auto text-xs break-words whitespace-pre-wrap text-muted-foreground">{t.excerpt}</p>}
          </li>
        ))}
      </ul>
    </ConfirmSheet>
  )
}
