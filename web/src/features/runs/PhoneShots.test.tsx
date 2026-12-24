import { fireEvent, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { PhoneShots } from '@/lib/api/types'
import { isPhoneReviewer, PhoneShotsPanel, PhoneShotsView, skipReason } from './PhoneShots'
import * as hooks from './hooks'
import { renderWithProviders } from './testUtils'

vi.mock('./hooks', () => ({ usePhoneShots: vi.fn() }))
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
      { size: 'iphone-open', theme: 'light', before: 'before/board/r-repo-iphone-open-light.png', after: 'after/board/r-repo-iphone-open-light.png' },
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
    expect(screen.getByTestId('phone-skipped')).toHaveTextContent('/r/:repo/settings: over the route limit')
  })

  it('switches width and theme and says when one side is missing', async () => {
    renderWithProviders(<PhoneShotsView data={data} ticket="42" seq={1} />)
    await userEvent.click(within(screen.getByTestId('phone-size')).getByRole('button', { name: '390 px' }))
    await userEvent.click(within(screen.getByTestId('phone-theme')).getByRole('button', { name: 'dark' }))
    expect(screen.getByText('No before shot')).toBeInTheDocument()
    expect(screen.getByRole('img', { name: '/r/:repo after, 390 px, dark' })).toBeInTheDocument()
  })

  it('shows the open Duo (iphone-open) as its own width, and says so when a theme has no shot there', async () => {
    renderWithProviders(<PhoneShotsView data={data} ticket="42" seq={1} />)
    await userEvent.click(within(screen.getByTestId('phone-size')).getByRole('button', { name: 'Open 951 px' }))
    expect(screen.getByRole('img', { name: '/r/:repo before, Open 951 px, light' })).toHaveAttribute('src', '/shots/42/1/before/board/r-repo-iphone-open-light.png')
    expect(screen.getByRole('img', { name: '/r/:repo after, Open 951 px, light' })).toBeInTheDocument()
    await userEvent.click(within(screen.getByTestId('phone-theme')).getByRole('button', { name: 'dark' }))
    expect(screen.getByText('No shots at Open 951 px, dark.')).toBeInTheDocument()
  })

  it('says a shot can be tapped to open, and shows the placeholder when an image fails to load', () => {
    renderWithProviders(<PhoneShotsView data={data} ticket="42" seq={1} />)
    expect(screen.getAllByText('Tap to open full size')).toHaveLength(2)
    fireEvent.error(screen.getByRole('img', { name: '/r/:repo before, 360 px, light' }))
    expect(screen.getByText('The before shot could not be loaded')).toBeInTheDocument()
    expect(screen.queryByRole('img', { name: '/r/:repo before, 360 px, light' })).not.toBeInTheDocument()
  })

  it('shows the image again after a failed shot when the width or theme changes the path', async () => {
    const both: PhoneShots = { ...data, routes: [{ pattern: '/r/:repo', area: 'board', shots: [
      { size: '360', theme: 'light', before: 'b/1.png', after: 'a/1.png' },
      { size: '390', theme: 'light', before: 'b/2.png', after: 'a/2.png' },
    ] }] }
    renderWithProviders(<PhoneShotsView data={both} ticket="42" seq={1} />)
    fireEvent.error(screen.getByRole('img', { name: '/r/:repo before, 360 px, light' }))
    expect(screen.getByText('The before shot could not be loaded')).toBeInTheDocument()
    await userEvent.click(within(screen.getByTestId('phone-size')).getByRole('button', { name: '390 px' }))
    expect(screen.getByRole('img', { name: '/r/:repo before, 390 px, light' })).toBeInTheDocument()
  })

  it('says how many violations were cut', () => {
    const many = Array.from({ length: 13 }, (_, i) => `v${i}`)
    renderWithProviders(<PhoneShotsView data={{ ...data, violations: many }} ticket="42" seq={1} />)
    expect(screen.getByTestId('phone-violations-more')).toHaveTextContent('...and 3 more')
  })

  it('writes skip reasons in plain words', () => {
    expect(skipReason('before: time limit')).toBe('ran out of time for the before shot')
    expect(skipReason('audit error: boom')).toBe('the audit failed (boom)')
    expect(skipReason('over the route limit')).toBe('over the route limit')
    renderWithProviders(<PhoneShotsView data={{ ...data, skipped: [{ pattern: '/a', reason: 'before: time limit' }, { pattern: '/b', reason: 'audit error: x' }] }} ticket="42" seq={1} />)
    expect(within(screen.getByTestId('phone-skipped')).getAllByRole('listitem')).toHaveLength(2)
  })

  it('renders nothing when no shots were made', () => {
    const { container } = renderWithProviders(<PhoneShotsView data={{ ...data, routes: [], skipped: [] }} ticket="42" seq={1} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('is for the UI and UX reviewers only', () => {
    expect(isPhoneReviewer({ role: 'reviewer', agent: 'agents/agent-ui.md' })).toBe(true)
    expect(isPhoneReviewer({ role: 'reviewer', agent: 'agent-ux.md' })).toBe(true)
    expect(isPhoneReviewer({ role: 'reviewer', agent: 'agents/agent-ui-ux.md' })).toBe(true)
    expect(isPhoneReviewer({ role: 'reviewer', agent: 'agent-security.md' })).toBe(false)
    expect(isPhoneReviewer({ role: 'reviewer', agent: 'agent-code.md' })).toBe(false)
    expect(isPhoneReviewer({ role: 'coder', agent: 'agent-ui.md' })).toBe(false)
  })
})

describe('PhoneShotsPanel', () => {
  const use = vi.mocked(hooks.usePhoneShots)
  it('shows a skeleton while loading and a muted line when the request fails', () => {
    use.mockReturnValue({ isPending: true, isError: false, data: undefined } as never)
    const { unmount } = renderWithProviders(<PhoneShotsPanel ticket="42" seq={1} />)
    expect(screen.getByTestId('phone-shots-loading')).toBeInTheDocument()
    unmount()
    use.mockReturnValue({ isPending: false, isError: true, data: undefined } as never)
    renderWithProviders(<PhoneShotsPanel ticket="42" seq={1} />)
    expect(screen.getByTestId('phone-shots-error')).toHaveTextContent('could not be loaded')
  })
})
