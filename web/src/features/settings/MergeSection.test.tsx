import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { RiskPreview, RiskRules } from '@/lib/api/types'
import { MergeSection, validateRules } from './MergeSection'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getRiskRules: vi.fn(), putRiskRules: vi.fn(), previewRiskRules: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const RULES: RiskRules = {
  mode: 'observe',
  paths: [{ glob: '.github/workflows/**', level: 'high' }, { glob: '**/package.json', level: 'medium' }],
  medium_lines: 800,
  high_lines: 2000,
}
const PREVIEW: RiskPreview = {
  total: 31, would_wait: 7, missing: 0, days: 30,
  items: [{
    number: 12, pr: 40, title: 'Change CI', merged_at: '2026-11-30T10:00:00Z', planner_level: 'low', diff_level: 'high',
    reasons: [{ kind: 'rule', level: 'high', text: 'touches `.github/workflows/ci.yml` (rule)' }], effective_level: 'high', would_wait: true, source: 'stored',
  }],
}

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.getRiskRules.mockResolvedValue(RULES)
  m.previewRiskRules.mockResolvedValue(PREVIEW)
})

const renderIt = () => renderApp(<MergeSection repo="widgets" />)

describe('validateRules', () => {
  it('names the bad glob and the bad thresholds', () => {
    const e = validateRules({ ...RULES, paths: [{ glob: ' ', level: 'low' }, { glob: '/abs', level: 'low' }, { glob: 'a\\b', level: 'low' }], medium_lines: 900, high_lines: 100 })
    expect(Object.keys(e.glob)).toEqual(['0', '1', '2'])
    expect(e.thresholds).toMatch(/must not be above/)
    expect(validateRules({ ...RULES, medium_lines: Number.NaN }).thresholds).toMatch(/whole numbers/)
    expect(validateRules(RULES)).toEqual({ glob: {} })
  })
})

