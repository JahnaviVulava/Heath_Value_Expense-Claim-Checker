export const CLAIM_HISTORY_KEY = 'expense-claim-checker:claim-history:v1'

function safeStorage(storage) {
  if (storage) return storage
  try { return globalThis.localStorage } catch { return null }
}

function isRecord(item) {
  return item && typeof item === 'object' &&
    typeof item.local_id === 'string' && typeof item.submitted_at === 'string' &&
    (item.decision === 'APPROVE' || item.decision === 'REJECT' || item.decision === 'NEEDS_INFO') &&
    (typeof item.claim_id === 'string' || item.claim_id === null) &&
    typeof item.amount === 'number' && Number.isFinite(item.amount) &&
    typeof item.category === 'string' && typeof item.bill_date === 'string' &&
    Array.isArray(item.detected_issues) && Array.isArray(item.policy_rules) &&
    typeof item.explanation === 'string'
}

export function loadClaimHistory(storage) {
  const target = safeStorage(storage)
  if (!target) return { entries: [], available: false }
  try {
    const parsed = JSON.parse(target.getItem(CLAIM_HISTORY_KEY) || '[]')
    if (!Array.isArray(parsed)) return { entries: [], available: true }
    const entries = parsed.filter(isRecord).sort((a, b) => b.submitted_at.localeCompare(a.submitted_at))
    return { entries, available: true }
  } catch {
    return { entries: [], available: false }
  }
}

export function saveClaimResult(result, claim, storage) {
  const target = safeStorage(storage)
  if (!target) return { saved: false }
  const loaded = loadClaimHistory(target)
  if (!loaded.available) return { saved: false }
  const record = {
    local_id: globalThis.crypto?.randomUUID?.() || `local-${Date.now()}-${Math.random().toString(16).slice(2)}`,
    submitted_at: new Date().toISOString(),
    claim_id: result.claim_id,
    decision: result.decision,
    detected_issues: result.detected_issues,
    policy_rules: result.policy_rules,
    explanation: result.explanation,
    amount: Number(claim.amount),
    category: claim.category,
    bill_date: claim.bill_date,
  }
  try {
    target.setItem(CLAIM_HISTORY_KEY, JSON.stringify([record, ...loaded.entries]))
    return { saved: true, record }
  } catch {
    return { saved: false }
  }
}

export function clearClaimHistory(storage) {
  const target = safeStorage(storage)
  if (!target) return false
  try {
    target.removeItem(CLAIM_HISTORY_KEY)
    return true
  } catch {
    return false
  }
}
