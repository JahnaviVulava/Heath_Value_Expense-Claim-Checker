const recognizedRoles = new Set(['EMPLOYEE', 'FINANCE', 'ADMIN'])

export function hasRecognizedRole(roles) {
  return Array.isArray(roles) && roles.some((role) => recognizedRoles.has(role))
}

export function canAccessPage(roles, page) {
  if (!hasRecognizedRole(roles)) return false
  if (page === 'submit' || page === 'history' || page === 'result') return roles.includes('EMPLOYEE')
  return true
}
