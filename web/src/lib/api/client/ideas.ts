import type {
  AiEstimates,
  BriefVersion,
  GrillDepth,
  GrillRound,
  Idea,
  IdeaAskRes,
  IdeaChatState,
  IdeaCreated,
  IdeaFile,
  IdeaGrillFinishReq,
  IdeaGrillFinishRes,
  IdeaGrillQuestionsRes,
  IdeaLinkKind,
  IdeaList,
  IdeaPatch,
  IdeaReview,
  IdeaTriagePreview,
  IdeaTriageRequest,
  IdeaTriageResult,
  NewIdea,
  SketchView,
  SurpriseEstimate,
  SurpriseRound,
  SurpriseTaken,
} from '../types'
import { HttpError, enc, ownerFetch, r, req } from './http'

export const ideasApi = {
  listIdeas: (repo: string) => req<IdeaList>('GET', r(repo, '/ideas?include_closed=true')),
  createIdea: (repo: string, body: NewIdea) => req<IdeaCreated>('POST', r(repo, '/ideas'), body),
  addIdeaNote: (repo: string, id: number, text: string) => req<Idea>('POST', r(repo, `/ideas/${id}/notes`), { text }),
  patchIdea: (repo: string, id: number, body: IdeaPatch) => req<Idea>('PATCH', r(repo, `/ideas/${id}`), body),
  deleteIdea: (repo: string, id: number) => req<void>('DELETE', r(repo, `/ideas/${id}`)),
  getIdea: (repo: string, id: number) => req<Idea>('GET', r(repo, `/ideas/${id}`)),
  ideaBriefVersions: (repo: string, id: number) => req<{ versions: BriefVersion[] }>('GET', r(repo, `/ideas/${id}/brief/versions`)),
  saveIdeaBrief: (repo: string, id: number, text: string) => req<Idea>('PUT', r(repo, `/ideas/${id}/brief`), { text, by: 'you' }),
  restoreIdeaBrief: (repo: string, id: number, version: number) => req<Idea>('POST', r(repo, `/ideas/${id}/brief/restore/${version}`)),
  closeIdea: (repo: string, id: number, reason: string) => req<Idea>('POST', r(repo, `/ideas/${id}/close`), { reason }),
  reopenIdea: (repo: string, id: number) => req<Idea>('POST', r(repo, `/ideas/${id}/reopen`)),
  addIdeaLink: (repo: string, id: number, kind: IdeaLinkKind, target: string) => req<Idea>('POST', r(repo, `/ideas/${id}/links`), { kind, target }),
  deleteIdeaLink: (repo: string, id: number, linkId: number) => req<void>('DELETE', r(repo, `/ideas/${id}/links/${linkId}`)),
  /** The raw bytes are the body; an over-the-limit file answers 413 with the reason in the error message. */
  uploadIdeaFile: async (repo: string, id: number, file: File): Promise<IdeaFile> => {
    const res = await ownerFetch(r(repo, `/ideas/${id}/files?name=${enc(file.name)}`), { method: 'POST', headers: { 'Content-Type': file.type || 'application/octet-stream' }, body: file })
    if (!res.ok) {
      let msg = res.statusText
      try { const j = (await res.json()) as { detail?: unknown }; msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail) } catch { /* ignore */ }
      throw new HttpError(res.status, msg)
    }
    return (await res.json()) as IdeaFile
  },
  deleteIdeaFile: (repo: string, id: number, fileId: number) => req<void>('DELETE', r(repo, `/ideas/${id}/files/${fileId}`)),
  ideaAiEstimates: (repo: string) => req<AiEstimates>('GET', r(repo, '/ideas/ai/estimates')),
  ideaGrillQuestions: (repo: string, id: number, depth: GrillDepth, rounds: GrillRound[]) => req<IdeaGrillQuestionsRes>('POST', r(repo, `/ideas/${id}/grill/questions`), { depth, rounds }),
  ideaGrillFinish: (repo: string, id: number, body: IdeaGrillFinishReq) => req<IdeaGrillFinishRes>('POST', r(repo, `/ideas/${id}/grill/finish`), body),
  ideaLastReview: (repo: string, id: number) => req<IdeaReview | null>('GET', r(repo, `/ideas/${id}/review`)),
  ideaRunReview: (repo: string, id: number) => req<IdeaReview>('POST', r(repo, `/ideas/${id}/review`)),
  ideaApplyReview: (repo: string, id: number, finding_ids: string[]) => req<IdeaReview>('POST', r(repo, `/ideas/${id}/review/apply`), { finding_ids }),
  ideaChat: (repo: string, id: number) => req<IdeaChatState>('GET', r(repo, `/ideas/${id}/chat`)),
  sendIdeaChat: (repo: string, id: number, text: string) => req<IdeaChatState>('POST', r(repo, `/ideas/${id}/chat`), { text }),
  decideIdeaProposal: (repo: string, id: number, messageId: number, verdict: 'accept' | 'reject') => req<IdeaChatState>('POST', r(repo, `/ideas/${id}/chat/proposals/${messageId}/${verdict}`)),
  askIdeas: (repo: string, question: string) => req<IdeaAskRes>('POST', r(repo, '/ideas/ask'), { question }),
  previewIdeaTriage: (repo: string, id: number, split: boolean) => req<IdeaTriagePreview>('POST', r(repo, `/ideas/${id}/triage/preview${split ? '?split=true' : ''}`)),
  surpriseEstimate: (repo: string) => req<SurpriseEstimate>('GET', r(repo, '/surprise/estimate')),
  surpriseSuggest: (repo: string, body: { focus: string; more: boolean }) => req<SurpriseRound>('POST', r(repo, '/surprise/suggest'), body),
  surpriseTake: (repo: string, card: string, body: { run: boolean; idea_id?: number }) => req<SurpriseTaken>('POST', r(repo, `/surprise/cards/${enc(card)}/take`), body),
  surpriseReject: (repo: string, card: string, reason: string) => req<{ idea: Idea }>('POST', r(repo, `/surprise/cards/${enc(card)}/reject`), { reason }),
  triageIdea: (repo: string, id: number, body: IdeaTriageRequest) => req<IdeaTriageResult>('POST', r(repo, `/ideas/${id}/triage`), body),
  ideaFileUrl: (repo: string, id: number, fileId: number) => r(repo, `/ideas/${id}/files/${fileId}`),
  ideaSketchUrl: (repo: string, id: number) => r(repo, `/ideas/${id}/sketch.png`),
  getIdeaSketch: (repo: string, id: number) => req<SketchView>('GET', r(repo, `/ideas/${id}/sketch`)),
  saveIdeaSketch: (repo: string, id: number, scene: unknown[], png_b64: string | null) => req<SketchView>('PUT', r(repo, `/ideas/${id}/sketch`), { scene, png_b64 }),
  stopIdeaDrawing: (repo: string, id: number) => req<SketchView>('POST', r(repo, `/ideas/${id}/sketch/ops`), { ops: [], drawing: false }),
}

/** Query keys; every repo-scoped key starts with `['repo', repo]` (see `./index.ts`). */
export const ideasKeys = {
  surpriseEstimate: (repo: string) => ['repo', repo, 'surprise', 'estimate'] as const,
  ideas: (repo: string) => ['repo', repo, 'ideas'] as const,
  idea: (repo: string, id: number) => ['repo', repo, 'ideas', id] as const,
}
