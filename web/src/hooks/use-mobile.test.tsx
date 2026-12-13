import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { useIsMobile } from './use-mobile'

function Probe({ onRender }: { onRender: (v: boolean) => void }) {
  const mobile = useIsMobile()
  onRender(mobile)
  return <span data-testid="v">{String(mobile)}</span>
}

describe('useIsMobile', () => {
  afterEach(() => vi.unstubAllGlobals())

  it.each([[true], [false]])('is right on the very first render (matches=%s)', (matches) => {
    vi.stubGlobal('matchMedia', (q: string) => ({ matches, media: q, addEventListener() {}, removeEventListener() {} }))
    const seen: boolean[] = []
    render(<Probe onRender={(v) => seen.push(v)} />)
    expect(seen[0]).toBe(matches)
    expect(new Set(seen)).toEqual(new Set([matches]))
    expect(screen.getByTestId('v')).toHaveTextContent(String(matches))
  })
})
