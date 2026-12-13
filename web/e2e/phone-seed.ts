// Seed data for the phone audit (docs/phone-audit.md): enough content that every page has something to lay out.
// Alpha issues 70-89 belong to the audit (see the ownership list in global-setup.ts). Every step is best effort and
// reports what it could not seed: a missing seed makes a page emptier, it does not fail the audit.
import { type APIRequestContext } from '@playwright/test'
import { addFakeIssue, api, readFakeGithub } from './helpers'

export interface Seeded { dailyId: string | null; notes: string[] }

const LONG = 'A long line of text without any break opportunity at all, such as a path like web/src/features/board/components/BoardColumnHeaderWithAVeryLongName.tsx and a URL https://example.com/a/very/long/path/that/keeps/going/and/going'

async function waitFor<T>(fn: () => Promise<T | null | false | undefined>, ms = 45_000): Promise<T | null> {
  const end = Date.now() + ms
  for (;;) {
    const v = await fn().catch(() => null)
    if (v) return v
    if (Date.now() > end) return null
    await new Promise((r) => setTimeout(r, 500))
  }
}

export async function seed(request: APIRequestContext): Promise<Seeded> {
  const notes: string[] = []
  const have = new Set(readFakeGithub().issues.map((i) => i.number))
  // 70: finished by the fake agent (a run with every step kind of the default workflow); 71-73: more runs, so the
  // board has cards in several columns; 74-79: long titles and many labels; 80-89: plain backlog cards
  const titles: Record<number, string> = { 70: 'Phone audit: a run with every step kind', 71: 'Phone audit: second run', 72: 'Phone audit: third run', 73: LONG }
  for (let n = 70; n <= 89; n++) {
    if (have.has(n)) continue
    addFakeIssue(n, titles[n] ?? (n < 80 ? `Phone audit: ${LONG.slice(0, 60 + n)}` : `Phone audit backlog card ${n}`), n % 2 ? ['bug', 'ui', 'help wanted', 'documentation'] : ['enhancement'])
  }
  // the server picks the new issues up on its next sync
  const seen = await waitFor(async () => (await request.post(`${api()}/issues/70/move`, { data: { to: 'ready', workflow: 'default' } })).status() < 300)
  if (!seen) notes.push('issue 70 never reached the board: no run to look at')
  for (const n of [71, 72]) await request.post(`${api()}/issues/${n}/move`, { data: { to: 'ready', workflow: 'default' } }).catch(() => null)
  const run = await waitFor(async () => {
    const res = await request.get(`${api()}/runs?ticket=70`)
    const list = (await res.json()) as { status?: string; state?: string; seq?: number }[]
    const r = list[0]
    return r && ['done', 'succeeded', 'failed', 'cancelled', 'waiting'].includes(String(r.status ?? r.state)) ? r : null
  }, 120_000)
  if (!run) notes.push('run 70/1 did not finish in time: the run page shows a run that is still going')

  // a long Daily transcript
  let dailyId: string | null = null
  const started = await request.post(`${api()}/dailies`, { data: { user_id: 'phone-audit', name: 'Phone Audit' } })
  if (started.ok()) {
    const view = (await started.json()) as { id?: string; daily?: { id: string } }
    dailyId = String(view.id ?? view.daily?.id ?? '') || null
    if (dailyId) {
      for (let i = 0; i < 24; i++) {
        await request.post(`${api()}/dailies/${dailyId}/messages`, { data: { user_id: 'phone-audit', name: 'Phone Audit', text: i % 3 === 0 ? LONG : `Message ${i}: finished the thing, working on the next thing, blocked on nothing.` } }).catch(() => null)
      }
      await request.post(`${api()}/dailies/${dailyId}/end`, { data: { user_id: 'phone-audit', name: 'Phone Audit' } }).catch(() => null)
    }
  } else notes.push(`could not start a daily: ${started.status()}`)
  if (!dailyId) notes.push('no daily: /dailies/{id} and /daily/{id} show their not-found state')
  return { dailyId, notes }
}
