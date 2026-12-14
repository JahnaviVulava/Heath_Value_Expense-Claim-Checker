export class ApiRequestError extends Error {
  constructor(message, status = null, fieldErrors = []) {
    super(message)
    this.name = 'ApiRequestError'
    this.status = status
    this.fieldErrors = fieldErrors
  }
}

function apiUrl(baseUrl, path) {
  const base = String(baseUrl || '').trim().replace(/\/+$/, '')
  if (!base) throw new ApiRequestError('The API URL is not configured.')
  return `${base}${path}`
}

function withTimeout(timeoutMs) {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  return { signal: controller.signal, clear: () => clearTimeout(timer) }
}

function validateResult(value) {
  return value && typeof value === 'object' &&
    ['APPROVE', 'REJECT', 'NEEDS_INFO'].includes(value.decision) &&
    (typeof value.claim_id === 'string' || value.claim_id === null) &&
    Array.isArray(value.detected_issues) && value.detected_issues.every((item) => typeof item === 'string') &&
    Array.isArray(value.policy_rules) && value.policy_rules.every((item) => typeof item === 'string') &&
    typeof value.explanation === 'string'
}

function validationErrors(detail) {
  if (!Array.isArray(detail)) return []
  return detail.map((item) => {
    if (!item || typeof item !== 'object') return null
    const field = Array.isArray(item.loc) ? item.loc.filter((part) => part !== 'body').join(' → ') : ''
    const message = typeof item.msg === 'string' ? item.msg : 'Invalid value'
    return field ? `${field}: ${message}` : message
  }).filter(Boolean)
}

export async function getApiHealth({ baseUrl, fetchImpl = fetch, timeoutMs = 8000 } = {}) {
  const request = withTimeout(timeoutMs)
  try {
    const response = await fetchImpl(apiUrl(baseUrl, '/health'), { method: 'GET', signal: request.signal })
    if (!response.ok) throw new ApiRequestError('The API health check failed.', response.status)
    const body = await response.json()
    if (body?.status !== 'ok') throw new ApiRequestError('The API returned an unexpected health response.')
    return { status: 'ok' }
  } catch (error) {
    if (error instanceof ApiRequestError) throw error
    if (error?.name === 'AbortError') throw new ApiRequestError('The API health check timed out.')
    throw new ApiRequestError('Could not reach the API. Check the backend URL and connection.')
  } finally {
    request.clear()
  }
}

export async function checkClaim(payload, { baseUrl, fetchImpl = fetch, timeoutMs = 15000 } = {}) {
  const request = withTimeout(timeoutMs)
  try {
    const response = await fetchImpl(apiUrl(baseUrl, '/claims/check'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      signal: request.signal,
    })
    if (response.status === 422) {
      let detail
      try { detail = (await response.json()).detail } catch { detail = null }
      const fields = validationErrors(detail)
      throw new ApiRequestError(fields.length ? `Please correct the submitted values: ${fields.join('; ')}` : 'The backend rejected one or more claim fields.', 422, fields)
    }
    if (response.status === 503) throw new ApiRequestError('The claim service is temporarily unavailable. Please try again later.', 503)
    if (!response.ok) throw new ApiRequestError('The claim could not be checked. Please try again.', response.status)
    let result
    try { result = await response.json() } catch { throw new ApiRequestError('The API returned an unreadable response.', response.status) }
    if (!validateResult(result)) throw new ApiRequestError('The API returned an unexpected claim result.', response.status)
    return result
  } catch (error) {
    if (error instanceof ApiRequestError) throw error
    if (error?.name === 'AbortError') throw new ApiRequestError('The claim check timed out. Please try again.')
    throw new ApiRequestError('Could not connect to the claim service. Check your connection and try again.')
  } finally {
    request.clear()
  }
}
