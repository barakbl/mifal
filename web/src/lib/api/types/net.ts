// Safety net (mirrors server/src/mifal/schemas/net.py; docs/safety-net.md)
export type NetScope = 'repo' | 'paths' | 'area'
export type NetState = 'surveying' | 'ready' | 'failed' | 'approved' | 'closed'
export type SurfaceKind = 'http_route' | 'cli_command' | 'web_page' | 'web_action' | 'tui_key' | 'file_or_db_write' | 'outside_call'
export type SurfaceStatus = 'covered' | 'weak' | 'missing'
export type ServiceStrategy = 'repo_fake_mode' | 'record_replay_proxy' | 'hand_written_fake'

export interface NetTargets { surface: number; reach: number; mutation: number }
export interface SurfaceItem { id: string; kind: SurfaceKind; name: string; area: string; status: SurfaceStatus }
export interface OutsideService { name: string; strategy: ServiceStrategy }
export interface HarnessPlan { action: 'reuse' | 'build'; folder: string; note: string }
export interface LanguageGauges { language: string; reach_available: boolean; mutation_available: boolean; tool: string }

export interface Survey {
  summary: string
  languages: LanguageGauges[]
  surfaces: SurfaceItem[]
  counts: Partial<Record<SurfaceKind, number>>
  outside_services: OutsideService[]
  harness: HarnessPlan | null
  targets: NetTargets
  plateau_rounds: number
  budget_usd: number
  allowed_differences: string[]
  reason: string
}

export interface NetView {
  issue: number
  state: NetState
  scope: NetScope
  paths: string[]
  area: string
  harness_issue: number | null
  survey: Survey | null
}

export interface StartNetRequest { scope: NetScope; paths?: string[]; area?: string }
export interface ApproveNetRequest { targets?: NetTargets; plateau_rounds?: number; budget_usd?: number; allowed_differences?: string[] }
