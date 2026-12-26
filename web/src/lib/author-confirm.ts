// The question "Written by @name, not you. Read it, then confirm to start it." (docs/security.md). A move to Ready of
// another author's ticket answers 409 `author_confirm` once; the client asks here, then repeats the call with the
// `text_sha` that was shown. One dialog at a time (features/owner/AuthorConfirm).
import type { AuthorConfirmTicket, OkTexts } from '@/lib/api/types'

interface Pending { tickets: AuthorConfirmTicket[]; resolve: (ok: OkTexts) => void; reject: (e: Error) => void }

const queue: Pending[] = []
const listeners = new Set<() => void>()
const notify = () => listeners.forEach((l) => l())

export const subscribeAuthorConfirm = (fn: () => void) => {
  listeners.add(fn)
  return () => { listeners.delete(fn) }
}
export const currentAuthorConfirm = (): Pending | undefined => queue[0]

/** Ask the person; resolves with the `text_sha` of each ticket they read, rejects when they decline. */
export function askAuthorConfirm(tickets: AuthorConfirmTicket[]): Promise<OkTexts> {
  return new Promise<OkTexts>((resolve, reject) => {
    queue.push({ tickets, resolve, reject })
    notify()
  })
}

export function answerAuthorConfirm(yes: boolean) {
  const p = queue.shift()
  if (!p) return
  if (yes) p.resolve(Object.fromEntries(p.tickets.map((t) => [String(t.number), t.text_sha])))
  else p.reject(new Error('Not started: you did not confirm the text of the ticket.'))
  notify()
}
