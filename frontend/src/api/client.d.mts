import type { ClaimInput, ClaimResult } from '../types'

export class ApiRequestError extends Error {
  status: number | null
  fieldErrors: string[]
}

export function getApiHealth(options?: { baseUrl?: string; fetchImpl?: typeof fetch; timeoutMs?: number }): Promise<{ status: 'ok' }>
export function checkClaim(payload: ClaimInput, options?: { baseUrl?: string; fetchImpl?: typeof fetch; timeoutMs?: number }): Promise<ClaimResult>
