// Mirrors server/src/mifal/schemas/ideas.py.

export type IdeaMaturity = 'spark' | 'shaping' | 'ready' | 'in_work' | 'closed'
export type IdeaStatus = 'active' | 'needs_you' | 'parked'
export type IdeaSource = 'page' | 'header' | 'cli' | 'telegram' | 'run' | 'claude' | 'surprise'

export interface IdeaNote {
  id: number
  text: string
  via: string
  created_at: string
}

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
}
