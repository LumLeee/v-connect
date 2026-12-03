export default function ScheduleConflictWarning({ conflict, volunteer = false }) {
  if (!conflict) return null
  return <div role="alert" className="activity-empty">
    <strong>Trùng lịch tham gia</strong>
    <p>{volunteer ? 'Bạn' : 'Ứng viên'} đã được duyệt tham gia {conflict.count} hoạt động khác trùng thời gian.
      {volunteer ? ' Hãy kiểm tra đăng ký của bạn trước khi tiếp tục.' : ' Hãy trao đổi với ứng viên trước khi duyệt. Thông tin hoạt động khác được giữ riêng tư.'}</p>
    <p>{volunteer ? 'Chọn “Vẫn tham gia” nếu bạn đã cân nhắc và có thể thu xếp lịch.' : 'Chọn “Vẫn duyệt” nếu bạn đã xác nhận ứng viên có thể thu xếp lịch.'}</p>
  </div>
}
