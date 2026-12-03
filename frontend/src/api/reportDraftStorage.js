const PREFIX = 'v-connect:report-draft:v1:'
const MAX_LENGTH = 120_000
const MAX_AGE = 7 * 24 * 60 * 60 * 1000
const text = (value, limit) => typeof value === 'string' && value.length <= limit
const keyFor = (userId, activityId) => `${PREFIX}${encodeURIComponent(userId)}:${encodeURIComponent(activityId)}`

// Store only editable text and its source version, never evidence or the AI response.
function valid(record, userId, activityId) {
  return record?.version === 1 && record.userId === userId && record.activityId === activityId
    && Number.isFinite(record.savedAt) && record.savedAt <= Date.now() + 60_000 && Date.now() - record.savedAt <= MAX_AGE
    && text(record.sourceFingerprint, 128) && Boolean(record.sourceFingerprint)
    && text(record.summaryFingerprint, 128) && Boolean(record.summaryFingerprint)
    && text(record.generatedAt, 64) && Number.isFinite(Date.parse(record.generatedAt))
    && typeof record.edited === 'boolean' && text(record.draft?.title, 1000)
    && Array.isArray(record.draft.sections) && record.draft.sections.length > 0 && record.draft.sections.length <= 12
    && record.draft.sections.every(section => text(section?.key, 100) && text(section?.title, 500) && text(section?.text, 20_000))
}

export function readReportDraft(userId, activityId) {
  if (!userId || !activityId) return { record: null, unavailable: false }
  try {
    const key = keyFor(userId, activityId)
    const raw = sessionStorage.getItem(key)
    if (!raw) return { record: null, unavailable: false }
    if (raw.length <= MAX_LENGTH) {
      try {
        const record = JSON.parse(raw)
        if (valid(record, userId, activityId)) return { record, unavailable: false }
      } catch { /* Ignore corrupt or outdated local data. */ }
    }
    sessionStorage.removeItem(key)
    return { record: null, unavailable: false }
  } catch { return { record: null, unavailable: true } }
}

export function writeReportDraft(userId, activityId, { draft, generatedAt, sourceFingerprint, summaryFingerprint, edited }) {
  if (!userId || !activityId) return false
  const record = { version: 1, userId, activityId, savedAt: Date.now(), generatedAt, sourceFingerprint, summaryFingerprint, edited,
    draft: { title: draft.title, sections: draft.sections.map(({ key, title, text }) => ({ key, title, text })) } }
  const raw = JSON.stringify(record)
  try {
    if (raw.length > MAX_LENGTH || !valid(record, userId, activityId)) {
      sessionStorage.removeItem(keyFor(userId, activityId))
      return false
    }
    sessionStorage.setItem(keyFor(userId, activityId), raw)
    return true
  } catch {
    try { sessionStorage.removeItem(keyFor(userId, activityId)) } catch { /* Storage may be disabled. */ }
    return false
  }
}

export function removeReportDraft(userId, activityId) {
  try { sessionStorage.removeItem(keyFor(userId, activityId)); return true } catch { return false }
}