describe('MergeSection', () => {
  it('shows the rules and the view of the last 30 days with the total', async () => {
    renderIt()
    expect(await screen.findByTestId('risk-glob-0')).toHaveValue('.github/workflows/**')
    expect(screen.getByTestId('risk-mode-observe')).toBeChecked()
    expect(screen.getByTestId('risk-medium-lines')).toHaveValue(800)
    expect(await screen.findByTestId('risk-preview-total')).toHaveTextContent('7 of 31 merges would have waited')
    expect(screen.getByTestId('risk-preview-item-12')).toHaveTextContent('touches `.github/workflows/ci.yml` (rule)')
    expect(screen.getByTestId('risk-preview-wait-12')).toHaveTextContent('would wait')
  })

  it('adds, reorders and removes rules and saves the payload', async () => {
    const user = userEvent.setup()
    m.putRiskRules.mockImplementation(async (_r: string, body: RiskRules) => body)
    renderIt()
    await screen.findByTestId('risk-glob-0')
    expect(screen.getByTestId('risk-save')).toBeDisabled()
    await user.click(screen.getByTestId('risk-add'))
    await user.type(screen.getByTestId('risk-glob-2'), 'infra/**')
    await user.selectOptions(screen.getByTestId('risk-level-2'), 'high')
    await user.click(screen.getByTestId('risk-up-2'))
    expect(screen.getByTestId('risk-glob-1')).toHaveValue('infra/**')
    await user.click(screen.getByTestId('risk-remove-0'))
    await user.click(screen.getByTestId('risk-mode-enforce'))
    await user.click(screen.getByTestId('risk-save'))
    await waitFor(() => expect(m.putRiskRules).toHaveBeenCalled())
    expect(m.putRiskRules.mock.calls[0][1]).toEqual({
      mode: 'enforce', medium_lines: 800, high_lines: 2000,
      paths: [{ glob: 'infra/**', level: 'high' }, { glob: '**/package.json', level: 'medium' }],
    })
  })

  it('refuses an empty glob and bad thresholds, and does not score them', async () => {
    const user = userEvent.setup()
    renderIt()
    await screen.findByTestId('risk-glob-0')
    await user.click(screen.getByTestId('risk-add'))
    expect(screen.getByTestId('risk-glob-error-2')).toHaveTextContent('Enter a glob')
    expect(screen.getByTestId('risk-save')).toBeDisabled()
    await user.type(screen.getByTestId('risk-glob-2'), 'x')
    expect(screen.queryByTestId('risk-glob-error-2')).toBeNull()
    await user.clear(screen.getByTestId('risk-high-lines'))
    await user.type(screen.getByTestId('risk-high-lines'), '100')
    expect(screen.getByTestId('risk-thresholds-error')).toHaveTextContent('must not be above')
    expect(screen.getByTestId('risk-save')).toBeDisabled()
    expect(screen.getByTestId('risk-preview')).toHaveTextContent('Fix the rules above')
  })

  it('scores an unsaved edit, before it is saved', async () => {
    const user = userEvent.setup()
    renderIt()
    await screen.findByTestId('risk-preview-total')
    m.previewRiskRules.mockResolvedValue({ ...PREVIEW, would_wait: 9 })
    await user.click(screen.getByTestId('risk-add'))
    await user.type(screen.getByTestId('risk-glob-2'), 'src/**')
    await waitFor(() => expect(m.previewRiskRules.mock.calls.at(-1)![1].paths.at(-1)).toEqual({ glob: 'src/**', level: 'medium' }))
    await waitFor(() => expect(screen.getByTestId('risk-preview-total')).toHaveTextContent('9 of 31'))
    const last = m.previewRiskRules.mock.calls.at(-1)!
    expect(last[2]).toBe(false)
    expect(m.putRiskRules).not.toHaveBeenCalled()
  })

  it('reads the older PRs from GitHub only when asked', async () => {
    const user = userEvent.setup()
    m.previewRiskRules.mockResolvedValueOnce({ ...PREVIEW, missing: 3 })
    renderIt()
    await screen.findByTestId('risk-preview-missing')
    expect(m.previewRiskRules.mock.calls.every((c) => c[2] === false)).toBe(true)
    await user.click(screen.getByTestId('risk-preview-load'))
    await waitFor(() => expect(m.previewRiskRules.mock.calls.at(-1)![2]).toBe(true))
  })

  it('asks the server to refresh once: a later edit does not', async () => {
    const user = userEvent.setup()
    m.previewRiskRules.mockResolvedValueOnce({ ...PREVIEW, missing: 3 })
    renderIt()
    await screen.findByTestId('risk-preview-missing')
    await user.click(screen.getByTestId('risk-preview-load'))
    await waitFor(() => expect(m.previewRiskRules.mock.calls.at(-1)![2]).toBe(true))
    await waitFor(() => expect(screen.queryByTestId('risk-preview-missing')).toBeNull())
    await user.click(screen.getByTestId('risk-add'))
    await user.type(screen.getByTestId('risk-glob-2'), 'src/**')
    await waitFor(() => expect(m.previewRiskRules.mock.calls.at(-1)![1].paths.at(-1)).toEqual({ glob: 'src/**', level: 'medium' }))
    expect(m.previewRiskRules.mock.calls.at(-1)![2]).toBe(false)
  })

  it('shows the first 20 merged PRs and the rest on request, in a scrolling list', async () => {
    const user = userEvent.setup()
    const item = (n: number) => ({ ...PREVIEW.items[0], number: n, pr: n + 100 })
    m.previewRiskRules.mockResolvedValue({ ...PREVIEW, total: 25, items: Array.from({ length: 25 }, (_, i) => item(i + 1)) })
    renderIt()
    await screen.findByTestId('risk-preview-item-1')
    expect(screen.queryByTestId('risk-preview-item-21')).toBeNull()
    expect(screen.getByTestId('risk-preview-list').className).not.toContain('overflow-y-auto')
    await user.click(screen.getByTestId('risk-preview-all'))
    expect(screen.getByTestId('risk-preview-item-25')).toBeInTheDocument()
    expect(screen.getByTestId('risk-preview-list').className).toContain('max-h-96')
    expect(screen.queryByTestId('risk-preview-all')).toBeNull()
  })

  it('shows the first reason, "+N more" and all of them in a details', async () => {
    const reasons = [
      { kind: 'rule' as const, level: 'high' as const, text: 'touches ci.yml (rule)' },
      { kind: 'rule' as const, level: 'medium' as const, text: 'touches package.json (rule)' },
      { kind: 'rule' as const, level: 'medium' as const, text: '900 lines changed' },
    ]
    m.previewRiskRules.mockResolvedValue({ ...PREVIEW, items: [{ ...PREVIEW.items[0], reasons }] })
    renderIt()
    const item = await screen.findByTestId('risk-preview-item-12')
    expect(screen.getByTestId('risk-preview-more-12')).toHaveTextContent('+2 more')
    expect(item).toHaveTextContent('All 3 reasons')
    expect(item).toHaveTextContent('900 lines changed')
  })
})
