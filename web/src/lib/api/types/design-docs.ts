// The docs PR's size in the Finish gate (#1135): mirrors FinishGate in server/src/mifal/schemas/studio.py.
export interface FinishGateDocs {
  /** the docs PR as it would be written (WebP), in bytes; absent until it is worked out */
  docs_bytes?: number | null
  /** the dark screenshots are left out of the PR because the design is too big */
  dark_left_out?: boolean
  /** "Dark screenshots are not in the PR: the design was too big (N MB)", or "" */
  docs_notice?: string
}
