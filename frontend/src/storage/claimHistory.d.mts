import type { ClaimInput, ClaimResult, LocalClaimRecord } from '../types'

export const CLAIM_HISTORY_KEY: string
export function loadClaimHistory(storage?: Storage): { entries: LocalClaimRecord[]; available: boolean }
export function saveClaimResult(result: ClaimResult, claim: ClaimInput, storage?: Storage): { saved: boolean; record?: LocalClaimRecord }
export function clearClaimHistory(storage?: Storage): boolean
