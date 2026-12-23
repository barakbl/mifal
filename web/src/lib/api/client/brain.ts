import type {
  BrainApproveRequest,
  BrainAskChat,
  BrainImpact,
  BrainMap,
  BrainMapPosition,
  BrainNoteDetail,
  BrainRecheckQueued,
  BrainRefusal,
  BrainRetiredNote,
  BrainView,
  EntryHit,
  KnowledgePrResult,
} from '../types'
import { r, req } from './http'

export const brainApi = {
  getEntry: (repo: string, ref: string) => req<EntryHit>('GET', r(repo, `/entries/${encodeURIComponent(ref)}`)),
  getBrain: (repo: string) => req<BrainView>('GET', r(repo, '/brain')),
  getBrainMap: (repo: string, scope: 'repo' | 'whole' = 'repo') =>
    req<BrainMap>('GET', r(repo, scope === 'whole' ? '/brain/map?scope=whole' : '/brain/map')),
  getBrainImpact: (repo: string) => req<BrainImpact>('GET', r(repo, '/brain/impact')),
  setNoteFiller: (repo: string, id: string, on: boolean) =>
    req<{ filler_off_since: string | null }>('POST', r(repo, `/brain/notes/${id}/filler`), { on }),
  getBrainNote: (repo: string, id: string) => req<BrainNoteDetail>('GET', r(repo, `/brain/notes/${id}`)),
  getBrainAsk: (repo: string, id: string) => req<BrainAskChat>('GET', r(repo, `/brain/notes/${id}/ask`)),
  askBrainNote: (repo: string, id: string, question: string) => req<BrainAskChat>('POST', r(repo, `/brain/notes/${id}/ask`), { question }),
  proposeBrainFix: (repo: string, id: string, index: number) => req<BrainAskChat>('POST', r(repo, `/brain/notes/${id}/ask/propose`), { index }),
  recheckBrainNote: (repo: string, id: string) => req<BrainRecheckQueued>('POST', r(repo, `/brain/notes/${id}/recheck`)),
  putBrainMapPositions: (repo: string, positions: Record<string, BrainMapPosition | null>) =>
    req<Record<string, BrainMapPosition>>('PUT', r(repo, '/brain/map/positions'), { positions }),
  approveBrain: (repo: string, body: BrainApproveRequest) => req<BrainView>('POST', r(repo, '/brain/approve'), body),
  rejectBrain: (repo: string) => req<BrainView>('POST', r(repo, '/brain/reject'), { accepted: [], reasons: {} }),
  removeAutoMerged: (repo: string, id: string, refusal: BrainRefusal) =>
    req<BrainView>('POST', r(repo, '/brain/auto-merged/remove'), { id, refusal }),
  letInDropped: (repo: string, id: string) => req<BrainView>('POST', r(repo, '/brain/dropped/let-in'), { id }),
  getRetiredNotes: (repo: string) => req<BrainRetiredNote[]>('GET', r(repo, '/brain/retired')),
  /** answers with the notes that are still retired; 404 when the note is not retired, 409 when its old path is taken */
  restoreNote: (repo: string, id: string) => req<BrainRetiredNote[]>('POST', r(repo, '/brain/restore'), { id }),
  keepCandidate: (repo: string, id: string) => req<BrainView>('POST', r(repo, `/brain/candidates/${id}/keep`)),
  dropCandidate: (repo: string, id: string) => req<BrainView>('POST', r(repo, `/brain/candidates/${id}/drop`)),
  updateBrain: (repo: string) => req<{ started: boolean; reason?: string | null }>('POST', r(repo, '/brain/update')),
  /** 409 nothing_approved (no team notes CLAUDE.md lacks); 502 git/GitHub failure */
  openClaudeMdPr: (repo: string) => req<KnowledgePrResult>('POST', r(repo, '/knowledge/claude-md/pr')),
}

/** Query keys; every repo-scoped key starts with `['repo', repo]` (see `./index.ts`). */
export const brainKeys = {
  brain: (repo: string) => ['repo', repo, 'brain'] as const,
  brainMap: (repo: string, scope: 'repo' | 'whole' = 'repo') => (scope === 'whole' ? ['repo', repo, 'brain', 'map', 'whole'] : ['repo', repo, 'brain', 'map']) as readonly string[],
  brainImpact: (repo: string) => ['repo', repo, 'brain', 'impact'] as const,
  brainAsk: (repo: string, id: string) => ['repo', repo, 'brain', 'ask', id] as const,
  brainNote: (repo: string, id: string) => ['repo', repo, 'brain', 'note', id] as const,
  brainRetired: (repo: string) => ['repo', repo, 'brain', 'retired'] as const,
  knowledge: (repo: string) => ['repo', repo, 'knowledge'] as const,
}
