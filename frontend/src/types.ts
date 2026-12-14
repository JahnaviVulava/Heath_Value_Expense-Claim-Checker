export type NavigationPage = 'dashboard' | 'submit' | 'history' | 'about'
export type Page = NavigationPage | 'result'

export type ClaimDecision = 'APPROVE' | 'REJECT' | 'NEEDS_INFO'

export type ClaimResult = {
  claim_id: string | null
  decision: ClaimDecision
  detected_issues: string[]
  policy_rules: string[]
  explanation: string
}

export type LocalClaimRecord = ClaimResult & {
  local_id: string
  submitted_at: string
  amount: number
  category: string
  bill_date: string
}

export type ClaimFormValues = {
  claim_id: string
  employee_id: string
  employee_grade: string
  trip_purpose: string
  travel_start: string
  travel_end: string
  vendor: string
  bill_date: string
  invoice_number: string
  amount: string
  category: string
  bill_text: string
}

export type ClaimInput = {
  claim_id: string
  employee_id: string
  employee_grade?: string
  trip_purpose: string
  travel_start: string
  travel_end: string
  vendor: string
  bill_date: string
  invoice_number: string
  amount: number
  category: string
  bill_text: string
}

export const initialClaimForm: ClaimFormValues = {
  claim_id: '',
  employee_id: '',
  employee_grade: 'standard',
  trip_purpose: '',
  travel_start: '',
  travel_end: '',
  vendor: '',
  bill_date: '',
  invoice_number: '',
  amount: '',
  category: '',
  bill_text: '',
}
