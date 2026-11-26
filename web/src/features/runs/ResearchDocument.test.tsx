import { screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import { ResearchDocument } from './ResearchDocument'
import { renderWithProviders } from './testUtils'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getResearch: vi.fn() } }
})

const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

describe('ResearchDocument', () => {
  beforeEach(() => vi.clearAllMocks())

  it('renders the research document', async () => {
    m.getResearch.mockResolvedValue('# Tokens\n\nUse design tokens.')
    renderWithProviders(<ResearchDocument ticket="42" seq={1} />)
    expect(await screen.findByText('Use design tokens.')).toBeInTheDocument()
    expect(m.getResearch).toHaveBeenCalledWith('test', '42', 1)
  })

  it('says so when there is no document', async () => {
    m.getResearch.mockRejectedValue(new Error('404'))
    renderWithProviders(<ResearchDocument ticket="42" seq={1} />)
    expect(await screen.findByRole('alert')).toHaveTextContent('no research document')
  })
})
