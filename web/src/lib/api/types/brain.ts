/** Phase 7: the brain (docs/brain.md) — mirrors schemas.py */
export type BrainChange = 'added' | 'modified' | 'deleted'
export interface BrainNote {
  id: string
  path: string
  title: string
  type: string
  /** decision | convention | architecture | environment | flaky-test | test-howto; '' until classified */
  kind?: string
  repos: string[]
  sources: string[]
  verified: string | null
  updated: string | null
  team: boolean
  summary: string
  backlinks: number
  stale: boolean
  obsidian_url: string | null
  /** how many agent steps were shown, inlined, opened and cited the note; last_used = last open, cite or inline */
  shown: number
  inlined: number
  opened: number
  cited: number
  last_used: string | null
  /** prompts the note went into in full, those where it matched a failure or the step's files, and the last one (docs/brain.md §11) */
  delivered: number
  relevant: number
  last_delivered: string | null
  /** the day the note stopped being used as filler (no relevant delivery for 30 days); null while it is used (docs/brain.md §12) */
  filler_off_since?: string | null
  /** the day a re-check last confirmed the note, and the commit it was checked against (docs/brain.md §13) */
  last_confirmed?: string | null
  confirmed_commit?: string | null
  /** a merge touched the note's code (or it was never checked) and the re-check has not run yet */
  recheck_pending?: boolean
}
/** A note moved to `retired/`: out of the index and the prompts, still in git. */
export interface BrainRetiredNote {
  id: string
  path: string
  title: string
  kind?: string
  retired: string | null
  reason: string
  restore_to: string
}
export interface BrainPendingNote {
  id: string
  path: string
  change: BrainChange
  title: string
  type: string
  kind?: string
  team: boolean
  diff: string
  body_md: string
  why: string
  solves: string
  /** failure | repair | answer | observation ("" for notes written before the evidence rule) */
  trigger?: string
  /** Auto approval: why the judge left this note for you (null when it was not judged, or the note changed since) */
  judge?: { reason: string } | null
  evidence?: string[]
  runs?: number
}
export interface BrainPending {
  branch: string | null
  base: string | null
  notes: BrainPendingNote[]
  created_at: string | null
  updating: boolean
  error: string | null
}
export type BrainRefusalCode = 'wrong' | 'trivial' | 'duplicate' | 'out_of_date' | 'other'
/** Why a note was refused: one of five codes, and a line of text for 'other' */
export interface BrainRefusal { code: BrainRefusalCode; text: string }
export interface BrainApproveRequest { accepted: string[]; reasons?: Record<string, string>; refusals?: Record<string, BrainRefusal> }
/** A note that merged without approval; listed for 7 days */
export interface BrainAutoMerged { id: string; path: string; title: string; kind: string; merged_at: string; retired?: boolean }
/** A note the judge dropped in the last 7 days (setting "Only when the judge is not sure"); "Let it in anyway" merges it */
export interface BrainDropped {
  id: string; path: string; title: string; kind?: string
  code: BrainRefusalCode; reason: string; change: 'added' | 'modified' | 'retire'; dropped_at: string
}
export interface BrainView {
  brain_dir: string
  /** the doctor's "one brain vault" message when that check fails (a second vault, a stale MIFAL_BRAIN_DIR) */
  vault_problem?: string | null
  pending: BrainPending
  notes: BrainNote[]
  raw_waiting: number
  lint: string[]
  /** the last 30 days of learnings; null while the toggle mifal-153-brain-evidence is off */
  learning_stats?: LearningStats | null
  /** learnings seen once (toggle on) */
  candidates?: BrainCandidate[]
  /** the repo's "Ask me to approve" setting */
  approval?: 'everything' | 'decisions' | 'auto'
  /** notes that merged without approval in the last 7 days */
  auto_merged?: BrainAutoMerged[]
  /** notes the judge dropped in the last 7 days (setting Auto) */
  dropped?: BrainDropped[]
}
export interface LearningStats {
  proposed: number; dropped: number; candidates: number; expired: number; notes: number
  /** dropped learnings by why their evidence failed (code -> count) */
  dropped_by_reason?: Record<string, number>
  /** candidates that expire within 7 days */
  expiring_this_week?: number
  /** per window ("30", "90" days), then per kind of learning */
  by_kind?: Record<string, Record<string, KindStats>>
  restated?: number
}
/** What became of one kind of learning in a window; `rate` is null below 5 candidates (the counts still show) */
export interface KindStats {
  proposed: number; candidates: number; confirmed: number; expired: number
  rate: number | null
  median_days_to_confirm: number | null
}
/** a learning seen once: waits for a second run; expires after `runs_left` more runs of the repo, not before `expires_at` */
export interface BrainCandidate { id: string; title: string; body_md: string; kind: string; first_seen: string; expires_at: string; runs_left?: number }

