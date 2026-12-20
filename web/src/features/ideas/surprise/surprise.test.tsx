import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api, HttpError } from '@/lib/api/client'
import type { SurpriseCard as Card } from '@/lib/api/types'
import { makeIdea } from '../fixtures'
import { evidenceHref, resultText, runCost, runLabel } from './lib'
import { SurpriseCard } from './SurpriseCard'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), surpriseTake: vi.fn(), surpriseReject: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const CARD: Card = {
  id: 'r1-1', title: 'Show a back in stock date', size: 'small', problem: 'Shoppers do not know when to come back.', shape: 'Read the restock date.',
  risk: 'low', risk_reason: 'Read-only.', good: ['Small'], bad: ['Dates slip'], ugly: ['Two warehouses disagree'], board: 'development', board_cost_usd: 4,
  evidence: [{ kind: 'ticket', ref: '88', label: '#88 Sold out' }, { kind: 'file', ref: 'src/feed.py', label: 'feed.py' }],
}
const BOARDS = [{ id: 'development', name: 'Development', median_cost_usd: 4 }]

const renderCard = (card: Card = CARD) =>
  renderApp(<SurpriseCard card={card} repo="widgets" slug="acme/widgets" boards={BOARDS} />, { path: '/r/widgets/ideas', route: '/r/:repo/ideas' })

beforeEach(() => {
  vi.clearAllMocks()
  stubMatchMedia(false)
})

describe('lib', () => {
  it('labels Idea + run with the board and its median cost, and leaves the cost out without history', () => {
    expect(runLabel(CARD, BOARDS)).toBe('Idea + run · Development · ~$4')
    expect(runLabel({ ...CARD, board_cost_usd: null }, BOARDS)).toBe('Idea + run · Development')
    expect(runLabel(CARD, undefined)).toBe('Idea + run · development · ~$4')
  })
  it('rounds costs', () => {
    expect(runCost(3.96)).toBe('~$4')
    expect(runCost(2.44)).toBe('~$2.4')
    expect(runCost(12.4)).toBe('~$12')
  })
  it('says what the run is doing', () => {
    expect(resultText('running', 123)).toBe('In work → #123 · running')
    expect(resultText('queued', 123)).toContain('the board is at its run limit')
  })
  it('opens each kind of evidence where it lives', () => {
    expect(evidenceHref({ kind: 'ticket', ref: '88', label: '' }, 'widgets', 'acme/widgets')).toBe('https://github.com/acme/widgets/issues/88')
    expect(evidenceHref({ kind: 'run', ref: '88/2', label: '' }, 'widgets', null)).toBe('/r/widgets/runs/88/2')
    expect(evidenceHref({ kind: 'idea', ref: '3', label: '' }, 'widgets', null)).toBe('/r/widgets/ideas/3')
    expect(evidenceHref({ kind: 'file', ref: 'src/a b.py', label: '' }, 'widgets', 'acme/widgets')).toBe('https://github.com/acme/widgets/blob/HEAD/src/a%20b.py')
    expect(evidenceHref({ kind: 'file', ref: 'a.py', label: '' }, 'widgets', null)).toBeNull()
  })
})

describe('SurpriseCard', () => {
  it('shows the card, the critic and an evidence disclosure that opens linked items', async () => {
    renderCard()
    expect(screen.getByText('Show a back in stock date')).toBeInTheDocument()
    expect(screen.getByTestId('card-critic')).toHaveTextContent('Two warehouses disagree')
    expect(screen.queryByRole('link', { name: '#88 Sold out' })).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: /Evidence · 2/ }))
    expect(screen.getByRole('link', { name: '#88 Sold out' })).toHaveAttribute('href', 'https://github.com/acme/widgets/issues/88')
  })

  it('Idea saves a Spark and says so', async () => {
    m.surpriseTake.mockResolvedValue({ idea: makeIdea(7), ticket: null, state: 'saved', warning: '' })
    renderCard()
    await userEvent.click(screen.getByRole('button', { name: 'Idea' }))
    await waitFor(() => expect(m.surpriseTake).toHaveBeenCalledWith('widgets', 'r1-1', { run: false }))
    expect(await screen.findByTestId('card-result')).toHaveTextContent('Saved as idea #7 · Spark')
  })

  it('Idea + run shows In work with the ticket and the run state', async () => {
    m.surpriseTake.mockResolvedValue({ idea: makeIdea(7), ticket: { number: 123, url: '', board: 'development' }, state: 'queued', warning: '' })
    renderCard()
    await userEvent.click(screen.getByRole('button', { name: 'Idea + run · Development · ~$4' }))
    expect(await screen.findByTestId('card-result')).toHaveTextContent('In work → #123 · queued (the board is at its run limit)')
  })

  it('a GitHub failure keeps the idea and Try again sends its id', async () => {
    m.surpriseTake.mockRejectedValueOnce(new HttpError(502, 'error: GitHub failed. The idea was saved; the run did not start. next: press Try again', { idea_id: 7 }))
    renderCard()
    await userEvent.click(screen.getByRole('button', { name: /Idea \+ run/ }))
    expect(await screen.findByTestId('card-error')).toHaveTextContent('The idea was saved')
    m.surpriseTake.mockResolvedValue({ idea: makeIdea(7), ticket: { number: 5, url: '', board: 'development' }, state: 'running', warning: '' })
    await userEvent.click(screen.getByRole('button', { name: /Try again/ }))
    await waitFor(() => expect(m.surpriseTake).toHaveBeenLastCalledWith('widgets', 'r1-1', { run: true, idea_id: 7 }))
    expect(await screen.findByTestId('card-result')).toHaveTextContent('In work → #5 · running')
  })

  it('a 409 says the card was already used', async () => {
    m.surpriseTake.mockRejectedValueOnce(new HttpError(409, 'error: card r1-1 was already used', { code: 'already_taken' }))
    renderCard()
    await userEvent.click(screen.getByRole('button', { name: 'Idea' }))
    expect(await screen.findByTestId('card-result')).toHaveTextContent('You already used this card')
  })

  it('a brain note opens in the map view', () => {
    expect(evidenceHref({ kind: 'note', ref: 'a/b', label: '' }, 'widgets', null)).toBe('/r/widgets/knowledge?view=map&note=a%2Fb')
  })

  it('Not this asks for an optional reason, then saves a Closed idea', async () => {
    m.surpriseReject.mockResolvedValue({ idea: makeIdea(8, { maturity: 'closed' }) })
    renderCard()
    await userEvent.click(screen.getByRole('button', { name: /Not this/ }))
    await userEvent.type(screen.getByLabelText(/Why not/), 'we already tried this')
    await userEvent.click(screen.getByRole('button', { name: 'Save as closed' }))
    await waitFor(() => expect(m.surpriseReject).toHaveBeenCalledWith('widgets', 'r1-1', 'we already tried this'))
    expect(await screen.findByTestId('card-result')).toHaveTextContent('It will not be proposed again')
  })
})
