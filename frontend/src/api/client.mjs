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

function validateAIExplanation(value) {
  return value && typeof value === 'object' &&
    ['APPROVE', 'REJECT', 'NEEDS_INFO'].includes(value.deterministic_decision) &&
    typeof value.deterministic_explanation === 'string' &&
    ['generated', 'fallback', 'unavailable', 'disabled'].includes(value.ai_status) &&
    typeof value.ai_generated === 'boolean' && typeof value.plain_language_explanation === 'string' &&
    ['detected_issues', 'applicable_sections', 'findings', 'missing_information', 'corrective_actions', 'advisory_observations', 'sources'].every(key => Array.isArray(value[key]))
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

async function authRequest(path, { method = 'GET', payload, baseUrl, fetchImpl = fetch, csrfCookieName, csrfHeaderName, credentials = 'include' } = {}) {
  const headers = {}
  if (payload !== undefined) headers['Content-Type'] = 'application/json'
  if (method !== 'GET' && csrfCookieName) {
    const csrf = readCookie(csrfCookieName)
    if (csrf) headers[csrfHeaderName || 'X-CSRF-Token'] = csrf
  }
  let response
  try {
    response = await fetchImpl(apiUrl(baseUrl, path), {
      method, headers, credentials,
      ...(payload !== undefined ? { body: JSON.stringify(payload) } : {}),
    })
  } catch {
    throw new ApiRequestError('Could not connect to the authentication service. Check your connection and try again.')
  }
  if (response.status === 204) return null
  if (!response.ok) {
    let fieldErrors = []
    let message = path === '/auth/login' ? 'Email or password is incorrect.'
      : path === '/auth/activate' ? activationError(response.status)
        : response.status === 401 ? 'Your session has expired. Sign in again.'
          : response.status === 403 ? (method !== 'GET' ? 'This request was denied. Check access and CSRF protection.' : 'You do not have access to this page.')
            : response.status === 409 ? 'This claim identifier was already used with different claim details.'
                : path === '/claims' && response.status === 503 ? 'The claim service is temporarily unavailable. Your retry identifier is saved; try again later.'
              : path === '/claims' && response.status === 422 ? 'Some claim details are invalid. Review the form and try again.'
            : response.status === 404 ? 'Authentication is unavailable. Contact your administrator.'
              : 'The authentication request could not be completed.'
    if (path === '/claims' && response.status === 422) {
      try {
        const detail = (await response.json()).detail
        if (Array.isArray(detail)) fieldErrors = [...new Set(detail.map(item => Array.isArray(item?.loc) ? item.loc.at(-1) : '').filter(field => typeof field === 'string' && /^[a-z_]+$/.test(field)))]
      } catch { /* Keep the safe generic validation message. */ }
      if (fieldErrors.length) message = `Review these claim fields: ${fieldErrors.join(', ')}.`
    }
    if (path === '/auth/activate' && response.status === 422) {
      let detail
      try { detail = (await response.json()).detail } catch { detail = null }
      message = activationError(response.status, detail)
    }
    throw new ApiRequestError(message, response.status, fieldErrors)
  }
  if (response.status === 204) return null
  try {
    const body = await response.json()
    if (path.endsWith('/ai-explanation') && !validateAIExplanation(body)) throw new ApiRequestError('The explanation service returned an unexpected response.', response.status)
    return body
  }
  catch (error) {
    if (error instanceof ApiRequestError) throw error
    throw new ApiRequestError('The authentication service returned an unreadable response.', response.status)
  }
}

function activationError(status, detail) {
  if (status === 400) return 'This activation link is invalid, expired, or already used.'
  if (status === 422) {
    const fields = Array.isArray(detail) ? detail.map((item) => Array.isArray(item?.loc) ? item.loc.at(-1) : '').filter((field) => typeof field === 'string') : []
    if (fields.includes('activation_token')) return 'This activation link is malformed or incomplete. Ask your administrator for a new link.'
    if (fields.includes('password')) return 'Choose a password that meets the password requirements.'
    return 'The activation details are invalid. Check the link and password, then try again.'
  }
  if (status === 404) return 'Account activation is unavailable. Contact your administrator.'
  return 'The account could not be activated. Check the link and try again.'
}

function readCookie(name) {
  if (typeof document === 'undefined') return ''
  const prefix = `${encodeURIComponent(name)}=`
  for (const part of document.cookie.split(';')) {
    const cookie = part.trim()
    if (cookie.startsWith(prefix)) {
      try { return decodeURIComponent(cookie.slice(prefix.length)) } catch { return '' }
    }
  }
  return ''
}

export function getCsrfCookie(name) { return readCookie(name) }
export function login({ email, password, baseUrl, fetchImpl = fetch } = {}) {
  return authRequest('/auth/login', { method: 'POST', payload: { email, password }, baseUrl, fetchImpl })
}
export function getCurrentUser({ baseUrl, fetchImpl = fetch } = {}) {
  return authRequest('/auth/me', { baseUrl, fetchImpl })
}
export function getClaimAIExplanation(claimId, { baseUrl, fetchImpl = fetch } = {}) {
  return authRequest(`/claims/${encodeURIComponent(claimId)}/ai-explanation`, { baseUrl, fetchImpl })
}
export function activateAccount({ activation_token, password, baseUrl, fetchImpl = fetch } = {}) {
  return authRequest('/auth/activate', { method: 'POST', payload: { activation_token, password }, baseUrl, fetchImpl })
}
export function logout({ baseUrl, fetchImpl = fetch, csrfCookieName, csrfHeaderName } = {}) {
  return authRequest('/auth/logout', { method: 'POST', baseUrl, fetchImpl, csrfCookieName, csrfHeaderName })
}

export async function submitAuthenticatedClaim(payload, { baseUrl, fetchImpl = fetch, csrfCookieName, csrfHeaderName } = {}) {
  // Identity and grade are derived by the server from the authenticated membership.
  const { claim_id, trip_purpose, travel_start, travel_end, vendor, bill_date, invoice_number, amount, category,
    manager_approval_reference, train_class, bill_text } = payload
  return authRequest('/claims', {
    method: 'POST', baseUrl, fetchImpl, csrfCookieName, csrfHeaderName,
    payload: { claim_id, trip_purpose, travel_start, travel_end, vendor, bill_date, invoice_number, amount, category,
      manager_approval_reference, train_class, bill_text },
  })
}
