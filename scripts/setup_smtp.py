"""Configure Gmail SMTP locally after a successful TLS login; sends no email."""
import argparse
import getpass
import os
from pathlib import Path
import re
import shutil
import smtplib
import ssl
import sys
import tempfile
import warnings

from dotenv import dotenv_values, set_key

ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = ROOT / "backend" / ".env"
SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587
SMTP_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_KEYS = ("EMAIL_BACKEND", "EMAIL_HOST", "EMAIL_PORT", "EMAIL_HOST_USER",
              "EMAIL_HOST_PASSWORD", "DEFAULT_FROM_EMAIL")


def verify_login(email, password):
    """Authenticate only: never flush the outbox or submit a message."""
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10) as connection:
        connection.ehlo()
        connection.starttls(context=ssl.create_default_context())
        connection.ehlo()
        connection.login(email, password)


def save_settings(values):
    """Prepare updates beside .env, then replace it only after all writes succeed."""
    descriptor, name = tempfile.mkstemp(prefix=".env.smtp-", dir=ENV_PATH.parent)
    os.close(descriptor)
    temporary = Path(name)
    try:
        shutil.copy2(ENV_PATH, temporary)
        # utf-8-sig reads an optional existing BOM without treating it as a key.
        temporary.write_text(temporary.read_text(encoding="utf-8-sig"), encoding="utf-8")
        for key, value in values.items():
            set_key(str(temporary), key, value, quote_mode="always", encoding="utf-8")
        os.chmod(temporary, ENV_PATH.stat().st_mode)
        os.replace(temporary, ENV_PATH)
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description="Cấu hình Gmail SMTP, nhập mật khẩu ẩn, không gửi thư.")
    parser.add_argument("--email", help="Địa chỉ tài khoản Google gửi thư; không truyền mật khẩu ở dòng lệnh.")
    parser.add_argument("--check", action="store_true", help="Chỉ kiểm tra đăng nhập SMTP bằng cấu hình đã lưu.")
    args = parser.parse_args()
    if not ENV_PATH.is_file():
        parser.error("Thiếu backend/.env; cần tạo cấu hình dự án trước.")
    existing = dotenv_values(ENV_PATH, encoding="utf-8-sig", interpolate=False)

    if args.check:
        if (existing.get("EMAIL_BACKEND") != SMTP_BACKEND
                or existing.get("EMAIL_HOST") != SMTP_HOST
                or existing.get("EMAIL_PORT") != str(SMTP_PORT)):
            parser.error("Chưa có cấu hình Gmail SMTP hoàn chỉnh. Chạy lệnh không có --check trước.")
        email = existing.get("EMAIL_HOST_USER", "")
        password = existing.get("EMAIL_HOST_PASSWORD", "")
        if not email or not password:
            parser.error("Thiếu tài khoản hoặc mật khẩu ứng dụng trong backend/.env.")
    else:
        if not sys.stdin.isatty():
            parser.error("Mở Terminal trực tiếp để nhập mật khẩu ẩn; không chạy bằng pipe hoặc log.")
        email = (args.email or existing.get("EMAIL_HOST_USER") or input("Email gửi: ")).strip()
        if not re.fullmatch(r"[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+", email):
            parser.error("Địa chỉ email không hợp lệ.")
        print(f"Tài khoản gửi: {email}; máy chủ: {SMTP_HOST}:{SMTP_PORT} (STARTTLS).")
        print("Nhập mật khẩu ứng dụng Google. Ký tự sẽ không hiển thị.")
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            try:
                password = getpass.getpass("Mật khẩu ứng dụng: ")
            except getpass.GetPassWarning:
                parser.error("Terminal không hỗ trợ nhập ẩn; hãy dùng PowerShell hoặc Windows Terminal.")
        password = "".join(password.split())
        if len(password) != 16 or not password.isascii() or not password.isalnum():
            parser.error("Mật khẩu ứng dụng Google gồm 16 ký tự; hãy tạo tại myaccount.google.com/apppasswords.")

    values = {
        "EMAIL_BACKEND": SMTP_BACKEND,
        "EMAIL_HOST": SMTP_HOST,
        "EMAIL_PORT": str(SMTP_PORT),
        "EMAIL_HOST_USER": email,
        "EMAIL_HOST_PASSWORD": password,
        "DEFAULT_FROM_EMAIL": f"V-Connect <{email}>",
    }
    conflicts = [key for key in EMAIL_KEYS if key in os.environ and os.environ[key] != values[key]]
    if conflicts:
        parser.error("Biến môi trường đang ghi đè cấu hình: " + ", ".join(conflicts)
                     + ". Xóa các biến này trong Terminal rồi chạy lại.")
    print("Đang kiểm tra TLS và đăng nhập SMTP...")
    verify_login(email, password)
    if not args.check:
        save_settings(values)
        print("Đã lưu cấu hình SMTP vào backend/.env.")
    print("Đăng nhập SMTP thành công. Chưa gửi thư hoặc xử lý hàng đợi.")
    if not args.check:
        print("Khởi động lại backend. Tiến trình thông báo được chạy riêng khi bạn sẵn sàng gửi thư.")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    try:
        raise SystemExit(main())
    except smtplib.SMTPAuthenticationError:
        print("Google từ chối đăng nhập. Kiểm tra mật khẩu ứng dụng và chính sách tài khoản trường.", file=sys.stderr)
        raise SystemExit(1)
    except (OSError, smtplib.SMTPException, ssl.SSLError):
        print("Không hoàn tất kết nối SMTP hoặc lưu cấu hình. Kiểm tra mạng và quyền truy cập tệp; cấu hình chưa được kích hoạt nếu bước lưu chưa thành công.", file=sys.stderr)
        raise SystemExit(1)
    except (KeyboardInterrupt, EOFError):
        print("\nĐã hủy cấu hình SMTP.", file=sys.stderr)
        raise SystemExit(1)
