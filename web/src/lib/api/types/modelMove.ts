/** `GET/POST /api/repos/{repo}/models/move` (issue #1349): what still uses an older Claude model. */
export interface ModelMoveItem {
  kind: 'agent' | 'workflow' | 'setting'
  where: string
  name: string
  from_: string
  to: string
  family: string
}
export interface ModelMoveView {
  /** "<new Sonnet and Opus>" */
  target: string
  count: number
  items: ModelMoveItem[]
  /** "3 agents still use <old model>" ('' when nothing is left) */
  summary: string
}
