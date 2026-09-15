import { expect, test } from '@playwright/test'

test('unauthenticated users are redirected to login in every browser', async ({ page }) => {
  // The auth redirect happens in the SPA after the initial document commits.
  // Waiting for commit keeps this check independent of Vite's cold module
  // transform time while the URL assertion still waits for the redirect.
  await page.goto('/', { waitUntil: 'commit' })
  await expect(page).toHaveURL(/\/login$/)
  await expect(page).toHaveTitle(/考试练习系统/)
})

test('browser timezone does not change Beijing formatting contract', async ({ page }) => {
  await page.goto('/login', { waitUntil: 'domcontentloaded' })
  const rendered = await page.evaluate(() => new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hourCycle: 'h23',
  }).format(new Date('2026-01-01T00:00:00Z')))
  expect(rendered).toContain('08:00:00')
})
