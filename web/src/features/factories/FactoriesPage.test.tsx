import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ThemeProvider } from '@/app/theme'
import { TooltipProvider } from '@/components/ui/tooltip'
import { api } from '@/lib/api/client'
import FactoriesPage from './FactoriesPage'
import { NewFactoryDialog, validateName } from './NewFactoryDialog'
import { relativeTime } from './format'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: { listFactories: vi.fn(), createFactory: vi.fn(), deleteFactory: vi.fn() },
  }
})

const mocked = api as unknown as Record<'listFactories' | 'createFactory' | 'deleteFactory', ReturnType<typeof vi.fn>>

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <ThemeProvider>
      <QueryClientProvider client={qc}>
        <TooltipProvider>
          <MemoryRouter>
            <Routes>
              <Route path="/" element={<><FactoriesPage /><NewFactoryDialog /></>} />
              <Route path="/f/:name" element={<div>editor-stub</div>} />
            </Routes>
          </MemoryRouter>
        </TooltipProvider>
      </QueryClientProvider>
    </ThemeProvider>,
  )
}

const summary = (name: string, extra = {}) => ({
  name, description: `${name} desc`, node_count: 4, updated_at: new Date().toISOString(), has_draft: false, ...extra,
})

beforeEach(() => vi.resetAllMocks())

describe('FactoriesPage', () => {
  it('renders cards with draft badge', async () => {
    mocked.listFactories.mockResolvedValue([summary('alpha', { has_draft: true }), summary('beta')])
    renderPage()
    const cards = await screen.findAllByTestId('factory-card')
    expect(cards.map((c) => c.getAttribute('data-name'))).toEqual(['alpha', 'beta'])
    expect(screen.getByText('Draft')).toBeInTheDocument()
  })

  it('shows empty state with template CTA', async () => {
    mocked.listFactories.mockResolvedValue([])
    renderPage()
    expect(await screen.findByText('Start from template')).toBeInTheDocument()
  })

  it('shows error state with retry', async () => {
    mocked.listFactories.mockRejectedValueOnce(new Error('boom'))
    renderPage()
    expect(await screen.findByText(/Couldn’t load factories/)).toBeInTheDocument()
    mocked.listFactories.mockResolvedValue([summary('alpha')])
    await userEvent.click(screen.getByRole('button', { name: /retry/i }))
    expect(await screen.findByTestId('factory-card')).toBeInTheDocument()
  })

  it('creates a factory from the dialog and navigates to the editor', async () => {
    mocked.listFactories.mockResolvedValue([summary('alpha')])
    mocked.createFactory.mockResolvedValue({ name: 'newone' })
    renderPage()
    await screen.findByTestId('factory-card')
    await userEvent.click(screen.getByTestId('new-factory-button'))
    const input = await screen.findByTestId('new-factory-name')
    expect(screen.getByTestId('new-factory-source-template')).toHaveAttribute('aria-checked', 'true')
    await userEvent.type(input, 'alpha')
    expect(screen.getByTestId('new-factory-submit')).toBeDisabled()
    expect(screen.getByText(/already exists/)).toBeInTheDocument()
    await userEvent.clear(input)
    await userEvent.type(input, 'newone')
    await userEvent.click(screen.getByTestId('new-factory-source-empty'))
    await userEvent.type(input, '{Enter}')
    await waitFor(() => expect(mocked.createFactory).toHaveBeenCalledWith({ name: 'newone', source: 'empty' }))
    expect(await screen.findByText('editor-stub')).toBeInTheDocument()
  })
})

describe('helpers', () => {
  it('validates names', () => {
    expect(validateName('', [])).toBeNull()
    expect(validateName('-bad', [])).toMatch(/start/)
    expect(validateName('bad name', [])).toMatch(/only/)
    expect(validateName('Dup', ['dup'])).toMatch(/exists/)
    expect(validateName('ok-1.x', [])).toBeNull()
  })
  it('formats relative time', () => {
    const now = Date.now()
    expect(relativeTime(new Date(now - 5000).toISOString(), now)).toBe('just now')
    expect(relativeTime(new Date(now - 3 * 3600_000).toISOString(), now)).toBe('3 hours ago')
  })
})
