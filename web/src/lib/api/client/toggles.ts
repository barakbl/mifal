import type {
  CleanupTicket,
  FeatureToggle,
  FeaturesView,
  HistoryEntry,
  MachineIpResult,
  Tester,
  TestersView,
  ToggleState,
  ToggleView,
  TogglesView,
} from '../types'
import { enc, req } from './http'

export const togglesApi = {
  // feature toggles across services (docs/toggles.md); tokens stay on the server
  getToggles: () => req<TogglesView>('GET', '/api/toggles'),
  setToggle: (repo: string, name: string, body: { state?: ToggleState; description?: string }) =>
    req<ToggleView>('PUT', `/api/toggles/${enc(repo)}/${enc(name)}`, body),
  getToggleHistory: (repo: string, name: string) => req<HistoryEntry[]>('GET', `/api/toggles/${enc(repo)}/${enc(name)}/history`),
  // mifal's own toggles (docs/toggles.md): the same model, backed by the home database
  getFeatures: () => req<FeaturesView>('GET', '/api/features'),
  setFeature: (name: string, body: { state?: ToggleState; description?: string }) =>
    req<FeatureToggle>('PUT', `/api/features/${enc(name)}`, body),
  getFeatureHistory: (name: string) => req<HistoryEntry[]>('GET', `/api/features/${enc(name)}/history`),
  createFeatureCleanup: (name: string) => req<CleanupTicket>('POST', `/api/features/${enc(name)}/cleanup-ticket`),
  deleteFeature: (name: string) => req<void>('DELETE', `/api/features/${enc(name)}`),
  markFeaturesSeen: () => req<FeaturesView>('POST', '/api/features/seen'),
  getTesters: (repo: string) => req<TestersView>('GET', `/api/toggles/${enc(repo)}/testers`),
  refreshMachineIp: (repo: string) => req<MachineIpResult>('POST', `/api/toggles/${enc(repo)}/testers/machine`),
  putTesters: (repo: string, testers: Tester[]) => req<TestersView>('PUT', `/api/toggles/${enc(repo)}/testers`, { testers }),
  createCleanupTicket: (repo: string, name: string) =>
    req<CleanupTicket>('POST', `/api/toggles/${enc(repo)}/${enc(name)}/cleanup-ticket`),
}

/** Query keys; every repo-scoped key starts with `['repo', repo]` (see `./index.ts`). */
export const togglesKeys = {
  toggles: () => ['toggles'] as const,
  features: () => ['features'] as const,
  featureHistory: (name: string) => ['features', name, 'history'] as const,
  toggleHistory: (repo: string, name: string) => ['toggles', repo, name, 'history'] as const,
}
