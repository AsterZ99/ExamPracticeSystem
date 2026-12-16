import { defineConfig, devices } from '@playwright/test'

// 预览端口可配置：自托管 CI 宿主上 4074 可能已被生产前端占用。
const port = Number(process.env.E2E_PORT || 4074)

export default defineConfig({
  testDir: './e2e',
  fullyParallel: true,
  // The first Vite transform can be expensive on a mounted workspace when
  // all browser projects start together. Keep the timeout explicit so a
  // cold-start failure is distinguishable from an assertion failure instead
  // of being cut off by Playwright's 30s default.
  timeout: 120_000,
  expect: { timeout: 10_000 },
  reporter: process.env.CI ? 'dot' : 'list',
  // Build once and serve the production bundle.  A Vite development server
  // performs dependency optimisation on the first browser request; with six
  // projects in parallel that cold path can exceed the navigation budget and
  // make an otherwise healthy page look unavailable.
  // Supplying PLAYWRIGHT_BASE_URL is useful for Docker smoke runs against
  // the already-running Nginx frontend; in that mode do not start a second
  // local server or contend for the preview port.
  webServer: process.env.PLAYWRIGHT_BASE_URL ? undefined : {
    // --strictPort：端口被占用时立即失败，而不是静默换端口（否则 Playwright 仍探测
    // 原端口，只会等 120s 超时，且残留 preview 可能让后续 run 继续失败）。
    command: `pnpm run build && pnpm exec vite preview --host 127.0.0.1 --port ${port} --strictPort`,
    url: `http://127.0.0.1:${port}`,
    timeout: 120000,
    reuseExistingServer: !process.env.CI,
  },
  use: {
    baseURL: process.env.PLAYWRIGHT_BASE_URL || `http://127.0.0.1:${port}`,
    navigationTimeout: 120_000,
    timezoneId: 'America/New_York',
    locale: 'en-US',
    trace: 'retain-on-failure',
  },
  projects: [
    { name: 'chromium', use: { ...devices['Desktop Chrome'] } },
    { name: 'firefox', use: { ...devices['Desktop Firefox'] } },
    { name: 'webkit', use: { ...devices['Desktop Safari'] } },
  ],
})
