/** `POST …/design/publish` with `mode: 'site'` (201): the publish that was started */
export interface DesignPublishResult { id: string; issue: number; target: string; url: string | null }
/** One published version of a design (`GET …/design/published`): `version` is the number (`3`) */
export interface PublishedDemo {
  option: string
  version: string
  url: string | null
  state: 'publishing' | 'live' | 'failed' | 'removed'
  publish_id: string
  error: string | null
  /** an unpublish of it is running */
  removing: boolean
}
export interface PublishedList {
  published: PublishedDemo[]
  /** the public address of the design's folder; null when the site's address is unknown */
  folder_url: string | null
}
