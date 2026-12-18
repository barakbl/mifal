import type { CreatedIssue, ToggleMode } from './issues'
import type { WorkflowGraph } from './workflow'

export interface DraftChatMessage { role: 'user' | 'assistant'; content: string }
export interface DraftProposal { title: string; summary: string; acceptance: string[]; context: string }
/** One task of a suggested split; `blocked_by` holds 0-based indexes into the split list. */
export interface SplitTask extends DraftProposal { blocked_by: number[] }
/** The signs a Premortem risk may name: what the risk would look like in the run */
export type PremortemSign =
  | 'planner_question' | 'check_failed:tests' | 'check_failed:lint' | 'check_failed:typecheck' | 'check_failed:e2e'
  | 'check_failed:other' | 'review_blocking' | 'send_back' | 'merge_conflict' | 'environment' | 'timeout' | 'flaky_test' | 'after_merge'
/** One risk of the Premortem skill: a forecast a later ticket checks against what happened in the run */
export interface PremortemRisk { risk: string; why_here: string; likelihood: 'low' | 'medium' | 'high'; sign: PremortemSign; prevention: string }
/** Which model and skill text made the risks */
export interface PremortemMeta { model: string; prompt_sha: string }
/** The applied risks, sent with the create or update request and stored with the issue */
export interface PremortemSave extends PremortemMeta { risks: PremortemRisk[] }
export interface NewTask { key: string; title: string; body: string; blocked_by: string[]; /** issues made by an earlier save that this task waits on */ blocked_by_issues?: number[]; premortem?: PremortemSave }
export interface CreateIssuesRequest {
  tasks: NewTask[]
  start: boolean
  workflow: string | null
  toggle: ToggleMode
  autonomy?: 1 | 2 | 3 | null
  umbrella_title?: string | null
}
export interface BatchItem { key: string; number: number | null; url: string; started: boolean; error: string | null; warning: string | null }
export interface CreatedIssues { items: BatchItem[]; umbrella: CreatedIssue | null; umbrella_error: string | null }
export interface DraftChatRequest {
  title: string
  summary: string
  acceptance: string[]
  context: string
  messages: DraftChatMessage[]
  board?: BoardPayload
  skill?: ChatSkillRef
}
/** One whiteboard element as the bot reads it; freehand strokes and pictures are only counted (`count`) */
export interface BoardElement {
  id: string; type: string; text?: string; x: number; y: number; w: number; h: number; color?: string
  from?: string; to?: string; count?: number
}
export interface BoardPayload { elements: BoardElement[]; image_png_b64?: string | null }
/** A shape the bot adds to the board; arrows join other ops (or board elements) by id */
export interface BoardOp {
  kind: 'rect' | 'ellipse' | 'diamond' | 'text' | 'arrow'
  id?: string | null; x?: number | null; y?: number | null; w?: number | null; h?: number | null
  text?: string; color?: string | null; from?: string | null; to?: string | null
}
export interface DraftChatResponse { reply: string; proposal: DraftProposal | null; board_ops?: BoardOp[]; questions?: ChatQuestion[]; split?: SplitTask[]; risks?: PremortemRisk[]; premortem?: PremortemMeta | null }
/** the workflow editor's chat: the client sends the graph it is editing; `proposal` is a complete edited graph to apply */
export interface WorkflowChatRequest { graph: WorkflowGraph; messages: DraftChatMessage[]; skill?: ChatSkillRef }
export interface WorkflowChatResponse { reply: string; proposal: WorkflowGraph | null; questions?: ChatQuestion[] }
export interface ChatSkillRef { id: string; args?: string; /** false on the turn that starts the skill */ resume?: boolean }
export interface ChatQuestionOption { id: string; label: string }
/** A question a skill asks, shown as a selectable card. */
export interface ChatQuestion { id: string; question: string; options: ChatQuestionOption[] }
/** The run page's chat: the orchestrator answers and may propose actions, which the person confirms */
export interface RunChatMessage { role: 'user' | 'assistant'; content: string }
export type RunChatAction =
  | { type: 'retry'; mode: 'scratch' | 'resume'; from_seq: number | null }
  | { type: 'open_ticket'; title: string; body: string }
export interface RunChatRequest { messages: RunChatMessage[]; skill?: ChatSkillRef }
export interface RunChatResponse { reply: string; actions: RunChatAction[]; questions?: ChatQuestion[] }

/** Discuss on a manager item: an action of the manager's catalog the chat proposes; the owner confirms it */
export interface ManagerChatAction { type: 'manager_action'; action: string; params: Record<string, unknown>; label: string }
export interface ManagerChatResponse { reply: string; actions: ManagerChatAction[] }
