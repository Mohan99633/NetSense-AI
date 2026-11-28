import { defineConfig } from '@playwright/test'

const port = 8765
export default defineConfig({
  testDir: './e2e',
  workers: 1,
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    launchOptions: { executablePath: process.env.NETSENSE_CHROMIUM },
    viewport: { width: 1440, height: 960 },
  },
  webServer: {
    command: `"${process.env.NETSENSE_PYTHON || 'python'}" -m uvicorn backend.app.main:app --host 127.0.0.1 --port ${port}`,
    cwd: '..',
    env: { NETSENSE_DATA: process.env.NETSENSE_E2E_DATA ?? 'frontend/test-results/database', NETSENSE_TEST_URL: '' },
    url: `http://127.0.0.1:${port}/api/v1/health`,
    reuseExistingServer: false,
  },
})
