import { screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { buildRun } from './fixtures'
import { RunHeader } from './RunHeader'
import { renderWithProviders } from './testUtils'

const WARNING = 'This workflow has no Spec review: the result will not be compared with the design (docs/workflows.md, Spec review).'

describe('run warnings (#940)', () => {
  it('shows each warning of the run under the header', () => {
    renderWithProviders(<RunHeader detail={buildRun({ warnings: [WARNING] })} runs={[]} onSelectSeq={vi.fn()} onGotoStep={vi.fn()} />)
    expect(screen.getByTestId('run-warning')).toHaveTextContent(WARNING)
  })

  it('shows nothing for a run without warnings', () => {
    renderWithProviders(<RunHeader detail={buildRun()} runs={[]} onSelectSeq={vi.fn()} onGotoStep={vi.fn()} />)
    expect(screen.queryByTestId('run-warning')).toBeNull()
  })
})
