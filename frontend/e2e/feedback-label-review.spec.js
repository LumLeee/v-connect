import { test, expect } from '@playwright/test'
import { mkdir } from 'node:fs/promises'
import path from 'node:path'

const activityId = 'feedback-review-activity'
const feedbackId = 'feedback-review-one'
const date = '2026-12-01T03:00:00Z'
const content = 'Hoạt động rất ý nghĩa và các bạn hỗ trợ nhiệt tình.'
const labels = { positive: 'Tích cực', neutral: 'Trung tính', negative: 'Cần cải thiện', uncertain: 'Chưa rõ' }

async function fixtures(page, role = 'organizer') {
  const state = { saves: [], saved: null, fail: 0, version: 1, analyses: 0 }
  page.on('pageerror', error => { throw error })
  await page.route('**/api/v1/**', async route => {
    const request = route.request(), url = new URL(request.url())
    let data
    if (url.pathname.endsWith('/auth/me/')) data = { user: { id: `review-${role}`, role, full_name: 'Người rà soát', email: 'review@example.invalid' } }
    else if (url.pathname.endsWith('/auth/profile/')) data = { profile: { avatar_url: null } }
    else if (url.pathname.endsWith('/auth/csrf/')) data = { csrfToken: 'review-csrf' }
    else if (url.pathname.endsWith('/notifications/unread-count/')) data = { count: 0, latest_id: null }
    else if (url.pathname.endsWith('/feedback/ai-analysis/')) {
      state.analyses += 1
      data = { ai: { status: 'active', model: 'local-test' }, generated_at: date, source_fingerprint: `version-${state.version}`,
        scope: { feedback_count: 1, analyzed_count: 1, truncated: false },
        sentiments: [{ key: 'positive', label: 'Tích cực', count: 1 }], review_items: [], topics: [], summary: {},
        entries: [{ feedback_id: feedbackId, content, sentiment: { key: 'positive', label: 'Tích cực' }, review_token: `signed-${role}-${state.version}`, my_review: state.saved }] }
    } else if (url.pathname.endsWith(`/feedback/${feedbackId}/ai-review/`)) {
      expect(request.method()).toBe('POST')
      expect(request.headers()['x-csrftoken']).toBe('review-csrf')
      const body = request.postDataJSON()
      state.saves.push(body)
      if (state.fail) return route.fulfill({ status: state.fail, json: {} })
      state.saved = { id: `review-${state.saves.length}`, label: body.label, label_display: labels[body.label], original_label: 'positive', original_label_display: 'Tích cực', created_at: date, source: 'human', reviewer: 'self' }
      data = state.saved
    } else if (url.pathname.endsWith('/feedback/')) data = { count: 1, results: [{ id: feedbackId, content, rating: 5, created_at: date, volunteer_name: 'Người tham gia', activity_title: 'Hướng dẫn điện thoại', is_hidden: role === 'admin' }], summary: { count: 1, average_rating: 5 } }
    else if (url.pathname.endsWith(`/activities/${activityId}/`)) data = { id: activityId, title: 'Hướng dẫn điện thoại', status: 'completed', capacity: 10, starts_at: date, ends_at: '2026-12-01T06:00:00Z', address: 'Đà Nẵng', description: 'Hỗ trợ cộng đồng', timeline: [], skill_details: [] }
    else throw new Error(`Unexpected review request: ${request.method()} ${url.pathname}`)
    return route.fulfill({ json: data })
  })
  await page.goto(role === 'admin' ? '/quan-tri/phan-hoi?status=hidden' : `/nha-to-chuc/hoat-dong/${activityId}/phan-hoi`)
  const panel = page.locator('.feedback-ai-panel')
  await panel.getByRole('button', { name: 'Phân tích AI', exact: true }).click()
  await panel.getByText('Rà soát nhãn từng phản hồi (1)', { exact: true }).click()
  return { state, panel, row: panel.locator('.feedback-label-row') }
}

for (const role of ['organizer', 'admin']) test(`Nhãn phản hồi ${role}: xác nhận và sửa nhãn, giữ gợi ý gốc và số sao`, async ({ page }, info) => {
  const { state, panel, row } = await fixtures(page, role)
  await expect(row.getByText('Gợi ý ban đầu:', { exact: false })).toContainText('Tích cực')
  await expect(row.getByRole('combobox', { name: 'Nhãn bạn rà soát' })).toHaveValue('positive')
  await row.getByRole('button', { name: 'Ghi nhận nhãn', exact: true }).click()
  await expect(row.getByRole('status')).toContainText('Bạn đã ghi nhận: Tích cực')
  await expect(row.getByRole('button', { name: 'Ghi nhận nhãn', exact: true })).toBeDisabled()
  await row.getByRole('combobox').selectOption('negative')
  await row.getByRole('button', { name: 'Ghi nhận nhãn', exact: true }).click()
  await expect(row.getByRole('status')).toContainText('Bạn đã ghi nhận: Cần cải thiện')
  await expect(row).toContainText('Gợi ý ban đầu: Tích cực')
  await expect(panel.locator('.feedback-ai-counts dd')).toHaveText(['1'])
  expect(state.saves).toHaveLength(2)
  expect(Object.keys(state.saves[1]).sort()).toEqual(['label', 'request_id', 'review_token'])
  expect(state.saves[1].request_id).not.toBe(state.saves[0].request_id)
  await panel.getByRole('button', { name: 'Phân tích lại', exact: true }).click()
  await expect(row.getByRole('combobox')).toHaveValue('negative')
  await expect(row.getByRole('status')).toContainText('Bạn đã ghi nhận: Cần cải thiện')
  for (const width of [320, 390, 768, 1440]) {
    await page.setViewportSize({ width, height: 900 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true)
  }
  await page.setViewportSize(info.project.use.viewport)
  const output = process.env.E2E_ARTIFACT_DIR || '../tmp/feedback-label-preview'
  await mkdir(output, { recursive: true })
  await page.screenshot({ path: path.join(output, `${info.project.name}-${role}-feedback-label.png`), fullPage: true })
})

test('Nhãn phản hồi: lỗi mạng cho phép thử lại cùng mã, nguồn cũ phải phân tích lại', async ({ page }) => {
  const { state, panel, row } = await fixtures(page)
  state.fail = 503
  await row.getByRole('combobox').selectOption('neutral')
  await row.getByRole('button', { name: 'Ghi nhận nhãn', exact: true }).click()
  await expect(row.getByRole('alert')).toContainText('Máy chủ gặp lỗi')
  state.fail = 0
  await row.getByRole('button', { name: 'Ghi nhận nhãn', exact: true }).click()
  await expect(row.getByRole('status')).toContainText('Trung tính')
  expect(state.saves[1]).toEqual(state.saves[0])
  await row.getByRole('combobox').selectOption('negative')
  state.fail = 409
  await row.getByRole('button', { name: 'Ghi nhận nhãn', exact: true }).click()
  await expect(row.getByRole('alert')).toContainText('Phản hồi đã thay đổi')
  await expect(row.getByRole('combobox')).toBeDisabled()
  await expect(row.getByRole('button', { name: 'Ghi nhận nhãn', exact: true })).toBeDisabled()
  state.fail = 0; state.version += 1
  await panel.getByRole('button', { name: 'Phân tích lại', exact: true }).click()
  await expect(row.getByRole('combobox')).toBeEnabled()
  await expect(row.getByRole('combobox')).toHaveValue('neutral')
})
