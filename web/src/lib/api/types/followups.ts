import type { ChatQuestion, ChatSkillRef, DraftChatMessage } from './chat'

export type FollowUpStatus = 'pending' | 'closed' | 'ticket'
/** A reviewer's non-blocking "nice to fix" item; its run page is `/r/<repo>/runs/<run_ticket>/<run_seq>`. */
export interface FollowUp {
  id: number; summary: string; detail: string; reviewer: string
  run_ticket: string; run_seq: number; step_id: string
  status: FollowUpStatus; ticket_number: number | null; ticket_url: string | null; created_at: string
  /** The rank: set by the reviewer or by the one-time backfill; null while unranked. */
  impact: FollowUpImpact | null; effort: FollowUpEffort | null; category: string | null
  file: string | null; line: number | null; pr_number: number | null
  workflow_id: string | null; ranked_by: 'reviewer' | 'backfill' | null
  /** The issue number rows grouped into one ticket share. */
  group_ticket: number | null
  /** The source issue's title, the PR page and `file:line` at the PR's head; null when unknown. */
  ticket_title?: string | null; pr_url?: string | null; file_url?: string | null
  /** How many runs reported this same finding (1 = once). */
  seen?: number
  /** Triage closed it: "file removed" | "code changed since". */
  closed_reason?: string | null
  /** When triage closed it (ISO); only set on triaged rows. */
  closed_at?: string | null
}
/** What follow-up triage did in the last 7 days, and the high-impact items still pending. */
export interface TriageSummary { duplicates_merged: number; closed_removed: number; closed_changed: number; cleanup_tickets: number; high_pending: number }
export type FollowUpImpact = 'high' | 'medium' | 'low'
export type FollowUpEffort = 'S' | 'M' | 'L'
export interface FollowUpFilters { impact?: FollowUpImpact; reviewer?: string; category?: string; sort?: 'rank' | 'newest' }
/** `workflow` default: the item's own workflow, else the repo's default; `start` puts the issue in Ready. */
export interface CreateFollowUpTicketRequest { workflow?: string | null; start?: boolean }
export interface FollowUpsTicketRequest { ids: number[]; title: string; body: string; workflow?: string | null }
export interface FixedFollowUp { id: number; reason: string }
export interface LinkFollowUpsRequest { ids: number[]; issue_number: number; issue_url?: string | null }
/** The skill a chat turn runs: the client resends it on every turn while the skill stays loaded. */
export interface FollowUpsChatRequest { messages: DraftChatMessage[]; skill?: ChatSkillRef }
export interface FollowUpPick {
  title: string
  why: string
  impact: string
  effort: string
  files: string[]
  source_ids: number[]
  /** the drafted ticket: the text Preview shows and Create sends */
  draft: { title: string; body: string }
}
export interface FollowUpFixed { id: number; summary: string; reason: string }
export interface FollowUpsChatResponse { reply: string; picks: FollowUpPick[]; already_fixed: FollowUpFixed[]; questions?: ChatQuestion[] }
