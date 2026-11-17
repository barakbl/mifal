import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ThemeToggle } from '@/components/theme-toggle'
import { TooltipProvider } from '@/components/ui/tooltip'
import { ThemeProvider } from './theme'

beforeEach(() => {
  const store = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
  })
  document.documentElement.classList.remove('dark')
})

describe('theme', () => {
  it('toggles the dark class and persists', async () => {
    render(
      <ThemeProvider>
        <TooltipProvider><ThemeToggle /></TooltipProvider>
      </ThemeProvider>,
    )
    await userEvent.click(screen.getByTestId('theme-toggle'))
    expect(document.documentElement.classList.contains('dark')).toBe(true)
    expect(localStorage.getItem('mifal-theme')).toBe('dark')
    await userEvent.click(screen.getByTestId('theme-toggle'))
    expect(document.documentElement.classList.contains('dark')).toBe(false)
  })
})
