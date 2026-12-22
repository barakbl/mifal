import type {
  SandboxApplyResult,
  SandboxDraft,
  SandboxProofJob,
  SandboxSetupChatRequest,
  SandboxSetupChatResponse,
  SandboxTestResult,
  SandboxView,
  SshAccessResult,
  SshConfigBlock,
  SshPrereqResult,
  SshSpec,
} from '../types'
import { enc, r, req } from './http'

export const sandboxesApi = {
  getSandboxes: (repo: string) => req<SandboxView[]>('GET', r(repo, '/sandboxes')),
  testSandbox: (repo: string, name: string) => req<SandboxTestResult>('POST', r(repo, `/sandboxes/${enc(name)}/test`)),
  deleteSandbox: (repo: string, name: string) => req<{ deleted: string }>('DELETE', r(repo, `/sandboxes/${enc(name)}`)),
  setDefaultSandbox: (repo: string, name: string) => req<SandboxView[]>('PUT', r(repo, '/sandboxes/default'), { name }),
  sandboxSetupChat: (repo: string, body: SandboxSetupChatRequest) => req<SandboxSetupChatResponse>('POST', r(repo, '/sandboxes/setup/chat'), body),
  sandboxSetupProof: (repo: string, draft: SandboxDraft) => req<SandboxProofJob>('POST', r(repo, '/sandboxes/setup/proof'), { draft }),
  getSandboxSetupProof: (repo: string, id: string) => req<SandboxProofJob>('GET', r(repo, `/sandboxes/setup/proof/${enc(id)}`)),
  sandboxSetupApply: (repo: string, draft: SandboxDraft, overwrite: boolean) => req<SandboxApplyResult>('POST', r(repo, '/sandboxes/setup/apply'), { draft, overwrite }),
  sandboxSshAccess: (repo: string, spec: SshSpec) => req<SshAccessResult>('POST', r(repo, '/sandboxes/ssh/access'), spec),
  sandboxSshPrerequisites: (repo: string, spec: SshSpec) => req<SshPrereqResult>('POST', r(repo, '/sandboxes/ssh/prerequisites'), spec),
  sandboxSshConfigBlock: (repo: string, spec: SshSpec) => req<SshConfigBlock>('POST', r(repo, '/sandboxes/ssh/config-block'), spec),
  sandboxSshConfigBlockWrite: (repo: string, spec: SshSpec, confirm: boolean) =>
    req<SshConfigBlock>('POST', r(repo, '/sandboxes/ssh/config-block/write'), { ...spec, confirm }),
}

/** Query keys; every repo-scoped key starts with `['repo', repo]` (see `./index.ts`). */
export const sandboxesKeys = {
  sandboxes: (repo: string) => ['repo', repo, 'sandboxes'] as const,
  sandboxProof: (repo: string, id: string) => ['repo', repo, 'sandboxes', 'proof', id] as const,
}
