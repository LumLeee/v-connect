import { test, expect } from '@playwright/test'
import { mkdir } from 'node:fs/promises'
import path from 'node:path'

const activity = { id: 'row-accessible', title: 'Hướng dẫn kỹ năng số', description: 'Cùng hỗ trợ cộng đồng.', status: 'published', starts_at: '2026-12-01T03:25:00Z', ends_at: '2026-12-01T05:00:00Z', address: 'Đà Nẵng', capacity: 12, approved_count: 2, organizer_name: 'Nhóm cộng đồng', timeline: [], skill_details: [] }

async function fixtures(page, role = 'volunteer') {
  page.on('pageerror', error => { throw error })
  await page.route('**/api/v1/**', route => {
    const pathname = new URL(route.request().url()).pathname
    let json
    if (pathname.endsWith('/auth/me/')) json = { user: { id: 'row-user', role, full_name: 'Người kiểm tra' } }
    else if (pathname.endsWith('/auth/profile/')) json = { profile: { full_name: 'Người kiểm tra' } }
    else if (pathname.endsWith('/notifications/unread-count/')) json = { count: 0 }
    else if (pathname.endsWith('/skills/')) json = { results: [] }
    else if (pathname.endsWith('/activities/')) json = { count: 1, results: [activity] }
    else if (pathname.endsWith(`/activities/${activity.id}/`)) json = activity
    else if (pathname.endsWith(`/activities/${activity.id}/participation/`)) json = { participation: null }
    else if (pathname.endsWith('/admin/feedback/')) json = { count: 1, results: [{ id: 'feedback-row', volunteer_name: 'Minh Anh', activity_title: activity.title, rating: 4, content: 'Nội dung phản hồi cần xem.', created_at: '2026-12-01T03:25:00Z', is_hidden: false }] }
    else throw new Error(`Unexpected row accessibility request: ${pathname}`)
    return route.fulfill({ json })
  })
}

test('Dòng liên kết có tên rõ ràng, một điểm Tab chính và giữ thao tác mở tab mới', async ({ page, context }) => {
  await fixtures(page)
  await page.goto('/hoat-dong')
  const row = page.locator('.discovery-card')
  const link = row.getByRole('link', { name: `Mở dòng: ${activity.title}`, exact: true })
  await expect(link).toHaveAttribute('href', `/hoat-dong/${activity.id}`)
  await expect(row).not.toHaveAttribute('tabindex', '0')
  await expect(row.getByRole('heading', { name: activity.title, exact: true })).toBeVisible()
  await expect(row.getByRole('link', { name: activity.title, exact: true })).toHaveCount(1)
  await expect(row.locator('[data-row-primary]')).toHaveAttribute('tabindex', '-1')
  await page.evaluate(() => document.activeElement.blur())
  await link.focus()
  await page.keyboard.press('Shift+Tab')
  await page.keyboard.press('Tab')
  await expect(link).toBeFocused()
  await page.keyboard.press('Space')
  await expect(page).toHaveURL(/\/hoat-dong$/)
  const opened = context.waitForEvent('page')
  await link.click({ modifiers: ['Control'] })
  const otherTab = await opened
  await expect(otherTab).toHaveURL(new RegExp(`/hoat-dong/${activity.id}$`))
  await otherTab.close()
  await expect(page).toHaveURL(/\/hoat-dong$/)
  await link.focus()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(new RegExp(`/hoat-dong/${activity.id}$`))
})

test('Dòng mở hộp thoại là nút, hỗ trợ Enter và Space, giữ riêng nút xử lý', async ({ page }) => {
  await fixtures(page, 'admin')
  await page.goto('/quan-tri/phan-hoi')
  const row = page.locator('.ad-feedback-row')
  const main = row.getByRole('button', { name: 'Mở dòng: Xem phản hồi của Minh Anh', exact: true })
  await main.focus()
  await page.keyboard.press('Space')
  const dialog = page.getByRole('dialog', { name: 'Phản hồi của Minh Anh', exact: true })
  await expect(dialog).toContainText('Nội dung phản hồi cần xem.')
  await page.keyboard.press('Escape')
  await expect(main).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(dialog).toBeVisible()
  await page.keyboard.press('Escape')
  await row.getByRole('button', { name: 'Ẩn phản hồi', exact: true }).click()
  await expect(page.getByRole('dialog', { name: 'Ẩn phản hồi', exact: true })).toBeVisible()
  await expect(dialog).toHaveCount(0)
  await expect(row.locator('a a, a button, button a, button button')).toHaveCount(0)
})

test('Thời gian tương đối giữ giờ chính xác trên màn hình, trình đọc màn hình và bản in', async ({ page }, info) => {
  await page.clock.install({ time: new Date('2026-12-01T03:30:00Z') })
  await fixtures(page)
  await page.goto('/hoat-dong')
  const time = page.locator('.discovery-card time')
  await expect(time).toHaveText('5 phút trước (10:25)')
  await expect(time).toHaveAttribute('datetime', activity.starts_at)
  await expect(time).toHaveAttribute('title', /10:25.*2026|2026.*10:25/)
  await expect(time).toHaveAttribute('aria-label', /5 phút trước.*10:25/)
  const folder = process.env.E2E_ARTIFACT_DIR || '../tmp/row-accessibility'
  await mkdir(folder, { recursive: true })
  await page.screenshot({ path: path.join(folder, `${info.project.name}-row-exact-time.png`), fullPage: true })
  await page.emulateMedia({ media: 'print' })
  await expect(time.locator('.date-time-hour')).toBeVisible()
  await page.emulateMedia({ media: 'screen' })
  for (const width of [320, 390, 768, 1440]) {
    await page.setViewportSize({ width, height: 900 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true)
  }
})
