import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { StudioState } from '@/lib/api/types'
import { OptionsSetup } from './OptionsSetup'

const h = vi.hoisted(() => ({ propose: vi.fn(), toast: vi.fn(), plan: undefined as unknown, profile: undefined as unknown, make: vi.fn() }))
vi.mock('@/lib/repo', () => ({ useRepoId: () => 'acme/shop' }))
vi.mock('sonner', () => ({ toast: h.toast }))
vi.mock('./hooks', () => ({
  useBrief: () => ({ data: { approved: true, has_ui: true } }),
  useOptionsPlan: () => ({ data: h.plan }),
  useProposeDirections: () => ({ mutate: h.propose, isPending: false }),
  useStartOptions: () => ({ mutate: vi.fn(), isPending: false }),
  useDesignProfile: () => ({ data: h.profile }),
  useRefreshDesignProfile: () => ({ mutate: h.make, isPending: false }),
}))

const state = { status: 'waiting', remaining_usd: 20, paused: false } as unknown as StudioState
const PROPOSED = { options: [{ name: 'Dense table', direction: 'One table' }, { name: 'Cards', direction: 'Cards and a drawer' }] }

beforeEach(() => {
  vi.resetAllMocks()
  h.plan = undefined
  h.profile = undefined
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

describe('Rebuild and the count radios', () => {
  it('a rebuild starts from the directions of the active round', async () => {
    h.plan = { current: 2, rounds: [{ n: 2, brief_sha: '', options: [
      { id: 'a', name: 'Dense table', direction: 'One table', round: 2 }, { id: 'b', name: 'Cards', direction: 'Cards', round: 2 }, { id: 'c', name: 'Board', direction: 'Columns', round: 2 },
    ] }] }
    render(<OptionsSetup number={9} state={state} rebuild />)
    expect(await screen.findByLabelText('Option 3 name')).toHaveValue('Board')
    expect(screen.getByLabelText('Option 1 direction')).toHaveValue('One table')
    expect(screen.getByTestId('count-3')).toHaveAttribute('aria-checked', 'true')
  })

  it('the arrow keys move between the counts; only the chosen one is a tab stop', async () => {
    render(<OptionsSetup number={9} state={state} />)
    expect(screen.getByTestId('count-2')).toHaveAttribute('tabindex', '0')
    expect(screen.getByTestId('count-1')).toHaveAttribute('tabindex', '-1')
    screen.getByTestId('count-2').focus()
    await userEvent.keyboard('{ArrowRight}')
    expect(screen.getByTestId('count-3')).toHaveAttribute('aria-checked', 'true')
    await userEvent.keyboard('{ArrowRight}')
    expect(screen.getByTestId('count-1')).toHaveAttribute('aria-checked', 'true')
  })
})

describe('The design profile notice (#1303)', () => {
  it('says there is no profile before the options are built, with a button that makes one', async () => {
    h.profile = { exists: false, stale: false, running: false }
    render(<OptionsSetup number={9} state={state} />)
    expect(screen.getByTestId('profile-notice')).toHaveTextContent('no design profile')
    await userEvent.click(screen.getByTestId('make-profile'))
    expect(h.make).toHaveBeenCalled()
  })

  it('says the profile is old, and shows nothing for a current one or while the profile is unknown', () => {
    h.profile = { exists: true, stale: true, running: false }
    const { unmount } = render(<OptionsSetup number={9} state={state} />)
    expect(screen.getByTestId('make-profile')).toHaveTextContent('Refresh the design profile')
    unmount()
    h.profile = { exists: true, stale: false, running: false }
    const second = render(<OptionsSetup number={9} state={state} />)
    expect(screen.queryByTestId('profile-notice')).toBeNull()
    second.unmount()
    h.profile = undefined
    render(<OptionsSetup number={9} state={state} />)
    expect(screen.queryByTestId('profile-notice')).toBeNull()
  })

  it('does not show it in the rebuild dialog', () => {
    h.profile = { exists: false, stale: false, running: false }
    render(<OptionsSetup number={9} state={state} rebuild />)
    expect(screen.queryByTestId('profile-notice')).toBeNull()
  })
})
