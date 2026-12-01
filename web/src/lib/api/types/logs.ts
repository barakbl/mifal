// =============================================================================================
// Server logs (docs/logging.md)
export type LogLevel = 'DEBUG' | 'INFO' | 'WARNING' | 'ERROR' | 'CRITICAL'

/** `GET /entries/{ref}`: an entry found by its ID and where it lives */
export interface EntryHit {
  ref: string
  kind: 'log' | 'ev' | 'tr'
  id: string
  entry: Record<string, unknown>
  where: { file?: string; ticket?: string; seq?: number; step?: string; agent?: number; line?: number }
}

export interface LogEntry {
  id?: string | null
  refs?: string[]
  ts: string
  level: LogLevel | string
  logger: string
  message: string
  repo: string | null
  exc?: string | null
}

export interface LogsView {
  entries: LogEntry[]
  truncated: boolean
}

export interface LogsParams {
  level?: LogLevel
  q?: string
  limit?: number
  /** only the line with this id, or lines that reference it */
  id?: string
}
