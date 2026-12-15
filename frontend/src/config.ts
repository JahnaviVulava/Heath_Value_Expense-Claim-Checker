export const appConfig = {
  apiBaseUrl: (import.meta.env.VITE_API_BASE_URL?.trim() || (import.meta.env.DEV ? 'http://127.0.0.1:8000' : '')).replace(/\/$/, ''),
  authCookieName: import.meta.env.VITE_AUTH_COOKIE_NAME?.trim() || (import.meta.env.PROD ? '__Host-expense_session' : 'expense_session'),
  csrfHeaderName: import.meta.env.VITE_AUTH_CSRF_HEADER_NAME?.trim() || 'X-CSRF-Token',
  appName: 'Expense Claim Checker',
}
