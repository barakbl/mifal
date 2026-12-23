// Mirrors server/src/mifal/schemas/ideas.py.

import type { BoardOp } from './chat'

export type IdeaMaturity = 'spark' | 'shaping' | 'ready' | 'in_work' | 'closed'
export type IdeaStatus = 'active' | 'needs_you' | 'parked'
export type IdeaSource = 'page' | 'header' | 'cli' | 'telegram' | 'run' | 'claude' | 'surprise'

export interface IdeaNote {
  id: number
  text: string
  via: string
  created_at: string
}

export type IdeaLinkKind = 'url' | 'ticket' | 'brain' | 'idea'
export type TicketState = 'open' | 'closed' | 'merged'

export interface IdeaFile { id: number; name: string; mime: string; size: number; is_image: boolean; created_at: string }
export interface IdeaLink { id: number; kind: IdeaLinkKind; target: string; label: string }
export interface BriefVersion { version: number; text: string; by: string; created_at: string }
export interface SketchView { scene: Record<string, unknown>[]; has_png: boolean; drawing: boolean; ops_id: number; ops: BoardOp[] }

export type IdeaTicketStep = 'ticket' | 'queued' | 'running' | 'pr' | 'merged'
export interface IdeaTicket { number: number; title: string; state: TicketState | null; column: string; board: string; step: IdeaTicketStep; pr_number: number | null }

export interface Idea {
  id: number
  title: string
  maturity: IdeaMaturity
  status: IdeaStatus
  tags: string[]
  source_kind: IdeaSource
  source_detail: string
  brief: string
  brief_versions: number
  notes: IdeaNote[]
  ticket_number: number | null
  closed_reason: string | null
  ready_suggested: boolean
  ticket_numbers?: number[]
  ticket_state?: TicketState | null
  ticket_closed_unmerged?: boolean
  total_cost_usd?: number
  cost_by_kind?: Record<string, number>
  files?: IdeaFile[]
  links?: IdeaLink[]
  has_sketch?: boolean
  file_count?: number
  image_count?: number
  ticket_column?: string | null
  ticket_board?: string | null
  tickets?: IdeaTicket[]
  created_at: string
  updated_at: string
}

export interface IdeaList {
  ideas: Idea[]
  starter_tags: string[]
}

export interface NewIdea {
  text: string
  tags?: string[]
  source_kind?: IdeaSource
  source_detail?: string
}

export interface IdeaCreated {
  idea: Idea
  suggested_tags: string[]
}

export interface IdeaPatch {
  maturity?: IdeaMaturity
  status?: IdeaStatus
  tags?: string[]
  title?: string
  ticket_number?: number | null
  closed_reason?: string | null
}

// Move to Triage (server/src/mifal/schemas/idea_triage.py)
export type IdeaQuestionChoice = 'answer' | 'ask' | 'coder' | 'drop'
export interface IdeaTriageTicket { title: string; body: string; tags: string[]; blocked_by: number[] }
export interface IdeaTriageQuestion { text: string; choice: IdeaQuestionChoice; answer: string; constraint: string; ticket: number }
export interface IdeaTriageImage { file_id: number; name: string }
export interface IdeaTriagePreview {
  one: IdeaTriageTicket
  several: IdeaTriageTicket[]
  split_error: string
  questions: IdeaTriageQuestion[]
  images: IdeaTriageImage[]
  cost_usd: number
}
export interface IdeaTriageRequest { mode: 'one' | 'several'; tickets: IdeaTriageTicket[]; questions: IdeaTriageQuestion[]; idea_url: string; umbrella_title?: string }
export interface IdeaTriagedTicket { number: number; title: string; url: string; tags: string[] }
export interface IdeaTriageResult { tickets: IdeaTriagedTicket[]; umbrella: number | null; warnings: string[] }
