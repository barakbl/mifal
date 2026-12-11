import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { StudioState } from '@/lib/api/types'
import { OptionsSetup } from './OptionsSetup'

const h = vi.hoisted(() => ({ propose: vi.fn(), toast: vi.fn() }))
vi.mock('sonner', () => ({ toast: h.toast }))
vi.mock('./hooks', () => ({
  useBrief: () => ({ data: { approved: true, has_ui: true } }),
  useProposeDirections: () => ({ mutate: h.propose, isPending: false }),
  useStartOptions: () => ({ mutate: vi.fn(), isPending: false }),
}))

const state = { status: 'waiting', remaining_usd: 20, paused: false } as unknown as StudioState
const PROPOSED = { options: [{ name: 'Dense table', direction: 'One table' }, { name: 'Cards', direction: 'Cards and a drawer' }] }

beforeEach(() => {
  vi.resetAllMocks()
  h.propose.mockImplementation((_n: number, o: { onSuccess: (p: typeof PROPOSED) => void }) => o.onSuccess(PROPOSED))
})

describe('Propose directions', () => {
  it('proposes straight away when nothing was typed', async () => {
    render(<OptionsSetup number={9} state={state} />)
    await userEvent.click(screen.getByTestId('propose-directions'))
    expect(screen.queryByRole('alertdialog')).toBeNull()
    expect(h.propose).toHaveBeenCalled()
    expect(screen.getByLabelText('Option 1 name')).toHaveValue('Dense table')
    expect(h.toast).not.toHaveBeenCalled()
  })

  it('asks before replacing typed text; "Keep mine" leaves it alone', async () => {
    render(<OptionsSetup number={9} state={state} />)
    await userEvent.type(screen.getByLabelText('Option 1 name'), 'Mine')
    await userEvent.type(screen.getByLabelText('Option 2 direction'), 'Mine too')
    await userEvent.click(screen.getByTestId('propose-directions'))
    expect(await screen.findByRole('alertdialog')).toHaveTextContent('Replace your 2 directions?')
    await userEvent.click(screen.getByTestId('propose-replace-cancel'))
    await waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull())
    expect(h.propose).not.toHaveBeenCalled()
    expect(screen.getByLabelText('Option 1 name')).toHaveValue('Mine')
  })

  it('replaces after "Replace", and Undo in the toast puts the typed text back', async () => {
    render(<OptionsSetup number={9} state={state} />)
    await userEvent.type(screen.getByLabelText('Option 1 name'), 'Mine')
    await userEvent.click(screen.getByTestId('propose-directions'))
    await userEvent.click(await screen.findByTestId('propose-replace-yes'))
    await waitFor(() => expect(screen.getByLabelText('Option 1 name')).toHaveValue('Dense table'))
    const [text, opts] = h.toast.mock.calls[0]
    expect(text).toBe('Directions replaced')
    opts.action.onClick()
    await waitFor(() => expect(screen.getByLabelText('Option 1 name')).toHaveValue('Mine'))
    expect(screen.getByLabelText('Option 2 name')).toHaveValue('')
  })
})