/** The brain map (docs/brain.md, Map): one repo's notes as boxes — mirrors schemas/brain_map.py */
/** What needs attention on a note (docs/brain.md, Map health). */
export type HealthKey = 'stale' | 'pending' | 'broken' | 'never' | 'new'
export interface BrainMapNote extends BrainNote {
  /** hub | how-to-run | gotcha | convention | decision | topic | note */
  cluster: string
  is_hub: boolean
  is_topic: boolean
  /** stale | pending | broken | never | new; empty when healthy and for the hub */
  health: HealthKey[]
  /** the code files the evidence cites; notes sharing one are "same code paths" */
  paths?: string[]
  /** a change to the note waits in the pending diff */
  pending?: boolean
}
export interface BrainMapTogether { a: string; b: string; weight: number }
export interface BrainMapLink { src: string; dst: string; broken: boolean }
export interface BrainMapPosition { x: number; y: number }
export interface BrainMap {
  repo: string
  /** `whole` = every repo (no saved positions); absent or `repo` = one repo */
  scope?: 'repo' | 'whole'
  notes: BrainMapNote[]
  links: BrainMapLink[]
  positions: Record<string, BrainMapPosition>
  /** pairs of notes opened in the same step, `weight` steps */
  together?: BrainMapTogether[]
}

/** One agent step that used a note (docs/brain.md, Map side panel) — mirrors schemas/brain_map.py */
export interface BrainNoteUse { ticket: string; run: string; step: string; role: string; how: 'shown' | 'inlined' | 'opened' | 'cited'; at: string | null }
export interface BrainNoteVersion { commit: string; date: string; msg: string; diff: string }
export interface BrainNoteRecheck { date: string; result: string; reason: string; commit: string | null }
export interface BrainNoteRelated { id: string; title: string; weight: number; label: string }
export interface BrainNoteDetail {
  note: BrainMapNote
  body_md: string
  why: string
  solves: string
  trigger: string
  evidence: string[]
  runs: number
  paths: string[]
  /** added | modified | deleted while the note waits in the pending diff */
  pending: 'added' | 'modified' | 'deleted' | null
  uses: BrainNoteUse[]
  history: BrainNoteVersion[]
  log: string[]
  rechecks: BrainNoteRecheck[]
  links_out: BrainMapLink[]
  links_in: BrainMapLink[]
  broken: string[]
  together: BrainNoteRelated[]
  same_source: BrainNoteRelated[]
  same_paths: BrainNoteRelated[]
}
export interface BrainRecheckQueued { queued: boolean; position: number }

/** Ask about this note (#874): a read-only chat per note, kept on the server. */
export interface BrainAskProposal { body_md: string; why: string }
export interface BrainAskMessage {
  role: 'user' | 'assistant'
  content: string
  /** what the answer cost (answers only) */
  cost_usd: number | null
  proposal: BrainAskProposal | null
  /** the proposal went to the pending diff */
  proposed: boolean
  at: string
}
export interface BrainAskChat { note_id: string; messages: BrainAskMessage[]; total_cost_usd: number }

/** The impact measure of the brain notes (docs/brain.md §12). */
export type BrainImpactFlag = 'only_filler' | 'failure_with_it' | 'missed' | 'code_changed'
export interface BrainImpactNote {
  id: string
  title: string
  delivered: number
  relevant: number
  /** failed checks the note warns about: with the note in the Coder's prompt / without it (missed delivery) */
  with_note: number
  missed: number
  /** the fix round had the note: n of m next tries passed */
  fixed_after: { n: number; m: number }
  last_delivered: string | null
  filler_off_since: string | null
  flags: BrainImpactFlag[]
}
export interface BrainImpact {
  /** the last 7 days */
  summary: { steps: number; avg_brain_bytes: number; filler_share: number; warned: number; with_note: number; missed: number }
  /** the fix rate of failed checks no note warns about */
  baseline: { fixed: number; total: number }
  notes: BrainImpactNote[]
}
