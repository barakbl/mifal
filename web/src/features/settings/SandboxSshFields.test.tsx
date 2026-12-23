import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it } from 'vitest'
import { renderApp } from '@/features/repos/testUtils'
import type { SshSpec } from '@/lib/api/types'
import { EMPTY_SSH, SandboxSshFields } from './SandboxSshFields'

function Harness() {
  const [v, setV] = useState<SshSpec>({ ...EMPTY_SSH, host: 'box', remote_dir: '~/sb/app', remote_port: 8080 })
  return <SandboxSshFields repo="widgets" value={v} onChange={setV} template="process" />
}

describe('SandboxSshFields', () => {
  it('keeps non-numeric port text visible and flags it', async () => {
    renderApp(<Harness />)
    const port = screen.getByLabelText('SSH port')
    await userEvent.type(port, '22x')
    expect(port).toHaveValue('22x')
    await userEvent.click(screen.getByTestId('sandbox-ssh-check-access'))
    expect(screen.getByText('1 to 65535.')).toBeInTheDocument()
  })

  it('lets the disk size be cleared and says "Enter a size"', async () => {
    renderApp(<Harness />)
    const disk = screen.getByLabelText('Free disk needed (MB)')
    expect(disk).toHaveValue('2048')
    await userEvent.clear(disk)
    expect(disk).toHaveValue('')
    expect(disk).toHaveAttribute('placeholder', '2048')
    await userEvent.click(screen.getByTestId('sandbox-ssh-check-host'))
    expect(screen.getByText('Enter a size')).toBeInTheDocument()
  })

  it('says under Advanced that Address and Ship are not saved, and the ship select has the focus ring classes', () => {
    renderApp(<Harness />)
    expect(screen.getByTestId('sandbox-ssh-advanced-hint')).toHaveTextContent('not saved in sandbox.yaml')
    expect(screen.getByLabelText('Ship the commit by').className).toContain('focus-visible:ring-3')
  })
})
