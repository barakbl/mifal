import type { ModelMoveView } from '../types'
import { r, req } from './http'

export const modelMoveApi = {
  /** What still uses an older model: the list the button would change. Read-only. */
  getModelMove: (repo: string) => req<ModelMoveView>('GET', r(repo, '/models/move')),
  /** Change the model line of everything listed, and nothing else. A second call changes nothing. */
  applyModelMove: (repo: string) => req<ModelMoveView>('POST', r(repo, '/models/move')),
}

export const modelMoveKeys = {
  modelMove: (repo: string) => ['repo', repo, 'model-move'] as const,
}
