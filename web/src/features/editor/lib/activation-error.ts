import { HttpError } from '@/lib/api/client'
import type { ActivationError, ValidationIssue } from '@/lib/api/types'

/** Parses a 422 ActivationError (publish with activate, or PUT …/active); null for any other error. */
export function parseActivationError(err: unknown): { detail: string; issues: ValidationIssue[] } | null {
  if (!(err instanceof HttpError) || err.status !== 422) return null
  const body = err.body as Partial<ActivationError> | undefined
  const issues = Array.isArray(body?.issues) ? body.issues : []
  const detail = typeof body?.detail === 'string' ? body.detail : err.message
  return { detail, issues }
}
