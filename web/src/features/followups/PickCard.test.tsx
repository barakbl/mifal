import { screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { renderApp } from '@/features/repos/testUtils'
import type { FollowUpPick } from '@/lib/api/types'
import { PickCard } from './PickCard'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { createIssue: vi.fn(), linkFollowUps: vi.fn(), listFollowUps: vi.fn() } }
})

const pick: FollowUpPick = { title: 'Rename', why: 'because', impact: 'high', effort: 'S', files: [], source_ids: [1], draft: { title: 't', body: 'b' } }
const show = (state: React.ComponentProps<typeof PickCard>['state'], pendingIds: Set<number>) =>
  renderApp(<PickCard pick={pick} index={0} board="alpha" pendingIds={pendingIds} state={state} />, { path: '/r/widgets/x', route: '/r/:repo/x' })

describe('PickCard state kept by the chat', () => {
  it('a remounted card shows "Created #N", not "out of date", when the chat kept it as linked', async () => {
    show({ created: { number: 42, url: 'https://github.com/o/r/issues/42' }, linked: true }, new Set())
    expect(await screen.findByTestId('pick-done')).toHaveTextContent('Created #42')
    expect(screen.queryByTestId('pick-gone')).toBeNull()
  })

  it('a card whose link failed offers "Retry linking" after a remount', async () => {
    show({ created: { number: 42, url: '' } }, new Set([1]))
    expect(await screen.findByTestId('pick-create')).toHaveTextContent('Retry linking')
  })
})
