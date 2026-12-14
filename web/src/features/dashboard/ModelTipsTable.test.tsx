import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { renderWithProviders } from '@/features/runs/testUtils'
import { makeTipGroups } from './fixtures'
import { ModelTipsTable } from './ModelTipsTable'

describe('ModelTipsTable', () => {
  it('shows a block per group with its averages and a row per run', () => {
    renderWithProviders(<ModelTipsTable groups={makeTipGroups()} />)
    const g = screen.getByTestId('model-tips-group-tip_opus_ran_sonnet')
    expect(g).toHaveTextContent('tip opus, ran sonnet')
    expect(g).toHaveTextContent('2 runs')
    expect(within(g).getByTestId('model-tips-avg')).toHaveTextContent('Average: 2.5 Coder rounds · 1 CI failures · 2 review rounds · $3.00')
    const rows = within(g).getAllByTestId('model-tips-row')
    expect(rows).toHaveLength(2)
    expect(rows[0]).toHaveTextContent('opus · high')
    expect(rows[0]).toHaveTextContent('sonnet · medium')
    expect(rows[0]).toHaveTextContent('merged')
    expect(within(rows[0]).getByRole('link')).toHaveAttribute('href', '/r/widgets/runs/12/1')
    expect(screen.getByTestId('model-tips-group-matched')).toHaveTextContent('1 run')
  })

  it('lists the runs where the owner chose, and says if the tip was followed', () => {
    const base = makeTipGroups()[0].runs[0]
    const group = { key: 'owner_chose' as const, label: 'owner chose', count: 1, avg_coder_rounds: 1, avg_ci_failures: 0, avg_review_rounds: 1, avg_cost_usd: 2, runs: [{ ...base, owner_change: 'opus · high', followed_tip: false }] }
    renderWithProviders(<ModelTipsTable groups={[group]} />)
    const row = within(screen.getByTestId('model-tips-group-owner_chose')).getByTestId('model-tips-row')
    expect(row).toHaveTextContent('You chose opus · high')
    expect(within(row).getByTestId('model-tips-followed')).toHaveTextContent('Not the tip')
  })

  it('scrolls sideways on a phone', () => {
    renderWithProviders(<ModelTipsTable groups={makeTipGroups()} />)
    expect(screen.getAllByTestId('model-tips-scroll')[0].className).toContain('overflow-x-auto')
  })
})
