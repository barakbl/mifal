// A tester's review loaded into Refine (#1095): schema 1 of the review bar's file, and what the feedback agent made of it.
export interface ReviewComment {
  id: string
  screen: string
  state: string
  viewport: { w: number; h: number }
  /** the studio's selector subset; null for a whole-screen comment */
  selector: string | null
  rx: number | null
  ry: number | null
  label: string | null
  text: string
  at: string
}

/** `POST .../design/reviews/import` */
export interface ReviewImport {
  id: string
  option: string
  /** the newest version of the option: the one the agent looked at */
  version: string
  /** the version the tester reviewed */
  reviewed: string
  rating: number | null
  summary: string
  created_at: string
  warnings: string[]
  /** comment ids whose element or screen is not in the newest version */
  unresolved: string[]
  comments: ReviewComment[]
  message: string
  /** ids of the proposed changes (`source: tester`) on the changes list */
  changes: string[]
  job: string | null
  /** the run budget was used up: the file is kept, the agent did not run */
  paused: boolean
}
