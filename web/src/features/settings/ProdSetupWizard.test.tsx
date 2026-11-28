import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api, HttpError } from '@/lib/api/client'
import type { ProdSetupChatResponse, ProdSetupSettings } from '@/lib/api/types'
import { ProdSetupWizard } from './ProdSetupWizard'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { prodSetupChat: vi.fn(), prodSetupApply: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const BASE: ProdSetupSettings = {
  url: '', toggles_base: '', admin_token_env: null, smoke_token_env: null, deploy_timeout_s: 600, logs: null, env_names: [], write_deploy_script: true,
}
const FIRST: ProdSetupChatResponse = {
  reply: 'What is the public URL?', ready: false, settings: BASE,
  items: [{ key: 'url', label: 'Production URL', why: 'Found in the Dockerfile', how_to: 'Give the https URL', status: 'needed' }],
}
const READY: ProdSetupChatResponse = {
  reply: 'All set.', ready: true,
  settings: { ...BASE, url: 'https://app.example.com', admin_token_env: 'PROD_ADMIN_TOKEN' },
  items: [{ ...FIRST.items[0], status: 'answered' }],
}

function renderIt() {
  return renderApp(<ProdSetupWizard repo="widgets" open onOpenChange={() => {}} />)
}

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
})

describe('ProdSetupWizard', () => {
  it('starts the chat, explains the found settings and shows the answer in the checklist', async () => {
    m.prodSetupChat.mockResolvedValueOnce(FIRST).mockResolvedValueOnce(READY)
    renderIt()
    expect(await screen.findByText('What is the public URL?')).toBeInTheDocument()
    expect(m.prodSetupChat).toHaveBeenCalledWith('widgets', { messages: [], settings: BASE })
    expect(screen.getByTestId('prod-wizard-item')).toHaveTextContent('Give the https URL')
    expect(screen.getByTestId('prod-wizard-review')).toBeDisabled()
    await userEvent.type(screen.getByTestId('prod-wizard-input'), 'https://app.example.com')
    await userEvent.click(screen.getByRole('button', { name: 'Send' }))
    expect(await screen.findByText('All set.')).toBeInTheDocument()
    expect(m.prodSetupChat).toHaveBeenLastCalledWith('widgets', {
      messages: [{ role: 'assistant', content: 'What is the public URL?' }, { role: 'user', content: 'https://app.example.com' }],
      settings: BASE,
    })
    expect(screen.getByTestId('prod-wizard-item')).toHaveAttribute('data-status', 'answered')
    expect(screen.getByTestId('prod-wizard-review')).toBeEnabled()
  })

  it('shows an error with a retry', async () => {
    m.prodSetupChat.mockRejectedValueOnce(new Error('agent down')).mockResolvedValueOnce(FIRST)
    renderIt()
    expect(await screen.findByTestId('prod-wizard-error')).toHaveTextContent('agent down')
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('What is the public URL?')).toBeInTheDocument()
  })

  it('shows the summary and applies only after confirming', async () => {
    m.prodSetupChat.mockResolvedValue(READY)
    m.prodSetupApply.mockResolvedValue({ written: ['.mifal/prod/deploy.sh', '.mifal/prod/prod.yaml'], env_allow: ['PROD_ADMIN_TOKEN'] })
    renderIt()
    await userEvent.click(await screen.findByTestId('prod-wizard-review'))
    const summary = screen.getByTestId('prod-wizard-summary')
    expect(summary).toHaveTextContent('https://app.example.com')
    expect(summary).toHaveTextContent('PROD_ADMIN_TOKEN')
    expect(m.prodSetupApply).not.toHaveBeenCalled()
    await userEvent.click(screen.getByTestId('prod-wizard-apply'))
    await waitFor(() => expect(m.prodSetupApply).toHaveBeenCalledWith('widgets', { settings: READY.settings, overwrite: false }))
    expect(await screen.findByTestId('prod-wizard-done')).toHaveTextContent('prod.yaml')
  })

  it('offers an overwrite when the config file already exists', async () => {
    m.prodSetupChat.mockResolvedValue(READY)
    m.prodSetupApply.mockRejectedValueOnce(new HttpError(409, 'prod.yaml already exists')).mockResolvedValueOnce({ written: [], env_allow: [] })
    renderIt()
    await userEvent.click(await screen.findByTestId('prod-wizard-review'))
    await userEvent.click(screen.getByTestId('prod-wizard-apply'))
    expect(await screen.findByTestId('prod-wizard-apply-error')).toHaveTextContent('already exists')
    await userEvent.click(screen.getByRole('button', { name: 'Overwrite and apply' }))
    await waitFor(() => expect(m.prodSetupApply).toHaveBeenLastCalledWith('widgets', { settings: READY.settings, overwrite: true }))
  })
})
