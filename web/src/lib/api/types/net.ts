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

// The gauge loop (server/src/mifal/schemas/net_loop.py) and the surface map (net_surface_map.py)
export type ChildKind = 'harness' | 'scenario' | 'gap'
export type ChildStatus = 'open' | 'in_progress' | 'merged' | 'closed'
export type LoopStatus = 'building_harness' | 'running' | 'paused' | 'targets_met' | 'plateau' | 'budget'
export type PauseReason = 'queued' | 'usage_limit'
export type GaugeName = 'surface' | 'reach' | 'mutation'

export interface Gauges { surface: number | null; reach: number | null; mutation: number | null }
export interface NetRound { n: number; scenarios_added: number; gauges: Gauges; delta: Gauges; cost_usd: number; at: string }
export interface ChildTicket { issue: number; kind: ChildKind; targets: string[]; status: ChildStatus; pr: number | null; cost_usd: number; round: number }
export interface Mutant {
  file: string; line: number; kind: 'flip_condition' | 'drop_call' | 'change_constant'
  before: string; after: string; reached_by: string[]; killed: boolean | null
}
export interface NetLoopState {
  issue: number
  stop: { state: LoopStatus; reason: string }
  gauges: Gauges
  rounds: NetRound[]
  children: ChildTicket[]
  spent_usd: number
  paused_reason: PauseReason | null
  survivors: Mutant[]
  weak: string[]
  uncovered: string[]
  unavailable: Partial<Record<GaugeName, string>>
  round_open: boolean
  check_ticket: number | null
}

export interface SurfaceDetail extends SurfaceItem { scenarios: string[]; reach: string[]; survivors: Mutant[] }
export interface SurfaceMap { items: SurfaceDetail[] }
