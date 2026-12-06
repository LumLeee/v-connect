import { useRef, useState } from 'react'
import { apiPost } from '../api/client.js'
import DateTime from './DateTime.jsx'

const labels = { positive: 'Tích cực', neutral: 'Trung tính', negative: 'Cần cải thiện', uncertain: 'Chưa rõ' }

function LabelRow({ entry }) {
  const [review, setReview] = useState(entry.my_review || null)
  const [label, setLabel] = useState(entry.my_review?.label || entry.sentiment.key)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [stale, setStale] = useState(false)
  const pending = useRef(null)
  const controlId = `feedback-label-${entry.feedback_id}`

  async function save() {
    if (busy || stale) return
    setBusy(true); setError('')
    // Reuse the request ID after a lost network response; a new choice is a new annotation.
    if (!pending.current || pending.current.label !== label) pending.current = { label, requestId: crypto.randomUUID() }
    try {
      const result = await apiPost(`/feedback/${entry.feedback_id}/ai-review/`, {
        review_token: entry.review_token, label, request_id: pending.current.requestId,
      })
      setReview(result); pending.current = null
    } catch (failure) {
      setError(failure.status === 409 ? 'Phản hồi đã thay đổi. Hãy phân tích lại để rà soát đúng nội dung mới nhất.' : failure.message)
      if ([400, 403, 404, 409].includes(failure.status)) setStale(true)
    } finally { setBusy(false) }
  }

  return <li className="feedback-label-row" aria-busy={busy}>
    <blockquote>{entry.content}</blockquote>
    <p>Gợi ý ban đầu: <strong>{labels[entry.sentiment.key] || 'Chưa rõ'}</strong></p>
    <div className="feedback-label-actions">
      <label htmlFor={controlId}>Nhãn bạn rà soát</label>
      <select id={controlId} value={label} disabled={busy || stale} onChange={event => { setLabel(event.target.value); setError('') }}>
        {Object.entries(labels).map(([key, text]) => <option key={key} value={key}>{text}</option>)}
      </select>
      <button type="button" className="button secondary" disabled={busy || stale || review?.label === label} onClick={save}>
        {busy ? 'Đang ghi nhận…' : 'Ghi nhận nhãn'}
      </button>
    </div>
    {review && <p className="feedback-label-saved" role="status">Bạn đã ghi nhận: <strong>{labels[review.label]}</strong> · <DateTime value={review.created_at} /></p>}
    {error && <p className="request-error" role="alert">{error}</p>}
  </li>
}

export default function FeedbackLabelReview({ entries }) {
  const reviewable = (entries || []).filter(entry => entry.review_token && entry.sentiment)
  if (!reviewable.length) return null
  return <details className="feedback-ai-evidence feedback-label-review">
    <summary>Rà soát nhãn từng phản hồi ({reviewable.length})</summary>
    <p className="local-ai-source">Bạn có thể xác nhận hoặc sửa nhãn cho từng phản hồi. Nhãn được lưu theo tài khoản của bạn để phục vụ đánh giá chất lượng; không thay đổi nội dung, số sao hoặc kết quả AI và không tự huấn luyện mô hình.</p>
    <ul>{reviewable.map(entry => <LabelRow key={`${entry.feedback_id}:${entry.review_token}`} entry={entry} />)}</ul>
  </details>
}
