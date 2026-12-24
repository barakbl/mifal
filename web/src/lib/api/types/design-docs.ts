// The docs PR's size in the Finish gate (#1135): mirrors FinishGate in server/src/mifal/schemas/studio.py.
export interface FinishGateDocs {
  /** #1414: the designer's guesses nobody answered. They never block Finish; the tickets list them as "Not checked" */
  open_assumptions?: Assumption[]
  /** the docs PR as it would be written (WebP), in bytes; absent until it is worked out */
  docs_bytes?: number | null
  /** the dark screenshots are left out of the PR because the design is too big */
  dark_left_out?: boolean
  /** "Dark screenshots are not in the PR: the design was too big (N MB)", or "" */
  docs_notice?: string
}

// What the designer assumed about the product's rules, and what the review checked against the documents (#1414):
// mirrors server/src/mifal/schemas/studio_assumptions.py.
export type AssumptionStatus = 'open' | 'right' | 'corrected'
export interface Assumption {
  id: string
  /** what the designer assumed */
  text: string
  /** the screen of the brief it is about; "" for none */
  screen: string
  /** what would settle it */
  settles: string
  status: AssumptionStatus
  /** the version whose job raised it */
  version: string
  /** the owner's correction and the approved change it made */
  correction: string
  pin: string | null
  answered_at: string
}
export interface AssumptionAnswer { answer: 'right' | 'correct' | 'reopen'; correction?: string }
export interface OptionAssumptions { assumptions?: Assumption[] }
export interface LeftOutDocument { path: string; reason: string }
/** `checked`: a reviewer opened or quoted a document; `unread`: documents were given but none was opened; `no_documents`: none named */
export type RulesStatus = '' | 'checked' | 'unread' | 'no_documents'
export interface ReviewRules {
  rules?: RulesStatus
  documents?: string[]
  documents_unread?: string[]
  documents_left_out?: LeftOutDocument[]
}
