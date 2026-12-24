import type { LabList } from '../types'
import { r, req } from './http'

export const labApi = {
  /** The Lab's experiments, newest first, with the count over all of them (404 `feature_off` while the toggle is off). */
  getLabExperiments: (repo: string) => req<LabList>('GET', r(repo, '/lab/experiments')),
}

export const labKeys = {
  labExperiments: (repo: string) => ['repo', repo, 'lab', 'experiments'] as const,
}
