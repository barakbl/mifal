import type { DraftChatRequest, DraftProposal } from './chat'
import type { WorkflowGraph } from './workflow'

/** "Grill me": questions with selectable options, optional deep research (costly), then a summary and a proposal to approve */
/** `quick` / `normal` / `deep` are the legacy levels of the old UI, still accepted by the server for one release */
export type GrillLevel = 'shallow' | 'in_depth' | 'quick' | 'normal' | 'deep'
export type GrillContext =
  | { kind: 'ticket'; draft: DraftChatRequest; graph?: undefined; feature?: undefined }
  | { kind: 'workflow'; graph: WorkflowGraph; draft?: undefined; feature?: undefined }
  | { kind: 'feature'; feature: FeatureGrillInput; draft?: undefined; graph?: undefined }
export interface FeatureGrillInput { title: string; description: string; ticket?: string }
export interface BriefScreen { name: string; purpose: string; states: string[] }
/** What a feature grill produces (mirrors schemas/chat.py DesignBrief) */
export interface DesignBrief {
  title: string
  goals: string[]
  users: string[]
  screens: BriefScreen[]
  data_shown: string[]
  constraints: string[]
  out_of_scope: string[]
  open_questions: string[]
  has_ui: boolean
}
export interface GrillOption { id: string; label: string }
export interface GrillPick { option_id: string; why: string }
export interface GrillQuestion {
  id: string
  text: string
  options: GrillOption[]
  why: string
  /** option 1 is always the recommendation */
  recommended?: GrillPick | null
  runner_up?: GrillPick | null
}
export type GrillPickKind = 'recommended' | 'runner_up' | 'other' | 'custom'
export interface GrillRound { questions: GrillQuestion[]; answers: GrillAnswer[] }
export interface GrillQuestionsRequest { context: GrillContext; level: GrillLevel; text: string; rounds?: GrillRound[] }
export interface GrillQuestionsResponse {
  questions: GrillQuestion[]
  round?: number
  done?: boolean
  reason?: 'frontier_empty' | 'cap' | null
}
export interface GrillResearchRequest { context: GrillContext; question: GrillQuestion; text: string }
export interface GrillResearchResponse {
  suggested_option_id: string | null
  answer: string
  context_notes: string
  model: string
  runner_up_option_id?: string | null
  runner_up_why?: string
}
export interface GrillAnswer { question: string; answer: string; source: 'option' | 'custom' | 'research'; notes?: string; pick?: GrillPickKind | null }
export interface GrillFinishRequest { context: GrillContext; level: GrillLevel; text: string; answers: GrillAnswer[]; open_questions?: string[] }
export interface GrillFinishResponse {
  summary: string
  suggestions: string[]
  proposal_draft: DraftProposal | null
  proposal_graph: WorkflowGraph | null
  brief?: DesignBrief | null
}
