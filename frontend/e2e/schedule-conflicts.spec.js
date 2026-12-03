import { test, expect } from '@playwright/test'
import { randomUUID } from 'node:crypto'
import { mkdir } from 'node:fs/promises'
import path from 'node:path'

async function mutate(request, url, data, method = 'post') {
  const { csrfToken } = await (await request.get('/api/v1/auth/csrf/')).json()
  return request[method](url, { headers: { 'X-CSRFToken': csrfToken }, data })
}

async function account(request, role) {
  const response = await mutate(request, '/api/v1/auth/register/', {
    email: `schedule.${randomUUID()}@example.invalid`, full_name: role === 'organizer' ? 'Nhóm lịch hoạt động' : 'Người có lịch tham gia',
    role, password: 'River-Community-493!', password_confirm: 'River-Community-493!',
  })
  expect(response.status()).toBe(201)
}

async function createActivity(request, title, start) {
  const response = await mutate(request, '/api/v1/organizer/activities/', {
    title, description: 'Cùng tham gia hỗ trợ cộng đồng', address: 'Đà Nẵng', capacity: 5,
    starts_at: new Date(start).toISOString(), ends_at: new Date(start + 7200000).toISOString(),
  })
  expect(response.status()).toBe(201)
  const { id } = await response.json()
  expect((await mutate(request, `/api/v1/organizer/activities/${id}/status/`, { status: 'published' })).status()).toBe(200)
  return id
}

async function capture(page, info, name) {
  for (const width of [320, 390, 768, 1280]) {
    await page.setViewportSize({ width, height: 900 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `width ${width}`).toBe(true)
  }
  await page.setViewportSize(info.project.use.viewport)
  await mkdir(process.env.E2E_ARTIFACT_DIR, { recursive: true })
  await page.screenshot({ path: path.join(process.env.E2E_ARTIFACT_DIR, `${info.project.name}-${name}.png`), fullPage: true })
}

test('Trùng lịch: nhà tổ chức và người nhận lời mời có thể quay lại hoặc chủ động xác nhận', async ({ page, browser }, info) => {
  test.setTimeout(120000)
  page.on('pageerror', error => { throw error })
  await account(page.request, 'organizer')
  const start = Date.now() + 9 * 86400000
  const first = await createActivity(page.request, 'Lịch đã được duyệt', start)
  const second = await createActivity(page.request, 'Đơn đăng ký trùng lịch', start)
  const third = await createActivity(page.request, 'Lời mời trùng lịch', start)
  const context = await browser.newContext({ baseURL: process.env.E2E_BASE_URL, viewport: info.project.use.viewport })
  try {
    await account(context.request, 'volunteer')
    const { user } = await (await context.request.get('/api/v1/auth/me/')).json()
    expect((await mutate(context.request, '/api/v1/auth/profile/', {
      volunteer: { skills: [], interests: [], availability: [], matching_visible: true },
    }, 'patch')).status()).toBe(200)
    const registered = []
    for (const id of [first, second]) {
      const response = await mutate(context.request, `/api/v1/activities/${id}/participation/`, {})
      expect(response.status()).toBe(201)
      registered.push((await response.json()).participation)
    }
    expect((await mutate(page.request, `/api/v1/organizer/activities/${first}/applicants/${registered[0].id}/review/`, { status: 'approved' })).status()).toBe(200)
    expect((await mutate(page.request, `/api/v1/organizer/activities/${third}/invitations/`, { volunteer: user.id })).status()).toBe(201)

    await page.goto(`/nha-to-chuc/hoat-dong/${second}/dang-ky`)
    await page.getByRole('button', { name: 'Duyệt', exact: true }).click()
    const review = page.getByRole('dialog', { name: 'Xác nhận xét duyệt' })
    await review.getByRole('button', { name: 'Xác nhận xét duyệt', exact: true }).click()
    await expect(review.getByRole('alert')).toContainText('1 hoạt động khác trùng thời gian')
    await expect(review).not.toContainText('Lịch đã được duyệt')
    await capture(page, info, 'schedule-conflict-review')
    await review.getByRole('button', { name: 'Quay lại', exact: true }).click()
    let entries = await (await context.request.get('/api/v1/participations/')).json()
    expect(entries.results.find(entry => entry.activity.id === second).status).toBe('pending')
    await page.getByRole('button', { name: 'Duyệt', exact: true }).click()
    await review.getByRole('button', { name: 'Xác nhận xét duyệt', exact: true }).click()
    await expect(review.getByRole('button', { name: 'Vẫn duyệt', exact: true })).toBeVisible()
    // A schedule edit while the warning is open requires a fresh acknowledgement.
    expect((await mutate(page.request, `/api/v1/organizer/activities/${first}/`, {
      ends_at: new Date(start + 7260000).toISOString(),
    }, 'patch')).status()).toBe(200)
    await review.getByRole('button', { name: 'Vẫn duyệt', exact: true }).click()
    await expect(review.getByRole('button', { name: 'Vẫn duyệt', exact: true })).toBeEnabled()
    entries = await (await context.request.get('/api/v1/participations/')).json()
    expect(entries.results.find(entry => entry.activity.id === second).status).toBe('pending')
    await review.getByRole('button', { name: 'Vẫn duyệt', exact: true }).click()
    await expect(page.getByText('Đã cập nhật kết quả xét duyệt.', { exact: true })).toBeVisible()

    const volunteer = await context.newPage()
    volunteer.on('pageerror', error => { throw error })
    await volunteer.goto('/tinh-nguyen-vien/loi-moi')
    await volunteer.getByRole('button', { name: 'Chấp nhận lời mời', exact: true }).click()
    const response = volunteer.getByRole('dialog', { name: 'Xác nhận xử lý lời mời' })
    await response.getByRole('button', { name: 'Xác nhận tham gia', exact: true }).click()
    await expect(response.getByRole('alert')).toContainText('2 hoạt động khác trùng thời gian')
    await capture(volunteer, info, 'schedule-conflict-invitation')
    await response.getByRole('button', { name: 'Quay lại', exact: true }).click()
    entries = await (await context.request.get('/api/v1/participations/')).json()
    expect(entries.results.some(entry => entry.activity.id === third)).toBe(false)
    await volunteer.getByRole('button', { name: 'Chấp nhận lời mời', exact: true }).click()
    await response.getByRole('button', { name: 'Xác nhận tham gia', exact: true }).click()
    await expect(response.getByRole('button', { name: 'Vẫn tham gia', exact: true })).toBeVisible()
    await response.getByRole('button', { name: 'Vẫn tham gia', exact: true }).click()
    await expect(volunteer.getByText('Đã xác nhận tham gia. Đăng ký của bạn đã được tự động duyệt.', { exact: true })).toBeVisible()
    entries = await (await context.request.get('/api/v1/participations/')).json()
    expect(entries.results.find(entry => entry.activity.id === third).status).toBe('approved')
  } finally { await context.close() }
})
