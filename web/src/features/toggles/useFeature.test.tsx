import { screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { featuresOn } from '@/test/features'
import { useFeature } from './useFeature'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), getFeatures: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

function Probe({ name, id = 'probe' }: { name: string; id?: string }) {
  const on = useFeature(name)
  return <p data-testid={id}>{on === null ? 'loading' : on ? 'on' : 'off'}</p>
}

const render = (node: React.ReactNode) => renderApp(node, { path: '/', route: '/' })

describe('useFeature', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
  })

  it('is null while loading, then the state of the toggle', async () => {
    let done: (v: ReturnType<typeof featuresOn>) => void = () => {}
    m.getFeatures.mockReturnValue(new Promise((r) => { done = r }))
    render(<Probe name="mifal-167-umbrellas" />)
    expect(screen.getByTestId('probe')).toHaveTextContent('loading')
    done(featuresOn('mifal-167-umbrellas'))
    await waitFor(() => expect(screen.getByTestId('probe')).toHaveTextContent('on'))
  })

  it('is false when the toggle is off, unknown, or the toggles cannot be read', async () => {
    m.getFeatures.mockResolvedValue(featuresOn())
    const { unmount } = render(<><Probe name="mifal-167-umbrellas" /><Probe name="nope" id="other" /></>)
    await waitFor(() => expect(screen.getByTestId('probe')).toHaveTextContent('off'))
    expect(screen.getByTestId('other')).toHaveTextContent('off')
    unmount()
    m.getFeatures.mockRejectedValue(new Error('boom'))
    render(<Probe name="mifal-167-umbrellas" />)
    await waitFor(() => expect(screen.getByTestId('probe')).toHaveTextContent('off'))
  })

  it('is one query for every caller', async () => {
    m.getFeatures.mockResolvedValue(featuresOn('mifal-167-umbrellas'))
    render(<><Probe name="mifal-167-umbrellas" /><Probe name="mifal-139-skill-buttons" id="other" /></>)
    await waitFor(() => expect(screen.getByTestId('probe')).toHaveTextContent('on'))
    expect(screen.getByTestId('other')).toHaveTextContent('off')
    expect(m.getFeatures).toHaveBeenCalledTimes(1)
  })
})
