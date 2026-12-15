import { defineConfig, devices } from '@playwright/test'

export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  timeout: 90_000,
  expect: { timeout: 15_000 },
  reporter: 'list',
  use: { baseURL: 'http://127.0.0.1:5174', trace: 'retain-on-failure', ...devices['Desktop Chrome'] },
  webServer: [
    { command: 'node tests/start-api.mjs', url: 'http://127.0.0.1:18080/health', env: { E2E_API_PORT: '18080' }, reuseExistingServer: false, timeout: 30_000 },
    { command: 'npm run dev -- --host 127.0.0.1 --port 5174 --strictPort', url: 'http://127.0.0.1:5174', env: { VITE_API_BASE_URL: 'http://127.0.0.1:18080' }, reuseExistingServer: false, timeout: 30_000 },
  ],
})
