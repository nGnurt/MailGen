"""Gửi một thư OTP thử vào Mailpit: python send_test_mail.py <địa-chỉ>"""
import smtplib
import sys
from email.message import EmailMessage

msg = EmailMessage()
msg["From"], msg["To"], msg["Subject"] = "noreply@app.local", sys.argv[1], "Mã xác nhận"
msg.set_content("Mã xác nhận của bạn là 482913.\nKích hoạt: https://app.local/verify?t=abc")
with smtplib.SMTP("localhost", 1025) as s:
    s.send_message(msg)
print("Đã gửi")
