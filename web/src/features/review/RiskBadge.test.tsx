import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import { RiskBadge } from './RiskBadge'

const wrap = (ui: React.ReactElement) => render(<TooltipProvider>{ui}</TooltipProvider>)

describe('RiskBadge', () => {
  it('shows the Planner level without a diff risk', () => {
    wrap(<RiskBadge risk={{ level: 'low', note: 'small' }} />)
    expect(screen.getByTestId('risk-badge')).toHaveAttribute('data-risk', 'low')
  })

  it('shows the effective level and the reason when the diff is stricter', () => {
    wrap(
      <RiskBadge
        risk={{ level: 'medium', note: 'small' }}
        effective={{ level: 'high', planner_level: 'medium', diff_level: 'high', mode: 'observe', reason: 'High: touches `.github/workflows/ci.yml` (rule). The Planner said medium.' }}
      />,
    )
    const badge = screen.getByTestId('risk-badge')
    expect(badge).toHaveAttribute('data-risk', 'high')
    expect(badge).toHaveAttribute('aria-label', expect.stringContaining('The Planner said medium.'))
    expect(badge).toHaveAttribute('aria-label', expect.stringContaining('Observe: the merge rules still use the Planner’s level.'))
  })

  it('does not add the observe note in enforce mode', () => {
    wrap(<RiskBadge risk={{ level: 'medium', note: '' }} effective={{ level: 'high', planner_level: 'medium', diff_level: 'high', mode: 'enforce', reason: 'High: x.' }} />)
    expect(screen.getByTestId('risk-badge').getAttribute('aria-label')).not.toContain('Observe')
  })
})
