export function scheduleConflictFrom(error) {
  const payload = error?.details?.error
  const details = payload?.details
  const count = Number(details?.conflict_count)
  if (error?.status !== 409 || payload?.code !== 'schedule_conflict'
      || typeof details?.confirmation_token !== 'string' || !details.confirmation_token
      || !Number.isInteger(count) || count < 1) return null
  return { count, token: details.confirmation_token }
}
