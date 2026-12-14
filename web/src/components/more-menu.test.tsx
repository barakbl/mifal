import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { featuresOn } from '@/test/features'
import { headerNav } from './app-nav'
import { MoreMenu } from './more-menu'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), getFeatures: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

beforeEach(() => {
  vi.resetAllMocks()
  m.listRepos.mockResolvedValue(makeList([makeRepo()]))
  m.getFeatures.mockResolvedValue(featuresOn())
})

const mount = (path: string, items = headerNav('widgets').more) =>
  renderApp(<MoreMenu items={items} pathname={path} />, { path, route: '*' })

describe('MoreMenu', () => {
  it('opens from the keyboard, lists the items in order under an "All repos" heading, and links to them', async () => {
    const user = userEvent.setup()
    mount('/r/widgets')
    const trigger = screen.getByRole('button', { name: /more/i })
    trigger.focus()
    await user.keyboard('{Enter}')
    const items = await screen.findAllByRole('menuitem')
    expect(items.map((i) => i.textContent)).toEqual(['Workflows', 'Logs', 'Manager', 'Deploy', 'Repo settings', 'Toggles', 'Skills', 'Global settings'])
    expect(items.map((i) => i.getAttribute('href'))).toEqual(['/r/widgets/workflows', '/r/widgets/logs', '/r/widgets/manager', '/r/widgets/deploy', '/r/widgets/settings', '/toggles', '/skills', '/settings'])
    expect(screen.getByText('All repos')).toBeInTheDocument()
  })

  it('moves with the arrow keys, closes with Escape and returns focus to the trigger', async () => {
    const user = userEvent.setup()
    mount('/r/widgets')
    const trigger = screen.getByRole('button', { name: /more/i })
    await user.click(trigger)
    await screen.findAllByRole('menuitem')
    await user.keyboard('{ArrowDown}')
    await waitFor(() => expect(document.activeElement).toHaveAttribute('href', '/r/widgets/workflows'))
    await user.keyboard('{ArrowDown}')
    await waitFor(() => expect(document.activeElement).toHaveAttribute('href', '/r/widgets/logs'))
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('menuitem')).toBeNull())
    await waitFor(() => expect(trigger).toHaveFocus())
  })

  it('marks the current page with aria-current, and highlights More', async () => {
    const user = userEvent.setup()
    mount('/r/widgets/logs')
    const trigger = screen.getByRole('button', { name: /more/i })
    expect(trigger).toHaveAttribute('aria-current', 'true')
    await user.click(trigger)
    expect(await screen.findByRole('menuitem', { name: 'Logs' })).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('menuitem', { name: 'Workflows' })).not.toHaveAttribute('aria-current')
    // Repo settings and Global settings are two destinations
    expect(screen.getByRole('menuitem', { name: 'Global settings' })).not.toHaveAttribute('aria-current')
  })

  it('shows a dot on More while an item inside has a badge or news', async () => {
    const { unmount } = mount('/r/widgets')
    await screen.findByTestId('nav-more')
    await new Promise((r) => setTimeout(r, 30))
    expect(screen.queryByTestId('more-dot')).toBeNull()
    unmount()
    const withBadge = [headerNav('widgets', 4).primary[5], ...headerNav('widgets').more]
    mount('/r/widgets', withBadge)
    expect(await screen.findByTestId('more-dot')).toBeInTheDocument()
    // the dot is decoration: the news is in the trigger's name
    expect(screen.getByTestId('more-dot')).toHaveAttribute('aria-hidden', 'true')
    expect(screen.getByTestId('nav-more')).toHaveAccessibleName('More, has new items')
    await userEvent.click(screen.getByTestId('nav-more'))
    expect(await screen.findByTestId('nav-badge')).toHaveTextContent('4')
  })

  it('outside a repo starts with the way back to the last repo', async () => {
    const user = userEvent.setup()
    mount('/', headerNav(null, 0, { id: 'widgets', name: 'Widgets' }).more)
    await user.click(screen.getByRole('button', { name: /more/i }))
    const items = await screen.findAllByRole('menuitem')
    expect(items.map((i) => i.textContent)).toEqual(['Back to Widgets', 'Toggles', 'Skills', 'Global settings'])
    expect(items[0]).toHaveAttribute('href', '/r/widgets')
  })
})
