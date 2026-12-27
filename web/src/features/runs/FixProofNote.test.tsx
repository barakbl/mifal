import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { FixProof } from '@/lib/api/types'
import { FixProofNote } from './FixProofNote'

const proof = (over: Partial<FixProof>): FixProof => ({ state: 'not_proven', tests: ['tests/t.py::t'], tried: [], ...over })

describe('FixProofNote', () => {
  it('renders nothing for a run that is not a flaky-test fix', () => {
    const { container } = render(<FixProofNote record={{ fix_proof: null }} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('says the fix is proven, and how', () => {
    render(<FixProofNote record={{ fix_proof: proof({ state: 'proven', how: 'seed', seed: 7, proof_test: 'tests/t.py::t' }) }} />)
    expect(screen.getByTestId('fix-proof')).toHaveAttribute('data-state', 'proven')
    expect(screen.getByText(/Fix proven/)).toHaveTextContent('seed 7')
  })

  it('says "Fix not proven" with what was tried folded away', () => {
    render(<FixProofNote record={{ fix_proof: proof({ tried: ['200 seeds on the merge base: no failure'] }) }} />)
    expect(screen.getByText(/Fix not proven/)).toBeInTheDocument()
    expect(screen.getByText('What was tried')).toBeInTheDocument()
    expect(screen.getByText('200 seeds on the merge base: no failure')).toBeInTheDocument()
  })

  it('gives the reason when the fix could not be checked', () => {
    render(<FixProofNote record={{ fix_proof: proof({ reason: 'the flaky test is not a pytest test' }) }} />)
    expect(screen.getByText(/the flaky test is not a pytest test/)).toBeInTheDocument()
    expect(screen.queryByText('What was tried')).toBeNull()
  })
})
