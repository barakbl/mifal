import type {
  DailyItem,
  DailyItemRequest,
  DailyList,
  DailyPreview,
  DailyView,
} from '../types'
import { enc, r, req } from './http'

export const dailiesApi = {
  // the daily stand-up (docs/daily.md)
  listDailies: (repo: string, limit: number, offset: number) => req<DailyList>('GET', r(repo, `/dailies?limit=${limit}&offset=${offset}`)),
  retryDailySummary: (repo: string, id: number) => req<DailyView>('POST', r(repo, `/dailies/${id}/summary`)),
  decideDailyItem: (repo: string, id: number, itemId: string, body: DailyItemRequest) =>
    req<DailyItem>('POST', r(repo, `/dailies/${id}/items/${enc(itemId)}`), body),

  dailyPreview: (repo: string) => req<DailyPreview>('GET', r(repo, '/dailies/preview')),
  startDaily: (repo: string, user: { user_id: string; name: string }) => req<DailyView>('POST', r(repo, '/dailies'), user),
  getDaily: (repo: string, id: number) => req<DailyView>('GET', r(repo, `/dailies/${id}`)),
  joinDaily: (repo: string, id: number, user: { user_id: string; name: string }) => req<unknown>('POST', r(repo, `/dailies/${id}/join`), user),
  leaveDaily: (repo: string, id: number, user: { user_id: string; name: string }) => req<unknown>('POST', r(repo, `/dailies/${id}/leave`), user),
  endDaily: (repo: string, id: number, user: { user_id: string; name: string }) => req<unknown>('POST', r(repo, `/dailies/${id}/end`), user),
  postDailyMessage: (repo: string, id: number, user: { user_id: string; name: string }, text: string) =>
    req<unknown>('POST', r(repo, `/dailies/${id}/messages`), { ...user, text }),
}

/** The daily's event stream, resuming after entry `after` (0 = from the start). */
export const dailyEventsUrl = (repo: string, id: number, after: number, userId: string) =>
  r(repo, `/dailies/${id}/events?after=${after}&user_id=${encodeURIComponent(userId)}`)

/** Query keys; every repo-scoped key starts with `['repo', repo]` (see `./index.ts`). */
export const dailiesKeys = {
  dailies: (repo: string) => ['repo', repo, 'dailies'] as const,
  dailyPreview: (repo: string) => ['repo', repo, 'daily', 'preview'] as const,
  daily: (repo: string, id: number) => ['repo', repo, 'daily', id] as const,
}
