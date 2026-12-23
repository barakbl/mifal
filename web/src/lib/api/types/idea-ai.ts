// Mirrors server/src/mifal/schemas/idea_ai.py: the AI tools of an idea (Grill me, Review, Chat, Ask).

import type { GrillAnswer, GrillQuestion, GrillRound } from './grill'

export type GrillDepth = 'quick' | 'normal' | 'deep'

export interface AiEstimates {
  grill_quick: number
  grill_normal: number
  grill_deep: number
  review: number
  chat: number
  ask: number
  questions: Record<string, number>
}

export interface IdeaGrillQuestionsRes {
  questions: GrillQuestion[]
  round: number
  done: boolean
  reason?: 'frontier_empty' | 'cap' | null
  cost_usd: number
}
export interface IdeaGrillFinishReq { depth: GrillDepth; answers: GrillAnswer[]; open_questions?: string[]; base_version: number }
export interface IdeaGrillFinishRes { brief_version: number | null; previous_version: number | null; changes: string[]; summary: string; cost_usd: number }
export type { GrillRound }

export type ReviewLevel = 'low' | 'medium' | 'high'
export interface ReviewScore { level: ReviewLevel; why: string }
export interface ReviewTarget { kind: 'ticket' | 'idea' | 'brain'; ref: string; label: string }
export interface ReviewFinding { id: string; kind: 'overlap' | 'code' | 'missing'; title: string; body: string; target: ReviewTarget | null }
export interface IdeaReview {
  value: ReviewScore
  effort: ReviewScore
  risk: ReviewScore
  findings: ReviewFinding[]
  cost_usd: number
  created_at: string
  applied_version: number | null
  applied_ids: string[]
}

export interface IdeaChatProposal { id: number; section: string; before: string; after: string; state: 'pending' | 'accepted' | 'rejected'; version: number | null }
export interface IdeaChatMessage { id: number; role: 'user' | 'assistant' | 'system'; text: string; cost_usd: number; proposal: IdeaChatProposal | null; created_at: string }
export interface IdeaChatState { messages: IdeaChatMessage[]; total_cost_usd: number; examples: string[] }

export interface IdeaAskRes { answer: string; ideas: { id: number; title: string; tags?: string[] }[]; cost_usd: number }
