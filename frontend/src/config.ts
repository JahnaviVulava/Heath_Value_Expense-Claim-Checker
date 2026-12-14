export const appConfig = {
  apiBaseUrl: (import.meta.env.VITE_API_BASE_URL?.trim() || (import.meta.env.DEV ? 'http://127.0.0.1:8000' : '')).replace(/\/$/, ''),
  appName: 'Expense Claim Checker',
}
