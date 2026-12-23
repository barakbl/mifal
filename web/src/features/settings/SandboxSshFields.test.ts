import { describe, expect, it } from 'vitest'
import { EMPTY_SSH, sshErrors, sshReady } from './SandboxSshFields'

const ok = { ...EMPTY_SSH, host: 'box', remote_dir: '~/sb/app', remote_port: 8080 }

describe('sshReady', () => {
  it('needs host, remote folder and remote port', () => {
    expect(sshReady(EMPTY_SSH)).toBe(false)
    expect(sshReady(ok)).toBe(true)
    expect(sshReady(null)).toBe(false)
    expect(Object.keys(sshErrors(EMPTY_SSH)).sort()).toEqual(['host', 'remote_dir', 'remote_port'])
  })
  it.each(['/', '~', '~/', '/srv', '~/a b', '/srv/../x', "~/it's/x", 'relative/dir'])('refuses the remote folder %s', (dir) => {
    expect(sshReady({ ...ok, remote_dir: dir })).toBe(false)
  })
  it('accepts an absolute path with two parts', () => expect(sshReady({ ...ok, remote_dir: '/srv/sb' })).toBe(true))
  it.each(['-oProxyCommand=x', 'a b'])('refuses the host %s', (host) => expect(sshReady({ ...ok, host })).toBe(false))
  it('checks the optional fields only when set', () => {
    expect(sshReady({ ...ok, user: 'a b' })).toBe(false)
    expect(sshReady({ ...ok, identity_file: '-i' })).toBe(false)
    expect(sshReady({ ...ok, ssh_port: 70000 })).toBe(false)
    expect(sshReady({ ...ok, ssh_port: 2222, user: 'ci', identity_file: '~/.ssh/id' })).toBe(true)
  })
})

describe('disk size', () => {
  it('needs a size; 0 turns the check off and is valid', () => {
    expect(sshErrors({ ...ok, min_disk_mb: 0 }).min_disk_mb).toBeUndefined()
    expect(sshErrors({ ...ok, min_disk_mb: Number.NaN }).min_disk_mb).toBe('Enter a size')
    expect(sshReady({ ...ok, min_disk_mb: 512 })).toBe(true)
  })
  it('refuses a port that is not a number', () => {
    expect(sshReady({ ...ok, ssh_port: Number.NaN })).toBe(false)
    expect(sshReady({ ...ok, remote_port: Number.NaN })).toBe(false)
  })
})
