import type { ClaimInput, ClaimResult, LocalClaimRecord } from '../types'

export const CLAIM_HISTORY_KEY: string
export const CLAIM_ID_COUNTER_KEY: string
export const PENDING_SUBMISSION_KEY: string
export function loadClaimHistory(storage: Storage | undefined, membershipId?: string): { entries: LocalClaimRecord[]; available: boolean }
export function generateClaimId(storage?: Storage, now?: Date, membershipId?: string): string
export function saveClaimResult(result: ClaimResult, claim: ClaimInput, membershipId: string, storage?: Storage): { saved: boolean; record?: LocalClaimRecord }
export function clearClaimHistory(storage: Storage | undefined, membershipId?: string): boolean
export function getPendingSubmissionId(membershipId?: string, storage?: Storage): string
export function setPendingSubmissionId(membershipId: string, claimId: string, storage?: Storage): boolean
export function clearPendingSubmissionId(membershipId?: string, storage?: Storage): boolean
