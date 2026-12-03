import assert from 'node:assert/strict'
import test from 'node:test'
import { activityTime, activityTimeDetails } from '../src/api/activityFormat.js'

test('same-day relative times expose the exact Vietnam hour and full date', () => {
  const details = activityTimeDetails('2026-12-01T03:25:00Z', '2026-12-01T03:30:00Z')
  assert.equal(details.label, '5 phút trước')
  assert.equal(details.hour, '10:25')
  assert.equal(details.relative, true)
  assert.match(details.exact, /10:25/)
  assert.match(details.exact, /2026/)
  assert.equal(activityTimeDetails('2026-12-01T03:35:00Z', '2026-12-01T03:30:00Z').label, '5 phút nữa')
})

test('relative day boundaries follow Vietnam instead of the browser time zone', () => {
  const differentDays = activityTimeDetails('2026-12-01T16:59:00Z', '2026-12-01T17:01:00Z')
  assert.equal(differentDays.relative, false)
  assert.equal(differentDays.label, differentDays.exact)
  const sameDay = activityTimeDetails('2026-11-30T23:59:00Z', '2026-12-01T00:01:00Z')
  assert.equal(sameDay.relative, true)
  assert.equal(sameDay.label, '2 phút trước')
  assert.equal(activityTime('2026-12-01T03:30:00Z', '2026-12-01T03:30:00Z'), 'Vừa xong')
})

test('missing or malformed timestamps yield a safe display fallback', () => {
  for (const value of [null, undefined, '', 'not-a-time']) assert.equal(activityTimeDetails(value), null)
  assert.equal(activityTimeDetails('2026-12-01T03:30:00Z', 'invalid-now'), null)
})
