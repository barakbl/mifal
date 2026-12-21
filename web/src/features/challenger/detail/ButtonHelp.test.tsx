import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { BUTTON_HELP, BUTTONS, type ButtonKey } from '../lib'
import { ButtonHelp } from './ButtonHelp'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getGlobalSettings: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

function open(buttons: ButtonKey[]) {
  stubMatchMedia(false)
  return renderApp(<><button type="button">outside</button><ButtonHelp buttons={buttons} /></>)
}

beforeEach(() => {
  vi.resetAllMocks()
  m.getGlobalSettings.mockResolvedValue({ challenger: { look_max_usd: 1 } })
})

describe('ButtonHelp', () => {
  it('is a button named "What do these buttons do?" that opens by click and lists only the buttons it is given', async () => {
    open(['do_it', 'dismiss'])
    await userEvent.click(screen.getByRole('button', { name: 'What do these buttons do?' }))
    const pop = await screen.findByTestId('button-help-popover')
    expect(pop).toHaveTextContent('Do it: Puts the note in line for a rewrite.')
    expect(pop).toHaveTextContent('Dismiss: Closes the card. Your reason is kept.')
    expect(screen.queryByTestId('help-look_closer')).toBeNull()
    expect(screen.queryByTestId('help-undo')).toBeNull()
  })

  it('opens by keyboard, and Esc closes it', async () => {
    open(['agree'])
    screen.getByRole('button', { name: 'What do these buttons do?' }).focus()
    await userEvent.keyboard('{Enter}')
    expect(await screen.findByTestId('help-agree')).toHaveTextContent(BUTTON_HELP.agree)
    await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByTestId('button-help-popover')).toBeNull())
  })

  it('a click outside closes it', async () => {
    open(['accept'])
    await userEvent.click(screen.getByRole('button', { name: 'What do these buttons do?' }))
    await screen.findByTestId('button-help-popover')
    await userEvent.click(screen.getByRole('button', { name: 'outside' }))
    await waitFor(() => expect(screen.queryByTestId('button-help-popover')).toBeNull())
  })

  it('Look closer names the look limit in dollars', async () => {
    open(['look_closer'])
    await userEvent.click(screen.getByRole('button', { name: 'What do these buttons do?' }))
    await waitFor(() => expect(screen.getByTestId('help-look_closer')).toHaveTextContent('At most $1.00'))
  })

  it('shows nothing when the card has no buttons', () => {
    open([])
    expect(screen.queryByRole('button', { name: 'What do these buttons do?' })).toBeNull()
  })

  it('has a line for every button name', async () => {
    open(Object.keys(BUTTONS) as ButtonKey[])
    await userEvent.click(screen.getByRole('button', { name: 'What do these buttons do?' }))
    for (const k of Object.keys(BUTTONS)) expect(await screen.findByTestId(`help-${k}`)).toBeInTheDocument()
  })
})
