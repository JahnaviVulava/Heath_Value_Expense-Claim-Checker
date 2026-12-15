import type { ClaimAIExplanation, ClaimInput, ClaimResult } from '../types'

export class ApiRequestError extends Error {
  status: number | null
  fieldErrors: string[]
}

export function getApiHealth(options?: { baseUrl?: string; fetchImpl?: typeof fetch; timeoutMs?: number }): Promise<{ status: 'ok' }>
export function checkClaim(payload: ClaimInput, options?: { baseUrl?: string; fetchImpl?: typeof fetch; timeoutMs?: number }): Promise<ClaimResult>
export function getCsrfCookie(name: string): string
export function login(options: { email: string; password: string; baseUrl?: string; fetchImpl?: typeof fetch }): Promise<{ authenticated: true }>
export function getCurrentUser(options?: { baseUrl?: string; fetchImpl?: typeof fetch }): Promise<{ user: { id: string; email: string }; membership: { id: string; company_id: string; company_name: string; employee_id: string | null; roles: string[] } }>
export function getClaimAIExplanation(claimId: string, options?: { baseUrl?: string; fetchImpl?: typeof fetch }): Promise<ClaimAIExplanation>
export function activateAccount(options: { activation_token: string; password: string; baseUrl?: string; fetchImpl?: typeof fetch }): Promise<{ activated: true }>
export function logout(options: { baseUrl?: string; fetchImpl?: typeof fetch; csrfCookieName?: string; csrfHeaderName?: string }): Promise<null>
export function submitAuthenticatedClaim(payload: ClaimInput, options: { baseUrl?: string; fetchImpl?: typeof fetch; csrfCookieName?: string; csrfHeaderName?: string }): Promise<ClaimResult & { persistent_claim_id?: string; workflow_status?: string; review_flags?: Record<string, string>[] }>
