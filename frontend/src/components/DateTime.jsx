import { activityTimeDetails } from '../api/activityFormat.js'
import '../styles/date-time.css'

export default function DateTime({ value, now, className = '', fallback = 'Chưa có thời gian', ...props }) {
  const details = activityTimeDetails(value, now)
  if (!details) return <span className={className}>{fallback}</span>
  return <time {...props} className={`date-time ${className}`.trim()} dateTime={value} title={details.exact} aria-label={details.relative ? `${details.label}, ${details.exact}` : details.exact}>
    {details.label}{details.relative && <span className="date-time-hour"> ({details.hour})</span>}
  </time>
}
