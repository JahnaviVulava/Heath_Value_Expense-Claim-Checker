import type { ClaimFormValues } from './types'

export type FormErrors = Partial<Record<keyof ClaimFormValues, string>>

export function validateClaim(values: ClaimFormValues): FormErrors
export function isSupportedTextBill(file: Pick<File, 'name' | 'type'>): boolean
export function readTextBillFile(file: File): Promise<string>
