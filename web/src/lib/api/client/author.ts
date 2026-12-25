// A call that may start another author's ticket (move to Ready, "Save & Ready", bulk Ready): the server answers 409
// `author_confirm` with what the person must read. Ask once, then send the same call with `ok_texts`. A text that changed
// while the question was open is asked again (at most three times).
import type { AuthorConfirmTicket, OkTexts } from '../types'
import { askAuthorConfirm } from '@/lib/author-confirm'
import { HttpError } from './http'

export function authorTickets(e: unknown): AuthorConfirmTicket[] | null {
  if (!(e instanceof HttpError) || e.status !== 409) return null
  const body = e.body as { reason?: string; tickets?: AuthorConfirmTicket[] } | undefined
  return body?.reason === 'author_confirm' && Array.isArray(body.tickets) && body.tickets.length > 0 ? body.tickets : null
}

export async function withAuthorConfirm<B extends { ok_texts?: OkTexts }, T>(body: B, send: (b: B) => Promise<T>): Promise<T> {
  let current = body
  for (let round = 0; ; round++) {
    try {
      return await send(current)
    } catch (e) {
      const tickets = authorTickets(e)
      if (!tickets || round >= 3) throw e
      const ok = await askAuthorConfirm(tickets)
      current = { ...current, ok_texts: { ...current.ok_texts, ...ok } }
    }
  }
}
