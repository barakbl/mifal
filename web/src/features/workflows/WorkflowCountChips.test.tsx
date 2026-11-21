import { screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { TYPES, wf } from './testData'
import { WorkflowCountChips } from './WorkflowCountChips'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listWorkflowTypes: vi.fn() } }
})

beforeEach(() => {
  ;(api.listWorkflowTypes as unknown as ReturnType<typeof vi.fn>).mockResolvedValue(TYPES)
})

describe('WorkflowCountChips', () => {
  it('shows ready + running per workflow, linking to its board', async () => {
    const c = (id: string, ready: number, running: number) => wf(id, 1, { counts: { ready, running } }).counts
    renderApp(<WorkflowCountChips repo="widgets" workflows={[c('a', 2, 1), c('b', 0, 0)]} link />)
    expect(await screen.findByTestId('workflow-count-a')).toHaveTextContent('3')
    expect(screen.getByTestId('workflow-count-a')).toHaveAttribute('href', '/r/widgets/w/a')
    expect(screen.getByTestId('workflow-count-b')).toHaveTextContent('0')
  })

  it('names the workflows when asked (two of one type look alike otherwise)', async () => {
    const list = ['a', 'b'].map((id) => wf(id, 1).counts)
    renderApp(<WorkflowCountChips repo="widgets" workflows={list} names />)
    expect(await screen.findByTestId('workflow-count-a')).toHaveTextContent(list[0].name)
    expect(screen.getByTestId('workflow-count-b')).toHaveTextContent(list[1].name)
  })

  it('collapses the overflow', async () => {
    const list = ['a', 'b', 'c'].map((id) => wf(id, 1).counts)
    renderApp(<WorkflowCountChips repo="widgets" workflows={list} max={2} />)
    expect(await screen.findByText('+1')).toBeInTheDocument()
  })
})
