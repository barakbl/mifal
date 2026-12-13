import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { PhoneShots } from '@/lib/api/types'
import { isPhoneReviewer, PhoneShotsView } from './PhoneShots'
import { renderWithProviders } from './testUtils'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { phoneShotUrl: (_r: string, t: string, s: number, p: string) => `/shots/${t}/${s}/${p}`, getPhoneShots: vi.fn() } }
})

const data: PhoneShots = {
  before_sha: 'abc', after_sha: 'def',
  routes: [{
    pattern: '/r/:repo', area: 'board',
    shots: [
      { size: '360', theme: 'light', before: 'before/board/r-repo-360-light.png', after: 'after/board/r-repo-360-light.jpg' },
      { size: '390', theme: 'dark', before: null, after: 'after/board/r-repo-390-dark.png' },
    ],
  }],
  skipped: [{ pattern: '/r/:repo/settings', reason: 'over the route limit' }],
  violations: ['/r/:repo | 360 | light | touch-target: 30x30 button'],
}

describe('PhoneShotsView', () => {
  it('shows the before and after of a route, the violations and what was not shot', () => {
    renderWithProviders(<PhoneShotsView data={data} ticket="42" seq={1} />)
    const route = screen.getByTestId('phone-route')
    expect(within(route).getByRole('img', { name: '/r/:repo before, 360 px, light' })).toHaveAttribute('src', '/shots/42/1/before/board/r-repo-360-light.png')
    expect(within(route).getByRole('img', { name: '/r/:repo after, 360 px, light' })).toHaveAttribute('src', '/shots/42/1/after/board/r-repo-360-light.jpg')
    expect(screen.getByText(/touch-target: 30x30 button/)).toBeInTheDocument()
    expect(screen.getByTestId('phone-skipped')).toHaveTextContent('/r/:repo/settings (over the route limit)')
  })

  it('switches width and theme and says when one side is missing', async () => {
    renderWithProviders(<PhoneShotsView data={data} ticket="42" seq={1} />)
    await userEvent.click(within(screen.getByTestId('phone-size')).getByRole('button', { name: '390 px' }))
    await userEvent.click(within(screen.getByTestId('phone-theme')).getByRole('button', { name: 'dark' }))
    expect(screen.getByText('No before shot')).toBeInTheDocument()
    expect(screen.getByRole('img', { name: '/r/:repo after, 390 px, dark' })).toBeInTheDocument()
  })

  it('renders nothing when no shots were made', () => {
    const { container } = renderWithProviders(<PhoneShotsView data={{ ...data, routes: [], skipped: [] }} ticket="42" seq={1} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('is for the UI and UX reviewers only', () => {
    expect(isPhoneReviewer({ role: 'reviewer', agent: 'agents/agent-ui.md' })).toBe(true)
    expect(isPhoneReviewer({ role: 'reviewer', agent: 'agent-ux.md' })).toBe(true)
    expect(isPhoneReviewer({ role: 'reviewer', agent: 'agent-code.md' })).toBe(false)
    expect(isPhoneReviewer({ role: 'coder', agent: 'agent-ui.md' })).toBe(false)
  })
})
