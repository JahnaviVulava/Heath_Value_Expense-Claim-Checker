export const CLAIM_HISTORY_KEY = 'expense-claim-checker:claim-history:v1'
export const CLAIM_ID_COUNTER_KEY = 'expense-claim-checker:claim-id-counter:v1'
export const PENDING_SUBMISSION_KEY = 'expense-claim-checker:pending-submission:v1'
let volatileClaimSequence = 1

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

export function loadClaimHistory(storage, membershipId) {
  if (typeof membershipId !== 'string' || !membershipId.trim()) return { entries: [], available: true }
  const target = safeStorage(storage)
  if (!target) return { entries: [], available: false }
  try {
    const parsed = JSON.parse(target.getItem(CLAIM_HISTORY_KEY) || '[]')
    if (!Array.isArray(parsed)) return { entries: [], available: true }
    // Legacy records have no server-issued tenant scope and are intentionally hidden.
    const entries = parsed.filter((item) => isRecord(item) && item.membership_id === membershipId).sort((a, b) => b.submitted_at.localeCompare(a.submitted_at))
    return { entries, available: true }
  } catch {
    return { entries: [], available: false }
  }
}

export function generateClaimId(storage, now = new Date(), membershipId) {
  const year = now.getFullYear()
  const existing = new Set(loadClaimHistory(storage, membershipId).entries.map((entry) => entry.claim_id).filter(Boolean))
  const target = safeStorage(storage)
  const counterKey = membershipId ? `${CLAIM_ID_COUNTER_KEY}:${encodeURIComponent(membershipId)}` : CLAIM_ID_COUNTER_KEY
  let sequence = target ? 1 : volatileClaimSequence
  if (target) {
    try {
      const storedSequence = Number.parseInt(target.getItem(counterKey) || '1', 10)
      if (Number.isSafeInteger(storedSequence) && storedSequence > sequence) sequence = storedSequence
    } catch { /* The in-memory sequence still provides unique IDs for this page session. */ }
  }
  let candidate
  do {
    candidate = `CLM-${year}-${String(sequence).padStart(4, '0')}`
    sequence += 1
  } while (existing.has(candidate))
  volatileClaimSequence = sequence
  try { target?.setItem(counterKey, String(sequence)) } catch { /* Persisting the counter is best effort. */ }
  return candidate
}

export function saveClaimResult(result, claim, membershipId, storage) {
  if (typeof membershipId !== 'string' || !membershipId.trim()) return { saved: false }
  const target = safeStorage(storage)
  if (!target) return { saved: false }
  const loaded = loadClaimHistory(target, membershipId)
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
    employee_id: claim.employee_id,
    membership_id: membershipId,
  }
  try {
    const all = JSON.parse(target.getItem(CLAIM_HISTORY_KEY) || '[]')
    if (!Array.isArray(all)) return { saved: false }
    target.setItem(CLAIM_HISTORY_KEY, JSON.stringify([record, ...all.filter((item) => isRecord(item) && item.membership_id !== membershipId)]))
    return { saved: true, record }
  } catch {
    return { saved: false }
  }
}

export function clearClaimHistory(storage, membershipId) {
  if (typeof membershipId !== 'string' || !membershipId.trim()) return false
  const target = safeStorage(storage)
  if (!target) return false
  try {
    const raw = JSON.parse(target.getItem(CLAIM_HISTORY_KEY) || '[]')
    if (!Array.isArray(raw)) return false
    const remaining = raw.filter((entry) => !isRecord(entry) || entry.membership_id !== membershipId)
    target.setItem(CLAIM_HISTORY_KEY, JSON.stringify(remaining))
    return true
  } catch {
    return false
  }
}

function pendingKey(membershipId) { return `${PENDING_SUBMISSION_KEY}:${encodeURIComponent(membershipId)}` }
export function getPendingSubmissionId(membershipId, storage) {
  if (typeof membershipId !== 'string' || !membershipId.trim()) return ''
  const target = safeStorage(storage)
  try { return target?.getItem(pendingKey(membershipId)) || '' } catch { return '' }
}
export function setPendingSubmissionId(membershipId, claimId, storage) {
  if (typeof membershipId !== 'string' || !membershipId.trim() || typeof claimId !== 'string' || !claimId.trim()) return false
  const target = safeStorage(storage)
  if (!target) return false
  try { target.setItem(pendingKey(membershipId), claimId); return true } catch { return false }
}
export function clearPendingSubmissionId(membershipId, storage) {
  if (typeof membershipId !== 'string' || !membershipId.trim()) return false
  const target = safeStorage(storage)
  if (!target) return false
  try { target.removeItem(pendingKey(membershipId)); return true } catch { return false }
}
