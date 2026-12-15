export type NavigationPage = 'dashboard' | 'submit' | 'history' | 'about'
export type Page = NavigationPage | 'result'

export type ClaimDecision = 'APPROVE' | 'REJECT' | 'NEEDS_INFO'

export type ClaimResult = {
  claim_id: string | null
  decision: ClaimDecision
  detected_issues: string[]
  policy_rules: string[]
  explanation: string
  persistent_claim_id?: string
  workflow_status?: string
  review_flags?: Record<string, string>[]
}

export type ClaimAIExplanation = {
  deterministic_decision: ClaimDecision
  deterministic_explanation: string
  ai_status: 'generated' | 'fallback' | 'unavailable' | 'disabled'
  ai_generated: boolean
  plain_language_explanation: string
  detected_issues: string[]
  applicable_sections: { chunk_id: string; summary: string }[]
  findings: { rule_reference: string; explanation: string }[]
  missing_information: string[]
  corrective_actions: string[]
  advisory_observations: string[]
  sources: { chunk_id: string; document_name: string; section_heading: string | null; page_number: number | null; relevance_score: number }[]
}

export type LocalClaimRecord = ClaimResult & {
  local_id: string
  submitted_at: string
  amount: number
  category: string
  bill_date: string
  employee_id?: string
  membership_id?: string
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
  manager_approval_reference: string
  train_class: string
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
  manager_approval_reference?: string
  train_class?: string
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
  manager_approval_reference: '',
  train_class: '',
  bill_text: '',
}
