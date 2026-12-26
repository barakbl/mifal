/** `GET /api/owner`: whether this caller is connected as the owner (docs/security.md) */
/** Another author than the owner wrote the ticket (docs/security.md): "Written by @login, not you" */
export interface WrittenBy { login: string; bot: boolean }

/** One ticket of a 409 `author_confirm`: what the person reads before it starts */
export interface AuthorConfirmTicket { number: number; title: string; author: string; bot: boolean; text_sha: string; excerpt: string }

/** ticket number -> the `text_sha` that was shown (the answer to an `author_confirm`) */
export type OkTexts = Record<string, string>

export interface OwnerState {
  state: 'connected' | 'not_connected' | 'off'
  via: 'browser' | 'tailscale' | 'cli' | null
  /** where a browser on the computer that runs mifal connects */
  local_url: string
}
