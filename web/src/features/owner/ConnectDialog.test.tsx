import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { act } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { askToConnect, cancelConnect } from '@/lib/owner-connect'
import { codeOf, ConnectDialog } from './ConnectDialog'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getOwner: vi.fn(), connectOwner: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.getOwner.mockResolvedValue({ state: 'not_connected', via: null, local_url: 'http://127.0.0.1:4995' })
})
afterEach(() => cancelConnect())

describe('codeOf', () => {
  it('takes the code from a link or a bare code', () => {
    expect(codeOf('http://127.0.0.1:4995/connect#abc123')).toBe('abc123')
    expect(codeOf('  abc123 ')).toBe('abc123')
  })
})

describe('ConnectDialog', () => {
  it('is closed until a write waits, and connects with the pasted link', async () => {
    m.connectOwner.mockResolvedValue({ state: 'connected', via: 'browser', local_url: '' })
    renderApp(<ConnectDialog />)
    expect(screen.queryByTestId('connect-dialog')).toBeNull()
    let done = false
    act(() => { void askToConnect().then(() => { done = true }) })
    await screen.findByTestId('connect-dialog')
    expect(screen.getByTestId('connect-confirm')).toBeDisabled()
    await userEvent.type(screen.getByTestId('connect-input'), 'http://127.0.0.1:4995/connect#abc123')
    await userEvent.click(screen.getByTestId('connect-confirm'))
    await waitFor(() => expect(done).toBe(true))
    expect(m.connectOwner).toHaveBeenCalledWith('abc123')
  })

  it('shows why a link failed and stays open', async () => {
    m.connectOwner.mockRejectedValue(new Error('error: this link was used already or is too old. next: run mifal open again'))
    renderApp(<ConnectDialog />)
    act(() => { void askToConnect().catch(() => {}) })
    await userEvent.type(await screen.findByTestId('connect-input'), 'old')
    await userEvent.click(screen.getByTestId('connect-confirm'))
    expect(await screen.findByTestId('connect-error')).toHaveTextContent('used already')
    expect(screen.getByTestId('connect-dialog')).toBeInTheDocument()
  })

  it('cancel rejects the waiting write', async () => {
    renderApp(<ConnectDialog />)
    let failed = false
    act(() => { void askToConnect().catch(() => { failed = true }) })
    await userEvent.click(await screen.findByTestId('connect-cancel'))
    await waitFor(() => expect(failed).toBe(true))
  })

  it('goes away by itself when another tab connected the browser', async () => {
    m.getOwner.mockResolvedValue({ state: 'connected', via: 'browser', local_url: '' })
    renderApp(<ConnectDialog />)
    let done = false
    act(() => { void askToConnect().then(() => { done = true }) })
    await waitFor(() => expect(done).toBe(true))
  })
})
