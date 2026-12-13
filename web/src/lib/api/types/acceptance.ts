/** The design acceptance of a design umbrella (server design_acceptance.py); `{}` (no status) before the first check. */
export interface DesignAcceptance {
  status?: 'running' | 'failed' | 'passed' | 'accepted' | 'unavailable' | 'error' | 'exhausted' | 'blocked'
  round?: number
  reason?: string
  flows?: { flow_id: string; title: string; reached: boolean; note: string }[]
  findings?: { severity: string; screen: string; state: string; text: string }[]
  /** the screenshots of the last round, as paths for the screenshot route */
  files?: string[]
}
