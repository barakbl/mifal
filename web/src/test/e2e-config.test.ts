import os from 'node:os'
import path from 'node:path'
import { describe, expect, it } from 'vitest'
import { e2eConfig } from '../../e2e/e2e-config.ts'

// #1348: two runs at once get their own block of ports and their own temp folder (MIFAL_PORT_BASE, MIFAL_TEST_TMP);
// without the variables the suite still uses 8790/8791 and the OS temp dir.
const TMP = path.join(os.tmpdir(), 'x-tmp')

describe('e2eConfig', () => {
  it('without variables keeps the fixed ports and the OS temp dir', () => {
    expect(e2eConfig({}, TMP)).toEqual({
      port: 8790, togglesPort: 8791, root: path.join(TMP, 'mifal-e2e-multi'), togglesDb: path.join(TMP, 'mifal-e2e-multi', 'toggles', 'toggles.db'),
    })
  })

  it('two steps with their own block differ in ports, root folder and toggle database', () => {
    const a = e2eConfig({ MIFAL_PORT_BASE: '21000', MIFAL_TEST_TMP: '/tmp/port-block-0' }, TMP)
    const b = e2eConfig({ MIFAL_PORT_BASE: '21010', MIFAL_TEST_TMP: '/tmp/port-block-1' }, TMP)
    expect(a).toEqual({ port: 21000, togglesPort: 21001, root: '/tmp/port-block-0/mifal-e2e-multi', togglesDb: '/tmp/port-block-0/mifal-e2e-multi/toggles/toggles.db' })
    expect(b.port).not.toBe(a.port)
    expect(b.togglesPort).not.toBe(a.togglesPort)
    expect(b.root).not.toBe(a.root)
    expect(b.togglesDb).not.toBe(a.togglesDb)
  })

  it('the toggle database is always inside the root folder', () => {
    for (const env of [{}, { MIFAL_TEST_TMP: '/t' }, { PHONE_AUDIT_ROOT: '/r/e2e' }, { PHONE_AUDIT_ROOT: '/r/e2e', MIFAL_TEST_TMP: '/t' }]) {
      const c = e2eConfig(env, TMP)
      expect(path.dirname(path.dirname(c.togglesDb))).toBe(c.root)
    }
  })

  it('PHONE_AUDIT_PORT and PHONE_AUDIT_ROOT win over the block; E2E_TOGGLES_PORT over the next port', () => {
    const c = e2eConfig(
      { PHONE_AUDIT_PORT: '9100', PHONE_AUDIT_ROOT: '/shots/e2e', E2E_TOGGLES_PORT: '9200', MIFAL_PORT_BASE: '21000', MIFAL_TEST_TMP: '/t' }, TMP,
    )
    expect(c).toEqual({ port: 9100, togglesPort: 9200, root: '/shots/e2e', togglesDb: '/shots/e2e/toggles/toggles.db' })
    expect(e2eConfig({ PHONE_AUDIT_PORT: '9100' }, TMP).togglesPort).toBe(9101)
  })

  it('an empty variable counts as unset', () => {
    expect(e2eConfig({ PHONE_AUDIT_PORT: '', MIFAL_PORT_BASE: '', MIFAL_TEST_TMP: '' }, TMP).port).toBe(8790)
  })
})
