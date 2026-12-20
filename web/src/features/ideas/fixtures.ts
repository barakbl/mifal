import type { Idea } from '@/lib/api/types'

export function makeIdea(id: number, over: Partial<Idea> = {}): Idea {
  return {
    id, title: `Idea ${id}`, maturity: 'spark', status: 'active', tags: [], source_kind: 'page', source_detail: '', brief: '', brief_versions: 0,
    notes: [{ id, text: `Idea ${id}`, via: 'page', created_at: '2026-12-01T10:00:00Z' }], ticket_number: null, closed_reason: null,
    ready_suggested: false, created_at: '2026-12-01T10:00:00Z', updated_at: '2026-12-01T10:00:00Z', ...over,
  }
}

export const STARTER = ['ui', 'feature', 'architecture', 'app', 'infra', 'bug', 'research']
