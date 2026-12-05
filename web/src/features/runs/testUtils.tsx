import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import type { ReactElement } from 'react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { vi } from 'vitest'
import { ThemeProvider } from '@/app/theme'
import { TooltipProvider } from '@/components/ui/tooltip'

/** Renders `ui` under `/r/test` (repo-scoped hooks need the `:repo` route param). */
export function renderWithProviders(ui: ReactElement, entry = '/r/test') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 60_000 } } })
  Element.prototype.scrollIntoView = vi.fn()
  return render(
    <ThemeProvider>
      <QueryClientProvider client={qc}>
        <TooltipProvider>
          <MemoryRouter initialEntries={[entry]}>
            <Routes>
              <Route path="/r/:repo/*" element={ui} />
              <Route path="/r/:repo" element={ui} />
            </Routes>
          </MemoryRouter>
        </TooltipProvider>
      </QueryClientProvider>
    </ThemeProvider>,
  )
}
