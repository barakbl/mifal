import { screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import type { SmokeReport } from '@/lib/api/types'
import { availableTabs } from './lib/model'
import { SmokeView } from './SmokeView'
import { renderWithProviders } from './testUtils'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getStepFile: vi.fn(), stepFileUrl: (_r: string, t: string, s: number, st: string, n: string) => `/files/${t}/${s}/${st}/${n}` } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const none = { screenshot: null, trace: null, har: null }
const report: SmokeReport = {
  repo: 'r', base_url: 'https://prod.example.com', ticket: '5', toggle: 'newflow', warnings: ['coverage is minimal'], errors: [],
  summary: { total: 3, passed: 2, failed: 1 },
  passes: [
    { name: 'base', toggle: 'newflow', toggle_state: 'off', summary: { total: 1, passed: 1, failed: 0 },
      results: [{ kind: 'api', name: 'GET /api/health', status: 'pass', duration_ms: 12, error: null, artifacts: none }] },
    { name: 'feature', toggle: 'newflow', toggle_state: 'testers', summary: { total: 2, passed: 1, failed: 1 },
      results: [
        { kind: 'api', name: 'GET /api/health', status: 'pass', duration_ms: 9, error: null, artifacts: none },
        { kind: 'ticket', name: '5.spec.ts › new text', status: 'fail', duration_ms: 800, error: 'expected element to be visible',
          artifacts: { screenshot: 'artifacts/feature/x/screenshot.png', trace: 'artifacts/feature/x/trace.zip', har: 'artifacts/feature/x/har.json' } },
      ] },
  ],
}

beforeEach(() => vi.resetAllMocks())

describe('SmokeView', () => {
  it('shows both passes, the failure, its artifacts and the warnings', async () => {
    m.getStepFile.mockResolvedValue(JSON.stringify(report))
    renderWithProviders(<SmokeView ticket="5" seq={1} step="08-smoke" />)
    expect(await screen.findByText('2/3 passed')).toBeInTheDocument()
    expect(screen.getByText('Base (toggle Off)')).toBeInTheDocument()
    expect(screen.getByText('Feature (toggle on Testers)')).toBeInTheDocument()
    expect(screen.getAllByTestId('smoke-result')).toHaveLength(3)
    expect(screen.getByRole('alert')).toHaveTextContent('coverage is minimal')
    expect(screen.getByText('expected element to be visible')).toBeInTheDocument()
    expect(screen.getByAltText('Screenshot of 5.spec.ts › new text')).toHaveAttribute('src', '/files/5/1/08-smoke/artifacts/feature/x/screenshot.png')
    expect(screen.getByRole('link', { name: /Playwright trace/ })).toHaveAttribute('href', '/files/5/1/08-smoke/artifacts/feature/x/trace.zip')
    expect(screen.getByRole('link', { name: /HAR/ })).toHaveAttribute('href', '/files/5/1/08-smoke/artifacts/feature/x/har.json')
    expect(screen.getByText('npx playwright show-trace trace.zip')).toBeInTheDocument()
  })

  it('handles a missing or broken report', async () => {
    m.getStepFile.mockResolvedValue('not json')
    renderWithProviders(<SmokeView ticket="5" seq={1} step="08-smoke" />)
    expect(await screen.findByText('The smoke report is not available.')).toBeInTheDocument()
  })

  it('adds a Smoke tab only when the step has smoke.json', () => {
    const step = { status: 'passed', node_type: 'check', files: { smoke: 'smoke.json' } } as never
    expect(availableTabs(step)).toContain('smoke')
    expect(availableTabs({ status: 'passed', node_type: 'check', files: {} } as never)).not.toContain('smoke')
  })
})
