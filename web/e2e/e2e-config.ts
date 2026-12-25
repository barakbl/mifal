import os from 'node:os'
import path from 'node:path'

/** What one e2e run owns: its two ports, the folder everything else lives in and the toggle service's database. */
export interface E2EConfig {
  port: number
  togglesPort: number
  root: string
  togglesDb: string
}

/** The toggle database's folder inside the root: prepare.ts wipes the root but leaves this one (the toggle service starts beside it). */
export const TOGGLES_DIR = 'toggles'

type Env = Record<string, string | undefined>
const set = (v: string | undefined) => (v === undefined || v === '' ? undefined : v)

/**
 * The ports and folders of an e2e run (#1348), from the environment:
 * - app port: `PHONE_AUDIT_PORT`, then `MIFAL_PORT_BASE` (the first port of the block mifal gives every step), then 8790;
 * - toggle service (server/tests/fake_toggle_service.py): `E2E_TOGGLES_PORT`, else the port after the app's (8791 by default);
 * - root folder: `PHONE_AUDIT_ROOT`, else `mifal-e2e-multi` in `MIFAL_TEST_TMP` (the step's own temp folder), else in the OS temp dir;
 * - the toggle database always lives inside the root folder (in `toggles/`, which the wipe of the root keeps because the service starts beside it), so two runs never share it.
 * Pure: the environment and the temp dir are arguments, so a test can run it with two sets of values.
 */
export function e2eConfig(env: Env = process.env, tmpdir: string = os.tmpdir()): E2EConfig {
  const port = Number(set(env.PHONE_AUDIT_PORT) ?? set(env.MIFAL_PORT_BASE) ?? 8790)
  const togglesPort = Number(set(env.E2E_TOGGLES_PORT) ?? port + 1)
  const root = set(env.PHONE_AUDIT_ROOT) ?? path.join(set(env.MIFAL_TEST_TMP) ?? tmpdir, 'mifal-e2e-multi')
  return { port, togglesPort, root, togglesDb: path.join(root, TOGGLES_DIR, 'toggles.db') }
}

/** The account the fake GitHub says mifal runs as. The e2e tickets are written by it: a ticket of another author asks for the owner's OK before it starts (docs/security.md). */
export const VIEWER = 'mifal-bot'
